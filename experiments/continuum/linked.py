"""Driven-column experiment: frozen condensate from 3-D flow and EUV airglow over AFGL."""
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace
import json
from pathlib import Path
import numpy as np
from scipy.constants import Boltzmann, h, c
from experiments.concavity import energy, broadband
from .joint import bind, adaptive, coupled, chemistry, photodata, instant, radiation
from . import infrared as ir, ROOT, save, sha
from .weather import RD, GRAV, DZ

CASES = dict(clear=(0,False,5.),glow=(0,True,5.),cloud=(1,True,5.),half=(1,True,2.5))


def paths(z):
    path = ROOT/"weather/step24.npz"
    info = json.loads(path.with_suffix(".json").read_bytes())
    if sha(path.read_bytes()) != info["fields_sha256"]:
        raise ValueError("Cloud field changed")
    with np.load(path) as archive:
        water = archive["frames"][-1,5:7].astype(float).mean(axis=(2,3))
    edges = np.arange(water.shape[1]+1)*DZ
    pressure = 101480*(1-.0065*edges/300.)**(GRAV/(RD*.0065))
    rho = -np.diff(pressure)/(GRAV*DZ)
    overlap = np.maximum(0.,np.minimum(z[1:,None],edges[1:])-np.maximum(z[:-1,None],edges[:-1]))
    mass = (water*rho)@overlap.T
    if not np.allclose(mass.sum(1),[info["history"][-1][k] for k in ("liquid_kg_m2","ice_kg_m2")],rtol=1e-6):
        raise ArithmeticError("Remapping")
    return mass


def two_stream(tau,scatter,contrast,asym,beam,mu,emitted,albedo):
    """Adding method. Returned fluxes include the beam, and scalar is actinic energy."""
    direct = beam*np.exp(-np.vstack((np.cumsum(tau[::-1],axis=0)[::-1],np.zeros_like(beam)))/mu)
    mean_beam = direct[1:]*(-np.expm1(-tau/mu))/(tau/mu)
    E = np.exp(-2*tau)
    A = -np.expm1(-2*tau)/(2*tau)
    om = scatter/tau
    # Symmetric (+) and antisymmetric (-) eigenvectors of two-direction scattering.
    plus = 1-om*(1-A)
    minus = 1-contrast*om*(1-A)
    if np.min(plus)<=0 or np.min(minus)<=0:
        raise ArithmeticError("Singular layer")
    src_p = (.5*om*mean_beam+.5*emitted/tau)/plus
    src_m = (.5*om*mean_beam*asym)/minus
    p = (1-E)*A*om/plus
    m = (1-E)*A*om*contrast/minus
    tr,back = E+.5*(p+m),.5*(p-m)
    qd,qu = .5*(1-E)*(src_p+src_m),.5*(1-E)*(src_p-src_m)
    reflection,origin = albedo,albedo*mu*direct[0]
    slope,bias = np.empty_like(tau),np.empty_like(tau)
    for i in range(len(tau)):
        den = 1-reflection*back[i]
        slope[i] = reflection*tr[i]/den
        bias[i] = (reflection*qd[i]+origin)/den
        reflection = back[i]+tr[i]*slope[i]
        origin = tr[i]*bias[i]+qu[i]
    down,up = np.zeros_like(direct),np.empty_like(direct)
    up[-1]=origin
    for i in reversed(range(len(tau))):
        up[i]=slope[i]*down[i+1]+bias[i]
        down[i]=tr[i]*down[i+1]+back[i]*up[i]+qd[i]
    scalar = mean_beam+2*(A*(up[:-1]+down[1:])/plus+(1-A)*src_p)
    net = mu*direct+down-up
    residual = np.diff(net,axis=0)-(tau-scatter)*scalar+emitted
    if abs(residual).max()>1.e-9 or scalar.min()<0:
        raise ArithmeticError("Spectral closure")
    return scalar,net


def simulate(fraction,glow,step):
    config,z,w,temp,air,state = instant.initial(2)
    mu = np.sin(np.deg2rad(35))
    dz = np.diff(z)
    weight = coupled.spectral_weights(w)
    photon = h*c/(w*1.e-9)
    liquid,ice = fraction*paths(z)
    add = np.zeros_like(w)
    if glow:
        lights = json.loads((ROOT/"plasma/secondary.json").read_bytes())["photons_m2"]
        for line in chemistry.emission_from_concentrations(state,temp,mechanism=chemistry.load_mechanism()):
            i = np.searchsorted(w,line["wavelength_nm"])
            if w[i]!=line["wavelength_nm"]:
                raise ValueError("Missing emission line")
            add[i] += lights[line["name"]]*photon[i]/(300*2*mu*weight[i])
    extra = broadband.NOMINAL-np.asarray(photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])@weight
    continuum = broadband.band(extra,mu,.2*state["H2O"]*dz/(state["H2O"]@dz),config.surface_albedo)
    records = []
    def transfer(config,z,w,t,air,x,solar,elevation,mechanism):
        opt = coupled.build_optics(config,z,w,t,air,x)
        lines = chemistry.emission_from_concentrations(x,t,mechanism=mechanism)
        emission,outside = coupled.emission_spectrum(lines,w,len(t))
        ray = air[:,None]*radiation.rayleigh_cross_section(w,uv_policy="lambda4")*dz[:,None]
        aerosol = opt["scattering_m_inv"]*dz[:,None]-ray
        cloud = (125*liquid+32*ice)[:,None]
        scatter = ray+aerosol+.15*.999*cloud
        tau = scatter+opt["absorption_m_inv"]*dz[:,None]+.001*cloud
        rayphase,hg = adaptive.basis((-.5,.5),mu,config.aerosol_asymmetry)
        def contrast(j):
            p = ray*rayphase[1,j]+aerosol*hg[1,j]+.15*.999*cloud
            q = ray*rayphase[0,j]+aerosol*hg[0,j]+.15*.999*cloud
            return (p-q)/(p+q)
        scalar,net = two_stream(tau,scatter,contrast(1),contrast(2),solar+add,mu,
                                  emission*photon*dz[:,None],config.surface_albedo)
        j,_ = photodata.photolysis_rates(w,t,scalar/photon,temperature_policy="clip",
                            discontinuity_policy="one_sided",return_diagnostics=True)
        record = {"j_o3_ground":float(j["J_O3_O2_O1D"][0]),"sw_ground":float(net[0]@weight)}
        records.append((x,record))
        rad = {"down_flux_W_m2_nm":np.maximum(net,0.), "up_flux_W_m2_nm":np.maximum(-net,0.),
               "absorbed_W_m2_nm":(tau-scatter)*scalar}
        return rad,j,lines,None,dict(emission_outside_grid=outside)

    def longwave(t,surface,unused):
        x,row = records[-1]
        pressure = air*Boltzmann*t
        n = int(sum(pressure>=ir.load("gas")["press_ref"][-1]))
        dry = air[:n]-x["H2O"][:n]
        mix = {k.lower():x[k][:n]/dry for k in ("H2O","O3","N2O","CO2","N2","O2","NO2")}
        mix.update(ch4=1.9e-6,co=1.e-7)
        tau,frac = ir.gas_optics(pressure[:n],t[:n],dry*dz[:n]*1.e-4,mix)
        absorb,scat = ir.particles(1000*liquid[:n],1000*ice[:n])
        up,down,iterations = ir.solve(tau+absorb,frac,t[:n],surface,order=4,scattering=scat if fraction else None)
        net = (down-up).sum(-1)
        row.update(olr=float(-net[-1]),longwave_layers=n,ir_iterations=iterations)
        return np.pad(net,(0,len(t)-n),mode="edge")+continuum

    fields = bind(energy.simulate,fast_state=transfer,longwave=longwave)(step,1.5,450.)
    fields.pop("tau")
    for item in fields["history"]:
        flux = item["flux_W_m2"]
        flux["net_long"] -= continuum[-1]
        flux["net_extra_solar"] = continuum[-1]
    fields.update(airglow_W_m2=float(mu*(add@weight)),water_path_kg_m2=float(liquid.sum()),
                  ice_path_kg_m2=float(ice.sum()),diagnostics=[r for _,r in records],
                  loss_m2=float((np.array(fields["initial"])-fields["final"])@dz))
    return fields


def run(key):
    result = simulate(*CASES[key])
    print(key,result["residual_J_m2"],result["loss_m2"],result["diagnostics"][-1],flush=True)
    save(ROOT/"linked"/f"{key}.json",dict(result,code=sha(Path(__file__).read_bytes())))


if __name__=="__main__":
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(run,CASES))
