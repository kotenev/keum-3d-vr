"""Opt-in, sourced methane-to-CO chemistry in a prescribed-temperature box.

This extends the enumerated neutral mechanism, not the atmospheric radiation
coupling. No carbon absorption or formaldehyde photolysis is silently invented.
The six-reaction route is incomplete (not a general VOC mechanism).
"""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from labs.concave.advanced import chemistry
from labs.concave.advanced.coupled import ROOT, source_binding
from labs.concave.advanced.settings import json_ready

SOURCE = 'https://doi.org/10.5194/acp-6-3625-2006'
POWER_SOURCE = 'https://doi.org/10.5194/acp-12-1339-2012'
CARBON_SPECIES = {'CH4':{'C':1,'H':4},'CH3':{'C':1,'H':3},'CH3O2':{'C':1,'H':3,'O':2},
                  'CH3O':{'C':1,'H':3,'O':1},'HCHO':{'C':1,'H':2,'O':1},
                  'HCO':{'C':1,'H':1,'O':1},'CO':{'C':1,'O':1}}


def _rate(a, b=0., n=0., *, order=2):
    return {'A_SI':a*(1e-6)**(order-1),'B_K':b,'n':n,'Tref_K':300.}


def extension_reactions():
    specifications = [
        ('C_OH_CH4',{'OH':1,'CH4':1},{'H2O':1,'CH3':1},1.85e-12,-1690.,[200,300],.08,'II.A2.3'),
        ('C_CH3O2_NO',{'CH3O2':1,'NO':1},{'CH3O':1,'NO2':1},2.3e-12,360.,[200,430],.05,'II.A6.120'),
        ('C_CH3O_O2',{'CH3O':1,'O2':1},{'HCHO':1,'HO2':1},7.2e-14,-1080.,[290,610],.2,'II.A5.100'),
        ('C_OH_HCHO',{'OH':1,'HCHO':1},{'H2O':1,'HCO':1},5.4e-12,135.,[200,300],.08,'II.A2.13'),
        ('C_HCO_O2',{'HCO':1,'O2':1},{'CO':1,'HO2':1},5.1e-12,0.,[200,300],.15,'II.A4.95')]
    result=[]
    for name,left,right,a,b,valid,uncertainty,sheet in specifications:
        result.append({'id':name,'kind':'arrhenius','reactants':left,'products':right,
                       'rate':_rate(a,b),'valid_T_K':valid,'source':SOURCE,
                       'source_locator':sheet,'source_units':'cm3 molecule-1 s-1',
                       'source_expression':{'A_cm3_molecule_s':a,'B_K':b},
                       'uncertainty':{'delta_log10_k_at_298_K':uncertainty}})
    result.insert(1,{'id':'C_CH3_O2_N2','kind':'falloff','reactants':{'CH3':1,'O2':1},
                     'products':{'CH3O2':1},'collider':'N2','low_rate':_rate(1e-30,n=-3.3,order=3),
                     'high_rate':_rate(1.8e-12,n=1.1),'Fc':.27,'valid_T_K':[200,300],
                     'source':SOURCE,'source_locator':'II.A4.86',
                     'power_law_crosscheck':{'source':POWER_SOURCE,'locator':'Table 3, printed page 1345 (PDF page 7), CH3+O2+M',
                       'note':'The 2006 detailed high-pressure sheet prints an extra exp before (T/300)^1.1; the summary table and 2012 kinetic mechanism use the power law implemented here.'},
                     'falloff_scope':'Existing symmetric IUPAC/Troe broadening; N2 collider, Fc fixed to recommended 300 K value. No independent pressure-dependent validation.',
                     'uncertainty':{'delta_log10_k0_at_298_K':.2,'delta_log10_kinf_at_298_K':.3}})
    return result


def build_mechanism():
    raw=deepcopy(chemistry.load_mechanism())
    for name,elements in CARBON_SPECIES.items():
        if name in raw['species']:raise ValueError('Carbon extension would overwrite species '+name)
        raw['species'][name]={'elements':elements,'charge':0}
    raw['reactions'].extend(extension_reactions())
    raw['name']='KEUM neutral + six-reaction methane-to-CO extension (opt-in box)'
    raw['carbon_extension']={'species':list(CARBON_SPECIES),'reactions':6,'sources':[SOURCE,POWER_SOURCE],
                            'intersection_of_explicit_temperature_domains_K':[290,300],
                            'limitations':['No CH3O2+HO2 or radical self-reaction termination',
                            'No organic nitrate branch of CH3O2+NO',
                            'No HCHO photolysis, CO oxidation or carbon radiative feedback',
                            'No general VOC, sulfur, halogen, aqueous or heterogeneous chemistry',
                            'Prescribed temperature; chemical heat is not evolved']}
    chemistry.compile_mechanism(raw)
    return raw


def _encoded(v):return (json.dumps(json_ready(v),sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
def _sha(v):return hashlib.sha256(v).hexdigest()


def box(initial,T_K,duration_s,*,rtol=1e-7):
    # This route must fit the intersection of all six sourced domains. It never
    # inherits the atmospheric demo's explicit temperature-clipping policy.
    if isinstance(T_K,bool) or not np.isfinite(T_K) or not 290<=T_K<=300:
        raise ValueError('Carbon box temperature must lie in the common 290-300 K source domain')
    if isinstance(duration_s,bool) or not np.isfinite(duration_s) or not 0<=duration_s<=3600:
        raise ValueError('Carbon box duration must be in [0,3600] seconds')
    return chemistry.integrate_chemistry(initial,[T_K],{},duration_s,
        mechanism=build_mechanism(),temperature_policy='raise',rtol=rtol)


def execute(directory):
    directory.mkdir(parents=True,exist_ok=True)
    if any(directory.iterdir()):raise ValueError('Preserve existing carbon evidence; use a new directory')
    mechanism=build_mechanism()
    initial={'N2':[1.9e25],'O2':[5e24],'H2O':[2.5e23], 'CH4':[4e19],
             'O3':[1e18],'NO':[2e16],'OH':[1e12]}
    plan={'schema':'keum.carbon-box-plan.v1','created_at_utc':datetime.now(timezone.utc).isoformat(),
          'source_binding':source_binding(),'driver_sha256':_sha(Path(__file__).read_bytes()),
          'mechanism_sha256':_sha(_encoded(mechanism)),'initial_concentrations_m3':initial,
          'temperature_K':298.,'duration_s':600.,'relative_tolerances':[1e-6,1e-8],
          'photolysis':'all zero: closed thermal initial-value box','observational_validation':False,
          'comparison_rule':'absolute final carbon-species difference divided by max(abs(fine),abs(coarse),1 molecule m-3), threshold 0.001'}
    plan['plan_sha256']=_sha(_encoded(plan))
    (directory/'plan.json').write_bytes(_encoded(plan))
    (directory/'mechanism.json').write_bytes(_encoded(mechanism))
    runs={str(tol):box(initial,298.,600.,rtol=tol) for tol in plan['relative_tolerances']}
    for key,result in runs.items():(directory/('run-'+key+'.json')).write_bytes(_encoded(result))
    if plan['source_binding']!=source_binding() or plan['driver_sha256']!=_sha(Path(__file__).read_bytes()):
        raise ValueError('Sources changed during carbon calculation')
    before=chemistry.element_totals(initial,mechanism)
    fine=runs['1e-08'];coarse=runs['1e-06']
    totals=chemistry.element_totals(fine['concentrations_m3'],mechanism)
    change={name:float((totals[name]-before[name])[0]/max(abs(before[name][0]),1.)) for name in totals}
    sensitivities={name:float(abs(fine['concentrations_m3'][name][0]-coarse['concentrations_m3'][name][0])/
                   max(abs(fine['concentrations_m3'][name][0]),abs(coarse['concentrations_m3'][name][0]),1.)) for name in CARBON_SPECIES}
    result={'schema':'keum.carbon-box-report.v1','plan_sha256':plan['plan_sha256'],
            'species_count':len(mechanism['species']),'reaction_count':len(mechanism['reactions']),
            'final_carbon_concentrations_m3':{s:float(fine['concentrations_m3'][s][0]) for s in CARBON_SPECIES},
            'relative_element_drift':change,'carbon_species_tolerance_sensitivity':sensitivities,
            'tolerance_sensitivity_below_0_1_percent':all(v<=.001 for v in sensitivities.values()),
            'observational_validation':False,'atmospheric_radiation_coupling_implemented':False,
            'limitations':mechanism['carbon_extension']['limitations']}
    result['report_sha256']=_sha(_encoded(result));(directory/'report.json').write_bytes(_encoded(result))
    print(json.dumps(result,indent=2))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True)
    a=p.parse_args(argv);execute(a.directory)

if __name__=='__main__':main()
