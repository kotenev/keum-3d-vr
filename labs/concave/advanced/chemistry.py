"""Conservative, stiff neutral photochemistry with explicit excited states.

This solves the *enumerated* mechanism, not every reaction in an atmosphere.
Concentrations are molecules m-3, reaction rates events m-3 s-1, T in kelvin.
Photolysis J[s-1] is fixed during each operator-split chemistry interval.
Temperature is prescribed; no thermochemical energy conservation is claimed.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from scipy.integrate import solve_ivp
from scipy.sparse import csc_matrix

from .photodata import C_LIGHT, H_PLANCK


class ChemistryIntegrationError(RuntimeError):
    """The solver failed, left its physical domain, or violated atom budgets."""

    def __init__(self,message,*,diagnostics=None):
        super().__init__(message)
        self.diagnostics=diagnostics


@dataclass(frozen=True)
class CompiledMechanism:
    name: str
    species: tuple[str, ...]
    reactions: tuple[dict, ...]
    stoichiometry: np.ndarray
    reactant_orders: np.ndarray
    element_names: tuple[str, ...]
    element_matrix: np.ndarray
    collider_matrix: np.ndarray
    source: dict

    @property
    def species_index(self):
        return {name:i for i,name in enumerate(self.species)}

    @property
    def reaction_ids(self):
        return tuple(r["id"] for r in self.reactions)


def load_mechanism(path=None):
    """Load a reviewable JSON mechanism; callers may compile their own subset."""
    path = Path(path) if path else Path(__file__).with_name("data")/"mechanism_neutral.json"
    return json.loads(path.read_text())


def compile_mechanism(mechanism=None):
    """Reject every unbalanced atom/charge equation before numerical solving."""
    if isinstance(mechanism,CompiledMechanism):
        return mechanism
    raw = load_mechanism() if mechanism is None else mechanism
    if not isinstance(raw,dict) or not isinstance(raw.get("species"),dict):
        raise ValueError("Mechanism must contain a species metadata mapping")
    species = tuple(raw["species"])
    if not species or len(set(species))!=len(species):
        raise ValueError("Mechanism has no species or duplicate species")
    names = {s:i for i,s in enumerate(species)}
    elements = tuple(sorted({e for s in raw["species"].values() for e in s.get("elements",{})}))+ ("charge",)
    elem = np.array([[raw["species"][s].get("charge",0) if e=="charge" else raw["species"][s].get("elements",{}).get(e,0) for s in species] for e in elements],dtype=float)
    if not np.isfinite(elem).all() or np.any(elem[:-1]<0):
        raise ValueError("Invalid atomic composition")
    reactions = tuple(raw.get("reactions",[]))
    if len(set(r["id"] for r in reactions))!=len(reactions):
        raise ValueError("Reaction identifiers must be unique")
    stoich = np.zeros((len(species),len(reactions)))
    powers = np.zeros_like(stoich)
    colliders = np.zeros((len(reactions),len(species)))
    allowed = {"arrhenius","third_body","falloff","photolysis","radiative"}
    for j,r in enumerate(reactions):
        if r.get("kind") not in allowed:
            raise ValueError(f"Unknown reaction kind for {r['id']}")
        if not r.get("reactants") or not r.get("products"):
            raise ValueError(f"Reaction {r['id']} needs both sides")
        for side,sign in [("reactants",-1),("products",1)]:
            for name,count in r[side].items():
                if name not in names or not isinstance(count,(int,float)) or not np.isfinite(count) or count<=0 or int(count)!=count:
                    raise ValueError(f"Invalid species/stoichiometry in {r['id']}")
                stoich[names[name],j] += sign*count
                if side=="reactants":powers[names[name],j]=count
        imbalance = elem@stoich[:,j]
        if np.any(imbalance!=0):
            bad = {e:float(v) for e,v in zip(elements,imbalance) if v!=0}
            raise ValueError(f"Reaction {r['id']} violates atom/charge conservation: {bad}")
        collider = r.get("collider")
        if collider=="M":
            colliders[j,:] = 1
        elif collider in names:
            colliders[j,names[collider]] = 1
        elif r["kind"] in ("third_body","falloff"):
            raise ValueError(f"Reaction {r['id']} has no supported collider")
        if r["kind"]=="photolysis" and sum(r["reactants"].values())!=1:
            raise ValueError("Photolysis must have one parent molecule per event")
        if r["kind"]=="radiative" and sum(r["reactants"].values())!=1:
            raise ValueError("Spontaneous radiative decay must be unimolecular")
        for rate in ([r["low_rate"],r["high_rate"]] if r["kind"]=="falloff" else ([] if r["kind"]=="photolysis" else [r["rate"]])):
            if not np.isfinite(rate["A_SI"]) or rate["A_SI"]<0 or rate.get("Tref_K",300)<=0:
                raise ValueError(f"Invalid rate coefficient in {r['id']}")
        if "emission" in r:
            if r["emission"]["wavelength_nm"]<=0 or r["emission"].get("photons_per_event",1)<0:
                raise ValueError("Invalid emission line")
    return CompiledMechanism(raw.get("name","custom"),species,reactions,stoich,powers,elements,elem,colliders,raw)


@lru_cache(maxsize=1)
def _default():
    return compile_mechanism()


def _compiled(mechanism):
    return _default() if mechanism is None else compile_mechanism(mechanism)


def _state(concentrations_m3,mechanism,T_K=None):
    if not isinstance(concentrations_m3,dict):
        raise ValueError("concentrations_m3 must be a species mapping")
    unknown=set(concentrations_m3)-set(mechanism.species)
    if unknown:
        raise ValueError(f"Species absent from mechanism: {sorted(unknown)}")
    if T_K is None:
        if not concentrations_m3:raise ValueError("Empty concentration mapping")
        nlayer=np.atleast_1d(np.asarray(next(iter(concentrations_m3.values())))).size
        t=None
    else:
        t=np.atleast_1d(np.asarray(T_K,dtype=float))
        if t.ndim!=1 or not np.isfinite(t).all() or np.any(t<=0):raise ValueError("T_K must be a finite positive layer vector")
        nlayer=len(t)
    n=np.zeros((nlayer,len(mechanism.species)))
    for i,name in enumerate(mechanism.species):
        if name in concentrations_m3:
            a=np.atleast_1d(np.asarray(concentrations_m3[name],dtype=float))
            if a.shape!=(nlayer,) or not np.isfinite(a).all() or np.any(a<0):raise ValueError(f"Invalid concentration for {name}")
            n[:,i]=a
    return n,t


def element_totals(concentrations_m3,mechanism=None):
    """Per-layer nuclei number density and net elementary charge density."""
    m=_compiled(mechanism)
    n,_=_state(concentrations_m3,m)
    totals=n@m.element_matrix.T
    return {name:totals[:,i] for i,name in enumerate(m.element_names)}


def emission_from_concentrations(concentrations_m3,T_K=None,mechanism=None):
    """Spontaneous line emission from dynamic state populations (no advance)."""
    m=_compiled(mechanism)
    n,_=_state(concentrations_m3,m,T_K)
    indices=m.species_index
    out=[]
    for r in m.reactions:
        if "emission" not in r:continue
        if r["kind"]!="radiative" or len(r["reactants"])!=1:
            raise ValueError("Only unimolecular spontaneous lines are supported")
        gas=next(iter(r["reactants"]))
        e=r["emission"]
        photons=r["rate"]["A_SI"]*n[:,indices[gas]]*e.get("photons_per_event",1)
        energy=photons*H_PLANCK*C_LIGHT/(e["wavelength_nm"]*1e-9)
        out.append({"name":r["id"],"upper_species":gas,"wavelength_nm":e["wavelength_nm"],
                    "photons_m3_s":photons,"power_W_m3":energy,"W_m3":energy,
                    "source":r.get("source"),"uncertainty":r.get("uncertainty",{})})
    return out


def _arr(rate,t):
    return rate["A_SI"]*(t/rate.get("Tref_K",300))**rate.get("n",0)*np.exp(rate.get("B_K",0)/t)


class _LayerRates:
    """Vector mass action plus exact analytic concentration derivatives."""
    def __init__(self,m,t,jvals,layer,policy,diagnostics,multipliers,fixed_air):
        self.m=m
        nr=len(m.reactions)
        self.base=np.zeros(nr);self.high=np.zeros(nr);self.fc=np.ones(nr)
        self.third=np.zeros(nr,dtype=bool);self.fall=np.zeros(nr,dtype=bool)
        self.water=np.zeros(nr);self.fixed_air=fixed_air
        self.water_index=m.species_index.get("H2O")
        self.generic=np.array([r.get("collider")=="M" for r in m.reactions])
        for i,r in enumerate(m.reactions):
            tt=t
            limits=r.get("valid_T_K")
            if limits and not limits[0]<=t<=limits[1]:
                if policy=="raise":raise ValueError(f"{r['id']}: T={t:g} K exceeds valid {limits}; choose explicit temperature_policy='clip'")
                tt=float(np.clip(t,*limits))
                diagnostics["temperature_clipping"].append({"reaction":r["id"],"layer":layer,"requested_T_K":float(t),"used_T_K":tt,"valid_T_K":limits})
            multiplier=float(multipliers.get(r["id"],1))
            if not np.isfinite(multiplier) or multiplier<0:raise ValueError("Rate multipliers must be finite and nonnegative")
            if r["kind"]=="photolysis":
                self.base[i]=jvals.get(r.get("photolysis_id",r["id"]),np.zeros(layer+1))[layer]*multiplier
            elif r["kind"]=="falloff":
                self.fall[i]=True
                # Multiply both limits: uncertainty scaling must not change Pr.
                self.base[i]=_arr(r["low_rate"],tt)*multiplier
                self.high[i]=_arr(r["high_rate"],tt)*multiplier
                self.fc[i]=np.exp(-tt/r["Fc"]["exp_minus_T_over_K"]) if isinstance(r["Fc"],dict) else float(r["Fc"])
                if not 0<self.fc[i]<=1:raise ValueError("Fc must be in (0,1]")
            else:
                self.base[i]=_arr(r["rate"],tt)*multiplier
                self.third[i]=r["kind"]=="third_body"
            if "water_enhancement" in r:
                if self.water_index is None:raise ValueError("Water enhancement requires H2O species")
                p=r["water_enhancement"]
                self.water[i]=p["A_m3"]*np.exp(p["B_K"]/tt)
        if not np.isfinite(self.base).all() or not np.isfinite(self.high).all():
            raise ValueError("Nonfinite rate coefficient")

    def evaluate(self,n,jacobian=False):
        # Use the polynomial mass-action continuation for signed *internal*
        # Newton trials. Clipping n here makes a depleted species' sink flat
        # below zero, destroying the restoring derivative of dn/dt=-k*n and
        # leaving spurious negative tails after abrupt light-to-dark changes.
        # Signed trial rates are algebraic values, not physical reaction fluxes;
        # initial states and every solver-returned node are checked separately.
        n=np.asarray(n,dtype=float)
        m=self.m
        collider=m.collider_matrix@n
        collider_grad=m.collider_matrix.copy() if jacobian else None
        if self.fixed_air is not None:
            collider[self.generic]=self.fixed_air
            if jacobian:collider_grad[self.generic]=0
        # Falloff contains log10(Pr), unlike the polynomial mass-action terms.
        # Its bath density must stay in the evaluated nonnegative domain even
        # during Newton trials; zero has the explicit low-pressure limit below.
        if np.any(collider[self.fall]<0):
            raise FloatingPointError("Negative falloff bath density in internal Newton trial")
        k=self.base.copy()
        dk=np.zeros(len(k))
        k[self.third]*=collider[self.third]
        dk[self.third]=self.base[self.third]
        mask=self.fall & (self.high>0) & (self.base>0)
        if np.any(mask):
            pr=self.base[mask]*collider[mask]/self.high[mask]
            logpr=np.log10(np.maximum(pr,1e-300))
            logfc=np.log10(self.fc[mask])
            width=.75-1.27*logfc
            g=1+(logpr/width)**2
            F=10**(logfc/g)
            effective=self.high[mask]*(pr/(1+pr))*F
            k[mask]=effective
            derivative=effective/np.maximum(collider[mask],1e-300)*(1/(1+pr)-np.log(self.fc[mask])*2*logpr/(width**2*np.log(10)*g**2))
            derivative=np.where(collider[mask]>0,derivative,self.base[mask])
            dk[mask]=derivative
        k[self.fall & ~mask]=0
        enhancement=1+self.water*(n[self.water_index] if self.water_index is not None else 0)
        unenhanced=k.copy()
        k*=enhancement
        mass=np.prod(np.power(n[:,None],m.reactant_orders),axis=0)
        rates=k*mass
        if not np.isfinite(rates).all():raise FloatingPointError("Overflow in mass-action chemistry")
        if not jacobian:return rates
        dmass=np.zeros((len(rates),len(n)))
        nonzero=n!=0
        dmass[:,nonzero]=(m.reactant_orders[nonzero].T*mass[:,None])/n[nonzero][None,:]
        for i in np.flatnonzero(~nonzero):
            selected=m.reactant_orders[i]==1
            if selected.any():
                powers=m.reactant_orders[:,selected].copy()
                powers[i]-=1
                dmass[selected,i]=np.prod(np.power(n[:,None],powers),axis=0)
        dkdn=dk[:,None]*collider_grad*enhancement[:,None]
        if self.water_index is not None:dkdn[:,self.water_index]+=unenhanced*self.water
        derivative=k[:,None]*dmass+mass[:,None]*dkdn
        return rates,derivative


def integrate_chemistry(concentrations_m3,T_K,photolysis_s1,duration_s,*,mechanism=None,
                        temperature_policy="raise",rtol=1e-6,atol_m3=1e-2,max_step_s=np.inf,
                        conservation_rtol=1e-8,rate_multipliers=None,air_number_density_m3=None):
    """Advance independent layers with checked BDF and bounded Radau fallback.

    Atom and charge conservation is checked in compilation and after every
    accepted solve. All solver-returned time nodes must remain above the original
    -10*atol_m3 threshold. Tiny final negatives within that unchanged bound are
    projected to zero and their budget effect reported. A failed trial restarts
    the entire interval from its original state, with tighter tolerances and a
    bounded time step; every rejected trial and offending returned time node is
    reported. Internal Newton trials are not physical states. Neither BDF nor
    Radau is intrinsically positivity preserving, so exhaustion is an error.

    Optional ``rate_multipliers`` supports controlled sensitivity studies;
    it is not itself a statistically calibrated uncertainty distribution.
    """
    m=_compiled(mechanism)
    n0,t=_state(concentrations_m3,m,T_K)
    if temperature_policy not in ("raise","clip"):raise ValueError("temperature_policy must be 'raise' or 'clip'")
    if not np.isfinite(duration_s) or duration_s<0:raise ValueError("duration_s must be finite and nonnegative")
    if not np.isfinite(rtol) or rtol<=0 or not np.isfinite(atol_m3) or atol_m3<=0:raise ValueError("Positive finite solver tolerances required")
    if not np.isfinite(conservation_rtol) or conservation_rtol<=0:raise ValueError("conservation_rtol must be finite and positive")
    if max_step_s<=0 or np.isnan(max_step_s):raise ValueError("max_step_s must be positive")
    nl,ns=n0.shape
    jvals={}
    for key,value in (photolysis_s1 or {}).items():
        a=np.atleast_1d(np.asarray(value,dtype=float))
        if a.shape!=(nl,) or not np.isfinite(a).all() or (a<0).any():raise ValueError(f"Invalid photolysis J for {key}")
        jvals[key]=a
    photo={r.get("photolysis_id",r["id"]) for r in m.reactions if r["kind"]=="photolysis"}
    if set(jvals)-photo:raise ValueError(f"Photolysis channels absent from mechanism: {sorted(set(jvals)-photo)}")
    multipliers=rate_multipliers or {}
    if set(multipliers)-set(m.reaction_ids):raise ValueError("Unknown reaction in rate_multipliers")
    air=None if air_number_density_m3 is None else np.asarray(air_number_density_m3,dtype=float)
    if air is not None and (air.shape!=(nl,) or not np.isfinite(air).all() or (air<0).any()):raise ValueError("Invalid air_number_density_m3")
    tracked=np.array([i for i,r in enumerate(m.reactions) if r["kind"]=="photolysis" or "emission" in r],dtype=int)
    nfinal=n0.copy();integrals=np.zeros((nl,len(tracked)));final_rates=np.zeros((nl,len(m.reactions)))
    d={"success":True,"solver":"scipy.solve_ivp BDF with checked BDF/Radau retries","analytic_sparse_jacobian":True,"rtol":rtol,"atol_m3":atol_m3,
       "temperature_clipping":[],"layers":[],"photolysis_missing_assumed_zero":sorted(photo-set(jvals)),
       "mechanism":m.name,"species_count":ns,"reaction_count":len(m.reactions),
       "collider_policy":"tracked concentrations" if air is None else "explicit prescribed air density for generic M; named colliders remain tracked",
       "rate_multipliers":dict(multipliers),"physical_scope":m.source.get("scope","custom mechanism"),
       "unresolved":m.source.get("unresolved",[]),"projection_absolute_m3":0.0,
       "retry_count":0,"negative_acceptance_bound_m3":-10*atol_m3,
       "retry_policy":"Restart original interval: requested BDF; BDF at 0.1 tolerances and duration/10 max step; Radau at 0.1 and duration/20; Radau at 0.01 and duration/100. Caller max_step remains an upper bound.",
       "positivity_check":"All returned integration nodes, including reaction integrals; solver-internal rejected/Newton trial steps are not exposed by solve_ivp.",
       "internal_trial_policy":"Signed polynomial mass-action continuation and matching Jacobian for Newton trials only; trial rates are not physical fluxes. Negative falloff bath density rejects the attempt.",
       "rates_without_evaluated_temperature_interval":[r["id"] for r in m.reactions if not r.get("valid_T_K") and r["kind"] not in ("photolysis","radiative")],
       "thermal_energy_balance":"not solved: prescribed T; resolved line energy is reported separately"}
    for layer in range(nl):
        evaluator=_LayerRates(m,t[layer],jvals,layer,temperature_policy,d,multipliers,None if air is None else air[layer])
        scale=np.r_[np.maximum(n0[layer],1e6),np.array([max(float(n0[layer]@m.reactant_orders[:,i]),1e6) for i in tracked])]
        initial=np.r_[n0[layer],np.zeros(len(tracked))]/scale
        def rhs(time,y):
            r=evaluator.evaluate(y[:ns]*scale[:ns])
            return np.r_[m.stoichiometry@r,r[tracked]]/scale
        def jac(time,y):
            _,dr=evaluator.evaluate(y[:ns]*scale[:ns],True)
            block=np.vstack([m.stoichiometry@dr,dr[tracked]])*scale[None,:ns]/scale[:,None]
            return csc_matrix(np.c_[block,np.zeros((len(scale),len(tracked)))])
        if duration_s:
            attempts=[]
            schedule=[("BDF",1.,max_step_s),
                      ("BDF",.1,min(max_step_s,duration_s/10)),
                      ("Radau",.1,min(max_step_s,duration_s/20)),
                      ("Radau",.01,min(max_step_s,duration_s/100))]
            for attempt,(method,tolerance_factor,step) in enumerate(schedule):
                record={"attempt":attempt+1,"method":method,"rtol":rtol*tolerance_factor,
                        "atol_m3":atol_m3*tolerance_factor,"max_step_s":float(step) if np.isfinite(step) else None,
                        "accepted":False,"rejection_reasons":[],"domain_violations":[],
                        "steps":0,"nfev":0,"njev":0,"nlu":0}
                attempts.append(record)
                try:
                    sol=solve_ivp(rhs,(0,float(duration_s)),initial.copy(),method=method,jac=jac,
                                  rtol=record["rtol"],atol=record["atol_m3"]/scale,max_step=step)
                except Exception as exc:
                    record["rejection_reasons"].append("solver_exception")
                    record["message"]=f"{type(exc).__name__}: {exc}"
                    continue
                record.update(steps=len(sol.t)-1,nfev=sol.nfev,njev=sol.njev,nlu=sol.nlu,
                              solver_success=bool(sol.success),reached_time_s=float(sol.t[-1]),message=sol.message)
                if not sol.success or sol.t[-1] < duration_s*(1-1e-12):
                    record["rejection_reasons"].append("did_not_reach_requested_time")
                states=sol.y*scale[:,None]
                if not np.isfinite(states).all():
                    record["rejection_reasons"].append("nonfinite_state")
                    continue
                location=np.unravel_index(states.argmin(),states.shape)
                index,time_index=location
                record["minimum_state"]={"value_m3":float(states[location]),"time_s":float(sol.t[time_index]),
                                         "name":m.species[index] if index<ns else m.reactions[tracked[index-ns]]["id"],
                                         "kind":"concentration" if index<ns else "reaction_integral",
                                         "numerical_scale_m3":float(scale[index])}
                invalid=states < -10*atol_m3
                if np.any(invalid):
                    record["rejection_reasons"].append("negative_state")
                    # Preserve every physically rejected returned time node. No
                    # negative trial is reused as the next attempt's initial state.
                    for time_index in np.flatnonzero(np.any(invalid,axis=0)):
                        record["domain_violations"].append({"time_s":float(sol.t[time_index]),"components":[
                            {"name":m.species[i] if i<ns else m.reactions[tracked[i-ns]]["id"],
                             "kind":"concentration" if i<ns else "reaction_integral",
                             "value_m3":float(states[i,time_index])} for i in np.flatnonzero(invalid[:,time_index])]})
                trial=states[:,-1]
                trial_positive=np.maximum(trial[:ns],0)
                atom_scale=np.maximum(np.maximum(np.abs(m.element_matrix)@n0[layer],
                                                np.abs(m.element_matrix)@trial_positive),1)
                atom_error=np.abs(m.element_matrix@(trial_positive-n0[layer]))/atom_scale
                record["max_conservation_relative_error"]=float(atom_error.max()) if atom_error.size else 0.
                if np.any(atom_error>conservation_rtol):
                    record["rejection_reasons"].append("atom_or_charge_budget")
                if not record["rejection_reasons"]:
                    final=trial
                    record["accepted"]=True
                    break
            accepted=attempts[-1]["accepted"]
            info={"layer":layer,"success":accepted,"attempts":attempts,"retry_count":len(attempts)-1,
                  "steps":sum(a["steps"] for a in attempts),"nfev":sum(a["nfev"] for a in attempts),
                  "njev":sum(a["njev"] for a in attempts),"nlu":sum(a["nlu"] for a in attempts),
                  "accepted_method":attempts[-1]["method"] if accepted else None,
                  "message":attempts[-1].get("message","")}
            d["retry_count"]+=info["retry_count"]
            if not accepted:
                d["success"]=False
                d["layers"].append(info)
                reasons="; ".join(f"{a['method']} attempt {a['attempt']}: {','.join(a['rejection_reasons'])}" for a in attempts)
                raise ChemistryIntegrationError(f"Layer {layer} rejected every stiff integration attempt ({reasons})",
                                                diagnostics=d)
        else:
            final=initial*scale
            info={"layer":layer,"success":True,"steps":0,"nfev":0,"njev":0,"nlu":0,"attempts":[],"retry_count":0,"accepted_method":None,"message":"Zero duration; initial state retained"}
        if not np.isfinite(final).all():raise ChemistryIntegrationError(f"Nonfinite state in layer {layer}")
        info["minimum_before_projection_m3"]=float(final.min())
        if np.any(final < -10*atol_m3):
            raise ChemistryIntegrationError(f"Layer {layer} has negative concentration/integral {final.min():.6g}; reduce step/tolerances")
        correction=np.maximum(-final,0)
        d["projection_absolute_m3"]+=float(correction.sum())
        final=np.maximum(final,0)
        nfinal[layer]=final[:ns];integrals[layer]=final[ns:]
        final_rates[layer]=evaluator.evaluate(nfinal[layer])
        d["layers"].append(info)
    before=n0@m.element_matrix.T;after=nfinal@m.element_matrix.T
    absolute=after-before
    # Charge can be zero: compare its residual to the total absolute charge
    # content, not a division by the initial net charge.
    # Photoionization creates equal positive/negative charge from a neutral
    # initial state. Its roundoff scale is the produced absolute charge content,
    # not the initially zero plasma population or the net charge.
    budget_scale=np.maximum(np.maximum(n0@np.abs(m.element_matrix).T,nfinal@np.abs(m.element_matrix).T),1)
    relative=np.abs(absolute)/budget_scale
    d["element_conservation"]={e:{"max_relative_error":float(relative[:,i].max()),"max_absolute_error_m3":float(np.abs(absolute[:,i]).max())} for i,e in enumerate(m.element_names)}
    d["max_conservation_relative_error"]=float(relative.max()) if relative.size else 0.
    d["conservation_normalization"]="max(initial, final) absolute atom/charge content per layer, floor 1 m-3; never initial net charge"
    if np.any(relative>conservation_rtol):
        raise ChemistryIntegrationError(f"Atom/charge budget failed: relative residual {relative.max():.4g} > {conservation_rtol:g}")
    d["nfev"]=sum(v["nfev"] for v in d["layers"])
    concentrations={name:nfinal[:,i] for i,name in enumerate(m.species)}
    lines=emission_from_concentrations(concentrations,t,m)
    counts={m.reactions[i]["id"]:integrals[:,j] for j,i in enumerate(tracked)}
    reaction_index={r["id"]:i for i,r in enumerate(m.reactions)}
    for line in lines:
        index=reaction_index[line["name"]]
        reaction=m.reactions[index]
        photons_per_event=reaction["emission"].get("photons_per_event",1)
        photon_energy=H_PLANCK*C_LIGHT/(line["wavelength_nm"]*1e-9)
        # Use the same evaluated rate as the kinetic RHS, including the caller's
        # controlled rate multiplier. Recomputing A*n from the unmodified
        # mechanism would report light even for a deliberately disabled line.
        line["photons_m3_s"]=final_rates[:,index]*photons_per_event
        line["power_W_m3"]=line["photons_m3_s"]*photon_energy
        line["W_m3"]=line["power_W_m3"]
        line["integrated_photons_m3"]=counts[line["name"]]*photons_per_event
        line["integrated_energy_J_m3"]=line["integrated_photons_m3"]*photon_energy
    return {"concentrations_m3":concentrations,"reaction_rates_m3_s":{r["id"]:final_rates[:,i] for i,r in enumerate(m.reactions)},
            "reaction_rates":{r["id"]:final_rates[:,i] for i,r in enumerate(m.reactions)},"emission_lines":lines,
            # Events belong to reaction identifiers; photolysis_id names its
            # forcing channel and is allowed to differ in a custom mechanism.
            "integrated_photolysis_events_m3":{r["id"]:counts[r["id"]] for r in m.reactions if r["kind"]=="photolysis"},
            "element_totals_before_m3":{e:before[:,i] for i,e in enumerate(m.element_names)},
            "element_totals_after_m3":{e:after[:,i] for i,e in enumerate(m.element_names)},"diagnostics":d}
