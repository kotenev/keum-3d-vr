/* Import boundary tests. Fixtures are synthetic schema examples, not physics results. */
import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { number, validateExperiment, validatePacket, validatePacketEvidence, monteCarloCells } from '../../../demos/atmosphere-lab.mjs';

const files = {'synthetic-schema-fixture': 'a'.repeat(64)};
const binding = {files_sha256:files,sha256:createHash('sha256').update(JSON.stringify(files)).digest('hex')};
const archive = JSON.parse(readFileSync(new URL('../../../demos/atmosphere-gallery.json',import.meta.url)));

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
      species_columns_m2: {O3:3e21,O1D:3000},
      emission_lines: { A_5577: { vertical_R: 1 }, A_6300: { vertical_R: 2 } } }],
    diagnostics: { source_unchanged_during_run: true, relative_element_column_drift: { O: 0, H: 0, N: 0 },
      charge_column_change_m2: 0, resolution_convergence_tested: false, observational_validation: false },
    display: { srgb: [.4, .6, .9] },
    source_binding: structuredClone(binding), warnings: [],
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

test('real archived gallery, legacy components and historical DISORT retain compatibility', async () => {
  assert.equal(await validatePacketEvidence(archive),archive);
  const legacy=structuredClone(archive);delete legacy.components.source_unchanged_during_run;
  assert.equal(await validatePacketEvidence(legacy),legacy);
  assert.equal((await validatePacketEvidence(archive.results.clear)).results.clear,archive.results.clear);
});

test('import verifies the complete manifest digest, not only a plausible SHA string', async () => {
  const v=specimen();assert.equal((await validatePacketEvidence(v)).results.clear,v);
  v.source_binding.files_sha256['changed-file']='b'.repeat(64);
  await assert.rejects(validatePacketEvidence(v),/SHA-256/);
  const w=specimen();delete w.source_binding.files_sha256;
  await assert.rejects(validatePacketEvidence(w));
});

test('mutated case, components and refinement evidence are rejected before install', async () => {
  for(const change of [
    v=>v.results.clear.parameters.case='night',
    v=>v.components.source_binding.sha256='0'.repeat(64),
    v=>v.validation.coupled.source_binding.sha256='0'.repeat(64),
    v=>v.validation.coupled.source_unchanged_during_study=false,
    v=>v.validation.coupled.runs.baseline.source_unchanged_during_run=false,
    v=>v.validation.coupled.runs.time_step_half.parameters.coupling_step_s=20,
    v=>v.validation.coupled.runs.angular_double.relative_change_from_baseline.red_6300_R=0,
    v=>v.components.monte_carlo.sampled_mask_xz[0].pop(),
    v=>v.components.monte_carlo.relative_standard_error_xz[0][0]=0,
    v=>v.components.monte_carlo.summary.unvisited_voxels=-1,
    v=>v.components.clouds.frames[0].direct_transmission[0].pop(),
    v=>v.components.ionosphere.concentrations_m3.e[0]=-1,
    v=>v.validation.disort.acceptance.finest_max_layer_actinic_relative_error=1,
    v=>v.validation.disort.passed=false,
  ]){
    const v=structuredClone(archive);change(v);
    await assert.rejects(validatePacketEvidence(v));
  }
});

test('uncertainty display uses measured RSE and separates unsampled cells from zero noise', () => {
  const mc={actinic_xz_photons_m2_s_nm:[[10,0],[20,40]],relative_standard_error_xz:[[.1,0],[0,1.5]],sampled_mask_xz:[[true,false],[true,true]]};
  const before=structuredClone(mc),flux=monteCarloCells(mc),error=monteCarloCells(mc,'relative_error');
  assert.equal(flux[0][0].value,10);assert.equal(error[0][0].value,10);
  assert.equal(error[1][1].value,150);assert.equal(error[1][0].value,0);
  assert.equal(error[0][1].value,null);assert.equal(error[0][1].relativeError,null);
  assert.equal(error[0][1].sampled,false);assert.deepEqual(mc,before);
});

test('completed histories include both endpoints and the declared solar trajectory', async () => {
  for(const change of [v=>v.history.pop(),v=>v.history.shift(),
    v=>v.history.push(structuredClone(v.history.at(-1))),
    v=>v.history[0].time_s=-1,
    v=>v.history.at(-1).time_s=v.parameters.duration_s+1,
    v=>v.history.at(-1).solar_elevation_deg=v.parameters.solar_elevation_deg]){
    const v=structuredClone(archive.results.sunset);change(v);
    await assert.rejects(validatePacketEvidence(v));
  }
  const rounded=structuredClone(archive.results.sunset);
  rounded.history.at(-1).solar_elevation_deg+=1e-10;
  assert.equal((await validatePacketEvidence(rounded)).results.sunset,rounded);
});
