// Unit area, kg/m^2 and J/m^2. The caller supplies saturation densities on
// [123,332] K. All cells share thermodynamic coefficients, not water amounts.
#include <algorithm>
#include <cmath>

extern "C" int partition(int cells, int layers, int sub, int scale, double lv, double lf,
                         double width, const double *table, const double *mass,
                         const double *offset, const double *dz, const double *heat,
                         const double *input, double *out) {
    for (int i = 0; i < cells; ++i) {
        const int j = i % layers;
        const double *state = input + 4 * i;
        double total = state[1] + state[2] + state[3];
        double energy = heat[j] * state[0] + lv * state[1] - lf * state[3];
        double lo = 123, hi = 332;
        for (int s = j * sub; s < (j + 1) * sub; ++s) {
            lo = std::max(lo, 123 - offset[s]);
            hi = std::min(hi, 332 - offset[s]);
        }
        double t = std::clamp(state[0], lo, hi);
        for (int it = 0; it < 56; ++it) {
            double q = 0, frozen = 0, fraction = 0, slope = heat[j];
            for (int s = j * sub; s < (j + 1) * sub; ++s) {
                double local = t + offset[s];
                double x = (local - 123) * scale;
                if (!(x >= 0 && x <= 209 * scale))
                    return 1;
                int k = std::min(int(x), 209 * scale - 1);
                double step = table[k + 1] - table[k];
                double sat = (table[k] + (x - k) * step) * dz[s];
                double amount = mass[s] * total;
                double excess = amount * (1 + width) - sat;
                double cover = 0, water = 0;
                if (excess > 0 && amount > 0) {
                    if (sat <= amount * (1 - width)) {
                        cover = 1;
                        water = amount - sat;
                    } else {
                        cover = excess / (2 * width * amount);
                        water = 0.5 * cover * excess;
                    }
                }
                double cold = std::clamp((273.15 - local) / 20., 0., 1.);
                slope += (lv + lf * cold) * cover * step * scale * dz[s];
                if (cold > 0 && cold < 1)
                    slope += lf * water / 20.;
                fraction += mass[s] * cover;
                frozen += cold * water;
                q += water;
            }
            double vap = std::max(0., total - q);
            double diff = (heat[j] * t + lv * vap - lf * frozen - energy) / heat[j];
            if (std::abs(diff) < 1.e-10) {
                double *dst = out + 5 * i;
                dst[0] = (energy - lv * vap + lf * frozen) / heat[j];
                dst[1] = vap;
                dst[2] = std::max(0., q - frozen);
                dst[3] = frozen;
                dst[4] = std::clamp(fraction, 0., 1.);
                break;
            }
            if (it == 55)
                return 2;
            if (diff > 0)
                hi = t;
            else
                lo = t;
            double candidate = t - diff * heat[j] / slope;
            t = (candidate > lo && candidate < hi && it < 12) ? candidate : (lo + hi) / 2;
        }
    }
    return 0;
}
