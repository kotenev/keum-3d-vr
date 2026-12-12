// Adding method for the existing clear-sky two-stream finite-volume equations.
// All Python arrays are double, row-major, with wavelength as the outer index.
#include <algorithm>
#include <cmath>
#include <vector>

struct Layer {
    int cell;
    double width, direct, a, b, q, slope, offset, down_u, down_d, down_q;
};

extern "C" int column(int n, int nw, double sun, double albedo,
                      const double *dz, const double *path, const double *weights,
                      const double *ground, const double *phase, const double *solar,
                      const double *ext, const double *sca, const double *fraction,
                      const double *emission, double *out) {
    constexpr double pi = 3.14159265358979323846;
    std::vector<Layer> layers;
    layers.reserve(16*n);
    for (int w=0; w<nw; ++w) {
        const int base = n*w;
        layers.clear();
        double optical = 0;
        for (int i=0; i<n; ++i) optical += ground[i]*ext[base+i];
        double reflect = albedo, source = albedo/pi*sun*solar[w]*std::exp(-optical);
        for (int i=0; i<n; ++i) {
            const int j = base+i;
            const int count = int(std::clamp(std::ceil(ext[j]*dz[i]/.75), 1., 16.));
            const double width = dz[i]/count;
            const double tau = ext[j]*width, s = sca[j]*width;
            const double d = 2*tau, f = fraction[j];
            if (!(tau>0 && s>=0 && s<=tau && f>=0 && f<=1)) return 1;
            const double a = tau < 1e-6 ? 1-d/2+d*d/6-d*d*d/24 : -std::expm1(-d)/d;
            const double b = tau < 1e-6 ? 1-d/3+d*d/12 : (1-a)/tau;
            const double h = 2*a, tr = std::exp(-d);
            // Symmetric phase for ±1/2. Columns are normalized after mixing.
            auto mix = [&](int k){return (1-f)*phase[k]+f*phase[k+4];};
            const double norm = mix(0)+mix(1), beam = mix(2)+mix(3);
            const double x = s*mix(0)/norm, y = s*mix(1)/norm;
            const double diag = 1-b*x, off = b*y, det = diag*diag-off*off;
            if (!(det>0 && beam>0 && norm>0)) return 2;
            const double m = diag/det, v = off/det;
            const double u = m*x+v*y, r = m*y+v*x;
            const double t = tr+h*a*u, back = h*a*r;
            for (int k=0; k<count; ++k) {
                const double *rays = path+((i*136+count*(count-1)/2+k)*n+i)*8;
                double depths[8] = {};
                for (int l=i; l<n; ++l) {
                    const double beta = ext[base+l];
                    for (int g=0; g<8; ++g) depths[g] += rays[g]*beta;
                    rays += 8;
                }
                double direct = 0;
                for (int g=0; g<8; ++g) direct += weights[g]*std::exp(-depths[g]);
                direct *= solar[w]*.5;
                const double q = emission[j]*width/(4*pi);
                const double up = q+s*direct/(2*pi)*mix(2)/beam;
                const double down = q+s*direct/(2*pi)*mix(3)/beam;
                const double e0 = h*(m*up+v*down), e1 = h*(m*down+v*up);
                // Eliminate upward incoming intensity using the stack below.
                const double denom = 1-reflect*back;
                if (!(denom>0)) return 3;
                const double slope = reflect*t/denom, offset = (reflect*e1+source)/denom;
                layers.push_back({i,1./count,direct,a*(m+v),b*(m+v),up+down,
                                  slope,offset,back,t,e1});
                reflect = t*slope+back;
                source = t*offset+e0;
            }
        }
        double down = 0;
        for (auto it=layers.rbegin(); it!=layers.rend(); ++it) {
            const auto &l = *it;
            const double up = l.slope*down+l.offset;
            const double mean = l.direct+2*pi*(l.a*(up+down)+l.b*l.q);
            if (!(mean>=0 && std::isfinite(mean))) return 4;
            out[base+l.cell] += mean*l.width;
            down = l.down_u*up+l.down_d*down+l.down_q;
        }
    }
    return 0;
}
