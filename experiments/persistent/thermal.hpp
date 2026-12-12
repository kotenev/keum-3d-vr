// Difference of two upward clear-sky fluxes. The black boundary and the
// absence of scattering make the downward sweep unnecessary for this signal.
extern "C" void thermal(int cells, int nz, int nl, int workers, const double *air, const double *dz,
                        const double *temp, const double *ground, const double *state, const double *table,
                        const double *meta, const double *planck, const double *secant, const double *weights,
                        double *out) {
#pragma omp parallel for num_threads(workers) schedule(static)
    for (int col = 0; col < 2 * cells; col++) {
        int ctrl = col % cells + 2 * cells * (col / cells), m = ctrl + cells;
        double result = 0;
        for (int band = 0; band < 5; band++) {
            auto source = [&](double t) {
                double v = t - 160.;
                int l = std::min(194, int(v));
                auto a = planck + band * 196 + l;
                return a[0] + (v - l) * (a[1] - a[0]);
            };
            for (int side = 0; side < 2; side++) {
                double up[6][16] = {};
                for (int i = 0; i < nl; i++) {
                    int row = band * nl + i;
                    auto b = meta + row * 17;
                    auto y = state + (m * nz + i) * N;
                    double factor = dz[i] * 1.e-4;
                    double dry = (air[i] - y[12]) * factor;
                    double water = y[12] * factor;
                    double gas[6] = {dry,
                                     water,
                                     y[7] * factor,
                                     state[((ctrl + side * cells) * nz + i) * N + 5] * factor,
                                     y[21] * factor,
                                     1.e-7 * dry};
                    double t = temp[m * nz + i], v = (t - 160.) / 15., self = water / (dry + water);
                    double cont = water * b[2] / t;
                    int l = std::min(12, int(v));
                    double optical[16] = {}, frac[16] = {};
                    for (int ti = l; ti <= l + 1; ti++) {
                        double u = gas[int(b[0])], total = u + b[3 + ti] * gas[int(b[1])];
                        double eta = total > 0 ? 8 * u / total : 4.;
                        int j = std::min(7, int(eta));
                        for (int ei = j; ei <= j + 1; ei++) {
                            double w = (1 - std::abs(v - ti)) * (1 - std::abs(eta - ei));
                            auto k = table + ((row * 14 + ti) * 9 + ei) * 8 * 16;
                            for (int g = 0; g < 16; g++) {
                                optical[g] +=
                                    w * (total * k[g] + cont * ((1 - self) * k[g + 32] + self * k[g + 48]) +
                                         gas[2] * k[g + 64] + gas[3] * k[g + 80] + gas[4] * k[g + 96] +
                                         gas[5] * k[g + 112]);
                                frac[g] += w * k[g + 16];
                            }
                        }
                    }
                    double black = source(t);
                    for (int a = 0; a < 6; a++)
                        for (int g = 0; g < 16; g++) {
                            double src = black * frac[g],
                                   incoming = i ? up[a][g] : source(ground[m]) * frac[g];
                            up[a][g] = src + (incoming - src) * std::exp(-optical[g] * secant[a]);
                        }
                }
                for (int a = 0; a < 6; a++)
                    for (int g = 0; g < 16; g++)
                        result += (1 - 2 * side) * weights[a] * up[a][g];
            }
        }
        out[col] = result;
    }
}
