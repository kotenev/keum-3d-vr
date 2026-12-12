// Angular source iteration for the finite-volume clear-sky equations.
// Intensities use units of 4 pi times photon radiance. Layers run bottom to top.
#include <vector>
#include <algorithm>
#include <cmath>
#include <atomic>

struct Layer {
    int cell;
    double beam, width;
};

extern "C" int sweep(int n, int nw, int m, int workers, double sun, double alb,
    const double *dz, const double *depths, const double *gauss, const double *gw,
    const double *solar, const double *ext, const double *sca, const double *frac,
    const double *emission, const double *phase, const double *mu, const double *wt,
    double *out, double *stats) {
    std::atomic<int> failed(0);
    #pragma omp parallel num_threads(workers)
    {
        const int stride=m*(m+1), cap=16*n;
        std::vector<Layer> layer(cap);
        std::vector<double> coeff(n*stride), trans(cap*m), mean(cap*m), source(cap*m),
            incoming(m), normalize(m+1), prev(cap*m), next(cap*m);
        #pragma omp for schedule(dynamic, 4)
        for (int w=0; w<nw; ++w) {
            int L=0;
            const int base=w*n;
            double scale=solar[w];
            for(int i=0;i<n;++i) {
                const int ix=base+i;
                const double tau=ext[ix]*dz[i], f=frac[ix];
                if (!(tau>0 && f>=0 && f<=1 && sca[ix]>=0 && sca[ix]<=ext[ix])) {failed=1;break;}
                const int parts=int(std::clamp(std::ceil(tau/.75),1.,16.));
                const double step=dz[i]/parts, s=sca[ix]*step;
                double *P=coeff.data()+i*stride;
                std::fill(normalize.begin(),normalize.end(),0.);
                for(int a=0;a<m;++a) for(int b=0;b<=m;++b) {
                    const int j=a*(m+1)+b;
                    P[j]=(1-f)*phase[j]+f*phase[stride+j];
                    normalize[b]+=P[j]*wt[a]*.5;
                }
                for(int a=0;a<m;++a) for(int b=0;b<=m;++b)
                    P[a*(m+1)+b]*=s*(b<m ? .5*wt[b] : 1.)/normalize[b];
                const double *v=depths+4*ix;
                for(int h=0;h<parts;++h) {
                    double beam=0.;
                    for(int j=0;j<8;++j){
                        // Interpolate slant optical depth on one original layer.
                        const double t=3*(h+gauss[j])/parts;
                        const double d=v[0]+t*((v[1]-v[0])+(t-1)*(.5*(v[2]-2*v[1]+v[0])
                            +(t-2)*(v[3]-3*v[2]+3*v[1]-v[0])/6));
                        beam+=gw[j]*std::exp(-std::max(d,0.));
                    }
                    beam*=solar[w];
                    layer[L]={i,beam,1./parts};
                    for(int a=0;a<m;++a) {
                        const int j=L*m+a;
                        const double t=tau/parts/std::abs(mu[a]);
                        trans[j]=std::exp(-t);
                        mean[j]=-std::expm1(-t)/t;
                        source[j]=step*emission[ix]+P[a*(m+1)+m]*beam;
                        scale=std::max(scale,source[j]);
                    }
                    ++L;
                }
            }
            if(failed.load()) continue;
            const double ground=sun*solar[w]*std::exp(-depths[4*base]);
            std::fill(prev.begin(),prev.begin()+L*m,0.);
            int it=0;
            double residual=0.;
            for(;it<750;++it) {
                for(int l=0;l<L;++l) {
                    const double *P=coeff.data()+layer[l].cell*stride;
                    for(int a=0;a<m;++a) {
                        double sum=source[l*m+a];
                        for(int b=0;b<m;++b) sum+=P[a*(m+1)+b]*prev[l*m+b];
                        next[l*m+a]=sum;
                    }
                }
                residual=0.;
                std::fill(incoming.begin(),incoming.end(),0.);
                for(int sign: {1,-1}) {
                    if(sign<0) {
                        double down=ground;
                        for(int a=m/2;a<m;++a) down+=.5*wt[a]*mu[a]*incoming[a];
                        std::fill(incoming.begin(),incoming.begin()+m/2,4*alb*down);
                    }
                    for(int k=0;k<L;++k) {
                        const int l=sign>0 ? L-1-k : k;
                        const int i=layer[l].cell;
                        const double tau=ext[base+i]*dz[i]*layer[l].width;
                        const int start=sign>0 ? m/2 : 0;
                        for(int a=start;a<start+m/2;++a) {
                            const int j=l*m+a;
                            const double B=next[j]/tau;
                            const double value=incoming[a]*mean[j]+B*(1-mean[j]);
                            incoming[a]=incoming[a]*trans[j]+B*(1-trans[j]);
                            residual=std::max(residual,std::abs(value-prev[j]));
                            next[j]=value;
                        }
                    }
                }
                next.swap(prev);
                if (residual <= 2e-12*std::max(1.,scale)) break;
            }
            if(it>=750) {failed=2;continue;}
            stats[2*w]=it+1;
            stats[2*w+1]=residual/std::max(1.,scale);
            for(int l=0;l<L;++l) {
                double field=layer[l].beam;
                for(int a=0;a<m;++a) field+=.5*wt[a]*prev[l*m+a];
                out[base+layer[l].cell]+=field*layer[l].width;
            }
        }
    }
    return failed.load();
}
