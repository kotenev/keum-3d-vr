"""Project ephemeris directions at the current atlas radii.

Keep ephemeris.py byte-identical for the archived equilibrium experiment.
These are directions from the centre, distinct from the cavity observer's rays.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path

from astronomy import ephemeris


SUN_ORBIT_RADIUS = (ephemeris.EARTH_RADIUS + ephemeris.STAR_RADIUS) / 2


def observe(dt, lat_deg, lon_deg, tz="UTC"):
    result = ephemeris.observe(dt, lat_deg, lon_deg, tz)
    result["sun_inner_xyz"] = ephemeris.internal_globe_point(
        result["sun_alt_deg"], result["sun_az_deg"], SUN_ORBIT_RADIUS
    )
    result["sun_orbit_radius"] = SUN_ORBIT_RADIUS
    result["moon_orbit_radius"] = (ephemeris.STAR_RADIUS + SUN_ORBIT_RADIUS) / 2
    result["crystal_radius"] = (ephemeris.EARTH_RADIUS + SUN_ORBIT_RADIUS) / 2
    result["moon_inner_xyz"] = ephemeris.internal_globe_point(
        result["moon_alt_deg"], result["moon_az_deg"], result["moon_orbit_radius"]
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--utc", required=True)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lon", type=float, required=True)
    parser.add_argument("--tz", default="UTC")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    dt = datetime.fromisoformat(args.utc.replace("Z", "+00:00"))
    data = observe(dt, args.lat, args.lon, args.tz)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
