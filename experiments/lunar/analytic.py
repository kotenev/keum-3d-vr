"""Offline analytic lunar geometry for the KEUM range experiments (1992–2026).

This is a forward model. No measured ranges, Solar System kernel, learned
coefficient or precomputed Moon table is read here. Expect kilometre-scale
truncation error. Mean equator and equinox of date, UTC ~ UT1, TT ~ TDB.
Geocentric light time is for the round-trip observable; individual legs
are NOT barycentric times. No atmospheric, relativistic, tidal or polar
motion corrections. Geometry below the horizon is not an observable.

Numerical sources:
* J. Meeus, Astronomical Algorithms, 2nd ed. (1998), chapters 12, 21, 22,
  47, lunar series 47.A/B. Use geometric mean longitude at J2000 from
  Simon et al. (1994), as in SOFA Moon98, since light time is solved here.
  https://www.iausofa.org/
  https://github.com/liberfa/erfa/blob/master/src/moon98.c
* NAIF rotational and frame constants from pck00011.tpc (BODY3, BODY301)
  and moon_080317.tf (frame 31007), approximating the mean-Earth frame by IAU.
  https://naif.jpl.nasa.gov/pub/naif/generic_kernels/pck/pck00011.tpc
  https://naif.jpl.nasa.gov/pub/naif/generic_kernels/fk/satellites/moon_080317.tf
* IERS UTC offsets https://hpiers.obspm.fr/iers/bul/bulc/Leap_Second.dat
* ILRS station pages: replace CODE with the station code in STATIONS:
  https://ilrs.gsfc.nasa.gov/network/stations/active/CODE_station_info.html
* Murphy et al., Icarus 211, Table 4, using the same DE421 principal-axis
  locations as labs/concave/prepare_observations.py (metres converted to km).
  https://tmurphy.physics.ucsd.edu/papers/Icarus-211-1103.pdf
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import atan2, cos, degrees, dist, fsum, hypot, radians, sin, sqrt

C = 299792.458  # km/s
UTC = timezone.utc
_EPOCH = datetime(2000, 1, 1, 12, tzinfo=UTC)
_UTC_STEPS = tuple(datetime(y, m, 1, tzinfo=UTC) for y, m in (
    (1992, 7), (1993, 7), (1994, 7), (1996, 1), (1997, 7), (1999, 1),
    (2006, 1), (2009, 1), (2012, 7), (2015, 7), (2017, 1),
))

# Geodetic latitude, east longitude (degrees), approximate height (metres).
STATIONS = {
    'APOL': (32.780361, -105.820417, 2788.0),
    'GRSM': (43.7546, 6.9216, 1323.1),
    'MATM': (40.6486, 16.7046, 536.9),
    'WETL': (49.1444, 12.8780, 665.0),
}

# Codes 0–4 are Apollo 11, Lunokhod 1, Apollo 14, Apollo 15, Lunokhod 2.
_PA_KM = (
    (1591.967923, 690.698118, 21.003312),
    (1114.292387, -781.299330, 1076.058310),
    (1652.689795, -520.999212, -109.731020),
    (1554.679329, 98.094120, 765.004914),
    (1339.364890, 801.870780, 756.358447),
)

# Integer coefficients (D, M, M', F, sine longitude [µdeg], cosine range [m]).
_LR = (
    (0,  0,  1,  0,  6288774, -20905355),
    (2,  0, -1,  0,  1274027,  -3699111),
    (2,  0,  0,  0,   658314,  -2955968),
    (0,  0,  2,  0,   213618,   -569925),
    (0,  1,  0,  0,  -185116,     48888),
    (0,  0,  0,  2,  -114332,     -3149),
    (2,  0, -2,  0,    58793,    246158),
    (2, -1, -1,  0,    57066,   -152138),
    (2,  0,  1,  0,    53322,   -170733),
    (2, -1,  0,  0,    45758,   -204586),
    (0,  1, -1,  0,   -40923,   -129620),
    (1,  0,  0,  0,   -34720,    108743),
    (0,  1,  1,  0,   -30383,    104755),
    (2,  0,  0, -2,    15327,     10321),
    (0,  0,  1,  2,   -12528,         0),
    (0,  0,  1, -2,    10980,     79661),
    (4,  0, -1,  0,    10675,    -34782),
    (0,  0,  3,  0,    10034,    -23210),
    (4,  0, -2,  0,     8548,    -21636),
    (2,  1, -1,  0,    -7888,     24208),
    (2,  1,  0,  0,    -6766,     30824),
    (1,  0, -1,  0,    -5163,     -8379),
    (1,  1,  0,  0,     4987,    -16675),
    (2, -1,  1,  0,     4036,    -12831),
    (2,  0,  2,  0,     3994,    -10445),
    (4,  0,  0,  0,     3861,    -11650),
    (2,  0, -3,  0,     3665,     14403),
    (0,  1, -2,  0,    -2689,     -7003),
    (2,  0, -1,  2,    -2602,         0),
    (2, -1, -2,  0,     2390,     10056),
    (1,  0,  1,  0,    -2348,      6322),
    (2, -2,  0,  0,     2236,     -9884),
    (0,  1,  2,  0,    -2120,      5751),
    (0,  2,  0,  0,    -2069,         0),
    (2, -2, -1,  0,     2048,     -4950),
    (2,  0,  1, -2,    -1773,      4130),
    (2,  0,  0,  2,    -1595,         0),
    (4, -1, -1,  0,     1215,     -3958),
    (0,  0,  2,  2,    -1110,         0),
    (3,  0, -1,  0,     -892,      3258),
    (2,  1,  1,  0,     -810,      2616),
    (4, -1, -2,  0,      759,     -1897),
    (0,  2, -1,  0,     -713,     -2117),
    (2,  2, -1,  0,     -700,      2354),
    (2,  1, -2,  0,      691,         0),
    (2, -1,  0, -2,      596,         0),
    (4,  0,  1,  0,      549,     -1423),
    (0,  0,  4,  0,      537,     -1117),
    (4, -1,  0,  0,      520,     -1571),
    (1,  0, -2,  0,     -487,     -1739),
    (2,  1,  0, -2,     -399,         0),
    (0,  0,  2, -2,     -381,     -4421),
    (1,  1,  1,  0,      351,         0),
    (3,  0, -2,  0,     -340,         0),
    (4,  0, -3,  0,      330,         0),
    (2, -1,  2,  0,      327,         0),
    (0,  2,  1,  0,     -323,      1165),
    (1,  1, -1,  0,      299,         0),
    (2,  0,  3,  0,      294,         0),
    (2,  0, -1, -2,        0,      8752),
)
# (D, M, M', F, sine latitude [µdeg]).
_B = (
    (0,  0,  0,  1,  5128122),
    (0,  0,  1,  1,   280602),
    (0,  0,  1, -1,   277693),
    (2,  0,  0, -1,   173237),
    (2,  0, -1,  1,    55413),
    (2,  0, -1, -1,    46271),
    (2,  0,  0,  1,    32573),
    (0,  0,  2,  1,    17198),
    (2,  0,  1, -1,     9266),
    (0,  0,  2, -1,     8822),
    (2, -1,  0, -1,     8216),
    (2,  0, -2, -1,     4324),
    (2,  0,  1,  1,     4200),
    (2,  1,  0, -1,    -3359),
    (2, -1, -1,  1,     2463),
    (2, -1,  0,  1,     2211),
    (2, -1, -1, -1,     2065),
    (0,  1, -1, -1,    -1870),
    (4,  0, -1, -1,     1828),
    (0,  1,  0,  1,    -1794),
    (0,  0,  0,  3,    -1749),
    (0,  1, -1,  1,    -1565),
    (1,  0,  0,  1,    -1491),
    (0,  1,  1,  1,    -1475),
    (0,  1,  1, -1,    -1410),
    (0,  1,  0, -1,    -1344),
    (1,  0,  0, -1,    -1335),
    (0,  0,  3,  1,     1107),
    (4,  0,  0, -1,     1021),
    (4,  0, -1,  1,      833),
    (0,  0,  1, -3,      777),
    (4,  0, -2,  1,      671),
    (2,  0,  0, -3,      607),
    (2,  0,  2, -1,      596),
    (2, -1,  1, -1,      491),
    (2,  0, -2,  1,     -451),
    (0,  0,  3, -1,      439),
    (2,  0,  2,  1,      422),
    (2,  0, -3, -1,      421),
    (2,  1, -1,  1,     -366),
    (2,  1,  0,  1,     -351),
    (4,  0,  0,  1,      331),
    (2, -1,  1,  1,      315),
    (2, -2,  0, -1,      302),
    (0,  0,  1,  3,     -283),
    (2,  1,  1, -1,     -229),
    (1,  1,  0, -1,      223),
    (1,  1,  0,  1,      223),
    (0,  1, -2, -1,     -220),
    (2,  1, -1, -1,     -220),
    (1,  0,  1,  1,     -185),
    (2, -1, -2, -1,      181),
    (0,  1,  2,  1,     -177),
    (4,  0, -2, -1,      176),
    (4, -1, -1, -1,      166),
    (1,  0,  1, -1,     -164),
    (4,  0,  1, -1,      132),
    (1,  0, -1, -1,     -119),
    (4, -1,  0, -1,      115),
    (2, -2,  0,  1,      107),
)

Vector = tuple[float, float, float]


@dataclass(frozen=True)
class Moon:
    """Geometric coordinates of lunar centre relative to Earth's centre."""
    distance_km: float
    ra_deg: float
    dec_deg: float
    lon_deg: float
    lat_deg: float
    xyz_km: Vector


@dataclass(frozen=True)
class Prediction:
    """Transmit station, reflector at bounce, receive station in date axes.

    RA, Dec and geocentric distance describe the lunar centre at bounce.
    Azimuth (N through E) and altitude describe the outgoing line of sight.
    """
    out_s: float
    back_s: float
    geocentric_km: float
    altitude_deg: float
    azimuth_deg: float
    ra_deg: float
    dec_deg: float
    center_altitude_deg: float
    center_azimuth_deg: float
    tx_km: Vector
    target_km: Vector
    rx_km: Vector

    @property
    def round_trip_s(self) -> float:
        return self.out_s + self.back_s

    @property
    def range_km(self) -> float:
        return self.round_trip_s * C / 2


def _times(dt):
    """Continuous days since J2000 on UTC-like and TT scales respectively."""
    if dt.utcoffset() is None:
        raise ValueError('Timezone-aware datetime required')
    utc = dt.astimezone(UTC)
    if not 1992 <= utc.year <= 2026:
        raise ValueError('Pinned leap-second table supports 1992–2026 only')
    days = (utc - _EPOCH).total_seconds() / 86400
    tai_utc = 26 + sum(utc >= step for step in _UTC_STEPS)
    return days, days + (tai_utc + 32.184) / 86400


def _x(v, theta):
    x, y, z = v
    c, s = cos(theta), sin(theta)
    return x, c*y - s*z, s*y + c*z


def _y(v, theta):
    x, y, z = v
    c, s = cos(theta), sin(theta)
    return c*x + s*z, y, c*z - s*x


def _z(v, theta):
    x, y, z = v
    c, s = cos(theta), sin(theta)
    return c*x - s*y, s*x + c*y, z


def _centre(tt):
    t = tt / 36525
    def angle(a, b, c=0, e=0, f=0):
        return radians((a + t*(b + t*(c + t*(e + t*f)))) % 360)

    L = angle(218.31665436, 481267.88123421, -.0015786, 1/538841, -1/65194000)
    D = angle(297.8501921, 445267.1114034, -.0018819, 1/545868, 1/113065000)
    M = angle(357.5291092, 35999.0502909, -.0001536, 1/24490000)
    P = angle(134.9633964, 477198.8675055, .0087414, 1/69699, -1/14712000)
    F = angle(93.2720950, 483202.0175233, -.0036539, 1/3526000, 1/863310000)
    venus = angle(119.75, 131.849)
    jupiter = angle(53.09, 479264.290)
    extra = angle(313.45, 481266.484)
    e = 1 - t*(.002516 + .0000074*t)
    factors = 1., e, e*e

    lon = 3958*sin(venus) + 1962*sin(L-F) + 318*sin(jupiter)
    lat = (-2235*sin(L) + 382*sin(extra) + 175*(sin(venus-F)+sin(venus+F))
           + 127*sin(L-P) - 115*sin(L+P))
    dr = 0.
    for i, j, k, l, u, v in _LR:
        phase = i*D + j*M + k*P + l*F
        scale = factors[abs(j)]
        lon += u * scale * sin(phase)
        dr += v * scale * cos(phase)
    for i, j, k, l, u in _B:
        lat += u * factors[abs(j)] * sin(i*D + j*M + k*P + l*F)

    lam, beta = L + radians(lon/1e6), radians(lat/1e6)
    r = 385000.56 + dr/1000
    eps = angle(84381.448/3600, -46.815/3600, -.00059/3600, .001813/3600)
    xy = r*cos(beta)
    x, y, z = _x((xy*cos(lam), xy*sin(lam), r*sin(beta)), eps)
    return Moon(r, degrees(atan2(y, x)) % 360, degrees(atan2(z, hypot(x,y))),
                degrees(lam) % 360, degrees(beta), (x, y, z))


def moon(utc: datetime) -> Moon:
    """Geometric geocentric state at the supplied instant (no light time)."""
    return _centre(_times(utc)[1])


def _precess(v, t, inverse=False):
    """Mean equator and equinox of J2000 to date, or inverse, IAU 1976."""
    unit = radians(t/3600)
    zeta = unit*(2306.2181 + t*(.30188 + .017998*t))
    z = unit*(2306.2181 + t*(1.09468 + .018203*t))
    theta = unit*(2004.3109 - t*(.42665 + .041833*t))
    if inverse:
        return _z(_y(_z(v, -z), theta), -zeta)
    return _z(_y(_z(v, zeta), -theta), z)


def _mean_earth(v):
    """Rotate a principal-axis offset into the DE421 mean-Earth system."""
    arcsec = radians(1/3600)
    return _x(_y(_z(v, 67.92*arcsec), 78.56*arcsec), .30*arcsec)


_ME_KM = tuple(_mean_earth(v) for v in _PA_KM)

# IAU lunar orientation parameters. Columns are phase, rate, amplitudes
# in pole RA, pole Dec and prime-meridian longitude. Degrees and days.
_ORIENTATION = (
    (125.045, -.0529921, -3.8787, 1.5419, 3.5610),
    (250.089, -.1059842, -.1204, .0239, .1208),
    (260.008, 13.0120009, .0700, -.0278, -.0642),
    (176.625, 13.3407154, -.0172, .0068, .0158),
    (357.529, .9856003, 0, 0, .0252),
    (311.589, 26.4057084, .0072, -.0029, -.0066),
    (134.963, 13.0649930, 0, .0009, -.0047),
    (276.617, .3287146, 0, 0, -.0046),
    (34.226, 1.7484877, 0, 0, .0028),
    (15.134, -.1589763, -.0052, .0008, .0052),
    (119.743, .0036096, 0, 0, .0040),
    (239.961, .1643573, 0, 0, .0019),
    (25.053, 12.9590088, .0043, -.0009, -.0044),
)


def _orientation(tt):
    """Mean-Earth frame orientation relative to J2000 axes."""
    t = tt/36525
    alpha = 269.9949 + .0031*t
    delta = 66.5392 + .0130*t
    W = 38.3213 + tt*(13.17635815 - 1.4e-12*tt)
    for phase, rate, a, b, w in _ORIENTATION:
        arg = radians(phase + rate*tt)
        alpha += a*sin(arg)
        delta += b*cos(arg)
        W += w*sin(arg)
    return radians(W), radians(90-delta), radians(90+alpha)


def _offset(tt, reflector):
    """Lunar rotation and approximate libration, then precession to date."""
    w, tilt, node = _orientation(tt)
    v = _z(_x(_z(_ME_KM[reflector], w), tilt), node)
    t = tt/36525
    return _precess(v, t)


def _station(days, lat, lon, height):
    """WGS84 angles in radians, height in m. GMST uses UTC in place of UT1."""
    t = days / 36525
    gmst = 280.46061837 + 360.98564736629*days + t*t*(.000387933-t/38710000)
    sidereal = radians(gmst % 360) + lon
    e2 = 1 - (1-1/298.257223563)**2
    n = 6378.137 / sqrt(1-e2*sin(lat)**2)
    p = (n+height/1000)*cos(lat)
    z = (n*(1-e2)+height/1000)*sin(lat)
    return (p*cos(sidereal), p*sin(sidereal), z), sidereal


def _horizontal(target, origin, lat, sidereal):
    vec = tuple(x-y for x, y in zip(target, origin))
    radial, east, z = _z(vec, -sidereal)
    north = z*cos(lat)-radial*sin(lat)
    up = radial*cos(lat)+z*sin(lat)
    return degrees(atan2(up, hypot(north, east))), degrees(atan2(east, north)) % 360


def predict(utc: datetime, reflector: int=3, station: str='APOL') -> Prediction:
    """Predict an LLR event at the UTC launch epoch, without reading observations."""
    if station not in STATIONS:
        raise ValueError(f'Unsupported station {station!r}')
    if type(reflector) is not int or not 0 <= reflector < len(_ME_KM):
        raise ValueError('Reflector code must be a JPL integer between 0 and 4')
    days, tt = _times(utc)
    phi, lam, height = STATIONS[station]
    lat, lon = radians(phi), radians(lam)
    tx, sidereal = _station(days, lat, lon, height)
    out = 1.28
    for _ in range(4):
        bounce = tt + out/86400
        centre = _centre(bounce)
        target = tuple(a+b for a, b in zip(centre.xyz_km, _offset(bounce, reflector)))
        out = dist(tx, target) / C
    back = out
    for _ in range(4):
        rx, _ = _station(days+(out+back)/86400, lat, lon, height)
        back = dist(rx, target) / C
    alt, az = _horizontal(target, tx, lat, sidereal)
    c_alt, c_az = _horizontal(centre.xyz_km, tx, lat, sidereal)
    return Prediction(out, back, centre.distance_km, alt, az, centre.ra_deg, centre.dec_deg,
                      c_alt, c_az, tx, target, rx)


@dataclass(frozen=True)
class Apparent:
    """One-way, Earth-centred reception geometry for a sky table."""
    distance_km: float
    ra_deg: float
    dec_deg: float
    earth_lon_deg: float
    earth_lat_deg: float


def _earth_velocity(t):
    """Two-body heliocentric velocity in equatorial date axes, km/s.

    Sun-to-Earth longitude and eccentricity from Meeus chapter 25. Ignore
    solar barycentric motion and Earth-Moon barycentre wobble over ~1.3 s.
    """
    eps = radians((84381.448+t*(-46.815+t*(-.00059+t*.001813)))/3600)
    mean = radians(280.46646 + t*(36000.76983+.0003032*t) + 180)
    m = radians(357.5291092 + t*(35999.0502909-.0001536*t))
    e = .016708634-t*(.000042037+.0000001267*t)
    lon = mean + radians((1.914602-.004817*t)*sin(m)+.019993*sin(2*m)+.000289*sin(3*m))
    k = 29.78469 / sqrt(1-e*e)
    return _x((-k*(sin(lon)+e*sin(mean-m)), k*(cos(lon)+e*cos(mean-m)), 0.), eps)


def apparent(utc: datetime) -> Apparent:
    """Approximate apparent J2000 direction, distance and optical libration.

    For comparison with NASA SVS 4768 only. This is an explicit modelling
    choice akin to SPICE LT+S, not a claim about their internal pipeline.
    Compute a retarded Sun-frame target relative to the Earth at reception,
    then apply first-order stellar aberration to the direction only. Its
    length is not the simultaneous geocentric distance or the LLR observable.
    https://svs.gsfc.nasa.gov/4768/
    https://naif.jpl.nasa.gov/pub/naif/toolkit_docs/C/cspice/spkezr_c.html
    """
    _, tt = _times(utc)
    t = tt / 36525
    velocity = _earth_velocity(t)
    light_s = 1.28
    for _ in range(3):
        emit = tt - light_s/86400
        centre = _centre(emit)
        ray = tuple(x-light_s*v for x, v in zip(centre.xyz_km, velocity))
        distance = hypot(*ray)
        light_s = distance/C
    unit = tuple(x/distance for x in ray)
    along = fsum(x*v for x, v in zip(unit, velocity))
    apparent_unit = tuple(x + (v-along*x)/C for x, v in zip(unit, velocity))
    x, y, z = _precess(apparent_unit, t, inverse=True)
    w, tilt, node = _orientation(emit)
    a, b, c = _z(_x(_z((-x, -y, -z), -node), -tilt), -w)
    return Apparent(distance, degrees(atan2(y, x))%360, degrees(atan2(z, hypot(x,y))),
                    degrees(atan2(b, a)), degrees(atan2(c, hypot(a,b))))
