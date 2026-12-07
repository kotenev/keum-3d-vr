/** Opt-in local capture. Browser telemetry never authenticates physical hardware. */
export function createXRDiagnostics(host) {
  if (new URLSearchParams(location.search).get('xr-diagnostics') !== '1') return null;
  const startedAt = new Date().toISOString();
  const sourceNames = ['webxr-session.js', 'xr-diagnostics.js', 'src.js', 'knowledge-xr.js'];
  const events = [], intervals = [];
  let eventDrops = 0, intervalDrops = 0, callbacks = 0, previousTime = null;
  const button = document.createElement('button');
  button.type = 'button'; button.id = 'xr-export-diagnostics';
  button.textContent = 'Скачать диагностику VR';
  button.style.cssText = 'display:block;margin:8px auto 0;padding:6px 12px;font:inherit';
  const note = document.createElement('div'); note.style.fontSize = '11px';
  note.textContent = 'Файл сохраняется локально. Модель гарнитуры и результаты испытания указываются отдельно.';
  host.append(button, note);
  const hex = buffer => Array.from(new Uint8Array(buffer), b => b.toString(16).padStart(2, '0')).join('');
  async function bindings() {
    const result = {};
    for (const name of sourceNames) {
      const response = await fetch(new URL(name, location.href), {cache: 'no-store'});
      if (!response.ok) throw new Error('Не получен файл ' + name);
      const raw = await response.arrayBuffer();
      result[name] = {sha256: hex(await crypto.subtle.digest('SHA-256', raw)), bytes: raw.byteLength};
    }
    return result;
  }
  // Capture either the binding or the error now, without an unhandled rejection.
  const initialBindings = bindings().then(value => ({value}), error => ({error: error.message}));
  async function report() {
    const first = await initialBindings;
    if (first.error) throw new Error(first.error);
    const last = await bindings();
    const sorted = [...intervals].sort((a, b) => a - b);
    const percentile = p => sorted.length ? sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * p) - 1)] : null;
    return {
      schema: 'keum.xr-diagnostic-capture.v1', started_at: startedAt,
      captured_at: new Date().toISOString(), page_path: location.pathname,
      user_agent: navigator.userAgent, secure_context: window.isSecureContext,
      source_bindings_at_start: first.value, source_bindings_at_export: last,
      source_changed_during_capture: JSON.stringify(first.value) !== JSON.stringify(last),
      binding_scope: 'Same-origin bytes fetched at capture start and export; not cryptographic attestation of executed code.',
      state_samples: events, dropped_state_samples: eventDrops,
      xr_callback_intervals: {callbacks, retained_samples: intervals.length, dropped_samples: intervalDrops,
        unit: 'milliseconds', median: percentile(.5), p95: percentile(.95), maximum: sorted.at(-1) ?? null,
        interpretation: 'Browser callback cadence. Not motion-to-photon latency, headset refresh rate or tracking accuracy.'},
      hardware_identity_attested: false, physical_headset_tested: false,
      hardware_qualification_status: 'requires_device_declaration_and_independent_review',
      operator_device_declaration: null, manual_scenario_results: null,
      scope: 'Local diagnostic telemetry; emulated and native runtimes can produce this format. No hardware qualification is inferred.'
    };
  }
  async function download() {
    button.disabled = true;
    try {
      const value = await report();
      const blob = new Blob([JSON.stringify(value, null, 2) + '\n'], {type: 'application/json'});
      const url = URL.createObjectURL(blob), link = document.createElement('a');
      link.href = url; link.download = 'keum-xr-diagnostics.json'; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      note.textContent = value.source_changed_during_capture ? 'Файлы изменились во время записи: повторите испытание.' : 'Диагностика сохранена. Аппаратное заключение оформляется отдельно.';
    } catch (error) { note.textContent = 'Не удалось сохранить: ' + error.message; }
    finally { button.disabled = false; }
  }
  button.addEventListener('click', download);
  return {
    record(snapshot) {
      const {history, ...sample} = snapshot;
      if (events.length === 2000) { events.shift(); eventDrops++; }
      events.push({at_ms: performance.now(), ...sample});
      if (!snapshot.presenting || snapshot.state !== 'presenting') previousTime = null;
    },
    frame() {
      const time = performance.now(); callbacks++;
      if (previousTime !== null) {
        if (intervals.length === 6000) { intervals.shift(); intervalDrops++; }
        intervals.push(time - previousTime);
      }
      previousTime = time;
    },
    dispose() { button.removeEventListener('click', download); button.remove(); note.remove(); }
  };
}
