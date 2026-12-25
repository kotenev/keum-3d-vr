"""Generate two independent JPL predictions per epoch, without reading measured
ranges into either forward solver. Export an offline numerical checkpoint.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
from datetime import datetime, timedelta
from pathlib import Path

from . import jpl, optics
from .observations import points, BASE, C, UTC, require


def encode(rows):
    out = io.StringIO()
    w = csv.writer(out, lineterminator='\n')
    w.writerows(rows)
    return gzip.compress(out.getvalue().encode('ascii'), compresslevel=9, mtime=0)


def solve(kernels, dest):
    pts = points()
    times = [p.utc for p in pts]
    args = times, [p.target for p in pts], [p.station for p in pts]
    met = dict(pressure_hpa=[p.pressure for p in pts], temperature_c=[p.temperature for p in pts],
               humidity_pct=[p.humidity for p in pts], wavelength_nm=[p.wavelength for p in pts])
    replay = jpl.predict_many(*(a[:4296] for a in args), kernels,legacy=True)
    err = max(abs(z.round_trip_s-p.cached_s)*C*500 for p,z in zip(pts,replay))
    require(err<.001,'Legacy DE421 replay exceeds 1 mm')
    print(f'Legacy DE421 replay: maximum difference {err:.9f} m')
    def compute(version):
        print('Computing',version,flush=True)
        return jpl.predict_many(*args,kernels,version=version,**met)
    v1, v2 = compute('de421'), compute('de440')
    cols = ('out_s','back_s','geocentric_km','altitude_deg','shapiro_m','clock_m',
            'atmosphere_m','solid_tide_m','map_error_m')
    def record(z):
        legs = optics.mapped_legs(z.tx_km,z.target_km,z.rx_km,quadrature=True)
        error = max(abs(legs[0]-z.out_s),abs(legs[1]-z.back_s))*C*1000
        require(error<.001, 'Coordinate representation changed a physical leg')
        return [f'{z.out_s:.14f}',f'{z.back_s:.14f}',f'{z.geocentric_km:.8f}',
                f'{z.altitude_deg:.7f}',*[f'{x:.9f}' for x in
                (z.shapiro_m,z.clock_m,z.atmosphere_m,z.solid_tide_m,error)]]
    rows = [['uid','utc','station','reflector',*[v+'_'+k for v in ('de421','de440') for k in cols],
             'tx_x','tx_y','tx_z','target_x','target_y','target_z','rx_x','rx_y','rx_z']]
    for p,x,y in zip(pts,v1,v2,strict=True):
        rows.append([p.uid,p.utc.isoformat(),p.station,p.target,*record(x),*record(y),
                     *[f'{k:.9f}' for k in (*x.tx_km,*x.target_km,*x.rx_km)]])
    # Geometric orbit only for the viewer. Never used to time a pulse.
    start,end = datetime(2006,1,1,tzinfo=UTC),datetime(2026,12,17,tzinfo=UTC)
    stamps = [start+timedelta(hours=12*i) for i in range((end-start).days*2+1)]
    track = jpl.orbit_xyz(stamps,kernels,version='de421')
    grid = [['utc','x_km','y_km','z_km']]+[[t.isoformat(),*[f'{q:.5f}' for q in v]]
                                         for t,v in zip(stamps,track,strict=True)]
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'prediction.csv.gz').write_bytes(encode(rows))
    (dest/'orbit.csv.gz').write_bytes(encode(grid))
    (dest/'replay.json').write_text(json.dumps(dict(epochs=len(replay),max_m=err,
          kernels={k:d for k,(_,d) in jpl.KERNELS.items()}),indent=2)+'\n')
    print('Saved',len(rows)-1,'events and',len(track),'geocentric epochs')


def verify(generated,reference=BASE):
    """Check floating point equivalence across supported BLAS/hardware."""
    for name in ['prediction.csv.gz','orbit.csv.gz']:
        with gzip.open(generated/name,'rt') as g, gzip.open(reference/name,'rt') as r:
            table1,table2=csv.reader(g),csv.reader(r)
            head=next(table1)
            require(head==next(table2),'Columns changed')
            for i,(one,two) in enumerate(zip(table1,table2,strict=True)):
                for key,x,y in zip(head,one,two,strict=True):
                    if x==y: continue
                    require(key not in ('utc','uid','station','reflector'),f'{name} identity mismatch')
                    tol=2e-12 if key.endswith('_s') else 2e-5 if key.endswith('_m') else 2e-5
                    require(abs(float(x)-float(y))<=tol,f'{name} row {i} field {key}: {x} vs {y}')
    for path in (generated,reference):
        replay=json.loads((path/'replay.json').read_text())
        require(replay['epochs']==4296 and replay['max_m']<.001 and
                replay['kernels']=={k:d for k,(_,d) in jpl.KERNELS.items()},'Replay manifest')
    print('JPL checkpoints verified')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernels',type=Path,required=True)
    parser.add_argument('--out',type=Path,default=Path('build/lunar/jpl'))
    parser.add_argument('--verify',action='store_true')
    a=parser.parse_args()
    require(a.out.resolve()!=BASE.resolve() or not a.verify, 'Cannot verify against overwritten data')
    solve(a.kernels,a.out)
    if a.verify: verify(a.out)
