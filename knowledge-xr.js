import * as T from 'three';
import {VRButton} from 'three/addons/webxr/VRButton.js';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';

const info = document.getElementById('info');
const error = document.getElementById('graph-error');
const scene = new T.Scene();
const camera = new T.PerspectiveCamera(65, innerWidth / innerHeight, .01, 100);
const renderer = new T.WebGLRenderer({antialias: true});
renderer.setSize(innerWidth, innerHeight);
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.xr.enabled = true;
document.body.append(renderer.domElement, VRButton.createButton(renderer));
camera.position.set(0, 1.6, 6);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 1.6, 0);
controls.update();
const group = new T.Group();
scene.add(group);
group.position.y = 1.6;
let meshes = [];
const palette = {concept: 0x93c5fd, reference: 0x34d399, category: 0xfbbf24,
  paradigm: 0xc084fc, image: 0xfb923c, geometry: 0x22d3ee, formula: 0xf472b6};

function validate(g) {
  if (!g || g.schema !== 'keum.knowledge_graph.v1' || !Array.isArray(g.nodes) ||
      !Array.isArray(g.edges) || !g.nodes.length || g.nodes.length > 5000 ||
      g.edges.length > 100000) throw Error('Ожидается граф KEUM до 5000 узлов и 100000 связей.');
  const ids = new Set();
  for (const n of g.nodes) {
    if (!n || typeof n.id !== 'string' || !n.id || ids.has(n.id) ||
        typeof n.label !== 'string' || typeof n.kind !== 'string') {
      throw Error('Узлы должны иметь разные ID, подписи и типы.');
    }
    ids.add(n.id);
  }
  for (const edge of g.edges) {
    if (!edge || !ids.has(edge.source) || !ids.has(edge.target)) {
      throw Error('Связь указывает на отсутствующий узел.');
    }
  }
}

function loadGraph(g) {
  validate(g);
  for (const object of [...group.children]) {
    group.remove(object);
    object.geometry?.dispose();
    object.material?.dispose();
  }
  meshes = [];
  const map = new Map();
  for (const [i, node] of g.nodes.entries()) {
    const y = 1 - 2 * (i + .5) / g.nodes.length;
    const radius = Math.sqrt(1 - y * y);
    const angle = i * 2.399963;
    const position = new T.Vector3(2 * radius * Math.cos(angle), 2 * y, 2 * radius * Math.sin(angle));
    map.set(node.id, position);
    const mesh = new T.Mesh(new T.SphereGeometry(node.kind === 'concept' ? .025 : .045, 8, 6),
      new T.MeshBasicMaterial({color: palette[node.kind] || 0xffffff}));
    mesh.position.copy(position);
    mesh.userData = node;
    group.add(mesh);
    meshes.push(mesh);
  }
  const lines = [];
  for (const edge of g.edges) lines.push(...map.get(edge.source).toArray(), ...map.get(edge.target).toArray());
  const geometry = new T.BufferGeometry();
  geometry.setAttribute('position', new T.Float32BufferAttribute(lines, 3));
  group.add(new T.LineSegments(geometry, new T.LineBasicMaterial({
    color: 0x64748b, transparent: true, opacity: .12})));
  info.textContent = g.nodes.length + ' узлов / ' + g.edges.length + ' связей';
  document.body.dataset.graphReady = 'true';
  document.body.dataset.nodeCount = String(g.nodes.length);
  error.hidden = true;
}

function showError(exc) {
  error.textContent = exc.message;
  error.hidden = false;
}

const ray = new T.Raycaster();
function pick() {
  const hit = ray.intersectObjects(meshes)[0];
  if (hit) info.textContent = hit.object.userData.id + ' — ' + hit.object.userData.label;
}
renderer.domElement.addEventListener('click', event => {
  ray.setFromCamera(new T.Vector2(event.clientX / innerWidth * 2 - 1,
    -event.clientY / innerHeight * 2 + 1), camera);
  pick();
});
for (let i = 0; i < 2; i++) {
  const controller = renderer.xr.getController(i);
  scene.add(controller);
  controller.addEventListener('select', () => {
    ray.ray.origin.setFromMatrixPosition(controller.matrixWorld);
    ray.ray.direction.set(0, 0, -1).transformDirection(controller.matrixWorld);
    pick();
  });
}
document.getElementById('file').onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 32 * 1024 * 1024) throw Error('Размер файла превышает 32 МиБ.');
    loadGraph(JSON.parse(await file.text()));
  } catch (exc) { showError(exc); }
};
document.getElementById('query').oninput = event => {
  const query = event.target.value.toLowerCase();
  for (const mesh of meshes) mesh.scale.setScalar(query &&
    (mesh.userData.id + ' ' + mesh.userData.label).toLowerCase().includes(query) ? 3 : 1);
};
fetch('./graph.json').then(response => {
  if (!response.ok) throw Error('Граф недоступен. Запустите python serve.py или загрузите graph.json.');
  return response.json();
}).then(loadGraph).catch(showError);
window.addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
});
renderer.setAnimationLoop(() => {
  controls.update();
  renderer.render(scene, camera);
});
