"""Lunar light paths in KEUM, in kilometres and seconds.

Two different questions are deliberately separate.

* legacy_bounds tests literal propagation in the original cavity and a
  conditional extension of the old solar map (labs/concave/limits_caps.py).
* The new map is a change of spatial coordinates at unchanged time. Its
  pullback metric reproduces the input Euclidean geometry by construction.
  It is neither evidence for a new medium nor a fitted time delay. Coordinates
  of emission, reflection and reception must use ONE common nonrotating frame
  and ONE origin. Propagating the bodies to those events belongs upstream.

Let rho be the external radius, r the displayed radius in km. Keep directions.
For rho >= R choose r = R - L log(1+(rho-R)/L) with a single L fixed by the
solar anchor, independently of all lunar measurements. The radial derivative
is -1 at the surface. Continue linearly at rho < R for coordinate arithmetic
(e.g. a receiver in the launch-origin frame with a moving Earth). This C1
extension does not make the Earth transparent. The map excludes the origin
and radii >= R + L expm1(R/L) where the display radius would be nonpositive.
Only finite rays inside this domain are covered; it is not a map of infinity.

For inverse radius F(r) the spatial line element is
    d ell^2 = F'(r)^2 dr^2 + F(r)^2 d Omega^2 .
Only the Euclidean vacuum part of light time is transformed. An atmospheric
or relativistic correction is neither included nor multiplied by a scale.
"""
from __future__ import annotations

from math import asinh, cosh, dist, exp, expm1, fsum, hypot, isfinite, log1p
from math import radians, sin, sinh
from typing import Iterable

R = 6371.0
AU = 149597870.7
C = 299792.458
SUN = 23 * R / 29
OLD_ORBIT = 20 * R / 29
OLD_RADIUS = 34.297024570928514  # labs.concave.lunar_check.calculate()['radiusKm']
OLD_OBSERVER = R - .002
Vec = tuple[float, float, float]


def _solar_scale() -> float:
    # L*log1p((AU-R)/L) increases from 0 to AU-R. No lunar calibration.
    lo, hi = 0.0, R
    for _ in range(64):
        mid = (lo + hi) / 2
        if mid * log1p((AU - R) / mid) < 6 * R / 29:
            lo = mid
        else:
            hi = mid
    return hi


L = _solar_scale()
MAX_RHO = R + L * expm1(R / L)


def arc_factor(bend_deg: float) -> float:
    """Circular arc length / chord, using KEUM's tangent-to-chord bend."""
    if not 0 <= bend_deg <= 60:
        raise ValueError("KEUM arc bend must lie in [0, 60] degrees")
    angle = radians(bend_deg)
    return angle / sin(angle) if angle else 1.0


def legacy_bounds() -> dict:
    """Two-way bounds independent of lunar phase and orbital orientation.

    The first four bounds are upper limits at speed c. The two lower limits
    additionally assume that the old solar optical distance divided by c
    determines group travel time all the way to the old lunar layer.
    """
    s = OLD_OBSERVER
    h = s - SUN
    k = (AU - s - h) / (h * h)
    x = s - (OLD_ORBIT + OLD_RADIUS)  # shallowest possible reflector
    direct = 2 * (R + OLD_ORBIT + OLD_RADIUS) / C
    return dict(direct_s=direct, arc33_s=direct * arc_factor(33.071),
                arc60_s=direct * arc_factor(60), any_direct_s=4 * R / C,
                fixed_radius_span_km=2 * (R + OLD_RADIUS),
                monotone_min_s=2 * (AU - s) / C,
                quadratic_min_s=2 * (x + k * x * x) / C)


def scene_radius(rho_km: float) -> float:
    """Map geocentric radius, never station range, into displayed kilometres."""
    if not 0 < rho_km < MAX_RHO:
        raise ValueError("external radius outside the nonsingular map")
    r = 2 * R - rho_km if rho_km < R else R - L * log1p((rho_km - R) / L)
    if not 0 < r < 2 * R:
        raise ValueError("radius too close to a coordinate singularity")
    return r


def virtual_radius(r_scene_km: float) -> float:
    """Inverse map. The scene centre and the image of Earth's centre are excluded."""
    if not 0 < r_scene_km < 2 * R:
        raise ValueError("display radius outside the nonsingular map")
    x = R - r_scene_km
    rho = R + L * expm1(x / L) if x >= 0 else R + x
    if not 0 < rho < MAX_RHO:
        raise ValueError("radius too close to a coordinate singularity")
    return rho


def metric(r_scene_km: float) -> tuple[float, float]:
    """Positive length factors for radial and orthogonal tangential increments."""
    rho = virtual_radius(r_scene_km)
    return exp(max(0., R - r_scene_km) / L), rho / r_scene_km


def _xyz(point: Iterable[float]) -> Vec:
    x, y, z = map(float, point)
    if not all(map(isfinite, (x, y, z))):
        raise ValueError("expected finite Cartesian coordinates")
    return x, y, z


def _rescale(p: Vec, factor: float) -> Vec:
    return p[0] * factor, p[1] * factor, p[2] * factor


def map_point(xyz_km: Iterable[float]) -> Vec:
    p = _xyz(xyz_km)
    rho = hypot(*p)
    return _rescale(p, scene_radius(rho) / rho)


def unmap_point(xyz_scene: Iterable[float]) -> Vec:
    p = _xyz(xyz_scene)
    r = hypot(*p)
    return _rescale(p, virtual_radius(r) / r)


def jacobian(xyz_scene: Iterable[float]) -> tuple[Vec, ...]:
    """Jacobian J of the inverse map. The metric in Cartesian axes is J.T @ J.

    The radial eigenvalue is NEGATIVE. Using positive metric factors to
    transport a direction vector instead of a length would reverse the ray.
    """
    p = _xyz(xyz_scene)
    r = hypot(*p)
    a, b = metric(r)
    u = _rescale(p, 1 / r)
    return tuple(tuple((b if i == j else 0.) - (a + b) * u[i] * u[j]
                       for j in range(3)) for i in range(3))


def _segment(p: Vec, q: Vec, earth_km: float | None) -> tuple[float, float, float]:
    """Length, signed start abscissa and impact parameter of a finite segment."""
    if earth_km is not None and not 0 < earth_km < MAX_RHO:
        raise ValueError("expected a positive, finite spherical mask radius")
    length = dist(p, q)
    if length:
        dx, dy, dz = ((y - x) / length for x, y in zip(p, q))
        x, y, z = p
        s0 = fsum((x * dx, y * dy, z * dz))
        b = hypot(y * dz - z * dy, z * dx - x * dz, x * dy - y * dx)
        closest = min(hypot(*p), hypot(*q)) if s0 >= 0 or s0 + length <= 0 else b
    else:
        s0, b = 0.0, hypot(*p)
        closest = b
    if closest <= 1e-9:
        raise ValueError("ray crosses the singular external centre")
    if earth_km is not None and closest < earth_km - 1e-8:
        raise ValueError("finite ray blocked by spherical Earth")
    return length, s0, b


# Nodes and weights of Gauss-Legendre order 8 on [-1,1], positive half.
_GL8 = ((.1834346424956498, .3626837833783620),
        (.5255324099163290, .3137066458778873),
        (.7966664774136267, .2223810344533745),
        (.9602898564975363, .1012285362903763))


def _integrate(length: float, s0: float, b: float) -> float:
    """Numerical integral along the *mapped* external straight segment.

    With signed abscissa s=R sinh(u) measured from closest approach,
    rho^2=b^2+s^2. Compute the displayed radial and angular derivatives by
    differentiating the forward map, and apply the inverse-metric factors
    independently. The u parameter resolves the long end of a solar ray.
    """
    u0, u1 = asinh(s0 / R), asinh((s0 + length) / R)
    if u0 == u1:
        # Tiny increments whose endpoint abscissae coincide in floating point.
        return length

    def speed(u: float) -> float:
        s, ds = R * sinh(u), R * cosh(u)
        rho = hypot(b, s)
        r = scene_radius(rho)
        dr = -s * ds / rho
        if rho >= R:
            dr *= L / (L + (rho - R))
        dtheta = b * ds / (rho * rho)
        radial, transverse = metric(r)
        return hypot(radial * dr, transverse * r * dtheta)

    n = 1 + int((u1 - u0) / 1.5)
    half = (u1 - u0) / (2 * n)
    return half * fsum(w * speed(u0 + half * (2 * i + 1 + sign * node))
                       for i in range(n) for node, w in _GL8 for sign in (-1, 1))


def leg_time(p_scene: Iterable[float], q_scene: Iterable[float],
             quadrature: bool = False, *, earth_km: float | None = R) -> float:
    """Vacuum seconds between two displayed events on the mapped ray.

    A straight line drawn between the two displayed positions is generally
    NOT the mapped ray. The default tests occultation by a fixed sphere.
    Pass None only for a coordinate check without an Earth visibility test.
    """
    p, q = unmap_point(p_scene), unmap_point(q_scene)
    length, s0, b = _segment(p, q, earth_km)
    if quadrature and length:
        length = _integrate(length, s0, b)
    return length / C


def mapped_legs(tx_km: Iterable[float], target_km: Iterable[float],
                rx_km: Iterable[float], *, quadrature: bool = False,
                earth_km: float | None = None) -> tuple[float, float]:
    """Map three physical events and recover geometric outgoing/return seconds.

    Default is a coordinate identity check only. In barycentric axes translated
    by the launch Earth position the Earth moves, so a fixed sphere here would
    not represent occultation. A non-None mask assumes a fixed spherical Earth.
    """
    a, b, d = map(map_point, (tx_km, target_km, rx_km))
    return (leg_time(a, b, quadrature, earth_km=earth_km),
            leg_time(b, d, quadrature, earth_km=earth_km))


def audit(geocentric_km: Iterable[float]) -> dict:
    """Validate a sequence of external centre radii, plus synthetic test rays."""
    radii = [float(rho) for rho in geocentric_km]
    if not radii or not all(R < rho < AU for rho in radii):
        raise ValueError("expected finite geocentric lunar radii between Earth and Sun")
    mapped = [scene_radius(rho) for rho in radii]
    lo, hi = min(mapped), max(mapped)
    errors = [abs(virtual_radius(r) - rho) for r, rho in zip(mapped, radii)]
    # Artificial radial, grazing, oblique and solar rays. No observation is
    # turned into a geocentric range, and no fit is made to laser times.
    origin = (R, 0., 0.)
    targets = [(min(radii), 0., 0.), (R, max(radii), 0.),
               (R + .8 * max(radii), 0., .6 * max(radii)), (AU, 0., 0.)]
    checks = [abs(leg_time(map_point(origin), map_point(q), True) * C - dist(origin, q))
              for q in targets]
    return dict(bounds=legacy_bounds(), scale_km=L, earth_km=R, sun_km=SUN, au_km=AU,
                earth_units=29, crystal_units=26, sun_units=23, count=len(radii),
                geocentric_km=[min(radii), max(radii)], moon_scene_km=[lo, hi],
                moon_units=[lo * 29 / R, hi * 29 / R],
                between_sun_and_crystal=SUN < lo <= hi < 26 * R / 29,
                max_inverse_error_m=1000 * max(errors),
                synthetic_quadrature_rays=len(checks), max_quadrature_error_m=1000 * max(checks),
                jacobian_midpoint=list(metric((lo + hi) / 2)))
