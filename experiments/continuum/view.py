"""Small offline slices of the saved 3-D fields. Temperatures and velocities on fixed scales."""
from pathlib import Path
import json
import numpy as np
from . import ROOT, sha

OUTPUT = Path("mkdocs/assets/continuum-2026-12-12.html")


def load(group,name):
    file = ROOT/group/(name+".npz")
    row = json.loads(file.with_suffix(".json").read_bytes())
    if row["fields_sha256"]!=sha(file.read_bytes()):
        raise ValueError(name)
    with np.load(file) as data:
        return data["frames"].astype(float),row["history"]


def datasets():
    globe,cloud = {},{}
    for name in ("exterior","interior","inverse"):
        data,hist = load("globe",name)
        temp = data[:,0,0]
        u,v = data[:,1,0],data[:,2,0]
        uc = .5*(u+np.roll(u,1,axis=-1))
        vc = .5*(v+np.roll(v,1,axis=-2))
        globe[name]=dict(temp=(temp-temp[0]).round(3).tolist(),wind=np.hypot(uc,vc).round(3).tolist(),
                         rms=[round(r["rms_wind"],3) for r in hist])
    for name in ("half_dt","step24","horizontal32","horizontal48"):
        data,hist = load("weather",name)
        mass = data[:,5]+data[:,6]
        sections = mass.sum(axis=(1,2))
        center = np.where(sections.max(1)>0, sections.argmax(1), data.shape[-1]//2)
        w = np.stack([frame[0,:,:,i] for frame,i in zip(data,center)])
        condensate = np.stack([frame[:,:,i] for frame,i in zip(mass,center)])
        cloud[name]=dict(w=(.5*(w+np.roll(w,1,axis=1))).round(3).tolist(),
                         x=(12*(center+.5)/data.shape[-1]).round(2).tolist(),
                         condensate=(condensate*1000).round(4).tolist(),
                         rain=[round(r["precip_kg_m2"],5) for r in hist],
                         olr=[round(r["olr"],2) for r in hist])
    return dict(globe=globe,cloud=cloud)


def render():
    return Path(__file__).with_name("viewer.html").read_text().replace(
        "/*FIELDS*/null",json.dumps(datasets(),separators=(",",":"),allow_nan=False))


if __name__=="__main__":
    OUTPUT.write_text(render())
