// SSPRK2 on a frozen staggered mass flux with limited piecewise linear states.
#include <vector>
#include <algorithm>
#include <cmath>

static double slope(double a, double b) {
    return a*b>0 ? std::copysign(.5*std::min(std::abs(a),std::abs(b)),a) : 0.;
}

extern "C" int transport(int nz, int n, double dx, double dt, double k,
    const double *rho, const double *f0, const double *f1, const double *f2,
    const double *initial, double *rate) {
    const int plane=n*n, size=plane*nz;
    const double *wind[]={f0,f1,f2};
    std::vector<double> first(size), face(size);
    for(int stage=0;stage<2;stage++) {
        const double *x=stage?first.data():initial;
        std::fill(rate,rate+size,0.);
        for(int d=0;d<3;d++) {
            const int stride=d==0?plane:(d==1?n:1);
            const int len=d==0?nz:n;
            for(int z=0;z<nz;z++) {
                const double mix=.5*k*(rho[z]+rho[std::min(nz-1,z+(d==0))])/dx;
                for(int y=0;y<n;y++) for(int a=0;a<n;a++) {
                    const int i=z*plane+y*n+a, j=d==0?z:(d==1?y:a);
                    if(d==0 && j==len-1) {face[i]=0;continue;}
                    const int next=i+(j==len-1?1-len:1)*stride;
                    const int prev=i+(j==0?len-1:-1)*stride;
                    const int after=next+(j==len-2?1-len:1)*stride;
                    double delta=x[next]-x[i], flux=wind[d][i];
                    double left=(d==0 && j==0)?0.:slope(x[i]-x[prev],delta);
                    double right=(d==0 && j==len-2)?0.:slope(delta,x[after]-x[next]);
                    face[i]=flux*(flux>=0?x[i]+left:x[next]-right)-mix*delta;
                }
            }
            for(int start=0;start<size;start+=len*stride)
                for(int j=0;j<len*stride;j++)
                    rate[start+j]+=face[start+j+(j<stride?len-1:-1)*stride]-face[start+j];
        }
        for(int z=0;z<nz;z++) {
            double scale=1./(rho[z]*dx);
            for(int i=z*plane;i<(z+1)*plane;i++) {
                if(stage) rate[i]=.5*(rate[i]*scale+(first[i]-initial[i])/dt);
                else first[i]=initial[i]+dt*rate[i]*scale;
            }
        }
    }
    return 0;
}
