import {checks} from './joint-data.mjs';

const {solar, laser, spectra, magnetic} = checks;
const get = id => document.getElementById(id);
const fmt = (n, precision = 0) => n.toLocaleString('ru-RU', {
  minimumFractionDigits: precision, maximumFractionDigits: precision
});
const value = (id, number, precision) => { get(id).textContent = fmt(number, precision); };

function row(id, columns) {
  const tr = get(id).insertRow();
  for (const cell of columns) tr.insertCell().textContent = cell;
  return tr;
}

function clock(onFrame) {
  const slider = get('epoch');
  slider.max = solar.frames.length - 1;
  slider.value = solar.frames.findIndex(([, stations]) => stations.length === 6);
  function show() {
    const [utc, stations] = solar.frames[slider.value];
    get('epoch-value').textContent = utc.replace('T', ' ') + ' UTC';
    get('site-observations').replaceChildren();
    for (const [site, measured, projected, conventional, pass] of stations) {
      const tr = row('site-observations', [site.toUpperCase(), fmt(measured, 1),
        fmt(projected, 1), fmt(conventional, 1), pass ? 'В допуске' : 'Вне допуска']);
      tr.classList.toggle('miss', !pass);
    }
    const t = Date.parse(utc + 'Z');
    const sun = (solar.phase + (t % 86400000) / 240000) % 360;
    const moon = (laser.phase + (t - Date.UTC(2000,0,1)) / (laser.periodHours*10000)) % 360;
    get('utc-phase').textContent = fmt(sun, 3) + '°';
    return {sun, moon, utc};
  }
  show();
  slider.oninput = () => onFrame(show());
  get('project-epoch').onclick = () => {
    onFrame(show());
    get('viewport').scrollIntoView({block:'center'});
  };
  for (const [key, increment] of [['previous-epoch', -1], ['next-epoch', 1]]) {
    get(key).onclick = () => {
      slider.value = (Number(slider.value) + increment + solar.frames.length) % solar.frames.length;
      slider.oninput();
    };
  }
  for (const [id, stats] of Object.entries(solar.test.sites)) {
    row('station-summary', [id.toUpperCase(), fmt(stats.rejected) + ' / ' + fmt(stats.n),
      fmt(stats.mae, 2), fmt(stats.reference, 2)]);
  }
  value('sim-rejected', solar.test.all.rejected);
  value('model-mae', solar.test.all.mae, 2);
  value('external-mae', solar.test.all.reference, 2);
  value('joint-failed', solar.failed);
  value('joint-count', solar.simultaneous);
  value('daily-conflict', solar.conflicts);
  value('daily-repeat', solar.repeated);
}

function showSpectra() {
  const data = spectra[get('sky-type').value];
  const x = nm => 46 + (nm - 360) * 1.24;
  let markup = '';
  for (const h of [0, .5, 1]) {
    const y = 178-152*h;
    markup += `<path d="M46 ${y}H567" stroke="#394a59"/><text x="12" y="${y+4}">${fmt(h,1)}</text>`;
  }
  for (const nm of [360,450,540,630,720,780]) {
    markup += `<text x="${x(nm)}" y="200" text-anchor="middle">${nm}</text>`;
  }
  for (const nm of [558,630]) {
    markup += `<path d="M${x(nm)} 20V178" stroke="#dae2ee" stroke-dasharray="3 4"/>
      <text x="${x(nm)}" y="15" text-anchor="middle">${nm} нм</text>`;
  }
  for (const [block, color] of [[data.middle,'#99baff'],[data.late,'#ffb665']]) {
    const peak = Math.max(...block.spectrum);
    const points = block.spectrum.map((f,i) => x(360+i)+','+(178-152*f/peak)).join(' ');
    markup += `<polyline points="${points}" fill="none" stroke="${color}" stroke-width="2.2"/>`;
  }
  get('spectrum').innerHTML = markup;
  get('contrasts').replaceChildren();
  for (const [band, label] of [['green', '558 нм'], ['red', '630 нм']]) {
    row('contrasts', [label, fmt(data.middle[band], 2)+'%', fmt(data.late[band], 2)+'%']);
  }
}

export function bindObservations(onFrame) {
  clock(onFrame);
  value('joint-laser', laser.limit, 6);
  value('laser-bias', laser.all.maeM, 2);
  value('laser-delay', laser.test.delayMaeMs, 2);
  value('laser-multiplier', laser.multiplier, 3);
  value('laser-spread', laser.spread, 5);
  for (const [year, n, mae, p95, delay] of laser.year) {
    row('laser-years', [year, n, fmt(mae, 2), fmt(p95, 2), fmt(delay, 1)]);
  }
  value('aligned', magnetic.paired);
  value('available', magnetic.attempted);
  value('mag-control', magnetic.test);
  value('mag-simple', magnetic.baseline, 2);
  value('mag-added', magnetic.magnetic, 2);
  for (const [key, band] of Object.entries(magnetic.bands)) {
    row('optical-bands', [key.toUpperCase(), band.test, fmt(band.baseline, 3), fmt(band.magnetic, 3)]);
  }
  get('sky-type').onchange = showSpectra;
  showSpectra();
  const url = URL.createObjectURL(new Blob([JSON.stringify(checks)], {type:'application/json'}));
  get('observations-download').href = url;
}
