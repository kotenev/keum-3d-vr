"""Local anelastic moist convection. Periodic horizontal box with impermeable lids."""
from functools import lru_cache
import argparse
from pathlib import Path
import numpy as np
from scipy.fft import fftn, ifftn, dct, idct
from scipy.constants import Avogadro
from labs.concave.advanced.dynamics import saturation_vapour_pressure
from . import ROOT, save, sha
from . import infrared as ir

CP, RD, GRAV = 1004.,287.,9.80665
LV, LF = 2.5e6,3.34e5
DZ = 400.
VERTICAL = 20
CASES = {"base":(16,4.,120,True),"half_dt":(16,2.,120,True),
         "fine":(24,4.,120,True),"passive":(16,4.,120,False)}


def shift(x,delta,axis):
    return np.roll(x,delta,axis=axis)


def divergence(flux,spacing):
    return sum((f-shift(f,1,i))/spacing[i] for i,f in enumerate(flux))


@lru_cache(maxsize=4)
def inverse(shape,spacing):
    basis = [4*np.sin(np.pi*np.arange(n)/(n*(2 if i==0 else 1)))**2/d**2
             for i,(n,d) in enumerate(zip(shape,spacing))]
    lam = basis[0][:,None,None]+basis[1][None,:,None]+basis[2][None,None,:]
    lam[0,0,0]=np.inf
    return -1/lam


def project(flux,spacing):
    """Project face mass fluxes. DCT-II gives a discrete Neumann vertical Laplacian."""
    flux[0][-1]=0.
    rhs = divergence(flux,spacing)
    modes = fftn(dct(rhs,axis=0,norm="ortho"),axes=(1,2))
    pressure = idct(ifftn(modes*inverse(rhs.shape,spacing),axes=(1,2)).real,axis=0,norm="ortho")
    for i,f in enumerate(flux):
        f -= (shift(pressure,-1,i)-pressure)/spacing[i]
    flux[0][-1]=0.
    return flux


def tendency(x,flux,rho,spacing,K=5.):
    """Upwind finite-volume advection plus conservative turbulent mixing."""
    faces = []
    for i,f in enumerate(flux):
        nxt = shift(x,-1,i)
        mixed = .5*(rho+shift(rho,-1,i))*K*(nxt-x)/spacing[i]
        faces.append(f*np.where(f>=0,x,nxt)-mixed)
    faces[0][-1]=0.
    return -divergence(faces,spacing)/rho


def partition(t,vapor,liquid,ice,p):
    """Saturation adjustment at fixed moist enthalpy, mixed phase over 253–273 K."""
    water = vapor+liquid+ice
    energy = CP*t+LV*vapor-LF*ice
    def trial(value):
        cold = np.clip((273.15-value)/20.,0,1)
        es = ((1-cold)*saturation_vapour_pressure(value)
              +cold*saturation_vapour_pressure(np.minimum(value,273.15),"ice"))
        gas = np.minimum(water,.622*es/(p-es))
        frozen = (water-gas)*cold
        return gas,frozen,CP*value+LV*gas-LF*frozen-energy
    lo,hi = t-25.,t+25.
    if np.any(trial(lo)[2]>0) or np.any(trial(hi)[2]<0):
        raise ArithmeticError("Unbracketed temperature")
    for _ in range(25):
        mid = (lo+hi)/2
        residual = trial(mid)[2]
        lo,hi = np.where(residual<0,mid,lo),np.where(residual<0,hi,mid)
    gas,frozen,_ = trial((lo+hi)/2)
    temp = (energy-LV*gas+LF*frozen)/CP
    return temp,gas,(water-gas)-frozen,frozen


def average(x):
    z,n,_ = x.shape
    return x.reshape(z,4,n//4,4,n//4).mean(axis=(2,4)).reshape(z,16)


def expand(x,n):
    return x.reshape(-1,4,4).repeat(n//4,axis=1).repeat(n//4,axis=2)


def exchange(t,vapor,liquid,ice,ozone,ground,p,edges,rho):
    """Independent 4x4 radiation columns. Join to static clear RRTMGP upper atmosphere."""
    n = t.shape[1]
    d = ir.load("compare")
    upper = np.flatnonzero(d["p_lev"][:,2]<edges[-1])
    full_edges = np.r_[edges,d["p_lev"][upper,2]]
    pressure = np.sqrt(full_edges[:-1]*full_edges[1:])
    def join(field,key):
        return np.vstack((average(field),np.repeat(d[key][upper-1,2,None],16,axis=1)))
    temp = join(t,"t_lay")
    mix = dict(h2o=join(vapor/.622,"h2o"),o3=join(ozone,"o3"),co2=420e-6,
               ch4=1.9e-6,n2o=335e-9,n2=.7808,o2=.2095)
    dry = -np.diff(full_edges)[:,None]*Avogadro/(9.80665*(.0289647+.01801528*mix["h2o"])*1e4)
    profile = {k:v.ravel() if isinstance(v,np.ndarray) else v for k,v in mix.items()}
    coeff = ir.gas_optics(np.repeat(pressure,16),temp.ravel(),dry.ravel(),profile)
    tau,frac = [x.reshape(*temp.shape,256) for x in coeff]
    water = average(liquid*rho)*DZ*1000
    frozen = average(ice*rho)*DZ*1000
    absorb,_ = ir.particles(water,frozen)
    tau[:len(t)] += absorb
    surf = average(ground[None,...])[0]
    up,down,_ = ir.solve(tau,frac,temp,surf,order=4)
    net = (down-up).sum(-1)
    # Prescribed shortwave at the 8 km lid. Remove reflected energy at each cloud.
    sw = np.zeros_like(net[:len(t)+1])
    sw[-1] = 570.
    sw_abs = np.zeros_like(water)
    reflected = np.zeros(16)
    for i in reversed(range(len(t))):
        extinction = .125*water[i]+.032*frozen[i]
        intercepted = sw[i+1]*(-np.expm1(-.16*extinction))
        sw_abs[i] = intercepted*.08
        reflected += intercepted*.92
        sw[i] = sw[i+1]-intercepted
    solar_ground = .85*sw[0]
    net_surface = net[0]+solar_ground
    heat = np.diff(net[:len(t)+1],axis=0)+sw_abs
    balance = heat.sum(0)+net_surface-(net[len(t)]+570-reflected-.15*sw[0])
    if max(abs(balance))>1.e-7:
        raise ArithmeticError("Radiation balance")
    return expand(heat,n)/(CP*rho*DZ),expand(net_surface[None,:],n)[0],dict(
           olr=float(up[-1].sum(-1).mean()),down_ir=float(down[0].sum(-1).mean()),
           cloud_reflected=float(reflected.mean()),max_flux_error=float(max(abs(balance))))


def simulate(n,dt,interval,feedback):
    spacing = (DZ,12000./n,12000./n)
    z = np.arange(VERTICAL+1)*DZ
    edges = 101480*(1-.0065*z/300.)**(GRAV/(RD*.0065))
    p = np.sqrt(edges[:-1]*edges[1:])[:,None,None]
    rho = -np.diff(edges)[:,None,None]/(DZ*GRAV)
    exner = (p/1.e5)**(RD/CP)
    Z,Y,X = np.meshgrid(z[:-1]+DZ/2,(np.arange(n)+.5)*spacing[1],(np.arange(n)+.5)*spacing[2],indexing="ij")
    bubble = np.exp(-((X-5400)**2+(Y-5900)**2)/1500**2-((Z-1600)/1100)**2)
    base = 300-.0065*Z
    initial = base+1.6*bubble
    sat = saturation_vapour_pressure(base)
    vapor = (.74+.36*bubble)*.622*sat/(p-sat)
    ref_vapor = .74*.622*sat/(p-sat)
    liquid = np.zeros_like(X)
    ice,rain = liquid.copy(),liquid.copy()
    ozone = (35+2*Z/1000)*1e-9
    theta = initial/exner
    ground = np.full((n,n),302.)
    rainout = np.zeros_like(ground)
    face_density = [.5*(rho+shift(rho,-1,i)) for i in range(3)]
    flux = [liquid.copy(),rho*(1.5+0*X),rho*(4.+.0005*Z)]
    def total(q):
        return float((rho*q).sum()*DZ/n**2)
    water0,ozone0 = total(vapor),total(ozone)
    history,frames = [],[]
    maximum_div = max_cfl = 0.
    for step in range(round(1200/dt)+1):
        now = step*dt
        t = theta*exner
        winds = [f/r for f,r in zip(flux,face_density)]
        center = [.5*(v+shift(v,1,i)) for i,v in enumerate(winds)]
        if now%interval==0:
            heating,surface,metrics = exchange(t,vapor,liquid,ice,ozone,ground,p,edges,rho)
            history.append(dict(time_s=now,liquid_kg_m2=total(liquid),ice_kg_m2=total(ice),
                       rain_kg_m2=total(rain),precip_kg_m2=rainout.mean(),peak_w=center[0].max(),
                       min_w=center[0].min(),ground_K=ground.mean(),**metrics))
            frames.append(np.array([*center,t,vapor,liquid,ice,rain,ozone],dtype=np.float32))
        if now>=1200:
            break
        cfl = dt*sum(np.maximum(f,0)/r+np.maximum(-shift(f,1,i),0)/r
                     for i,(f,r) in enumerate(zip(flux,[rho*h for h in spacing])))
        max_cfl=max(max_cfl,float(cfl.max()+dt*5/DZ))
        if max_cfl>=.85:
            raise ArithmeticError(("CFL",max_cfl))
        acceleration = [tendency(v,flux,rho,spacing,20.) for v in center]
        acceleration[0] += GRAV*((t-base)/base+.61*(vapor-ref_vapor)-liquid-ice-rain)
        acceleration[1] -= 9.4e-5*center[2]
        acceleration[2] += 9.4e-5*center[1]
        theta,vapor,liquid,ice,rain,ozone = [
            q+dt*tendency(q,flux,rho,spacing) for q in (theta,vapor,liquid,ice,rain,ozone)]
        if feedback:
            sensible = 12*(ground-t[0])
            theta += dt*heating/exner
            theta[0] += dt*sensible/(rho[0]*DZ*CP*exner[0])
            ground += dt*(surface-sensible)/2.e5
        t,vapor,liquid,ice = partition(theta*exner,vapor,liquid,ice,p)
        theta = t/exner
        converted = np.maximum(0.,liquid-.00035)*(-np.expm1(-dt/300))
        rain += converted
        liquid -= converted
        for tracer,speed in ((rain,5.),(ice,.35)):
            fall = speed*tracer*rho
            rainout += dt*fall[0]
            above = shift(fall,-1,0)
            above[-1]=0.
            tracer += dt*(above-fall)/(DZ*rho)
        if min(x.min() for x in (vapor,liquid,ice,rain,ozone))< -1e-13:
            raise ArithmeticError("Negative tracer")
        for i,a in enumerate(acceleration):
            flux[i] += dt*face_density[i]*.5*(a+shift(a,-1,i))
        project(flux,spacing)
        maximum_div=max(maximum_div,float(abs(divergence(flux,spacing)).max()))
    water = total(vapor+liquid+rain+ice)+rainout.mean()
    if abs(water/water0-1)>1.e-9 or maximum_div>1.e-10 or abs(total(ozone)/ozone0-1)>1.e-9:
        raise ArithmeticError("Mass drift")
    return dict(n=n,dt=dt,spacing=spacing,feedback=feedback,history=history,max_cfl=max_cfl,
                water_drift=water/water0-1,ozone_drift=total(ozone)/ozone0-1,max_divergence=maximum_div),frames


def run(folder,key):
    result,frames = simulate(*CASES[key])
    folder.mkdir(exist_ok=True,parents=True)
    file = folder/f"{key}.npz"
    with file.open("xb") as f:
        np.savez_compressed(f,frames=np.stack(frames),fields=["w","v","u","T","qv","ql","qi","qr","o3"])
    print(key,result["history"][-1],flush=True)
    save(folder/f"{key}.json",dict(result,fields_sha256=sha(file.read_bytes()),code=sha(Path(__file__).read_bytes())))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,default=ROOT/"weather")
    parser.add_argument("--case",choices=CASES)
    args = parser.parse_args()
    for key in ([args.case] if args.case else CASES):
        run(args.folder,key)
