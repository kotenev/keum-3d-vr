/* Import boundary tests. Fixtures are synthetic schema examples, not physics results. */
import assert from 'node:assert/strict';
import test from 'node:test';
import { number, validateExperiment, validatePacket } from '../../../demos/atmosphere-lab.mjs';

function specimen() {
  return {
    schema: 'keum.atmosphere-experiment.v2', status: 'completed',
    parameters: { case: 'clear', solar_elevation_deg: 35, cloud_liquid_water_g_m3: 0,
      aerosol_optical_depth_550: .05, duration_s: 0, n_streams: 4, coupling_step_s: 60,
      uv_step_nm: 20, visible_step_nm: 25, geometry: 'exterior' },
    grid: { wavelengths_nm: [300, 550, 830], z_edges_m: [0, 1000, 2000], z_centres_m: [500, 1500] },
    radiation: {
      direct_down_flux_W_m2_nm: [[.1, 1, .2], [.2, 1.1, .3], [.3, 1.2, .4]],
      diffuse_down_flux_W_m2_nm: [[.2, .4, .1], [.2, .3, .1], [0, 0, 0]],
      budget: { scope: 'Synthetic schema fixture only' },
      convergence: { n_streams: 4, direct_geometry: 'spherical', diffuse_geometry: 'plane_parallel_column',
        quadrature_phase_normalization_correction: [0, 0, 0], maximum_sub_layer_optical_depth: [.1, .2, .1] },
    },
    initial_concentrations_m3: { O3: [1e18, 2e18], O2: [1e24, 9e23] },
    concentrations_m3: { O3: [1e18, 2e18], O2: [1e24, 9e23] },
    photolysis_rates_s1: { J_O3_O1D: [1e-5, 2e-5] },
    history: [{ time_s: 0, solar_elevation_deg: 35, surface_direct_W_m2: 100,
      surface_diffuse_W_m2: 30, diffuse_balance_relative_error: 1e-12,
      emission_lines: { A_5577: { vertical_R: 1 }, A_6300: { vertical_R: 2 } } }],
    diagnostics: { source_unchanged_during_run: true, relative_element_column_drift: { O: 0, H: 0, N: 0 },
      charge_column_change_m2: 0, resolution_convergence_tested: false, observational_validation: false },
    display: { srgb: [.4, .6, .9] },
    source_binding: { sha256: 'a'.repeat(64) }, warnings: [],
  };
}

test('completed experiments and galleries validate without mutating their data', () => {
  const value = specimen(), before = structuredClone(value);
  assert.equal(validateExperiment(value), value);
  assert.deepEqual(value, before);
  const gallery = validatePacket(value);
  assert.equal(gallery.schema, 'keum.atmosphere-gallery.v2');
  assert.equal(gallery.results.clear, value);
  assert.equal(validatePacket(gallery), gallery);
});

test('wrong schemas, unfinished runs and changed source bindings are rejected', () => {
  for (const change of [v => v.schema = 'unrelated', v => v.status = 'running',
    v => v.source_binding.sha256 = 'unverified', v => v.diagnostics.source_unchanged_during_run = false]) {
    const v = specimen(); change(v); assert.throws(() => validateExperiment(v));
  }
});

test('nonfinite, unsorted or structurally inconsistent arrays are rejected', () => {
  for (const change of [v => v.grid.wavelengths_nm[1] = NaN,
    v => v.grid.z_edges_m[1] = 3000, v => v.grid.z_centres_m.pop(),
    v => v.radiation.direct_down_flux_W_m2_nm[0].pop(),
    v => v.radiation.diffuse_down_flux_W_m2_nm[0][0] = Infinity,
    v => v.concentrations_m3.O3[0] = -1,
    v => v.photolysis_rates_s1.J_O3_O1D[0] = -1,
    v => v.history[0].time_s = Infinity]) {
    const v = specimen(); change(v); assert.throws(() => validateExperiment(v));
  }
});

test('render-critical fields are rejected before installing a partial document', () => {
  for (const change of [v => delete v.radiation.budget, v => delete v.radiation.convergence,
    v => v.parameters = [], v => v.diagnostics = []]) {
    const v = specimen(); change(v); assert.throws(() => validateExperiment(v));
  }
});

test('empty or excessively large galleries cannot consume unbounded UI state', () => {
  for (const results of [{}, [], Object.fromEntries(Array.from({ length: 31 }, (_, i) => [String(i), specimen()]))]) {
    assert.throws(() => validatePacket({ schema: 'keum.atmosphere-gallery.v2', results }));
  }
  const bad = { schema: 'keum.atmosphere-gallery.v2', results: { clear: specimen(), invalid: null } };
  assert.throws(() => validatePacket(bad));
});

test('number formatting preserves zero and makes unavailable values explicit', () => {
  assert.equal(number(0), '0');
  for (const v of [NaN, Infinity, undefined, null, '1']) assert.equal(number(v), '—');
  assert.match(number(1e-8), /e-8/);
  assert.match(number(1e8), /e8/);
  assert.ok(number(12.345).length > 0);
});
