"""Conservative column transport, moist adjustment and advected cloud water.

All geometry is in metres, time in seconds, number density in m^-3, pressure
in Pa and water mixing ratios in kg water per kg dry air. These are resolved
process models, not a global weather forecast. The background dry atmosphere,
eddy diffusivity, wind and cloud droplet size remain explicit inputs.

Sources and scope:
* Hydrostatic ideal gas: US Standard Atmosphere 1976, NASA-TM-X-74335,
  https://ntrs.nasa.gov/citations/19770009539 . The routine integrates the
  supplied piecewise-isothermal profile; it does not reproduce the whole USSA.
* Saturation vapour pressure: Murphy & Koop (2005), Eqs. 7 and 10,
  https://doi.org/10.1256/qj.04.94 . Liquid 123--332 K; ice 110--273.16 K.
* Conservative upwind advection is the first-order finite-volume method;
  https://www.clawpack.org/gallery/_static/apps/fvmbook/chap6/wavepacket/README.html
  is an independently maintained reference example, not a code dependency.

No ice nucleation, collision/coalescence, precipitation or prognostic momentum
equation is implied by saturation adjustment or passive cloud advection.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping

import numpy as np
from scipy.linalg import solve_banded
from scipy.optimize import brentq

BOLTZMANN = 1.380649e-23
MOLAR_GAS_CONSTANT = 8.31446261815324
DRY_AIR_MOLAR_MASS = 0.0289644
WATER_MOLAR_MASS = 0.01801528
WATER_DRY_MASS_RATIO = WATER_MOLAR_MASS / DRY_AIR_MOLAR_MASS


def _finite(value, name, *, positive=False, nonnegative=False):
    value = np.asarray(value, dtype=float)
    if not np.all(np.isfinite(value)):
        raise ValueError(f"{name} must be finite")
    if positive and np.any(value <= 0):
        raise ValueError(f"{name} must be positive")
    if nonnegative and np.any(value < 0):
        raise ValueError(f"{name} must be nonnegative")
    return value


def _grid(z_edges_m):
    z = _finite(z_edges_m, "z_edges_m")
    if z.ndim != 1 or len(z) < 2 or np.any(np.diff(z) <= 0):
        raise ValueError("z_edges_m must be a strictly increasing one-dimensional grid")
    return z, (z[:-1] + z[1:]) / 2, np.diff(z)


def _layers(value, count, name, **kwargs):
    result = _finite(value, name, **kwargs)
    try:
        return np.broadcast_to(result, (count,)).copy()
    except ValueError as exc:
        raise ValueError(f"{name} must be scalar or have {count} layer entries") from exc


def hydrostatic_column(z_edges_m, temperature_K, *, surface_pressure_Pa=101325.0,
                       molar_mass_kg_mol=DRY_AIR_MOLAR_MASS,
                       gravity_m_s2=None, geometry="exterior", radius_m=6371000.0,
                       surface_gravity_m_s2=9.80665):
    """Integrate dp/dz=-rho*g for a supplied piecewise-isothermal column.

    With gravity_m_s2=None, exterior gravity varies as g0[R/(R+z)]^2 and its
    integral is exact inside every layer. A supplied positive scalar/array is
    interpreted as a constant effective acceleration within each layer.
    A symmetric empty spherical shell supplies no wall-directed gravity;
    requesting its confined atmosphere without an imposed positive force fails.
    """
    z, centres, dz = _grid(z_edges_m)
    if geometry not in {"exterior", "concave", "inversion"}:
        raise ValueError("geometry must be exterior, concave or inversion")
    count = len(centres)
    temp = _layers(temperature_K, count, "temperature_K", positive=True)
    molar_mass = _layers(molar_mass_kg_mol, count, "molar_mass_kg_mol", positive=True)
    pressure0 = float(_finite(surface_pressure_Pa, "surface_pressure_Pa", positive=True))
    radius = float(_finite(radius_m, "radius_m", positive=True))
    g0 = float(_finite(surface_gravity_m_s2, "surface_gravity_m_s2", positive=True))
    if np.any(radius + z <= 0):
        raise ValueError("The height grid crosses the centre of the gravity field")
    if gravity_m_s2 is None:
        if geometry == "concave":
            raise ValueError("A symmetric empty shell has zero interior gravity; a wall-confined hydrostatic column requires an explicitly supplied positive acceleration")
        grav = g0 * (radius / (radius + centres)) ** 2
        full_integral = g0 * radius ** 2 * (1 / (radius + z[:-1]) - 1 / (radius + z[1:]))
        half_integral = g0 * radius ** 2 * (1 / (radius + z[:-1]) - 1 / (radius + centres))
        support = "Exterior inverse-square gravity; inversion uses the same physical height"
    else:
        grav = _layers(gravity_m_s2, count, "gravity_m_s2", positive=True)
        full_integral = grav * dz
        half_integral = grav * dz / 2
        support = "Explicit imposed acceleration, constant within each layer; not derived from shell self-gravity"
    exponent = molar_mass / (MOLAR_GAS_CONSTANT * temp)
    log_edges = np.r_[np.log(pressure0), np.log(pressure0) - np.cumsum(exponent * full_integral)]
    pressure_edges = np.exp(log_edges)
    pressure = np.exp(log_edges[:-1] - exponent * half_integral)
    if np.any(pressure <= 0):
        raise ValueError("The hydrostatic pressure underflows on the requested column")
    number = pressure / (BOLTZMANN * temp)
    density = pressure * molar_mass / (MOLAR_GAS_CONSTANT * temp)
    return {"z_edges_m": z, "z_centres_m": centres, "temperature_K": temp,
            "pressure_Pa": pressure, "pressure_edges_Pa": pressure_edges,
            "number_density_m3": number, "mass_density_kg_m3": density,
            "gravity_m_s2": grav, "scale_height_m": MOLAR_GAS_CONSTANT * temp / (molar_mass * grav),
            "support_assumption": support, "geometry": geometry,
            "source": "NASA-TM-X-74335; hydrostatic ideal-gas equations"}


def _boundary(specification):
    specification = {"kind": "closed"} if specification is None else dict(specification)
    if set(specification) - {"kind", "value"}:
        raise ValueError("A boundary accepts only kind and value")
    kind = specification.get("kind", "closed")
    if kind not in {"closed", "mixing_ratio", "flux"}:
        raise ValueError("Boundary kind must be closed, mixing_ratio or flux")
    value = float(_finite(specification.get("value", 0.0), "boundary value"))
    if kind == "mixing_ratio" and value < 0:
        raise ValueError("Boundary mixing ratio must be nonnegative")
    if kind == "closed" and value != 0:
        raise ValueError("A closed boundary cannot carry a prescribed flux")
    return kind, value


def diffuse_column(concentrations_m3, z_edges_m, number_density_m3,
                   diffusivity_m2_s, dt_s, *, boundary=None):
    """Implicit finite-volume diffusion of species mixing ratios.

    The face flux (positive upward) is -K*n_background*d(n_species/n_bg)/dz.
    Closed and nonnegative fixed-mixing-ratio boundaries form an M-matrix and
    preserve positivity for any timestep. A prescribed outward flux that would
    exhaust a cell raises instead of clipping concentrations and losing mass.
    boundary maps species names to bottom/top {kind, value}; flux values are
    m^-2 s^-1 and positive upward at BOTH boundaries.
    """
    if not isinstance(concentrations_m3, Mapping) or not concentrations_m3:
        raise ValueError("At least one named concentration is required")
    edges, centres, dz = _grid(z_edges_m)
    count = len(dz)
    background = _layers(number_density_m3, count, "number_density_m3", positive=True)
    k = _layers(diffusivity_m2_s, count + 1, "diffusivity_m2_s", nonnegative=True)
    dt = float(_finite(dt_s, "dt_s", nonnegative=True))
    conditions = {} if boundary is None else dict(boundary)
    if set(conditions) - set(concentrations_m3):
        raise ValueError("Boundary refers to a species absent from concentrations_m3")
    capacity = background * dz
    conductance = np.zeros(count + 1)
    if count > 1:
        # Harmonic interpolation remains positive across steep density contrasts.
        face_n = 2 * background[:-1] * background[1:] / (background[:-1] + background[1:])
        conductance[1:-1] = k[1:-1] * face_n / np.diff(centres)
    conductance[0] = k[0] * background[0] / (centres[0] - edges[0])
    conductance[-1] = k[-1] * background[-1] / (edges[-1] - centres[-1])
    updated, fluxes, budgets = {}, {}, {}
    for species, values in concentrations_m3.items():
        old = _layers(values, count, str(species), nonnegative=True)
        config = conditions.get(species, {})
        if not isinstance(config, Mapping) or set(config) - {"bottom", "top"}:
            raise ValueError("Each species boundary may contain only bottom and top")
        bottom, top = _boundary(config.get("bottom")), _boundary(config.get("top"))
        g = conductance.copy()
        if bottom[0] != "mixing_ratio":
            g[0] = 0
        if top[0] != "mixing_ratio":
            g[-1] = 0
        band = np.zeros((3, count))
        band[1] = 1 + dt * (g[:-1] + g[1:]) / capacity
        if count > 1:
            band[0, 1:] = -dt * g[1:-1] / capacity[1:]
            band[2, :-1] = -dt * g[1:-1] / capacity[:-1]
        rhs = old * dz
        if bottom[0] == "mixing_ratio":
            rhs[0] += dt * g[0] * bottom[1]
        elif bottom[0] == "flux":
            rhs[0] += dt * bottom[1]
        if top[0] == "mixing_ratio":
            rhs[-1] += dt * g[-1] * top[1]
        elif top[0] == "flux":
            rhs[-1] -= dt * top[1]
        columns = solve_banded((1, 1), band, rhs)
        if not np.all(np.isfinite(columns)) or np.any(columns < 0):
            raise ValueError("Transport step would produce a negative or nonfinite population; reduce the imposed outflow or timestep")
        new = columns / dz
        ratio = new / background
        flux = np.zeros(count + 1)
        if count > 1:
            flux[1:-1] = -g[1:-1] * np.diff(ratio)
        if bottom[0] == "mixing_ratio":
            flux[0] = g[0] * (bottom[1] - ratio[0])
        elif bottom[0] == "flux":
            flux[0] = bottom[1]
        if top[0] == "mixing_ratio":
            flux[-1] = g[-1] * (ratio[-1] - top[1])
        elif top[0] == "flux":
            flux[-1] = top[1]
        before, after = float(np.sum(old * dz)), float(np.sum(columns))
        supplied = dt * float(flux[0] - flux[-1])
        residual = after - before - supplied
        scale = max(abs(before), abs(after), abs(supplied), 1.0)
        if abs(residual) > 2e-9 * scale:
            raise RuntimeError("Finite-volume column budget failed numerical tolerance")
        updated[species], fluxes[species] = new, flux
        budgets[species] = {"before_m2": before, "after_m2": after,
                            "boundary_change_m2": supplied, "residual_m2": residual,
                            "relative_residual": residual / scale}
    return {"concentrations_m3": updated, "fluxes_m2_s": fluxes,
            "budgets": budgets, "dt_s": dt,
            "method": "Backward-Euler finite-volume mixing-ratio diffusion"}


def saturation_vapour_pressure(temperature_K, phase="liquid"):
    """Murphy--Koop saturation vapour pressure in Pa; no extrapolation."""
    t = _finite(temperature_K, "temperature_K", positive=True)
    if phase == "liquid":
        if np.any((t < 123) | (t > 332)):
            raise ValueError("Murphy--Koop liquid-water fit is restricted to 123--332 K")
        logp = (54.842763 - 6763.22 / t - 4.210 * np.log(t) + 0.000367 * t
                + np.tanh(0.0415 * (t - 218.8))
                * (53.878 - 1331.22 / t - 9.44523 * np.log(t) + 0.014025 * t))
    elif phase == "ice":
        if np.any((t < 110) | (t > 273.16)):
            raise ValueError("Murphy--Koop ice fit is restricted to 110--273.16 K")
        logp = 9.550426 - 5723.265 / t + 3.53068 * np.log(t) - 0.00728332 * t
    else:
        raise ValueError("phase must be liquid or ice")
    return np.exp(logp)


def saturation_adjustment(temperature_K, pressure_Pa, vapour_mixing_ratio,
                          liquid_mixing_ratio=0.0, *, conserve_enthalpy=True,
                          dry_heat_capacity_J_kg_K=1004.0,
                          vapour_heat_capacity_J_kg_K=1850.0,
                          liquid_heat_capacity_J_kg_K=4181.3,
                          latent_heat_at_273K_J_kg=2.5008e6):
    """Closed-water, fixed-pressure liquid saturation adjustment.

    Mixing ratios are kg/kg dry air. A scalar enthalpy root includes latent
    heating/cooling with explicit constant heat capacities. It assumes an
    available liquid phase/condensation nuclei and local thermodynamic
    equilibrium; it does not predict nucleation, precipitation or convection.
    """
    t, p, rv, rl = np.broadcast_arrays(
        _finite(temperature_K, "temperature_K", positive=True),
        _finite(pressure_Pa, "pressure_Pa", positive=True),
        _finite(vapour_mixing_ratio, "vapour_mixing_ratio", nonnegative=True),
        _finite(liquid_mixing_ratio, "liquid_mixing_ratio", nonnegative=True))
    saturation_vapour_pressure(t)
    cpd = float(_finite(dry_heat_capacity_J_kg_K, "dry heat capacity", positive=True))
    cpv = float(_finite(vapour_heat_capacity_J_kg_K, "vapour heat capacity", positive=True))
    cpl = float(_finite(liquid_heat_capacity_J_kg_K, "liquid heat capacity", positive=True))
    latent = float(_finite(latent_heat_at_273K_J_kg, "latent heat", positive=True))
    totals = rv + rl
    out_t, out_v = np.empty(t.shape), np.empty(t.shape)
    before_h, after_h = np.empty(t.shape), np.empty(t.shape)

    def enthalpy(temp, vapour, total):
        return (cpd + cpv * vapour + cpl * (total - vapour)) * (temp - 273.15) + latent * vapour

    for index in np.ndindex(t.shape):
        total, pressure = float(totals[index]), float(p[index])

        def vapour_at(temp):
            es = float(saturation_vapour_pressure(temp))
            saturated = np.inf if es >= pressure else WATER_DRY_MASS_RATIO * es / (pressure - es)
            return min(total, saturated)

        target = enthalpy(float(t[index]), float(rv[index]), total)
        temperature = float(t[index])
        if conserve_enthalpy and total:
            def residual(temp):
                return enthalpy(temp, vapour_at(temp), total) - target
            low, high = 123.0, 332.0
            if residual(low) > 0 or residual(high) < 0:
                raise ValueError("Moist equilibrium leaves the temperature range of the saturation model")
            temperature = brentq(residual, low, high, xtol=2e-11, rtol=2e-14)
        vapour = vapour_at(temperature)
        out_t[index], out_v[index] = temperature, vapour
        before_h[index], after_h[index] = target, enthalpy(temperature, vapour, total)
    liquid = totals - out_v
    es = saturation_vapour_pressure(out_t)
    partial_pressure = p * out_v / (WATER_DRY_MASS_RATIO + out_v)
    return {"temperature_K": out_t, "vapour_mixing_ratio": out_v,
            "liquid_mixing_ratio": liquid, "total_water_mixing_ratio": totals,
            "condensed_mixing_ratio": liquid - rl,
            "relative_humidity": partial_pressure / es,
            "water_residual_kg_kg": out_v + liquid - totals,
            "enthalpy_before_J_kg_dry": before_h, "enthalpy_after_J_kg_dry": after_h,
            "enthalpy_change_J_kg_dry": after_h - before_h,
            "enthalpy_conserved": bool(conserve_enthalpy),
            "scope": "Fixed-pressure liquid equilibrium; prescribed heat capacities and available condensation nuclei"}


def cloud_droplet_properties(liquid_water_content_kg_m3, radius_m,
                             *, water_density_kg_m3=1000.0):
    """Monodisperse droplet population; multiply area density by Mie Qext/Qsca."""
    water, radius = np.broadcast_arrays(
        _finite(liquid_water_content_kg_m3, "liquid water content", nonnegative=True),
        _finite(radius_m, "radius_m", positive=True))
    density = float(_finite(water_density_kg_m3, "water density", positive=True))
    numbers = water / ((4 / 3) * np.pi * radius ** 3 * density)
    return {"number_density_m3": numbers, "radius_m": radius,
            "geometric_cross_section_m2_m3": numbers * np.pi * radius ** 2,
            "volume_fraction": water / density,
            "liquid_water_content_kg_m3": water,
            "scope": "Monodisperse liquid spheres; optical efficiencies are supplied by the Mie solver"}


def advect_periodic(field, velocity_m_s, cell_size_m, dt_s, *, max_courant=0.8):
    """Positive, mass-conserving upwind transport in a periodic Cartesian box.

    A constant prescribed velocity is used. Direction splitting is first-order
    and diffuses small-scale structure numerically; refinement is required for
    convergence. This transports existing water, rather than inventing clouds.
    """
    initial = _finite(field, "field", nonnegative=True)
    if initial.ndim != 3 or min(initial.shape) < 1:
        raise ValueError("field must be a nonempty three-dimensional array")
    velocity = _layers(velocity_m_s, 3, "velocity_m_s")
    spacing = _layers(cell_size_m, 3, "cell_size_m", positive=True)
    dt = float(_finite(dt_s, "dt_s", nonnegative=True))
    limit = float(_finite(max_courant, "max_courant", positive=True))
    if limit > 1:
        raise ValueError("max_courant cannot exceed one for the upwind method")
    steps = max(1, int(np.ceil(np.max(np.abs(velocity) * dt / spacing) / limit)))
    if steps > 100000:
        raise ValueError("Requested advection step requires more than 100000 substeps")
    output = initial.copy()
    courant = np.abs(velocity) * dt / (spacing * steps)
    for _ in range(steps):
        for axis in range(3):
            if courant[axis]:
                shift = 1 if velocity[axis] > 0 else -1
                output = (1 - courant[axis]) * output + courant[axis] * np.roll(output, shift, axis=axis)
    volume = float(np.prod(spacing))
    before, after = float(np.sum(initial) * volume), float(np.sum(output) * volume)
    return {"field": output, "before_integral": before, "after_integral": after,
            "integral_residual": after - before, "substeps": steps,
            "courant_per_axis": courant, "boundary": "periodic on all three axes"}


@dataclass
class CloudField:
    """Liquid water on a Cartesian finite-volume grid; centres are sampled.

    Coordinates are x/east, y/north and z/up. Sampling is periodic horizontally
    and zero outside the vertical box. Advection uses the explicitly periodic
    numerical box; use zero vertical wind for an isolated cloud layer.
    """
    liquid_water_kg_m3: np.ndarray
    origin_m: np.ndarray
    cell_size_m: np.ndarray
    radius_m: float = 10e-6
    elapsed_s: float = 0.0

    def __post_init__(self):
        self.liquid_water_kg_m3 = _finite(self.liquid_water_kg_m3, "cloud water", nonnegative=True).copy()
        if self.liquid_water_kg_m3.ndim != 3 or min(self.liquid_water_kg_m3.shape) < 1:
            raise ValueError("Cloud field must be a nonempty 3D array")
        self.origin_m = _layers(self.origin_m, 3, "origin_m")
        self.cell_size_m = _layers(self.cell_size_m, 3, "cell_size_m", positive=True)
        self.radius_m = float(_finite(self.radius_m, "radius_m", positive=True))
        self.elapsed_s = float(_finite(self.elapsed_s, "elapsed_s", nonnegative=True))

    @property
    def total_water_kg(self):
        return float(np.sum(self.liquid_water_kg_m3) * np.prod(self.cell_size_m))

    @property
    def maximum_liquid_water_kg_m3(self):
        """An exact bound for the nonnegative trilinear sampling interpolant."""
        return float(np.max(self.liquid_water_kg_m3))

    @property
    def extent_m(self):
        return np.vstack((self.origin_m,
                          self.origin_m + np.asarray(self.liquid_water_kg_m3.shape) * self.cell_size_m))

    def sample(self, position_m):
        points = _finite(position_m, "position_m")
        if points.shape[-1:] != (3,):
            raise ValueError("position_m must end with three Cartesian coordinates")
        original_shape = points.shape[:-1]
        points = points.reshape(-1, 3)
        coordinate = (points - self.origin_m) / self.cell_size_m - 0.5
        lower = np.floor(coordinate).astype(int)
        fraction = coordinate - lower
        shape = self.liquid_water_kg_m3.shape
        value = np.zeros(len(points))
        for a in (0, 1):
            for b in (0, 1):
                for c in (0, 1):
                    weight = ((fraction[:, 0] if a else 1 - fraction[:, 0])
                              * (fraction[:, 1] if b else 1 - fraction[:, 1])
                              * (fraction[:, 2] if c else 1 - fraction[:, 2]))
                    value += weight * self.liquid_water_kg_m3[
                        (lower[:, 0] + a) % shape[0],
                        (lower[:, 1] + b) % shape[1],
                        np.clip(lower[:, 2] + c, 0, shape[2] - 1)]
        valid_z = ((points[:, 2] >= self.origin_m[2])
                   & (points[:, 2] <= self.origin_m[2] + shape[2] * self.cell_size_m[2]))
        return np.where(valid_z, value, 0.0).reshape(original_shape)

    def advect(self, velocity_m_s, dt_s):
        result = advect_periodic(self.liquid_water_kg_m3, velocity_m_s, self.cell_size_m, dt_s)
        self.liquid_water_kg_m3 = result["field"]
        self.elapsed_s += float(dt_s)
        return {key: value for key, value in result.items() if key != "field"}


def make_cloud_field(*, shape=(24, 24, 16), cell_size_m=(250.0, 250.0, 250.0),
                     origin_m=(0.0, 0.0, 0.0), base_m=1000.0, thickness_m=2000.0,
                     mean_in_layer_kg_m3=3e-4, variability=0.7, correlation_cells=3.0,
                     radius_m=10e-6, seed=0):
    """Seeded smooth 3D initial water field with a specified liquid-water mass.

    Lognormal heterogeneity and a sin² vertical envelope define initial
    conditions, not inferred meteorology. Subsequent advection conserves water.
    """
    if len(shape) != 3 or any(int(v) != v or v < 2 for v in shape):
        raise ValueError("shape requires three integer dimensions of at least two")
    shape = tuple(int(v) for v in shape)
    spacing = _layers(cell_size_m, 3, "cell_size_m", positive=True)
    origin = _layers(origin_m, 3, "origin_m")
    base = float(_finite(base_m, "base_m"))
    thickness = float(_finite(thickness_m, "thickness_m", positive=True))
    mean = float(_finite(mean_in_layer_kg_m3, "mean_in_layer_kg_m3", nonnegative=True))
    sigma = float(_finite(variability, "variability", nonnegative=True))
    if sigma > 4:
        raise ValueError("variability above four produces an unresolved lognormal field")
    correlation = float(_finite(correlation_cells, "correlation_cells", positive=True))
    rng = np.random.default_rng(seed)
    noise = rng.normal(size=shape)
    frequency = np.meshgrid(*(np.fft.fftfreq(n) for n in shape), indexing="ij")
    squared = sum((2 * np.pi * f * correlation) ** 2 for f in frequency)
    smooth = np.fft.ifftn(np.fft.fftn(noise) * np.exp(-0.5 * squared)).real
    standard = float(np.std(smooth))
    smooth = np.zeros(shape) if standard < 1e-14 else (smooth - np.mean(smooth)) / standard
    height = origin[2] + (np.arange(shape[2]) + 0.5) * spacing[2]
    inside = (height > base) & (height < base + thickness)
    if not np.any(inside):
        raise ValueError("No grid-cell centre intersects the prescribed cloud layer")
    envelope = np.where(inside, np.sin(np.pi * (height - base) / thickness) ** 2, 0.0)
    water = np.exp(sigma * smooth - 0.5 * sigma ** 2) * envelope[None, None, :]
    actual_mean = float(np.mean(water[:, :, inside]))
    water *= mean / actual_mean
    return CloudField(water, origin, spacing, radius_m)
