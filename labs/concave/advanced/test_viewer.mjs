/* Import boundary tests. Fixtures are synthetic schema examples, not physics results. */
import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { number, validateExperiment, validatePacket, validatePacketEvidence, monteCarloCells, solarTrajectory, parametersFromControls } from '../../../demos/atmosphere-lab.mjs';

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

function boundarySpecimen(mode='reference_o2') {
  const value=specimen(),enabled=mode!=='none',transmission=enabled?[Math.exp(-1),1,1]:[1,1,1];
  value.parameters.upper_boundary_screen=mode;
  value.upper_boundary={mode,enabled,diagnostics:enabled?{fixture:'synthetic import contract'}:null,
    final_boundary:enabled?{wavelengths_nm:[...value.grid.wavelengths_nm],boundary_altitude_m:value.grid.z_edges_m.at(-1),
      solar_zenith_deg:90-value.history.at(-1).solar_elevation_deg,optical_depth:[1,0,0],
      transmittance:[...transmission],shadowed:false}:null};
  value.radiation.external_direct_screen={enabled,top_boundary_transmittance:[...transmission]};
  return value;
}

test('adaptive imports bind source tolerance, point count and every source-band bound',()=>{
  const value=specimen(),edges=[120.5,181,200,240,280,300,340,400];
  value.parameters.spectral_grid_policy='source_adaptive';value.parameters.source_relative_tolerance=.01;
  value.source_binding.files_sha256['labs/concave/advanced/data/solar_reference.json']='b'.repeat(64);
  value.diagnostics.solar={source_adaptive_grid:{point_count:3,relative_tolerance:.01,source_file_sha256:'b'.repeat(64),
    all_source_band_bounds_passed:true,atmospheric_convergence_established:false,one_sided_physics_boundaries:true,
    bands:edges.slice(1).map((_,i)=>({interval_nm:edges.slice(i,i+2),reference_energy_W_m2:2,error_upper_bound_W_m2:.01,relative_error_upper_bound:.005}))}};
  assert.equal(validateExperiment(value),value);
  for(const change of [d=>d.point_count=4,d=>d.relative_tolerance=.02,d=>d.source_file_sha256='0'.repeat(64),
    d=>d.atmospheric_convergence_established=true,d=>d.bands.pop(),d=>d.bands[0].error_upper_bound_W_m2=.1]){
    const changed=structuredClone(value);change(changed.diagnostics.solar.source_adaptive_grid);assert.throws(()=>validateExperiment(changed));
  }
  delete value.diagnostics.solar;assert.throws(()=>validateExperiment(value));
});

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

test('moving solar trajectory distinguishes initial controls from the final state', () => {
  assert.match(solarTrajectory(archive.results.twilight), /-4° → -6°/);
  assert.match(solarTrajectory(archive.results.twilight), /конечное состояние/);
  assert.match(solarTrajectory(archive.results.clear), /35°/);
  assert.doesNotMatch(solarTrajectory(archive.results.clear), /→/);
});

test('new physical boundary controls reject unsupported values during import', () => {
  const valid=specimen();Object.assign(valid.parameters,{vertical_refinement:8,surface_altitude_m:0,upper_boundary_screen:'none'});
  assert.equal(validateExperiment(valid),valid);
  for(const change of [p=>p.vertical_refinement=9,p=>p.upper_boundary_screen='unknown',p=>p.upper_boundary_screen='reference_o2',p=>p.surface_altitude_m=213,p=>p.surface_altitude_m=-1,
    p=>Object.assign(p,{surface_altitude_m:3000,cloud_liquid_water_g_m3:.1,cloud_base_m:2000})]){
    const value=specimen();change(value.parameters);assert.throws(()=>validateExperiment(value));
  }
});

test('legacy and explicit boundary modes retain unchanged valid import data', () => {
  for(const value of [specimen(),boundarySpecimen('none'),boundarySpecimen()]){
    const before=structuredClone(value);assert.equal(validateExperiment(value),value);assert.deepEqual(value,before);
  }
});

test('disabled screen rejects active or nonunit radiation evidence', () => {
  for(const change of [v=>v.radiation.external_direct_screen.enabled=true,
    v=>v.radiation.external_direct_screen.top_boundary_transmittance[0]=.5,
    v=>v.radiation.external_direct_screen.top_boundary_transmittance.pop(),
    v=>v.upper_boundary.diagnostics={active:true},
    v=>v.upper_boundary.final_boundary={transmittance:[.5,1,1]}]){
    const value=boundarySpecimen('none');change(value);assert.throws(()=>validateExperiment(value));
  }
});

test('present boundary evidence requires both blocks and nonempty diagnostics', () => {
  for(const mode of ['none','reference_o2'])for(const block of ['upper_boundary','external_direct_screen']){
    const value=boundarySpecimen(mode);delete (block==='upper_boundary'?value:value.radiation)[block];
    assert.throws(()=>validateExperiment(value));
  }
  const value=boundarySpecimen();value.upper_boundary.diagnostics={};
  assert.throws(()=>validateExperiment(value));
});

test('omitted surface altitude retains the sea level default during import', () => {
  const value=specimen();value.grid.z_edges_m[0]=213;
  assert.throws(()=>validateExperiment(value));
  value.parameters.surface_altitude_m=213;assert.equal(validateExperiment(value),value);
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

function controlsFor(parameters) {
  return {'case':parameters.case,'sun-angle':String(parameters.solar_elevation_deg),
    'cloud-water':String(parameters.cloud_liquid_water_g_m3),'aerosol':String(parameters.aerosol_optical_depth_550),
    'duration':String(parameters.duration_s),'streams':String(parameters.n_streams),
    'step':String(parameters.coupling_step_s),'uv-step':String(parameters.uv_step_nm),
    'visible-step':String(parameters.visible_step_nm),'geometry':parameters.geometry,
    'vertical-refinement':String(parameters.vertical_refinement??1),
    'surface-altitude':String(parameters.surface_altitude_m??0),'upper-screen':parameters.upper_boundary_screen??'none',
    'end-angle':parameters.end_solar_elevation_deg==null?'':String(parameters.end_solar_elevation_deg),
    'spectral-grid':parameters.spectral_grid_policy??'legacy',
    'source-tolerance':String(parameters.source_relative_tolerance??.01)};
}

test('form roundtrip preserves fractional values across full numerical API bounds', () => {
  const base={...specimen().parameters,solar_elevation_deg:-89.123456,cloud_liquid_water_g_m3:.789123,
    aerosol_optical_depth_550:2.987654,duration_s:1.75,coupling_step_s:.25,
    uv_step_nm:.6789,visible_step_nm:1.2345,surface_altitude_m:123.456,vertical_refinement:8,
    upper_boundary_screen:'none',end_solar_elevation_deg:89.654321};
  const before=structuredClone(base);
  assert.deepEqual(parametersFromControls(base,controlsFor(base)),base);
  assert.deepEqual(base,before);
  for(const angle of [-90,90]){
    const controls=controlsFor(base);controls['sun-angle']=String(angle);
    assert.equal(parametersFromControls(base,controls).solar_elevation_deg,angle);
  }
});

test('form rejects missing numeric controls and nonfinite or outside-domain values before POST', () => {
  const base=specimen().parameters;
  for(const [id,value] of [['sun-angle',''],['cloud-water',' '],['aerosol','Infinity'],
    ['duration','NaN'],['step','0'],['sun-angle','90.1'],['cloud-water','1.1'],
    ['source-tolerance',''],['source-tolerance','0']]){
    const controls=controlsFor(base);controls['spectral-grid']='source_adaptive';controls[id]=value;
    assert.throws(()=>parametersFromControls(base,controls),id);
  }
});

test('form records adaptive source settings and keeps the original parameter schema in legacy mode', () => {
  const base=specimen().parameters,controls=controlsFor(base);
  controls['spectral-grid']='source_adaptive';controls['source-tolerance']='0.012345';
  const adaptive=parametersFromControls(base,controls);
  assert.equal(adaptive.spectral_grid_policy,'source_adaptive');
  assert.equal(adaptive.source_relative_tolerance,.012345);
  controls['spectral-grid']='legacy';const legacy=parametersFromControls(adaptive,controls);
  assert.ok(!Object.hasOwn(legacy,'spectral_grid_policy'));
  assert.ok(!Object.hasOwn(legacy,'source_relative_tolerance'));
  controls['spectral-grid']='unsupported';assert.throws(()=>parametersFromControls(base,controls));
});

test('HTML numerical controls preserve arbitrary finite precision and full API domains', () => {
  const html=readFileSync(new URL('../../../demos/atmosphere-lab.html',import.meta.url),'utf8');
  for(const [id,minimum,maximum] of [['sun-angle',-90,90],['cloud-water',0,1],['aerosol',0,3],
    ['step',.25,600],['duration',0,3600],['uv-step',.5,20],['visible-step',1,25],['surface-altitude',0,5000]]){
    const input=html.match(new RegExp('<input[^>]*id="'+id+'"[^>]*>'))?.[0];
    assert.ok(input,id);assert.match(input,/type="number"/);assert.match(input,/step="any"/);
    assert.equal(Number(input.match(/min="([^"]+)"/)[1]),minimum);
    assert.equal(Number(input.match(/max="([^"]+)"/)[1]),maximum);
  }
});
