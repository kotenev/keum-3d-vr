"""EUVAC N/O chemistry with conservative vertical transport and secondary sensitivity."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import numpy as np
from scipy.constants import atomic_mass, Boltzmann, h, c, e
from scipy.linalg import solve_banded
from labs.concave.advanced import ionosphere as ion
from . import ROOT, save

THRESHOLD = dict(O=13.6181,O2=12.07,N2=15.58,NO=9.264)
MASS = {"O+":16,"O2+":32,"N2+":28,"NO+":30}
CASES = {"local":(30,0.,0.,55.),"transport":(30,1.,0.,55.),"secondary":(30,1.,.5,55.),
         "refined":(15,1.,.5,55.),"vertical":(30,1.,.5,0.)}


def diffuse(x,z,d,scale_height,dt):
    """Scharfetter-Gummel flux, implicit, zero normal flux at both ends."""
    dz = np.diff(z)
    distance = .5*(dz[:-1]+dz[1:])
    psi = distance*.5*(1/scale_height[:-1]+1/scale_height[1:])
    factor = 2*d[:-1]*d[1:]/(d[:-1]+d[1:])*dt/distance
    left = factor*psi/np.expm1(psi)
    right = left*np.exp(psi)
    mat = np.zeros((3,len(x)))
    mat[1] = dz
    mat[1,:-1] += left
    mat[1,1:] += right
    mat[0,1:] = -right
    mat[2,:-1] = -left
    out = solve_banded((1,1),mat,x*dz)
    if np.min(out)<0 or not np.isclose(out@dz,x@dz,rtol=1e-11):
        raise ArithmeticError("Ion flux imbalance")
    return out


def secondary(x,rad,dt,efficiency):
    """Local limiting case. No secondary event below the assumed 35 eV energy cost."""
    ev = h*c/(rad["spectrum"]["wavelength_nm"]*1e-9*e)
    flux = rad["chemistry_photons_m2_s_per_bin"]
    sigma = ion._spectral_data()["ionization_cross_section_m2"]
    budget = np.zeros(len(flux))
    for k in ion.ABSORBERS:
        excess = ev-THRESHOLD[k]
        budget += dt*x[k]*(flux@(np.array(sigma[k])*np.where(excess>=35.,excess,0.)))
    pool = sum(x[k] for k in ion.ABSORBERS)
    pairs = efficiency*budget/35
    if np.any(pairs>pool) or not 0<=efficiency<=1:
        raise ArithmeticError("Secondary inventory")
    for k in ion.ABSORBERS:
        count = pairs*x[k]/pool
        x[k] -= count
        x[k+"+"] += count
    x["e"] += pairs
    return pairs,budget*e


def simulate(dt,transport,efficiency,zenith):
    ref = ion.reference_thermosphere()
    z = ref["z_edges_m"]
    dz = np.diff(z)
    t = ref["temperature_K"]
    ti,te = np.maximum(300,t),np.maximum(500,t)
    species = ion.ion_mechanism(300,500)["species"]
    x = {k:ref["concentrations_m3"].get(k,np.zeros_like(t)).copy() for k in species}

    def inventory(state):
        return np.array([sum(v@dz*species[k]["elements"].get(atom,0) for k,v in state.items())
                         for atom in ("N","O")])

    def move(state):
        if transport:
            neutrals = sum(state[k] for k in ion.ABSORBERS)
            # Sensitivity scale only. No fitted magnetic geometry or collision data.
            d = transport*np.minimum(1e7,1e21/neutrals)
            gravity = 9.80665*(6371000/(6371000+ref["z_m"]))**2
            for k,m in MASS.items():
                height = Boltzmann*(te+ti)/(m*atomic_mass*gravity)
                state[k] = diffuse(state[k],z,d,height,.5*dt)
        state["e"] = sum(state[k] for k in ion.IONS)

    first = inventory(x)
    generated = deposited = charge = photon_error = 0.
    lines = {}
    history = []
    for step in range(round(300/dt)):
        move(x)
        rad = ion.euv_photoionization(z,x,zenith)
        if zenith==0:
            b = rad["vertical_photon_budget"]
            rem = b["incident_photons_m2_s_per_bin"]-b["transmitted_photons_m2_s_per_bin"]-b["absorbed_photons_m2_s_per_bin"]
            photon_error=max(photon_error,float(abs(rem).sum()/b["incident_photons_m2_s_per_bin"].sum()))
        pairs, energy = secondary(x,rad,dt,efficiency)
        generated += pairs@dz
        deposited += energy@dz
        result = ion.integrate_ionosphere(x,t,ti,te,rad["photoionization_s1"],dt,temperature_policy="clip")
        x = result["concentrations_m3"]
        for line in result["emission_lines"]:
            lines[line["name"]] = lines.get(line["name"],0.)+line["integrated_photons_m3"]@dz
        charge = max(charge, result["diagnostics"]["max_relative_charge_error"])
        move(x)
        history.append([(step+1)*dt,x["e"]@dz])
    drift = max(abs(inventory(x)/first-1))
    if not (drift<1e-8 and charge<1e-8 and photon_error<1e-9 and 35*e*generated<=deposited*(1+1e-10)):
        raise ArithmeticError((drift,charge,photon_error))
    return dict(dt=dt,transport=transport,efficiency=efficiency,zenith=zenith,
        history=history,height_m=ref["z_m"].tolist(),species={k:v.tolist() for k,v in x.items()},
        electron_column_m2=x["e"]@dz,secondary_events_m2=generated,eligible_excess_J_m2=deposited,
        secondary_cost_J_m2=35*e*generated,photons_m2=lines,element_drift=drift,charge_error=charge,
        photon_error=photon_error if zenith==0 else None)


def run(task):
    path,name = task
    out = simulate(*CASES[name])
    print(name,out["electron_column_m2"],out["charge_error"],flush=True)
    save(path/(name+".json"),out)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,default=ROOT/"plasma")
    parser.add_argument("--workers",type=int,default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run,[(args.folder,k) for k in CASES]))
