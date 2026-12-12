// Use the same nonlinear solver for the 22 lower and 12 upper species.
#include "../persistent/neutral.cpp"

// Precomputed temperature-dependent rates, with the four photorates supplied
// separately at each altitude. Inactive slots carry zero stoichiometric weight.
extern "C" int plasma(const Reaction *rx, int cells, int nz, int workers, double dt, const double *rates,
                      double *state) {
    int failure = 0;
#pragma omp parallel for num_threads(workers) schedule(static) reduction(max : failure)
    for (int i = 0; i < cells * nz; i++) {
        double y[N] = {};
        std::copy_n(state + i * 12, 12, y);
        Rate k[R] = {};
        for (int j = 0; j < 33; j++)
            k[j].low = rates[i * 33 + j];
        int splits = 0, iters = 0;
        if (!implicit(rx, k, y, dt, 0, splits, iters))
            failure = std::max(failure, i + 1);
        std::copy_n(y, 12, state + i * 12);
    }
    return failure;
}

// Symmetric two-stream layer adding. Transfer is computed before chemistry.
// Downward net flux is positive and the vertical grid starts at the surface.
extern "C" int solar_step(const Reaction *rx, int cells, int nz, int nw, int workers, double dt, const int *ids,
                        const double *spec, const double *solar, const double *dz, const double *air,
                        const double *temp, const double *mu, const double *scale, const double *albedo,
                        const double *cloud, double *state, double *flux, double *photo) {
    int failure = 0;
#pragma omp parallel for num_threads(workers) schedule(dynamic, 2) reduction(max : failure)
    for (int col = 0; col < cells; col++) {
        auto y = state + col * nz * N;
        auto t = temp + col * nz;
        auto net = flux + col * (nz + 1);
        auto j = photo + col * nz * P;
        std::vector<double> reflect(nz + 1), trans(nz), mean(nz);
        reflect[0] = albedo[col];
        if (scale[col] > 0)
            for (int w = 0; w < nw; w++) {
                for (int i = 0; i < nz; i++) {
                    double v = (t[i] - 160.) * .5;
                    int lo = std::min(99, int(v));
                    auto s = spec + (lo * nw + w) * (A + P);
                    double gas = 0.;
                    for (int a = 0; a < A; a++)
                        gas += y[i * N + ids[a]] * (s[a] + (v - lo) * (s[a + nw * (A + P)] - s[a]));
                    double tau = gas * dz[i] / mu[col], attenuation = std::exp(-tau);
                    mean[i] = tau < 1.e-6 ? 1. - .5 * tau : (1. - attenuation) / tau;
                    double scatter = dz[i] * air[i] * solar[2 * w + 1] + cloud[col * nz + i];
                    double back = scatter / (2 * mu[col] + scatter);
                    double r = attenuation * back, through = attenuation * (1 - back);
                    trans[i] = through / (1. - r * reflect[i]);
                    reflect[i + 1] = r + through * trans[i] * reflect[i];
                }
                double down = scale[col];
                double incoming = solar[2 * w] * mu[col];
                net[nz] += incoming * down * (1. - reflect[nz]);
                for (int i = nz - 1; i >= 0; i--) {
                    double bottom = down * trans[i];
                    double total = mean[i] * (down + bottom * reflect[i]);
                    double v = (t[i] - 160.) * .5;
                    int lo = std::min(99, int(v));
                    auto s = spec + (lo * nw + w) * (A + P) + A;
                    for (int a = 0; a < P; a++)
                        j[i * P + a] += total * (s[a] + (v - lo) * (s[a + nw * (A + P)] - s[a]));
                    net[i] += incoming * bottom * (1. - reflect[i]);
                    down = bottom;
                }
            }
        for (int i = 0; i < nz; i++) {
            Rate k[R];
            prepare(rx, t[i], j + i * P, k);
            int splits = 0, iters = 0;
            if (!implicit(rx, k, y + i * N, dt, 0, splits, iters))
                failure = std::max(failure, col * nz + i + 1);
        }
    }
    return failure;
}
