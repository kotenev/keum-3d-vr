import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {createConcaveEarth} from '../concave_earth.js';

const byId = id => document.getElementById(id);
const {degToRad, radToDeg} = THREE.MathUtils;

function start() {
  const viewport = byId('viewport');
  const canvas = viewport.querySelector('canvas');
  const renderer = new THREE.WebGLRenderer({canvas, alpha: true, antialias: true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const scene = new THREE.Scene();
  scene.add(new THREE.AmbientLight(0xc9d9ee, .7));
  const model = createConcaveEarth(scene);
  model.setShellOpacity(.46);
  const camera = new THREE.PerspectiveCamera(42, 1, .05, 600);
  const controls = new OrbitControls(camera, canvas);
  controls.enablePan = false;
  controls.enableDamping = true;

  let inside = false;
  function fitCamera() {
    const limitingAspect = Math.min(1, camera.aspect);
    if (inside) {
      // Fit the Sun and star globe from just inside the terrestrial shell.
      const distance = model.radius * .96;
      const halfAngle = Math.asin(model.solarEnvelope / distance);
      camera.fov = radToDeg(2 * Math.atan(1.13 * Math.tan(halfAngle) / limitingAspect));
      controls.minDistance = model.solarEnvelope + .1;
      controls.maxDistance = model.radius - .15;
      camera.position.setLength(distance);
    } else {
      camera.fov = 42;
      const halfAngle = Math.atan(Math.tan(degToRad(camera.fov / 2)) * limitingAspect);
      const distance = model.radius / Math.sin(halfAngle) * 1.15;
      camera.position.setLength(distance);
      controls.minDistance = model.radius + 1;
      controls.maxDistance = distance * 2;
    }
    camera.updateProjectionMatrix();
    controls.update();
  }
  camera.position.set(.14, .72, 1);
  function resize() {
    const {clientWidth: width, clientHeight: height} = viewport;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    fitCamera();
    renderer.render(scene, camera);
  }
  resize();
  new ResizeObserver(resize).observe(viewport);
  for (const radio of document.querySelectorAll('input[name="camera"]')) {
    radio.onchange = () => {
      inside = radio.value === 'inside';
      byId('view-label').textContent = inside ? 'У внутренней поверхности' : 'Внешний обзор';
      byId('camera-hint').textContent = inside
        ? 'Камера между сферами смотрит к центру. Перетаскивайте, чтобы двигаться вдоль оболочки.'
        : 'Оболочка и глобус видны целиком. Вращайте сцену мышью или касанием.';
      fitCamera();
    };
  }
  canvas.addEventListener('keydown', event => {
    const angles = {ArrowLeft: [-.08, 0], ArrowRight: [.08, 0], ArrowUp: [0, -.08], ArrowDown: [0, .08]};
    const delta = angles[event.key];
    if (!delta) return;
    event.preventDefault();
    const position = new THREE.Spherical().setFromVector3(camera.position);
    position.theta += delta[0];
    position.phi += delta[1];
    position.makeSafe();
    camera.position.setFromSpherical(position);
    controls.update();
  });

  function bindAngle(id, unit, apply) {
    const input = byId(id);
    input.oninput = () => {
      apply(degToRad(Number(input.value)));
      byId(id + '-value').value = input.value + unit;
    };
    input.oninput();
  }
  bindAngle('speed', ' °/с', model.setStarRotationSpeed);
  bindAngle('tilt', '°', model.setAxialTilt);
  function bindLayer(id, apply) {
    const input = byId(id);
    input.onchange = () => apply(input.checked);
    input.onchange();
  }
  bindLayer('shell', visible => {
    model.shell.visible = visible;
    byId('shell-key').hidden = !visible;
  });
  bindLayer('grid', visible => {
    model.setGridVisible(visible);
    byId('equator-key').hidden = !visible;
  });
  bindLayer('crystal', value => { model.crystal.visible = value; });
  bindLayer('patterns', model.setConstellationsVisible);
  bindLayer('lights', visible => {
    model.setLuminariesVisible(visible);
    byId('orbit-key').hidden = !visible;
  });

  let playing;
  function setPlaying(value) {
    playing = value;
    byId('play-text').textContent = playing ? 'Пауза' : 'Пуск';
    byId('play-icon').textContent = playing ? 'Ⅱ' : '▶';
    byId('play').setAttribute('aria-label', playing ? 'Приостановить вращение' : 'Запустить вращение');
  }
  setPlaying(!matchMedia('(prefers-reduced-motion: reduce)').matches);
  byId('play').onclick = () => setPlaying(!playing);
  const phase = byId('phase');
  const phaseValue = byId('phase-value');
  function showPhase() {
    const degrees = (Math.round(radToDeg(model.starPhase) * 10) % 3600) / 10;
    phase.value = degrees;
    phaseValue.textContent = degrees.toFixed(1).replace('.', ',') + '°';
  }
  phase.oninput = () => {
    setPlaying(false);
    model.setStarPhase(degToRad(Number(phase.value)));
    showPhase();
  };
  let previous = null;
  document.addEventListener('visibilitychange', () => { previous = null; });
  renderer.setAnimationLoop(time => {
    if (playing && previous !== null) {
      model.update((time - previous) / 1000);
      showPhase();
    }
    previous = time;
    controls.update();
    renderer.render(scene, camera);
  });
}

try {
  start();
} catch (error) {
  byId('error').hidden = false;
  byId('error').textContent = 'Для показа глобуса нужен WebGL 2. Проверьте аппаратное ускорение браузера и обновите страницу.';
  document.querySelectorAll('button, input').forEach(input => { input.disabled = true; });
  console.error(error);
}
