"""Standalone browser for measured-in-code fields. No external runtime resources."""
from pathlib import Path
import json
import numpy as np
from experiments.coupled import tiles
from . import ROOT, atmosphere, read, measure

OUTPUT = Path("mkdocs/assets/dynamo-2026-12-12.html")


def render():
    maps = {}
    for kind in atmosphere.KINDS:
        for n in (4, 6, 8, 10, 12):
            with np.load(ROOT/f"windows/{kind}_{n}_3_0_1_20.npz") as f:
                # The last kick of each step is evaluated just before the archived end state.
                p = f["electric_potential"][1::2]
                p -= .5*(p.max((1, 2), keepdims=True)+p.min((1, 2), keepdims=True))
                loss = np.einsum("z,tzij->tij", tiles.DZ, tiles.REF["O3"][None, :, None, None]-f["n_O3"])
                fields = [p, f["electric_joule"][1::2]*1.e6, f["electric_pedersen"][1::2],
                          f["electric_hall"][1::2], f["electrons_m2"]/1.e16, loss/1.e19]
                maps[kind+str(n)] = np.stack(fields)[:, :, ::-1].round(8).tolist()
    with np.load(ROOT/"climate_12_48.npz") as f:
        h = f["history"]
        response = ((h[1, :, 0]-h[0, :, 0])*1.e6).round(5).T.tolist()
    table = measure.targets(ROOT/"bench")
    z = table[:, 1::2]+1j*table[:, 2::2]
    delay = -np.gradient(np.unwrap(np.angle(z[:, 1::2]), axis=0), table[:, 0]*2*np.pi, axis=0)
    args = dict(maps=maps, response=response, delay=(delay*1.e12).round(4).tolist())
    template = Path(__file__).with_name("viewer.html").read_text()
    return template.replace("__DATA__", json.dumps(args, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        f.write(render())
