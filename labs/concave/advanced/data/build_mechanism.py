"""Rebuild the explicit neutral Ox/HOx/NOx kinetic mechanism from cited tables.

This is a hand-auditable transcription of numerical facts, not an automatically
updated mechanism. k = A*(T/Tref)^n*exp(B/T); source tables often use B=-E/R.
Source cm3/cm6 coefficients are converted here to SI, exactly once.
"""
import json
from pathlib import Path

species = {s:{"elements":e,"charge":0} for s,e in {
    "O":{"O":1},"O1D":{"O":1},"O1S":{"O":1},"O2":{"O":2},"O2star":{"O":2},"O3":{"O":3},
    "N2":{"N":2},"CO2":{"C":1,"O":2},"H":{"H":1},"H2":{"H":2},"OH":{"H":1,"O":1},
    "HO2":{"H":1,"O":2},"H2O":{"H":2,"O":1},"H2O2":{"H":2,"O":2},"NO":{"N":1,"O":1},
    "NO2":{"N":1,"O":2},"NO3":{"N":1,"O":3},"HONO":{"H":1,"N":1,"O":2},
    "HNO3":{"H":1,"N":1,"O":3},"HO2NO2":{"H":1,"N":1,"O":4},"N2O5":{"N":2,"O":5},"N2O":{"N":2,"O":1},
}.items()}
reactions=[]


def rate(A,n=0,B=0,order=2,Tref=300):
    return {"A_SI":A*1e-6**(order-1),"n":n,"B_K":B,"Tref_K":Tref,
            "source_A_cm_units":A,"source_order":order}


def add(key,reactants,products,A,n=0,B=0,T=(200,400),ref="",unc=.2,collider=None,note=None,source="IUPAC2004",enhance=False):
    order=sum(reactants.values())+(1 if collider else 0)
    r={"id":key,"reactants":reactants,"products":products,"kind":"third_body" if collider else "arrhenius",
       "rate":rate(A,n,B,order),"valid_T_K":list(T) if T else None,"source":source,"source_table":ref,
       "uncertainty":{"delta_log10_k_298K":unc} if unc is not None else {"status":"not quantitatively supplied; sensitivity testing required"}}
    if collider:r["collider"]=collider
    if note:r["note"]=note
    if enhance:r["water_enhancement"]={"A_m3":1.4e-27,"B_K":2200,"source":"IUPAC2004 I.A2.26/27"}
    reactions.append(r)


def fall(key,reac,prod,low,high,Fc,T,ref,collider="N2",unc=.2):
    order=sum(reac.values())
    reactions.append({"id":key,"reactants":reac,"products":prod,"kind":"falloff","collider":collider,
        "low_rate":rate(*low,order=order+1),"high_rate":rate(*high,order=order),"Fc":Fc,
        "falloff_convention":"IUPAC symmetric broadening; N=0.75-1.27log10(Fc)","valid_T_K":list(T),
        "source":"IUPAC2004","source_table":ref,"uncertainty":{"delta_log10_k_298K":unc},
        "note":"N2 third-body efficiency only; other collider efficiencies are not invented"})


# Oxygen: explicit O2 and N2 third bodies, not an inexhaustible O2 reservoir.
add("R_O_O2_N2",{"O":1,"O2":1},{"O3":1},5.6e-34,-2.6,T=(100,300),ref="I.A1.1",unc=.05,collider="N2")
add("R_O_O2_O2",{"O":1,"O2":1},{"O3":1},6e-34,-2.6,T=(100,300),ref="I.A1.1",unc=.05,collider="O2")
add("R_O_O3",{"O":1,"O3":1},{"O2":2},8e-12,B=-2060,T=(200,400),ref="I.A1.2",unc=.08)
add("R_O1D_O2",{"O1D":1,"O2":1},{"O":1,"O2":1},3.2e-11,B=67,T=(200,350),ref="I.A1.3",unc=.05)
add("R_O1D_N2",{"O1D":1,"N2":1},{"O":1,"N2":1},1.8e-11,B=107,T=(100,350),ref="I.A3.36",unc=.1)
add("R_O1D_O3_2O2",{"O1D":1,"O3":1},{"O2":2},1.2e-10,T=(100,400),ref="I.A1.4",unc=.1)
add("R_O1D_O3_2O",{"O1D":1,"O3":1},{"O":2,"O2":1},1.2e-10,T=(100,400),ref="I.A1.4",unc=.1)
# HOx: radical recycling, reservoir formation, water enhancement.
add("R_H_HO2_H2",{"H":1,"HO2":1},{"H2":1,"O2":1},5.6e-12,T=(245,300),ref="I.A2.13a",unc=.5)
add("R_H_HO2_OH",{"H":1,"HO2":1},{"OH":2},7.2e-11,T=(245,300),ref="I.A2.13b",unc=.1)
add("R_H_HO2_H2O",{"H":1,"HO2":1},{"H2O":1,"O":1},2.4e-12,T=(245,300),ref="I.A2.13c",unc=.5)
add("R_H_O2_N2",{"H":1,"O2":1},{"HO2":1},5.4e-32,-1.8,T=(200,600),ref="I.A2.14",unc=.1,collider="N2",note="Evaluated low-pressure limit; no high-pressure extrapolation or O2/H2O collider efficiency supplied")
add("R_H_O3",{"H":1,"O3":1},{"OH":1,"O2":1},1.4e-10,B=-470,T=(196,424),ref="Table1 B4",unc=None,source="JPL2015",note="Total OH production; vibrationally resolved OH Meinel bands not represented")
reactions[-1]["uncertainty"]={"factor_298K":1.1,"g_K":40}
add("R_O_OH",{"O":1,"OH":1},{"O2":1,"H":1},2.4e-11,B=110,T=(150,500),ref="I.A2.15",unc=.1)
add("R_O_HO2",{"O":1,"HO2":1},{"OH":1,"O2":1},2.7e-11,B=224,T=(220,400),ref="I.A2.16",unc=.08)
add("R_O_H2O2",{"O":1,"H2O2":1},{"OH":1,"HO2":1},1.4e-12,B=-2000,T=(280,390),ref="I.A2.17",unc=.3)
add("R_O1D_H2",{"O1D":1,"H2":1},{"OH":1,"H":1},1.1e-10,T=(200,350),ref="I.A2.18",unc=.1,note="Dominant reactive channel approximation; minor quenching branches excluded")
add("R_O1D_H2O",{"O1D":1,"H2O":1},{"OH":2},2.2e-10,T=(200,350),ref="I.A2.19",unc=.1,note="Dominant 2OH channel approximation; minor H2+O2 and quenching branches excluded")
add("R_OH_H2",{"OH":1,"H2":1},{"H2O":1,"H":1},7.7e-12,B=-2100,T=(200,450),ref="I.A2.20",unc=.1)
add("R_OH_OH",{"OH":2},{"H2O":1,"O":1},6.2e-14,n=2.6,B=945,T=(200,350),ref="I.A2.21",unc=.15)
reactions[-1]["rate"]["Tref_K"]=298
fall("R_OH_OH_N2",{"OH":2},{"H2O2":1},(6.9e-31,-.8,0),(2.6e-11,0,0),.5,(200,400),"I.A2.22")
add("R_OH_HO2",{"OH":1,"HO2":1},{"H2O":1,"O2":1},4.8e-11,B=250,T=(250,400),ref="I.A2.23",unc=.1)
add("R_OH_H2O2",{"OH":1,"H2O2":1},{"H2O":1,"HO2":1},2.9e-12,B=-160,T=(240,460),ref="I.A2.24",unc=.1)
add("R_OH_O3",{"OH":1,"O3":1},{"HO2":1,"O2":1},1.7e-12,B=-940,T=(220,450),ref="I.A2.25",unc=.15)
add("R_HO2_HO2",{"HO2":2},{"H2O2":1,"O2":1},2.2e-13,B=600,T=(230,420),ref="I.A2.26",unc=.15,enhance=True)
add("R_HO2_HO2_N2",{"HO2":2},{"H2O2":1,"O2":1},1.9e-33,B=980,T=(230,420),ref="I.A2.27",unc=.15,collider="N2",enhance=True)
add("R_HO2_O3",{"HO2":1,"O3":1},{"OH":1,"O2":2},2.03e-16,n=4.57,B=693,T=(250,340),ref="I.A2.28",unc=.2)
# NOx and its reservoirs; all species remain dynamic and atom conserving.
fall("R_O_NO_N2",{"O":1,"NO":1},{"NO2":1},(1e-31,-1.6,0),(3e-11,.3,0),.85,(200,300),"I.A3.31")
add("R_O_NO2",{"O":1,"NO2":1},{"O2":1,"NO":1},5.5e-12,B=188,T=(220,420),ref="I.A3.32",unc=.06)
fall("R_O_NO2_N2",{"O":1,"NO2":1},{"NO3":1},(1.3e-31,-1.5,0),(2.3e-11,.24,0),.6,(200,400),"I.A3.33")
add("R_O1D_N2O_N2",{"O1D":1,"N2O":1},{"N2":1,"O2":1},4.4e-11,T=(200,350),ref="I.A3.37a",unc=.1)
add("R_O1D_N2O_NO",{"O1D":1,"N2O":1},{"NO":2},7.2e-11,T=(200,350),ref="I.A3.37b",unc=.1)
add("R_OH_HONO",{"OH":1,"HONO":1},{"H2O":1,"NO2":1},2.5e-12,B=260,T=(290,380),ref="I.A3.39",unc=.15)
fall("R_OH_NO_N2",{"OH":1,"NO":1},{"HONO":1},(7.4e-31,-2.4,0),(3.3e-11,-.3,0),{"exp_minus_T_over_K":1420},(250,400),"I.A3.42")
fall("R_OH_NO2_N2",{"OH":1,"NO2":1},{"HNO3":1},(3.3e-30,-3,0),(4.1e-11,0,0),.4,(250,300),"I.A3.43")
add("R_HO2_NO",{"HO2":1,"NO":1},{"OH":1,"NO2":1},3.6e-12,B=270,T=(200,400),ref="I.A3.45",unc=.1)
fall("R_HO2_NO2_N2",{"HO2":1,"NO2":1},{"HO2NO2":1},(1.8e-31,-3.2,0),(4.7e-12,0,0),.6,(220,360),"I.A3.46")
fall("R_HO2NO2_diss",{"HO2NO2":1},{"HO2":1,"NO2":1},(4.1e-5,0,-10650),(4.8e15,0,-11170),.6,(260,300),"I.A3.47")
add("R_2NO_O2",{"NO":2,"O2":1},{"NO2":2},3.3e-39,B=530,T=(270,600),ref="I.A3.53",unc=.1)
add("R_NO_O3",{"NO":1,"O3":1},{"NO2":1,"O2":1},1.4e-12,B=-1310,T=(195,308),ref="I.A3.54",unc=.08)
add("R_NO_NO3",{"NO":1,"NO3":1},{"NO2":2},1.8e-11,B=110,T=(220,420),ref="I.A3.57",unc=.1)
add("R_NO2_O3",{"NO2":1,"O3":1},{"NO3":1,"O2":1},1.4e-13,B=-2470,T=(230,360),ref="I.A3.58",unc=.06)
fall("R_NO2_NO3_N2",{"NO2":1,"NO3":1},{"N2O5":1},(3.6e-30,-4.1,0),(1.9e-12,.2,0),.35,(200,300),"I.A3.61")
fall("R_N2O5_diss",{"N2O5":1},{"NO2":1,"NO3":1},(1.3e-3,-3.5,-11000),(9.7e14,.1,-11080),.35,(200,300),"I.A3.62")
# Empirical, deliberately resolved Barth precursor; distinct branches sum to
# the measured/effective total. O2(b) cascade is collapsed to ground O2.
for key,prod,fraction in [("R_Barth_precursor",{"O2star":1},.03),("R_O_O_ground",{"O2":1},.97)]:
    add(key,{"O":2},prod,4.7e-33*fraction,n=-2,T=None,ref="Table1 k1, zeta=0.03",unc=None,collider="M",source="Snively2010",note="Empirical mesospheric parameterization, not a fully determined elementary-state mechanism; source gives no validation T interval")
add("R_Barth_O2_quench",{"O2star":1,"O2":1},{"O2":2},5e-13,T=None,ref="Table1 k2",unc=None,source="Snively2010",note="Unresolved O2(b) cascade collapsed to ground O2; associated photons/heat not assigned a fabricated wavelength")
add("R_Barth_O1S",{"O2star":1,"O":1},{"O2":1,"O1S":1},6e-12*.2,T=None,ref="Table1 delta*k3; delta=0.2",unc=None,source="Snively2010")
add("R_Barth_O_quench",{"O2star":1,"O":1},{"O2":1,"O":1},6e-12*.8,T=None,ref="Table1 (1-delta)*k3",unc=None,source="Snively2010")
add("R_Barth_decay",{"O2star":1},{"O2":1},.02,T=None,ref="Table1 A1",unc=None,source="Snively2010",note="Unresolved radiative band; included in population loss but not in spectrally resolved emitted energy")
add("R_O1S_O2_quench",{"O1S":1,"O2":1},{"O":1,"O2":1},4e-12,B=-865,T=None,ref="Table1 k4",unc=None,source="Snively2010",note="Effective total quenching collapsed to ground O; state branching uncertain")
add("R_O1S_O_quench",{"O1S":1,"O":1},{"O1D":1,"O":1},1.2e-14,T=None,ref="Table2",unc=None,source="Gronoff2012")
reactions[-1]["uncertainty"]={"relative":.5,"status":"source-estimated"}
add("R_O1S_N2_quench",{"O1S":1,"N2":1},{"O1D":1,"N2":1},2e-17,T=None,ref="Table2",unc=None,source="Gronoff2012")
reactions[-1]["uncertainty"]={"relative":.5,"status":"source-estimated"}
add("R_O1D_O_quench",{"O1D":1,"O":1},{"O":2},2.2e-11,T=None,ref="Table5 / Kalogerakis2009",unc=None,source="Gronoff2012")
reactions[-1]["uncertainty"]={"absolute_cm3_s":.3e-11,"status":"temperature dependence not included"}
for key,exc,prod,A,wavelength,unc in [
    ("A_5577","O1S","O1D",1.26,557.734,.25),("A_2972","O1S","O",.0754,297.229,.25),
    ("A_6300","O1D","O",.00563,630.0304,.2),("A_6364","O1D","O",.00182,636.3776,.5),
    ("A_6392","O1D","O",8.60e-7,639.1733,.3)]:
    add(key,{exc:1},{prod:1},A,T=None,ref="Tables2/5, NIST coefficients",unc=None,source="Gronoff2012")
    reactions[-1].update(kind="radiative",emission={"wavelength_nm":wavelength,"photons_per_event":1},uncertainty={"relative":unc,"status":"source-estimated"})
# Photolysis branches are tied to the exact spectral channel identifiers.
channels=[("J_O2_O_O",{"O2":1},{"O":2}),("J_O2_O_O1D",{"O2":1},{"O":1,"O1D":1}),
 ("J_O3_O2_O1D",{"O3":1},{"O2":1,"O1D":1}),("J_O3_O2_O",{"O3":1},{"O2":1,"O":1}),
 ("J_NO2_NO_O",{"NO2":1},{"NO":1,"O":1}),("J_NO3_NO_O2",{"NO3":1},{"NO":1,"O2":1}),
 ("J_NO3_NO2_O",{"NO3":1},{"NO2":1,"O":1}),("J_H2O_H_OH",{"H2O":1},{"H":1,"OH":1}),
 ("J_H2O_H2_O1D",{"H2O":1},{"H2":1,"O1D":1}),("J_H2O_2H_O",{"H2O":1},{"H":2,"O":1}),
 ("J_H2O2_2OH",{"H2O2":1},{"OH":2}),("J_HO2_OH_O",{"HO2":1},{"OH":1,"O":1}),
 ("J_HONO_OH_NO",{"HONO":1},{"OH":1,"NO":1}),("J_HNO3_OH_NO2",{"HNO3":1},{"OH":1,"NO2":1}),
 ("J_HO2NO2_HO2_NO2",{"HO2NO2":1},{"HO2":1,"NO2":1}),("J_N2O_N2_O1D",{"N2O":1},{"N2":1,"O1D":1}),
 ("J_N2O5_NO2_NO3",{"N2O5":1},{"NO2":1,"NO3":1})]
for key,reac,prod in channels:
    reactions.append({"id":key,"reactants":reac,"products":prod,"kind":"photolysis","photolysis_id":key,
                      "source":"NCAR_TUV","uncertainty":{"status":"cross-section and quantum-yield data dependent; see photodata diagnostics"}})
# The falloff limits have distinct evaluated uncertainties. They must not be
# replaced by an invented single error bar on the pressure-dependent rate.
falloff_uncertainties={"R_OH_OH_N2":(.1,.2),"R_O_NO_N2":(.1,.3),"R_O_NO2_N2":(.3,.2),
 "R_OH_NO_N2":(.1,.2),"R_OH_NO2_N2":(.1,.3),"R_HO2_NO2_N2":(.1,.2),
 "R_HO2NO2_diss":(.3,.5),"R_NO2_NO3_N2":(.1,.2),"R_N2O5_diss":(.2,.3)}
for r in reactions:
    if r['id'] in falloff_uncertainties:
        lo,hi=falloff_uncertainties[r['id']]
        r['uncertainty']={"delta_log10_k0_298K":lo,"delta_log10_kinf_298K":hi,
                          "note":"IUPAC2004 limits at 298K; temperature/exponent and Fc uncertainty require separate sensitivity analysis"}
    if r['id']=="R_OH_OH_N2":r['uncertainty']['absolute_Fc']=.05
out={"schema_version":1,"name":"Neutral Ox/HOx/NOx plus empirical Barth airglow v1",
     "scope":"22 neutral species, explicit time-dependent photolysis/thermal chemistry/excited-state populations; not complete atmospheric chemistry",
     "species":species,"reactions":reactions,
     "units":"concentrations molecules m-3, time s, T K; A_SI uses m3 rather than cm3; photons are not chemical atoms",
     "sources":{
       "IUPAC2004":{"doi":"10.5194/acp-4-1461-2004","url":"https://acp.copernicus.org/articles/4/1461/2004/acp-4-1461-2004.pdf","version":"2004 evaluation, not latest IUPAC/JPL"},
       "JPL2015":{"url":"https://jpldataeval.jpl.nasa.gov/pdf/JPL_Publication_15-10.pdf","table":"Table1 B4; H+O3 only"},
       "Snively2010":{"doi":"10.1029/2009JA015236","url":"https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2009JA015236","table":"Table1"},
       "Gronoff2012":{"doi":"10.1029/2011JA017308","url":"https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2011JA017308","table":"Tables2 and5; atomic data, not a validation for Earth's atmosphere"},
       "NCAR_TUV":{"revision":"2b4367ea88aebf3234f3cdaac741e930f61946ad","provenance_file":"source-provenance.json"}},
     "unresolved":["Photoionization, electron energy distribution, ion transport and dissociative recombination require a separate sourced EUV/ion mechanism",
        "VOC/carbon/halogen/sulfur chemistry and heterogeneous/aqueous reactions are outside this explicit neutral network",
        "OH(v) Meinel bands and O2 singlet-state infrared/band emission are not spectrally resolved",
        "Barth precursor branching is empirical and uncertain, not a fully known elementary network",
        "Gas temperature is prescribed; reaction heating, cooling and a full thermochemical energy balance are not solved",
        "HNO3+OH and several minor neutral channels are excluded pending an independently validated parameterization",
        "Some third-body rates are low-pressure limits or N2-only collider evaluations; no unmeasured efficiencies are invented"]}
(Path(__file__).parent/"mechanism_neutral.json").write_text(json.dumps(out,indent=2)+"\n")
print(f"Wrote {len(species)} species and {len(reactions)} reactions")
