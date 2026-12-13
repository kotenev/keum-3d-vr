/**
 * KEUM atmosphere laboratory: deterministic numerical functions, without DOM or I/O.
 * Distances: km; extinction: km^-1; wavelengths: nm. The rendered radiance is
 * divided by a reference solar irradiance E0 (1361 W m^-2), so its unit is sr^-1.
 * Exposure and the UI's optional airglow amplification never alter this kernel.
 * This is single scattering plus an explicitly approximate cloud boundary source,
 * not a multiple-scattering weather solver. Inversion is a coordinate display of
 * the exterior calculation, not an additional physical force or optical medium.
 * Equation / parameter provenance (the implementation here is original):
 * https://ebruneton.github.io/precomputed_atmospheric_scattering/atmosphere/functions.glsl.html
 * https://ebruneton.github.io/precomputed_atmospheric_scattering/atmosphere/demo/demo.cc.html
 * https://amt.copernicus.org/articles/15/1373/2022/ (cloud flux, Eq. 1-2)
 * https://www.pbr-book.org/4ed/Volume_Scattering/Phase_Functions (HG conventions)
 * https://opg.optica.org/ao/abstract.cfm?uri=ao-15-8-1966 (rayleigh unit)
 */

const PI = Math.PI;
const DEG = PI / 180;
const INV4PI = 1 / (4 * PI);
const EPS = 1e-7;
const H_PLANCK = 6.62607015e-34;
const C_LIGHT = 299792458;
const G_NEWTON = 6.67430e-11;
const BETA_R = [0.005802339381712381, 0.01355776244792022, 0.033100005976367735];
const BETA_M_EXT = 0.00444;
const MIE_ALBEDO = 0.9;
// IAU 2015 B3 nominal solar radius and 2012 B2 astronomical unit, in km.
// Reference angular size for the exterior and inverted geometries.
const SOLAR_ANGULAR_RADIUS = Math.asin(695700 / 149597870.7);
export const SCENE_RADII = Object.freeze({earth: 29, stars: 17});
export const SOLAR_TILT_RAD = 0.08;
// Least-squares fit to the mean DSun in VizieR J/A+A/375/614, default orbit.
// Reproduce with python -m labs.concave.solar_check --check.
export const SOLAR_FIT = Object.freeze({radiusKm: 37.7883067403, semidiameterArcsec: 960.370390903});
const NORMALIZATION = 'radiance / reference solar irradiance [sr^-1]';
const normalizedObjects = new WeakSet();
const contexts = new WeakMap();

export const DEFAULTS = Object.freeze({
  geometry: 'exterior', sunEnabled: true,
  sunElevationDeg: 20, sunAzimuthDeg: 0, orbitalPhaseDeg: 0,
  observerAltitudeKm: 0.002, earthRadiusKm: 6371, atmosphereHeightKm: 120,
  rayleighScale: 1, aerosolScale: 1, aerosolG: 0.76,
  cloudOpticalDepth: 4, cloudCoverage: 0.55, cloudBaseKm: 2,
  cloudThicknessKm: 1, cloudGapKm: 1.2, cloudOffsetKm: 0,
  airglowRayleigh: 250, exposure: 12,
  occultor: false, occultorTransmission: 0, occultorPhaseDeg: 0,
  occultorWidthDeg: 90, latitudeDeg: 55.75, rotationPeriodHours: 23.9345,
  referenceSolarIrradianceWm2: 1361,
});

const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const length = a => Math.hypot(a[0], a[1], a[2]);
const addScaled = (a, b, t) => [a[0] + b[0] * t, a[1] + b[1] * t, a[2] + b[2] * t];
const subtract = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const mean = a => (a[0] + a[1] + a[2]) / 3;
const mod = (x, n) => ((x % n) + n) % n;
const smoothstep = (a, b, x) => {
  const t = clamp((x - a) / (b - a), 0, 1);
  return t * t * (3 - 2 * t);
};

function finite(value, fallback, low, high) {
  const n = Number(value);
  return clamp(Number.isFinite(n) ? n : fallback, low, high);
}

export function normalizeVector(v) {
  if (!v || v.length !== 3 || !v.every(Number.isFinite)) {
    throw new TypeError('Expected a finite vector with three components');
  }
  const n = length(v);
  if (!(n > 0)) throw new RangeError('Direction must be nonzero');
  return v.map(x => x / n);
}

export function normalizeParameters(input = {}) {
  if (input && normalizedObjects.has(input)) return input;
  const o = input && typeof input === 'object' ? input : {};
  const p = { ...DEFAULTS };
  p.geometry = ['exterior', 'concave', 'inversion'].includes(o.geometry) ? o.geometry : DEFAULTS.geometry;
  p.sunEnabled = o.sunEnabled === undefined ? DEFAULTS.sunEnabled : Boolean(o.sunEnabled);
  p.occultor = o.occultor === undefined ? DEFAULTS.occultor : Boolean(o.occultor);
  const bounds = {
    sunElevationDeg: [-18, 85], sunAzimuthDeg: [-180, 180], orbitalPhaseDeg: [0, 360],
    earthRadiusKm: [1000, 100000], atmosphereHeightKm: [20, 500],
    observerAltitudeKm: [0.00001, 100], rayleighScale: [0, 5], aerosolScale: [0, 10],
    aerosolG: [-0.95, 0.95], cloudOpticalDepth: [0, 40], cloudCoverage: [0, 1],
    cloudBaseKm: [0.1, 20], cloudThicknessKm: [0.05, 10], cloudGapKm: [0.05, 50],
    cloudOffsetKm: [-1000, 1000], airglowRayleigh: [0, 1000], exposure: [1, 300],
    occultorTransmission: [0, 1], occultorPhaseDeg: [0, 360], occultorWidthDeg: [0, 180],
    latitudeDeg: [-90, 90], rotationPeriodHours: [0.1, 1000],
    referenceSolarIrradianceWm2: [1, 100000],
  };
  for (const [key, [lo, hi]] of Object.entries(bounds)) {
    const value = key === 'latitudeDeg' && o[key] === undefined ? o.latDeg : o[key];
    p[key] = value === undefined ? DEFAULTS[key] : finite(value, DEFAULTS[key], lo, hi);
  }
  p.observerAltitudeKm = Math.min(p.observerAltitudeKm, p.atmosphereHeightKm - 0.001);
  p.cloudBaseKm = Math.min(p.cloudBaseKm, p.atmosphereHeightKm - 0.1);
  p.cloudThicknessKm = Math.min(p.cloudThicknessKm, p.atmosphereHeightKm - p.cloudBaseKm);
  Object.freeze(p);
  normalizedObjects.add(p);
  return p;
}

/** Local directions are [east, up, north]. Only the radial y direction reverses. */
export function localToWorldDirection(v, input = {}) {
  const p = input.parameters || normalizeParameters(input);
  return [v[0], p.geometry === 'concave' ? -v[1] : v[1], v[2]];
}

export function worldToLocalDirection(v, input = {}) {
  return localToWorldDirection(v, input);
}

// Mid-gap is a modelling choice. Scaling the shell scales both inner radii.
export function concaveOrbit(earthRadiusKm, starRadiusKm = earthRadiusKm * SCENE_RADII.stars / SCENE_RADII.earth) {
  if (!(Number.isFinite(earthRadiusKm) && Number.isFinite(starRadiusKm) && starRadiusKm > 0 && starRadiusKm < earthRadiusKm)) {
    throw new RangeError('The star globe must fit inside the shell');
  }
  return {starRadiusKm, orbitRadiusKm: (earthRadiusKm + starRadiusKm) / 2};
}

export function sourceGeometry(input = {}, starRadiusKm) {
  const p = input.parameters || normalizeParameters(input);
  const concave = p.geometry === 'concave';
  const observer = [0, p.earthRadiusKm + (concave ? -1 : 1) * p.observerAltitudeKm, 0];
  const {orbitRadiusKm} = concaveOrbit(p.earthRadiusKm, starRadiusKm);
  let position = null;
  let directionWorld;
  let distanceKm = Infinity;
  if (concave) {
    const f = p.orbitalPhaseDeg * DEG;
    position = [orbitRadiusKm * Math.cos(f), orbitRadiusKm * Math.sin(f) * Math.sin(SOLAR_TILT_RAD),
      orbitRadiusKm * Math.sin(f) * Math.cos(SOLAR_TILT_RAD)];
    const delta = subtract(position, observer);
    distanceKm = length(delta);
    directionWorld = delta.map(x => x / distanceKm);
  } else {
    const h = p.sunElevationDeg * DEG;
    const az = p.sunAzimuthDeg * DEG;
    directionWorld = [Math.cos(h) * Math.sin(az), Math.sin(h), Math.cos(h) * Math.cos(az)];
  }
  const direction = worldToLocalDirection(directionWorld, p);
  return {
    observer, position, direction, directionWorld,
    upWorld: [0, concave ? -1 : 1, 0],
    elevationDeg: Math.asin(clamp(direction[1], -1, 1)) / DEG,
    azimuthDeg: Math.atan2(direction[0], direction[2]) / DEG,
    distanceKm: Number.isFinite(distanceKm) ? distanceKm : null,
    orbitRadiusKm: concave ? orbitRadiusKm : null,
    diskRadiusKm: concave ? SOLAR_FIT.radiusKm : null,
    angularRadiusRad: concave ? Math.asin(SOLAR_FIT.radiusKm / distanceKm) : SOLAR_ANGULAR_RADIUS,
    angularRadiusIsProxy: concave,
    aboveHorizon: direction[1] > 0,
  };
}

export function sphereInversion(vec, radius = 6371) {
  if (!(Number.isFinite(radius) && radius > 0) || !vec || vec.length !== 3 || !vec.every(Number.isFinite)) {
    throw new TypeError('Inversion requires a finite vector and a positive radius');
  }
  const norm2 = dot(vec, vec);
  if (!(norm2 > 0)) throw new RangeError('The inversion centre is singular');
  const factor = radius * radius / norm2;
  return vec.map(x => x * factor);
}

/** Physical line element ds = inverseMetricScale(rho,R) * |dy|. */
export function inverseMetricScale(rho, radius = 6371) {
  if (!(Number.isFinite(rho) && rho > 0 && Number.isFinite(radius) && radius > 0)) {
    throw new RangeError('Positive finite radius and rho required; rho=0 represents infinity');
  }
  return (radius / rho) ** 2;
}

export function rayleighPhase(mu) {
  const u = clamp(mu, -1, 1);
  return 3 * (1 + u * u) / (16 * PI);
}

/** mu=+1 means forward scattering. HG approximates, rather than solves, Mie scattering. */
export function hgPhase(mu, g = 0.76) {
  const u = clamp(mu, -1, 1);
  const a = clamp(g, -0.999, 0.999);
  return INV4PI * (1 - a * a) / (1 + a * a - 2 * a * u) ** 1.5;
}

/** Two-stream conservative plane-parallel layer over a black surface; flux fractions. */
export function cloudTransmission(tau, mu, g = 0.85) {
  if (!(Number.isFinite(tau) && tau >= 0 && Number.isFinite(mu) && Number.isFinite(g) && Math.abs(g) < 1)) {
    throw new RangeError('Cloud layer requires tau>=0, finite mu and -1<g<1');
  }
  if (mu <= 0) return { direct: 0, diffuse: 0, total: 0, reflected: 0, absorbed: 0,
    applicable: false, reason: 'The plane-parallel solar flux formula requires mu>0',
    model: 'conservative two-stream; black lower boundary' };
  const cosine = Math.min(mu, 1);
  const slantTau = tau / cosine;
  const direct = Math.exp(-slantTau);
  const total = 1 / (1 + slantTau * (1 - g) / 2);
  return { direct, diffuse: Math.max(0, total - direct), total,
    reflected: 1 - total, absorbed: 0, applicable: true,
    model: 'conservative two-stream; black lower boundary' };
}

/** dN/dt = P-N/lifetime, with constant production P and no collisional quenching. */
export function excitationEvolution(N0, production, lifetime, time) {
  if (![N0, production, time].every(Number.isFinite) || !(Number.isFinite(lifetime) || lifetime === Infinity)
    || N0 < 0 || production < 0 || lifetime <= 0 || time < 0) {
    throw new RangeError('Require N0,P,t>=0 and lifetime>0');
  }
  if (lifetime === Infinity) return N0 + production * time;
  const decay = Math.exp(-time / lifetime);
  return N0 * decay + production * lifetime * -Math.expm1(-time / lifetime);
}

/** Population loss and radiative photon production are distinct when Q>0. */
export function excitationWithQuenching(N0, production, radiativeRate, quenchRate, time) {
  if (![N0, production, time].every(Number.isFinite) || N0 < 0 || production < 0 || time < 0) {
    throw new RangeError('Initial population, production and time must be finite and nonnegative');
  }
  if (![radiativeRate, quenchRate].every(Number.isFinite) || radiativeRate < 0 || quenchRate < 0) {
    throw new RangeError('Radiative and collisional rates must be nonnegative');
  }
  const totalRate = radiativeRate + quenchRate;
  if (!Number.isFinite(totalRate)) throw new RangeError('The total loss rate must be finite');
  // The no-loss equation is dN/dt=P. Handle it directly, without constructing
  // an infinite lifetime or attributing non-radiative loss to emitted photons.
  if (totalRate === 0) return { population: N0 + production * time, radiativeRate, quenchRate,
    photonsPerSecond: 0, quenchedPerSecond: 0, equilibriumPopulation: null };
  const population = excitationEvolution(N0, production, 1 / totalRate, time);
  return { population, radiativeRate, quenchRate,
    photonsPerSecond: radiativeRate * population,
    quenchedPerSecond: quenchRate * population,
    equilibriumPopulation: production / totalRate };
}

/** Optically thin isotropic line: excited column [m^-2], lifetime [s], wavelength [nm]. */
export function emissionLine(columnDensity, lifetime, wavelengthNm) {
  if (![columnDensity, wavelengthNm].every(Number.isFinite) || !(Number.isFinite(lifetime) || lifetime === Infinity)
    || columnDensity < 0 || lifetime <= 0 || wavelengthNm <= 0) {
    throw new RangeError('Require column>=0, lifetime>0 and wavelength>0');
  }
  const photonRadiance = columnDensity / lifetime / (4 * PI);
  const photonEnergyJ = H_PLANCK * C_LIGHT / (wavelengthNm * 1e-9);
  return { wavelengthNm, photonEnergyJ, photonRadiance,
    radianceWm2Sr: photonRadiance * photonEnergyJ,
    rayleigh: columnDensity / lifetime / 1e10,
    assumptions: 'optically thin isotropic emission; no collisional quenching' };
}

export function rayleighBrightness(brightnessRayleigh, wavelengthNm) {
  if (!(Number.isFinite(brightnessRayleigh) && brightnessRayleigh >= 0)) throw new RangeError('Brightness must be nonnegative');
  return emissionLine(brightnessRayleigh * 1e10, 1, wavelengthNm);
}

/** Signed radial acceleration [m/s^2] of a uniform finite-thickness spherical shell. */
export function shellGravity(radiusKm, innerRadiusKm = 6371, outerRadiusKm = 6471, massKg = 5.9722e24) {
  if (![radiusKm, innerRadiusKm, outerRadiusKm, massKg].every(Number.isFinite)
    || radiusKm < 0 || innerRadiusKm < 0 || outerRadiusKm < innerRadiusKm || massKg < 0) {
    throw new RangeError('Invalid shell parameters');
  }
  if (radiusKm <= innerRadiusKm || massKg === 0) return 0;
  const fraction = radiusKm >= outerRadiusKm ? 1
    : (radiusKm ** 3 - innerRadiusKm ** 3) / (outerRadiusKm ** 3 - innerRadiusKm ** 3);
  return -G_NEWTON * massKg * fraction / (radiusKm * 1000) ** 2;
}

export function centrifugalAcceleration(latitudeDeg = 55.75, periodHours = 23.9345, radiusKm = 6371) {
  if (![latitudeDeg, periodHours, radiusKm].every(Number.isFinite) || periodHours <= 0 || radiusKm <= 0) {
    throw new RangeError('Positive rotation period and radius required');
  }
  const phi = latitudeDeg * DEG;
  const omega = 2 * PI / (periodHours * 3600);
  const magnitude = omega * omega * radiusKm * 1000 * Math.abs(Math.cos(phi));
  return { magnitudeMps2: magnitude,
    radialOutwardMps2: omega * omega * radiusKm * 1000 * Math.cos(phi) ** 2,
    towardEquatorMps2: omega * omega * radiusKm * 1000 * Math.sin(phi) * Math.cos(phi),
    equatorialMps2: omega * omega * radiusKm * 1000,
    polarMps2: 0, periodForOneGMinutes: 2 * PI * Math.sqrt(radiusKm * 1000 / 9.80665) / 60 };
}

export function raySphereInterval(origin, direction, radius) {
  const a = dot(direction, direction);
  if (!(a > 0 && radius >= 0)) return null;
  const b = dot(origin, direction);
  const c = dot(origin, origin) - radius * radius;
  const discriminant = b * b - a * c;
  if (discriminant < -1e-8) return null;
  const root = Math.sqrt(Math.max(0, discriminant));
  return [(-b - root) / a, (-b + root) / a];
}

function shellSegments(origin, direction, inner, outer, maxDistance) {
  const out = raySphereInterval(origin, direction, outer);
  if (!out) return [];
  const a = Math.max(0, out[0]);
  const b = Math.min(maxDistance, out[1]);
  if (!(b > a + EPS)) return [];
  const inside = inner > 0 ? raySphereInterval(origin, direction, inner) : null;
  if (!inside || inside[1] <= a || inside[0] >= b) return [[a, b]];
  const answer = [];
  if (inside[0] > a + EPS) answer.push([a, Math.min(b, inside[0])]);
  if (inside[1] < b - EPS) answer.push([Math.max(a, inside[1]), b]);
  return answer;
}

function heightAt(point, ctx) {
  const r = length(point);
  return ctx.concave ? ctx.parameters.earthRadiusKm - r : r - ctx.parameters.earthRadiusKm;
}

export function cloudMaskAt(point, input = {}) {
  const p = input.parameters || normalizeParameters(input);
  if (p.cloudCoverage <= 0 || p.cloudOpticalDepth <= 0) return 0;
  if (p.cloudCoverage >= 1) return 1;
  const period = p.cloudGapKm / (1 - p.cloudCoverage);
  const x = point[0] + 0.35 * point[2] - p.cloudOffsetKm;
  const distanceFromGapCentre = Math.abs(mod(x + period / 2, period) - period / 2);
  const edge = Math.min(0.06, p.cloudGapKm * 0.05, period * p.cloudCoverage * 0.1);
  return smoothstep(p.cloudGapKm / 2 - edge, p.cloudGapKm / 2 + edge, distanceFromGapCentre);
}

export function atmosphereDensity(point, input = {}) {
  const ctx = createModelContext(input);
  const p = ctx.parameters;
  const h = heightAt(point, ctx);
  if (h < 0 || h > p.atmosphereHeightKm) return { heightKm: h, rayleigh: 0, aerosol: 0, cloudExtinction: 0 };
  const cloud = h >= p.cloudBaseKm && h <= p.cloudBaseKm + p.cloudThicknessKm
    ? p.cloudOpticalDepth / p.cloudThicknessKm * cloudMaskAt(point, ctx) : 0;
  return { heightKm: h, rayleigh: Math.exp(-h / 8) * p.rayleighScale,
    aerosol: Math.exp(-h / 1.2) * p.aerosolScale, cloudExtinction: cloud };
}

export function createModelContext(input = {}) {
  if (input && input.isConcavePhysicsContext === true) return input;
  const p = normalizeParameters(input);
  const existing = contexts.get(p);
  if (existing) return existing;
  const concave = p.geometry === 'concave';
  const r = p.earthRadiusKm;
  const source = sourceGeometry(p);
  const atmosphereInner = concave ? r - p.atmosphereHeightKm : r;
  const atmosphereOuter = concave ? r : r + p.atmosphereHeightKm;
  const emissionHeight = p.airglowRayleigh > 0 ? Math.max(p.atmosphereHeightKm, 340) : p.atmosphereHeightKm;
  const ctx = {
    isConcavePhysicsContext: true, parameters: p, concave, source,
    observer: source.observer,
    atmosphereInner, atmosphereOuter,
    traceInner: concave ? r - emissionHeight : r,
    traceOuter: concave ? r : r + emissionHeight,
    cloudInner: concave ? r - p.cloudBaseKm - p.cloudThicknessKm : r + p.cloudBaseKm,
    cloudOuter: concave ? r - p.cloudBaseKm : r + p.cloudBaseKm + p.cloudThicknessKm,
    // A reference distance fixes the conditional internal source luminosity.
    sourceReferenceDistanceKm: Math.hypot(r, source.orbitRadiusKm ?? 0),
    emissionLines: [
      { ...rayleighBrightness(p.airglowRayleigh * 0.7, 557.7), heightKm: 90, sigmaKm: 7, displayColor: [0.04, 1, 0.1] },
      { ...rayleighBrightness(p.airglowRayleigh * 0.3, 630), heightKm: 250, sigmaKm: 25, displayColor: [1, 0.04, 0.015] },
    ],
  };
  Object.freeze(ctx);
  contexts.set(p, ctx);
  return ctx;
}

/** Explicit hypothetical angular mask centred on the source; evaluated per sample. */
export function occultorFactorAt(point, input = {}) {
  const ctx = createModelContext(input);
  const p = ctx.parameters;
  if (!ctx.concave || !p.occultor || p.occultorWidthDeg <= 0) return 1;
  const delta = subtract(point, ctx.source.position);
  if (length(delta) < EPS) return 1;
  const toPoint = normalizeVector(delta);
  const f = p.occultorPhaseDeg * DEG;
  const axis = [Math.sin(f), Math.cos(f), 0];
  const angle = Math.acos(clamp(dot(axis, toPoint), -1, 1));
  const halfWidth = p.occultorWidthDeg * DEG / 2;
  const diskAngle = Math.asin(Math.min(1, ctx.source.diskRadiusKm / length(delta)));
  const covered = 1 - smoothstep(halfWidth - diskAngle, halfWidth + diskAngle, angle);
  return 1 - covered * (1 - p.occultorTransmission);
}

function sunRay(point, ctx) {
  if (ctx.concave) {
    const d = subtract(ctx.source.position, point);
    const dist = length(d);
    return { direction: dist > EPS ? d.map(x => x / dist) : [0, 1, 0], distance: dist,
      intensity: (ctx.sourceReferenceDistanceKm / Math.max(dist, 1)) ** 2 };
  }
  const direction = ctx.source.directionWorld;
  const boundary = raySphereInterval(point, direction, ctx.atmosphereOuter);
  return { direction, distance: boundary ? Math.max(0, boundary[1]) : 0, intensity: 1 };
}

function groundBlocked(point, direction, distance, ctx) {
  const hits = raySphereInterval(point, direction, ctx.parameters.earthRadiusKm);
  if (!hits) return false;
  if (ctx.concave) return hits[1] > EPS && hits[1] < distance - EPS;
  return hits[0] > EPS && hits[0] < distance - EPS;
}

/** Exact radial shell clipping prevents missing a 1 km cloud in a long ray. */
export function segmentOpticalDepth(origin, direction, distanceKm, input = {}, steps = 10, includeCloud = true) {
  const ctx = createModelContext(input);
  const p = ctx.parameters;
  const n = Math.max(2, Math.min(128, Math.floor(steps)));
  const segments = shellSegments(origin, direction, ctx.atmosphereInner, ctx.atmosphereOuter, Math.max(0, distanceKm));
  let columnR = 0;
  let columnM = 0;
  for (const [start, end] of segments) {
    // Split at closest approach; sample quadratically towards the denser endpoint.
    const closest = clamp(-dot(origin, direction), start, end);
    const intervals = closest > start + EPS && closest < end - EPS ? [[start, closest], [closest, end]] : [[start, end]];
    for (const [a, b] of intervals) {
      const ha = heightAt(addScaled(origin, direction, a), ctx);
      const hb = heightAt(addScaled(origin, direction, b), ctx);
      const fromA = ha <= hb;
      for (let i = 0; i < n; i++) {
        const u0 = (i / n) ** 2;
        const u1 = ((i + 1) / n) ** 2;
        const u = (u0 + u1) / 2;
        const t = fromA ? a + (b - a) * u : b - (b - a) * u;
        const h = Math.max(0, heightAt(addScaled(origin, direction, t), ctx));
        const ds = (b - a) * (u1 - u0);
        columnR += Math.exp(-h / 8) * ds * p.rayleighScale;
        columnM += Math.exp(-h / 1.2) * ds * p.aerosolScale;
      }
    }
  }
  let cloudTau = 0;
  if (includeCloud && p.cloudOpticalDepth > 0 && p.cloudCoverage > 0) {
    for (const [a, b] of shellSegments(origin, direction, ctx.cloudInner, ctx.cloudOuter, distanceKm)) {
      const count = Math.min(32, Math.max(4, Math.ceil((b - a) / p.cloudGapKm * 2)));
      const ds = (b - a) / count;
      for (let i = 0; i < count; i++) cloudTau += cloudMaskAt(addScaled(origin, direction, a + (i + 0.5) * ds), ctx) * ds;
    }
    cloudTau *= p.cloudOpticalDepth / p.cloudThicknessKm;
  }
  const tau = BETA_R.map(b => b * columnR + BETA_M_EXT * columnM + cloudTau);
  return { tau, transmittance: tau.map(t => Math.exp(-Math.min(t, 745))),
    rayleighColumnKm: columnR, aerosolColumnKm: columnM, cloudTau };
}

export function solarTransmittance(point, input = {}, steps = 10, includeCloud = true) {
  const ctx = createModelContext(input);
  const ray = sunRay(point, ctx);
  const mask = occultorFactorAt(point, ctx);
  const blocked = groundBlocked(point, ray.direction, ray.distance, ctx);
  if (!ctx.parameters.sunEnabled || blocked || mask === 0) return {
    rgb: [0, 0, 0], transmittance: [0, 0, 0], tau: [Infinity, Infinity, Infinity],
    geometricVisibility: !blocked, occultorFactor: mask, intensity: ray.intensity,
    direction: ray.direction, cloudTau: 0,
  };
  const optical = segmentOpticalDepth(point, ray.direction, ray.distance, ctx, steps, includeCloud);
  return { ...optical, rgb: optical.transmittance.map(t => t * mask * ray.intensity),
    geometricVisibility: true, occultorFactor: mask, intensity: ray.intensity, direction: ray.direction };
}

function viewLimit(origin, direction, ctx) {
  const boundary = raySphereInterval(origin, direction, ctx.traceOuter);
  if (!boundary || boundary[1] <= EPS) return { distance: 0, ground: false };
  if (ctx.concave) return { distance: boundary[1], ground: true };
  const earth = raySphereInterval(origin, direction, ctx.parameters.earthRadiusKm);
  if (earth && earth[0] > EPS) return { distance: earth[0], ground: true };
  return { distance: boundary[1], ground: false };
}

function emissionDensity(point, ctx) {
  if (ctx.parameters.airglowRayleigh <= 0) return [0, 0, 0];
  const h = heightAt(point, ctx);
  const out = [0, 0, 0];
  for (const line of ctx.emissionLines) {
    const u = (h - line.heightKm) / line.sigmaKm;
    if (Math.abs(u) > 5) continue;
    const j = line.radianceWm2Sr * Math.exp(-0.5 * u * u)
      / (Math.sqrt(2 * PI) * line.sigmaKm * ctx.parameters.referenceSolarIrradianceWm2);
    for (let c = 0; c < 3; c++) out[c] += j * line.displayColor[c];
  }
  return out;
}

function cloudBoundaryRadiance(origin, direction, distance, ctx, sunSteps) {
  const p = ctx.parameters;
  if (!p.sunEnabled || p.cloudCoverage <= 0 || p.cloudOpticalDepth <= 0) return [0, 0, 0];
  const cloudSegments = shellSegments(origin, direction, ctx.cloudInner, ctx.cloudOuter, distance);
  const result = [0, 0, 0];
  for (const [a, b] of cloudSegments) {
    const entry = addScaled(origin, direction, a + Math.min((b - a) / 2, 0.01));
    const mask = cloudMaskAt(entry, ctx);
    if (mask <= 0) continue;
    const source = solarTransmittance(entry, ctx, sunSteps, false);
    const up = normalizeVector(entry).map(x => x * (ctx.concave ? -1 : 1));
    const mu = dot(up, source.direction);
    if (mu <= 0) continue;
    const budget = cloudTransmission(p.cloudOpticalDepth * mask, mu, 0.85);
    const toCloud = segmentOpticalDepth(origin, direction, a, ctx, sunSteps, true).transmittance;
    // Flux / pi is a Lambertian radiance. This is a separate approximate boundary
    // source, not a second addition of the single-scattering cloud contribution.
    for (let c = 0; c < 3; c++) result[c] += toCloud[c] * source.rgb[c] * mu * budget.diffuse / PI;
  }
  return result;
}

/**
 * Linear radiance components / E0. Directions are [east,up,north].
 * Pass a context from createModelContext once for all pixels in a frame.
 */
export function sampleSky(directionLocal, input = {}, quality = {}) {
  const ctx = createModelContext(input);
  const p = ctx.parameters;
  const dirLocal = normalizeVector(directionLocal);
  const direction = localToWorldDirection(dirLocal, ctx);
  const origin = ctx.observer;
  const nView = Math.max(4, Math.min(128, Math.floor(quality.viewSteps || 20)));
  const nSun = Math.max(2, Math.min(64, Math.floor(quality.sunSteps || 10)));
  const end = viewLimit(origin, direction, ctx);
  const scattered = [0, 0, 0];
  const emission = [0, 0, 0];
  const direct = [0, 0, 0];
  // Integrate the near and far atmospheric shells separately in concave mode;
  // empty cavity distance must not consume the quadrature resolution.
  const segments = shellSegments(origin, direction, ctx.traceInner, ctx.traceOuter, end.distance);
  for (const [a, b] of segments) {
    const fromA = heightAt(addScaled(origin, direction, a), ctx) <= heightAt(addScaled(origin, direction, b), ctx);
    for (let i = 0; i < nView; i++) {
      const u0 = (i / nView) ** 2;
      const u1 = ((i + 1) / nView) ** 2;
      const u = (u0 + u1) / 2;
      const t = fromA ? a + (b - a) * u : b - (b - a) * u;
      const ds = (b - a) * (u1 - u0);
      const point = addScaled(origin, direction, t);
      const density = atmosphereDensity(point, ctx);
      const viewT = segmentOpticalDepth(origin, direction, t, ctx, nSun, true).transmittance;
      if (p.sunEnabled && (density.rayleigh > 0 || density.aerosol > 0)) {
        const sun = solarTransmittance(point, ctx, nSun, true);
        const cosine = dot(direction, sun.direction);
        const pr = rayleighPhase(cosine);
        const pm = hgPhase(cosine, p.aerosolG);
        for (let c = 0; c < 3; c++) {
          const coefficient = BETA_R[c] * density.rayleigh * pr
            + BETA_M_EXT * MIE_ALBEDO * density.aerosol * pm;
          scattered[c] += viewT[c] * sun.rgb[c] * coefficient * ds;
        }
      }
      const j = emissionDensity(point, ctx);
      for (let c = 0; c < 3; c++) emission[c] += viewT[c] * j[c] * ds;
    }
  }
  const cloudDiffuse = cloudBoundaryRadiance(origin, direction, end.distance, ctx, nSun);
  for (let c = 0; c < 3; c++) scattered[c] += cloudDiffuse[c];
  const limb = Math.cos(ctx.source.angularRadiusRad);
  if (p.sunEnabled && dot(dirLocal, ctx.source.direction) >= limb) {
    const solidAngle = 2 * PI * (1 - limb);
    const solar = solarTransmittance(origin, ctx, nSun, true);
    for (let c = 0; c < 3; c++) direct[c] = solar.rgb[c] / solidAngle;
  }
  return { rgb: direct.map((v, c) => v + scattered[c] + emission[c]), direct, scattered, emission,
    cloudDiffuse, normalization: NORMALIZATION };
}

export function evaluateModel(input = {}) {
  const ctx = createModelContext(input);
  const p = ctx.parameters;
  const source = ctx.source;
  const direct = solarTransmittance(ctx.observer, ctx, 24, true);
  const mu = Math.max(0, source.direction[1]);
  const cloud = cloudTransmission(p.cloudOpticalDepth, mu, 0.85);
  const enabled = p.sunEnabled && direct.geometricVisibility;
  const mask = direct.occultorFactor;
  const coverage = p.cloudCoverage;
  const cloudDirect = enabled ? ((1 - coverage) + coverage * cloud.direct) * mask : 0;
  const cloudDiffuse = enabled ? coverage * cloud.diffuse * mask : 0;
  const zenith = sampleSky([0, 1, 0], ctx, { viewSteps: 32, sunSteps: 16 });
  const warnings = [
    'Однократное рассеяние; облачный диффузный вклад — отдельное двухпоточное приближение, не полное многократное трассирование.',
    'RGB — три спектральных отсчёта и приближённое отображение линий; это не колориметрическое измерение.',
  ];
  if (ctx.concave) warnings.push('Простая внутренняя оболочка не создаёт геометрического захода Солнца. Внутренний источник и его светимость заданы условно.');
  if (ctx.concave && p.occultor) warnings.push('Угловой экран — дополнительная явно заданная гипотеза; он ослабляет каждый луч к источнику.');
  if (p.geometry === 'inversion') warnings.push('Инверсия меняет отображаемые координаты. Свет, метрика и препятствия сохраняют внешний физический расчёт.');
  if (mu < 0.15 && p.cloudOpticalDepth > 0) warnings.push('У горизонта плоскопараллельное облачное приближение имеет ограниченную точность; сумерки считаются сферическими лучами.');
  const orbit = concaveOrbit(p.earthRadiusKm);
  const observerRadius = p.earthRadiusKm - p.observerAltitudeKm;
  const centrifugal = centrifugalAcceleration(p.latitudeDeg, p.rotationPeriodHours, p.earthRadiusKm);
  return {
    parameters: p, geometry: p.geometry,
    sun: { ...source, visible: p.sunEnabled && direct.geometricVisibility && mask > 0,
      geometricVisibility: direct.geometricVisibility, occultorFactor: mask, enabled: p.sunEnabled },
    illumination: {
      directRGB: direct.rgb,
      directRGBQuantity: 'normal solar beam irradiance / E0; includes visibility and source intensity',
      diffuseRGB: zenith.scattered,
      diffuseRGBQuantity: 'zenith sky radiance / E0 [sr^-1]; do not add to irradiance',
      emissionRGB: zenith.emission,
      directFraction: cloudDirect, diffuseFraction: cloudDiffuse,
      totalFraction: cloudDirect + cloudDiffuse,
      cloud: { ...cloud, coverage, areaWeightedDirect: cloudDirect, areaWeightedDiffuse: cloudDiffuse,
        budgetQuantity: 'normalized plane-parallel cloud irradiance; distinct from directional sky radiance' },
      directBeamTransmittance: direct.transmittance,
      directBeamMean: mean(direct.rgb),
      zenithRadiance: zenith.rgb,
      normalization: NORMALIZATION,
      referenceSolarIrradianceWm2: p.referenceSolarIrradianceWm2,
      cloudRadianceApproximation: 'Lambertian boundary source E0*mu*Tdiff/pi; no cloud single-scattering double count',
    },
    diagnostics: {
      shellGravityMps2: shellGravity(Math.max(0, p.earthRadiusKm - p.observerAltitudeKm), p.earthRadiusKm, p.earthRadiusKm + 100),
      shellGravityAssumptions: 'own field of a spherically symmetric shell, empty cavity, Newton inverse-square law',
      centrifugal, latitudeDeg: p.latitudeDeg, rotationPeriodHours: p.rotationPeriodHours,
      ...orbit,
      starCapHalfAngleDeg: Math.asin(orbit.starRadiusKm / observerRadius) / DEG,
      starCapAtLegacyCameraDeg: Math.asin(17 / 23) / DEG,
      concaveSunMinimumElevationDeg: Math.acos(orbit.orbitRadiusKm / observerRadius) / DEG,
      inversionCentre: 'rho=0 corresponds to infinite physical distance; excluded singular coordinate',
      inverseMetricFormula: 'ds = R^2/rho^2 |dy|',
      airglow: { verticalRayleigh: p.airglowRayleigh,
        verticalRadianceWm2Sr: ctx.emissionLines.reduce((sum, line) => sum + line.radianceWm2Sr, 0),
        lines: ctx.emissionLines.map(({ displayColor, ...line }) => line),
        emissionIsIndependentOfInstantaneousSun: true,
        displayAmplificationApplied: false,
        profileAssumptions: 'illustrative Gaussian layers: O 557.7 nm at 90 km, O 630 nm at 250 km; no chemistry solution' },
      numericalModel: 'spherical ray clipping, quadrature, single atmospheric scattering, approximate cloud boundary diffusion',
    }, warnings,
  };
}
