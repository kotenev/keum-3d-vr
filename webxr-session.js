import * as THREE from 'three';
import {createXRDiagnostics} from './xr-diagnostics.js';

/** Shared immersive session lifecycle. Native WebXR is never replaced here. */
export function createXRSession({renderer, scene, camera, controls, host,
  getPickables, onPick, origin = [0, 0, 6]}) {
  const box = document.createElement('section');
  box.className = 'keum-xr';
  box.style.cssText = 'position:fixed;bottom:16px;left:50%;transform:translateX(-50%);z-index:1001;max-width:min(90vw,540px);padding:10px 14px;background:#101522ed;color:white;border:1px solid #6e9dc4;border-radius:10px;text-align:center;font:14px system-ui';
  const button = document.createElement('button');
  button.type = 'button'; button.id = 'xr-session-button'; button.disabled = true;
  button.textContent = 'Проверка VR…';
  button.style.cssText = 'font:inherit;padding:8px 18px;cursor:pointer';
  const status = document.createElement('div');
  status.id = 'xr-session-status'; status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  status.style.cssText = 'margin-top:5px;font-size:12px';
  box.append(button, status);
  if (host) host.style.zIndex = '1001';
  (host || document.body).append(box);
  const diagnostics = createXRDiagnostics(box);

  const rig = new THREE.Group(); scene.add(rig); rig.add(camera);
  const ray = new THREE.Raycaster(); ray.far = 100;
  const controllers = [];
  let session = null, saved = null, busy = false, disposed = false;
  let state = 'checking', supported = false, poseAvailable = false;
  let frameCount = 0, selectionCount = 0, connected = 0, lastSelection = null;
  let referenceSpace = null, lastViewCount = 0, contextLost = false;
  const history = [];

  // A short selection label remains visible inside the headset without relying
  // on optional DOM overlays. It describes a registry entry, never proof.
  const canvas = document.createElement('canvas'); canvas.width = 768; canvas.height = 192;
  const texture = new THREE.CanvasTexture(canvas);
  const hud = new THREE.Sprite(new THREE.SpriteMaterial({map: texture, depthTest: false, depthWrite: false}));
  hud.position.set(0, -.26, -1.15); hud.scale.set(.92, .23, 1); hud.visible = false;
  hud.renderOrder = 1000; camera.add(hud);
  function label(text) {
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#101522ed'; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#e9f4ff'; ctx.font = '26px sans-serif';
    const words = String(text).slice(0, 220).split(/\s+/); let line = '', y = 40;
    for (const word of words) {
      if (ctx.measureText(line + ' ' + word).width > 710 && line) {
        ctx.fillText(line, 24, y); y += 34; line = '';
      }
      if (y > 165) break;
      line += (line ? ' ' : '') + word;
    }
    if (y <= 165) ctx.fillText(line, 24, y);
    texture.needsUpdate = true;
  }
  function snapshot() {
    return {state, supported, presenting: Boolean(session && renderer.xr.isPresenting), controlsEnabled: controls.enabled,
      referenceSpace, visibility: session?.visibilityState || null, poseAvailable,
      frames: frameCount, views: lastViewCount, connectedControllers: connected,
      selections: selectionCount, lastSelection, camera: camera.position.toArray(),
      rig: rig.position.toArray(), history: history.map(row => ({...row}))};
  }
  function publish() {
    box.dataset.state = state; box.dataset.frames = String(frameCount);
    box.dataset.selections = String(selectionCount); box.dataset.views = String(lastViewCount);
    const current = snapshot(); diagnostics?.record(current);
    document.dispatchEvent(new CustomEvent('keum-xr-state', {detail: current}));
  }
  function setState(next, message) {
    state = next; status.textContent = message;
    history.push({state: next, at: performance.now()});
    if (history.length > 40) history.shift();
    publish();
  }
  function visible(object) {
    for (let node = object; node; node = node.parent) if (!node.visible) return false;
    return true;
  }
  for (let index = 0; index < 2; index++) {
    const controller = renderer.xr.getController(index);
    rig.add(controller); controllers.push(controller);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(), new THREE.Vector3(0, 0, -1)]),
    new THREE.LineBasicMaterial({color: index ? 0xfbbf24 : 0x7dd3fc}));
    line.name = 'selection-ray'; line.scale.z = 25; controller.add(line);
    controller.addEventListener('connected', () => { connected++; publish(); });
    controller.addEventListener('disconnected', () => { connected = Math.max(0, connected - 1); publish(); });
    controller.addEventListener('select', () => {
      if (!session || state !== 'presenting' || !poseAvailable || session.visibilityState !== 'visible') return;
      controller.updateWorldMatrix(true, false);
      ray.ray.origin.setFromMatrixPosition(controller.matrixWorld);
      ray.ray.direction.set(0, 0, -1).transformDirection(controller.matrixWorld);
      const hit = ray.intersectObjects(getPickables().filter(visible), false)[0];
      if (!hit) return;
      lastSelection = String(hit.object.userData.id); selectionCount++;
      label(lastSelection + ' · ' + (hit.object.userData.label || hit.object.userData.title || '') + '\nЗапись реестра; научная проверка учитывается отдельно.');
      onPick(hit.object); publish();
    });
  }
  function restoreDesktop() {
    rig.position.set(0, 0, 0); rig.quaternion.identity();
    if (saved) {
      camera.position.copy(saved.position); camera.quaternion.copy(saved.quaternion);
      controls.target.copy(saved.target); controls.enabled = saved.enabled; saved = null;
    }
    camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix();
    if (controls.enabled) controls.update();
    hud.visible = false; poseAvailable = false; lastViewCount = 0;
  }
  function visibilityChanged() {
    if (!session) return;
    const active = session.visibilityState === 'visible';
    hud.visible = active;
    setState(active ? 'presenting' : 'suspended', active ? 'VR включён. Наведите контроллер и нажмите триггер.' : 'Сеанс VR приостановлен системой.');
  }
  function ended() {
    session?.removeEventListener('visibilitychange', visibilityChanged);
    session?.removeEventListener('end', ended);
    session = null; busy = false; referenceSpace = null;
    restoreDesktop(); button.textContent = 'Войти в VR'; button.disabled = !supported || contextLost;
    setState(contextLost ? 'context-lost' : 'ready', contextLost ? 'Графический контекст потерян. Ожидание восстановления…' : 'Сеанс завершён. Обычный обзор восстановлен.');
  }
  async function enter() {
    if (busy || disposed || contextLost || !supported) return;
    if (session) {
      busy = true; button.disabled = true;
      try { await session.end(); } catch (error) {
        busy = false; button.disabled = false;
        setState('error', 'Не удалось завершить VR: ' + error.message);
      }
      return;
    }
    busy = true; button.disabled = true; setState('requesting', 'Ожидание разрешения на VR…');
    let requested = null;
    try {
      requested = await navigator.xr.requestSession('immersive-vr', {
        optionalFeatures: ['local-floor', 'bounded-floor', 'dom-overlay'], domOverlay: {root: document.body}});
      if (disposed || contextLost) { await requested.end(); return; }
      session = requested;
      session.addEventListener('end', ended);
      session.addEventListener('visibilitychange', visibilityChanged);
      try { await session.requestReferenceSpace('local-floor'); referenceSpace = 'local-floor'; }
      catch { referenceSpace = 'local'; }
      saved = {position: camera.position.clone(), quaternion: camera.quaternion.clone(),
        target: controls.target.clone(), enabled: controls.enabled};
      controls.enabled = false;
      rig.position.fromArray(origin); if (referenceSpace === 'local') rig.position.y += 1.6;
      camera.position.set(0, 0, 0); camera.quaternion.identity();
      renderer.xr.setReferenceSpaceType(referenceSpace);
      await renderer.xr.setSession(session);
      if (!session) return;
      busy = false; button.disabled = false; button.textContent = 'Выйти из VR';
      label('Наведите контроллер на объект и нажмите триггер.');
      visibilityChanged();
    } catch (error) {
      if (requested) { try { await requested.end(); } catch { /* Already ended. */ } }
      session = null; busy = false; restoreDesktop();
      button.textContent = 'Повторить вход в VR'; button.disabled = contextLost;
      setState('error', error.name === 'NotAllowedError' ? 'Доступ к VR не разрешён. Можно повторить вход.' : 'Не удалось включить VR: ' + error.message);
    }
  }
  async function checkSupport() {
    if (session || busy || disposed) return;
    if (!window.isSecureContext) { setState('unavailable', 'Для VR откройте HTTPS или localhost.'); return; }
    if (!navigator.xr) { setState('unavailable', 'Этот браузер не предоставляет WebXR. Обычный 3D-обзор доступен.'); return; }
    try {
      supported = await navigator.xr.isSessionSupported('immersive-vr');
      button.disabled = !supported || contextLost; button.textContent = supported ? 'Войти в VR' : 'VR недоступен';
      setState(supported ? 'ready' : 'unavailable', supported ? 'Устройство поддерживает VR. Вход — только по нажатию.' : 'Совместимая гарнитура не обнаружена. Обычный 3D-обзор доступен.');
    } catch (error) { setState('unavailable', 'Проверка WebXR не удалась: ' + error.message); }
  }
  function contextLostHandler(event) {
    event.preventDefault(); contextLost = true; button.disabled = true;
    setState('context-lost', 'Графический контекст потерян. Ожидание восстановления…');
    session?.end().catch(() => {});
  }
  function contextRestoredHandler() { contextLost = false; checkSupport(); }
  function hide() { session?.end().catch(() => {}); }
  renderer.domElement.addEventListener('webglcontextlost', contextLostHandler);
  renderer.domElement.addEventListener('webglcontextrestored', contextRestoredHandler);
  window.addEventListener('pagehide', hide);
  navigator.xr?.addEventListener('devicechange', checkSupport);
  button.addEventListener('click', enter); checkSupport();
  return {
    snapshot,
    update(frame) {
      if (!renderer.xr.isPresenting || !session) return;
      if (state === 'presenting') diagnostics?.frame();
      frameCount++;
      const pose = frame?.getViewerPose(renderer.xr.getReferenceSpace());
      poseAvailable = Boolean(pose); lastViewCount = pose?.views.length || 0;
      hud.visible = poseAvailable && session.visibilityState === 'visible';
      if (frameCount % 30 === 0) publish();
    },
    async dispose() {
      disposed = true; if (session) await session.end();
      diagnostics?.dispose();
      button.removeEventListener('click', enter); navigator.xr?.removeEventListener('devicechange', checkSupport);
      window.removeEventListener('pagehide', hide);
      renderer.domElement.removeEventListener('webglcontextlost', contextLostHandler);
      renderer.domElement.removeEventListener('webglcontextrestored', contextRestoredHandler);
      for (const controller of controllers) {
        controller.children.forEach(child => { child.geometry?.dispose(); child.material?.dispose(); });
        rig.remove(controller);
      }
      texture.dispose(); hud.material.dispose(); camera.remove(hud);
      scene.attach(camera); scene.remove(rig); box.remove();
    }
  };
}
