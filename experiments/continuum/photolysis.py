"""Why is the thermal diagonal irregular? Isolate initial SW sampling without advancing."""
import argparse
from pathlib import Path
from types import SimpleNamespace
import numpy as np

from . import ROOT, joint, linked, projection, save
from .joint import bind, photodata, coupled, chemistry, instant, radiation


class InitialSample(Exception):
    """Stop before integration when the initial diagnostic is available."""


def sample(height, spectrum):
    params = dict(joint.design()["base"], vertical_refinement=height)
    config = joint.model.AlignedExperiment.from_dict(params)
    z, base = config.grids()
    w = joint.split(base, spectrum)
    ref = photodata.reference_atmosphere(z, vertical_profile_policy="conservative")
    t, air = np.array(ref["T_K"]), np.array(ref["air_number_density_m3"])
    state = {k: np.array(v) for k, v in ref["concentrations_m3"].items()}
    args = config, z, w, t, air, state
    solar = np.asarray(photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])
    dz = np.diff(z)
    mech = chemistry.load_mechanism()

    def intercept(function, *, fast_state, longwave):
        def stop(*unused):
            def run(source):
                return fast_state(*args, source, 35., mech)
            rad, rates, *_ = run(solar)
            unit = radiation.PLANCK * radiation.LIGHT_SPEED * 1.e18 / (w * 1.e-9)
            # Subtract the fixed EUV glow and emission response before projecting.
            _, glow, *_ = run(np.zeros_like(w))
            run(unit)
            transmission = (fields[2] - fields[1]) / 1.e18
            weights, _ = projection.project(w, t)
            improved = {k: glow[k] + np.einsum("ij,ij->i", transmission, weights[k])
                        for k in instant.CHANNELS}

            def summarize(j):
                return dict(ground_s1=float(j[instant.CHANNELS[1]][0]),
                            gross_m2_s=float((dz * state["O3"]) @ sum(j[k] for k in instant.CHANNELS)))
            net = rad["down_flux_W_m2_nm"] - rad["up_flux_W_m2_nm"]
            raise InitialSample(dict(height=height, spectrum=spectrum, original=summarize(rates),
                                     projected=summarize(improved),
                                     sw_ground=float(net[0] @ coupled.spectral_weights(w))))
        return stop

    fields = []

    def observe(knots, temp, photons, **kwargs):
        fields.append(photons)
        return photodata.photolysis_rates(knots, temp, photons, **kwargs)

    chemistry_inputs = SimpleNamespace(**dict(vars(photodata), photolysis_rates=observe))
    run = bind(linked.simulate, instant=SimpleNamespace(initial=lambda n: args),
               photodata=chemistry_inputs, bind=intercept)
    try:
        run(1, True, 5.)
    except InitialSample as result:
        return result.args[0]
    raise ArithmeticError("No initial sample")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    args = parser.parse_args()
    rows = []
    for h, s in [(4, i) for i in range(1, 5)] + [(i, 4) for i in range(1, 4)]:
        row = sample(h, s)
        print(row, flush=True)
        rows.append(row)
    save(args.folder / "photolysis.json", rows)
