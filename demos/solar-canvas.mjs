import {Vector3} from 'three';

// Orthographic projection of the lit hemisphere. The terminator is a half ellipse.
export function paintMoon(ctx, x, y, radius, lit, rotation) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(rotation);
  ctx.beginPath();
  ctx.arc(0, 0, radius, 0, 2 * Math.PI);
  ctx.fillStyle = '#496381';
  ctx.fill();
  ctx.beginPath();
  ctx.arc(0, 0, radius, -Math.PI / 2, Math.PI / 2);
  ctx.ellipse(0, 0, Math.abs(1 - 2 * lit) * radius, radius, 0,
    Math.PI / 2, -Math.PI / 2, lit < .5);
  ctx.fillStyle = '#e6f1ff';
  ctx.fill();
  ctx.restore();
}

// Keep the same perspective cameras, orbit controls and world coordinates without WebGL.
export function createCanvasRenderer(canvas, model, marker, rays) {
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Canvas 2D unavailable');
  const point = new Vector3();
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  let width, height;

  function setSize(w, h) {
    width = w;
    height = h;
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
  }

  function circle(x, y, radius, fill, stroke) {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.stroke();
    }
  }

  // Inverse perspective map of the far wall, cached while the camera is fixed.
  const source = model.surface.material.map.image;
  const terrain = source.getContext('2d').getImageData(0, 0, source.width, source.height).data;
  const wall = document.createElement('canvas');
  let lastView;
  function paintWall(camera, focal) {
    const key = [width, height, focal, ...camera.matrixWorld.elements].join(',');
    if (key !== lastView) {
      lastView = key;
      wall.width = Math.ceil(width / 2);
      wall.height = Math.ceil(height / 2);
      const layer = wall.getContext('2d');
      const pixels = layer.createImageData(wall.width, wall.height);
      const origin = camera.position;
      const c = origin.lengthSq() - model.radius**2;
      for (let y = 0; y < wall.height; y++) {
        for (let x = 0; x < wall.width; x++) {
          point.set(2*x-width/2, height/2-2*y, -focal).normalize().applyQuaternion(camera.quaternion);
          const b = origin.dot(point);
          if (b*b < c) continue;
          point.multiplyScalar(Math.sqrt(b*b-c)-b).add(origin).normalize();
          const u = Math.round((.5 + Math.atan2(-point.z, point.x)/(2*Math.PI)) * (source.width-1));
          const v = Math.round(Math.acos(point.y)/Math.PI * (source.height-1));
          const i = 4*(v*source.width + u);
          pixels.data.set(terrain.subarray(i, i+4), 4*(y*wall.width + x));
        }
      }
      layer.putImageData(pixels, 0, 0);
    }
    ctx.globalAlpha = model.surface.material.opacity;
    ctx.drawImage(wall, 0, 0, width, height);
    ctx.globalAlpha = 1;
  }
  function render(scene, camera) {
    scene.updateMatrixWorld();
    camera.updateMatrixWorld();
    ctx.clearRect(0, 0, width, height);
    const focal = camera.projectionMatrix.elements[5] * height / 2;
    const distance = camera.position.length();
    function project(v) {
      v.project(camera);
      v.x = (1 + v.x) * width / 2;
      v.y = (1 - v.y) * height / 2;
      return v;
    }
    // Both cameras point at the common centre. The limb is the tangent cone.
    function globe(radius, rgb) {
      const r = focal * radius / Math.sqrt(distance ** 2 - radius ** 2);
      const x = width / 2, y = height / 2;
      const gradient = ctx.createRadialGradient(x, y, 0, x, y, r);
      for (const [stop, opacity] of [[0, .04], [.82, .13], [1, .48]]) {
        gradient.addColorStop(stop, 'rgba(' + rgb + ',' + opacity + ')');
      }
      circle(x, y, r, gradient, 'rgb(' + rgb + ')');
    }
    if (model.shell.visible) {
      paintWall(camera, focal);
      if (marker.visible) globe(model.radius, '75,166,166');
    }
    if (model.crystal.visible) globe(model.crystalRadius, '195,172,255');
    if (model.sky.visible) {
      globe(model.starRadius, '113,159,230');
      if (model.constellations.visible) {
        const coords = model.constellations.geometry.attributes.position;
        ctx.beginPath();
        for (let i = 0; i < coords.count; i++) {
          project(point.fromBufferAttribute(coords, i).applyMatrix4(model.constellations.matrixWorld));
          if (i % 2) ctx.lineTo(point.x, point.y);
          else ctx.moveTo(point.x, point.y);
        }
        ctx.strokeStyle = 'rgba(190,218,255,.32)';
        ctx.stroke();
      }
      for (const stars of model.sky.children) {
        if (!stars.isPoints) continue;
        const positions = stars.geometry.getAttribute('position');
        ctx.fillStyle = '#d5e6ff';
        const size = Math.max(.6, 2.2 * stars.material.size);
        ctx.globalAlpha = Math.min(1, stars.material.size + .24);
        for (let i = 0; i < positions.count; i++) {
          project(point.fromBufferAttribute(positions, i).applyMatrix4(stars.matrixWorld));
          ctx.fillRect(point.x - size / 2, point.y - size / 2, size, size);
        }
      }
    }
    ctx.globalAlpha = 1;
    for (const path of [model.sunPath, model.moonPath]) {
      if (!path.visible) continue;
      const track = path.geometry.getAttribute('position');
      ctx.beginPath();
      for (let i = 0; i < track.count; i++) {
        project(point.fromBufferAttribute(track, i));
        ctx.lineTo(point.x, point.y);
      }
      ctx.strokeStyle = path === model.sunPath ? '#f2ba62' : '#b2c8e7';
      ctx.stroke();
    }
    const sun = project(point.copy(model.sun.position));
    const x = sun.x, y = sun.y;
    if (marker.visible) {
      ctx.setLineDash([5, 4]);
      for (const ray of rays) {
        if (!ray.visible) continue;
        const positions = ray.geometry.attributes.position;
        ctx.beginPath();
        for (let i = 0; i < positions.count; i++) {
          project(point.fromBufferAttribute(positions, i));
          ctx.lineTo(point.x, point.y);
        }
        ctx.strokeStyle = ray.material.color.getStyle();
        ctx.stroke();
      }
      ctx.setLineDash([]);
      const observer = project(point.copy(marker.position));
      circle(observer.x, observer.y, 4, '#81ded5');
    }
    function depthOf(body) {
      return -point.copy(body.position).applyMatrix4(camera.matrixWorldInverse).z;
    }
    function drawSun() {
      const radius = model.sunBody.geometry.parameters.radius * model.sunBody.scale.x * focal / depthOf(model.sun);
      if (marker.visible) circle(x, y, radius * 1.5, 'rgba(255,176,66,.22)');
      circle(x, y, radius, '#ffd36a');
    }
    function drawMoon() {
      if (!model.moon.visible) return;
      const {moon, moonBody} = model;
      const radius = moonBody.geometry.parameters.radius * moonBody.scale.x * focal / depthOf(moon);
      const view = camera.position.clone().sub(moon.position).normalize();
      const light = model.sun.position.clone().sub(moon.position).normalize();
      const pos = project(point.copy(moon.position));
      paintMoon(ctx, pos.x, pos.y, radius, (1 + light.dot(view)) / 2, Math.atan2(y - pos.y, x - pos.x));
    }
    const moonCloser = depthOf(model.moon) < depthOf(model.sun);
    if (!moonCloser) drawMoon();
    drawSun();
    if (moonCloser) drawMoon();
  }
  return {setSize, render};
}
