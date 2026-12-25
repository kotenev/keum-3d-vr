"""Diagnostic geocentre vs reflector contributions. Never changes the main forecast.
Run from the root of KEUM v2 with PYTHONPATH=. and the pinned kernels.
"""
import argparse
import csv
import gzip
from pathlib import Path
import numpy as np
from skyfield.api import load_file
from skyfield.framelib import itrs
from experiments.lunar import jpl, observations as obs


def centre_times(pts,kernels,version):
    # This geometric endpoint is hypothetical. The point-mass Shapiro
    # approximation is singular at the centre, so evaluate geometry only.
    t=jpl._timescale(kernels,False).from_datetimes([p.utc for p in pts])
    points=np.array([jpl.SITES[p.station][:3] for p in pts])/1000
    eph=load_file(str(jpl._checked(kernels,version+'.bsp' if version=='de421' else 'de440s.bsp')))
    def site(now):
        offset=np.einsum('ijk,ki->jk',itrs.rotation_at(now),points)
        return eph['earth'].at(now).position.km + offset
    try:
        tx=site(t)
        def leg(start,epoch,end):
            tau=np.full(len(pts),1.28)
            for _ in range(10):
                next_tau=np.linalg.norm(end(epoch+tau/86400)-start,axis=0)/obs.C
                if max(abs(next_tau-tau))<1e-12:
                    return next_tau
                tau=next_tau
            raise ArithmeticError('centre light time failed')
        moon=lambda epoch:eph['moon'].at(epoch).position.km
        outward=leg(tx,t,moon)
        tm=t+outward/86400
        return outward+leg(moon(tm),tm,site)
    finally:
        eph.close()


def run(kernels,out):
    pts=obs.points()
    virtual={v:centre_times(pts,kernels,v) for v in ['de421','de440']}
    data=[]
    with gzip.open(obs.BASE/'prediction.csv.gz','rt',encoding='ascii') as f:
        for p,row,a,b in zip(pts,csv.DictReader(f),virtual['de421'],virtual['de440'],strict=True):
            if row['uid']!=p.uid:
                raise ValueError('input sequence')
            def diff(key):
                return float(row['de440_'+key])-float(row['de421_'+key])
            c=(b-a)*obs.C*500
            geo=(diff('out_s')+diff('back_s'))*obs.C*500
            prop=sum(diff(k) for k in ('clock_m','shapiro_m','atmosphere_m','solid_tide_m'))
            data.append(dict(uid=p.uid,utc=p.utc.isoformat(),subset=p.subset,target=obs.NAMES[p.target],
                     station=p.station,centre_m=c,surface_increment_m=geo-c,corrections_m=prop,total_m=geo+prop))
    with out.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=data[0].keys(),lineterminator='\n')
        w.writeheader()
        w.writerows(data)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernels',type=Path)
    cli.add_argument('output',type=Path)
    args=cli.parse_args()
    run(args.kernels,args.output)
