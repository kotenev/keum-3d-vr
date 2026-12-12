"""Generate a small reference internal energy table from Cantera 3.1 NASA7."""
from pathlib import Path
from scipy.constants import Avogadro, R, h, c
from .acquire import ROOT, sha, save

TABLE = ROOT/"internal.json"
NASA = "https://raw.githubusercontent.com/Cantera/cantera/v3.1.0/data/nasa_gas.yaml"


def generate(raw):
    import yaml
    names = "O O2 O3 N2 CO2 H H2 OH HO2 H2O H2O2 NO NO2 NO3 HNO2 HNO3 N2O5 N2O".split()
    # PyYAML 1.1 treats bare NO as False.
    data = {("NO" if x["name"] is False else x["name"]): x["thermo"] for x in yaml.safe_load(raw)["species"]}
    t = 298.15
    values = {}
    for key in names:
        spec = data[key]
        a = spec["data"][0]
        if spec["model"] != "NASA7" or not spec["temperature-ranges"][0] <= t <= spec["temperature-ranges"][1]:
            raise ValueError(key)
        enthalpy = R*(a[5]+sum(a[i]*t**(i+1)/(i+1) for i in range(5)))
        values["HONO" if key == "HNO2" else key] = enthalpy-R*t
    values["HO2NO2"] = -51750-R*t
    for name, wn in (("O1D", 15867.862), ("O1S", 33792.583)):
        values[name] = values["O"]+wn*100*h*c*Avogadro
    return dict(reference_K=t, internal_J_mol=values, nasa=NASA, sha256=sha(raw),
                oxygen="https://physics.nist.gov/PhysRefData/Handbook/Tables/oxygentable5.htm",
                acid="https://atct.anl.gov/Thermochemical%20Data/version%201.228/species/?species_number=575")


if __name__ == "__main__":
    save(TABLE, generate(Path("build/concave-nasa.yaml").read_bytes()))
