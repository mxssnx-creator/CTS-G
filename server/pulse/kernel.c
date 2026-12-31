/* Hot loops of strategy_core.py. Built on demand: cc -O3 -shared -fPIC.
 * One exit rule for replay AND live (strategy_core.exit_step mirrors it):
 *   - decision at the close of bar i, entry at the open of bar i+1
 *   - inside a bar the stop is checked before the target (pessimistic)
 *   - the trailing stop only uses the peak of bars BEFORE the current one
 *   - a gap through the stop fills at the open (never better than the stop)
 *   - after `hold` bars the position leaves at the close
 * wait > 0 models a post-only entry: a limit at the signal bar's close, filled
 * only if a later bar (within `wait`) trades THROUGH it; the target is a limit
 * too (traded through, not in the fill bar), the stop can hit in the fill bar.
 */
#include <stdint.h>
#include <math.h>

typedef struct {
    double tp;    /* fraction, 0 = no target */
    double sl;    /* fraction */
    double arm;   /* trailing arm fraction, 0 = no trailing */
    double give;  /* trailing give-back fraction */
    double cost;  /* round trip, decides won or lost for the pause */
    int32_t hold; /* bars */
    int32_t pause_lost; /* bars without new entries after a lost trade */
    int32_t pause_won;  /* ... after a won one */
    int32_t pad;
    double ratio; /* > 0: dynamic trailing, gap = ratio x (peak - entry) instead of the fixed give */
    double restep; /* dynamic: recalculated once the peak moved restep x gap past the last calculation */
} ExitCfg;

typedef struct {
    int32_t cfg;
    int32_t entry_i;
    int32_t exit_i;
    int32_t dir;
    float ret; /* gross price move, signed by direction (cost not deducted) */
    int32_t why; /* 0 sl, 1 tp, 2 trail, 3 time */
} Trade;

/* idx[k] = bar index of a signal (ascending), dir[k] = +1/-1.
 * Returns the number of trades written, or -1 when `cap` is too small. */
int64_t simulate(int32_t n, const float *o, const float *h, const float *l, const float *c,
                 int32_t ns, const int32_t *idx, const int8_t *dir,
                 int32_t ncfg, const ExitCfg *cfg, int32_t cooldown, int32_t wait,
                 Trade *out, int64_t cap)
{
    int64_t w = 0;
    for (int32_t g = 0; g < ncfg; g++) {
        const ExitCfg x = cfg[g];
        int32_t free_at = 0;
        for (int32_t k = 0; k < ns; k++) {
            int32_t i = idx[k];
            if (i < free_at || i + 1 >= n) continue;
            const int d = dir[k];
            int32_t e = i + 1;
            double entry = o[e];
            if (wait > 0) {
                entry = c[i];
                e = -1;
                for (int32_t m = i + 1; m < n && m <= i + wait; m++)
                    if (d > 0 ? l[m] < entry : h[m] > entry) { e = m; break; }
                if (e < 0) continue;
            }
            if (!(entry > 0)) continue;
            double stop = entry * (1.0 - d * x.sl);
            const double target = x.tp > 0 ? entry * (1.0 + d * x.tp) : 0.0;
            double peak = entry, anchor = 0.0; /* dynamic: the peak of the last calculation */
            int trailed = 0;
            int32_t j = e;
            double px = 0.0;
            int why = -1;
            for (; j < n; j++) {
                const double hi = h[j], lo = l[j], op = o[j];
                if (d > 0) {
                    if (lo <= stop) { px = (j > e && op < stop) ? op : stop; why = trailed ? 2 : 0; break; }
                    if (target > 0 && (wait > 0 ? (j > e && hi > target) : hi >= target)) { px = target; why = 1; break; }
                    if (hi > peak && !(wait > 0 && j == e)) peak = hi;
                } else {
                    if (hi >= stop) { px = (j > e && op > stop) ? op : stop; why = trailed ? 2 : 0; break; }
                    if (target > 0 && (wait > 0 ? (j > e && lo < target) : lo <= target)) { px = target; why = 1; break; }
                    if (lo < peak && !(wait > 0 && j == e)) peak = lo;
                }
                if (x.arm > 0 && (peak - entry) * d >= x.arm * entry) {
                    double gap = x.give * entry;
                    int recalc = 1;
                    if (x.ratio > 0) {
                        recalc = anchor == 0 || (peak - anchor) * d >= x.restep * x.ratio * (anchor - entry) * d - entry * 1e-12;
                        gap = x.ratio * (peak - entry) * d;
                        if (recalc) anchor = peak;
                    }
                    const double ts = peak - d * gap;
                    if (recalc && (ts - stop) * d > 0) { stop = ts; trailed = 1; }
                }
                if (j - e + 1 >= x.hold) { px = c[j]; why = 3; break; }
            }
            if (why < 0) break; /* still open at the end of the data: not a result */
            if (w >= cap) return -1;
            out[w].cfg = g;
            out[w].entry_i = e;
            out[w].exit_i = j;
            out[w].dir = d;
            out[w].ret = (float)((px - entry) / entry * d);
            out[w].why = why;
            w++;
            free_at = j + 1 + cooldown + (((px - entry) / entry * d > x.cost) ? x.pause_won : x.pause_lost);
        }
    }
    return w;
}

void ema(int32_t n, const double *x, int32_t period, double *out)
{
    const double k = 2.0 / (period + 1.0);
    double e = n > 0 ? x[0] : 0.0;
    for (int32_t i = 0; i < n; i++) { e = x[i] * k + e * (1.0 - k); out[i] = e; }
}

/* Wilder smoothing (RSI, ATR, ADX) */
void wilder(int32_t n, const double *x, int32_t period, double *out)
{
    double e = 0.0, s = 0.0;
    for (int32_t i = 0; i < n; i++) {
        if (i < period) { s += x[i]; e = s / (i + 1); }
        else e += (x[i] - e) / period;
        out[i] = e;
    }
}

/* Parabolic SAR: out[i] = +1 long trend, -1 short trend */
void psar(int32_t n, const double *h, const double *l, double step, double maxaf, int8_t *out)
{
    if (n <= 0) return;
    int up = 1;
    double sar = l[0], ep = h[0], af = step;
    out[0] = 1;
    for (int32_t i = 1; i < n; i++) {
        sar = sar + af * (ep - sar);
        if (up) {
            if (i > 1) { if (l[i-1] < sar) sar = l[i-1]; if (l[i-2] < sar) sar = l[i-2]; }
            if (l[i] < sar) { up = 0; sar = ep; ep = l[i]; af = step; }
            else if (h[i] > ep) { ep = h[i]; af = fmin(af + step, maxaf); }
        } else {
            if (i > 1) { if (h[i-1] > sar) sar = h[i-1]; if (h[i-2] > sar) sar = h[i-2]; }
            if (h[i] > sar) { up = 1; sar = ep; ep = h[i]; af = step; }
            else if (l[i] < ep) { ep = l[i]; af = fmin(af + step, maxaf); }
        }
        out[i] = up ? 1 : -1;
    }
}

/* Ehlers Laguerre RSI, 0..1 */
void laguerre(int32_t n, const double *c, double g, double *out)
{
    double l0 = n > 0 ? c[0] : 0.0, l1 = l0, l2 = l0, l3 = l0;
    for (int32_t i = 0; i < n; i++) {
        const double p0 = l0, p1 = l1, p2 = l2;
        l0 = (1 - g) * c[i] + g * l0;
        l1 = -g * l0 + p0 + g * l1;
        l2 = -g * l1 + p1 + g * l2;
        l3 = -g * l2 + p2 + g * l3;
        const double d[3] = {l0 - l1, l1 - l2, l2 - l3};
        double cu = 0, cd = 0;
        for (int k = 0; k < 3; k++) { if (d[k] >= 0) cu += d[k]; else cd -= d[k]; }
        out[i] = cu + cd > 0 ? cu / (cu + cd) : 0.5;
    }
}

/* Supertrend direction (+1/-1) and line */
void supertrend(int32_t n, const double *h, const double *l, const double *c, const double *atr,
                double mult, int8_t *d, double *line)
{
    double ub = 0, lb = 0;
    for (int32_t i = 0; i < n; i++) {
        const double mid = (h[i] + l[i]) / 2.0, u = mid + mult * atr[i], lo = mid - mult * atr[i];
        if (i == 0) { ub = u; lb = lo; d[0] = 1; line[0] = lo; continue; }
        ub = (u < ub || c[i - 1] > ub) ? u : ub;
        lb = (lo > lb || c[i - 1] < lb) ? lo : lb;
        d[i] = d[i - 1] == 1 ? (c[i] < lb ? -1 : 1) : (c[i] > ub ? 1 : -1);
        line[i] = d[i] == 1 ? lb : ub;
    }
}

/* fractal adaptive moving average */
void frama(int32_t n, const double *h, const double *l, const double *c, int32_t period, double *out)
{
    const int32_t half = period / 2;
    double prev = n > 0 ? c[0] : 0.0;
    for (int32_t i = 0; i < n; i++) {
        if (i < period - 1) { prev = c[i]; out[i] = c[i]; continue; }
        double h1 = -HUGE_VAL, l1 = HUGE_VAL, h2 = -HUGE_VAL, l2 = HUGE_VAL;
        for (int32_t k = i - period + 1; k <= i - half; k++) { if (h[k] > h1) h1 = h[k]; if (l[k] < l1) l1 = l[k]; }
        for (int32_t k = i - half + 1; k <= i; k++) { if (h[k] > h2) h2 = h[k]; if (l[k] < l2) l2 = l[k]; }
        const double n1 = (h1 - l1) / half, n2 = (h2 - l2) / half;
        const double n3 = (fmax(h1, h2) - fmin(l1, l2)) / period;
        const double dim = (n1 > 0 && n2 > 0 && n3 > 0) ? log((n1 + n2) / n3) / log(2.0) : 1.0;
        const double a = fmax(0.01, fmin(1.0, exp(-4.6 * (dim - 1))));
        prev = a * c[i] + (1 - a) * prev;
        out[i] = prev;
    }
}

/* Klinger volume force */
void klinger_vf(int32_t n, const double *h, const double *l, const double *c, const double *v, double *out)
{
    int trend = 0;
    double cm = 0, dm_prev = 0;
    if (n > 0) out[0] = 0;
    for (int32_t i = 1; i < n; i++) {
        const double tp = h[i] + l[i] + c[i], tpp = h[i - 1] + l[i - 1] + c[i - 1];
        const int t = tp > tpp ? 1 : tp < tpp ? -1 : trend;
        const double dm = h[i] - l[i];
        cm = t == trend ? cm + dm : dm_prev + dm;
        trend = t; dm_prev = dm;
        out[i] = cm > 0 ? v[i] * fabs(2 * (dm / cm) - 1) * t * 100 : 0.0;
    }
}
