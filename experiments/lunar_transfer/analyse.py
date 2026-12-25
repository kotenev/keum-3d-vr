"""Reproducible post-merge diagnostics, using the Python standard library only."""
import csv
import json
from statistics import median, fmean
from collections import defaultdict, Counter
from math import sqrt,isfinite
from pathlib import Path
import sys
import random

BASE=Path(__file__).resolve().parent
VERSIONS=['de421','de440']


def read(file):
    with file.open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f))


def write(path,rows):
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def require(ok,why):
    if not ok:
        raise ValueError(why)


def stats(v):
    a=sorted(map(abs,v))
    p=(len(v)-1)*.95
    q=int(p)
    return dict(n=len(v),bias_m=fmean(v),mae_m=fmean(a),median_abs_m=median(a),
           rmse_m=sqrt(fmean(x*x for x in v)),p95_abs_m=a[q]+(p-q)*(a[min(q+1,len(a)-1)]-a[q]),max_abs_m=a[-1])


def sub(groups,key):
    result=defaultdict(list)
    for row in groups:
        result[key(row)].append(row)
    return dict(sorted(result.items()))


def learn(data):
    train=[r for r in data if r['subset']=='early']
    require(len(train)==2766 and all(2006<=int(r['utc'][:4])<=2015 and r['station']=='APOL' for r in train),'Fit split')
    out={}
    for v in VERSIONS:
        offsets={'all':median(float(r[v+'_m']) for r in train)}
        for name,rows in sub(train,lambda r:r['target']).items():
            offsets[name]=median(float(r[v+'_m']) for r in rows)
        require(len(offsets)==6,'Five reflectors required')
        out[v]=offsets
    return out


def evaluate(rows,label,unit,key,offsets):
    days=sub(rows,lambda r:r['utc'][:10])
    codes=sorted(set(r['station'] for r in rows))
    for v in VERSIONS:
        for mode in ('raw','common','target'):
            def err(r):
                return float(r[v+'_m'])-(0 if mode=='raw' else offsets[v]['all' if mode=='common' else r['target']])
            errors=[err(r) for r in rows]
            result=stats(errors)
            result['date_equal_mae_m']=fmean(fmean(abs(err(r)) for r in group) for group in days.values())
            yield dict(subset=label,by=unit,value=key,station_codes='+'.join(codes),dates=len(days),
                       version=v,mode=mode,**result)


def analyse(rows,centre,output):
    require(len(rows)==len(set(r['uid'] for r in rows))==len(set((r['utc'],r['station'],r['target']) for r in rows)),'Coverage')
    for r in rows:
        for v in VERSIONS:
            error=(float(r['observed_s'])-float(r[v+'_corrected_s']))*149896229
            require(isfinite(error) and abs(error-float(r[v+'_m']))<1e-6,'O-C sign or units')
            if r['subset'].startswith('extra'):
                predicted=sum(float(r[v+'_'+k]) for k in ('out_s','back_s'))+sum(
                    float(r[v+'_'+k]) for k in ('shapiro_m','clock_m','atmosphere_m','solid_tide_m'))/149896229
                require(abs(predicted-float(r[v+'_corrected_s']))<1e-14,'Propagation')
                require(r['utc'][:4] in ['2024','2025'],'External epoch')
                require(bool(r['flag'])==(r['subset']=='extra_flagged'),'Quality partition')
    offsets=learn(rows)
    require(learn([dict(r,de421_m=42,de440_m=-999) if r['subset']!='early' else r for r in rows])==offsets,'Look-ahead')
    metrics=[]
    groups=sub(rows,lambda r:r['subset'])
    for label,group in groups.items():
        metrics.extend(evaluate(group,label,'all','all',offsets))
        for by,fn in [('year',lambda r:r['utc'][:4]),('station',lambda r:r['station']),
                      ('target',lambda r:r['target']),('station/target',lambda r:r['station']+'/'+r['target']),
                      ('station/year',lambda r:r['station']+'/'+r['utc'][:4])]:
            for value,part in sub(group,fn).items():
                metrics.extend(evaluate(part,label,by,value,offsets))
    indexed={r['uid']:r for r in rows}
    require(len(centre)==len(set(r['uid'] for r in centre))==4388,'Reference mapping')
    for p in centre:
        r=indexed[p['uid']]
        require(all(p[k]==r[k] for k in ['station','utc','target','subset']),'Index')
        terms=sum(float(p[k]) for k in ['centre_m','surface_increment_m','corrections_m'])
        require(abs(terms-float(p['total_m']))<1e-9 and abs(terms-(float(r['de421_m'])-float(r['de440_m'])))<1e-6,'Signed closure')
    differences=[]
    for label,group in sub(centre,lambda r:r['subset']).items():
        for key,part in [('all',group),*sub(group,lambda r:r['target']).items()]:
            d={k:fmean(float(r[k]) for r in part) for k in ('centre_m','surface_increment_m','corrections_m','total_m')}
            differences.append(dict(subset=label,target=key,n=len(part),**d))
    write(output/'scores.csv',metrics)
    write(output/'difference.csv',differences)
    (output/'offsets.json').write_text(json.dumps(offsets,indent=2,sort_keys=True)+'\n')
    results=[]
    for r in rows:
        result={k:r[k] for k in ['uid','utc','station','target','subset','flag']}
        for v in VERSIONS:
            x=float(r[v+'_m'])
            result.update({v+'_raw_m':x,v+'_common_m':x-offsets[v]['all'],v+'_target_m':x-offsets[v][r['target']]})
        results.append(result)
    write(output/'diagnostics.csv',results)
    print('Counts',Counter(r['subset'] for r in rows))
    for item in metrics:
        if item['by']=='all' and item['subset'] in ['late','extra','edc']:
            print(item['subset'],item['version'],item['mode'],item['n'],item['dates'],
                  'MAE cm',round(item['mae_m']*100,3),'bias cm',round(item['bias_m']*100,3))
    print('OK. Timing, split, offsets, checks of coverage, duplicate keys and differential closure passed.')


if __name__=='__main__':
    dest=Path(sys.argv[1]) if len(sys.argv)>1 else BASE
    analyse(read(BASE/'residuals.csv')+read(BASE/'extra_predictions.csv'),read(BASE/'centre.csv'),dest)
