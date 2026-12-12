// Backward Euler with a mass-action Jacobian. Full rates (including variable
// colliders and water enhancement) are re-evaluated at each Newton iterate.
#include <algorithm>
#include <cmath>
#include <vector>
namespace {
constexpr int N = 22, R = 75, P = 17, A = 12;
struct Reaction {
    int a, b, c, collider, kind, count, idx[4], stoich[4];
    double low[3], high[3], scale, tmin, tmax, water[2];
};
static double arr(const double *q, double t) { return q[0] * std::pow(t / 300., q[1]) * std::exp(q[2] / t); }
struct Rate {
    double low, high, logf, water;
};
void prepare(const Reaction *rx, double t, const double *photo, Rate *coeff) {
    for (int r = 0; r < R; r++) {
        const auto &s = rx[r];
        auto &v = coeff[r];
        if (r >= R - P) {
            v = {photo[r - R + P], 0, 0, 0};
            continue;
        }
        double u = std::clamp(t, s.tmin, s.tmax);
        v.low = arr(s.low, u);
        v.water = s.water[0] ? s.water[0] * std::exp(s.water[1] / u) : 0.;
        if (s.kind == 2) {
            v.high = arr(s.high, u);
            v.logf = s.scale < 0 ? u / s.scale : std::log(s.scale);
        }
    }
}
void evaluate(const Reaction *rx, const Rate *coeff, const double *x, double *f, double j[N][N]) {
    double total = 0.;
    for (int i = 0; i < N; i++)
        total += x[i];
    for (int r = 0; r < R; r++) {
        const auto &s = rx[r];
        const auto &v = coeff[r];
        double k = v.low;
        if (s.kind) {
            k *= s.collider == N ? total : x[s.collider];
            if (s.kind == 2) {
                double pr = k / v.high;
                double z = std::log(std::max(pr, 1.e-300)) / (.75 * std::log(10.) - 1.27 * v.logf);
                k = k / (1. + pr) * std::exp(v.logf / (1. + z * z));
            }
        }
        k *= 1. + v.water * x[12];
        int a = s.a, b = s.b, c = s.c;
        double rate = k * x[a] * x[b] * x[c];
        for (int p = 0; p < s.count; p++) {
            int i = s.idx[p];
            double d = s.stoich[p];
            f[i] += d * rate;
            if (j) {
                j[i][a] -= d * k * x[b] * x[c];
                if (b < N)
                    j[i][b] -= d * k * x[a] * x[c];
                if (c < N)
                    j[i][c] -= d * k * x[a] * x[b];
            }
        }
    }
}
bool linear(double a[N][N], double *b) {
    // Scale each row before partial pivoting.
    for (int i = 0; i < N; i++) {
        double s = 0.;
        for (int j = 0; j < N; j++)
            s = std::max(s, std::abs(a[i][j]));
        if (!(s > 0.))
            return false;
        for (int j = 0; j < N; j++)
            a[i][j] /= s;
        b[i] /= s;
    }
    for (int i = 0; i < N; i++) {
        int p = i;
        for (int j = i + 1; j < N; j++)
            if (std::abs(a[j][i]) > std::abs(a[p][i]))
                p = j;
        if (p != i) {
            std::swap(b[i], b[p]);
            for (int j = i; j < N; j++)
                std::swap(a[i][j], a[p][j]);
        }
        if (!(std::abs(a[i][i]) > 1.e-50))
            return false;
        for (int k = i + 1; k < N; k++) {
            if (a[k][i] == 0.)
                continue;
            const double v = a[k][i] / a[i][i];
            for (int j = i + 1; j < N; j++)
                a[k][j] -= v * a[i][j];
            b[k] -= v * b[i];
        }
    }
    for (int i = N - 1; i >= 0; i--) {
        for (int j = i + 1; j < N; j++)
            b[i] -= a[i][j] * b[j];
        b[i] /= a[i][i];
    }
    return true;
}
bool implicit(const Reaction *rx, const Rate *k, double *y, double dt, int depth, int &splits, int &iters) {
    double x[N + 1];
    std::copy_n(y, N, x);
    x[N] = 1.;
    for (int iter = 0; iter < 18; iter++) {
        double jac[N][N] = {}, f[N] = {};
        ++iters;
        evaluate(rx, k, x, f, jac);
        for (int i = 0; i < N; i++) {
            jac[i][i] += 1. / dt;
            f[i] += (y[i] - x[i]) / dt;
        }
        if (!linear(jac, f))
            break;
        double err = 0.;
        for (int i = 0; i < N; i++) {
            if (!std::isfinite(f[i]))
                return false;
            err = std::max(err, std::abs(f[i]) / (1.e-5 + 2.e-8 * x[i]));
            x[i] = std::max(0., x[i] + f[i]);
        }
        if (err < 1.) {
            std::copy_n(x, N, y);
            return true;
        }
    }
    if (depth >= 40 || ++splits > 2000)
        return false;
    return implicit(rx, k, y, dt / 2, depth + 1, splits, iters) &&
           implicit(rx, k, y, dt / 2, depth + 1, splits, iters);
}
} // namespace
extern "C" int record_size() { return sizeof(Reaction); }
extern "C" void derivative(const Reaction *rx, double t, const double *photo, const double *state,
                           double *out) {
    double x[N + 1];
    std::copy_n(state, N, x);
    x[N] = 1.;
    Rate rates[R];
    prepare(rx, t, photo, rates);
    std::fill_n(out, N, 0.);
    evaluate(rx, rates, x, out, nullptr);
}
extern "C" int box(const Reaction *rx, double t, const double *photo, double *state, double dt) {
    Rate rates[R];
    prepare(rx, t, photo, rates);
    int splits = 0, iters = 0;
    return implicit(rx, rates, state, dt, 0, splits, iters) ? iters : -1;
}

// Cases are paired (control, forced). Both have their own chemistry. For the
// ozone perturbation only, keep temperature and the other absorbers identical.
extern "C" int advance(const Reaction *rx, int cells, int nz, int nw, int workers, double dt, const int *ids,
                       const double *spec, const double *solar, const double *dz, const double *air,
                       const double *temp, const double *mu, const double *scale, double *state,
                       double *stats, int nl, int ng, const double *opt, const double *emit,
                       const double *surface, const double *albedo) {
    int failure = 0;
#pragma omp parallel for num_threads(workers) schedule(dynamic, 2) reduction(max : failure)
    for (int col = 0; col < 2 * cells; col++) {
        const int c = col % cells + 2 * cells * (col / cells);
        // The forced trajectory reads the old control column. Advance that
        // control only after both spectral comparisons are complete.
        const double *control = state + c * nz * N;
        std::vector<double> beam(nw), ref(nw);
        for (int p = 1; p >= 0; p--) {
            int m = c + p * cells;
            auto y = state + m * nz * N;
            auto res = stats + 4 * m;
            auto t = temp + m * nz;
            std::fill_n(res, 4, 0.);
            if (p) {
                for (int g = 0; g < ng; g++) {
                    auto source = [&](double u, int i) {
                        double v = u - 160.;
                        int lo = std::min(194, int(v));
                        auto a = emit + (lo * nl + i) * ng + g;
                        return *a + (v - lo) * (a[nl * ng] - *a);
                    };
                    double base = source(surface[m], 0), actual = base;
                    for (int i = 0; i < nl; i++) {
                        auto b = opt + 2 * (i * ng + g);
                        double s = source(t[i], i);
                        base = s + (base - s) * std::exp(-1.66 * (b[0] + b[1] * control[i * N + 5]));
                        actual = s + (actual - s) * std::exp(-1.66 * (b[0] + b[1] * y[i * N + 5]));
                    }
                    res[1] += base - actual;
                }
            }
            std::fill(beam.begin(), beam.end(), 1.);
            std::fill(ref.begin(), ref.end(), 1.);
            for (int i = nz - 1; i >= 0; i--) {
                auto x = y + i * N;
                double j[P] = {};
                double v = (t[i] - 160.) * .5;
                int lo = std::min(99, int(v));
                if (scale[m] > 0.)
                    for (int w = 0; w < nw; w++) {
                        auto s = spec + (lo * nw + w) * (A + P);
                        auto cross = [&](int a) { return s[a] + (v - lo) * (s[a + nw * (A + P)] - s[a]); };
                        double bg = air[i] * solar[2 * w + 1];
                        for (int a = 0; a < A - 1; a++)
                            bg += x[ids[a]] * cross(a);
                        double ozone = cross(A - 1), path = dz[i] / mu[m];
                        double tau = (bg + ozone * x[5]) * path, tr = std::exp(-tau);
                        if (p)
                            ref[w] *= std::exp(-(bg + ozone * control[i * N + 5]) * path);
                        double light = scale[m] * beam[w] * (tau < 1.e-6 ? 1. - .5 * tau : (1. - tr) / tau);
                        for (int a = 0; a < P; a++)
                            j[a] += cross(A + a) * light;
                        beam[w] *= tr;
                    }
                Rate k[R];
                prepare(rx, t[i], j, k);
                int splits = 0, iters = 0;
                if (!implicit(rx, k, x, dt, 0, splits, iters))
                    failure = std::max(failure, m * nz + i + 1);
                res[2] += splits;
                res[3] += iters;
            }
            if (p && scale[m] > 0.)
                for (int w = 0; w < nw; w++) {
                    double e = 1. + 1.66 * mu[m];
                    res[0] += solar[2 * w] * mu[m] * scale[m] * albedo[m] *
                              (std::pow(ref[w], e) - std::pow(beam[w], e));
                }
        }
    }
    return failure;
}
#include "thermal.hpp"
