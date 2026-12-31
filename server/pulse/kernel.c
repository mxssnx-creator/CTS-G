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
#include <float.h>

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
            double peak = entry;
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
                    const double ts = peak - d * x.give * entry;
                    if ((ts - stop) * d > 0) { stop = ts; trailed = 1; }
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
            free_at = j + 1 + cooldown + ((out[w - 1].ret > x.cost) ? x.pause_won : x.pause_lost);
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

/* Screened lane decisions. Every invocation is one exact configuration Set.
 * Rows are ordered by open. Exit order is supplied separately and can overlap.
 * Bits: admitted to Main, then Real(3), Exec(3), End(3).
 * The index is long{0,4,8,12} x (direct + 6 lengths x 2 signs x 11 tactics).
 */
#include <stdlib.h>
#define PATHS 532
#define DEPTH 60

typedef struct {
    int used;
    int64_t stamp[DEPTH];
    double value[DEPTH];
} PathTape;

typedef struct {
    int raw, filtered[4];
    double all[12], tail[4][6];
    unsigned char remaining[4][12][5];
} SymbolTape;

static void remember(PathTape *a, int64_t t, double v) {
    int p = a->used++ % DEPTH;
    a->stamp[p] = t;
    a->value[p] = v;
}

/* Within one sleeve each simultaneous settlement is one equity increment.
 * PF still counts distinct positions. DDT includes unresolved drawdowns. */
static int passes(const PathTape *a, int n, int64_t now, double pf, int64_t limit) {
    if (a->used < n) return 0;
    double gain=0, loss=0, total=0, peak=0, group=0;
    int64_t since=-1;
    for (int i=a->used-n; i<a->used; ++i) {
        int p=i%DEPTH;
        double v=a->value[p];
        if (v>0) gain+=v; else loss-=v;
        group+=v;
        if (limit && (i+1==a->used || a->stamp[p]!=a->stamp[(i+1)%DEPTH])) {
            total+=group;
            group=0;
            if (since>=0 && a->stamp[p]-since>limit) return 0;
            if (total>=peak-1e-12) {
                since=-1;
                if (total>peak) peak=total;
            } else if (since<0) since=a->stamp[p];
        }
    }
    return gain>loss+1e-12 && gain+1e-12>=pf*loss &&
           (!limit || since<0 || now-since<=limit);
}

static int positive(const double *v, int used, int n) {
    if (used<n) return 0;
    double sum=0;
    for (int i=used-n; i<used; ++i) sum+=v[i%12];
    return sum>1e-12;
}

static void admit(SymbolTape *a, uint16_t *bits) {
    for (int j=0; j<4; ++j) {
        if (j && !positive(a->all,a->raw,4*j)) continue;
        int offset=133*j, used=a->filtered[j];
        bits[offset]=1;
        double sum=0;
        for (int k=0; k<6 && k<used; ++k) {
            sum+=a->tail[j][(used-k-1)%6];
            for (int sign=0; sign<2; ++sign) {
                int rule=k*2+sign, id=offset+1+rule*11;
                int match=sign ? sum < -1e-12 : sum > 1e-12;
                bits[id]=match;
                for (int m=0; m<5; ++m) {
                    unsigned char *left=&a->remaining[j][rule][m];
                    /* Pause and Next are complementary for the same trigger.
                     * Do not refresh an active span. Consume eligible opens only. */
                    if (!*left && match) *left=m+1;
                    bits[id+1+m]=!*left;
                    bits[id+6+m]=!!*left;
                    if (*left) --*left;
                }
            }
        }
    }
}

/* Compare only windows that have independently passed their PF and DDT
 * gates. A loss-free parent can be matched only by a loss-free child. */
static int at_least(const PathTape *child, int m, const PathTape *parent, int n) {
    if (child->used<m || parent->used<n) return 0;
    double cg=0,cl=0,pg=0,pl=0;
    for (int i=child->used-m;i<child->used;++i) {
        double v=child->value[i%DEPTH];
        if (v>0) cg+=v; else cl-=v;
    }
    for (int i=parent->used-n;i<parent->used;++i) {
        double v=parent->value[i%DEPTH];
        if (v>0) pg+=v; else pl-=v;
    }
    /* Summing equal outcomes in a different order can shift a few ulps. */
    return cg*pl >= pg*cl*(1.0-64*DBL_EPSILON);
}

/* Each bit requests a separate sample length. A single position
 * cannot fill multiple slots even when several lengths qualify. */
static int end_pass(const PathTape *history, uint64_t lengths, int64_t t,
        double floor, int64_t limit, const PathTape *parent, int parent_n) {
    int valid=0;
    while (lengths) {
        int n=1+__builtin_ctzll(lengths);
        lengths &= lengths-1;
        if (passes(history,n,t,floor,limit) &&
                (!parent || at_least(history,n,parent,parent_n))) valid=1;
    }
    return valid;
}

static int screen_impl(int rising, int size, int symbols, const int64_t *opened, const int64_t *closed,
        const int32_t *market, const int32_t *order, const double *net,
        uint64_t end_n, double pf, int64_t ddt, uint16_t *out) {
    if (size<0 || symbols<1 || !end_n || (end_n>>DEPTH) || !isfinite(pf) || pf<1) return -1;
    SymbolTape *local=calloc(symbols,sizeof(*local));
    PathTape (*history)[7]=calloc(PATHS,sizeof(*history));
    int status=0;
    if (!local || !history) { status=-2; goto cleanup; }
    int cursor=0;
    /* No row at this time can settle before another simultaneous open.
     * Each admitted symbol still advances its own Pause/Next state. */
    uint16_t at_time[PATHS] = {0};
    for (int r=0; r<size; ++r) {
        int64_t t=opened[r];
        if (market[r]<0 || market[r]>=symbols) { status=-3; break; }
        while (cursor<size) {
            int k=order[cursor];
            if (k<0 || k>=size) { status=-4; goto cleanup; }
            if (closed[k]>t) break;
            if (k>=r || closed[k]<=opened[k] || !isfinite(net[k])) { status=-5; goto cleanup; }
            ++cursor;
            SymbolTape *a=local+market[k];
            const uint16_t *accepted=out+(size_t)k*PATHS;
            a->all[a->raw++%12]=net[k];
            for (int j=0; j<4; ++j)
                if (accepted[j*133]) a->tail[j][a->filtered[j]++%6]=net[k];
            for (int lane=0; lane<PATHS; ++lane) {
                int flags=accepted[lane];
                if (!flags) continue;
                remember(&history[lane][0],closed[k],net[k]);
                for (int j=1; j<=6; ++j)
                    if (flags & (1<<j)) remember(&history[lane][j],closed[k],net[k]);
            }
        }
        uint16_t *bits=out+(size_t)r*PATHS;
        if (r && opened[r-1]!=t)
            for (int lane=0; lane<PATHS; ++lane) at_time[lane]=0;
        admit(local+market[r],bits);
        for (int lane=0; lane<PATHS; ++lane) {
            if (!bits[lane]) continue;
            if (at_time[lane]) {
                bits[lane]=at_time[lane];
                continue;
            }
            const PathTape *h=history[lane];
            for (int j=0; j<3; ++j) {
                int n=(j+1)*4;
                if (!passes(h,n,t,pf,ddt)) continue;
                bits[lane]|=2<<j;
                if (!passes(h+1+j,n,t,pf,ddt)) continue;
                if (rising && !at_least(h+1+j,n,h,n)) continue;
                bits[lane]|=16<<j;
                if (end_pass(h+4+j,end_n,t,pf,ddt,NULL,0)) bits[lane]|=128<<j;
            }
            at_time[lane]=bits[lane];
        }
    }
cleanup:
    free(local);
    free(history);
    return status;
}

int screen_stages_mask(int size, int symbols, const int64_t *opened, const int64_t *closed,
        const int32_t *market, const int32_t *order, const double *net,
        uint64_t end_n, double pf, int64_t ddt, uint16_t *out) {
    return screen_impl(0,size,symbols,opened,closed,market,order,net,end_n,pf,ddt,out);
}

int screen_rising_mask(int size, int symbols, const int64_t *opened, const int64_t *closed,
        const int32_t *market, const int32_t *order, const double *net,
        uint64_t end_n, double pf, int64_t ddt, uint16_t *out) {
    return screen_impl(1,size,symbols,opened,closed,market,order,net,end_n,pf,ddt,out);
}

/* Replay Exec/End after the per-Set Real gate. Input masks come from
 * screen_stages_mask on the same ordered rows. Remove all provisional End votes.
 * Neither failed Real entries nor sibling windows update Exec history. */
int real_exec_end_mask(int rising, int size, const int64_t *opened, const int64_t *closed,
        const int32_t *order, const double *net, const uint8_t *allowed,
        uint64_t end_n, double pf, int64_t ddt, uint16_t *flags) {
    if (size<0 || !end_n || (end_n>>DEPTH) || !isfinite(pf) || pf<1) return -1;
    PathTape (*exec)[6]=calloc(PATHS,sizeof(*exec));
    if (!exec) return -2;
    int cursor=0;
    for (int i=0;i<size;++i) {
        while (cursor<size) {
            int k=order[cursor];
            if (k<0 || k>=size) { free(exec); return -3; }
            if (closed[k]>opened[i]) break;
            if (k>=i || closed[k]<=opened[k] || !isfinite(net[k])) { free(exec); return -4; }
            ++cursor;
            if (!allowed[k] && !rising) continue;
            uint16_t *old=flags+(size_t)k*PATHS;
            for (int p=0;p<PATHS;++p) {
                if (rising) for (int j=0;j<3;++j) if (old[p]&(2<<j))
                    remember(&exec[p][j+3],closed[k],net[k]);
                unsigned mask=(old[p]>>4)&7;
                if (!mask) continue;
                for (int j=0;j<3;++j) if (mask&(1u<<j))
                    remember(&exec[p][j],closed[k],net[k]);
            }
        }
        uint16_t *row=flags+(size_t)i*PATHS;
        for (int p=0;p<PATHS;++p) {
            row[p]&=allowed[i]?127:15;
            unsigned mask=row[p]>>4;
            if (!mask) continue;
            for (int j=0;j<3;++j) if ((mask&(1u<<j)) && end_pass(&exec[p][j],end_n,opened[i],pf,ddt,
                    rising ? &exec[p][j+3] : NULL,4*(j+1)))
                row[p]|=128<<j;
        }
    }
    free(exec);
    return 0;
}
