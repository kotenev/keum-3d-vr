"""Repack the BSD-licensed RRTMGP arrays for offline NumPy access."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from scipy.io import netcdf_file
import numpy as np
from . import ROOT, sha, save

FILES = {"gas":"rrtmgp-gas-lw-g256.nc", "cloud":"rrtmgp-clouds-lw-g256.nc",
         "compare":"examples/all-sky/reference/rrtmgp-allsky-lw-no-aerosols-gpt-clouds.nc"}
TABLE = ROOT/"rrtmgp"
COMMIT = "dd983b15da21e6c482b004c50e73f6319bffdd21"


def pack():
    info = json.loads(Path("build/rrtmgp-items.json").read_bytes())
    if info["sha"] != COMMIT:
        raise ValueError("Unexpected revision")
    ref = {r["path"]:r["sha"] for r in info["tree"]}
    TABLE.mkdir(parents=True,exist_ok=True)
    records = {}
    for key,name in dict(FILES,license="LICENSE").items():
        src = Path("build")/("rrtmgp-data-LICENSE" if key=="license" else Path(name).name)
        raw = src.read_bytes()
        if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=ref[name]:
            raise ValueError(name)
        if key=="license":
            path = TABLE/"LICENSE"
            path.write_bytes(raw)
        else:
            path = TABLE/(key+".npz")
            with tempfile.TemporaryDirectory() as tmp:
                classic = Path(tmp)/"classic.nc"
                subprocess.run(["nccopy","-k","classic",src,classic],check=True)
                with netcdf_file(classic,mmap=False) as dat:
                    np.savez_compressed(path,**{k:v.data for k,v in dat.variables.items()})
        records[path.name]=dict(original=sha(raw),sha256=sha(path.read_bytes()),
             url=f"https://raw.githubusercontent.com/earth-system-radiation/rrtmgp-data/{COMMIT}/{name}")
    save(TABLE/"sources.json",records)


if __name__=="__main__":
    pack()
