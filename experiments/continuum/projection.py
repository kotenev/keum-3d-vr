"""Refine transmission, keeping the irradiance and action spectra on their native knots."""
from pathlib import Path
from types import SimpleNamespace
import argparse
import json
import numpy as np
from scipy.sparse import csr_matrix
from . import joint, ROOT, save, sha
from .joint import photodata, coupled, chemistry, radiation, model, midpoint, bind, instant

PLAN = ROOT/"projection.json"
LINES = np.array([297.229,557.734,630.0304,636.3776,639.1733])


def design():
    return dict(levels=[2,3,4,5], code=sha(Path(__file__).read_bytes()), upstream=joint.design(),
                changed="Exploratory follow-up after the first three diagonal levels changed sign.",
                refinement="140L layers, 4L directions, L subintervals per spectral interval, L steps over 20 s",
                method="Transpose of linear interpolation onto native gas, yield and solar knots. Solve line photons separately.",
                gate="Same convergence.POLICY on the entire four-level series")


def interpolation(w, full):
    if full[0]!=w[0] or full[-1]!=w[-1] or np.any(np.diff(w)<=0):
        raise ValueError("Knot domain mismatch")
    j = np.maximum(1,np.searchsorted(w,full))
    r = (full-w[j-1])/(w[j]-w[j-1])
    return csr_matrix((np.r_[1-r,r],(np.tile(np.arange(len(full)),2),np.r_[j-1,j])),
                      shape=(len(full),len(w)))


def project(w, temp):
    full = instant.native(w)
    matrix = interpolation(w,full).T
    irradiance = np.asarray(photodata.solar_spectrum(full)["photon_flux_m2_s_nm"])
    weight = coupled.spectral_weights(full)*irradiance
    action = {k:np.empty((len(temp),len(w))) for k in photodata.PHOTOLYSIS_CHANNELS}
    for lo in range(0,len(temp),16):
        ix = slice(lo,lo+16)
        sig,_ = photodata.cross_sections(full,temp[ix],temperature_policy="clip",return_diagnostics=True)
        q,_ = photodata.quantum_yields(full,temp[ix],temperature_policy="clip",return_diagnostics=True)
        for k, gas in photodata.PHOTOLYSIS_CHANNELS.items():
            value = sig[gas]*q[k]*weight
            action[k][ix] = (matrix@value.T).T
            if not np.allclose(action[k][ix].sum(1),value.sum(1),rtol=3e-13,atol=1e-30):
                raise ArithmeticError(k)
    return action, len(full)


def run(level, workers, folder):
    plan = json.loads(PLAN.read_bytes())
    if plan!=design() or level not in plan["levels"]:
        raise ValueError("Design drift")
    path = folder/f"project_{level}.json"
    if path.exists():
        raise FileExistsError(path)
    params = dict(plan["upstream"]["base"],vertical_refinement=level,coupling_step_s=20/level,n_streams=2)
    class Refined(model.AlignedExperiment):
        def grids(self):
            z, seed = super().grids()
            return z,joint.split(seed,level)
    c = Refined.from_dict(params)
    z,w = c.grids()
    temp = np.asarray(photodata.reference_atmosphere(z,vertical_profile_policy="conservative")["T_K"])
    print(level,len(temp),len(w),flush=True)
    action,count = project(w,temp)
    source = radiation.PLANCK*radiation.LIGHT_SPEED*1e18/(w*1e-9)
    diag = []

    def transfer(c,z,w,t,air,state,solar,elevation,mechanism):
        if not np.array_equal(t,temp):
            raise ValueError("Action table invalidated by temperature")
        config = SimpleNamespace(**dict(vars(c),n_streams=4*level))
        transmission = joint.flux(config,z,w,t,air,state,source,np.zeros((len(t),len(w))),workers,diag)/1e18
        lines = chemistry.emission_from_concentrations(state,t,mechanism=mechanism)
        if sorted(line["wavelength_nm"] for line in lines)!=LINES.tolist():
            raise ValueError("Line grid changed")
        emission = coupled.emission_spectrum(lines,LINES,len(t))[0]
        field = joint.flux(config,z,LINES,t,air,state,np.zeros_like(LINES),emission,workers,diag)
        rates,_ = photodata.photolysis_rates(LINES,t,field,temperature_policy="clip",refine=False,
                                             return_diagnostics=True)
        for key in rates:
            rates[key] += np.einsum("ij,ij->i",transmission,action[key])
        return None,rates

    local = SimpleNamespace(AlignedExperiment=Refined,canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=transfer))
    fields = bind(midpoint.simulate,model=local,plan=lambda:dict(tasks=dict(run=params)))(params)
    fields["parameters"]["n_streams"] = 4*level
    fields.update(levels=[level]*4,wavelength_count=len(w),action_count=count,
                  max_spacing_nm=float(max(np.diff(w))),sweep=diag,design=model.canonical(plan))
    if plan != design() or max(map(abs,fields["element_drift"].values()))>1e-8:
        raise ArithmeticError("Input or inventory drift")
    model.write_new(path,dict(fields=fields,sha256=model.canonical(fields)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,default=ROOT)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--plan",action="store_true")
    args = parser.parse_args()
    if args.plan:
        save(PLAN,design())
    else:
        for i in design()["levels"]:
            run(i,args.workers,args.folder)
