"""Pack a self-contained, no-network observatory for GitHub Pages and file URLs."""
import argparse
import json
from pathlib import Path
from . import evaluate
from .observations import ROOT

FIELDS = ('uid','utc','station','target','subset','flag','observed_s','range_km','centre_km','alt_deg',
          'de421_m','de440_m','analytic_m','ellipse_m','fixed_m','de421_geometry_m','de421_light_m',
          'out_s','back_s','shapiro_m','clock_m','atmosphere_m','solid_tide_m',
          'tx_x','tx_y','tx_z','target_x','target_y','target_z','rx_x','rx_y','rx_z')


def pack(rows,pairs,summary):
    def shorten(r,k):
        v=r[k]
        if k in ('out_s','back_s'): return round(v,13)
        if isinstance(v,float): return round(v,7 if k in ('range_km','centre_km') else 5)
        return v
    payload=dict(cols=FIELDS, data=[[shorten(r,k) for k in FIELDS] for r in rows],
                 grid=[[round(v,2) for v in xyz] for xyz in evaluate.grid()],
                 pairs=[[p['a'],p['b'],p['cycles']] for p in pairs],
                 scale=summary['chart']['scale_km'])
    data=json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    template=Path(__file__).with_name('viewer.html').read_text(encoding='utf-8')
    if template.count('/*DATA*/null')!=1:
        raise ValueError('Viewer data slot')
    return template.replace('/*DATA*/null',data)


def build(out):
    html=pack(*evaluate.run())
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(html,encoding='utf-8')
    print(out,len(html.encode()))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--out',type=Path,default=ROOT/'build/lunar/lunar-ranging.html')
    build(cli.parse_args().out)
