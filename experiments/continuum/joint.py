"""Simultaneous refinement of transport, wavelength, vertical and time grids."""
from functools import lru_cache
import argparse
import ctypes
import json
from pathlib import Path
import time
from types import SimpleNamespace
import numpy as np
from experiments.ozone import adaptive, instant, midpoint
from experiments.ozone.adaptive import bind, model, coupled, radiation
from experiments.concavity.hybrid import nodes
from labs.concave.advanced import chemistry, photodata
from . import ROOT, sha, save

CPP = Path(__file__).with_name("sweep.cpp")
LIB = Path("build/column-sweep.so")
PLAN = ROOT/"design.json"


@lru_cache(maxsize=1)
def kernel():
    fun = ctypes.CDLL(str(LIB.resolve())).sweep
    vec = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
    fun.argtypes = [ctypes.c_int]*4+[ctypes.c_double]*2+[vec]*14
    fun.restype = ctypes.c_int
    return fun


@lru_cache(maxsize=1)
def paths(edges, elevation):
    z = np.array(edges)
    sample = z[:-1,None]+np.diff(z)[:,None]*np.linspace(0,1,4)
    return adaptive.backend._paths(sample.ravel(), z, 90-elevation, 6371000.)[0]


def flux(c, z, w, temp, air, state, solar, emission, workers, diagnostics):
    if (c.direct_geometry != "spherical" or c.solar_elevation_deg != 35 or
            c.cloud_liquid_water_g_m3 or c.upper_boundary_screen != "none"):
        raise ValueError("Only the clear column at 35 degrees is supported")
    mu, wt = nodes(c.n_streams//4)
    sun = np.sin(np.deg2rad(c.solar_elevation_deg))
    opt = coupled.build_optics(c, z, w, temp, air, state)
    sca = opt["scattering_m_inv"]
    ext = sca+opt["absorption_m_inv"]
    ray = air[:,None]*radiation.rayleigh_cross_section(w, uv_policy="lambda4")
    frac = np.clip(1-ray/sca,0,1)
    phase = np.array(adaptive.basis(tuple(mu), sun, c.aerosol_asymmetry))
    incident = solar*c.solar_scale*w*1e-9/(radiation.PLANCK*radiation.LIGHT_SPEED)
    n, m = len(z)-1, len(w)
    arrays = [np.ascontiguousarray(a.T, dtype=float) for a in (ext, sca, frac, emission)]
    if not (0 < n <= 1024 and 1 < m <= 8192 and 0 < workers <= 16 and len(mu) == c.n_streams
            and incident.shape == (m,) and np.all(np.diff(z)>0) and np.isfinite(incident).all()
            and all(a.shape == (m,n) and np.isfinite(a).all() for a in arrays)):
        raise ValueError("Invalid kernel arrays")
    out = np.zeros((m,n))
    stats = np.zeros((m,2))
    x, weight = np.polynomial.legendre.leggauss(8)
    depth = np.ascontiguousarray((paths(tuple(z), c.solar_elevation_deg)@ext).T)
    status = kernel()(n,m,len(mu),workers,sun,c.surface_albedo,np.diff(z),depth,
                      (x+1)/2,weight/2,incident,*arrays,phase,mu,wt,out,stats)
    if status or not np.isfinite(out).all() or out.min() < 0:
        raise ArithmeticError(f"Sweep failed {status}")
    diagnostics.append(dict(iterations=int(stats[:,0].max()), change=float(stats[:,1].max())))
    return out.T


def check(workers):
    c,z,w,t,a,x = instant.initial(8)
    w = np.unique(np.r_[w[::9], 557.734,297.229,630.0304,636.3776,639.1733,830.])
    solar = np.asarray(photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])
    mech = chemistry.load_mechanism()
    results = []
    for k in (1,2,4):
        config = SimpleNamespace(**dict(vars(c), n_streams=4*k))
        adapter = SimpleNamespace(**dict(vars(radiation), solve_column=bind(
            radiation.solve_column, angular_quadrature=lambda count: nodes(k))))
        backend = adaptive.backend
        solve = bind(backend.solve_column, radiation=adapter, _kernel=bind(
            backend.batched._solve_wavelength, _redistribution=adaptive.mixture(config,z,w,a)))
        ref = bind(coupled._radiation_state, radiation=SimpleNamespace(solve_column=solve))
        state = dict(x, O1D=a*1e-14)
        r, _, lines, _, _ = ref(config,z,w,t,a,state,solar,35.,mech)
        diag = []
        test = flux(config,z,w,t,a,state,solar,coupled.emission_spectrum(lines,w,len(t))[0],workers,diag)
        expected = r["actinic_photon_flux_m2_s_nm"]
        rel = float(np.max(abs(test-expected).max(0)/np.maximum(expected.max(0),1.)))
        if not rel < 2e-8:
            raise ArithmeticError(rel)
        results.append(dict(streams=k*4,waves=len(w),worst_wave=rel,**diag[0]))
    return results


def design():
    return dict(code={p.name:sha(p.read_bytes()) for p in (CPP,Path(__file__))},
                base=midpoint.plan()["tasks"]["mid_n4"],
                levels=[1,2,3,4], axes=["angle","spectrum","height","time"],
                rule="Each base interval in height and wavelength split into L equal parts, 4L hybrid streams, 2L time steps",
                quantities=["loss","column"], gate="research_tools.atmosphere_convergence.POLICY, all four levels",
                checks="Freeze three axes at L=1 and refine the remaining one to L=2")


def split(x, level):
    return np.unique(np.r_[x, (x[:-1,None]+np.diff(x)[:,None]*np.arange(1,level)/level).ravel()])


def run(folder, levels, workers):
    plan = json.loads(PLAN.read_bytes())
    if plan != design():
        raise ValueError("Design changed")
    path = folder/("grid_"+"-".join(map(str,levels))+".json")
    if path.exists():
        raise FileExistsError(path)
    a,s,h,t = levels
    params = dict(plan["base"],n_streams=2,coupling_step_s=20/(2*t),vertical_refinement=h)
    diag = []
    class Refined(model.AlignedExperiment):
        def grids(self):
            z, w = super().grids()
            return z,split(w,s)

    def transfer(c,z,w,temp,air,state,solar,elevation,mechanism):
        lines = chemistry.emission_from_concentrations(state,temp,mechanism=mechanism)
        emission, outside = coupled.emission_spectrum(lines,w,len(temp))
        if outside:
            raise ValueError("Line outside grid")
        config = SimpleNamespace(**dict(vars(c),n_streams=4*a))
        field = flux(config,z,w,temp,air,state,solar,emission,workers,diag)
        rates,_ = photodata.photolysis_rates(w,temp,field,temperature_policy="clip",
                    discontinuity_policy="one_sided",return_diagnostics=True)
        return None,rates

    local = SimpleNamespace(AlignedExperiment=Refined,canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=transfer))
    config = Refined.from_dict(params)
    z,w = config.grids()
    print(path, len(z)-1,len(w),flush=True)
    start = time.monotonic()
    fields = bind(midpoint.simulate,model=local,plan=lambda:dict(tasks=dict(run=params)))(params)
    fields["parameters"]["n_streams"] = 4*a
    fields.update(levels=levels,wavelength_count=len(w),max_spacing_nm=float(max(np.diff(w))),
                  sweep=diag,design=model.canonical(plan))
    if plan != design() or max(map(abs,fields["element_drift"].values()))>1e-8:
        raise ArithmeticError("Inputs or inventory changed")
    model.write_new(path,dict(fields=fields,sha256=model.canonical(fields)))
    print("seconds",time.monotonic()-start,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["check","plan","diagonal","axes"])
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--folder",type=Path,default=ROOT)
    args = parser.parse_args()
    if args.command=="check":
        result = check(args.workers)
        print(result)
        save(args.folder/"check.json",result)
    elif args.command=="plan":
        save(PLAN,design())
    else:
        for i in range(4):
            run(args.folder, [i+1]*4 if args.command=="diagonal" else [1+int(j==i) for j in range(4)],args.workers)
