// Fixed layout of the checked 16-band tables. Compile without contraction:
// each product and addition must round in the reference NumPy order.
#include <algorithm>
#include <cmath>

extern "C" void interpolate(int n, const double* coords, const double* column,
                            const int* key, const double* vmr, const double* major,
                            const double* planck, const int* spans, const int* meta,
                            const double* minor, double* tau, double* fraction) {
    for (int j = 0; j < n; ++j) {
        const double* x = coords + 5*j;
        const double* col = column + 20*j;
        const int r = int(x[2]);
        const int jt = std::min(int(x[0]), 12);
        const int jp = std::min(int(x[1]), 57);
        for (int band = 0; band < 16; ++band) {
            const int k = band*2 + r;
            const int a = key[2*k], b = key[2*k+1];
            double* y = tau + 256*j + band*16;
            double* z = fraction + 256*j + band*16;
            for (int t = jt; t <= jt+1; ++t) {
                const double ft = 1 - std::abs(x[0]-t);
                const double ratio = vmr[40*t+2*a+r]/vmr[40*t+2*b+r];
                const double total = col[a] + ratio*col[b];
                const double eta = 8*(total > 0 ? col[a]/total : 0.5);
                const int je = std::min(int(eta), 7);
                for (int e = je; e <= je+1; ++e) {
                    const double f = ft*(1 - std::abs(eta-e));
                    for (int p = jp; p <= jp+1; ++p) {
                        const double h = f*(1 - std::abs(x[1]-p));
                        const int l = ((60*t+p+r)*9+e)*256 + 16*band;
                        for (int m = 0; m < 16; ++m) {
                            y[m] += (h*total)*major[l+m];
                            z[m] += h*planck[l+m];
                        }
                    }
                    for (int i = spans[k]; i < spans[k+1]; ++i) {
                        const int* s = meta + 4*i;
                        double scale = col[s[0]];
                        if (!scale) continue;
                        if (s[1]) {
                            scale *= x[3]*.01/x[4];
                            if (s[2]) {
                                const double mix = col[s[2]]/(col[0]+col[1]);
                                scale *= s[3] ? 1-mix : mix;
                            }
                        }
                        const int l = ((14*i+t)*9+e)*16;
                        for (int m = 0; m < 16; ++m)
                            y[m] += (f*scale)*minor[l+m];
                    }
                }
            }
        }
    }
}
