import * as THREE from 'three';
import {elevation} from './atlas-data.mjs';

const width = 1441, height = 721;
const raw = Uint8Array.from(atob(elevation), c => c.charCodeAt(0));
const dem = new DataView(raw.buffer);
const metres = i => dem.getInt16(2 * i, true) / 2;

export function sampleTerrain(lon, lat) {
  const x = THREE.MathUtils.clamp(Math.round((lon + 180) * 4), 0, width - 1);
  const y = THREE.MathUtils.clamp(Math.round((90 - lat) * 4), 0, height - 1);
  return {lon: x / 4 - 180, lat: 90 - y / 4, metres: metres(y * width + x)};
}

// Hypsometric tints with relief shading derived from neighbouring grid nodes.
const palette = [
  [-9500, 4, 17, 39], [-4200, 13, 53, 89], [-800, 20, 92, 130], [-.5, 65, 156, 177],
  [0, 43, 107, 81], [350, 97, 150, 98], [900, 172, 174, 109], [1800, 196, 146, 98],
  [3200, 144, 106, 90], [4700, 222, 209, 195], [6000, 255, 255, 255]
];
let map;
export function terrainMap() {
  if (map) return map;
  map = document.createElement('canvas');
  map.width = width;
  map.height = height;
  const ctx = map.getContext('2d');
  const pixels = ctx.createImageData(width, height);
  for (let i = 0; i < width * height; i++) {
    const z = metres(i);
    const west = metres(i % width ? i - 1 : i + width - 2);
    const north = metres(i < width ? i : i - width);
    const shade = 1 + .38 * Math.tanh((2 * z - west - north) / 550);
    let j = 1;
    while (palette[j][0] < z) j++;
    const a = palette[j - 1], b = palette[j];
    const f = (z - a[0]) / (b[0] - a[0]);
    for (let k = 1; k < 4; k++) pixels.data[i*4+k-1] = (a[k] + f*(b[k]-a[k])) * shade;
    pixels.data[i*4+3] = 255;
  }
  ctx.putImageData(pixels, 0, 0);
  return map;
}

export function createTerrain(radius, kmToScene) {
  const texture = new THREE.CanvasTexture(terrainMap());
  texture.colorSpace = THREE.SRGBColorSpace;
  const surface = new THREE.Mesh(new THREE.SphereGeometry(radius, 360, 180),
    new THREE.MeshBasicMaterial({map: texture, side: THREE.BackSide, transparent: true,
      opacity: .33, depthWrite: false}));
  const positions = surface.geometry.attributes.position;
  const directions = positions.clone();
  const point = new THREE.Vector3();
  function setReliefScale(scale) {
    for (let i = 0; i < positions.count; i++) {
      const row = Math.floor(i / 361), col = i % 361;
      const h = metres(4 * (row * width + col)) / 1000;
      point.fromBufferAttribute(directions, i).setLength(radius - h * kmToScene * scale);
      positions.setXYZ(i, point.x, point.y, point.z);
    }
    positions.needsUpdate = true;
    surface.geometry.computeBoundingSphere();
  }
  setReliefScale(1);
  return {surface, texture, setReliefScale};
}
