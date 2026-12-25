"""Offline geometry for lunar laser ranging with optional JPL/NAIF kernels.

Dependencies: numpy==2.3.5, skyfield==1.55, jplephem==2.24, sgp4==2.25,
skyfield-data==7.0.0, astropy-iers-data==0.2026.12.21.0.35.56.
Read-only. No implicit downloads or fallback ephemeris. Hashes below bind
the kernels and EOP. Place files under the local names in KERNELS. The last
two packages can supply de421.bsp and finals2000A.all without copying.

One launch epoch and one reflector per row. The three event vectors are
in parallel barycentric axes, all translated by the *same* Earth centre at
launch. Thus their distances retain the Earth's motion during the shot.
Geometric and corrected predictions are always returned separately.

This is a forward comparison at metre to sub-metre scales, not an ILRS
analysis-centre solution. No fit to ranges. No tectonic velocities, full tidal model or
ocean loading, complete TT-TDB or relativistic coordinate transform,
time-varying reflector displacements, or empirical station bias fitting.
Each ephemeris uses its own principal axis (PA) reflector table and lunar
orientation. The DE421 to DE440 mean-Earth rotation is not a correction
for differences of independently estimated reflector coordinates. We do not
substitute that rotation for a matched PA table.
The approximate propagation and clock terms are evaluated on the converged
geometric legs, not iterated back into the event times.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from importlib.util import find_spec
from math import cos, exp, isfinite, radians, sin
from operator import index
from pathlib import Path

C = 299792.458  # km/s
NAIF = 'https://naif.jpl.nasa.gov/pub/naif/generic_kernels/'
KERNELS = {
    'moon.bpc': (NAIF+'pck/moon_pa_de421_1900-2050.bpc',
                 '656f90616403d75a75f0cd6c8830fc5b44f8cb4facb5ccb8915e752b397520cf'),
    'moon.tf': (NAIF+'fk/satellites/moon_080317.tf',
                '78732477b96f9863e7b0d65bcee3c22b8707ca5ed0db56d1173319cb2e8c7993'),
    'de421.bsp': ('https://pypi.org/project/skyfield-data/7.0.0/',
                  'a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc'),
    'moon_pa_de440_200625.bpc': (NAIF+'pck/moon_pa_de440_200625.bpc',
                               '60cd55aa401ea2ea97360636f567554bfe4e37bb829f901b4460a455dfaf783f'),
    'moon_de440_250416.tf': (NAIF+'fk/satellites/moon_de440_250416.tf',
                            'a47c71e9c9f33796bdafb2c9d69a7ee447b6016ecad80f71cd6f3e479f9cf768'),
    'de440s.bsp': (NAIF+'spk/planets/de440s.bsp',
                   'c1c7feeab882263fc493a9d5a5b2ddd71b54826cdf65d8d17a76126b260a49f2'),
    'finals2000A.all': ('https://pypi.org/project/astropy-iers-data/0.2026.12.21.0.35.56/',
                       '74671baa82f08f085e122d98692ffd94e716f3329aef1d7187bb755d9ed77a7d'),
}
# Cartesian fixed Earth reference points in m, approximate normal latitude
# and height from Table 1, https://chinarxiv.org/items/chinaxiv-202503.00091 .
# Do not convert rounded lat/lon back to ECEF except for the replay mode.
SITES = {
    'APOL': (-1463999.073, -5166632.621, 3435012.802, 32.7804, 2786.5504),
    'GRSM': (4581691.775, 556196.341, 4389355.231, 43.7546, 1323.1842),
    'MATM': (4641978.524, 1393067.820, 4133249.696, 40.6487, 536.9815),
    'WETL': (4075576.182, 931785.739, 4801584.126, 49.1444, 665.4118),
}
# Murphy et al., Icarus 211, Table 4. DE421 PA frame, m, APOLLO order.
# https://tmurphy.physics.ucsd.edu/papers/Icarus-211-1103.pdf
REFLECTORS = (
    (1591967.923, 690698.118, 21003.312),
    (1114292.387, -781299.330, 1076058.310),
    (1652689.795, -520999.212, -109731.020),
    (1554679.329, 98094.120, 765004.914),
    (1339364.890, 801870.780, 756358.447),
)


# Park et al. (2021), Table 1, DE440 PA frame in metres. Not MER coordinates!
# https://ssd.jpl.nasa.gov/doc/Park.2021.AJ.DE440.pdf#page=4
REFLECTORS_DE440 = (
    (1591967.049, 690698.573, 21004.461),
    (1114291.452, -781299.273, 1076059.049),
    (1652689.369, -520998.431, -109729.869),
    (1554678.104, 98094.498, 765005.863),
    (1339363.598, 801870.995, 756359.260),
)


@dataclass(frozen=True)
class Prediction:
    out_s: float
    back_s: float
    geocentric_km: float     # simultaneous Earth/Moon centres at launch
    tx_km: tuple[float, float, float]
    target_km: tuple[float, float, float]
    rx_km: tuple[float, float, float]
    altitude_deg: float
    shapiro_m: float         # c * total delay / 2
    clock_m: float
    atmosphere_m: float | None
    solid_tide_m: float      # signed additive variant, excluded from corrected_range_km

    @property
    def round_trip_s(self):
        return self.out_s + self.back_s

    @property
    def range_km(self):
        return self.round_trip_s * C / 2

    @property
    def corrected_range_km(self):
        return self.range_km + (self.shapiro_m + self.clock_m + (self.atmosphere_m or 0.)) / 1000

    @property
    def corrected_round_trip_s(self):
        return self.corrected_range_km * 2 / C


def _checked(folder, name):
    path = Path(folder) / name
    module = {'de421.bsp': 'skyfield_data', 'finals2000A.all': 'astropy_iers_data'}.get(name)
    if not path.exists() and module:
        spec = find_spec(module)
        if spec and spec.origin:
            path = Path(spec.origin).parent / 'data' / name
    if not path.is_file():
        raise FileNotFoundError(f'{path} required, offline mode. Source: {KERNELS[name][0]}')
    digest = sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != KERNELS[name][1]:
        raise ValueError(f'SHA-256 mismatch: {path}')
    return path


def _mapping(lat, height, temp_c, elevation):
    # Mendes et al. (2002), FCULa. IERS Conventions 2010 §9.1.2.
    # Latitude in degrees, height in m. Marini fraction normalized at zenith.
    u = cos(radians(lat))
    a = .00121008 + 1.7295e-6*temp_c + 3.191e-5*u - 1.8478e-8*height
    b = .00304965 + 2.346e-6*temp_c - 1.035e-4*u - 1.856e-8*height
    d = .068777 + 1.972e-5*temp_c - .003458*u + 1.06e-7*height
    def den(x):
        return x + a/(x + b/(x + d))
    return den(1.)/den(sin(radians(elevation)))


def optical_delay_m(lat, height, elevation, pressure_hpa, wavelength_nm=532.,
                    temperature_c=15., humidity_pct=None):
    """Single-leg estimate. Water vapour is omitted if RH is not provided.

    IERS Conventions (2010), §9.1, eqs. 9.3–9.7. Mendes & Pavlis, 2004,
    https://doi.org/10.1029/2004GL020308 . Vapour pressure from the
    Magnus approximation over liquid water (including subzero extrapolation).
    """
    if not (3 <= elevation <= 90 and 200 <= pressure_hpa <= 1150
            and 355 <= wavelength_nm <= 1065 and -65 <= temperature_c <= 60
            and -90 <= lat <= 90 and -600 <= height <= 9000):
        raise ValueError('Meteorology, station, elevation or optical wavelength out of range')
    s = (1000/wavelength_nm)**2
    gravity = 1 - .00266*cos(2*radians(lat)) - 2.8e-7*height
    fh = .0099995995 * (19990.975*(238.0185+s)/(238.0185-s)**2
                       + 579.55174*(57.362+s)/(57.362-s)**2)
    zenith = .002416579 * fh * pressure_hpa
    if humidity_pct is not None:
        if not 0 <= humidity_pct <= 100:
            raise ValueError('Invalid relative humidity')
        vapour = .06112 * humidity_pct * exp(17.62*temperature_c/(243.12+temperature_c))
        fw = .003101 * (295.235 + 3*2.6422*s - 5*.03238*s**2 + 7*.004028*s**3)
        zenith += 1.e-4 * (5.316*fw - 3.759*fh) * vapour
    return zenith/gravity * _mapping(lat, height, temperature_c, elevation)


def _timescale(folder, legacy):
    from skyfield.api import load
    if legacy:
        return load.timescale(builtin=True)
    from skyfield.data import iers
    from skyfield.timelib import Timescale
    with _checked(folder, 'finals2000A.all').open('rb') as f:
        eop = iers.parse_x_y_dut1_from_finals_all(f)
    tt, dt, leap_days, leap_offsets = iers.build_timescale_arrays(eop['utc_mjd'], eop['dut1'])
    scale = Timescale((tt, dt), leap_days, leap_offsets)
    iers.install_polar_motion_table(scale, eop)
    return scale


def _lunar_frame(folder, version, stack, offsets):
    from skyfield.api import PlanetaryConstants
    pc = PlanetaryConstants()
    if version == 'de421':
        pc.read_text(_checked(folder, 'moon.tf').open('rb'))
        pc.read_binary(stack.enter_context(_checked(folder, 'moon.bpc').open('rb')))
        return pc.build_frame_named('MOON_PA_DE421'), offsets
    pc.read_text(_checked(folder, 'moon_de440_250416.tf').open('rb'))
    pc.read_binary(stack.enter_context(_checked(folder, 'moon_pa_de440_200625.bpc').open('rb')))
    # The DE440 PCK has two segments of the same body. Skyfield 1.55
    # would select its last segment (2426 onward). Select by coverage.
    matches = [seg for seg in pc._segment_list if seg.body == 31008
               and seg.initial_jd < 2453736 and seg.final_jd > 2461400]
    if len(matches) != 1:
        raise ValueError('No unique DE440 PCK segment covering 2006-2026')
    frame = pc.build_frame(pc.variables['FRAME_MOON_PA_DE440'], _segment=matches[0])
    return frame, offsets


def _series(values, default, n):
    if values is None:
        return [default]*n
    if isinstance(values, (int, float)):
        return [float(values)]*n
    result = list(values)
    if len(result) != n:
        raise ValueError('Weather/epoch lengths differ')
    return result


def _tide_displacement_m(site, sun, moon, sin_lat):
    """IERS 2010 §7.1.1 equations 7.5–7.6, in-phase degree 2/3 only.

    Input Earth-centred vectors (3, n), km. Assumes conventional tide-free
    station coordinates. sin_lat is geocentric, in the terrestrial frame.
    No extra removal of permanent tide. No frequency-dependent corrections.
    """
    import numpy as np
    radius = 6378.1366  # km
    radial = site / np.linalg.norm(site, axis=0)
    p2 = (3*sin_lat**2 - 1)/2
    h2 = .6078 - .0006*p2
    l2 = .0847 + .0002*p2
    displacement = np.zeros_like(radial)
    for body, ratio in ((sun, 132712440041.27942/398600.435507), (moon, 4902.800118/398600.435507)):
        distance = np.linalg.norm(body, axis=0)
        direction = body / distance
        x = np.sum(direction*radial, axis=0)
        tangent = direction - x*radial
        scale = 1000*ratio*radius*(radius/distance)**3
        displacement += scale*(radial*h2*(3*x*x-1)/2 + tangent*(3*l2*x))
        displacement += scale*(radius/distance)*(
            radial*.292*x*(5*x*x-3)/2 + tangent*.015*(15*x*x-3)/2)
    return displacement


def predict_many(epochs, reflectors, stations, kernels, *, version='de421',
                 pressure_hpa=None, wavelength_nm=None, temperature_c=None,
                 humidity_pct=None, legacy=False):
    """Return one Prediction per UTC-aware launch. No observed range input.

    Codes: APOL, GRSM, MATM, WETL. Reflector 0..4 follows APOLLO. Weather
    arguments can be scalar or row-wise. Missing pressure omits atmospheric
    correction (atmosphere_m=None), missing temperature assumes 15 deg C
    for the mapping and missing wavelength assumes 532 nm. Missing
    humidity omits the wet term. legacy=True reproduces the previous
    DE421 APOL geometric calculation using rounded coordinates, built-in
    time scale and no polar motion. Use .range_km for that comparison.
    """
    version = version.lower()
    if version not in ('de421', 'de440'):
        raise ValueError('Choose de421 or de440')
    dates, refs, codes = list(epochs), list(reflectors), list(stations)
    n = len(dates)
    if not n or len(refs) != n or len(codes) != n:
        raise ValueError('Expected the same nonzero number of epochs, reflectors and stations')
    if not all(isinstance(t, datetime) and t.utcoffset() is not None for t in dates):
        raise ValueError('Timezone-aware epochs required')
    dates = [t.astimezone(timezone.utc) for t in dates]
    if not all(datetime(2006, 1, 1, tzinfo=timezone.utc) <= t <
               datetime(2026, 12, 18, tzinfo=timezone.utc) for t in dates):
        raise ValueError('Outside supported epochs (2006-01-01 to 2026-12-17 UTC)')
    if any(c not in SITES for c in codes) or any(
            isinstance(i, bool) or not 0 <= index(i) < len(REFLECTORS) for i in refs):
        raise ValueError('Unrecognized site or reflector')
    if legacy and (version != 'de421' or set(codes) != {'APOL'}):
        raise ValueError('Legacy geometry only supported for Apache Point and DE421')
    p = _series(pressure_hpa, None, n)
    w = _series(wavelength_nm, 532., n)
    temp = _series(temperature_c, 15., n)
    rh = _series(humidity_pct, None, n)
    if humidity_pct is not None and temperature_c is None:
        raise ValueError('Humidity requires temperature')
    path = _checked(kernels, 'de421.bsp' if version == 'de421' else 'de440s.bsp')
    import numpy as np
    from skyfield.api import load_file, wgs84
    from skyfield.framelib import itrs
    from skyfield.timelib import tdb_minus_tt

    def norm(v):
        return np.linalg.norm(v, axis=0)

    def dot(u, v):
        return np.sum(u*v, axis=0)

    def inertial(matrix, rows):
        return np.einsum('ijk,ki->jk', matrix, rows)

    site = np.array([SITES[k] for k in codes])
    xyz = site[:, :3]/1000
    if legacy:
        xyz[:] = wgs84.latlon(32.7804, -105.8204, elevation_m=2786.55).itrs_xyz.km
    phi, lam = np.radians(site[:, 3]), np.arctan2(xyz[:, 1], xyz[:, 0])
    up = np.column_stack((np.cos(phi)*np.cos(lam), np.cos(phi)*np.sin(lam), np.sin(phi)))
    ts = _timescale(kernels, legacy)
    t0 = ts.from_datetimes(dates)
    with ExitStack() as stack:
        eph = load_file(str(path))
        stack.callback(eph.close)
        coords = REFLECTORS if version == 'de421' else REFLECTORS_DE440
        offsets = np.array([coords[i] for i in refs])/1000
        frame, offsets = _lunar_frame(kernels, version, stack, offsets)
        earth, moon, sun = eph['earth'], eph['moon'], eph['sun']
        at0 = earth.at(t0)
        origin = at0.position.km
        station0 = inertial(itrs.rotation_at(t0), xyz)
        tx = origin + station0
        centres = norm(moon.at(t0).position.km - origin)
        out = np.full(n, 1.28)
        for _ in range(6):
            tm = t0 + out/86400
            target = moon.at(tm).position.km + inertial(frame.rotation_at(tm), offsets)
            new = norm(target-tx)/C
            if np.max(abs(out-new)) < 1e-12:
                out = new
                break
            out = new
        else:
            raise ArithmeticError('Outward leg did not converge')
        back = out.copy()
        for _ in range(6):
            t1 = tm + back/86400
            at1 = earth.at(t1)
            station1 = inertial(itrs.rotation_at(t1), xyz)
            rx = at1.position.km + station1
            new = norm(target-rx)/C
            if np.max(abs(back-new)) < 1e-12:
                back = new
                break
            back = new
        else:
            raise ArithmeticError('Return leg did not converge')

        # First-order static monopole delay per leg. Positions in km.
        # IERS Conventions 2010, ch. 11. GM per JPL DE440 parameters.
        def gravity(source, mass_gm, start, end):
            chord = norm(start-end)
            radii = norm(start-source)+norm(end-source)
            return (2*mass_gm/C**2)*np.log1p(2*chord/(radii-chord))

        shapiro = np.zeros(n)
        for body, gm in [(sun, 132712440041.27942), (earth, 398600.435507), (moon, 4902.800118)]:
            center = body.at(tm).position.km
            shapiro += 500*(gravity(center, gm, tx, target) + gravity(center, gm, target, rx))

        # TT elapsed = TDB elapsed minus the change of (TDB-TT).
        # Include the leading topocentric simultaneity term v_E . r_station/c^2.
        def tdb_offset(t, body, st):
            return tdb_minus_tt(t.whole, t.tt_fraction) + dot(body.velocity.km_per_s, st)/C**2
        clock = (tdb_offset(t0, at0, station0)-tdb_offset(t1, at1, station1))*C*500

        def elevation(t, toward):
            return np.degrees(np.arcsin(np.clip(dot(inertial(itrs.rotation_at(t), up), toward)/norm(toward), -1, 1)))

        # Site perturbation changes path length minus its projection towards
        # the reflector. Compute the two station displacements separately.
        sin_lat = xyz[:, 2]/np.linalg.norm(xyz, axis=1)
        def tide_at(t, geocentre, station, direction):
            dr = _tide_displacement_m(station, sun.at(t).position.km-geocentre,
                                      moon.at(t).position.km-geocentre, sin_lat)
            return -dot(direction, dr)/norm(direction)
        tide = .5*(tide_at(t0, origin, station0, target-tx)
                   + tide_at(t1, at1.position.km, station1, target-rx))
        el0, el1 = elevation(t0, target-tx), elevation(t1, target-rx)
        start, middle, end = tx-origin, target-origin, rx-origin
        rows = []
        for i in range(n):
            atm = None
            if p[i] is not None:
                atm = .5*sum(optical_delay_m(site[i, 3], site[i, 4], alt, p[i], w[i], temp[i], rh[i])
                             for alt in (el0[i], el1[i]))
            row = Prediction(float(out[i]), float(back[i]), float(centres[i]),
                             *(tuple(map(float, vec[:, i])) for vec in (start, middle, end)),
                             float(el0[i]), float(shapiro[i]), float(clock[i]), None if atm is None else float(atm),
                             float(tide[i]))
            if not (isfinite(row.corrected_range_km) and 300000 < row.range_km < 450000):
                raise ArithmeticError('Invalid orbit or time of flight')
            rows.append(row)
        return rows


def orbit_xyz(epochs, kernels, version='de440'):
    """Instantaneous Moon−Earth ICRF vectors (km), with no light-time shift."""
    version = version.lower()
    if version not in ('de421', 'de440'):
        raise ValueError('Choose de421 or de440')
    dates = list(epochs)
    if not dates or not all(isinstance(t, datetime) and t.utcoffset() is not None
                            and 2006 <= t.astimezone(timezone.utc).year <= 2026 for t in dates):
        raise ValueError('Nonempty aware UTC epochs, years 2006-2026 required')
    path = _checked(kernels, 'de421.bsp' if version == 'de421' else 'de440s.bsp')
    from skyfield.api import load_file
    t = _timescale(kernels, False).from_datetimes(dates)
    eph = load_file(str(path))
    try:
        vectors = eph['moon'].at(t).position.km - eph['earth'].at(t).position.km
        return [tuple(map(float, x)) for x in vectors.T]
    finally:
        eph.close()
