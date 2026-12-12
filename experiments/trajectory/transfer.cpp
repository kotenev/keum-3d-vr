// Differential clear-sky flux. Both compositions see the same surface,
// temperature and light. The kinetic kernel advances the gases afterwards.
#include <algorithm>
#include <cmath>

namespace {
constexpr int N = 22, G = 16, NA = 6, NT = 11;

double thermal(int nz, int nl, const double *air, const double *dz, const double *t, double ground,
               const double *y, const double *table, const double *meta, const double *planck,
               const double *secant, const double *weights) {
    double flux = 0.;
    for (int band = 0; band < 16; band++) {
        auto source = [&](double u) {
            double v = u - 160.;
            int l = std::min(194, int(v));
            auto a = planck + band * 196 + l;
            return a[0] + (v - l) * (a[1] - a[0]);
        };
        double up[NA][G] = {};
        for (int i = 0; i < nl; i++) {
            int row = band * nl + i;
            auto b = meta + row * 17;
            auto x = y + i * N;
            double f = dz[i] * 1.e-4, dry = (air[i] - x[12]) * f, water = x[12] * f;
            double gas[] = {dry, water, x[7] * f, x[5] * f, x[21] * f, 1.e-7 * dry, 1.9e-6 * dry};
            double d = b[2] / t[i], v = (t[i] - 160.) / 15., self = water / (dry + water);
            double scale[] = {0.,
                              0.,
                              water * d * (1 - self),
                              water * d * self,
                              gas[2],
                              gas[3],
                              gas[4],
                              gas[5],
                              x[3] * f * d,
                              x[6] * f * d,
                              x[6] * f * d * (x[6] / air[i])};
            int l = std::min(12, int(v));
            double depth[G] = {}, frac[G] = {};
            for (int ti = l; ti <= l + 1; ti++) {
                double u = gas[int(b[0])], total = u + b[3 + ti] * gas[int(b[1])];
                double eta = total > 0 ? 8 * u / total : 4.;
                int j = std::min(7, int(eta));
                for (int ei = j; ei <= j + 1; ei++) {
                    double w = (1 - std::abs(v - ti)) * (1 - std::abs(eta - ei));
                    auto k = table + ((row * 14 + ti) * 9 + ei) * NT * G;
                    for (int g = 0; g < G; g++) {
                        double tau = total * k[g];
                        for (int q = 2; q < NT; q++)
                            tau += scale[q] * k[q * G + g];
                        depth[g] += w * tau;
                        frac[g] += w * k[g + G];
                    }
                }
            }
            double black = source(t[i]), bottom = source(ground);
            for (int a = 0; a < NA; a++)
                for (int g = 0; g < G; g++) {
                    double src = black * frac[g], incoming = i ? up[a][g] : bottom * frac[g];
                    up[a][g] = src + (incoming - src) * std::exp(-depth[g] * secant[a]);
                }
        }
        for (int a = 0; a < NA; a++)
            for (int g = 0; g < G; g++)
                flux += weights[a] * up[a][g];
    }
    return flux;
}

double reflected(int nz, int nw, const int *ids, const double *air, const double *dz, const double *t,
                 const double *y, const double *spec, const double *solar, double mu, double scale,
                 double albedo) {
    if (scale == 0)
        return 0.;
    double flux = 0.;
    for (int w = 0; w < nw; w++) {
        double tau = 0.;
        for (int i = 0; i < nz; i++) {
            double v = (t[i] - 160.) * .5;
            int lo = std::min(99, int(v));
            auto s = spec + (lo * nw + w) * 29;
            double ext = air[i] * solar[2 * w + 1];
            for (int j = 0; j < 12; j++)
                ext += y[i * N + ids[j]] * (s[j] + (v - lo) * (s[j + nw * 29] - s[j]));
            tau += dz[i] * ext;
        }
        flux += solar[2 * w] * std::exp(-(1. / mu + 1.66) * tau);
    }
    return flux * mu * scale * albedo;
}
} // namespace

extern "C" void pair_flux(int cells, int nz, int nl, int nw, int workers, const int *ids, const double *air,
                          const double *dz, const double *temp, const double *ground, const double *state,
                          const double *table, const double *meta, const double *planck, const double *secant,
                          const double *weights, const double *spec, const double *solar, const double *mu,
                          const double *scale, const double *albedo, double *out) {
#pragma omp parallel for num_threads(workers) schedule(static)
    for (int col = 0; col < 4 * cells; col++) {
        int m = (col / (2 * cells) * 2 + 1) * cells + col % cells;
        auto y = state + col * nz * N;
        auto t = temp + m * nz;
        out[2 * col] = reflected(nz, nw, ids, air, dz, t, y, spec, solar, mu[m], scale[m], albedo[m]);
        out[2 * col + 1] = thermal(nz, nl, air, dz, t, ground[m], y, table, meta, planck, secant, weights);
    }
}
