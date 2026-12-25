"""Paired UTC date bootstrap. All reported changes are corrected minus baseline."""
import random
from pathlib import Path
from statistics import fmean
from collections import defaultdict
from analyse import read, write

BASE=Path(__file__).resolve().parent


def estimate(rows,key1,key2):
    days=defaultdict(list)
    for r in rows:
        days[r['utc'][:10]].append(abs(float(r[key1]))-abs(float(r[key2])))
    groups=[(sum(v),len(v)) for _,v in sorted(days.items())]
    rng=random.Random(20261225)
    samples=[]
    for _ in range(5000):
        batch=rng.choices(groups,k=len(groups))
        samples.append(sum(v for v,n in batch)/sum(n for v,n in batch))
    samples.sort()
    def percentile(p):
        idx=(len(samples)-1)*p
        i=int(idx)
        return samples[i]+(samples[i+1]-samples[i])*(idx-i)
    return dict(n=len(rows),dates=len(groups),change_m=sum(v for v,n in groups)/len(rows),
                change_equal_date_m=fmean(v/n for v,n in groups),
                p025_m=percentile(.025),p975_m=percentile(.975))


def run():
    data=read(BASE/'diagnostics.csv')
    stats=[]
    for s in ('late','extra','edc'):
        rows=[r for r in data if r['subset']==s]
        for v in ('de421','de440'):
            for first,second in [('target','raw'),('target','common'),('common','raw')]:
                stats.append(dict(subset=s,version=v,first=first,second=second,
                     **estimate(rows,v+'_'+first+'_m',v+'_'+second+'_m')))
    return stats


if __name__=='__main__':
    write(BASE/'paired_bootstrap.csv',run())
