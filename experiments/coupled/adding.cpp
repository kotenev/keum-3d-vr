// Discrete ordinates with layer-mean source, azimuth-averaged Rayleigh and
// isotropic transport scattering. Incoming and outgoing rays have units 4 pi I.
// Elimination of the two source moments makes adding quadratic in angle count.
#include <vector>
#include <cmath>
#include <atomic>
#include <algorithm>
constexpr int M = 12;
struct Layer {
    double R[M][M], f[M], tr[M], avg[M], b[2], L[2][M], beam;
};
extern "C" int adding(int n, int nw, int m, int threads, double sun, double alb,
    const double *mu, const double *wt, const double *tau, const double *sca,
    const double *ray, const double *emit, const double *solar,
    double *scalar, double *net) {
    if (m<1 || m>M || n<1 || nw<1 || threads<1) return 1;
    double p[M], ps=(3*sun*sun-1)/2;
    for(int j=0;j<m;j++) p[j]=(3*mu[j]*mu[j]-1)/2;
    std::atomic<int> failure(0);
    #pragma omp parallel num_threads(threads)
    {
        std::vector<Layer> layer(n+1);
        #pragma omp for schedule(dynamic,16)
        for (int w=0;w<nw;w++) {
            double *flux=net+w*(n+1);
            double direct=solar[w];
            flux[n]=sun*direct;
            for(int i=n-1;i>=0;i--) {
                const double t=tau[w*n+i]/sun;
                layer[i].beam=direct*(-std::expm1(-t)/t);
                direct*=std::exp(-t);
                flux[i]=sun*direct;
            }
            // U = R D + f at the bottom of each cell.
            for(int a=0;a<m;a++) {
                layer[0].f[a]=4*alb*flux[0];
                for(int j=0;j<m;j++) layer[0].R[a][j]=2*alb*wt[j]*mu[j];
            }
            for(int i=0;i<n;i++) {
                Layer &v=layer[i], &next=layer[i+1];
                int ix=w*n+i;
                double t=tau[ix], om=sca[ix]/t, r=.5*ray[ix]/t;
                double h[M], g[M], a0[M], a2[M], z0[M], z2[M];
                double d00=1, d01=0, d10=0, d11=1;
                double b0=emit[ix]/t+om*v.beam, b2=r*ps*v.beam;
                for(int j=0;j<m;j++) {
                    double y=t/mu[j];
                    h[j]=-std::expm1(-y);
                    v.tr[j]=1-h[j];
                    v.avg[j]=h[j]/y;
                    g[j]=wt[j]*.5*v.avg[j];
                    double c=wt[j]*(1-v.avg[j]);
                    d00-=om*c; d01-=om*c*p[j];
                    d10-=r*c*p[j]; d11-=r*c*p[j]*p[j];
                    b0+=om*g[j]*v.f[j]; b2+=r*g[j]*p[j]*v.f[j];
                }
                // Substitute U = R(T D + H B) + f into the moment equations.
                for(int a=0;a<m;a++) {
                    double u0=0,u2=0,l0=0,l2=0;
                    for(int j=0;j<m;j++) {
                        u0+=v.R[a][j]*h[j]; u2+=v.R[a][j]*h[j]*p[j];
                        l0+=g[j]*v.R[j][a]; l2+=g[j]*p[j]*v.R[j][a];
                    }
                    d00-=om*g[a]*u0; d01-=om*g[a]*u2;
                    d10-=r*p[a]*g[a]*u0; d11-=r*p[a]*g[a]*u2;
                    a0[a]=om*(g[a]+l0*v.tr[a]);
                    a2[a]=r*(p[a]*g[a]+l2*v.tr[a]);
                    z0[a]=h[a]+v.tr[a]*u0;
                    z2[a]=h[a]*p[a]+v.tr[a]*u2;
                }
                const double det=d00*d11-d01*d10;
                if(!(det>0)) { failure=2; break; }
                v.b[0]=(d11*b0-d01*b2)/det; v.b[1]=(d00*b2-d10*b0)/det;
                for(int j=0;j<m;j++) {
                    v.L[0][j]=(d11*a0[j]-d01*a2[j])/det;
                    v.L[1][j]=(d00*a2[j]-d10*a0[j])/det;
                }
                for(int a=0;a<m;a++) {
                    next.f[a]=v.tr[a]*v.f[a]+z0[a]*v.b[0]+z2[a]*v.b[1];
                    for(int j=0;j<m;j++)
                        next.R[a][j]=v.tr[a]*v.R[a][j]*v.tr[j]+z0[a]*v.L[0][j]+z2[a]*v.L[1][j];
                }
            }
            if(failure.load()) continue;
            double down[M]={}, incoming[M];
            for(int j=0;j<m;j++) flux[n]-=.5*wt[j]*mu[j]*layer[n].f[j];
            for(int i=n-1;i>=0;i--) {
                Layer &v=layer[i];
                double b0=v.b[0], b2=v.b[1], mean=v.beam;
                for(int j=0;j<m;j++) {
                    incoming[j]=down[j];
                    b0+=v.L[0][j]*down[j]; b2+=v.L[1][j]*down[j];
                }
                for(int j=0;j<m;j++)
                    down[j]=v.tr[j]*incoming[j]+(1-v.tr[j])*(b0+p[j]*b2);
                for(int j=0;j<m;j++) {
                    double up=v.f[j];
                    for(int k=0;k<m;k++) up+=v.R[j][k]*down[k];
                    flux[i]+=.5*wt[j]*mu[j]*(down[j]-up);
                    mean+=wt[j]*(.5*v.avg[j]*(incoming[j]+up)+(1-v.avg[j])*(b0+p[j]*b2));
                }
                scalar[w*n+i]=mean;
            }
        }
    }
    return failure.load();
}
