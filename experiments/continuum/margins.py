"""One-factor-at-a-time checks on the projected grid, starting at L=3."""
from types import SimpleNamespace
import argparse
import json
from pathlib import Path
import numpy as np
from . import projection, ROOT, save, sha, joint
from .joint import bind, model, midpoint, instant, coupled, chemistry, photodata, radiation

PLAN = ROOT/"margins.json"


def design():
    return dict(code=sha(Path(__file__).read_bytes()), up=projection.design(),
                base=[3,3,3,3], changes=[[3+int(i==j) for j in range(4)] for i in range(4)],
                purpose="Test cancellation at the beginning of the L=3..7 window. No single-axis GCI.")


def run(folder, levels, workers):
    plan = json.loads(PLAN.read_bytes())
    if plan!=design() or levels not in plan["changes"]:
        raise ValueError("Unexpected design")
    a,s,zlevel,tlevel = levels
    params = dict(plan["up"]["upstream"]["base"],vertical_refinement=zlevel,
                  coupling_step_s=20/tlevel,n_streams=2)
    class Grid(model.AlignedExperiment):
        def grids(self):
            z,base = super().grids()
            return z,joint.split(base,s)
    z,w = Grid.from_dict(params).grids()
    temp = np.asarray(photodata.reference_atmosphere(z,vertical_profile_policy="conservative")["T_K"])
    weights,count = projection.project(w,temp)
    line = projection.LINES
    diag = []
    def transfer(c,z,w,t,air,state,solar,elevation,mechanism):
        if not np.array_equal(temp,t):
            raise ValueError("Temperature changed")
        config = SimpleNamespace(**dict(vars(c),n_streams=4*a))
        lines = chemistry.emission_from_concentrations(state,t,mechanism=mechanism)
        photons = coupled.emission_spectrum(lines,line,len(t))[0]
        field = joint.flux(config,z,line,t,air,state,np.zeros_like(line),photons,workers,diag)
        rates,_ = photodata.photolysis_rates(line,t,field,temperature_policy="clip",
                                             refine=False,return_diagnostics=True)
        src = radiation.PLANCK*radiation.LIGHT_SPEED*1.e18/(w*1.e-9)
        transmission=joint.flux(config,z,w,t,air,state,src,np.zeros((len(t),len(w))),workers,diag)/1.e18
        for key in rates:
            rates[key] += np.einsum("ij,ij->i",transmission,weights[key])
        return None,rates
    local = SimpleNamespace(AlignedExperiment=Grid,canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=transfer))
    fields=bind(midpoint.simulate,model=local,plan=lambda:dict(tasks=dict(run=params)))(params)
    fields["parameters"]["n_streams"]=4*a
    fields.update(levels=levels,wavelength_count=len(w),action_count=count,
                  sweep=diag,design=model.canonical(plan))
    if design()!=plan:
        raise ValueError("Changed during execution")
    model.write_new(folder/("margin_"+"-".join(map(str,levels))+".json"),
                    dict(fields=fields,sha256=model.canonical(fields)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers",type=int,default=10)
    parser.add_argument("--folder",type=Path,default=ROOT)
    args=parser.parse_args()
    if not PLAN.exists():
        save(PLAN,design())
    for case in design()["changes"]:
        run(args.folder,case,args.workers)
