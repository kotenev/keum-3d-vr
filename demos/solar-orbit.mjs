import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {checks} from './joint-data.mjs';
import {bindObservations} from './observations.mjs';
import {bindOptics} from './optics.mjs';
import {lunarData} from './lunar-data.mjs';
import {createCanvasRenderer} from './solar-canvas.mjs';
import {createConcaveEarth} from '../concave_earth.js';
import {DEFAULTS, SOLAR_FIT, SOLAR_TILT_RAD, evaluateModel} from './concave-physics.mjs';

const byId = id => document.getElementById(id);
const {degToRad, radToDeg, euclideanModulo} = THREE.MathUtils;
const twoDecimals = new Intl.NumberFormat('ru-RU', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const kilometres = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});

const formatAngle = degrees => degrees.toFixed(5).replace('.', ',') + '°';
const targetAngle = 2 * SOLAR_FIT.semidiameterArcsec / 3600;
const targetSine = Math.sin(degToRad(targetAngle / 2));
const formatSize = value => twoDecimals.format(value) + ' км';
const formatDistance = value => kilometres.format(value) + ' км';

async function showCheck(radius, floor) {
  // The standalone build embeds the same table because browsers restrict file:// fetch.
  let check;
  if (typeof SOLAR_CHECK !== 'undefined') {
    check = SOLAR_CHECK;
    byId('check-download').href = URL.createObjectURL(new Blob(
      [JSON.stringify(check, null, 2)], {type: 'application/json'}));
  } else {
    const response = await fetch('./solar-check.json');
    if (!response.ok) throw new Error('Missing solar check');
    check = await response.json();
  }
  const {orbit, years} = check;
  if (Math.abs(orbit.radius - radius) > 1e-8 ||
      Math.abs(orbit.floor - floor) > 1e-8) throw new Error('Outdated solar check');
  const station = byId('station');
  for (const code of Object.keys(years['2024'].sites)) {
    station.add(new Option(code.toUpperCase(), code));
  }
  station.onchange = () => {
    const body = byId('comparison').tBodies[0];
    body.replaceChildren();
    for (const [year, sample] of Object.entries(years)) {
      const row = body.insertRow();
      const stats = station.value === 'all' ? sample.all : sample.sites[station.value];
      const percent = stats.excluded / stats.blocks * 100;
      for (const value of [year, stats.excluded + ' / ' + stats.blocks, twoDecimals.format(percent) + '%',
        twoDecimals.format(stats.minimumMaeWm2), twoDecimals.format(stats.ephemerisMaeWm2)]) {
        row.insertCell().textContent = value;
      }
    }
  };
  station.onchange();
}

function showLunarCheck() {
  const {apollo, nasa, orbitKm, radiusKm, angleDeg} = lunarData;
  const seconds = value => value.toFixed(5).replace('.', ',');
  byId('moon-diameter').textContent = formatSize(2 * radiusKm);
  byId('moon-orbit').textContent = formatDistance(orbitKm);
  byId('moon-mean').textContent = formatAngle(nasa.meanDeg);
  byId('moon-angles').textContent = angleDeg.map(formatAngle).join(' до ');
  byId('nasa-angles').textContent = nasa.angleDeg.map(formatAngle).join(' до ');
  byId('lunar-count').textContent = [apollo.excluded, apollo.count].map(n => kilometres.format(n)).join(' из ');
  byId('lunar-factor').textContent = twoDecimals.format(apollo.seconds[0] / apollo.directLimit);
  byId('lunar-limit').textContent = '≤ ' + apollo.directLimit.toFixed(4).replace('.', ',') + ' с';
  byId('lunar-times').textContent = apollo.seconds.map(seconds).join('–') + ' с';
  byId('lunar-range').textContent = apollo.rangeKm.map(d => kilometres.format(d)).join('–') + ' км';
  byId('lunar-download').href = URL.createObjectURL(new Blob(
    [JSON.stringify(lunarData, null, 2)], {type: 'application/json'}));
}

function start() {
  const viewport = byId('viewport');
  const canvas = byId('scene');
  const scene = new THREE.Scene();
  const model = createConcaveEarth(scene);
  showLunarCheck();
  model.setGridVisible(false);
  model.setStarRotationSpeed(0);
  model.setSunPhase(0);
  model.setShellOpacity(.54);

  const observer = new THREE.Vector3().fromArray(model.solarGeometry.observer).multiplyScalar(model.kmToScene);
  const marker = new THREE.Mesh(new THREE.SphereGeometry(.48, 20, 12),
    new THREE.MeshBasicMaterial({color: 0x81ded5}));
  marker.position.copy(observer);
  function makeRay(color) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(65*3), 3));
    return new THREE.Line(geometry, new THREE.LineDashedMaterial({
      color, dashSize: .42, gapSize: .22, transparent: true, opacity: .9
    }));
  }
  const ray = makeRay(0x8fded5), moonRay = makeRay(0xcfdfff);
  scene.add(marker, ray, moonRay);
  let renderer, context;
  try {
    context = canvas.getContext('webgl2', {alpha: true, antialias: true});
    if (context) {
      renderer = new THREE.WebGLRenderer({canvas, context, alpha: true, antialias: true});
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    }
  } catch (error) {
    renderer = null;
    console.warn('WebGL 2 unavailable', error);
  }
  function useCanvas() {
    // A canvas previously bound to WebGL cannot be rebound to a 2D context.
    // Keep pointer events and OrbitControls on the original element.
    let surface = canvas;
    if (context) {
      surface = canvas.cloneNode(false);
      surface.removeAttribute('id');
      surface.removeAttribute('tabindex');
      surface.setAttribute('aria-hidden', 'true');
      surface.style.pointerEvents = 'none';
      canvas.after(surface);
      canvas.style.opacity = '0';
    }
    renderer = createCanvasRenderer(surface, model, marker, [ray, moonRay]);
    viewport.dataset.renderer = 'canvas';
    byId('exaggerate').disabled = true;
    byId('exaggerate').checked = false;
    byId('exaggerate').parentNode.lastChild.textContent = ' Рельеф в Canvas 2D показан цветом и тенями';
  }
  if (renderer) {
    viewport.dataset.renderer = 'webgl';
    canvas.addEventListener('webglcontextlost', () => {
      useCanvas();
      resize();
    }, {once: true});
  } else {
    useCanvas();
  }
  byId('earth-radius').textContent = kilometres.format(DEFAULTS.earthRadiusKm) + ' км';
  byId('orbit-radius').textContent = byId('center-distance').textContent = formatDistance(model.solarGeometry.orbitRadiusKm);
  byId('observed-angle').textContent = formatAngle(targetAngle);
  byId('disk-radius').textContent = formatSize(model.solarDiskRadiusKm);
  byId('diameter').textContent = formatSize(2 * model.solarDiskRadiusKm);
  // Invert the tilted circular orbit's distance law for the first crossing.
  const r = model.solarGeometry.observer[1];
  const a = model.solarGeometry.orbitRadiusKm;
  const matchDistance = model.solarDiskRadiusKm / targetSine;
  const sine = (r*r + a*a - matchDistance*matchDistance) / (2*r*a*Math.sin(SOLAR_TILT_RAD));
  byId('match-angle').disabled = !(Math.abs(sine) <= 1);
  byId('match-angle').onclick = () => seek(radToDeg(Math.asin(sine)));

  const {diagnostics} = evaluateModel({geometry: 'concave'});
  byId('star-radius').textContent = kilometres.format(diagnostics.starRadiusKm) + ' км';
  const floor = diagnostics.concaveSunMinimumElevationDeg;
  const refreshOptics = bindOptics(model, observer, ray, moonRay);
  byId('floor').textContent = twoDecimals.format(floor) + '°';
  for (const [id, prefix, degrees] of [['nearest', 'min', 90], ['farthest', 'max', 270]]) {
    model.setSunPhase(degToRad(degrees));
    byId(prefix + 'imum').textContent = twoDecimals.format(model.solarGeometry.elevationDeg) + '°';
    byId(prefix + '-distance').textContent = formatDistance(model.solarGeometry.distanceKm);
    byId(id).onclick = () => seek(degrees);
  }
  model.setSunPhase(0);
  showCheck(model.solarGeometry.orbitRadiusKm, floor).catch(error => {
    byId('comparison').replaceWith('Результаты проверки недоступны.');
    byId('station').disabled = true;
    console.error(error);
  });

  const overview = new THREE.PerspectiveCamera(42, 1, .05, 600);
  overview.position.set(.12, 1, .52).normalize();
  const controls = new OrbitControls(overview, canvas);
  controls.enablePan = false;
  controls.enableDamping = true;
  controls.minDistance = model.radius + 1;
  const surfaceView = new THREE.PerspectiveCamera(50, 1, .01, 100);
  surfaceView.position.copy(observer);
  surfaceView.up.set(0, 0, 1); // Local north at the top; looking radially inward.
  surfaceView.lookAt(0, 0, 0);
  let camera = overview;
  const labelPoint = new THREE.Vector3();
  function labelBody(body, label) {
    labelPoint.copy(body.position).project(camera);
    label.hidden = !body.visible || Math.abs(labelPoint.x) > .94 || Math.abs(labelPoint.y) > .93;
    label.classList.toggle('leftward', labelPoint.x > .55);
    label.style.left = (labelPoint.x + 1) * 50 + '%';
    label.style.top = (1 - labelPoint.y) * 50 + '%';
  }
  function draw() {
    controls.update();
    renderer.render(scene, camera);
    labelBody(model.sun, byId('sun-label'));
    labelBody(model.moon, byId('moon-label'));
  }
  function resize() {
    const {clientWidth: width, clientHeight: height} = viewport;
    renderer.setSize(width, height, false);
    const aspect = width / height;
    overview.aspect = surfaceView.aspect = aspect;
    const halfAngle = Math.atan(Math.tan(degToRad(overview.fov / 2)) * Math.min(1, aspect));
    const distance = model.radius * 1.16 / Math.sin(halfAngle);
    overview.position.setLength(distance);
    controls.maxDistance = 2 * distance;
    surfaceView.fov = radToDeg(2 * Math.atan(Math.tan(degToRad(90 - floor + 3)) / Math.min(1, aspect)));
    overview.updateProjectionMatrix();
    surfaceView.updateProjectionMatrix();
    draw();
  }
  resize();
  if (typeof ResizeObserver === 'function') new ResizeObserver(resize).observe(viewport);
  else window.addEventListener('resize', resize);
  for (const radio of document.querySelectorAll('input[name="camera"]')) {
    radio.onchange = () => {
      const atSurface = radio.value === 'observer';
      camera = atSurface ? surfaceView : overview;
      controls.enabled = marker.visible = ray.visible = !atSurface;
      document.body.classList.toggle('at-surface', atSurface);
      model.setAngularDisks(atSurface);
      refreshOptics();
      byId('zenith').hidden = !atSurface;
      byId('ray-key').hidden = byId('observer-key').hidden = atSurface;
      byId('view-label').textContent = atSurface ? 'Местное небо · север вверху' : 'Внешний обзор';
      byId('camera-hint').textContent = atSurface
        ? 'В центре вида — зенит. Кольца отмечают диски в расчётном масштабе.'
        : 'Бирюзовая точка отмечает наблюдателя. Оба светила увеличены.';
      draw();
    };
  }
  function updateLayers() {
    model.setMoonVisible(byId('moon').checked);
    model.setPathsVisible(byId('track').checked);
    refreshOptics();
    byId('orbit-key').hidden = !model.sunPath.visible;
    byId('moon-key').hidden = !model.moonPath.visible;
    draw();
  }
  byId('track').onchange = byId('moon').onchange = updateLayers;
  byId('stars').onchange = event => { model.sky.visible = event.target.checked; };
  byId('patterns').onchange = e => model.setConstellationsVisible(e.target.checked);
  byId('crystal').onchange = e => {
    model.crystal.visible = e.target.checked;
    byId('crystal-key').hidden = !e.target.checked;
  };
  byId('land').onchange = e => { model.shell.visible = e.target.checked; };
  byId('sunset').onclick = () => {
    setPlaying(false);
    byId('bend').value = model.solarGeometry.elevationDeg;
    refreshOptics();
    draw();
  };
  const speed = byId('speed');
  speed.oninput = () => {
    const speedRad = degToRad(Number(speed.value));
    model.setSunSpeed(speedRad);
    model.setMoonSpeed(speedRad * 24 / checks.laser.periodHours);
    byId('speed-value').value = speed.value + ' °/с';
  };
  speed.oninput();

  const phase = byId('phase');
  const moonPhase = byId('moon-phase');
  function showGeometry(degrees, lunarDegrees = radToDeg(model.moonPhase)) {
    moonPhase.value = lunarDegrees;
    byId('moon-phase-value').textContent = Number(moonPhase.value).toFixed(1).replace('.', ',') + '°';
    const moon = model.lunarGeometry;
    byId('moon-distance').textContent = formatDistance(moon.distanceKm);
    byId('moon-angle').textContent = formatAngle(2 * radToDeg(moon.angularRadiusRad));
    byId('moon-elevation').textContent = twoDecimals.format(moon.elevationDeg) + '°';
    byId('moon-lit').textContent = kilometres.format(100 * moon.illuminated) + '%';
    const rx = 11 * Math.abs(1 - 2 * moon.illuminated);
    byId('lit-disk').setAttribute('d',
      `M0 -11 A11 11 0 0 1 0 11 A${rx} 11 0 0 ${moon.illuminated < .5 ? 0 : 1} 0 -11 Z`);
    phase.value = degrees;
    byId('phase-value').textContent = Number(phase.value).toFixed(1).replace('.', ',') + '°';
    const source = model.solarGeometry;
    byId('elevation').textContent = twoDecimals.format(source.elevationDeg) + '°';
    byId('azimuth').textContent = twoDecimals.format(euclideanModulo(source.azimuthDeg, 360)) + '°';
    byId('distance').textContent = formatDistance(source.distanceKm);
    const angle = 2 * radToDeg(source.angularRadiusRad);
    const error = Math.round((angle - targetAngle) * 360000) / 100;
    byId('angular-diameter').textContent = formatAngle(angle);
    byId('angle-error').textContent = (error > 0 ? '+' : '') + twoDecimals.format(error) + '″';
    byId('exact-diameter').textContent = formatSize(2 * source.distanceKm * targetSine);
    refreshOptics();
  }
  showGeometry(0);
  let playing, previous = null;
  function setPlaying(value) {
    byId('epoch-tag').hidden = true;
    playing = value;
    previous = null;
    byId('play').textContent = playing ? 'Ⅱ Пауза' : '▶ Пуск';
  }
  setPlaying(!matchMedia('(prefers-reduced-motion: reduce)').matches);
  byId('play').onclick = () => setPlaying(!playing);
  phase.oninput = () => seek(Number(phase.value));
  moonPhase.oninput = () => {
    setPlaying(false);
    const degrees = Number(moonPhase.value);
    model.setMoonPhase(degToRad(degrees));
    showGeometry(Number(phase.value), degrees);
    draw();
  };
  function seek(degrees) {
    setPlaying(false);
    model.setSunPhase(degToRad(degrees));
    showGeometry(degrees);
    draw();
  }
  bindObservations(({sun, moon, utc}) => {
    byId('bend').value = checks.solar.bend;
    model.setMoonPhase(degToRad(moon));
    seek(sun);
    byId('epoch-tag').hidden = false;
    byId('epoch-tag').textContent = utc.replace('T', ' ') + ' UTC';
  });
  document.addEventListener('visibilitychange', () => { previous = null; });
  function animate(time) {
    if (playing && previous !== null) {
      model.update((time - previous) / 1000);
      showGeometry(radToDeg(model.sunPhase));
    }
    previous = time;
    draw();
    requestAnimationFrame(animate);
  }
  requestAnimationFrame(animate);
}

try {
  start();
} catch (error) {
  byId('error').hidden = false;
  byId('error').textContent = 'Не удалось запустить симуляцию. ' + error.message;
  document.querySelectorAll('button, input').forEach(input => { input.disabled = true; });
  console.error(error);
}
