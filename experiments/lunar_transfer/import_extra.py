"""Fresh EDC projections using PR 25 kernels. Run with PYTHONPATH set to KEUM root."""
import csv
from collections import Counter
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys
from experiments.lunar import jpl,observations as obs,analytic,radial

BASE=Path(__file__).resolve().parent
def read(block):
    rows=block['records']
    url=block['url']
    obs.require(url.startswith('https://edc.dgfi.tum.de/en/data/npt2/'),'Unexpected source')
    ident=url.rstrip('/').split('/')[-1]
    obs.require(ident.isdigit(),'Unexpected session ID')
    h2,h3,h4,c0=(row.split() for row in rows[1:5])
    obs.require([x[0].upper() for x in (h2,h3,h4,c0)]==['H2','H3','H4','C0'],'Headers')
    st=h2[1].upper()
    obs.require(h2[2]==dict(GRSM='7845',MATM='7941',WETL='8834',APOL='7045')[st],'Station')
    target=obs.TARGETS.index(h3[1].lower())
    obs.require(int(h3[2])==100+target and h4[1]=='1' and h4[15:17]==['0','0']
                and h4[18]=='1' and h4[20:]==['2','0'],'CRD mode')
    begin,end=[datetime(*map(int,h4[i:i+6]),tzinfo=timezone.utc) for i in [2,8]]
    obs.require(begin.year in (2024,2025) and begin<=end and end-begin<timedelta(days=1),'Years')
    def stamp(s):
        us=round(Decimal(s)*1000000)
        obs.require(0<=us<86400*1000000,'Epoch')
        moment=begin.replace(hour=0,minute=0,second=0)+timedelta(microseconds=us)
        if end.date()!=begin.date() and moment<begin-timedelta(seconds=1):
            moment+=timedelta(days=1)
        return moment
    flags=[]
    if rows[0]!='Status: | Valid':
        flags.append(rows[0].split('|')[-1].strip())
    if h3[-1]!='3':
        flags.append('H3='+h3[-1])
    met=[(stamp(x[1]),*map(float,x[2:5])) for x in map(str.split,rows) if x[0]=='20']
    obs.require(met,'Weather')
    out=[]
    for i,r in enumerate((x for x in map(str.split,rows) if x[0]=='11'),1):
        obs.require(r[3]==c0[3] and r[4]=='2','Transmit epoch')
        dt=stamp(r[1])
        obs.require(begin<=dt<=end and dt.year in (2024,2025),'Session range')
        when,p,k,rh=min(met,key=lambda x:abs(x[0]-dt))
        obs.require(400<p<1100 and -60<k-273.15<60 and 0<=rh<=100 and 300<float(c0[2])<1400,'Weather domain')
        out.append(obs.Point(f'EDC-{ident}-{i}',dt,st,target,r[2],p,k-273.15,rh,float(c0[2]),
                            'extra_flagged' if flags else 'extra',', '.join(flags)))
    obs.require(out,'No normal points')
    return out


def run(kernels,out):
    allpoints=[]
    log=[]
    seen={}
    duplicates=[]
    ids=set()
    blocks=json.loads((BASE/'extra.json').read_text())+json.loads((BASE/'flagged.json').read_text())
    for block in blocks:
        url=block['url']
        if url in ids:
            raise ValueError('Duplicate session '+url)
        ids.add(url)
        try:
            pts=read(block)
        except (ValueError, KeyError, IndexError) as ex:
            log.append(dict(url=url,n=0,note=str(ex)))
            continue
        used=0
        originals=[x.split() for x in block['records'] if x.startswith('11 ')]
        for p,fields in zip(pts,originals,strict=True):
            key=(p.utc,p.station,p.target)
            if key in seen:
                first,old=seen[key]
                obs.require(Decimal(first.tof)==Decimal(p.tof) and old[6]==fields[6]
                            and first.wavelength==p.wavelength and first.note==p.note,
                            'Distinct observations resolved to the same epoch '+url)
                duplicates.append(dict(kept=first.uid,skipped=p.uid,url=url,
                       delta_us=str((Decimal(old[1])-Decimal(fields[1]))*1000000),
                       tof=p.tof,returns=fields[6]))
                continue
            seen[key]=(p,fields)
            allpoints.append(p)
            used+=1
        log.append(dict(url=url,n=used,note=pts[0].note or 'OK'))
    pts=sorted(allpoints,key=lambda p:p.utc)
    print('Sessions',len(log),'skipped',sum(v['n']==0 for v in log),'points',len(pts),Counter((p.station,p.subset) for p in pts))
    if any(v['n']==0 for v in log):
        print('Rejected session counts',Counter(v['note'] for v in log if not v['n']))
    def save(path,rows):
        with path.open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator='\n')
            w.writeheader()
            w.writerows(rows)
    save(out/'sessions.csv',log)
    (out/'duplicates.json').write_text(json.dumps(duplicates,indent=2)+'\n')
    print('Repeated measurements',duplicates)
    def predict(version):
        return jpl.predict_many([p.utc for p in pts],[p.target for p in pts],[p.station for p in pts],
                   kernels,version=version,pressure_hpa=[p.pressure for p in pts],
                   temperature_c=[p.temperature for p in pts],humidity_pct=[p.humidity for p in pts],
                   wavelength_nm=[p.wavelength for p in pts])
    d1,d2=predict('de421'),predict('de440')
    result=[]
    fit=[p for p in obs.apache() if p.subset=='early']
    combined=fit+pts
    states=[analytic.predict(p.utc,p.target,p.station) for p in combined]
    params,fixed,ellipse=radial.compare(combined,states)
    obs.require(abs(params['period_days']-27.555660486)<1e-5,'Unexpected fit')
    for n,(p,a,b) in enumerate(zip(pts,d1,d2,strict=True),len(fit)):
        row=dict(uid=p.uid,utc=p.utc.isoformat(),station=p.station,target=obs.NAMES[p.target],subset=p.subset,
                 flag=p.note,observed_s=p.tof,range_km=p.km,pressure_hpa=p.pressure,temperature_c=round(p.temperature,4),
                 humidity_pct=p.humidity,wavelength_nm=p.wavelength,alt_deg=a.altitude_deg)
        for version,pred in [('de421',a),('de440',b)]:
            for field in ('out_s','back_s','shapiro_m','clock_m','atmosphere_m','solid_tide_m'):
                row[version+'_'+field]=getattr(pred,field)
            delay=pred.shapiro_m+pred.clock_m+pred.atmosphere_m+pred.solid_tide_m
            row[version+'_corrected_s']=pred.round_trip_s+delay/(obs.C*500)
            row[version+'_m']=(float(p.tof)-pred.round_trip_s)*obs.C*500-delay
        row.update(centre_km=a.geocentric_km,analytic_m=(p.km-states[n].range_km)*1000,
                   fixed_m=float((p.km-fixed[n])*1000),ellipse_m=float((p.km-ellipse[n])*1000),
                   de421_light_m=row['de421_m']+a.solid_tide_m,
                   de421_geometry_m=(float(p.tof)-a.round_trip_s)*obs.C*500)
        for tag,vec in [('tx',a.tx_km),('target',a.target_km),('rx',a.rx_km)]:
            for axis,v in zip('xyz',vec,strict=True):
                row[tag+'_'+axis]=v
        for key in ('out_s','back_s','shapiro_m','clock_m','atmosphere_m','solid_tide_m'):
            row[key]=getattr(a,key)
        result.append(row)
    save(out/'extra_predictions.csv',result)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]) if len(sys.argv)>2 else BASE)
