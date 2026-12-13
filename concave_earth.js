import * as THREE from 'three';
import {createTerrain} from './demos/terrain.mjs';
import {stars, patterns} from './demos/atlas-data.mjs';
import {lunarData} from './demos/lunar-data.mjs';
import {DEFAULTS, SCENE_RADII, sourceGeometry} from './demos/concave-physics.mjs';

/**
 * Symbolic concave-Earth visualization. NOT a geophysical model.
 * A globe of stars is placed INSIDE a hollow inward-facing terrestrial shell.
 * XHIP catalogue and D3-Celestial constellation segments in equatorial coordinates.
 */
export function createConcaveEarth(scene,{radius=SCENE_RADII.earth,starRadius=radius*SCENE_RADII.stars/SCENE_RADII.earth,starCount=stars.length}={}){
  const kmToScene = radius / DEFAULTS.earthRadiusKm;
  const sunRadius = 1.25, coronaRadius = 1.5 * sunRadius;
  const moonRadius = .78;
  const gap = (radius - starRadius) / 4;
  const moonOrbit = starRadius + gap, crystalRadius = radius - gap;
  const lunarDisk = lunarData.radiusKm * kmToScene;
  function solarAt(degrees) {
    return sourceGeometry({geometry: 'concave', orbitalPhaseDeg: degrees}, starRadius / kmToScene);
  }
  const initialSun = solarAt(0);
  const sunOrbit = initialSun.orbitRadiusKm * kmToScene;
  const envelope = Math.max(coronaRadius, initialSun.diskRadiusKm * kmToScene);
  const moonEnvelope = Math.max(moonRadius, lunarDisk);
  if (!(starRadius < moonOrbit - moonEnvelope && moonOrbit + moonEnvelope < sunOrbit - envelope &&
        sunOrbit + envelope < crystalRadius && crystalRadius < radius)) {
    throw new RangeError('Insufficient clearance between the stars, Moon, Sun and crystal sphere');
  }
  const earth=new THREE.Group();earth.name='Concave Earth (symbolic)';scene.add(earth);
  const shell=new THREE.Group();earth.add(shell);
  const {surface, texture: tex, setReliefScale} = createTerrain(radius, kmToScene);
  shell.add(surface);
  // Edge light makes the two concentric surfaces legible through one another.
  function rim(r, tint, opacity) {
    return new THREE.Mesh(new THREE.SphereGeometry(r, 96, 64), new THREE.ShaderMaterial({
      uniforms: {tint: {value: new THREE.Color(tint)}, opacity: {value: opacity}},
      transparent: true, depthWrite: false, side: THREE.DoubleSide,
      vertexShader: `
        varying vec3 normalView;
        varying vec3 positionView;
        void main() {
          vec4 p = modelViewMatrix * vec4(position, 1.);
          normalView = normalMatrix * normal;
          positionView = p.xyz;
          gl_Position = projectionMatrix * p;
        }`,
      fragmentShader: `
        uniform vec3 tint;
        uniform float opacity;
        varying vec3 normalView;
        varying vec3 positionView;
        void main() {
          float incidence = abs(dot(normalize(normalView), normalize(positionView)));
          gl_FragColor = vec4(tint, opacity * pow(1. - incidence, 3.));
          #include <colorspace_fragment>
        }`
    }));
  }
  const shellRim = rim(radius, 0x5caeae, .33);
  shell.add(shellRim);
  const crystal = rim(crystalRadius, 0xc3acff, .78);
  crystal.name = 'Crystal sphere (hypothesis)';
  earth.add(crystal);
  const sky = new THREE.Group();
  sky.name = 'Star Globe';
  sky.rotation.order = 'ZXY'; // Tilt the polar axis, then spin about local Y.
  earth.add(sky);
  sky.add(rim(starRadius, 0x85a9ed, .48));
  function equatorial(ra, dec) {
    const a = THREE.MathUtils.degToRad(ra), d = THREE.MathUtils.degToRad(dec);
    return new THREE.Vector3(Math.cos(d)*Math.cos(a), Math.sin(d), -Math.cos(d)*Math.sin(a))
      .multiplyScalar(starRadius);
  }
  const groups = Array.from({length: 4}, () => ({positions: [], colors: []}));
  const color = new THREE.Color();
  for (const [, ra, dec, mag, bv] of stars.slice(0, starCount)) {
    const star = equatorial(ra, dec);
    const group = groups[mag < 1.6 ? 3 : mag < 3 ? 2 : mag < 4.5 ? 1 : 0];
    color.set(0xa6c9ff).lerp(new THREE.Color(0xffffff), THREE.MathUtils.clamp((bv+.3)/.8, 0, 1));
    color.lerp(new THREE.Color(0xffaf69), THREE.MathUtils.clamp((bv-.5)/1.3, 0, 1));
    color.multiplyScalar(THREE.MathUtils.clamp(1.25 - .15*mag, .3, 1));
    group.positions.push(star.x, star.y, star.z);
    group.colors.push(color.r, color.g, color.b);
  }
  const dot = document.createElement('canvas');
  dot.width = dot.height = 32;
  const brush = dot.getContext('2d');
  const halo = brush.createRadialGradient(16, 16, 0, 16, 16, 16);
  halo.addColorStop(0, 'white');
  halo.addColorStop(.28, 'white');
  halo.addColorStop(.50, 'rgba(255,255,255,.48)');
  halo.addColorStop(1, 'rgba(255,255,255,0)');
  brush.fillStyle = halo;
  brush.fillRect(0, 0, 32, 32);
  const sprite = new THREE.CanvasTexture(dot);
  const starMaterials = [];
  for (const [index, group] of groups.entries()) {
    const size = [.34, .54, .82, 1.25][index];
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(group.positions, 3));
    geometry.setAttribute('color', new THREE.Float32BufferAttribute(group.colors, 3));
    const material = new THREE.PointsMaterial({
      map: sprite, size, vertexColors: true, transparent: true, depthWrite: false,
      blending: THREE.AdditiveBlending
    });
    starMaterials.push({material, size});
    sky.add(new THREE.Points(geometry, material));
  }

  const segments = [];
  for (const [, lines] of patterns) {
    for (const line of lines) {
      for (let i = 1; i < line.length; i++) {
        const a = equatorial(...line[i-1]), b = equatorial(...line[i]);
        const parts = Math.ceil(a.angleTo(b) / .04);
        let last = a;
        for (let j = 1; j <= parts; j++) {
          const next = a.clone().lerp(b, j / parts).setLength(starRadius);
          segments.push(last, next);
          last = next;
        }
      }
    }
  }
  const constellations = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(segments),
    new THREE.LineBasicMaterial({color: 0xb5d2ff, transparent: true, opacity: .29, depthWrite: false}));
  sky.add(constellations);

  const grid = new THREE.Group();
  sky.add(grid);
  function guide(vertices, color, opacity) {
    grid.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(vertices),
      new THREE.LineBasicMaterial({color, transparent: true, opacity, depthWrite: false})));
  }
  for (const latitude of [-60, -30, 0, 30, 60]) {
    const angle = THREE.MathUtils.degToRad(latitude);
    const ring = starRadius * Math.cos(angle);
    const vertices = [];
    for (let k = 0; k <= 128; k++) {
      const t = k * Math.PI / 64;
      vertices.push(new THREE.Vector3(ring * Math.cos(t), starRadius * Math.sin(angle), ring * Math.sin(t)));
    }
    guide(vertices, latitude === 0 ? 0x92beff : 0x9bbafa, latitude === 0 ? .9 : .25);
  }
  for (let i = 0; i < 6; i++) {
    const longitude = i * Math.PI / 6;
    const vertices = [];
    for (let k = 0; k <= 128; k++) {
      const t = k * Math.PI / 64;
      vertices.push(new THREE.Vector3(starRadius * Math.cos(t) * Math.cos(longitude),
        starRadius * Math.sin(t), starRadius * Math.cos(t) * Math.sin(longitude)));
    }
    guide(vertices, 0x9bbafa, .22);
  }
  const pole = Math.min(starRadius * 1.16, (radius + starRadius) / 2);
  guide([new THREE.Vector3(0, -pole, 0), new THREE.Vector3(0, pole, 0)], 0xf3bd7a, .60);
  const core=new THREE.Mesh(new THREE.SphereGeometry(.65,24,16),new THREE.MeshBasicMaterial({color:0xffdca4,transparent:true,opacity:.25,depthWrite:false}));sky.add(core);
  // Sun and Moon: symbolic local luminaries, both strictly INSIDE the concave shell.
  // Both tracks lie outside the stars and inside the crystal sphere.
  const luminaries=new THREE.Group();luminaries.name='Sun and Moon';earth.add(luminaries);
  const sun=new THREE.Group();sun.name='Sun';luminaries.add(sun);
  const sunBody=new THREE.Mesh(new THREE.SphereGeometry(sunRadius,40,28),new THREE.MeshBasicMaterial({color:0xffd36a,fog:false}));sun.add(sunBody);
  const corona=new THREE.Mesh(new THREE.SphereGeometry(coronaRadius,32,24),new THREE.MeshBasicMaterial({color:0xffae3b,fog:false,transparent:true,opacity:.17,depthWrite:false}));sun.add(corona);
  const sunlight=new THREE.PointLight(0xffd79a,35,2*radius,1.5);sun.add(sunlight);
  const moon=new THREE.Group();moon.name='Moon';luminaries.add(moon);
  // Keep the terminator legible through the transparent globe in both camera modes.
  const toSun = new THREE.Vector3();
  const moonBody = new THREE.Mesh(new THREE.SphereGeometry(moonRadius, 48, 32),
    new THREE.ShaderMaterial({
      uniforms: {toSun: {value: toSun}},
      vertexShader: `
        varying vec3 n;
        void main() {
          n = normal;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
        }`,
      fragmentShader: `
        varying vec3 n;
        uniform vec3 toSun;
        void main() {
          float day = smoothstep(-.012, .012, dot(normalize(n), toSun));
          gl_FragColor = vec4(mix(vec3(.066,.123,.22), vec3(.79,.88,1.), day), 1.);
          #include <colorspace_fragment>
        }`
    }));
  moon.add(moonBody);
  function orbitLine(points, color) {
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),
      new THREE.LineBasicMaterial({color, transparent: true, opacity: .58, depthWrite: false}));
    luminaries.add(line);
    return line;
  }
  const sunTrack = [], moonTrack = [];
  function lunarPoint(phase, target) {
    return target.set(moonOrbit * Math.cos(phase), moonOrbit * Math.sin(phase) * Math.sin(lunarData.tiltRad),
      moonOrbit * Math.sin(phase) * Math.cos(lunarData.tiltRad));
  }
  for (let k = 0; k <= 192; k++) {
    sunTrack.push(new THREE.Vector3().fromArray(solarAt(360 * k / 192).position).multiplyScalar(kmToScene));
    moonTrack.push(lunarPoint(2 * Math.PI * k / 192, new THREE.Vector3()));
  }
  const sunPath = orbitLine(sunTrack, 0xffc66b);
  sunPath.material.opacity = .92;
  sunPath.material.fog = false;
  const moonPath = orbitLine(moonTrack, 0xb2c8e7);
  let sunPhase, solarGeometry, angularDisk = false;
  let moonPhase = 2.5, sunSpeed = .035, moonSpeed = .065;
  const observer = new THREE.Vector3().fromArray(initialSun.observer).multiplyScalar(kmToScene);
  function setMoonPhase(radians) {
    moonPhase = THREE.MathUtils.euclideanModulo(radians, 2 * Math.PI);
    lunarPoint(moonPhase, moon.position);
    toSun.subVectors(sun.position, moon.position).normalize();
  }
  function sizeSun() {
    const diskRadius = solarGeometry.diskRadiusKm * kmToScene;
    sunBody.scale.setScalar(angularDisk ? diskRadius / sunRadius : 1);
    corona.visible = !angularDisk;
  }
  function setSunPhase(radians) {
    sunPhase = THREE.MathUtils.euclideanModulo(radians, 2 * Math.PI);
    solarGeometry = solarAt(THREE.MathUtils.radToDeg(sunPhase));
    sun.position.fromArray(solarGeometry.position).multiplyScalar(kmToScene);
    sizeSun();
    toSun.subVectors(sun.position, moon.position).normalize();
  }
  setSunPhase(0);
  setMoonPhase(moonPhase);
  let enabled=true,rotationSpeed=.012;
  return {
    earth,shell,sky,sun,sunBody,sunPath,moon,moonBody,moonPath,luminaries,radius,starRadius,kmToScene,
    crystal, crystalRadius, moonOrbit, surface, constellations, setReliefScale,
    solarEnvelope: crystalRadius,
    get solarGeometry() { return solarGeometry; },
    get solarDiskRadiusKm() { return solarGeometry.diskRadiusKm; },
    get sunPhase() { return sunPhase; },
    get moonPhase() { return moonPhase; },
    get lunarGeometry() {
      const toObserver = observer.clone().sub(moon.position);
      const distanceKm = toObserver.length() / kmToScene;
      toObserver.normalize();
      return {
        distanceKm,
        angularRadiusRad: Math.asin(lunarData.radiusKm / distanceKm),
        elevationDeg: THREE.MathUtils.radToDeg(Math.asin(toObserver.y)),
        illuminated: THREE.MathUtils.clamp((1 + toObserver.dot(toSun)) / 2, 0, 1)
      };
    },
    setSunPhase,
    setMoonPhase,
    setAngularDisks(value) {
      angularDisk = value;
      moonBody.scale.setScalar(value ? lunarDisk / moonRadius : 1);
      sizeSun();
      for (const {material, size} of starMaterials) material.size = size * (value ? .28 : 1);
    },
    setPathsVisible(value) {
      sunPath.visible = value;
      moonPath.visible = value && moon.visible;
    },
    setMoonVisible(value) {
      moon.visible = value;
      moonPath.visible = value && sunPath.visible;
    },
    get visible(){return enabled;},
    setVisible(v){enabled=!!v;earth.visible=enabled;},
    setShellOpacity(v){surface.material.opacity=THREE.MathUtils.clamp(v,0,.85);shellRim.material.uniforms.opacity.value=surface.material.opacity;},
    setStarRotationSpeed(v){rotationSpeed=Number(v)||0;},
    get starPhase(){return sky.rotation.y;},
    setStarPhase(radians){sky.rotation.y=THREE.MathUtils.euclideanModulo(radians,2*Math.PI);},
    setAxialTilt(radians){sky.rotation.z=radians;},
    setGridVisible(v){grid.visible=!!v;},
    setConstellationsVisible(v){constellations.visible=!!v;},
    setLuminariesVisible(v){luminaries.visible=!!v;},
    setSunSpeed(v){sunSpeed=THREE.MathUtils.clamp(Number(v)||0,0,.2);},
    setMoonSpeed(v){moonSpeed=THREE.MathUtils.clamp(Number(v)||0,0,.4);},
    update(dt) {
      if (!enabled || dt === 0) return;
      sky.rotation.y = THREE.MathUtils.euclideanModulo(sky.rotation.y + rotationSpeed * dt, 2 * Math.PI);
      if (sunSpeed) setSunPhase(sunPhase + sunSpeed * dt);
      if (moonSpeed) setMoonPhase(moonPhase + moonSpeed * dt);
    },
    dispose(){
      earth.removeFromParent();
      earth.traverse(object => {
        object.geometry?.dispose();
        object.material?.dispose();
      });
      tex.dispose();
      sprite.dispose();
    }
  };
}
