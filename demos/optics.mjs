import {Vector3, MathUtils} from 'three';
import {checks} from './joint-data.mjs';
import {twilight} from './twilight-data.mjs';
import {lunarData} from './lunar-data.mjs';
import {terrainMap, sampleTerrain} from './terrain.mjs';

const element = id => document.getElementById(id);
const fmt = (x, places = 2) => x.toLocaleString('ru-RU', {minimumFractionDigits: places, maximumFractionDigits: places});
export const arcFactor = delta => delta ? delta / Math.sin(delta) : 1;

// Circular ray between known endpoints. At the observer the tangent points
// delta radians lower than the chord. This is a geometric ansatz only.
export function setArc(line, from, to, delta) {
  const v = to.clone().sub(from);
  const length = v.length();
  v.normalize();
  const up = new Vector3(0, 1, 0).addScaledVector(v, -v.y).normalize();
  const pos = line.geometry.attributes.position;
  const point = new Vector3();
  for (let i = 0; i < pos.count; i++) {
    const t = i / (pos.count - 1);
    const a = delta * (2*t - 1);
    const x = delta ? .5 * (1 + Math.sin(a)/Math.sin(delta)) : t;
    const y = delta ? .5 * (Math.cos(a) - Math.cos(delta))/Math.sin(delta) : 0;
    point.copy(from).addScaledVector(v, length*x).addScaledVector(up, length*y);
    pos.setXYZ(i, point.x, point.y, point.z);
  }
  pos.needsUpdate = true;
  line.computeLineDistances();
  line.geometry.computeBoundingSphere();
}

export function incompatible(bend) {
  return checks.solar.ranges.filter(([left, right]) => bend < left || bend > right).length;
}

function plot() {
  const svg = element('twilight-chart');
  const x = h => 42 + (6-h)*44, y = f => 184 - 5*f;
  const glow = h => twilight.glow.amplitude * Math.exp(-h*h/8);
  const trend = h => twilight.trend.amplitude * (h+6)/12;
  let markup = '';
  for (const f of [0,10,20,30]) {
    markup += `<path d="M42 ${y(f)}h528" stroke="#344452"/><text x="12" y="${y(f)+5}">${f}</text>`;
  }
  for (let h = -6; h <= 6; h += 2) {
    markup += `<text x="${x(h)}" y="207" text-anchor="middle">${h}°</text>`;
  }
  for (const [fn, stroke] of [[glow, '#ffab6b'], [trend, '#98acff']]) {
    const points = Array.from({length:121}, (_, i) => {
      const h = 6 - i/10;
      return [x(h), y(fn(h))].join(',');
    });
    markup += `<polyline points="${points.join(' ')}" fill="none" stroke="${stroke}" stroke-width="2.5"/>`;
  }
  for (const [h, flux, count] of twilight.bins) {
    markup += `<circle cx="${x(h)}" cy="${y(flux)}" r="5" fill="#87e0cc"><title>${fmt(h,1)}° · ${fmt(flux)} Вт/м² · ${count} мин</title></circle>`;
  }
  svg.innerHTML = markup;
  element('glow-error').textContent = fmt(twilight.glow.mae);
  element('trend-error').textContent = fmt(twilight.trend.mae);
}

function bindMap(model) {
  const map = element('map');
  map.src = terrainMap().toDataURL();
  const show = (lon, lat) => {
    const p = sampleTerrain(lon, lat);
    element('location').textContent = fmt(p.lat) + '° / ' + fmt(p.lon) + '°  ·  ' + fmt(p.metres, 1) + ' м';
    element('pin').style.left = (p.lon+180)/3.6 + '%';
    element('pin').style.top = (90-p.lat)/1.8 + '%';
  };
  show(86.75, 28);
  map.onclick = event => {
    const box = map.getBoundingClientRect();
    show((event.clientX-box.left)*360/box.width-180, 90-(event.clientY-box.top)*180/box.height);
  };
  element('exaggerate').onchange = e => model.setReliefScale(e.target.checked ? 30 : 1);
}

export function bindOptics(model, observer, ray, moonRay) {
  plot();
  bindMap(model);
  const slider = element('bend');
  let previous;
  function refresh() {
    const sun = model.solarGeometry, moon = model.lunarGeometry;
    const bend = Number(slider.value), delta = MathUtils.degToRad(bend);
    const h = sun.elevationDeg - bend;
    const m = moon.elevationDeg - bend;
    const factor = arcFactor(delta);
    setArc(ray, observer, model.sun.position, delta);
    setArc(moonRay, observer, model.moon.position, delta);
    moonRay.visible = model.moon.visible && ray.visible;
    element('apparent').textContent = fmt(Math.abs(h) < .005 ? 0 : h) + '°';
    element('moon-apparent').textContent = fmt(m) + '°';
    element('arc-km').textContent = fmt(sun.distanceKm*factor, 1) + ' км';
    element('glow-level').textContent = fmt(twilight.glow.amplitude*Math.exp(-h*h/8)) + ' Вт/м²';
    element('sunset-disk').setAttribute('cy', 95 - h * 6);
    element('gas').style.opacity = element('emission').checked ? Math.exp(-h*h/8) : 0;
    element('horizon-status').textContent = h < -.005 ? 'Центр ниже горизонта' : h > .005 ? 'Центр выше горизонта' : 'Центр на горизонте';
    if (bend === previous) return;
    previous = bend;
    element('bend-value').value = fmt(bend, 3) + '°';
    element('bent-rejected').textContent = fmt(incompatible(bend), 0);
    element('bent-limit').textContent = fmt(lunarData.apollo.directLimit * factor, 5) + ' с';
  }
  element('fit-deg').textContent = fmt(checks.solar.bend, 3) + '°';
  element('fit-misses').textContent = fmt(checks.solar.test.all.rejected, 0);
  element('fit-bend').onclick = () => { slider.value = checks.solar.bend; refresh(); };
  slider.oninput = refresh;
  element('emission').onchange = refresh;
  element('direct').onclick = () => { slider.value = 0; refresh(); };
  return refresh;
}
