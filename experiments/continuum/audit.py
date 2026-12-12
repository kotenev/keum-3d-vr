"""Audit field integrity, the common 140-cell projection, and all registered sequences."""
import argparse
import json
from pathlib import Path
import numpy as np
from experiments.ozone.analyze import columns, sequence
from . import ROOT, sha, save, joint, projection, extension, confirmation, weather, globe, linked


def read(name):
    return json.loads((ROOT/name).read_bytes())


def field(name,design):
    row = read(name+".json")
    f = row["fields"]
    if row["sha256"]!=joint.model.canonical(f) or f["design"]!=joint.model.canonical(design):
        raise ValueError(f"Stale {name}")
    a,s,z,t = f["levels"]
    params = f["parameters"]
    steps = t*(2 if name.startswith("grid") else 1)
    if not (len(f["final"])==140*z and params["n_streams"]==4*a
            and len(f["history"])==steps+1 and f["history"][-1][0]==20
            and max(map(abs,f["element_drift"].values()))<1e-8
            and max(x["change"] for x in f["sweep"])<=2e-12):
        raise ArithmeticError(name)
    return f


def metrics(rows):
    levels = [row["levels"][0] for row in rows]
    values = [columns(r) for r in rows]
    out = {k:sequence(levels,[v[k] for v in values]) for k in ("column","loss")}
    # Compare layer columns, not point values at noncoincident centres.
    grids = [np.array(r["edges"])[::i] for r,i in zip(rows,levels)]
    if not all(np.array_equal(g,grids[0]) for g in grids):
        raise ValueError("Nonconforming vertical grids")
    def common(r,k):
        return (np.diff(r["edges"])*r[k]).reshape(140,-1).sum(axis=1)
    final = [common(r,"final") for r in rows]
    loss = [common(r,"initial")-end for r,end in zip(rows,final)]
    for key,v in (("loss",loss),("column",final)):
        out[key]["layer_l1_relative"] = [float(abs(a-b).sum()/abs(b).sum()) for a,b in zip(v,v[1:])]
    return out


def report():
    for m in (joint,projection,extension,confirmation):
        if m.design()!=json.loads(m.PLAN.read_bytes()):
            raise ValueError(m.PLAN)
    def original(idx):
        return field("grid_"+"-".join(map(str,idx)),joint.design())
    first = [original([i]*4) for i in range(1,5)]
    pressure = [field(f"project_{i}",(projection if i<=5 else extension if i==6 else confirmation).design())
                for i in range(2,8)]
    initial = float(columns(first[0])["loss"])
    changes = {axis:float(columns(original([1+int(i==j) for i in range(4)]))["loss"])/initial-1
               for j,axis in enumerate(joint.design()["axes"])}
    forecast = confirmation.design()["forecast_m2"]
    loss = float(columns(pressure[-1])["loss"])
    result = dict(original=metrics(first),single_refinement_relative=changes,
                  first_projected=metrics(pressure[:4]),refined=metrics(pressure[1:5]),
                  confirmed=metrics(pressure[1:]),all_projected=metrics(pressure),
                  forecast_m2=forecast,forecast_relative_error=abs(forecast/loss-1),
                  resolutions=[dict(level=r["levels"][0],layers=len(r["final"]),
                    streams=r["parameters"]["n_streams"],dt=r["parameters"]["coupling_step_s"],
                    points=r["wavelength_count"],action=r["action_count"],
                    loss_m2=float(columns(r)["loss"]),column_m2=float(columns(r)["column"])) for r in pressure])
    for group,module in (("globe",globe),("weather",weather)):
        summary = {}
        for file in sorted((ROOT/group).glob("*.json")):
            r = json.loads(file.read_bytes())
            if r["code"]!=sha(Path(module.__file__).read_bytes()) or r["fields_sha256"]!=sha(file.with_suffix(".npz").read_bytes()):
                raise ValueError(file)
            summary[file.stem] = dict(r["history"][-1],max_cfl=r["max_cfl"])
        result[group]=summary
    result["linked"]={}
    for key in linked.CASES:
        r = read(f"linked/{key}.json")
        if r["code"]!=sha(Path(linked.__file__).read_bytes()) or abs(r["residual_J_m2"])>1e-3:
            raise ValueError(key)
        result["linked"][key] = dict(r["diagnostics"][-1],loss_m2=r["loss_m2"],
             residual=r["residual_J_m2"],airglow=r["airglow_W_m2"])
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record",action="store_true")
    args=parser.parse_args()
    summary=report()
    if args.record:
        save(ROOT/"report.json",summary)
    elif summary!=read("report.json"):
        raise ValueError("Report changed")
    print(summary["confirmed"]["loss"])
