"""Longwave correlated-k transport, bottom first. Gas columns in molecules/cm²."""
from functools import lru_cache
import json
import numpy as np
from scipy.constants import Avogadro
from .tables import TABLE
from . import ROOT, sha, save


@lru_cache(maxsize=3)
def load(name):
    path = TABLE/(name+".npz")
    if json.loads((TABLE/"sources.json").read_bytes())[path.name]["sha256"] != sha(path.read_bytes()):
        raise ValueError("Coefficient checksum")
    with np.load(path,allow_pickle=False) as data:
        return {k: ([b"".join(row).strip().decode() for row in a] if a.dtype.kind=="S"
                   else a.astype(float if a.dtype.kind=="f" else int)) for k,a in data.items()}


def gas_optics(pressure, temperature, dry, mixing):
    """Trilinear interpolation in T, log pressure and the binary gas coordinate."""
    g = load("gas")
    p, t = np.asarray(pressure), np.asarray(temperature)
    n = len(t)
    if (p.shape!=t.shape or np.shape(dry)!=p.shape or np.min(dry)<=0 or
            t.min()<160 or t.max()>355 or p.min()<g["press_ref"][-1] or p.max()>g["press_ref"][0]):
        raise ValueError("Outside gas tables")
    names = ["dry"]+g["gas_names"]
    col = np.stack([dry]+[dry*mixing.get(k,0.) for k in names[1:]],axis=1)
    if not np.all(np.isfinite(col)) or col.min()<0:
        raise ValueError("Invalid mixing ratio")
    tau = np.zeros((n,256))
    frac = np.zeros_like(tau)
    temp = np.interp(t,g["temp_ref"],np.arange(14))
    press = np.interp(-np.log(p),-np.log(g["press_ref"]),np.arange(59))
    jt = np.minimum(temp.astype(int),12)
    jp = np.minimum(press.astype(int),57)
    region = (p<=g["press_ref_trop"]).astype(int)
    minor = dict(zip(g["identifier_minor"],g["gas_minor"]))
    for b,(lo,hi) in enumerate(g["bnd_limits_gpt"]):
        band = slice(lo-1,hi)
        pair = g["key_species"][b,region].copy()
        pair[(pair==0).all(1)] = 2
        a, c = pair.T
        rows = np.arange(n)
        minor_terms = []
        for r,side in enumerate(("lower","upper")):
            limits = g["minor_limits_gpt_"+side]
            for i in np.flatnonzero(limits[:,0]==lo):
                if limits[i,1]!=hi:
                    raise ValueError("Unexpected band layout")
                identifier = g["minor_gases_"+side][i]
                scale = col[:,names.index(minor[identifier])]*(region==r)
                if not np.any(scale):
                    continue
                if g["minor_scales_with_density_"+side][i]:
                    scale *= p*.01/t
                    gas = g["scaling_gas_"+side][i]
                    if gas:
                        vmr = col[:,names.index(gas)]/(dry+col[:,1])
                        scale *= 1-vmr if g["scale_by_complement_"+side][i] else vmr
                start = g["kminor_start_"+side][i]-1
                minor_terms.append((g["kminor_"+side][:,:,start:start+hi-lo+1],scale))
        for ti in (jt,jt+1):
            ft = 1-abs(temp-ti)
            ratio = g["vmr_ref"][ti,a,region]/g["vmr_ref"][ti,c,region]
            total = col[rows,a]+ratio*col[rows,c]
            eta = 8*np.divide(col[rows,a],total,out=np.full(n,.5),where=total>0)
            je = np.minimum(eta.astype(int),7)
            for ei in (je,je+1):
                f = ft*(1-abs(eta-ei))
                for pi in (jp,jp+1):
                    interp = f*(1-abs(press-pi))
                    idx = (ti,pi+region,ei,band)
                    tau[:,band] += (interp*total)[:,None]*g["kmajor"][idx]
                    frac[:,band] += interp[:,None]*g["plank_fraction"][idx]
                for data,scale in minor_terms:
                    tau[:,band] += (f*scale)[:,None]*data[ti,ei]
    if not (np.all(np.isfinite(tau)) and tau.min()>=0 and frac.min()>=0):
        raise ArithmeticError("Invalid optical coefficients")
    return tau,frac


def particles(liquid, ice, radius=12., diameter=95.):
    """Water paths in g/m². Return absorption and transport scattering optical depth."""
    table = load("cloud")
    def interp(phase, size, bounds):
        a,b = bounds
        if not a<=size<=b:
            raise ValueError("Size outside optics tables")
        def field(name):
            values = table[name+phase]
            if phase=="ice":
                values = values[1]  # intermediate roughness
            x = (size-a)/(b-a)*(values.shape[1]-1)
            i = min(int(x),values.shape[1]-2)
            return values[:,i]*(1-x+i)+values[:,i+1]*(x-i)
        extinction,omega,g = map(field,("ext","ssa","asy"))
        return np.stack((extinction*(1-omega),extinction*omega*(1-g)),axis=0)
    water = interp("liq",radius,(table["radliq_lwr"],table["radliq_upr"]))
    frozen = interp("ice",diameter,(table["diamice_lwr"],table["diamice_upr"]))
    return tuple(np.asarray(liquid)[...,None]*x+np.asarray(ice)[...,None]*y for x,y in zip(water,frozen))


def planck(temp,frac):
    g = load("gas")
    t = np.asarray(temp)
    if not np.all((160<=t)&(t<=355)):
        raise ValueError("Outside Planck table")
    i = np.minimum((t-160).astype(int),194)
    f = t-160-i
    values = g["totplnk"].T
    band = (1-f[...,None])*values[i]+f[...,None]*values[i+1]
    return np.pi*frac*np.repeat(band,16,axis=-1)


def solve(tau, frac, temp, ground, emissivity=.98, order=6, scattering=None):
    """Isothermal cells, local thermodynamic equilibrium, diffuse surface reflection.
    Optional transport scattering uses isotropic source iteration after removing the
    forward peak. Fluxes are hemisphere integrals in W/m² per g-point.
    """
    if np.min(tau)<0 or not 0<=emissivity<=1 or order<1:
        raise ValueError("Invalid longwave setup")
    x,w = np.polynomial.legendre.leggauss(order)
    mu = .5*(x+1)
    total = tau if scattering is None else tau+scattering
    omega = np.zeros_like(tau) if scattering is None else np.divide(
        scattering,total,out=np.zeros_like(total),where=total>0)
    src = planck(temp,frac)
    bottom = planck(ground,frac[0])
    emission = src.copy()
    shape = (len(tau)+1,)+tau.shape[1:]
    up,down = np.zeros(shape),np.zeros(shape)
    for iteration in range(120):
        mean = np.zeros_like(tau)
        down.fill(0)
        up.fill(0)
        for direction in (-1,1):
            for m,weight in zip(mu,w):
                depth = total/m
                delta = -np.expm1(-depth)
                avg = np.divide(delta,depth,out=np.ones_like(delta),where=depth>0)
                if direction<0:
                    ray = np.zeros_like(bottom)
                    layers = reversed(range(len(temp)))
                else:
                    ray = emissivity*bottom+(1-emissivity)*down[0]
                    up[0] += weight*m*ray
                    layers = range(len(temp))
                for i in layers:
                    if scattering is not None:
                        mean[i] += weight*.25*(emission[i]+avg[i]*(ray-emission[i]))
                    ray = ray+delta[i]*(emission[i]-ray)
                    if direction<0:
                        down[i] += weight*m*ray
                    else:
                        up[i+1] += weight*m*ray
        if scattering is None:
            break
        new = (1-omega)*src+omega*mean
        if np.max(abs(new-emission)) < 1e-10:
            break
        emission = new
    else:
        raise ArithmeticError("Longwave iteration failed")
    if not (np.isfinite(up+down).all() and up.min()>=0 and down.min()>=0):
        raise ArithmeticError("Nonphysical flux")
    return up,down,iteration+1


def reference(index):
    d = {k:v[:,index] for k,v in load("compare").items()}
    mix = dict(h2o=d["h2o"],o3=d["o3"],co2=348e-6,ch4=1650e-9,n2o=306e-9,n2=.7808,o2=.2095)
    dry = -np.diff(d["p_lev"])*Avogadro/(9.80665*(.0289647+.01801528*d["h2o"])*1e4)
    tau,frac = gas_optics(d["p_lay"],d["t_lay"],dry,mix)
    absorption,scattering = particles(d["lwp"],d["iwp"])
    return d,tau,frac,absorption,scattering


def compare():
    results = []
    for index in (0,2):
        d,tau,frac,absorption,scattering = reference(index)
        for order,scatter in [(2,False),(4,False),(8,False),(16,False),(8,True)]:
            up,down,n = solve(tau+absorption,frac,d["t_lay"],300.,order=order,
                              scattering=scattering if scatter else None)
            diff = np.r_[up.sum(1)-d["lw_flux_up"],down.sum(1)-d["lw_flux_dn"]]
            results.append(dict(column=index,order=order,scatter=scatter,iterations=n,
                olr=up[-1].sum(),surface=down[0].sum(),reference_olr=d["lw_flux_up"][-1],
                reference_surface=d["lw_flux_dn"][0],mae=abs(diff).mean(),maximum=max(abs(diff)),
                upward=up.sum(1).tolist(),downward=down.sum(1).tolist(),
                bands=up[-1].reshape(16,16).sum(1).tolist()))
            print(index,order,scatter,n,up[-1].sum(),down[0].sum(),abs(diff).mean(),max(abs(diff)))
    return results


if __name__=="__main__":
    save(ROOT/"longwave.json",compare())
