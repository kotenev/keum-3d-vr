"""Boulder 100 m column estimates from a date and optional ozone-free sounding."""
import argparse
import csv
from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from threadpoolctl import threadpool_limits

from .collect import ROOT
from .features import holdout, predictors, read_years
from .fit import blend, predict

COLUMNS = ["height_km", "pressure_hPa", "temperature_C", "humidity_percent"]


def inputs(day, weather=None):
    if weather:
        with weather.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != COLUMNS:
                raise ValueError(f"CSV headers must be {COLUMNS}")
            values = np.array([[999. if k == 'humidity_percent' and r[k] == '' else float(r[k]) for k in COLUMNS] for r in reader])
        if len(values) < 3 or not np.isfinite(values).all():
            raise ValueError("Supply finite meteorological measurements")
        h, p, t, rh = values.T
        if not (np.all(np.diff(h) > 0) and 1.6 < h[0] <= 1.75 and
                0 < p.min() <= p.max() < 1100 and -150 < t.min() <= t.max() < 80
                and np.all(((0 <= rh) & (rh <= 100)) | (rh == 999.)) and rh.min() <= 100):
            raise ValueError("Check launch height, units, ordering and missing values")
        launch = h[0]*1000
    else:
        launch = 1743.
    m = holdout.coords.HeightMapping(launch)
    centers = np.arange(1800, 38100, 100)
    if weather:
        centers = centers[centers+50 <= 1000*h[-1]]
        if not len(centers):
            raise ValueError("No complete layer")
    z = np.array([m.geometric(v)/1000 for v in centers])
    width = np.array([m.geometric(v+50)-m.geometric(v-50) for v in centers])
    if weather:
        x = predictors(z, day.isoformat(), h, p*100, t+273.15, rh)
    else:
        phase = 2*np.pi*(day.timetuple().tm_yday-1)/365.25
        x = np.column_stack((z, np.full_like(z, np.sin(phase)), np.full_like(z, np.cos(phase))))
    return centers, width, x


def estimate(day, output, weather=None):
    if output.exists():
        raise FileExistsError(output)
    mode = "weather" if weather else "calendar"
    centers, width, x = inputs(day, weather)
    design = json.loads((ROOT/"models/design.json").read_bytes())["models"][mode]["best"]
    train = read_years(range(2016, 2025))
    with threadpool_limits(limits=1):
        a,b = [predict(train, [SimpleNamespace(x=x)], mode, design[k]) for k in ("left", "right")]
    column = blend(a, b, design["weight"])*1e20
    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("x", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "mode", "reported_center_m", "geometric_center_km",
                         "ozone_column_m2", "ozone_number_density_m3"])
        writer.writerows((day.isoformat(), mode, h, z, y, y/dz)
                         for h,z,y,dz in zip(centers,x[:,0],column,width))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--weather", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    estimate(args.date, args.output, args.weather)
