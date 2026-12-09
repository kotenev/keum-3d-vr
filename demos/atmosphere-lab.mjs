/* Native, dependency-free viewer. Physics is computed by the Python solver. */
const SCHEMA = 'keum.atmosphere-experiment.v2';
const GALLERY = 'keum.atmosphere-gallery.v2';
const LABELS = {clear:'Ясный день',overcast:'Солнце за облаком',sunset:'Закат',twilight:'Сумерки',night:'Ночь',airglow:'Свечение после освещения',chemistry:'Эволюция фотохимии'};
const PRESETS = {clear:{},overcast:{cloud_liquid_water_g_m3:.08},sunset:{solar_elevation_deg:3,end_solar_elevation_deg:0,aerosol_optical_depth_550:.18},twilight:{solar_elevation_deg:-4,end_solar_elevation_deg:-6},night:{solar_elevation_deg:-18},airglow:{solar_elevation_deg:-18,preillumination_s:120},chemistry:{solar_elevation_deg:55,duration_s:600}};
const finite = value => typeof value === 'number' && Number.isFinite(value);
const vector = (value, n) => Array.isArray(value) && value.length === n && value.every(finite);
const matrix = (value, n, m) => Array.isArray(value) && value.length === n && value.every(row => vector(row,m));
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const required = (condition, message) => {if(!condition)throw new Error(message);};
const close = (a,b) => finite(a)&&Math.abs(a-b)<=Math.max(1e-12,1e-10*Math.max(Math.abs(a),Math.abs(b)));
const canonical = value => Array.isArray(value)?'['+value.map(canonical).join(',')+']':object(value)?'{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonical(value[key])).join(',')+'}':JSON.stringify(value);
const same = (a,b) => canonical(a)===canonical(b);
const finiteTree = value => {if(typeof value==='number')required(finite(value),'Неконечное число в JSON.');else if(Array.isArray(value))value.forEach(finiteTree);else if(object(value))Object.values(value).forEach(finiteTree);};
const increasing = (a,min=2,max=6000) => Array.isArray(a)&&a.length>=min&&a.length<=max&&a.every((v,i)=>finite(v)&&(i===0||v>a[i-1]));
const nonnegativeMatrix = (a,n,m) => matrix(a,n,m)&&a.every(row=>row.every(v=>v>=0));
const requiredParameters=['case','geometry','solar_elevation_deg','cloud_liquid_water_g_m3','aerosol_optical_depth_550','duration_s','n_streams','coupling_step_s','uv_step_nm','visible_step_nm'];
const parameterBounds={solar_elevation_deg:[-90,90],duration_s:[0,3600],coupling_step_s:[.25,600],preillumination_s:[0,3600],preillumination_elevation_deg:[1,90],uv_step_nm:[.5,20],visible_step_nm:[1,25],surface_altitude_m:[0,5000],surface_albedo:[0,.98],solar_scale:[0,3],eddy_diffusivity_m2_s:[0,1e5],aerosol_optical_depth_550:[0,3],aerosol_angstrom:[0,3],aerosol_single_scattering_albedo:[0,1],aerosol_asymmetry:[-.8,.95],cloud_liquid_water_g_m3:[0,1],cloud_base_m:[0,18000],cloud_thickness_m:[100,10000],droplet_radius_um:[.1,30],chemistry_rtol:[1e-8,1e-3],display_exposure:[.001,100],source_relative_tolerance:[.00001,.1]};
function validateParameters(p){
  required(object(p)&&requiredParameters.every(key=>Object.hasOwn(p,key))&&Object.hasOwn(PRESETS,p.case),'Нет параметров или неизвестный сценарий.');
  const known=new Set([...Object.keys(parameterBounds),'case','geometry','end_solar_elevation_deg','vertical_refinement','n_streams','direct_geometry','temperature_policy','upper_boundary_screen','spectral_grid_policy']);
  required(Object.keys(p).every(key=>known.has(key)),'Неизвестный параметр эксперимента.');
  for(const [key,[lo,hi]] of Object.entries(parameterBounds))if(Object.hasOwn(p,key))required(finite(p[key])&&p[key]>=lo&&p[key]<=hi,'Некорректный параметр '+key);
  required(['exterior','inversion'].includes(p.geometry)&&[2,4,8,16,32].includes(p.n_streams),'Некорректная геометрия или угловая сетка.');
  if(Object.hasOwn(p,'vertical_refinement'))required([1,2,3,4,5,6,7,8].includes(p.vertical_refinement),'Некорректное вертикальное уточнение.');
  if(Object.hasOwn(p,'direct_geometry'))required(['spherical','plane_parallel'].includes(p.direct_geometry),'Неизвестная геометрия прямого луча.');
  if(Object.hasOwn(p,'upper_boundary_screen'))required(['none','reference_o2'].includes(p.upper_boundary_screen),'Неизвестный режим верхней атмосферы.');
  if(Object.hasOwn(p,'spectral_grid_policy'))required(['legacy','source_adaptive'].includes(p.spectral_grid_policy),'Неизвестный режим спектральной сетки.');
  required(!(p.cloud_liquid_water_g_m3>0&&p.cloud_base_m<(p.surface_altitude_m??0)),'Облачный слой ниже поверхности.');
  if(Object.hasOwn(p,'temperature_policy'))required(['clip','raise'].includes(p.temperature_policy),'Неизвестный температурный режим.');
  if(p.end_solar_elevation_deg!==undefined&&p.end_solar_elevation_deg!==null)required(finite(p.end_solar_elevation_deg)&&Math.abs(p.end_solar_elevation_deg)<=90,'Некорректный конечный угол.');
  required(Math.ceil((p.duration_s+(p.preillumination_s??0))/p.coupling_step_s)<=160,'Слишком много шагов связи.');
}
// These controls cover the full API domains; empty strings must never become zero.
export function parametersFromControls(base, controls) {
  required(object(base)&&object(controls),'Нет параметров формы.');
  const fields={solar_elevation_deg:'sun-angle',cloud_liquid_water_g_m3:'cloud-water',
    aerosol_optical_depth_550:'aerosol',duration_s:'duration',n_streams:'streams',
    coupling_step_s:'step',uv_step_nm:'uv-step',visible_step_nm:'visible-step',
    vertical_refinement:'vertical-refinement',surface_altitude_m:'surface-altitude'};
  const result={...base};
  for(const [name,id] of Object.entries(fields)){
    const text=controls[id];
    required(typeof text==='string'&&text.trim()!=='','Заполните числовое поле '+id);
    result[name]=Number(text);
  }
  for(const [name,id] of [['case','case'],['geometry','geometry'],['upper_boundary_screen','upper-screen']])result[name]=controls[id];
  required(typeof controls['end-angle']==='string','Нет конечного угла.');
  result.end_solar_elevation_deg=controls['end-angle'].trim()===''?null:Number(controls['end-angle']);
  const policy=controls['spectral-grid'];
  required(['legacy','source_adaptive'].includes(policy),'Неизвестный режим спектральной сетки.');
  if(policy==='source_adaptive'){
    required(typeof controls['source-tolerance']==='string'&&controls['source-tolerance'].trim()!=='','Заполните допуск источника.');
    result.spectral_grid_policy=policy;
    result.source_relative_tolerance=Number(controls['source-tolerance']);
  }else{
    delete result.spectral_grid_policy;
    delete result.source_relative_tolerance;
  }
  validateParameters(result);
  return result;
}
function validateBinding(binding,expected){
  required(object(binding)&&/^[a-f0-9]{64}$/.test(binding.sha256)&&object(binding.files_sha256)&&Object.keys(binding.files_sha256).length>0,'Нет полной привязки к исходникам.');
  for(const [path,hash] of Object.entries(binding.files_sha256))required(path.length>0&&!path.startsWith('/')&&!path.split('/').includes('..')&&typeof hash==='string'&&/^[a-f0-9]{64}$/.test(hash),'Некорректный путь или SHA-256 исходника.');
  if(expected)required(same(binding,expected),'Смешаны результаты с разными привязками к исходникам.');
}
export function validateExperiment(value) {
  required(object(value)&&value.schema===SCHEMA&&value.status==='completed','Это не завершённый эксперимент atmosphere.v2.');
  finiteTree(value);validateParameters(value.parameters);validateBinding(value.source_binding);
  const w=value.grid?.wavelengths_nm,z=value.grid?.z_edges_m,n=z?.length-1,m=w?.length;
  required(increasing(w)&&increasing(z,2,1000),'Сетка должна быть конечной и возрастающей.');
  required(vector(value.grid.z_centres_m,n)&&value.grid.z_centres_m.every((v,i)=>z[i]<v&&v<z[i+1]),'Некорректные центры слоёв.');
  const r=value.radiation;
  required(object(r),'Нет поля излучения.');
  for(const key of ['direct_down_flux_W_m2_nm','diffuse_down_flux_W_m2_nm'])required(nonnegativeMatrix(r[key],n+1,m),'Некорректный массив спектрального потока.');
  for(const key of ['down_flux_W_m2_nm','up_flux_W_m2_nm','diffuse_up_flux_W_m2_nm','direct_up_flux_W_m2_nm'])if(key in r)required(nonnegativeMatrix(r[key],n+1,m),'Некорректный поток на границах.');
  for(const key of ['actinic_photon_flux_m2_s_nm','direct_actinic_photon_flux_m2_s_nm','absorbed_W_m2_nm','direct_absorbed_W_m2_nm','diffuse_absorbed_W_m2_nm'])if(key in r)required(nonnegativeMatrix(r[key],n,m),'Некорректное поле в слоях.');
  for(const [key,grid] of [['z_edges_m',z],['wavelengths_nm',w]])if(key in r)required(same(r[key],grid),'Сетки излучения и эксперимента различаются.');
  for(const name of ['concentrations_m3','initial_concentrations_m3','photolysis_rates_s1']){
    required(object(value[name])&&Object.keys(value[name]).length>0,'Нет химического поля '+name);
    for(const a of Object.values(value[name]))required(vector(a,n)&&a.every(v=>v>=0),'Неверные концентрации или частоты.');
  }
  required(same(Object.keys(value.initial_concentrations_m3).sort(),Object.keys(value.concentrations_m3).sort()),'Начальный и конечный наборы веществ различаются.');
  required(Array.isArray(value.history)&&value.history.length>0&&value.history.length<=1000,'Нет истории эксперимента.');
  const d=value.diagnostics;
  required(object(d)&&d.source_unchanged_during_run===true,'Исходники менялись во время расчёта или отсутствует диагностика.');
  const adaptive=d.solar?.source_adaptive_grid;
  if((value.parameters.spectral_grid_policy??'legacy')==='source_adaptive'){
    required(object(adaptive)&&Number.isInteger(adaptive.point_count)&&adaptive.point_count===m,'Адаптивная сетка не соответствует использованной сетке.');
    required(finite(value.parameters.source_relative_tolerance)&&close(adaptive.relative_tolerance,value.parameters.source_relative_tolerance),'Допуск источника не соответствует параметрам.');
    required(adaptive.source_file_sha256===value.source_binding.files_sha256['labs/concave/advanced/data/solar_reference.json']&&/^[a-f0-9]{64}$/.test(adaptive.source_file_sha256),'Хеш солнечного источника различается.');
    required(adaptive.all_source_band_bounds_passed===true&&adaptive.atmospheric_convergence_established===false&&adaptive.one_sided_physics_boundaries===true,'Диагностика источника не подтверждает сходимость атмосферы.');
    const edges=[120.5,181,200,240,280,300,340,400];
    required(Array.isArray(adaptive.bands)&&adaptive.bands.length===edges.length-1,'Нет всех диапазонов источника.');
    adaptive.bands.forEach((b,i)=>{
      required(object(b)&&same(b.interval_nm,edges.slice(i,i+2)),'Неверный диапазон источника.');
      const energy=b.reference_energy_W_m2,error=b.error_upper_bound_W_m2,relative=b.relative_error_upper_bound;
      required([energy,error,relative].every(v=>finite(v)&&v>=0)&&error<=value.parameters.source_relative_tolerance*energy+64*Number.EPSILON*Math.max(energy,1e-300)&&close(relative,energy?error/energy:0),'Не выполнена граница погрешности источника.');
    });
  }else required(adaptive==null,'У исходной сетки сохранена адаптивная диагностика.');
  required(object(r.budget)&&object(r.convergence),'Нет бюджета или диагностики переноса.');
  required(r.convergence.n_streams===value.parameters.n_streams,'Угловая диагностика не соответствует параметрам.');
  for(const key of ['quadrature_phase_normalization_correction','maximum_sub_layer_optical_depth'])required(vector(r.convergence[key],m),'Некорректная диагностика сетки.');
  required(object(d.relative_element_column_drift)&&Object.keys(d.relative_element_column_drift).length>0&&Object.values(d.relative_element_column_drift).every(finite)&&finite(d.charge_column_change_m2),'Некорректные бюджеты вещества.');
  required(!('warnings' in value)||(Array.isArray(value.warnings)&&value.warnings.every(v=>typeof v==='string')),'Некорректные предупреждения.');
  const parameters=value.parameters,duration=parameters.duration_s;
  const historyClose=(a,b)=>Math.abs(a-b)<=Math.max(1e-9,1e-10*Math.max(Math.abs(a),Math.abs(b)));
  let previous=-Infinity;
  for(const h of value.history){
    required(object(h)&&['time_s','solar_elevation_deg','surface_direct_W_m2','surface_diffuse_W_m2','diffuse_balance_relative_error'].every(k=>finite(h[k])),'Некорректная история расчёта.');
    required(h.time_s>=0&&h.time_s<=duration,'Время истории вне заявленной длительности.');
    required(h.time_s>previous,'Время истории должно строго возрастать.');previous=h.time_s;
    const end=parameters.end_solar_elevation_deg;
    const elevation=end===null||end===undefined||duration===0?parameters.solar_elevation_deg:parameters.solar_elevation_deg+Math.max(0,Math.min(1,h.time_s/duration))*(end-parameters.solar_elevation_deg);
    required(historyClose(h.solar_elevation_deg,elevation),'Солнечная высота истории не соответствует заданной траектории.');
    required(object(h.species_columns_m2)&&Object.keys(h.species_columns_m2).length>0&&Object.values(h.species_columns_m2).every(v=>finite(v)&&v>=0),'Некорректные столбы веществ.');
    required(object(h.emission_lines)&&Object.values(h.emission_lines).every(v=>object(v)&&finite(v.vertical_R)&&v.vertical_R>=0),'Некорректные линии излучения.');
  }
  required(historyClose(value.history[0].time_s,0)&&historyClose(value.history.at(-1).time_s,duration),'Завершённая история должна содержать начало и конец заявленного опыта.');
  required(close(z[0],parameters.surface_altitude_m??0),'Высота поверхности не соответствует сетке.');
  const screenMode=parameters.upper_boundary_screen??'none';
  if(screenMode!=='none'||'upper_boundary' in value||'external_direct_screen' in r){
    const upper=value.upper_boundary,used=r.external_direct_screen;
    required(object(upper)&&upper.mode===screenMode&&upper.enabled===(screenMode!=='none'),'Верхняя граница не соответствует параметрам.');
    required(object(used)&&used.enabled===(screenMode!=='none'),'Режим экрана в расчёте не соответствует параметрам.');
    required(vector(used.top_boundary_transmittance,m)&&used.top_boundary_transmittance.every(v=>v>=0&&v<=1),'Некорректное использованное пропускание верхней атмосферы.');
    if(screenMode!=='none'){
      const boundary=upper.final_boundary;
      required(object(upper.diagnostics)&&Object.keys(upper.diagnostics).length>0&&object(boundary)&&same(boundary.wavelengths_nm,w),'Нет спектральных данных верхнего экрана.');
      required(close(boundary.boundary_altitude_m,z.at(-1))&&historyClose(boundary.solar_zenith_deg,90-value.history.at(-1).solar_elevation_deg),'Геометрия верхнего экрана не соответствует опыту.');
      required(vector(boundary.optical_depth,m)&&boundary.optical_depth.every(v=>v>=0)&&vector(boundary.transmittance,m)&&boundary.transmittance.every(v=>v>=0&&v<=1)&&typeof boundary.shadowed==='boolean','Некорректное пропускание верхнего экрана.');
      required(boundary.transmittance.every((v,i)=>close(v,boundary.shadowed?0:Math.exp(-boundary.optical_depth[i]))),'Пропускание не соответствует оптической толщине.');
      required(used.top_boundary_transmittance.every((v,i)=>close(v,boundary.transmittance[i])),'Расчёт использовал другое пропускание верхней атмосферы.');
    }else{
      required(upper.diagnostics==null&&upper.final_boundary==null,'У выключенного экрана сохранена активная диагностика.');
      required(used.top_boundary_transmittance.every(v=>close(v,1)),'Выключенный экран не может ослаблять прямой свет.');
    }
  }
  required(vector(value.display?.srgb,3)&&value.display.srgb.every(v=>v>=0&&v<=1),'Некорректное представление цвета.');
  return value;
}
function validateComponents(c,binding){
  required(object(c)&&c.schema==='keum.atmosphere-components.v1','Некорректная схема пространственных моделей.');
  finiteTree(c);validateBinding(c.source_binding,binding);
  for(const key of ['source_unchanged_during_run','source_unchanged_during_calculation'])if(key in c)required(c[key]===true,'Исходники пространственного опыта менялись.');
  if('status' in c)required(c.status==='completed','Пространственный расчёт не завершён.');
  const cloud=c.clouds;
  required(object(cloud)&&increasing(cloud.x_m,1)&&increasing(cloud.z_m,1)&&cloud.array_order==='[z][x]','Некорректная облачная сетка.');
  const rows=cloud.z_m.length,cols=cloud.x_m.length;
  required(rows*cols<=100000&&Array.isArray(cloud.frames)&&cloud.frames.length>0&&cloud.frames.length<=200,'Некорректные облачные кадры.');
  let previous=-Infinity;
  for(const f of cloud.frames){required(object(f)&&finite(f.time_s)&&f.time_s>=0&&f.time_s>previous,'Некорректное время облачного кадра.');previous=f.time_s;for(const key of ['water_slice_kg_m3','direct_transmission'])required(nonnegativeMatrix(f[key],rows,cols),'Некорректное облачное поле.');required(f.direct_transmission.every(row=>row.every(v=>v<=1)),'Пропускание облака вне [0,1].');}
  const ray=c.refraction,n=ray?.distance_m?.length;
  required(object(ray)&&n>=2&&n<=100000&&['distance_m','height_m','straight_height_m'].every(k=>vector(ray[k],n)),'Некорректная траектория луча.');
  const ion=c.ionosphere;
  required(object(ion)&&increasing(ion.z_m)&&vector(ion.concentrations_m3?.e,ion.z_m.length)&&ion.concentrations_m3.e.every(v=>v>=0),'Некорректная ионосфера.');
  const mc=c.monte_carlo;
  required(object(mc)&&increasing(mc.x_m,1)&&increasing(mc.z_m,1)&&mc.array_order==='[z][x]','Некорректная сетка Монте-Карло.');
  const nz=mc.z_m.length,nx=mc.x_m.length;
  required(nx*nz<=100000,'Слишком большая сетка Монте-Карло.');
  for(const key of ['actinic_xz_photons_m2_s_nm','standard_error_xz','relative_standard_error_xz'])required(nonnegativeMatrix(mc[key],nz,nx),'Некорректное поле или ошибка Монте-Карло.');
  const mask=mc.sampled_mask_xz;
  required(Array.isArray(mask)&&mask.length===nz&&mask.every(row=>Array.isArray(row)&&row.length===nx&&row.every(v=>typeof v==='boolean')),'Некорректная маска посещённых ячеек.');
  const sampled=[];
  for(let j=0;j<nz;j++)for(let i=0;i<nx;i++){
    const flux=mc.actinic_xz_photons_m2_s_nm[j][i],error=mc.standard_error_xz[j][i],relative=mc.relative_standard_error_xz[j][i];
    required(mask[j][i]===(flux>0),'Маска не соответствует оценке потока.');
    if(mask[j][i]){required(close(relative,error/flux),'Относительная ошибка не соответствует стандартной ошибке.');sampled.push(relative);}
    else required(error===0&&relative===0,'Непосещённая ячейка имеет несовместимые оценки.');
  }
  const s=mc.summary;required(object(s)&&Number.isInteger(s.n_packets)&&s.n_packets>0,'Нет числа историй Монте-Карло.');
  required(s.unvisited_voxels===nx*nz-sampled.length&&close(s.sampled_voxel_fraction,sampled.length/(nx*nz)),'Статистика посещений не соответствует маске.');
  sampled.sort((a,b)=>a-b);const mid=Math.floor(sampled.length/2),median=sampled.length?(sampled.length%2?sampled[mid]:(sampled[mid-1]+sampled[mid])/2):null;
  required(median===null?s.median_relative_standard_error_sampled===null:close(s.median_relative_standard_error_sampled,median),'Медианная ошибка не соответствует ячейкам.');
}
function validateRefinement(value,binding){
  required(object(value)&&value.schema==='keum.atmosphere-refinement.v1','Некорректная схема исследования уточнения.');
  finiteTree(value);validateBinding(value.source_binding,binding);required(value.source_unchanged_during_study===true,'Исходники менялись во время уточнения.');
  const variants={baseline:{},time_step_half:{coupling_step_s:.5},spectral_step_half:{uv_step_nm:.5,visible_step_nm:.5},angular_double:{n_streams:2},vertical_double:{vertical_refinement:2}};
  const runs=value.runs,metricNames=['surface_direct_W_m2','surface_diffuse_W_m2','O3_column_m2','O1D_column_m2','red_6300_R'].sort();
  required(object(runs)&&same(Object.keys(runs).sort(),Object.keys(variants).sort())&&object(runs.baseline),'Нужны базовый опыт и четыре уточнения.');
  validateParameters(runs.baseline.parameters);const base=runs.baseline.parameters;
  for(const [name,run] of Object.entries(runs)){
    required(object(run)&&run.source_unchanged_during_run===true,'Расчёт уточнения прерван изменением исходников.');validateParameters(run.parameters);
    const expected={...base};for(const [key,factor] of Object.entries(variants[name]))expected[key]=(base[key]??(key==='vertical_refinement'?1:undefined))*factor;
    required(same(run.parameters,expected),'Метка уточнения не соответствует параметрам.');
    for(const key of ['wall_seconds','maximum_atom_relative_drift'])required(finite(run[key])&&run[key]>=0,'Некорректная диагностика уточнения.');
    required(finite(run.diffuse_relative_balance_error),'Некорректный баланс уточнения.');
    for(const key of ['metrics','relative_change_from_baseline'])required(object(run[key])&&same(Object.keys(run[key]).sort(),metricNames)&&Object.values(run[key]).every(v=>finite(v)&&(key!=='metrics'||v>=0)),'Неполные метрики уточнения.');
  }
  for(const run of Object.values(runs))for(const [key,v] of Object.entries(run.metrics)){const b=runs.baseline.metrics[key];required(close(run.relative_change_from_baseline[key],(v-b)/Math.max(Math.abs(v),Math.abs(b),1e-30)),'Изменение от базового опыта не соответствует метрикам.');}
}
// Synchronous shape checks are also useful to callers. Installing data always
// uses validatePacketEvidence below, including cryptographic integrity checks.
export function validatePacket(value) {
  if(value?.schema===SCHEMA){validateExperiment(value);return {schema:GALLERY,results:{[value.parameters.case]:value}};}
  required(object(value)&&value.schema===GALLERY&&object(value.results),'Ожидается эксперимент или галерея atmosphere.v2.');
  const entries=Object.entries(value.results);required(entries.length>0&&entries.length<=30,'Нужно от 1 до 30 экспериментов.');
  let binding;
  for(const [caseName,experiment] of entries){validateExperiment(experiment);required(caseName===experiment.parameters.case,'Ключ галереи не соответствует сценарию.');validateBinding(experiment.source_binding,binding);binding??=experiment.source_binding;}
  if('components' in value)validateComponents(value.components,binding);
  if('validation' in value){required(object(value.validation),'Некорректные отчёты проверки.');if('coupled' in value.validation)validateRefinement(value.validation.coupled,binding);if('disort' in value.validation){const d=value.validation.disort;required(object(d)&&d.reference?.package==='PythonicDISORT'&&d.reference.version==='1.9'&&d.reference.n_streams===64,'Неизвестное историческое свидетельство DISORT.');finiteTree(d);}}
  return value;
}
async function sha256(text){
  required(globalThis.crypto?.subtle,'Проверка SHA-256 требует file://, localhost или HTTPS.');
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),v=>v.toString(16).padStart(2,'0')).join('');
}
export async function validatePacketEvidence(value){
  const packet=validatePacket(value),binding=Object.values(packet.results)[0].source_binding;
  // Match Python json.dumps(sort_keys=True,separators=(',',':'),ensure_ascii=True).
  const manifest=canonical(binding.files_sha256).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
  required(await sha256(manifest)===binding.sha256,'SHA-256 не соответствует полному списку исходников.');
  if(packet.validation?.disort)required(await sha256(canonical(packet.validation.disort))==='69858a314f8701eb53649225b65951ea688d644c2afb5d88147dd411e1744553','DISORT не соответствует архивному сравнению PythonicDISORT 1.9.');
  return packet;
}

// Display classifications use the stored estimate, RSE and visitation mask.
// A zero sample in an unvisited cell is never presented as zero uncertainty.
export function monteCarloCells(mc, mode='flux'){
  required(['flux','relative_error'].includes(mode),'Неизвестный режим карты.');
  return mc.actinic_xz_photons_m2_s_nm.map((row,j)=>row.map((flux,i)=>({
    sampled:mc.sampled_mask_xz[j][i],
    value:mc.sampled_mask_xz[j][i]?(mode==='relative_error'?100*mc.relative_standard_error_xz[j][i]:flux):null,
    relativeError:mc.sampled_mask_xz[j][i]?mc.relative_standard_error_xz[j][i]:null,
  })));
}
export function number(value, digits=3) {
  if(!finite(value)) return '—';
  if(value===0) return '0';
  if(Math.abs(value)<.001||Math.abs(value)>=1e5) return value.toExponential(2).replace('e+','e');
  return new Intl.NumberFormat('ru-RU',{maximumSignificantDigits:digits}).format(value);
}

export function solarTrajectory(value){
  const p=value.parameters,h=value.history.at(-1),start=p.solar_elevation_deg,finish=h.solar_elevation_deg;
  return start===finish?`Солнце ${number(finish)}° · ${number(p.duration_s)} с эволюции`:`Солнце ${number(start)}° → ${number(finish)}° за ${number(p.duration_s)} с; показано конечное состояние`;
}

const colours={direct:'#c75027',diffuse:'#138184',initial:'#a3b1ad',green:'#34856b',red:'#bd4d46'};

function initialize() {
  const $=id=>document.getElementById(id);
  let packet=null,current=null,selectionParameters={},live=false,busy=false,dirty=false,frameTimer=null;
  const make=(tag,attrs={},text=null)=>{const n=document.createElement(tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text!==null)n.textContent=text;return n;};
  const svg=(tag,attrs={},text=null)=>{const n=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);if(text!==null)n.textContent=text;return n;};
  const notice=(message,error=false)=>{const el=$('notice');el.textContent=message;el.hidden=!message;el.classList.toggle('error',error);};
  function chart(id,series,{xLabel='',yLabel='',logX=false,logY=false,height=300,xRange,yRange}={}) {
    const root=$(id);root.replaceChildren();root.setAttribute('viewBox',`0 0 760 ${height}`);
    const tx=x=>logX?Math.log10(x):x,ty=y=>logY?Math.log10(y):y;
    const valid=s=>s.x.map((x,i)=>[x,s.y[i]]).filter(([x,y])=>finite(x)&&finite(y)&&(!logX||x>0)&&(!logY||y>0));
    const data=series.map(s=>({...s,points:valid(s)}));const all=data.flatMap(s=>s.points);
    if(!all.length){root.append(svg('text',{x:380,y:height/2,'text-anchor':'middle',class:'chart-empty'},'Нет ненулевых значений в этом режиме'));return;}
    let xmin=xRange?tx(xRange[0]):Math.min(...all.map(p=>tx(p[0]))),xmax=xRange?tx(xRange[1]):Math.max(...all.map(p=>tx(p[0])));
    let ymin=yRange?ty(yRange[0]):Math.min(...all.map(p=>ty(p[1]))),ymax=yRange?ty(yRange[1]):Math.max(...all.map(p=>ty(p[1])));
    if(xmin===xmax){xmin-=.5;xmax+=.5;}if(ymin===ymax){if(!logY)ymin=Math.min(0,ymin);ymax=ymin+Math.max(1,Math.abs(ymax)*.1);}
    if(!logY&&!yRange&&ymin>=0){ymin=0;ymax*=1.08;}
    const left=65,right=20,top=22,bottom=44,W=760-left-right,H=height-top-bottom;
    const px=x=>left+(tx(x)-xmin)/(xmax-xmin)*W,py=y=>top+H-(ty(y)-ymin)/(ymax-ymin)*H;
    for(let i=0;i<=4;i++){
      const xf=xmin+(xmax-xmin)*i/4,yf=ymin+(ymax-ymin)*i/4;
      const x=left+W*i/4,y=top+H-H*i/4;
      root.append(svg('line',{x1:left,x2:760-right,y1:y,y2:y,class:'grid-line'}),svg('text',{x:left-9,y:y+3,'text-anchor':'end'},number(logY?10**yf:yf,3)),svg('text',{x,y:height-24,'text-anchor':'middle'},number(logX?10**xf:xf,3)));
    }
    root.append(svg('text',{x:760-right,y:height-7,'text-anchor':'end',class:'axis-title'},xLabel),svg('text',{x:left,y:12,class:'axis-title'},yLabel));
    for(const s of data){if(!s.points.length)continue;const path=s.points.map(([x,y],i)=>`${i?'L':'M'}${px(x).toFixed(2)},${py(y).toFixed(2)}`).join(' ');const p=svg('path',{d:path,fill:'none',stroke:s.colour||colours.diffuse,'stroke-width':s.dash?1.8:2.1,'stroke-linejoin':'round','stroke-linecap':'round'});if(s.dash)p.setAttribute('stroke-dasharray','5 4');p.append(svg('title',{},s.label||''));root.append(p);if(s.points.length===1){const [x,y]=s.points[0];root.append(svg('circle',{cx:px(x),cy:py(y),r:3,fill:s.colour||colours.diffuse}));}}
  }
  function table(id,headings,rows){const t=make('table'),h=make('thead'),tr=make('tr');headings.forEach(v=>tr.append(make('th',{},v)));h.append(tr);t.append(h);const b=make('tbody');rows.forEach(row=>{const tr=make('tr');row.forEach(v=>tr.append(make('td',{},String(v))));b.append(tr);});t.append(b);$(id).replaceChildren(t);}
  function setSelect(id,values,preferred){const el=$(id),old=el.value;el.replaceChildren();values.forEach(v=>el.append(make('option',{value:v},v)));el.value=values.includes(old)?old:values.includes(preferred)?preferred:values[0];}
  function setControls(params){selectionParameters={...params};$('sun-angle').value=params.solar_elevation_deg;$('cloud-water').value=params.cloud_liquid_water_g_m3;$('aerosol').value=params.aerosol_optical_depth_550;$('duration').value=params.duration_s;$('streams').value=params.n_streams;$('step').value=params.coupling_step_s;$('uv-step').value=params.uv_step_nm;$('visible-step').value=params.visible_step_nm;$('geometry').value=params.geometry;$('end-angle').value=params.end_solar_elevation_deg??'';$('vertical-refinement').value=params.vertical_refinement??1;$('surface-altitude').value=params.surface_altitude_m??0;$('upper-screen').value=params.upper_boundary_screen??'none';$('spectral-grid').value=params.spectral_grid_policy??'legacy';$('source-tolerance').value=params.source_relative_tolerance??.01;controlLabels();dirty=false;}
  function controlLabels(){$('sun-output').textContent=$('sun-angle').value+'°';$('cloud-output').textContent=$('cloud-water').value;$('aerosol-output').textContent=$('aerosol').value;}
  function markDirty(){controlLabels();dirty=true;$('compute-note').textContent=live?'Параметры изменены. Нажмите «Рассчитать», чтобы обновить результат.':'Параметры изменены; показан прежний сохранённый результат. Новый расчёт доступен через локальный Python-сервер.';}
  function chemistryCharts(){if(!current)return;const inverted=current.parameters.geometry==='inversion',R=6371000,z=current.grid.z_centres_m.map(v=>(inverted?R-R*R/(R+v):v)/1000),yLabel=inverted?'инверсная глубина от стенки, км':'высота, км',s=$('species').value,j=$('photolysis').value;
    chart('chemistry-chart',[{x:current.initial_concentrations_m3[s]||[],y:z,colour:colours.initial,dash:true,label:'Начальный состав'},{x:current.concentrations_m3[s]||[],y:z,colour:colours.diffuse,label:s}],{xLabel:'концентрация, м⁻³ · логарифмическая шкала',yLabel,logX:true});
    chart('photolysis-chart',[{x:current.photolysis_rates_s1[j]||[],y:z}],{xLabel:'J, с⁻¹ · логарифмическая шкала',yLabel,logX:true,height:260});
    const h=current.history;chart('emission-chart',[{x:h.map(x=>x.time_s),y:h.map(x=>x.emission_lines?.A_5577?.vertical_R||0),colour:colours.green},{x:h.map(x=>x.time_s),y:h.map(x=>x.emission_lines?.A_6300?.vertical_R||0),colour:colours.red}],{xLabel:'время, с',yLabel:'Рэлей',logY:true,height:260});
  }
  function renderChecks(){const d=current.diagnostics,b=current.radiation.budget,conv=current.radiation.convergence,h=current.history.at(-1),rows=[];
    for(const [name,value] of Object.entries(d.relative_element_column_drift||{}))rows.push([`Атомы ${name}`,number(value), 'относительное изменение всей колонки']);
    rows.push(['Суммарный заряд',number(d.charge_column_change_m2),'изменение элементарных зарядов / м²'],['Диффузное излучение',number(h.diffuse_balance_relative_error),'относительная невязка источники − выход − поглощение']);table('budget-table',['Величина','Остаток','Как определён'],rows);
    const dt=[['Поверхность',`${current.parameters.surface_altitude_m??0} м над уровнем моря`],['Верхняя атмосфера',(current.parameters.upper_boundary_screen??'none')==='reference_o2'?'Опорное поглощение O₂, 100–500 км; остальные процессы не включены':'Без внешнего экранирования'],['Временной шаг связи',`${current.parameters.coupling_step_s} с`],['Представление источника',(current.parameters.spectral_grid_policy??'legacy')==='source_adaptive'?`Адаптивные узлы, допуск ${current.parameters.source_relative_tolerance}`:'Исходная сетка'],['Сетка',`${current.grid.wavelengths_nm.length} длин волн × ${current.grid.z_centres_m.length} слоёв × ${conv.n_streams} направлений`],['Геометрия',`${conv.direct_geometry} / ${conv.diffuse_geometry}`],['Баланс излучения',b.scope||'Отдельный баланс диффузных источников.'],['Угловая нормировка',number(Math.max(...(conv.quadrature_phase_normalization_correction||[0])))],['Макс. толщина подслоя',number(Math.max(...(conv.maximum_sub_layer_optical_depth||[0])))],['Сходимость этого опыта',d.resolution_convergence_tested?'Проверена отдельным уточнением':'Не подтверждается одним решением; см. отдельный отчёт уточнения.'],['SHA-256 набора исходников',current.source_binding.sha256],['Наблюдательная проверка',d.observational_validation?'Есть':'Не выполнена; это вычислительный эксперимент.']];
    const dl=$('resolution-details');dl.replaceChildren();for(const [k,v] of dt)dl.append(make('dt',{},k),make('dd',{},v));
    const w=$('warnings');w.replaceChildren();for(const item of ['Температура и фоновая плотность заданы по AFGL. Начальные условия не означают химического равновесия.','Нейтральная колонка: 120.5–830 нм и 0–100 км. Ионосфера рассчитывается отдельно, без полной энергетики плазмы.','В температурном режиме clip коэффициенты вне проверенного диапазона берутся на его границе. Точные записи сохранены в JSON.','Одномерный диффузный решатель использует сферический прямой луч как объёмный источник. При сумерках это не замкнутый глобальный поток через плоскую колонку.','Сильный пик Ми требует уточнения по углу. Хороший баланс энергии сам по себе не доказывает угловую точность.','Полная химия всех примесей, полос OH(v), гетерогенных реакций и всей погоды не заявлена.',...(current.warnings||[])])w.append(make('li',{},item));
    const report=packet?.validation?.disort;$('validation-table').replaceChildren();
    if(report){$('validation-context').textContent='Архивное сравнение с PythonicDISORT 1.9: аналитические пределы и многократное рассеяние с уточнением сеток. Идентичность полного отчёта проверена; это не новый запуск DISORT для текущей галереи и не наблюдательная проверка.';const cases=report.cases||report.results||[];const items=Array.isArray(cases)?cases:Object.values(cases);table('validation-table',['Случай','Результат'],items.map(v=>[v?.input?.name||v?.name||v?.case||'Сравнение',v?.passed===true||v?.status==='passed'?'Пройдено':'См. полный протокол']));}else $('validation-context').textContent='Отдельные отчёты численной проверки находятся в labs/concave/advanced/validation. Для импортированного опыта внешний отчёт может отсутствовать.';
  }
  function render(){if(!current)return;const p=current.parameters,h=current.history.at(-1),w=current.grid.wavelengths_nm;
    $('result-title').textContent=LABELS[p.case]||p.case;$('result-context').textContent=`Рассчитано: ${solarTrajectory(current)}${p.preillumination_s?` после ${number(p.preillumination_s)} с освещения`:''} · ${w.length} длин волн · ${current.grid.z_centres_m.length} слоёв.`;
    $('metric-direct').textContent=number(h.surface_direct_W_m2);$('metric-diffuse').textContent=number(h.surface_diffuse_W_m2);$('metric-red').textContent=number(h.emission_lines?.A_6300?.vertical_R);$('metric-atoms').textContent=number(Math.max(...Object.values(current.diagnostics.relative_element_column_drift||{}).map(Math.abs)));
    const rgb=current.display?.srgb;if(vector(rgb,3))$('colour-swatch').style.background=`rgb(${rgb.map(v=>Math.round(Math.max(0,Math.min(1,v))*255)).join(',')})`;
    chart('spectrum-chart',[{x:w,y:current.radiation.direct_down_flux_W_m2_nm[0],colour:colours.direct,label:'Прямой свет'},{x:w,y:current.radiation.diffuse_down_flux_W_m2_nm[0],colour:colours.diffuse,label:'Рассеянный свет'}],{xLabel:'длина волны, нм',yLabel:'Вт / (м² · нм)'});
    const explanations={overcast:'Облако подавляет прямой луч, но многократно рассеянные фотоны продолжают освещать поверхность. Химическое излучение вычисляется отдельно из населённостей возбуждённых состояний.',sunset:'Увеличение оптического пути изменяет спектр прямого и рассеянного света. Цвет и интенсивность получаются из спектральных коэффициентов; декоративный красный фильтр не используется.',twilight:'Поверхность уже находится в геометрической тени, а часть верхних слоёв ещё освещена. Сферическая геометрия прямых лучей задаёт этот высотный источник.',night:'При заданном положении Солнца колонка закрыта телом Земли. Фотоны солнечного происхождения исчезают; собственное излучение возможно только при населённых возбуждённых состояниях.',airglow:'Перед ночной стадией химическая сеть прошла освещение. После выключения солнечного источника вычисляются рекомбинация, тушение и релаксация; свечение не задаётся постоянной яркостью.'};$('physical-explanation').textContent=explanations[p.case]||'Молекулы и частицы поглощают и рассеивают свет. Актинный спектр определяет частоты реакций; новый состав меняет оптические свойства на следующем шаге связи.';
    setSelect('species',Object.keys(current.concentrations_m3),'O3');setSelect('photolysis',Object.keys(current.photolysis_rates_s1),'J_O3_O1D');chemistryCharts();renderChecks();$('export-button').disabled=false;$('compute-note').textContent=live?'Можно изменить параметры и выполнить новый расчёт.':'Показан завершённый расчёт. Для новых параметров включите локальный Python-сервер.';
  }
  function selectCase(name){const result=packet?.results[name];if(!result){notice('Для этого сценария ещё нет результата. Запустите расчёт или импортируйте JSON.');if(live){$('case').value=name;setControls({...selectionParameters,case:name,solar_elevation_deg:35,end_solar_elevation_deg:null,cloud_liquid_water_g_m3:0,aerosol_optical_depth_550:.05,preillumination_s:0,...PRESETS[name]});markDirty();}return;}notice('');current=result;setControls(current.parameters);render();}
  async function install(value){const checked=await validatePacketEvidence(value);packet=checked;const keys=Object.keys(packet.results),select=$('case');for(const key of keys)if(![...select.options].some(o=>o.value===key))select.append(make('option',{value:key},packet.labels?.[key]||key));for(const option of select.options)option.disabled=!live&&!keys.includes(option.value);const key=keys.includes(select.value)?select.value:keys[0];select.value=key;selectCase(key);renderComponents();}
  function renderComponents(){const c=packet?.components;for(const id of ['ionosphere-chart','refraction-chart'])$(id).replaceChildren();for(const id of ['cloud-canvas','mc-canvas']){const el=$(id);el.getContext('2d').clearRect(0,0,el.width,el.height);}for(const id of ['ionosphere-context','moisture-context','mc-context','cloud-context','refraction-context'])$(id).textContent='Этот импорт не содержит отдельного пространственного / ионосферного опыта.';if(frameTimer){clearInterval(frameTimer);frameTimer=null;$('cloud-play').textContent='▶ Проиграть';}$('mc-view').disabled=!c?.monte_carlo;$('mc-statistics').textContent='';$('mc-legend').hidden=!c?.monte_carlo;if(!c)return;const ion=c.ionosphere;if(ion){const z=ion.z_m.map(v=>v/1000),e=ion.concentrations_m3.e||ion.concentrations_m3.electron||[];chart('ionosphere-chart',[{x:e,y:z,colour:colours.diffuse}],{xLabel:'электроны, м⁻³ · логарифмическая шкала',yLabel:'высота, км',logX:true,height:260});$('ionosphere-context').textContent=`Отдельный опыт EUVAC/MSIS. Максимум ne: ${number(Math.max(...e))} м⁻³. Температуры нейтрального газа, ионов и электронов заданы явно; яркость зависит от границ применимости тушения.`;}
    if(c.moisture)$('moisture-context').textContent=c.moisture.description||'Конденсация и испарение рассчитаны с сохранением воды и влажной энтальпии. Численные остатки находятся в JSON.';
    if(c.refraction){const r=c.refraction;chart('refraction-chart',[{x:r.distance_m.map(v=>v/1000),y:r.straight_height_m.map(v=>v/1000),colour:colours.initial,dash:true},{x:r.distance_m.map(v=>v/1000),y:r.height_m.map(v=>v/1000),colour:colours.direct}],{xLabel:'дальность, км',yLabel:'высота, км',height:260});$('refraction-context').textContent=r.description||'Преломлённый луч и прямолинейное сравнение. Это отдельное решение эйконала; оно не подменяет прямые лучи в остальных модулях.';}
    const mc=c.monte_carlo;if(mc){$('mc-context').textContent=mc.description||`Вычислено ${number(mc.summary?.n_packets,5)} историй фотонов. Медианная относительная стандартная ошибка посещённых ячеек: ${finite(mc.summary?.median_relative_standard_error_sampled)?number(100*mc.summary.median_relative_standard_error_sampled)+'%':'не определена'}. Поле усреднено по 4 км в направлении y; рассеяние, поглощение и Стокс рассчитаны в 3D.`;drawMC();}
    if(c.clouds?.frames){$('cloud-frame').max=c.clouds.frames.length-1;$('cloud-context').textContent=c.clouds.description||'Пассивная адвекция облачной воды при заданном ветре. Освещённость получена трассировкой через текущее поле.';drawCloud();}
  }
  function drawCloud(){const c=packet?.components?.clouds;if(!c?.frames?.length)return;const index=Number($('cloud-frame').value),f=c.frames[Math.min(index,c.frames.length-1)],canvas=$('cloud-canvas'),ctx=canvas.getContext('2d');const W=canvas.width,H=canvas.height;ctx.fillStyle='#15333c';ctx.fillRect(0,0,W,H);const fields=[f.water_slice_kg_m3,f.direct_transmission];const names=['ОБЛАЧНАЯ ВОДА','ПРЯМОЕ ОСВЕЩЕНИЕ'];for(let k=0;k<2;k++){const a=fields[k];if(!Array.isArray(a)||!a.length)continue;const rows=a.length,cols=a[0].length;const max=k===1?1:Math.max(...a.flat(),1e-12);const L=25+k*W/2,T=46,CW=W/2-47,CH=H-78;for(let j=0;j<rows;j++)for(let i=0;i<cols;i++){const v=Math.max(0,Math.min(1,a[j][i]/max));ctx.fillStyle=k===0?`rgb(${23+v*201},${55+v*177},${64+v*170})`:`rgb(${27+v*214},${53+v*129},${61+v*41})`;ctx.fillRect(L+i*CW/cols,T+(rows-1-j)*CH/rows,CW/cols+.5,CH/rows+.5);}ctx.font='12px system-ui';ctx.fillStyle='#bfd0d4';ctx.fillText(names[k],L,25);ctx.fillStyle='#8faab3';ctx.font='10px system-ui';ctx.fillText('проекция x–z · среднее по y · высота ↑',L,H-13);}$('frame-output').textContent=number(f.time_s)+' с';}
  function drawMC(){
    const mc=packet?.components?.monte_carlo;if(!mc)return;
    const mode=$('mc-view').value,cells=monteCarloCells(mc,mode),canvas=$('mc-canvas'),ctx=canvas.getContext('2d');
    const W=canvas.width,H=canvas.height,rows=cells.length,cols=cells[0].length,left=40,top=35,cw=W-65,ch=H-65;
    const sampled=cells.flat().filter(c=>c.sampled),values=sampled.map(c=>c.value),isError=mode==='relative_error';
    const lo=values.length?(isError?0:Math.log10(Math.min(...values))):0,hi=values.length?(isError?100:Math.log10(Math.max(...values))):1;
    ctx.fillStyle='#102c36';ctx.fillRect(0,0,W,H);canvas.dataset.mode=mode;
    for(let j=0;j<rows;j++)for(let i=0;i<cols;i++){
      const cell=cells[j][i],x=left+i*cw/cols,y=top+(rows-1-j)*ch/rows,width=cw/cols+.5,height=ch/rows+.5;
      if(!cell.sampled){
        ctx.fillStyle='#40535c';ctx.fillRect(x,y,width,height);ctx.save();ctx.beginPath();ctx.rect(x,y,width,height);ctx.clip();ctx.strokeStyle='#a8b8bf';ctx.lineWidth=1;
        for(let d=-height;d<width;d+=8){ctx.beginPath();ctx.moveTo(x+d,y+height);ctx.lineTo(x+d+height,y);ctx.stroke();}ctx.restore();
      }else{
        const q=Math.max(0,Math.min(1,isError?cell.value/100:(Math.log10(cell.value)-lo)/Math.max(1e-9,hi-lo)));
        ctx.fillStyle=isError?`rgb(${38+q*194},${151-q*80},${145-q*90})`:`rgb(${36+q*216},${74+q*133},${96-q*22})`;ctx.fillRect(x,y,width,height);
      }
    }
    ctx.font='11px system-ui';ctx.fillStyle='#bdd2d8';
    ctx.fillText(isError?'Относительная стандартная ошибка: 0 … 100%; ≥100% — насыщенный красный':values.length?`Φ: ${number(10**lo)} … ${number(10**hi)} фотонов / (м² · с · нм)`:'Нет посещённых ячеек: оценка освещённости не получена',left,19);
    ctx.fillText('проекция x–z · среднее по y · штриховка: нет траекторий',left,H-11);
    $('mc-scale-label').textContent=isError?'Относительная стандартная ошибка, %':'Актинный поток, логарифмическая шкала';
    $('mc-colour-key').classList.toggle('uncertainty',isError);
    $('mc-range-label').textContent=isError?`0–100%; максимум среди посещённых ячеек ${values.length?number(Math.max(...values))+'%':'не определён'}`:values.length?`${number(10**lo)}–${number(10**hi)} фотонов / (м² · с · нм)`:'Нет оценки потока';
    $('mc-statistics').textContent=`Посещено ${sampled.length} из ${rows*cols} ячеек; без траекторий: ${rows*cols-sampled.length}. Историй фотонов: ${number(mc.summary.n_packets,6)}. Медианная относительная стандартная ошибка посещённых ячеек: ${sampled.length?number(100*mc.summary.median_relative_standard_error_sampled)+'%':'не определена'}.`;
    canvas.setAttribute('aria-label',`${isError?'Карта относительной стандартной ошибки':'Карта актинного потока'}. ${$('mc-statistics').textContent} Непосещённые ячейки показаны штриховкой.`);
  }
  async function compute(){if(!live||busy)return;busy=true;$('compute-button').disabled=true;$('progress').hidden=false;notice('');try{const ids=['case','sun-angle','cloud-water','aerosol','duration','streams','step','uv-step','visible-step','geometry','vertical-refinement','surface-altitude','upper-screen','end-angle','spectral-grid','source-tolerance'],p=parametersFromControls(selectionParameters,Object.fromEntries(ids.map(id=>[id,$(id).value])));const response=await fetch('/api/atmosphere/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({parameters:p})});const job=await response.json();if(!response.ok)throw new Error(job.error||'Не удалось начать расчёт');let result;for(;;){await new Promise(resolve=>setTimeout(resolve,700));const statusResponse=await fetch('/api/atmosphere/jobs/'+encodeURIComponent(job.id));const status=await statusResponse.json();if(!statusResponse.ok)throw new Error(status.error||'Задание недоступно');$('progress').value=status.progress?.fraction||0;$('compute-note').textContent=status.progress?.message||status.status;if(status.status==='failed')throw new Error(status.error?.message||'Ошибка решателя');if(status.status==='completed'){const checked=await validatePacketEvidence(status.result);result=Object.values(checked.results)[0];break;}}
      if(!packet||!same(Object.values(packet.results)[0]?.source_binding,result.source_binding)){packet={schema:GALLERY,results:{}};renderComponents();}packet.results[result.parameters.case]=result;current=result;setControls(result.parameters);render();notice('Расчёт завершён. Бюджеты и привязка к исходникам сохранены в результате.');
    }catch(error){notice(error.message,true);}finally{busy=false;$('compute-button').disabled=!live;$('progress').hidden=true;}}
  $('case').addEventListener('change',()=>selectCase($('case').value));['sun-angle','end-angle','cloud-water','aerosol','duration','streams','step','uv-step','visible-step','geometry','vertical-refinement','surface-altitude','upper-screen','spectral-grid','source-tolerance'].forEach(id=>$(id).addEventListener('input',markDirty));$('species').addEventListener('change',chemistryCharts);$('photolysis').addEventListener('change',chemistryCharts);$('compute-button').addEventListener('click',compute);$('cloud-frame').addEventListener('input',drawCloud);$('mc-view').addEventListener('change',drawMC);
  $('cloud-play').addEventListener('click',()=>{if(frameTimer){clearInterval(frameTimer);frameTimer=null;$('cloud-play').textContent='▶ Проиграть';}else{if(!packet?.components?.clouds?.frames)return;$('cloud-play').textContent='Ⅱ Пауза';frameTimer=setInterval(()=>{$('cloud-frame').value=(Number($('cloud-frame').value)+1)%(Number($('cloud-frame').max)+1);drawCloud();},900);}});
  document.querySelectorAll('[data-tab]').forEach(button=>button.addEventListener('click',()=>{document.querySelectorAll('[data-tab]').forEach(b=>{const yes=b===button;b.classList.toggle('active',yes);b.setAttribute('aria-selected',String(yes));});document.querySelectorAll('.tab-panel').forEach(p=>p.hidden=p.id!=='panel-'+button.dataset.tab);if(button.dataset.tab==='space')drawCloud();}));
  $('import-button').addEventListener('click',()=>$('import-file').click());$('import-file').addEventListener('change',async()=>{const f=$('import-file').files[0];if(!f)return;try{if(f.size>50_000_000)throw new Error('JSON больше 50 МБ.');await install(JSON.parse(await f.text()));notice('Результат импортирован. Происхождение данных указано в разделе «Проверки».');}catch(error){notice(error.message,true);}finally{$('import-file').value='';}});
  $('export-button').addEventListener('click',()=>{if(!current)return;const blob=new Blob([JSON.stringify(current,null,2)+'\n'],{type:'application/json'}),url=URL.createObjectURL(blob),a=make('a',{href:url,download:'atmosphere-'+current.parameters.case+'.json'});a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);});
  (async()=>{try{const embedded=JSON.parse($('embedded-atmosphere').textContent);if(!embedded&&(location.protocol==='http:'||location.protocol==='https:')){try{const r=await fetch('/api/atmosphere/capabilities',{signal:AbortSignal.timeout(2500)});if(r.ok){const data=await r.json();live=data.compute_available===true&&data.schema===SCHEMA;}}catch{}}$('engine-status').textContent=live?'Локальный решатель подключён':'Сохранённые расчёты';$('engine-status').classList.toggle('live',live);$('mode-description').textContent=live?'Спектр, химия и перенос пересчитываются на вашем Python-сервере.':'Автономный просмотр настоящих вычислений. Новые параметры требуют Python-сервера.';$('compute-button').disabled=!live;if(embedded)await install(embedded);else{const r=await fetch('atmosphere-gallery.json');if(!r.ok)throw new Error('Галерея не найдена. Импортируйте JSON или выполните новый расчёт.');await install(await r.json());}}catch(error){notice(error.message,true);$('compute-note').textContent=live?'Задайте параметры и запустите расчёт.':'Откройте автономную сборку HTML или импортируйте рассчитанный JSON.';}document.documentElement.dataset.ready='true';})();
}

if(typeof document!=='undefined')initialize();
