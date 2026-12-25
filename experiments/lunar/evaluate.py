"""Recompute the evidence packet from checksummed inputs, no network."""
from __future__ import annotations
from datetime import datetime, timedelta
from collections import defaultdict
from statistics import median, fmean
from pathlib import Path
import math
import csv
import json
import io
import argparse

from . import analytic, optics, radial
from .observations import points, content, DIGESTS, BASE, NASA, C, UTC, NAMES, require

PRED = BASE / 'prediction.csv.gz'
GRID = BASE / 'orbit.csv.gz'
DIGESTS.update({
    PRED:'c108264974b3455a31ea5476b853801f2e1bd39195c21c74a41952bed23e326d',
    GRID:'0eb79dde943cde88e7e3f28395e5131565dabc985464ee7da29473dc6cb29aec',
    BASE/'replay.json':'2032137e5285e2698caafd43807a2ffe8f67cc748dee94115648bd423db26b55'})
MODELS = ['legacy421','fixed','ellipse','analytic','de421_geometry','de421_light','de421',
          'de440_geometry','de440_light','de440']


def stats(error):
    err = list(error)
    require(err and all(map(math.isfinite,err)),'Empty/nonfinite sample')
    mag = sorted(map(abs,err))
    n = len(err)
    q = .95*(n-1)
    j = int(q)
    return dict(n=n, bias=fmean(err), mae=fmean(mag), median=median(mag),
                rmse=math.sqrt(fmean(v*v for v in err)), max=mag[-1],
                p95=mag[j]+(mag[min(j+1,n-1)]-mag[j])*(q-j))


def scores(rows):
    return {k:stats(e[k+'_m'] for e in rows) for k in MODELS if rows[0][k+'_m'] is not None}


def phase_pairs(rows):
    grouped = defaultdict(list)
    for row in rows:
        if row['subset']=='late':
            t = datetime.fromisoformat(row['utc'])
            dt = (t-datetime(2000,1,1,tzinfo=UTC)).total_seconds()
            grouped[(row['station'],row['target'],dt%89400)].append(row)
    result = []
    for key,pair in grouped.items():
        if len(pair)<2: continue
        require(len(pair)==2,'Expected disjoint pairs')
        a,b = sorted(pair,key=lambda v:v['utc'])
        dt = datetime.fromisoformat(b['utc'])-datetime.fromisoformat(a['utc'])
        n,rest = divmod(dt.total_seconds(),89400)
        require(n>0 and not rest,'Cycle count')
        item = dict(a=a['uid'],b=b['uid'],target=key[1],cycles=int(n),
                    date_a=a['utc'],date_b=b['utc'],delta_obs_km=a['range_km']-b['range_km'])
        for name in ('analytic','de421','de440'):
            item[name+'_delta_oc_m'] = a[name+'_m']-b[name+'_m']
        result.append(item)
    return sorted(result,key=lambda r:-abs(r['delta_obs_km']))


def sky_check():
    data = content(NASA).splitlines()[1:-1]
    require(len(data)==8784,'NASA 2020')
    metrics = defaultdict(list)
    for i,line in enumerate(data):
        t = datetime(2020,1,1,tzinfo=UTC)+timedelta(hours=i)
        v = line.split()
        a = analytic.apparent(t)
        ra = math.remainder(a.ra_deg-15*float(v[9]),360)
        dec = float(v[10])
        metrics['apparent_km'].append(float(v[8])-a.distance_km)
        metrics['sky_arcsec'].append(3600*math.hypot(ra*math.cos(math.radians(dec)),a.dec_deg-dec))
        metrics['libration_lon_arcsec'].append(3600*(float(v[13])-a.earth_lon_deg))
        metrics['libration_lat_arcsec'].append(3600*(float(v[14])-a.earth_lat_deg))
    return {k:stats(v) for k,v in metrics.items()}


def grid():
    return [[float(v) for v in row[1:]] for row in list(csv.reader(io.StringIO(content(GRID))))[1:]]


def run():
    data = points()
    estimates = [analytic.predict(p.utc,p.target,p.station) for p in data]
    params, fixed, ellipse = radial.compare(data,estimates)
    rows = []
    checkpoints = csv.DictReader(io.StringIO(content(PRED)))
    max_err = 0.
    for p,a,f,e,row in zip(data,estimates,fixed,ellipse,checkpoints,strict=True):
        require((p.uid,p.utc.isoformat(),p.station,p.target)==
                (row['uid'],row['utc'],row['station'],int(row['reflector'])),'JPL epoch mismatch')
        r = dict(uid=p.uid,utc=p.utc.isoformat(),station=p.station,target=NAMES[p.target],subset=p.subset,
                 flag=p.note,observed_s=p.tof,range_km=p.km,
                 legacy421_m=None if p.cached_s is None else (float(p.tof)-p.cached_s)*C*500,
                 fixed_m=float(1000*(p.km-f)),ellipse_m=float(1000*(p.km-e)),analytic_m=1000*(p.km-a.range_km),
                 centre_km=float(row['de421_geocentric_km']),alt_deg=float(row['de421_altitude_deg']),
                 pressure_hpa=p.pressure,temperature_c=round(p.temperature,4),humidity_pct=p.humidity,wavelength_nm=p.wavelength)
        for version in ('de421','de440'):
            def val(k): return float(row[version+'_'+k])
            geo=(float(p.tof)-(val('out_s')+val('back_s')))*C*500
            light=geo-val('shapiro_m')-val('clock_m')-val('atmosphere_m')
            r[version+'_geometry_m']=geo
            r[version+'_light_m']=light
            r[version+'_m']=light-val('solid_tide_m')
            delay_m=sum(val(k) for k in ('shapiro_m','clock_m','atmosphere_m','solid_tide_m'))
            r[version+'_corrected_s']=val('out_s')+val('back_s')+delay_m/(C*500)
            max_err=max(max_err,val('map_error_m'))
        for key in ('out_s','back_s','shapiro_m','clock_m','atmosphere_m','solid_tide_m'):
            r[key]=float(row['de421_'+key])
        for end in ('tx','target','rx'):
            for axis in 'xyz':
                k=end+'_'+axis
                r[k]=float(row[k])
        rows.append(r)
    sections = {s:[v for v in rows if v['subset']==s] for s in ('early','late','edc','flagged')}
    apol=sections['early']+sections['late']
    sections['apollo']=apol
    pairs=phase_pairs(rows)
    require(len(pairs)==32 and len(sections['edc'])==71,'Unexpected split')
    summary = dict(units='O-C metres unless specified',sampling='one weight per normal point',
            residuals={k:scores(v) for k,v in sections.items()},
            radial_fit=params,sky=sky_check(),
            chart=optics.audit(math.hypot(*v) for v in grid()),real_map_max_m=max_err,
            replay=json.loads(content(BASE/'replay.json')),pairs=dict(n=len(pairs),largest=pairs[0],
            median_abs_obs_km=median(abs(p['delta_obs_km']) for p in pairs),
            de421_abs_m=stats(p['de421_delta_oc_m'] for p in pairs)),
            outliers={k:max(apol,key=lambda r:abs(r[k+'_m']))['uid'] for k in ('de421','de440')})
    summary['diagnostic']={}
    for s,people in [('apollo',apol),('edc',sections['edc']),('flagged',sections['flagged'])]:
        split={}
        for key,fn in [('station',lambda r:r['station']),('target',lambda r:r['target']),
                       ('year',lambda r:r['utc'][:4]),('wavelength_nm',lambda r:str(r['wavelength_nm']))]:
            split[key]={v: {m:stats(r[m+'_m'] for r in people if fn(r)==v) for m in ['de421','de440']}
                        for v in sorted(set(map(fn,people)))}
        summary['diagnostic'][s]=split
    limits=optics.legacy_bounds()
    for key,group in sections.items():
        summary['residuals'][key]['excluded_arc60']=sum(float(r['observed_s'])>limits['arc60_s'] for r in group)
    return rows, pairs, summary


def csv_text(rows):
    output=io.StringIO()
    w=csv.DictWriter(output,list(rows[0]),lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    return output.getvalue()


def save(dest):
    rows,pairs,s=run()
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'summary.json').write_text(json.dumps(s,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    (dest/'residuals.csv').write_text(csv_text(rows),encoding='utf-8')
    (dest/'phase_pairs.csv').write_text(csv_text(pairs),encoding='utf-8')
    for mask,metrics in s['residuals'].items():
        print(mask, {k:round(m['mae'],5) for k,m in metrics.items() if isinstance(m,dict)})
    print(s['pairs'],s['chart'])
    return rows,pairs,s


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--out',type=Path,default=Path('build/lunar'))
    save(cli.parse_args().out)
