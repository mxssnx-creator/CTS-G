/* Native kernels of the replay's hottest loops. Every function does the same IEEE-754 double operations in the same order as the Python function named
 * beside it (compiled without fused multiply-add and without fast-math), so its results are the same bits. fastcore.py builds, tests and loads this file;
 * without a compiler the Python functions run. */
#define PY_SSIZE_T_CLEAN
#include <limits.h>
#include <Python.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* Python's max(a, b) / min(a, b): the first argument unless the second is strictly beyond it */
#define PMAX(a, b) ((b) > (a) ? (b) : (a))
#define PMIN(a, b) ((b) < (a) ? (b) : (a))

/* ---- helpers ---- */
static double *floats(PyObject *o, Py_ssize_t *n) {              /* a list of exact floats as doubles; NULL without an exception = not such a list */
    if (!PyList_CheckExact(o)) return NULL;
    Py_ssize_t k = PyList_GET_SIZE(o);
    double *v = PyMem_Malloc((k + 1) * sizeof(double));
    if (!v) { PyErr_NoMemory(); return NULL; }
    for (Py_ssize_t i = 0; i < k; i++) {
        PyObject *x = PyList_GET_ITEM(o, i);
        if (!PyFloat_CheckExact(x)) { PyMem_Free(v); return NULL; }
        v[i] = PyFloat_AS_DOUBLE(x);
    }
    *n = k;
    return v;
}
static PyObject *list_of(const double *v, Py_ssize_t n) {
    PyObject *out = PyList_New(n);
    if (!out) return NULL;
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *x = PyFloat_FromDouble(v[i]);
        if (!x) { Py_DECREF(out); return NULL; }
        PyList_SET_ITEM(out, i, x);
    }
    return out;
}
static PyObject *none_or_error(void) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }

/* builtin sum() of floats: compensated since CPython 3.12 */
typedef struct { double s, c; int any; } Sum;
static inline void sum_add(Sum *a, double x) {
    if (!a->any) { a->s = 0.0 + x; a->c = 0.0; a->any = 1; return; }
#if PY_VERSION_HEX >= 0x030C0000
    double t = a->s + x;
    if (fabs(a->s) >= fabs(x)) a->c += (a->s - t) + x; else a->c += (x - t) + a->s;
    a->s = t;
#else
    a->s += x;
#endif
}
static inline double sum_end(const Sum *a) {
    if (!a->any) return 0.0;
    return (a->c != 0.0 && isfinite(a->c)) ? a->s + a->c : a->s;
}
static inline double vsum(const double *v, Py_ssize_t n) { Sum a = {0, 0, 0}; for (Py_ssize_t i = 0; i < n; i++) sum_add(&a, v[i]); return sum_end(&a); }

static PyObject *py_fsum(PyObject *self, PyObject *arg) {        /* self-test of the summation against builtin sum() */
    Py_ssize_t n; double *v = floats(arg, &n);
    if (!v) return none_or_error();
    double r = vsum(v, n); PyMem_Free(v);
    return PyFloat_FromDouble(r);
}

/* ---- indication_lib ---- */
static PyObject *py_ema(PyObject *self, PyObject *args) {
    PyObject *o; long p; Py_ssize_t n;
    if (!PyArg_ParseTuple(args, "Ol", &o, &p)) return NULL;
    double *v = floats(o, &n);
    if (!v || n == 0) { PyMem_Free(v); return none_or_error(); }
    double k = 2.0 / (p + 1.0), q = 1 - k, e = v[0];
    for (Py_ssize_t i = 0; i < n; i++) { e = v[i] * k + e * q; v[i] = e; }
    PyObject *out = list_of(v, n); PyMem_Free(v);
    return out;
}
static PyObject *py_source_ema(PyObject *self, PyObject *args) { /* signal_sources.ema (plain, uncompensated start average) */
    PyObject *o; long p; Py_ssize_t n;
    if (!PyArg_ParseTuple(args, "Ol", &o, &p)) return NULL;
    if (p < 1) Py_RETURN_NONE;
    double *v = floats(o, &n);
    if (!v) return none_or_error();
    double total = 0.0, prev = NAN, k = 2 / (double)(p + 1);
    Py_ssize_t start = 0;
    while (start < n && !isfinite(v[start])) start++;
    for (Py_ssize_t i = 0; i < start; i++) v[i] = NAN;
    for (Py_ssize_t i = start; i < n; i++) {
        if (i - start < p - 1) { total += v[i]; v[i] = NAN; continue; }
        prev = i - start == p - 1 ? (total + v[i]) / p : v[i] * k + prev * (1 - k);
        v[i] = prev;
    }
    PyObject *out = list_of(v, n); PyMem_Free(v);
    return out;
}
static PyObject *py_wma(PyObject *self, PyObject *args) {
    PyObject *o; long p; Py_ssize_t n;
    if (!PyArg_ParseTuple(args, "Ol", &o, &p)) return NULL;
    if (p < 1) Py_RETURN_NONE;
    double *v = floats(o, &n);
    if (!v) return none_or_error();
    double *r = PyMem_Malloc((n + 1) * sizeof(double));
    if (!r) { PyMem_Free(v); return PyErr_NoMemory(); }
    for (Py_ssize_t i = 0; i < n; i++) {
        Py_ssize_t lo = i - p + 1 > 0 ? i - p + 1 : 0, m = i + 1 - lo;
        Sum a = {0, 0, 0};
        for (Py_ssize_t j = 0; j < m; j++) sum_add(&a, (double)(j + 1) * v[lo + j]);
        r[i] = sum_end(&a) / ((double)(m * (m + 1)) / 2.0);
    }
    PyObject *out = list_of(r, n); PyMem_Free(v); PyMem_Free(r);
    return out;
}
static PyObject *py_rsi(PyObject *self, PyObject *args) {
    PyObject *o; long p; Py_ssize_t n;
    if (!PyArg_ParseTuple(args, "Ol", &o, &p)) return NULL;
    if (p < 1) Py_RETURN_NONE;
    double *c = floats(o, &n);
    if (!c) return none_or_error();
    double *r = PyMem_Malloc((n + 1) * sizeof(double));
    if (!r) { PyMem_Free(c); return PyErr_NoMemory(); }
    for (Py_ssize_t i = 0; i < n; i++) r[i] = 50.0;
    if (n > p) {
        double g = 0.0, l = 0.0;
        for (Py_ssize_t i = 1; i <= p; i++) { double d = c[i] - c[i - 1]; g += PMAX(d, 0.0); l += PMAX(-d, 0.0); }
        g /= p; l /= p;
        r[p] = l == 0 ? (g == 0 ? 50.0 : 100.0) : 100.0 - 100.0 / (1 + g / l);
        for (Py_ssize_t i = p + 1; i < n; i++) {
            double d = c[i] - c[i - 1];
            g = (g * (p - 1) + PMAX(d, 0.0)) / p;
            l = (l * (p - 1) + PMAX(-d, 0.0)) / p;
            r[i] = l == 0 ? (g == 0 ? 50.0 : 100.0) : 100.0 - 100.0 / (1 + g / l);
        }
    }
    PyObject *out = list_of(r, n); PyMem_Free(c); PyMem_Free(r);
    return out;
}
/* rows [o, h, l, c, v]: item k of row i, exact floats only */
static inline int cell(PyObject *row, Py_ssize_t k, double *x) {
    PyObject *v;
    if (PyList_CheckExact(row)) { if (PyList_GET_SIZE(row) <= k) return 0; v = PyList_GET_ITEM(row, k); }
    else if (PyTuple_CheckExact(row)) { if (PyTuple_GET_SIZE(row) <= k) return 0; v = PyTuple_GET_ITEM(row, k); }
    else return 0;
    if (!PyFloat_CheckExact(v)) return 0;
    *x = PyFloat_AS_DOUBLE(v);
    return 1;
}
static PyObject *py_tr(PyObject *self, PyObject *b) {
    if (!PyList_Check(b)) Py_RETURN_NONE;
    Py_ssize_t n = PyList_GET_SIZE(b);
    if (!n) Py_RETURN_NONE;
    double *r = PyMem_Malloc(n * sizeof(double)), h, l, pc = 0.0, c;
    if (!r) return PyErr_NoMemory();
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *row = PyList_GET_ITEM(b, i);
        if (!cell(row, 1, &h) || !cell(row, 2, &l) || !cell(row, 3, &c)) { PyMem_Free(r); Py_RETURN_NONE; }
        if (!i) r[0] = h - l;
        else { double x = h - l, y = fabs(h - pc), z = fabs(l - pc); x = PMAX(x, y); r[i] = PMAX(x, z); }
        pc = c;
    }
    PyObject *out = list_of(r, n); PyMem_Free(r);
    return out;
}
static PyObject *py_adx(PyObject *self, PyObject *args) {        /* f_adx's (adx, +DI, -DI); False = too short */
    PyObject *oh, *ol, *ot; long p; Py_ssize_t n, n2 = 0, n3 = 0;
    if (!PyArg_ParseTuple(args, "OOOl", &oh, &ol, &ot, &p)) return NULL;
    double *h = floats(oh, &n), *l = h ? floats(ol, &n2) : NULL, *tr = l ? floats(ot, &n3) : NULL, *w = NULL;
    PyObject *out = NULL;
    if (!tr || n != n2 || n != n3 || p < 1 || n < 2 * p + 2) { out = none_or_error(); goto done; }
    w = PyMem_Malloc(3 * n * sizeof(double));
    if (!w) { PyErr_NoMemory(); goto done; }
    double *pdm = w, *mdm = w + n, *dx = w + 2 * n, k = 1.0 / p, pi = 0, mi = 0;
    Py_ssize_t m = 0;
    for (Py_ssize_t i = 1; i < n; i++) {
        double up = h[i] - h[i - 1], dn = l[i - 1] - l[i];
        pdm[i - 1] = up > dn && up > 0 ? up : 0.0;
        mdm[i - 1] = dn > up && dn > 0 ? dn : 0.0;
    }
    double sp = vsum(pdm, p), sm = vsum(mdm, p), st = vsum(tr + 1, p);
    for (Py_ssize_t i = p; i < n - 1; i++) {
        sp = sp - sp * k + pdm[i]; sm = sm - sm * k + mdm[i]; st = st - st * k + tr[i + 1];
        if (st <= 0) continue;
        pi = 100 * sp / st; mi = 100 * sm / st;
        double both = pi + mi;
        dx[m++] = 100 * fabs(pi - mi) / PMAX(1e-12, both);
    }
    if (m < p) { out = Py_NewRef(Py_False); goto done; }
    out = Py_BuildValue("(ddd)", vsum(dx + m - p, p) / p, pi, mi);
done:
    PyMem_Free(h); PyMem_Free(l); PyMem_Free(tr); PyMem_Free(w);
    return out;
}
static PyObject *py_kama(PyObject *self, PyObject *args) {       /* f_kama's (newest, two before) */
    PyObject *o; long p; Py_ssize_t n;
    if (!PyArg_ParseTuple(args, "Ol", &o, &p)) return NULL;
    double *c = floats(o, &n);
    if (!c || p < 1 || n < 4) { PyMem_Free(c); return none_or_error(); }
    double *ch = PyMem_Malloc(2 * n * sizeof(double));
    if (!ch) { PyMem_Free(c); return PyErr_NoMemory(); }
    double *ks = ch + n, fast = 2.0 / 3.0, slow = 2.0 / 31.0, k = c[0];
    volatile double two = 2.0;                                   /* Python's ** 2 is libm's pow */
    for (Py_ssize_t i = 1; i < n; i++) ch[i - 1] = fabs(c[i] - c[i - 1]);
    for (Py_ssize_t i = 0; i < n; i++) {
        if (i >= p) {
            double path = vsum(ch + i - p, p), er = path > 0 ? fabs(c[i] - c[i - p]) / path : 0.0;
            double sc = pow(er * (fast - slow) + slow, two);
            k = k + sc * (c[i] - k);
        } else k = c[i];
        ks[i] = k;
    }
    PyObject *out = Py_BuildValue("(dd)", ks[n - 1], ks[n - 3]);
    PyMem_Free(c); PyMem_Free(ch);
    return out;
}
static PyObject *py_supertrend(PyObject *self, PyObject *args) { /* f_supertrend's (trend, trend one bar before) */
    PyObject *b, *ot; long p; Py_ssize_t n, m;
    if (!PyArg_ParseTuple(args, "OOl", &b, &ot, &p)) return NULL;
    if (!PyList_Check(b) || p < 1) Py_RETURN_NONE;
    n = PyList_GET_SIZE(b);
    double *tr = floats(ot, &m);
    if (!tr || m != n) { PyMem_Free(tr); return none_or_error(); }
    double up = 0, dn = 0, h, l, c, pc; int first = 1, trend = 0, prev = 0;
    for (Py_ssize_t i = p; i < n; i++) {
        PyObject *row = PyList_GET_ITEM(b, i);
        if (!cell(row, 1, &h) || !cell(row, 2, &l) || !cell(row, 3, &c) || !cell(PyList_GET_ITEM(b, i - 1), 3, &pc)) { PyMem_Free(tr); Py_RETURN_NONE; }
        double atr = vsum(tr + i - p + 1, p) / p, mid = (h + l) / 2.0, bu = mid + 3.0 * atr, bl = mid - 3.0 * atr;
        up = first || bu < up || pc > up ? bu : up;
        dn = first || bl > dn || pc < dn ? bl : dn;
        first = 0; prev = trend;
        if (trend >= 0 && c < dn) trend = -1; else if (trend <= 0 && c > up) trend = 1;
    }
    PyMem_Free(tr);
    return Py_BuildValue("(ii)", trend, prev);
}
static PyObject *py_aggregate(PyObject *self, PyObject *args) {  /* [open, high, low, close, volume] of the newest rows / tf blocks */
    PyObject *rows; long tf; Py_ssize_t from;
    if (!PyArg_ParseTuple(args, "Onl", &rows, &from, &tf)) return NULL;
    if (!PyList_CheckExact(rows) || tf < 1 || from < 0) Py_RETURN_NONE;
    Py_ssize_t n = PyList_GET_SIZE(rows) - from, kk = n / tf;
    if (n < 0) Py_RETURN_NONE;
    for (Py_ssize_t i = 0; i < n - kk * tf; i++) {               /* the rows before the first block must be floats too, or the caller's own path decides */
        double x; for (int k = 0; k < 5; k++) if (!cell(PyList_GET_ITEM(rows, from + i), k, &x)) Py_RETURN_NONE;
    }
    PyObject *out = PyList_New(kk);
    if (!out) return NULL;
    for (Py_ssize_t j = 0; j < kk; j++) {
        Py_ssize_t lo = from + n - (kk - j) * tf;
        double r[5] = {0, 0, 0, 0, 0}, x[5]; Sum v = {0, 0, 0};
        for (Py_ssize_t i = 0; i < tf; i++) {
            PyObject *row = PyList_GET_ITEM(rows, lo + i);
            for (int k = 0; k < 5; k++) if (!cell(row, k, x + k)) { Py_DECREF(out); Py_RETURN_NONE; }
            if (!i) { r[0] = x[0]; r[1] = x[1]; r[2] = x[2]; }
            else { r[1] = PMAX(r[1], x[1]); r[2] = PMIN(r[2], x[2]); }
            r[3] = x[3]; sum_add(&v, x[4]);
        }
        r[4] = tf == 1 ? x[4] : sum_end(&v);
        PyObject *bar = list_of(r, 5);
        if (!bar) { Py_DECREF(out); return NULL; }
        PyList_SET_ITEM(out, j, bar);
    }
    return out;
}
static PyObject *py_pack(PyObject *self, PyObject *args) {       /* the o, h, l, c, v doubles of rows[lo:hi] as bytes, row by row (column = 0) or column by column */
    PyObject *rows; Py_ssize_t lo, hi; int column;
    if (!PyArg_ParseTuple(args, "Onni", &rows, &lo, &hi, &column)) return NULL;
    if (!PyList_CheckExact(rows) || lo < 0 || hi > PyList_GET_SIZE(rows) || lo > hi) Py_RETURN_NONE;
    Py_ssize_t n = hi - lo;
    PyObject *out = PyBytes_FromStringAndSize(NULL, n * 5 * sizeof(double));
    if (!out) return NULL;
    double *v = (double *)PyBytes_AS_STRING(out), x;
    for (Py_ssize_t i = 0; i < n; i++)
        for (int k = 0; k < 5; k++) {
            if (!cell(PyList_GET_ITEM(rows, lo + i), k, &x)) { Py_DECREF(out); Py_RETURN_NONE; }
            v[column ? k * n + i : i * 5 + k] = x;
        }
    return out;
}

/* ---- set_engine ---- */
/* SetLane.scan over one symbol for a lane that starts flat: (n, entry bars, exit bars, reasons, sides, entry prices, exit prices, gross moves, open position or
 * None, cooldown left). Reasons: 0 stop, 1 target, 2 time, 3 scratch. */
static PyObject *py_scan(PyObject *self, PyObject *args) {
    Py_buffer bo, bh, bl, bc, bcand, bdirs, bwin = {0}, bloss = {0}, bhold = {0};
    Py_ssize_t i0, i1; long long cool, cooldown, time_bars, scratch_bars, pause_win, pause_loss;
    int honor, trailing, fixed, armed_free;
    double scratch_min, cost, sl_frac, tp_frac, arm, give;
    if (!PyArg_ParseTuple(args, "y*y*y*y*y*y*z*z*z*nnLLLLLLpppidddddd", &bo, &bh, &bl, &bc, &bcand, &bdirs, &bwin, &bloss, &bhold, &i0, &i1, &cool, &cooldown,
                          &time_bars, &scratch_bars, &pause_win, &pause_loss, &honor, &trailing, &fixed, &armed_free, &scratch_min, &cost, &sl_frac, &tp_frac,
                          &arm, &give)) return NULL;
    const int on_close = armed_free >> 1; armed_free &= 1;       /* the two trailing switches share one argument */
    const double *O = bo.buf, *H = bh.buf, *L = bl.buf, *C = bc.buf;
    const int *cand = bcand.buf, *win = bwin.buf, *loss = bloss.buf, *hold = bhold.buf; const signed char *dirs = bdirs.buf;
    Py_ssize_t nc = bcand.len / sizeof(int), n = bh.len / sizeof(double), k = 0, m = 0, cap = 0;
    PyObject *res = NULL, *open = NULL;
    int *ei = NULL, *xi = NULL; signed char *why = NULL, *sd = NULL; double *ep = NULL, *xp = NULL, *raw_ = NULL;
    int bad = i0 < 0 || i1 > n || bdirs.len < i1 || (win && bwin.len < (Py_ssize_t)(i1 * sizeof(int))) || (loss && bloss.len < (Py_ssize_t)(i1 * sizeof(int)))
              || (hold && bhold.len < (Py_ssize_t)(i1 * sizeof(int)));
    for (Py_ssize_t j = 0; !bad && j < nc; j++) bad = cand[j] < 0 || cand[j] >= n;
    if (bad) { PyErr_SetString(PyExc_ValueError, "scan buffers do not cover the range"); goto out; }
    cap = nc + 1;                                                /* at most one order per candidate bar */
    ei = malloc(cap * sizeof(int)); xi = malloc(cap * sizeof(int)); why = malloc(cap); sd = malloc(cap);
    ep = malloc(cap * sizeof(double)); xp = malloc(cap * sizeof(double)); raw_ = malloc(cap * sizeof(double));
    if (!ei || !xi || !why || !sd || !ep || !xp || !raw_) { PyErr_NoMemory(); goto out; }
    int is_open = 0, has_trail = 0, side = 0; Py_ssize_t oi = 0; long long tb = time_bars;
    double entry = 0, sl = 0, tp = 0, peak = 0, trail = 0;
    Py_BEGIN_ALLOW_THREADS
    Py_ssize_t i = i0;
    while (i < i1) {
        while (k < nc && cand[k] < i) k++;
        if (k >= nc || cand[k] >= i1) { cool = PMAX(0, cool - (long long)(i1 - i)); break; }
        Py_ssize_t j = cand[k];
        if (j > i) cool = PMAX(0, cool - (long long)(j - i));
        i = j + 1;
        if (cool > 0) { cool -= 1; continue; }
        side = dirs[j]; entry = C[j]; oi = j; peak = entry; has_trail = 0; is_open = 1;
        if (side > 0) { sl = entry * (1 - sl_frac); tp = entry * (1 + tp_frac); } else { sl = entry * (1 + sl_frac); tp = entry * (1 - tp_frac); }
        tb = hold && hold[j] ? hold[j] : time_bars;
        for (; i < i1; i++) {
            double high = H[i], low = L[i], close = C[i], px = close, stop; long long held = i - oi; int r = -1;
            if (side > 0) {
                stop = has_trail ? PMAX(sl, trail) : sl;
                if (low <= stop) { r = 0; px = PMIN(stop, O[i]); } else if (honor && high >= tp) { r = 1; px = tp; }
            } else {
                stop = has_trail ? PMIN(sl, trail) : sl;
                if (high >= stop) { r = 0; px = PMAX(stop, O[i]); } else if (honor && low <= tp) { r = 1; px = tp; }
            }
            if (r < 0) {
                if (side > 0) peak = PMAX(peak, high); else peak = PMIN(peak, low);
                if (trailing) {
                    if ((side > 0 ? (peak - entry) / entry : (entry - peak) / entry) >= arm) {
                        double t = fixed ? peak - side * entry * give : peak * (1 - side * give);
                        if (side > 0) { double was = has_trail ? trail : 0.0; if (was == 0.0) was = 0.0; trail = PMAX(was, t); }
                        else trail = has_trail ? PMIN(trail, t) : t;
                        has_trail = 1;
                    }
                    if (has_trail && (side > 0 ? close <= trail : close >= trail)) { r = 0; px = on_close ? close : trail; }
                }
            }
            if (r < 0 && held >= tb && !(has_trail && armed_free)) { r = 2; px = close; }
            if (r < 0 && held >= scratch_bars && (close - entry) / entry * side >= scratch_min) { r = 3; px = close; }
            if (r >= 0) {
                double raw = (px - entry) / entry * side;
                ei[m] = (int)oi; xi[m] = (int)i; why[m] = (signed char)r; sd[m] = (signed char)side; ep[m] = entry; xp[m] = px; raw_[m] = raw; m++;
                long long rest = raw - cost > 0 ? (win ? win[i] : pause_win) : (loss ? loss[i] : pause_loss);
                cool = PMAX(cooldown, rest); cool = PMAX(cool, 0);
                is_open = 0; i++;
                break;
            }
        }
    }
    Py_END_ALLOW_THREADS
    if (is_open) {
        PyObject *t = has_trail ? PyFloat_FromDouble(trail) : Py_NewRef(Py_None);
        open = Py_BuildValue("(iddddnNL)", side, entry, sl, tp, peak, oi, t, tb);
    } else open = Py_NewRef(Py_None);
    if (!open) goto out;
    res = Py_BuildValue("(ny#y#y#y#y#y#y#NL)", m, ei, m * (Py_ssize_t)sizeof(int), xi, m * (Py_ssize_t)sizeof(int), why, m, sd, m, ep, m * (Py_ssize_t)sizeof(double),
                        xp, m * (Py_ssize_t)sizeof(double), raw_, m * (Py_ssize_t)sizeof(double), open, cool);
out:
    free(ei); free(xi); free(why); free(sd); free(ep); free(xp); free(raw_);
    PyBuffer_Release(&bo); PyBuffer_Release(&bh); PyBuffer_Release(&bl); PyBuffer_Release(&bc); PyBuffer_Release(&bcand); PyBuffer_Release(&bdirs);
    if (bwin.obj) PyBuffer_Release(&bwin);
    if (bloss.obj) PyBuffer_Release(&bloss);
    if (bhold.obj) PyBuffer_Release(&bhold);
    return res;
}

static double pf_of(double g, double l, Py_ssize_t n) { return l > 0 ? g / l : (g > 0 ? 99.0 : (n > 0 ? 1.0 : 0.0)); }
/* hold_choice_at at base + i x step for i = 0 .. n: the chosen candidate's index per bar, as int32 bytes. cands: [(exit times, gain prefix, loss prefix)] */
static PyObject *py_choices(PyObject *self, PyObject *args) {
    PyObject *cands, *out = NULL; double base, step, margin, lookback; Py_ssize_t n, max_n, min_n;
    if (!PyArg_ParseTuple(args, "Oddnnndd", &cands, &base, &step, &n, &max_n, &min_n, &margin, &lookback)) return NULL;
    if (!PyList_CheckExact(cands) || n < 0) Py_RETURN_NONE;
    Py_ssize_t m = PyList_GET_SIZE(cands);
    double **v = PyMem_Calloc(3 * m + 1, sizeof(double *)); Py_ssize_t *len = PyMem_Calloc(3 * m + 1, sizeof(Py_ssize_t));
    if (!v || !len) { PyErr_NoMemory(); goto done; }
    for (Py_ssize_t c = 0; c < m; c++) {
        PyObject *t = PyList_GET_ITEM(cands, c);
        if (!PyTuple_CheckExact(t) || PyTuple_GET_SIZE(t) != 3) { out = none_or_error(); goto done; }
        for (int k = 0; k < 3; k++) if (!(v[3 * c + k] = floats(PyTuple_GET_ITEM(t, k), &len[3 * c + k]))) { out = none_or_error(); goto done; }
        if (len[3 * c + 1] != len[3 * c] + 1 || len[3 * c + 2] != len[3 * c] + 1) { out = none_or_error(); goto done; }
    }
    out = PyBytes_FromStringAndSize(NULL, (n + 1) * sizeof(int));
    if (!out) goto done;
    int *pick = (int *)PyBytes_AS_STRING(out);
    Py_ssize_t *e = PyMem_Calloc(2 * m + 1, sizeof(Py_ssize_t)), *s = e ? e + m : NULL;
    if (!e) { Py_CLEAR(out); PyErr_NoMemory(); goto done; }
    for (Py_ssize_t i = 0; i <= n; i++) {
        double t = base + i * step, ref = 0, best_pf = 0; int best = 0;
        for (Py_ssize_t c = 0; c < m; c++) {
            const double *ts = v[3 * c], *g = v[3 * c + 1], *l = v[3 * c + 2];
            while (e[c] < len[3 * c] && ts[e[c]] < t) e[c]++;
            while (s[c] < len[3 * c] && ts[s[c]] < t - lookback) s[c]++;
            Py_ssize_t lo = PMAX(e[c] - max_n, 0); lo = PMAX(lo, s[c]);
            Py_ssize_t cnt = e[c] - lo;
            double pf = pf_of(g[e[c]] - g[lo], l[e[c]] - l[lo], cnt);
            if (!c) { ref = best_pf = pf; continue; }
            if (cnt >= min_n && pf > best_pf && pf >= ref * margin) { best = (int)c; best_pf = pf; }
        }
        pick[i] = best;
    }
    PyMem_Free(e);
done:
    if (v) for (Py_ssize_t c = 0; c < 3 * m; c++) PyMem_Free(v[c]);
    PyMem_Free(v); PyMem_Free(len);
    return out;
}

/* ---- stage_grid ---- */
/* StageHistory.evaluate for a history with Auto floors (and, with streams, everything it reports along the picked path). Stateless: the arguments hold the whole
 * input; only finished floor fits are kept, in one table keyed by 128 bits over every value the fit reads. */
enum { POSITIVE, NEGATIVE, PF, RISK };
#define NEG_EPS 1e-12
#define STAGE_N 4
typedef struct Chunk { struct Chunk *next; size_t used, size; } Chunk;
typedef struct { Chunk *head; int failed; } Arena;
static void *take(Arena *a, size_t n) {                          /* zeroed memory that lives until the end of the call */
    n = (n + 15) & ~(size_t)15;
    if (!a->head || a->head->used + n > a->head->size) {
        size_t size = n > 65536 - sizeof(Chunk) ? n : 65536 - sizeof(Chunk);
        Chunk *c = calloc(1, sizeof(Chunk) + size + 16);
        if (!c) { a->failed = 1; return NULL; }
        c->size = size; c->next = a->head; a->head = c;
    }
    void *p = (char *)(((uintptr_t)(a->head + 1) + 15) & ~(uintptr_t)15) + a->head->used;
    a->head->used += n;
    return p;
}
static void drop(Arena *a) { while (a->head) { Chunk *c = a->head; a->head = c->next; free(c); } }

typedef struct { long count; double gain, loss; } Ev;
typedef struct Block { int size, offset, kind, tested, ok, floored; long long at; double floor; uint64_t *mask; Ev ev; uint8_t *seen; } Block;
typedef struct {
    int n, depth, capped, sign, slots, used;
    int *ids, *neg, *pos, *lo, *hi;
    double *t, *v, *e, *g, *l;
    uint64_t *h1, *h2, hash;
    Block **blocks; int *back;
    struct Walk *walks;                                          /* the walks that started on this tape */
} Tape;
typedef struct { int lng, shrt, last, last_neg, short_neg; } Win;
typedef struct { int depth, lng, start, count; } Rules;
typedef struct { long evaluated, full, qualified, neg_short, neg_last, orders; double gain, loss; long all_orders; double all_gain, all_loss; long requested, available; int usable, missing, seen; } Count;
typedef struct Walk { Tape *tape; int depth, lng, path_n, path[STAGE_N]; Ev ev; Count counts[STAGE_N]; struct Walk *next; } Walk;
typedef struct {
    Arena mem;
    const Rules *rules; int rules_n; const Win *wins;
    double now, lookback, increase, cap, base_cap, max_dd, consistency, tolerance, factor, train_s, refit_s;
    double block_pf;                                             /* what a part of a window asks; 0 = the Set's floor */
    int has_base_cap, risk, minimum, every, max_obs, floors_n[STAGE_N];
    double fallback[STAGE_N], *floors[STAGE_N];
    const double *cands; int cands_n;
    Tape **tapes; int tapes_n, tapes_cap;                        /* open addressing by a tape's hash: one call can build ten thousands of tapes */
    uint64_t *base_mask; int streams; uint64_t seed1, seed2;
} Ctx;
typedef struct { uint64_t a, b; double v; } Fit;
#define FITS (1u << 20)             /* 24 MB, touched as used: thousands of Sets share it */
static Fit fits[FITS];

static double fsum(const double *v, int n, int sign) {           /* math.fsum of the results of one sign, losses as positive numbers; sign 0 = of all */
    double p[80], hi = 0, lo = 0; int m = 0;
    for (int i = 0; i < n; i++) {
        double x = v[i];
        if (sign > 0 ? !(x > 0) : sign < 0 ? !(x < 0) : 0) continue;
        if (sign < 0) x = -x;
        int k = 0;
        for (int j = 0; j < m; j++) {
            double y = p[j];
            if (fabs(x) < fabs(y)) { double t = x; x = y; y = t; }
            hi = x + y; { volatile double yr = hi - x; lo = y - yr; }
            if (lo != 0.0) p[k++] = lo;
            x = hi;
        }
        m = k;
        if (x != 0.0 && m < 80) p[m++] = x;
    }
    if (!m) return 0.0;
    hi = p[--m];
    while (m > 0) {
        double x = hi, y = p[--m]; hi = x + y; { volatile double yr = hi - x; lo = y - yr; }
        if (lo != 0.0) break;
    }
    if (m > 0 && ((lo < 0.0 && p[m - 1] < 0.0) || (lo > 0.0 && p[m - 1] > 0.0))) {
        double y = lo * 2.0; volatile double x = hi + y; volatile double yr = x - hi;
        if (y == yr) hi = x;
    }
    return hi;
}
static double round_to(double x, int digits) {                   /* Python's round(x, digits) */
    if (x == 0 || !isfinite(x)) return x;
    char *s = PyOS_double_to_string(x, 'f', digits, 0, NULL);
    if (!s) return x;
    double r = PyOS_string_to_double(s, NULL, NULL);
    PyMem_Free(s);
    return r;
}
static int close_to(double a, double b) {                        /* math.isclose(a, b, rel_tol=1e-8) */
    if (a == b) return 1;
    if (isinf(a) || isinf(b)) return 0;
    double d = fabs(b - a);
    return d <= fabs(1e-8 * b) || d <= fabs(1e-8 * a) || d <= 0.0;
}
static int left_of(const double *a, int n, double x) { int lo = 0, hi = n; while (lo < hi) { int mid = (lo + hi) / 2; if (a[mid] < x) lo = mid + 1; else hi = mid; } return lo; }
static inline int near_left(const double *a, int n, double x, int at) { while (at < n && a[at] < x) at++; while (at > 0 && !(a[at - 1] < x)) at--; return at; }   /* left_of from a guess: neighbouring orders look close by */
static inline uint64_t bits_of(double x) { uint64_t u; memcpy(&u, &x, 8); return u; }
static inline uint64_t mix(uint64_t h, uint64_t x, uint64_t k) { h = (h ^ x) * k; return h ^ (h >> 29) ^ (h >> 47); }
#define K1 0x9E3779B97F4A7C15ull
#define K2 0xC2B2AE3D27D4EB4Full

static double stage_floor(double base, int depth, double increase, double cap) {
    double f = base;
    for (int i = 0; i < (increase > 0 ? depth : 0); i++) { double r = round_to(1.0 + (f - 1.0) * (1.0 + increase) + 2.220446049250313e-16, 4); f = PMAX(f, r); }
    cap = PMAX(base, cap);
    return PMIN(f, cap);
}
static void seat(Tape **at, int cap, Tape *t) { unsigned h = (unsigned)(t->hash >> 20) & (cap - 1); while (at[h]) h = (h + 1) & (cap - 1); at[h] = t; }
static Tape *tape_new(Ctx *x, const Tape *from, const int *rows, int n, int depth, int capped, uint64_t hash) {
    Tape *t = take(&x->mem, sizeof(Tape));                       /* rows: positions in `from` */
    if (!t) return NULL;
    t->n = n; t->depth = depth; t->capped = capped; t->hash = hash;
    t->ids = take(&x->mem, n * sizeof(int) + 8); t->t = take(&x->mem, (5 * n + 2) * sizeof(double)); t->neg = take(&x->mem, 2 * (n + 1) * sizeof(int));
    if (x->mem.failed) return NULL;
    t->v = t->t + n; t->e = t->v + n; t->g = t->e + n; t->l = t->g + n + 1; t->pos = t->neg + n + 1;
    int up = n > 0, down = n > 0;
    for (int i = 0; i < n; i++) {
        int r = rows[i]; double v = from->v[r];
        t->ids[i] = from->ids[r]; t->t[i] = from->t[r]; t->e[i] = from->e[r]; t->v[i] = v;
        t->g[i + 1] = t->g[i] + (v < 0.0 ? 0.0 : v); t->l[i + 1] = t->l[i] + (0.0 > -v ? 0.0 : -v);
        t->neg[i + 1] = t->neg[i] + (v < 0); t->pos[i + 1] = t->pos[i] + (v > 0);
        up &= v > NEG_EPS; down &= v < -NEG_EPS;
    }
    t->sign = up ? 1 : down ? -1 : 0;
    if (2 * x->tapes_n >= x->tapes_cap) {
        int cap = x->tapes_cap ? 2 * x->tapes_cap : 64; Tape **more = take(&x->mem, cap * sizeof(Tape *));
        if (!more) return NULL;
        for (int i = 0; i < x->tapes_cap; i++) if (x->tapes[i]) seat(more, cap, x->tapes[i]);
        x->tapes = more; x->tapes_cap = cap;
    }
    seat(x->tapes, x->tapes_cap, t); x->tapes_n++;
    return t;
}
static int decisions(Ctx *x, Tape *t) {                          /* the closes each entry could see */
    if (t->lo) return 1;
    int *lo = take(&x->mem, 2 * (t->n + 1) * sizeof(int));
    if (!lo) return 0;
    t->hi = lo + t->n + 1;
    for (int i = 0, a = 0, b = 0; i < t->n; i++) { lo[i] = a = near_left(t->t, t->n, t->e[i] - x->lookback, a); t->hi[i] = b = near_left(t->t, t->n, t->e[i], b); }
    t->lo = lo;
    return 1;
}
static Block *block_of(Ctx *x, Tape *t, int size, int offset, int kind) {
    if (2 * t->used >= t->slots) {
        int slots = t->slots ? 2 * t->slots : 64; Block **more = take(&x->mem, slots * sizeof(Block *));
        if (!more) return NULL;
        for (int i = 0; i < t->slots; i++) {
            Block *b = t->blocks[i]; if (!b) continue;
            unsigned h = (b->size * 131u + b->offset * 17u + b->kind) & (slots - 1);
            while (more[h]) h = (h + 1) & (slots - 1);
            more[h] = b;
        }
        t->blocks = more; t->slots = slots;
    }
    unsigned h = (size * 131u + offset * 17u + kind) & (t->slots - 1);
    for (Block *b; (b = t->blocks[h]); h = (h + 1) & (t->slots - 1)) if (b->size == size && b->offset == offset && b->kind == kind) return b;
    Block *b = take(&x->mem, sizeof(Block));
    if (!b) return NULL;
    b->size = size; b->offset = offset; b->kind = kind; t->blocks[h] = b; t->used++;
    return b;
}
static Ev evidence(const Tape *t, int size, int end) {
    int start = end - size;
    double gain = t->g[end] - t->g[start], loss = t->l[end] - t->l[start];
    if (t->l[end] > 0 && loss <= 1e-10 * t->l[end]) loss = t->neg[end] != t->neg[start] ? fsum(t->v + start, size, -1) : 0.0;
    if (t->g[end] > 0 && gain <= 1e-10 * t->g[end]) gain = t->pos[end] != t->pos[start] ? fsum(t->v + start, size, 1) : 0.0;
    return (Ev){size, gain, loss};
}
static int reach(double pf, const double *floors, int m) {       /* bisect_right: how many of the ascending floors this PF passes */
    int lo = 0, hi = m; double p = pf + 1e-12;
    while (lo < hi) { int mid = (lo + hi) / 2; if (p < floors[mid]) hi = mid; else lo = mid + 1; }
    return lo;
}
static void outcomes(const uint8_t *hit, const double *net, int n, int m, double (*out)[3]) {
    double sum[130][3];                                          /* slot 0 takes the orders under every floor and is not read */
    memset(sum, 0, (m + 1) * sizeof(*sum));
    for (int i = 0; i < n; i++) { double *b = sum[hit[i]], v = net[i]; b[0] += 1; b[1] += PMAX(0.0, v); b[2] += PMAX(0.0, -v); }
    memcpy(out, sum + 1, m * sizeof(*out));
    double c = 0, g = 0.0, l = 0.0;
    for (int i = m - 1; i >= 0; i--) { c += out[i][0]; g += out[i][1]; l += out[i][2]; out[i][0] = c; out[i][1] = g; out[i][2] = l; }
}
static double fit(Ctx *x, const uint8_t *hit, const double *net, int n, int depth) { /* auto_set_pf.fit, the fallback when nothing is learned */
    double fallback = x->fallback[depth], (*first)[3], (*second)[3], score_f = 0.0, bs = 0, bc = 0, bf = 0; const double *floors = x->floors[depth];
    int least = (x->minimum + 1) / 2 > 3 ? (x->minimum + 1) / 2 : 3, m = x->floors_n[depth], have = 0;
    if (n < 2 * least) return fallback;
    double buf[2 * 128][3];
    first = buf; second = buf + 128;
    outcomes(hit, net, n / 2, m, first); outcomes(hit + n / 2, net + n / 2, n - n / 2, m, second);
    for (int i = 0; i < m; i++) {
        if (PMIN(first[i][0], second[i][0]) < least) continue;
        double est[2];
        for (int k = 0; k < 2; k++) {
            double *o = k ? second[i] : first[i], q = o[2] > 0 ? o[1] / o[2] : 0;
            q = o[2] > 0 ? PMIN(5.0, q) : (o[1] > 0 ? 5.0 : 0.0);
            est[k] = (q - 1) * o[0] / (o[0] + x->minimum);
        }
        double score = PMIN(est[0], est[1]), count = first[i][0] + second[i][0];
        if (score <= 0) continue;
        if (x->factor > 0) score *= pow(count / n, x->factor);
        if (floors[i] == fallback) score_f = score;
        if (!have || score > bs || (score == bs && (count > bc || (count == bc && -floors[i] > -bf)))) { have = 1; bs = score; bc = count; bf = floors[i]; }
    }
    return !have || bs <= score_f * (1 + x->tolerance) + 1e-12 ? fallback : bf;
}
#define R1 0xD6E8FEB86659FD93ull
#define R2 0xA0761D6478BD642Full
#define POWERS 8192
static void powers(int n, uint64_t *a, uint64_t *b) {            /* R1^n, R2^n */
    static uint64_t p[POWERS][2]; static int have;
    if (!have) { p[0][0] = p[0][1] = 1; for (int i = 1; i < POWERS; i++) { p[i][0] = p[i - 1][0] * R1; p[i][1] = p[i - 1][1] * R2; } have = 1; }
    *a = p[n & (POWERS - 1)][0]; *b = p[n & (POWERS - 1)][1];
    for (n /= POWERS; n > 0; n--) { *a *= p[POWERS - 1][0] * R1; *b *= p[POWERS - 1][1] * R2; }
}
static double floor_raw(Ctx *x, Tape *t, Block *b, double when) {
    int base = b->size + b->offset + x->minimum, first, stop; long long at; double fallback = x->fallback[t->depth];
    if (t->sign || b->size == 1 || t->n < base) return fallback;
    if (x->every) {
        stop = left_of(t->t, t->n, when);
        if (stop < base) return fallback;
        stop = base + (stop - base) / x->every * x->every; at = stop;
        if (b->floored && b->at == at) return b->floor;
        first = left_of(t->t, t->n, t->t[stop - 1] - x->train_s);
    } else {
        double upper = floor(when / x->refit_s) * x->refit_s; at = (long long)upper;
        if (b->floored && b->at == at) return b->floor;
        first = left_of(t->t, t->n, upper - x->train_s); stop = left_of(t->t, t->n, upper);
    }
    first = PMAX(first, b->size + b->offset);
    int room = x->max_obs > 2 * x->minimum ? x->max_obs : 2 * x->minimum;
    first = PMAX(first, stop - room);
    double value = fallback;
    if (stop - first >= x->minimum) {
        if (!decisions(x, t)) return fallback;
        if (!t->h1) {                                            /* rolling hashes of the rows, so any stretch of a tape has its own key in O(1) */
            uint64_t *h = take(&x->mem, 2 * (t->n + 1) * sizeof(uint64_t)); int *reach_back = take(&x->mem, (t->n + 1) * sizeof(int));
            if (!h || !reach_back) return fallback;
            t->h2 = h + t->n + 1;
            for (int i = 0; i < t->n; i++) {
                uint64_t a = bits_of(t->t[i]), c = bits_of(t->e[i]), d = bits_of(t->v[i]);
                h[i + 1] = h[i] * R1 + mix(mix(mix(K2, a, K1), c, K1), d, K1); t->h2[i + 1] = t->h2[i] * R2 + mix(mix(mix(K1, a, K2), c, K2), d, K2);
            }
            reach_back[t->n] = t->n;                             /* the oldest row any order from here on reads */
            for (int i = t->n - 1; i >= 0; i--) reach_back[i] = PMIN(t->lo[i], reach_back[i + 1]);
            t->back = reach_back; t->h1 = h;
        }
        /* The key covers what the fit reads and nothing else: a history that lost older orders at its front finds its earlier fits again. */
        int from = PMIN(t->back[first], first), len = stop - from; uint64_t p1, p2;
        powers(len, &p1, &p2);
        uint64_t q = (uint64_t)b->size << 40 | (uint64_t)b->offset << 20 | (uint64_t)b->kind, r = (uint64_t)(first - from) << 32 | (uint64_t)len, w = bits_of(fallback);
        uint64_t k1 = mix(mix(mix(mix(x->seed1, t->h1[stop] - t->h1[from] * p1, K1), q, K1), r, K1), w, K1);
        uint64_t k2 = mix(mix(mix(mix(x->seed2, t->h2[stop] - t->h2[from] * p2, K2), q, K2), r, K2), w, K2);
        Fit *f = &fits[k1 & (FITS - 1)];
        if (f->a == k1 && f->b == k2) value = f->v;
        else {
            double few[256], *net = few; uint8_t some[256], *hit = some; int m = 0;
            if (stop - first > 256) { net = take(&x->mem, (stop - first) * (sizeof(double) + 1)); hit = (uint8_t *)(net + (stop - first)); }
            if (!b->seen) b->seen = take(&x->mem, t->n + 1);
            if (!net || !b->seen) return fallback;
            for (int i = first; i < stop; i++) {
                int seen = b->seen[i];                           /* what an order's own window shows never changes: read once per call, 1 = no evidence, 2 + floors passed */
                if (!seen) {
                    int hi = t->hi[i] - b->offset; seen = 1;
                    if (hi - t->lo[i] >= b->size) {
                        Ev ev = evidence(t, b->size, hi); double g = ev.gain, l = ev.loss;
                        if (b->kind == NEGATIVE) { g = ev.loss; l = ev.gain; }
                        if (g > 0 && (b->kind > NEGATIVE || g - l > NEG_EPS)) seen = 2 + reach(l > 0 ? g / l : INFINITY, x->floors[t->depth], x->floors_n[t->depth]);
                    }
                    b->seen[i] = seen;
                }
                if (seen > 1) { hit[m] = seen - 2; net[m++] = t->v[i]; }
            }
            value = fit(x, hit, net, m, t->depth);
            f->a = k1; f->b = k2; f->v = value;
        }
    }
    b->floored = 1; b->at = at; b->floor = value;
    return value;
}
static int is_part(const Ctx *x, const Block *b) { return x->block_pf > 0 && (b->offset || b->kind != PF); }
static int capped(const Ctx *x, const Tape *t, const Block *b) { return t->capped && x->has_base_cap && b->kind != NEGATIVE; }   /* a negative window asks how clearly a stretch lost: no cap */
static double floor_of(Ctx *x, Tape *t, Block *b, double when) {
    double v = is_part(x, b) ? x->block_pf : floor_raw(x, t, b, when);
    return capped(x, t, b) ? PMIN(v, x->base_cap) : v;
}
static int risk_ok(const Ctx *x, const Tape *t, double entry, int e, int s) {
    if (x->risk == 0) return 1;
    if (x->risk == 2) return 0;
    if (x->consistency > 0) {
        int h = s + (e - s) / 2;
        double a = pf_of(t->g[h] - t->g[s], t->l[h] - t->l[s], h - s), b = pf_of(t->g[e] - t->g[h], t->l[e] - t->l[h], e - h);
        if (PMIN(a, b) + 1e-9 < x->consistency) return 0;
    }
    if (e <= s || entry - t->t[s] < x->max_dd) return 1;
    double eq = 0, peak = 0, peak_t = t->t[s], most = 0; int in = 0;
    for (int k = s; k < e; k++) {
        eq += t->v[k];
        if (eq >= peak - 1e-12) {
            if (in) { double d = t->t[k] - peak_t; most = PMAX(most, d); in = 0; }
            peak = PMAX(peak, eq); peak_t = t->t[k];
        } else in = 1;
    }
    if (in) { double d = entry - peak_t; most = PMAX(most, d); }
    return most < x->max_dd;
}
/* A learned floor is one of the stage's candidates, so most orders need no fit: below the lowest candidate every floor refuses, above the highest every one
 * admits. -1 = refused, 1 = admitted, 0 = the floor decides (a margin wider than close_to's keeps the exact comparison for everything near a floor). */
static int settled(const Ctx *x, const Tape *t, const Block *b, double gain, double loss) {
    const double *f = x->floors[t->depth]; double low = f[0], high = f[x->floors_n[t->depth] - 1];
    if (is_part(x, b)) low = high = x->block_pf;
    if (capped(x, t, b)) { low = PMIN(low, x->base_cap); high = PMIN(high, x->base_cap); }
    return gain < loss * low * (1 - 1e-7) ? -1 : gain > loss * high * (1 + 1e-7) ? 1 : 0;
}
static int test(Ctx *x, Tape *t, Block *b, int end, double entry, Ev *out) {
    Ev ev = evidence(t, b->size, end); double gain = ev.gain, loss = ev.loss; const double *v = t->v + end - b->size;
    if (b->kind <= NEGATIVE) {
        double net = gain - loss, big = PMAX(gain, loss);
        if (fabs(fabs(net) - NEG_EPS) <= 1e-8 * big) net = fsum(v, b->size, 0);
        if (b->kind == NEGATIVE) { net = -net; gain = ev.loss; loss = ev.gain; }
        if (net <= NEG_EPS) return 0;
        int known = loss > 0 ? settled(x, t, b, gain, loss) : 1;
        if (known < 0) return 0;
        if (!known) {
            double f = floor_of(x, t, b, entry);
            if (close_to(gain, loss * f)) {
                double up = fsum(v, b->size, 1), down = fsum(v, b->size, -1);
                gain = b->kind == POSITIVE ? up : down; loss = b->kind == POSITIVE ? down : up; ev = (Ev){b->size, up, down};
            }
            if (gain < loss * f) return 0;
        }
        *out = ev;
        return 1;
    }
    int known = loss > 0 ? settled(x, t, b, gain, loss) : 1;
    if (known < 0) return 0;
    if (!known) {
        double f = floor_of(x, t, b, entry);
        if (close_to(gain, loss * f)) { gain = fsum(v, b->size, 1); loss = fsum(v, b->size, -1); ev = (Ev){b->size, gain, loss}; }
        if (gain < loss * f) return 0;
    } else if (loss <= 0 && gain <= 0) return 0;
    if (b->kind == RISK && !risk_ok(x, t, entry, end, end - b->size)) return 0;
    *out = ev;
    return 1;
}
static int narrow(Ctx *x, Tape *t, uint64_t *m, int size, int offset, int kind) { /* keeps the entries this window admits; one that another window refused is not asked */
    if (!size) return 1;                                         /* a block that is off asks nothing */
    Block *b = block_of(x, t, size, offset, kind); int words = (t->n + 63) / 64;
    if (!b || !decisions(x, t)) return 0;
    if (!b->mask && !(b->mask = take(&x->mem, 2 * (words + 1) * sizeof(uint64_t)))) return 0;
    uint64_t *asked = b->mask + words + 1; Ev ev;
    for (int w = 0; w < words; w++) {
        for (uint64_t open = m[w] & ~asked[w]; open; open &= open - 1) {
            int i = w * 64 + __builtin_ctzll(open), end = t->hi[i] - offset;
            if (end - t->lo[i] >= size && test(x, t, b, end, t->e[i], &ev)) b->mask[w] |= open & -open;
        }
        asked[w] |= m[w]; m[w] &= b->mask[w];
    }
    return 1;
}
static uint64_t *child_mask(Ctx *x, Tape *t, const Win *w, int depth) {
    int words = (t->n + 63) / 64; uint64_t *m = take(&x->mem, (words + 1) * sizeof(uint64_t));
    if (!m) return NULL;
    for (int i = 0; i < t->n; i++) m[i >> 6] |= 1ull << (i & 63);
    if (!narrow(x, t, m, w->last, 0, w->last_neg ? NEGATIVE : POSITIVE) || !narrow(x, t, m, w->shrt, w->last, w->short_neg ? NEGATIVE : PF)
        || !narrow(x, t, m, w->lng + w->shrt + w->last, 0, PF) || (w->lng && !narrow(x, t, m, w->lng, w->last + w->shrt, depth ? PF : RISK))) return NULL;
    return x->mem.failed ? NULL : m;
}
static Tape *child_of(Ctx *x, Tape *t, const uint64_t *mask) {
    int n = 0, words = (t->n + 63) / 64;
    for (int i = 0; i < words; i++) n += __builtin_popcountll(mask[i]);
    int staged = x->increase > 0, depth = staged ? t->depth + 1 : 0;
    if (n == t->n && !(t->capped && x->has_base_cap) && !staged) return t;
    int *rows = take(&x->mem, n * sizeof(int) + 8), k = 0; uint64_t h = 0;
    if (!rows) return NULL;
    for (int i = 0; i < words; i++) for (uint64_t b = mask[i]; b; b &= b - 1) { rows[k] = i * 64 + __builtin_ctzll(b); h = mix(h, t->ids[rows[k]], K1); k++; }
    unsigned at = (unsigned)(h >> 20) & (x->tapes_cap - 1);
    for (Tape *o; (o = x->tapes[at]); at = (at + 1) & (x->tapes_cap - 1)) {
        int same = o->n == n && o->hash == h && o->depth == depth && !o->capped;
        for (int j = 0; same && j < n; j++) same = o->ids[j] == t->ids[rows[j]];
        if (same) return o;
    }
    return tape_new(x, t, rows, n, depth, 0, h);
}
static double rank_of(Ev e) {
    double p = e.loss > 0 ? e.gain / e.loss : (e.gain > 0 ? 99.0 : 0.0);
    return round_to((PMIN(5.0, p) - 1) * e.count / (20 + e.count), 12);
}
static const Rules *rules_of(const Ctx *x, int depth, int lng) {
    for (int i = 0; i < x->rules_n; i++) if (x->rules[i].depth == depth && x->rules[i].lng == lng) return x->rules + i;
    return NULL;
}
static Walk *walk(Ctx *x, int depth, Tape *t, int lng) {
    for (Walk *w = t->walks; w; w = w->next) if (w->depth == depth && w->lng == lng) return w;
    Walk *res = take(&x->mem, sizeof(Walk)); const Rules *rs = rules_of(x, depth, lng);
    if (!res || !rs) { x->mem.failed = 1; return NULL; }
    res->tape = t; res->depth = depth; res->lng = lng;
    Count *c = res->counts; c->evaluated = rs->count;
    int start = left_of(t->t, t->n, x->now - x->lookback), end = left_of(t->t, t->n, x->now), size = end - start, words = (t->n + 63) / 64, stage = 0;
    Ev all = evidence(t, size, end); c->all_orders = all.count; c->all_gain = all.gain; c->all_loss = all.loss;    /* the stage's own Set, before any lane judged it */
    int least = rs->count ? INT_MAX : 0, most = 0;              /* coverage of the lanes' windows (StageCount.observe) */
    for (int i = 0; i < rs->count; i++) { const Win *w = x->wins + rs->start + i; int need = w->lng + w->shrt + w->last; least = PMIN(least, need); most = PMAX(most, need); }
    if (rs->count) { c->usable = PMIN(size, most); c->missing = PMAX(0, least - size); c->seen = 1; }
    for (int i = 0; i < rs->count; i++) { const Win *w = x->wins + rs->start + i; int need = w->lng + w->shrt + w->last; c->requested += need; c->available += PMIN(need, c->usable); }
    double rank = 0.0; long count = 0;                           /* picked key: (stage, (rank, count)) */
    struct Path { int lng, first; long copies; uint64_t *mask; } *paths = take(&x->mem, rs->count * sizeof(*paths) + 8); int paths_n = 0;
    if (!paths) return NULL;
    for (int i = 0; i < rs->count; i++) {
        const Win *w = x->wins + rs->start + i; int need = w->lng + w->shrt + w->last, ok = 1; Block *b = NULL;
        if (size < need) continue;
        c->full++;
        int parts[4][3] = {{w->last, 0, w->last_neg ? NEGATIVE : POSITIVE}, {w->shrt, w->last, w->short_neg ? NEGATIVE : PF},
                           {w->lng, w->shrt + w->last, depth ? PF : RISK}, {need, 0, PF}};
        for (int k = 0; ok && k < 4; k++) {
            if (!parts[k][0]) continue;
            if (!(b = block_of(x, t, parts[k][0], parts[k][1], parts[k][2]))) return NULL;
            if (!b->tested) { b->ok = test(x, t, b, end - b->offset, x->now, &b->ev); b->tested = 1; }
            ok = b->ok;
        }
        if (!ok) continue;
        c->qualified++; c->neg_short += w->short_neg; c->neg_last += w->last_neg; c->orders += b->ev.count; c->gain += b->ev.gain; c->loss += b->ev.loss;
        if (depth == STAGE_N - 1) {
            double r = rank_of(b->ev);
            if (1 > stage || r > rank || (r == rank && b->ev.count > count)) { stage = 1; rank = r; count = b->ev.count; res->path_n = 1; res->path[0] = i; res->ev = b->ev; }
            continue;
        }
        uint64_t *m = child_mask(x, t, w, depth); int key = depth ? lng : w->lng, p = 0;
        if (!m) return NULL;
        while (p < paths_n && !(paths[p].lng == key && !memcmp(paths[p].mask, m, words * sizeof(uint64_t)))) p++;
        if (p == paths_n) { paths[p].lng = key; paths[p].first = i; paths[p].mask = m; paths_n++; }
        paths[p].copies++;
    }
    for (int p = 0; p < paths_n; p++) {
        if (x->streams && !depth) for (int i = 0; i < words; i++) x->base_mask[i] |= paths[p].mask[i];
        Tape *kid = child_of(x, t, paths[p].mask);
        Walk *n = kid ? walk(x, depth + 1, kid, paths[p].lng) : NULL;
        if (!n) return NULL;
        for (int d = 0; d < STAGE_N - 1 - depth; d++) {
            Count *a = c + 1 + d, *b = n->counts + d; long k = paths[p].copies;
            a->evaluated += b->evaluated * k; a->full += b->full * k; a->qualified += b->qualified * k; a->neg_short += b->neg_short * k;
            a->neg_last += b->neg_last * k; a->orders += b->orders * k; a->gain += b->gain * k; a->loss += b->loss * k;
            a->all_orders += b->all_orders * k; a->all_gain += b->all_gain * k; a->all_loss += b->all_loss * k;
            a->requested += b->requested * k; a->available += b->available * k; a->usable = PMAX(a->usable, b->usable);
            if (b->seen) { a->missing = a->seen ? PMIN(a->missing, b->missing) : b->missing; a->seen = 1; }
        }
        double r = rank_of(n->ev); int s = 1 + n->path_n;
        if (s > stage || (s == stage && (r > rank || (r == rank && n->ev.count > count)))) {
            stage = s; rank = r; count = n->ev.count; res->ev = n->ev; res->path_n = s; res->path[0] = paths[p].first;
            memcpy(res->path + 1, n->path, (STAGE_N - 1) * sizeof(int));
        }
    }
    res->next = t->walks; t->walks = res;
    return res;
}
static double dd_until(const Ctx *x, const Tape *t) {            /* StageHistory._dd_until: the first instant an open drawdown can change a Base risk block */
    const Rules *rs = rules_of(x, 0, 0); double next = INFINITY; int end = left_of(t->t, t->n, x->now), seen[64], seen_n = 0;
    for (int i = 0; i < rs->count; i++) {
        const Win *w = x->wins + rs->start + i; int off = w->shrt + w->last, id = w->lng * 256 + off, dup = 0, e = end - off, s = e - w->lng;
        for (int k = 0; k < seen_n; k++) dup |= seen[k] == id;
        if (!w->lng || dup) continue;
        if (seen_n < 64) seen[seen_n++] = id;
        if (s < 0 || e <= s) continue;
        double until = INFINITY;
        if (x->now - t->t[s] < x->max_dd) until = t->t[s] + x->max_dd;
        else {
            double eq = 0, peak = 0, peak_t = t->t[s], most = 0; int in = 0;
            for (int k = s; k < e; k++) {
                eq += t->v[k];
                if (eq >= peak - 1e-12) {
                    if (in) { double d = t->t[k] - peak_t; most = PMAX(most, d); in = 0; }
                    peak = PMAX(peak, eq); peak_t = t->t[k];
                } else in = 1;
            }
            double open = most;
            if (in) { double d = x->now - peak_t; open = PMAX(most, d); }
            if (open < x->max_dd && in) until = peak_t + x->max_dd;
        }
        next = PMIN(next, until);
    }
    return next;
}
static PyObject *ids_list(const Tape *t, int from, int to) {
    PyObject *out = PyTuple_New(to > from ? to - from : 0);
    for (int i = from; out && i < to; i++) { PyObject *v = PyLong_FromLong(t->ids[i]); if (!v) { Py_CLEAR(out); break; } PyTuple_SET_ITEM(out, i - from, v); }
    return out;
}
#define EV(e) (e).count, (e).gain, (e).loss
static PyObject *along_path(Ctx *x, Tape *root, const Walk *r, int limit) { /* ([(row ids, evidence, 3 blocks, 4 floors)] per stage, base ids, base evidence) */
    PyObject *stages = PyList_New(0), *out = NULL, *base = NULL; Tape *t = root; int lng = 0;
    if (!stages) return NULL;
    for (int d = 0; d < r->path_n; d++) {
        const Rules *rs = rules_of(x, d, lng); const Win *w = x->wins + rs->start + r->path[d];
        if (!d) lng = w->lng;
        int end = left_of(t->t, t->n, x->now), need = w->lng + w->shrt + w->last; Ev e[3]; double f[4] = {0, 0, 0, 0};
        int parts[3][3] = {{w->lng, w->shrt + w->last, d ? PF : RISK}, {w->shrt, w->last, w->short_neg ? NEGATIVE : PF}, {w->last, 0, w->last_neg ? NEGATIVE : POSITIVE}};
        for (int k = 0; k < 3; k++) {
            e[k] = (Ev){0, 0.0, 0.0};
            if (!parts[k][0]) continue;
            Block *b = block_of(x, t, parts[k][0], parts[k][1], parts[k][2]);
            if (!b) goto done;
            e[k] = evidence(t, b->size, end - b->offset); f[k] = floor_of(x, t, b, x->now);
        }
        Block *b = block_of(x, t, need, 0, PF);
        if (!b) goto done;
        f[3] = floor_of(x, t, b, x->now);
        uint64_t *m = child_mask(x, t, w, d);
        if (!m || !(t = child_of(x, t, m))) goto done;
        int lo = left_of(t->t, t->n, x->now - x->lookback), hi = left_of(t->t, t->n, x->now), from = limit >= 0 && hi - limit > lo ? hi - limit : lo;
        Ev all = evidence(t, hi - lo, hi);
        PyObject *ids = ids_list(t, from, hi), *row = ids ? Py_BuildValue("(N(ldd)((ldd)(ldd)(ldd))(dddd))", ids, EV(all), EV(e[0]), EV(e[1]), EV(e[2]), f[0], f[1], f[2], f[3]) : NULL;
        if (!row || PyList_Append(stages, row)) { Py_XDECREF(row); goto done; }
        Py_DECREF(row);
    }
    {
        int lo = left_of(root->t, root->n, x->now - x->lookback), hi = left_of(root->t, root->n, x->now), n = 0; double *v = take(&x->mem, (hi - lo + 1) * sizeof(double));
        if (!v || !(base = PyList_New(0))) goto done;
        for (int i = lo; i < hi; i++) if (x->base_mask[i >> 6] >> (i & 63) & 1) {
            PyObject *id = PyLong_FromLong(root->ids[i]);
            if (!id || PyList_Append(base, id)) { Py_XDECREF(id); goto done; }
            Py_DECREF(id); v[n++] = root->v[i];
        }
        out = Py_BuildValue("(OO(idd))", stages, base, n, fsum(v, n, 1), fsum(v, n, -1));
    }
done:
    Py_DECREF(stages); Py_XDECREF(base);
    if (!out && !PyErr_Occurred()) PyErr_NoMemory();
    return out;
}
static PyObject *py_grid(PyObject *self, PyObject *args) {
    Py_buffer closes, entries, nets, rules, cands; Ctx x; double fallback; int end, limit; PyObject *out = NULL;
    memset(&x, 0, sizeof x);
    if (!PyArg_ParseTuple(args, "y*y*y*iy*y*ddddpdiddiddiiddpid", &closes, &entries, &nets, &end, &rules, &cands, &x.now, &x.lookback, &x.increase, &x.cap,
                          &x.has_base_cap, &x.base_cap, &x.risk, &x.max_dd, &x.consistency, &x.minimum, &x.tolerance, &x.factor, &x.every, &x.max_obs,
                          &x.train_s, &x.refit_s, &x.streams, &limit, &x.block_pf)) return NULL;
    const double *c = cands.buf; int n = (int)(closes.len / 8); const int *head = rules.buf;
    fallback = c[0]; x.cands = c + 1; x.cands_n = (int)(cands.len / 8) - 1;
    x.rules_n = head[0]; x.rules = (const Rules *)(head + 1); x.wins = (const Win *)(head + 1 + 4 * x.rules_n);
    if (end < 0 || end > n || entries.len != closes.len || nets.len != closes.len || x.cands_n > 126) { out = Py_NewRef(Py_None); goto done; }
    x.seed1 = K2; x.seed2 = K1;
    double params[5] = {x.lookback, x.minimum, x.tolerance, x.factor, x.cands_n};
    for (int i = 0; i < 5; i++) { x.seed1 = mix(x.seed1, bits_of(params[i]), K1); x.seed2 = mix(x.seed2, bits_of(params[i]), K2); }
    for (int i = 0; i < x.cands_n; i++) { x.seed1 = mix(x.seed1, bits_of(x.cands[i]), K1); x.seed2 = mix(x.seed2, bits_of(x.cands[i]), K2); }
    for (int d = 0; d < STAGE_N; d++) {                          /* sorted({fallback, *candidates}) of each stage */
        x.fallback[d] = d && x.increase > 0 ? stage_floor(fallback, d, x.increase, x.cap) : fallback;
        double *f = x.floors[d] = take(&x.mem, (x.cands_n + 1) * sizeof(double)); int m = 0;
        if (!f) { PyErr_NoMemory(); goto done; }
        for (int i = -1; i < x.cands_n; i++) {
            double v = i < 0 ? x.fallback[d] : x.cands[i]; int k = left_of(f, m, v);
            if (k < m && f[k] == v) continue;
            memmove(f + k + 1, f + k, (m - k) * sizeof(double)); f[k] = v; m++;
        }
        x.floors_n[d] = m;
    }
    {
        int *all = take(&x.mem, end * sizeof(int) + 8); x.base_mask = take(&x.mem, ((end + 63) / 64 + 1) * sizeof(uint64_t));
        if (x.mem.failed) { PyErr_NoMemory(); goto done; }
        for (int i = 0; i < end; i++) all[i] = i;
        Tape from = {.ids = all, .t = closes.buf, .e = entries.buf, .v = nets.buf};
        Tape *root = tape_new(&x, &from, all, end, 0, 1, 0);
        Walk *r = root ? walk(&x, 0, root, 0) : NULL;
        if (!r || x.mem.failed) { if (!PyErr_Occurred()) PyErr_NoMemory(); goto done; }
        PyObject *counts = PyTuple_New(STAGE_N), *path = PyTuple_New(r->path_n), *streams = NULL;
        for (int d = 0; counts && d < STAGE_N; d++) {
            Count *k = r->counts + d;
            PyObject *miss = k->seen ? PyLong_FromLong(k->missing) : Py_NewRef(Py_None);
            PyObject *row = !miss ? NULL : Py_BuildValue("(llllllddlddlllN)", k->evaluated, k->full, k->qualified, k->neg_short, k->neg_last, k->orders, k->gain, k->loss, k->all_orders, k->all_gain, k->all_loss, k->requested, k->available, k->usable, miss);
            if (!row) Py_CLEAR(counts); else PyTuple_SET_ITEM(counts, d, row);
        }
        for (int d = 0; path && d < r->path_n; d++) PyTuple_SET_ITEM(path, d, PyLong_FromLong(r->path[d]));
        streams = x.streams && r->path_n ? along_path(&x, root, r, limit) : Py_NewRef(Py_None);
        if (counts && path && streams) out = Py_BuildValue("(NN(ldd)dN)", counts, path, EV(r->ev), x.risk ? dd_until(&x, root) : INFINITY, streams);
        else { Py_XDECREF(counts); Py_XDECREF(path); Py_XDECREF(streams); }
    }
done:
    drop(&x.mem);
    PyBuffer_Release(&closes); PyBuffer_Release(&entries); PyBuffer_Release(&nets); PyBuffer_Release(&rules); PyBuffer_Release(&cands);
    return out;
}
static PyObject *py_math_fsum(PyObject *self, PyObject *arg) {
    Py_ssize_t n; double *v = floats(arg, &n);
    if (!v) return none_or_error();
    double r = fsum(v, (int)n, 0); PyMem_Free(v);
    return PyFloat_FromDouble(r);
}
static PyObject *py_round(PyObject *self, PyObject *args) {
    double x; int d;
    return PyArg_ParseTuple(args, "di", &x, &d) ? PyFloat_FromDouble(round_to(x, d)) : NULL;
}

static PyObject *py_interval_sums(PyObject *self, PyObject *arg) { /* groups of results -> (gain, loss, count) of every run of neighbouring groups, added order by order */
    PyObject *seq = PySequence_Tuple(arg), *out = NULL; Py_ssize_t n = seq ? PyTuple_GET_SIZE(seq) : 0, got = 0;
    if (!seq) return NULL;
    Py_buffer *v = PyMem_Calloc(n + 1, sizeof(Py_buffer));
    if (!v) { Py_DECREF(seq); return PyErr_NoMemory(); }
    for (; got < n; got++) if (PyObject_GetBuffer(PyTuple_GET_ITEM(seq, got), v + got, PyBUF_SIMPLE)) goto done;
    if (!(out = PyList_New(0))) goto done;
    for (Py_ssize_t i = 0; i < n; i++) {
        double g = 0, l = 0; Py_ssize_t count = 0;
        for (Py_ssize_t j = i; j < n; j++) {
            const double *x = v[j].buf; Py_ssize_t m = v[j].len / (Py_ssize_t)sizeof(double);
            for (Py_ssize_t k = 0; k < m; k++) { double up = x[k] > 0 ? x[k] : 0.0, down = x[k] > 0 ? 0.0 : x[k]; g += up; l -= down; }
            count += m;
            PyObject *row = Py_BuildValue("(nnddn)", i, j, g, l, count);
            if (!row || PyList_Append(out, row)) { Py_XDECREF(row); Py_CLEAR(out); goto done; }
            Py_DECREF(row);
        }
    }
done:
    while (got > 0) PyBuffer_Release(v + --got);
    PyMem_Free(v); Py_DECREF(seq);
    return out;
}
static PyObject *py_dated(PyObject *self, PyObject *args) {     /* auto_set_pf.dated_observations over a whole tape: (closes, PF at entry, results) as packed doubles */
    Py_buffer a, b, c; int previous; PyObject *out = NULL;
    if (!PyArg_ParseTuple(args, "y*y*y*i", &a, &b, &c, &previous)) return NULL;
    Py_ssize_t n = a.len / 8, m = 0; const double *t = a.buf, *e = b.buf, *v = c.buf;
    double *g = NULL;
    if (b.len != a.len || c.len != a.len || previous < 1 || n > INT_MAX / 2) { PyErr_SetString(PyExc_ValueError, "columns differ"); goto done; }
    if (!(g = PyMem_Malloc((5 * n + 2) * sizeof(double)))) { PyErr_NoMemory(); goto done; }
    double *l = g + n + 1, *when = l + n + 1, *pf = when + n, *net = pf + n;
    g[0] = l[0] = 0;
    for (Py_ssize_t i = 0; i < n; i++) { g[i + 1] = g[i] + PMAX(0.0, v[i]); l[i + 1] = l[i] + PMAX(0.0, -v[i]); }
    for (Py_ssize_t i = 0; i < n; i++) {
        int before = left_of(t, (int)i, e[i]), from = before - previous;
        if (from < 0) continue;
        double gain = g[before] - g[from], loss = l[before] - l[from];
        if (l[before] > 0 && loss <= 1e-10 * l[before]) loss = fsum(v + from, previous, -1);
        if (g[before] > 0 && gain <= 1e-10 * g[before]) gain = fsum(v + from, previous, 1);
        if (gain > 0) { when[m] = t[i]; pf[m] = loss > 0 ? gain / loss : INFINITY; net[m++] = v[i]; }
    }
    out = Py_BuildValue("(y#y#y#)", (char *)when, m * 8, (char *)pf, m * 8, (char *)net, m * 8);
done:
    PyMem_Free(g); PyBuffer_Release(&a); PyBuffer_Release(&b); PyBuffer_Release(&c);
    return out;
}
static int lane_passes(const double *net, int from, int to, double floor) {           /* exec_lanes._passes */
    double gain = 0.0, loss = 0.0;
    for (int i = from; i < to; i++) { if (net[i] > 0) gain += net[i]; else loss -= net[i]; }
    return loss > 0 ? gain + 1e-12 >= floor * loss : gain > 0;
}
static PyObject *py_exec_lanes(PyObject *self, PyObject *args) {                      /* exec_lanes.open_lanes: 1 per lane (window, pause, next) that opens now */
    Py_buffer e, c, v, l; double floor; (void)self;
    if (!PyArg_ParseTuple(args, "y*y*y*y*d", &e, &c, &v, &l, &floor)) return NULL;
    const double *entry = e.buf, *close = c.buf, *net = v.buf; const int *lane = l.buf;
    int n = (int)(v.len / sizeof(double)), lanes = (int)(l.len / (3 * sizeof(int))), bad = e.len != v.len || c.len != v.len;
    int *seen = malloc((n + 1) * sizeof(int)); signed char *pass = malloc(n + 1), *state = malloc(n + 1); double *own = malloc((n + 1) * sizeof(double));
    PyObject *out = !bad && seen && pass && state && own ? PyBytes_FromStringAndSize(NULL, lanes) : NULL;
    if (out) {
        char *hit = PyBytes_AS_STRING(out); int window = -1;
        for (int i = 0; i < n; i++) seen[i] = left_of(close, n, entry[i]);
        for (int k = 0; k < lanes; k++, lane += 3) {
            if (lane[0] != window) { window = lane[0]; memset(pass, -1, n + 1); }     /* -1: this count is not judged yet for this window */
            int is_open = 0, left = 0; state[0] = 0;
            for (int done = 1; done <= n; done++) {
                if (left) left--;
                else {
                    if (pass[done] < 0) pass[done] = (signed char)lane_passes(net, done > window ? done - window : 0, done, floor);
                    is_open = pass[done]; left = is_open ? lane[2] - 1 : lane[1];
                }
                state[done] = (signed char)is_open;
            }
            int m = 0;
            if (n && state[n]) for (int i = 0; i < n; i++) if (state[seen[i]]) own[m++] = net[i];
            hit[k] = n && state[n] && (!m || lane_passes(own, m > window ? m - window : 0, m, floor));
        }
    } else if (!PyErr_Occurred()) PyErr_SetString(PyExc_ValueError, "exec_lanes: columns differ in length or no memory");
    free(seen); free(pass); free(state); free(own);
    PyBuffer_Release(&e); PyBuffer_Release(&c); PyBuffer_Release(&v); PyBuffer_Release(&l);
    return out;
}
/* ---- signal_sources.starts: the trend sources on the newest bar ----
 * Arrays begin at the window's oldest bar, m bars long; x is scratch of 8 m doubles. Each case does what signal_sources.states does there, for the newest two bars only where a bar needs no older state. */
static void s_ema(const double *v, int m, int p, double *out) {
    double total = 0.0, prev = NAN, k = 2 / (double)(p + 1);
    int start = 0;
    while (start < m && !isfinite(v[start])) out[start++] = NAN;
    for (int i = start; i < m; i++) {
        if (i - start < p - 1) { total += v[i]; out[i] = NAN; continue; }
        prev = i - start == p - 1 ? (total + v[i]) / p : v[i] * k + prev * (1 - k);
        out[i] = prev;
    }
}
static void s_wilder(const double *v, int m, int n, double *out) {
    double now = m ? v[0] : 0.0;
    for (int i = 0; i < m; i++) { now += (v[i] - now) / n; out[i] = now; }
}
static double s_top(const double *v, int a, int b) { double x = v[a]; for (int i = a + 1; i < b; i++) if (v[i] > x) x = v[i]; return x; }
static double s_low(const double *v, int a, int b) { double x = v[a]; for (int i = a + 1; i < b; i++) if (v[i] < x) x = v[i]; return x; }
static double s_sd(const double *v, int i, int n, double *mean) {
    double total = 0.0, square = 0.0;
    for (int k = i - n + 1; k <= i; k++) total += v[k];
    *mean = total / n;
    for (int k = i - n + 1; k <= i; k++) square += (v[k] - *mean) * (v[k] - *mean);
    return sqrt(square / n);
}
static double s_tr(const double *h, const double *l, const double *c, int i) { return i ? PMAX(h[i], c[i - 1]) - PMIN(l[i], c[i - 1]) : h[0] - l[0]; }
static void s_trs(const double *h, const double *l, const double *c, int m, double *out) { for (int i = 0; i < m; i++) out[i] = s_tr(h, l, c, i); }
static int s_sign(double a, double b) { return a > b ? 1 : a < b ? -1 : 0; }
enum { EMA_CROSS, EMA_TREND, MACD_CROSS, RSI_MOMENTUM, DONCHIAN, OBV_TREND, ACT_BREAKOUT, CONF_BREAKOUT, TREND_EFF, SUPERTREND, TEMA_CROSS, WICK_REJECT, NARROW_RANGE, BB_WALK, KELTNER, ATR_THRUST, CLV_BREAKOUT, SQUEEZE,
       CCI_TREND, RANGE_BREAK, TS_MOMENTUM, CONVERGING, ICHIMOKU, ADX_TREND, VWAP_TREND, REG_TREND, CHANDELIER, NEW_EXTREME, KAMA, RSI_REVERSAL, BB_BOUNCE, REV_RECLAIM, REV_STRUCTURE, REV_IMPULSE, SWEEP,
       SOURCES_N };
static int s_valid(double o, double h, double l, double c, double v) { return isfinite(o) && isfinite(h) && isfinite(c) && isfinite(v) && v >= 0 && 0 < l && l <= (o < c ? o : c) && h >= (o > c ? o : c); }
static int s_reversal(int tactic, int period, const double *o, const double *h, const double *l, const double *c, const double *v, int i) {       /* trend_reversal.reversal_at: 0 reclaim, 1 structure, 2 impulse */
    int start = i - period - 1, swing = (int)floor(period / 5.0 + .5);
    if (swing < 2) swing = 2;
    if (start < 0 || !s_valid(o[start], h[start], l[start], c[start], v[start])) return 0;
    double atr = 0, volume = 0, up = 0, down = 0, upper = -INFINITY, lower = INFINITY, top = -INFINITY, low = INFINITY;
    for (int j = start + 1; j <= i; j++) {
        if (!s_valid(o[j], h[j], l[j], c[j], v[j])) return 0;
        if (j == i) continue;
        double prior = c[j - 1], d = c[j] - prior, a = h[j] - l[j], b = fabs(h[j] - prior), e = fabs(l[j] - prior);
        if (d > 0) up += d;
        if (-d > 0) down += -d;
        if (b > a) a = b;
        if (e > a) a = e;
        atr += a; volume += v[j];
        if (h[j] > upper) upper = h[j];
        if (l[j] < lower) lower = l[j];
        if (j >= i - swing) { if (h[j] > top) top = h[j]; if (l[j] < low) low = l[j]; }
    }
    atr /= period;
    if (!(atr > 0 && up + down > 0)) return 0;
    double moved = c[i - 1] - c[start]; int side = moved < 0 ? 1 : -1;
    double body = side * (c[i] - o[i]), change = side * (c[i] - c[i - 1]), range = h[i] - l[i];
    if (!(body > 0 && change > 0 && range > 0) || change > 3.25 * atr || fabs(moved) < 1.1 * atr || fabs(moved) < .22 * (up + down)) return 0;
    if ((side > 0 ? c[i] - l[i] : h[i] - c[i]) < .58 * range) return 0;
    if (tactic == 0) return (side > 0 ? l[i] < lower && c[i] >= lower + .10 * atr : h[i] > upper && c[i] <= upper - .10 * atr) ? side : 0;
    if (tactic == 1) return (side > 0 ? c[i] > top : c[i] < low) && body >= .22 * atr ? side : 0;
    return change >= .85 * atr && body >= .45 * atr && volume > 0 && v[i] >= 1.20 * volume / period ? side : 0;
}
static int s_state(int kind, int r, const double *o, const double *h, const double *l, const double *c, const double *v, int m, int i, double *x, int *ready) {
    /* the state at bar i (the newest or the one before); `ready`: the series in x are made already */
    static const int N10[3] = {10, 20, 40}, N50[3] = {10, 20, 50};
#define A(k) (x + (k) * (size_t)m)
#define ONCE if (!*ready && (*ready = 1))
    int held = kind == MACD_CROSS || kind == DONCHIAN || kind == ACT_BREAKOUT || kind == CONF_BREAKOUT || kind == SQUEEZE || kind == NEW_EXTREME, from = held ? (i > 5 ? i - 5 : 0) : i;
    for (int q = i; q >= from; q--) {                            /* a held event counts for six bars, the newest one first */
        int s = 0;
        switch (kind) {
        case EMA_CROSS: case EMA_TREND: {
            static const int F[2][3] = {{9, 21, 34}, {12, 20, 40}}, S[2][3] = {{21, 55, 89}, {26, 50, 100}};
            int t = kind == EMA_TREND;
            ONCE { s_ema(c, m, F[t][r], A(0)); s_ema(c, m, S[t][r], A(1)); }
            double a = A(0)[q], b = A(1)[q];
            s = t ? (a > b && c[q] > b ? 1 : a < b && c[q] < b ? -1 : 0) : s_sign(a, b);
            break; }
        case MACD_CROSS: {
            static const int F[3] = {8, 12, 24}, S[3] = {21, 26, 52}, L[3] = {5, 9, 18};
            ONCE { s_ema(c, m, F[r], A(0)); s_ema(c, m, S[r], A(1)); for (int k = 0; k < m; k++) A(2)[k] = A(0)[k] - A(1)[k]; s_ema(A(2), m, L[r], A(3)); }
            double *a = A(2), *b = A(3);
            if (q > 0 && isfinite(b[q - 1])) s = a[q - 1] < b[q - 1] && a[q] > b[q] ? 1 : a[q - 1] > b[q - 1] && a[q] < b[q] ? -1 : 0;
            break; }
        case RSI_MOMENTUM: case RSI_REVERSAL: {
            static const int P[2][3] = {{14, 21, 28}, {7, 14, 21}}; static const double Lo[2][3] = {{20, 20, 25}, {15, 25, 30}}, Hi[2][3] = {{80, 80, 75}, {85, 75, 70}};
            int back = kind == RSI_REVERSAL, p = P[back][r];
            ONCE {
                double gain = 0.0, loss = 0.0; double *z = A(0);
                for (int k = 0; k < m; k++) z[k] = NAN;
                for (int k = 1; k < m; k++) {
                    double d = c[k] - c[k - 1], up = d > 0 ? d : 0, dn = -d > 0 ? -d : 0;
                    if (k <= p) { gain += up; loss += dn; if (k == p) { gain /= p; loss /= p; } }
                    else { gain = (gain * (p - 1) + up) / p; loss = (loss * (p - 1) + dn) / p; }
                    if (k >= p) z[k] = loss == 0 ? (gain == 0 ? 50 : 100) : 100 - 100 / (1 + gain / loss);
                }
            }
            s = A(0)[q] < Lo[back][r] ? -1 : A(0)[q] > Hi[back][r] ? 1 : 0;
            if (back) s = -s;
            break; }
        case DONCHIAN: {
            int n = N10[r];
            if (q >= n) s = c[q] > s_top(h, q - n, q) ? 1 : c[q] < s_low(l, q - n, q) ? -1 : 0;
            break; }
        case OBV_TREND: {
            static const int P[3] = {20, 50, 100};
            ONCE { A(0)[0] = 0.0; for (int k = 1; k < m; k++) A(0)[k] = A(0)[k - 1] + (c[k] > c[k - 1] ? v[k] : c[k] < c[k - 1] ? -v[k] : 0); s_ema(A(0), m, P[r], A(1)); }
            s = s_sign(A(0)[q], A(1)[q]);
            break; }
        case ACT_BREAKOUT: case CONF_BREAKOUT: {
            int n = N10[r];
            ONCE { if (kind == CONF_BREAKOUT) s_ema(c, m, 3 * n, A(0)); else s_trs(h, l, c, m, A(1)); }
            if (q < n) break;
            int side = c[q] > s_top(h, q - n, q) ? 1 : c[q] < s_low(l, q - n, q) ? -1 : 0;
            if (!side) break;
            if (kind == ACT_BREAKOUT) {
                double a = fsum(A(1) + q - 2, 3, 0) / 3, b = fsum(v + q - 2, 3, 0) / 3, d = fsum(A(1) + q - n, n, 0) / n, e = fsum(v + q - n, n, 0) / n;
                s = a > 1.2 * d && b > 1.2 * e ? side : 0;
            } else { double a = A(0)[q], b = A(0)[q - 1]; s = isfinite(a) && isfinite(b) && (a - b) * side > 0 && (c[q] - a) * side > 0 ? side : 0; }
            break; }
        case TREND_EFF: {
            int n = N10[r];
            ONCE { s_ema(c, m, 2 * n, A(0)); A(1)[0] = 0.0; for (int k = 1; k < m; k++) A(1)[k] = fabs(c[k] - c[k - 1]); }
            if (q < n) break;
            double move = c[q] - c[q - n], path = fsum(A(1) + q - n + 1, n, 0), a = A(0)[q], b = A(0)[q - 1];
            int side = s_sign(move, 0);
            if (side && path > 0 && fabs(move) / path >= 0.5 && isfinite(a) && isfinite(b) && (a - b) * side > 0) s = side;
            break; }
        case SUPERTREND: {
            int n = N50[r];
            ONCE {
                double atr = h[0] - l[0], up = 0.0, dn = 0.0; int side = 0;
                for (int k = 0; k < m; k++) {
                    if (k) atr += (s_tr(h, l, c, k) - atr) / n;
                    double mid = (h[k] + l[k]) / 2, a = mid + 3.0 * atr, b = mid - 3.0 * atr;
                    A(0)[k] = 0;
                    if (!k) { up = a; dn = b; continue; }
                    up = a < up || c[k - 1] > up ? a : up;
                    dn = b > dn || c[k - 1] < dn ? b : dn;
                    side = c[k] > up ? 1 : c[k] < dn ? -1 : side;
                    A(0)[k] = k >= n ? side : 0;
                }
            }
            s = (int)A(0)[q];
            break; }
        case TEMA_CROSS: {
            int n = N50[r];
            ONCE for (int t = 0; t < 2; t++) {
                int p = t ? n : n / 2; double *a = A(2), *b = A(3), *d = A(4);
                s_ema(c, m, p, a); s_ema(a, m, p, b); s_ema(b, m, p, d);
                for (int k = 0; k < m; k++) A(t)[k] = 3 * a[k] - 3 * b[k] + d[k];
            }
            s = s_sign(A(0)[q], A(1)[q]);
            break; }
        case WICK_REJECT: {
            int n = N50[r];
            if (q < n) break;
            double hi = s_top(h, q - n, q), lo = s_low(l, q - n, q), width = h[q] - l[q], place = width > 0 ? (2 * c[q] - h[q] - l[q]) / width : 0.0;
            s = l[q] < lo && lo < c[q] && place > 0.5 ? 1 : h[q] > hi && hi > c[q] && place < -0.5 ? -1 : 0;
            break; }
        case SWEEP: {
            static const int N[3] = {12, 36, 96}; int n = N[r];
            if (q < n) break;
            double hi = s_top(h, q - n, q), lo = s_low(l, q - n, q);
            s = l[q] < lo && lo < c[q] && c[q] > o[q] ? 1 : h[q] > hi && hi > c[q] && c[q] < o[q] ? -1 : 0;
            break; }
        case REV_RECLAIM: case REV_STRUCTURE: case REV_IMPULSE: {
            static const int P[3] = {6, 16, 32};
            s = s_reversal(kind - REV_RECLAIM, P[r], o, h, l, c, v, q);
            break; }
        case BB_BOUNCE: {
            static const int P[3] = {20, 50, 100}; int n = P[r];
            if (q < n - 1) break;
            double *z = A(0), origin = c[q - n + 1];
            for (int k = 0; k < n; k++) z[k] = c[q - n + 1 + k] - origin;
            double mean = fsum(z, n, 0) / n;
            for (int k = 0; k < n; k++) z[k] = (z[k] - mean) * (z[k] - mean);
            double sd = sqrt(fsum(z, n, 0) / n), d = c[q] - origin - mean;
            s = d < -2 * sd ? 1 : d > 2 * sd ? -1 : 0;
            break; }
        case NARROW_RANGE: {
            int n = N50[r];
            if (q < n + 1) break;
            double least = h[q - 1 - n] - l[q - 1 - n];
            for (int k = q - n; k < q - 1; k++) if (h[k] - l[k] < least) least = h[k] - l[k];
            if (h[q - 1] - l[q - 1] <= least) s = c[q] > h[q - 1] ? 1 : c[q] < l[q - 1] ? -1 : 0;
            break; }
        case BB_WALK: {
            static const int P[3] = {20, 50, 100}; int n = P[r], two[2];
            if (q < n + 1) break;
            for (int t = 0; t < 2; t++) { double mean, sd = s_sd(c, q - t, n, &mean); two[t] = c[q - t] > mean + 2 * sd ? 1 : c[q - t] < mean - 2 * sd ? -1 : 0; }
            s = two[0] == two[1] ? two[0] : 0;
            break; }
        case KELTNER: {
            static const int P[3] = {20, 50, 100}; int n = P[r];
            ONCE { s_trs(h, l, c, m, A(1)); s_wilder(A(1), m, n, A(0)); s_ema(c, m, n, A(2)); }
            if (q >= n + 1) s = c[q] > A(2)[q] + 2.5 * A(0)[q] ? 1 : c[q] < A(2)[q] - 2.5 * A(0)[q] ? -1 : 0;
            break; }
        case ATR_THRUST: {
            static const int P[3] = {14, 50, 100}; int n = P[r];
            ONCE { s_trs(h, l, c, m, A(1)); s_wilder(A(1), m, n, A(0)); }
            if (q >= n + 1) s = c[q] - c[q - 1] > 2 * A(0)[q - 1] ? 1 : c[q] - c[q - 1] < -2 * A(0)[q - 1] ? -1 : 0;
            break; }
        case CLV_BREAKOUT: {
            static const int P[3] = {20, 48, 96}; int n = P[r];
            ONCE { s_trs(h, l, c, m, A(1)); s_wilder(A(1), m, 14, A(0)); }
            if (q < n + 1 || !(A(1)[q] > 1.5 * A(0)[q])) break;
            double width = h[q] - l[q], place = width > 0 ? (2 * c[q] - h[q] - l[q]) / width : 0.0;
            s = c[q] > s_top(h, q - n, q) && place > 0.5 ? 1 : c[q] < s_low(l, q - n, q) && place < -0.5 ? -1 : 0;
            break; }
        case SQUEEZE: {
            static const int P[3] = {20, 50, 100}, K[3] = {4, 5, 6}; int n = P[r], run = 0;
            ONCE { s_trs(h, l, c, m, A(1)); s_wilder(A(1), m, n, A(0)); s_ema(c, m, n, A(2)); }
            double mean = 0;
            for (int k = q; k >= n; k--) {
                double at, sd = s_sd(c, k, n, &at); int in = at + 2 * sd < A(2)[k] + 1.5 * A(0)[k] && at - 2 * sd > A(2)[k] - 1.5 * A(0)[k];
                if (k == q) { mean = at; if (in) break; } else if (!in) break; else if (++run >= K[r]) break;
            }
            s = run >= K[r] ? (c[q] > mean ? 1 : -1) : 0;
            break; }
        case CCI_TREND: {
            static const int P[3] = {20, 40, 80}; int n = P[r];
            ONCE for (int k = 0; k < m; k++) A(0)[k] = (h[k] + l[k] + c[k]) / 3;
            if (q < n + 1) break;
            double mean, sd = s_sd(A(0), q, n, &mean);
            s = A(0)[q] > mean + 1.6 * sd ? 1 : A(0)[q] < mean - 1.6 * sd ? -1 : 0;
            break; }
        case RANGE_BREAK: {
            static const int P[3] = {24, 168, 336}; int n = P[r];
            if (q >= n + 1) s = c[q] > s_top(h, q - n, q) && c[q - 1] <= s_top(h, q - 1 - n, q - 1) ? 1 : c[q] < s_low(l, q - n, q) && c[q - 1] >= s_low(l, q - 1 - n, q - 1) ? -1 : 0;
            break; }
        case TS_MOMENTUM: {
            static const int P[3] = {24, 72, 168}; int n = P[r]; double mean;
            ONCE { A(1)[0] = 0.0; for (int k = 0; k < m; k++) { A(0)[k] = log(c[k]); if (k) A(1)[k] = A(0)[k] - A(0)[k - 1]; } }
            if (q < n + 1 || q < 168) break;
            double z = (A(0)[q] - A(0)[q - n]) / (s_sd(A(1), q, 168, &mean) * sqrt((double)n) + 1e-12);
            s = z > 1.5 ? 1 : z < -1.5 ? -1 : 0;
            break; }
        case CONVERGING: {
            static const int P[3] = {32, 64, 128}; int n = P[r], a = n * 3 / 4;
            if (q < n + 1) break;
            double top = s_top(h, q - n, q - n + a), low = s_low(l, q - n, q - n + a), up = s_top(h, q - n + a, q), dn = s_low(l, q - n + a, q);
            if (up < top && dn > low && up - dn <= 0.65 * (top - low)) s = c[q] > up ? 1 : c[q] < dn ? -1 : 0;
            break; }
        case ICHIMOKU: {
            static const int P[3] = {52, 120, 288}, B[3] = {26, 60, 144}, T[3] = {9, 20, 48}; int n = P[r], b = B[r], t = T[r];
            if (q < n + b) break;
#define MID(i, k) ((s_top(h, (i) - (k) + 1, (i) + 1) + s_low(l, (i) - (k) + 1, (i) + 1)) / 2)
            double fast = MID(q, t), slow = MID(q, b), one = (MID(q - b, t) + MID(q - b, b)) / 2, two = MID(q - b, n);
            s = c[q] > PMAX(one, two) && fast > slow ? 1 : c[q] < PMIN(one, two) && fast < slow ? -1 : 0;
            break; }
        case ADX_TREND: {
            static const int P[3] = {14, 28, 50}, L[3] = {25, 22, 20}; int n = P[r];
            ONCE {
                A(0)[0] = A(1)[0] = 0.0;
                for (int k = 1; k < m; k++) { double a = h[k] - h[k - 1], b = l[k - 1] - l[k]; A(0)[k] = a > b && a > 0 ? a : 0.0; A(1)[k] = b > a && b > 0 ? b : 0.0; }
                s_wilder(A(0), m, n, A(2)); s_wilder(A(1), m, n, A(3));
                for (int k = 0; k < m; k++) { double a = A(2)[k], b = A(3)[k]; A(4)[k] = a + b > 0 ? 100 * fabs(a - b) / (a + b) : 0.0; }
                s_wilder(A(4), m, n, A(5));
            }
            if (q >= n + 1 && A(5)[q] > L[r]) s = s_sign(A(2)[q], A(3)[q]);
            break; }
        case VWAP_TREND: {
            static const int P[3] = {24, 72, 168}; int n = P[r];
            if (q < n + 1) break;
            double money = 0.0, volume = 0.0, width = 0.0;
            for (int k = q - n + 1; k <= q; k++) { money += (h[k] + l[k] + c[k]) / 3 * v[k]; volume += v[k]; width += s_tr(h, l, c, k); }
            double mean = volume > 0 ? money / volume : c[q], far = 2 * (width / n);
            s = c[q] > mean + far ? 1 : c[q] < mean - far ? -1 : 0;
            break; }
        case REG_TREND: {
            static const int P[3] = {24, 48, 96}; int n = P[r];
            ONCE for (int k = 0; k < m; k++) A(0)[k] = log(c[k]);
            if (q < n + 1) break;
            double half = (n - 1) / 2.0, spread = (double)(n * (n * n - 1)) / 12, a = 0.0, b = 0.0, w = 0.0;
            for (int k = 0; k < n; k++) { double z = A(0)[q - n + 1 + k] - A(0)[q]; a += z; b += (k - half) * z; w += z * z; }
            double rest = w - a * a / n;
            if (rest > 1e-18 && b * b / spread / rest > 0.75) s = s_sign(b, 0);
            break; }
        case CHANDELIER: {
            static const int P[3] = {24, 48, 96}, W[3] = {20, 50, 100}; int n = P[r];
            ONCE { s_trs(h, l, c, m, A(1)); s_wilder(A(1), m, W[r], A(0)); }
            if (q < n + 1) break;
            double top = s_top(h, q - n + 1, q + 1) - 3 * A(0)[q], low = s_low(l, q - n + 1, q + 1) + 3 * A(0)[q];
            s = c[q] > top && c[q] > low ? 1 : c[q] < top && c[q] < low ? -1 : 0;
            break; }
        case NEW_EXTREME: {
            static const int P[3] = {24, 55, 96}; int n = P[r];
            if (q >= n + 1) s = h[q] > s_top(h, q - n, q) && c[q] > s_top(h, q - 10, q) ? 1 : l[q] < s_low(l, q - n, q) && c[q] < s_low(l, q - 10, q) ? -1 : 0;
            break; }
        case KAMA: {
            static const int P[3] = {10, 20, 40}; int n = P[r];
            ONCE {
                double now = c[0];
                A(0)[0] = 0;
                for (int k = 1; k < m; k++) {
                    double path = 0.0;
                    for (int j = k - n + 1 > 1 ? k - n + 1 : 1; j <= k; j++) path += fabs(c[j] - c[j - 1]);
                    double ratio = k >= n && path > 0 ? fabs(c[k] - c[k - n]) / path : 0.0, speed = PMIN(ratio, 1.0) * (2.0 / 3 - 2.0 / 31) + 2.0 / 31, move = speed * speed * (c[k] - now);
                    now += move;
                    A(0)[k] = k >= n + 1 ? (move > 0.0005 * c[k] ? 1 : move < -0.0005 * c[k] ? -1 : 0) : 0;
                }
            }
            s = (int)A(0)[q];
            break; }
        }
        if (s) return s;
    }
    return 0;
#undef A
#undef ONCE
#undef MID
}
static PyObject *py_source_starts(PyObject *self, PyObject *args) { /* (source, range, bars) a row, open, high, low, close, turnover -> direction started on the newest bar, None for a source not made here */
    PyObject *rows, *col[5]; double *w[5] = {0}, *x = NULL, *vol = NULL; Py_ssize_t m = 0, k;
    PyObject *out = NULL;
    if (!PyArg_ParseTuple(args, "O!OOOOO", &PyList_Type, &rows, &col[0], &col[1], &col[2], &col[3], &col[4])) return NULL;
    for (int i = 0; i < 5; i++) {
        w[i] = floats(col[i], &k);
        if (!w[i] || (i && k != m)) { for (int j = 0; j <= i; j++) PyMem_Free(w[j]); return none_or_error(); }
        m = k;
    }
    x = PyMem_Malloc((8 * m + 8) * sizeof(double)); vol = PyMem_Malloc((m + 1) * sizeof(double));
    if (!x || !vol) { PyErr_NoMemory(); goto done; }
    for (Py_ssize_t i = 0; i < m; i++) vol[i] = w[4][i] / w[3][i];
    Py_ssize_t count = PyList_GET_SIZE(rows);
    if (!(out = PyList_New(count))) goto done;
    for (Py_ssize_t j = 0; j < count; j++) {
        int kind, r, n;
        if (!PyArg_ParseTuple(PyList_GET_ITEM(rows, j), "iii", &kind, &r, &n)) { Py_CLEAR(out); goto done; }
        PyObject *got;
        if (kind < 0 || kind >= SOURCES_N || r < 0 || r > 2 || n < 3 || n > m) { Py_INCREF(Py_None); got = Py_None; }
        else {
            Py_ssize_t at = m - n; int ready = 0;
            int now = s_state(kind, r, w[0] + at, w[1] + at, w[2] + at, w[3] + at, vol + at, n, n - 1, x, &ready);
            got = PyLong_FromLong(now && now != s_state(kind, r, w[0] + at, w[1] + at, w[2] + at, w[3] + at, vol + at, n, n - 2, x, &ready) ? now : 0);
            if (!got) { Py_CLEAR(out); goto done; }
        }
        PyList_SET_ITEM(out, j, got);
    }
done:
    for (int i = 0; i < 5; i++) PyMem_Free(w[i]);
    PyMem_Free(x); PyMem_Free(vol);
    return out;
}
static PyMethodDef methods[] = {
    {"source_starts", py_source_starts, METH_VARARGS, NULL},
    {"grid", py_grid, METH_VARARGS, NULL}, {"exact_sum", py_math_fsum, METH_O, NULL}, {"round_to", py_round, METH_VARARGS, NULL},
    {"fsum", py_fsum, METH_O, NULL}, {"ema", py_ema, METH_VARARGS, NULL}, {"source_ema", py_source_ema, METH_VARARGS, NULL}, {"wma", py_wma, METH_VARARGS, NULL},
    {"rsi", py_rsi, METH_VARARGS, NULL}, {"tr", py_tr, METH_O, NULL}, {"adx", py_adx, METH_VARARGS, NULL}, {"kama", py_kama, METH_VARARGS, NULL},
    {"supertrend", py_supertrend, METH_VARARGS, NULL}, {"aggregate", py_aggregate, METH_VARARGS, NULL}, {"pack", py_pack, METH_VARARGS, NULL},
    {"scan", py_scan, METH_VARARGS, NULL}, {"choices", py_choices, METH_VARARGS, NULL}, {"interval_sums", py_interval_sums, METH_O, NULL}, {"dated", py_dated, METH_VARARGS, NULL}, {"exec_lanes", py_exec_lanes, METH_VARARGS, NULL}, {NULL, NULL, 0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "ctsfast", NULL, -1, methods, NULL, NULL, NULL, NULL};
PyMODINIT_FUNC PyInit_ctsfast(void) { return PyModule_Create(&module); }
