"""Exercise the interactive globe in the packaged offline atlas with Chromium."""
from contextlib import ExitStack
import math
import os
from pathlib import Path
import tempfile
import unittest
import zipfile

from labs.concave.export_solar import BUNDLE, standalone
from web_support.offline import ROOT, bundle
from web_support.smoke_offline import local_server

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium for the WebGL checks")
class StarGlobeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        cls.output = ROOT / "build" / "star-globe"
        cls.output.mkdir(parents=True, exist_ok=True)
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=cls.output)))
        bundle(temp / "atlas.zip")
        with zipfile.ZipFile(temp / "atlas.zip") as archive:
            archive.extractall(temp / "atlas")
        cls.local_html = temp / "atlas/demos/solar-orbit.html"
        cls.standalone = temp / "solar-orbit.html"
        cls.standalone.write_text(standalone(BUNDLE.read_text()))
        cls.base = stack.enter_context(local_server(temp / "atlas"))
        playwright = stack.enter_context(sync_playwright())
        cls.browser = stack.enter_context(playwright.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        ))

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1360, "height": 900},
                                          reduced_motion="reduce")
        self.addCleanup(self.page.close)
        self.errors = []

        def allow_local(route):
            if route.request.url.startswith((self.base + "/", self.standalone.parent.as_uri() + "/")):
                route.continue_()
            else:
                self.errors.append(route.request.url)
                route.abort()

        self.page.route("**/*", allow_local)
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("console", lambda msg: self.errors.append(msg.text) if msg.type == "error" else None)
        self.page.goto(self.base + "/demos/star-globe.html")
        self.page.get_by_role("button", name="Запустить вращение").wait_for()
        self.assertTrue(self.page.locator("#error").is_hidden())

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_atlas_earth_preset_and_camera(self):
        page = self.page
        page.goto(self.base + "/")
        page.wait_for_function("document.body.dataset.catalogReady === 'true'")
        page.locator("#preset").select_option("earth")
        page.locator("#pause").click()
        page.locator("#preset").scroll_into_view_if_needed()
        page.screenshot(path=self.output / "atlas-orbit.png")
        page.locator("#earth-camera").click()
        self.assertEqual(page.locator("#earth-camera").inner_text(), "Внешний обзор")
        page.locator("#reset").click()
        self.assertEqual(page.locator("#earth-camera").inner_text(), "Внутри Земли")

    def test_enclosure_and_tilted_rotation(self):
        result = self.page.evaluate("""async () => {
          const THREE = await import('three');
          const {createConcaveEarth} = await import('../concave_earth.js');
          const scene = new THREE.Scene();
          const model = createConcaveEarth(scene, {radius: 29, starRadius: 17, starCount: 1600});
          model.setAxialTilt(Math.PI / 3);
          model.setStarRotationSpeed(-Math.PI / 2);
          model.update(1);
          scene.updateMatrixWorld();
          const radii = [];
          for (const group of model.sky.children.filter(child => child.isPoints)) {
            const positions = group.geometry.getAttribute('position');
            for (let i = 0; i < positions.count; i++) {
              const point = new THREE.Vector3().fromBufferAttribute(positions, i);
              radii.push(group.localToWorld(point).length());
            }
          }
          const pole = model.sky.localToWorld(new THREE.Vector3(0, 1, 0)).toArray();
          const phase = model.starPhase;
          model.dispose();
          return {radii, pole, phase};
        }""")
        self.assertEqual(len(result["radii"]), 1600)
        self.assertLess(max(abs(r - 17) for r in result["radii"]), .00001)
        self.assertAlmostEqual(result["pole"][1], .5)
        self.assertAlmostEqual(result["phase"], 1.5 * math.pi)

    def test_playback_views_and_mobile(self):
        page = self.page
        phase = page.locator("#phase")
        canvas = page.locator("canvas")
        page.screenshot(path=self.output / "outside.png")
        phase.fill("90")
        self.assertEqual(page.locator("#phase-value").inner_text(), "90,0°")
        page.locator("#speed").fill("-10")
        page.locator("#play").click()
        page.wait_for_function("Number(document.querySelector('#phase').value) < 89")
        page.locator("#play").click()
        frozen = phase.input_value()
        before = canvas.screenshot()
        page.locator("#tilt").fill("-45")
        self.assertNotEqual(before, canvas.screenshot())
        self.assertEqual(frozen, phase.input_value())
        for layer in ("grid", "shell", "patterns", "lights"):
            before = canvas.screenshot()
            page.locator("#" + layer).click()
            self.assertNotEqual(before, canvas.screenshot(), layer)
            page.locator("#" + layer).click()
        page.get_by_text("У поверхности", exact=True).click()
        self.assertEqual(page.locator("#view-label").inner_text(), "У внутренней поверхности")
        # Sample the rendered frame: a changed label alone cannot verify the camera.
        page.wait_for_function("""() => {
          const canvas = document.querySelector('canvas');
          const gl = canvas.getContext('webgl2');
          const pixels = new Uint8Array(4 * 64);
          gl.readPixels(canvas.width >> 1, canvas.height >> 1, 64, 1,
                        gl.RGBA, gl.UNSIGNED_BYTE, pixels);
          return pixels.some((channel, i) => i % 4 === 3 && channel > 0);
        }""")
        page.screenshot(path=self.output / "inside.png")
        page.set_viewport_size({"width": 390, "height": 844})
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.screenshot(path=self.output / "mobile.png", full_page=True)

    def test_orbit_clearances_for_different_globes(self):
        results = self.page.evaluate("""async () => {
          const THREE = await import('three');
          const {createConcaveEarth} = await import('../concave_earth.js');
          const scene = new THREE.Scene();
          const clearances = [];
          for (const [radius, starRadius] of [[29, 17], [27, 12], [35, 23]]) {
            const model = createConcaveEarth(scene, {radius, starRadius});
            const envelope = Math.max(...model.sun.children.filter(o => o.isMesh)
              .map(o => o.geometry.parameters.radius));
            for (let i = 0; i <= 360; i++) {
              model.update(.5);
              const d = model.sun.position.length();
              clearances.push(d - envelope - starRadius, radius - d - envelope,
                model.moon.position.length() - starRadius - .78,
                d - envelope - model.moon.position.length() - .78,
                model.crystalRadius - d - envelope, radius - model.crystalRadius);
            }
            model.dispose();
          }
          let rejected = false;
          try { createConcaveEarth(scene, {radius: 20, starRadius: 17}); }
          catch (error) { rejected = error instanceof RangeError; }
          return [Math.min(...clearances), rejected, scene.children.length];
        }""")
        self.assertGreater(results[0], 0)
        self.assertEqual(results[1:], [True, 0])

    def test_solar_positions_and_apparent_disk_match_laboratory(self):
        result = self.page.evaluate("""async () => {
          const THREE = await import('three');
          const {createConcaveEarth} = await import('../concave_earth.js');
          const {sourceGeometry} = await import('./concave-physics.mjs');
          const model = createConcaveEarth(new THREE.Scene(), {radius: 29, starRadius: 17});
          let maxError = 0, diskError = 0;
          model.setAngularDisks(true);
          const body = model.sun.children.find(o => o.isMesh);
          for (let deg = 0; deg <= 360; deg++) {
            model.setSunPhase(THREE.MathUtils.degToRad(deg));
            const s = sourceGeometry({geometry: 'concave', orbitalPhaseDeg: deg});
            const expected = new THREE.Vector3().fromArray(s.position).multiplyScalar(29 / 6371);
            maxError = Math.max(maxError, expected.distanceTo(model.sun.position));
            const actualRadius = body.geometry.parameters.radius * body.scale.x;
            const angle = Math.asin(actualRadius / (s.distanceKm * 29 / 6371));
            diskError = Math.max(diskError, Math.abs(s.angularRadiusRad - angle));
          }
          model.setAngularDisks(false);
          const overviewScale = body.scale.x;
          model.dispose();
          return {maxError, diskError, overviewScale};
        }""")
        self.assertLess(result["maxError"], 1e-10)
        self.assertLess(result["diskError"], 1e-12)
        self.assertEqual(result["overviewScale"], 1)

    def test_lunar_geometry_and_observer_scale(self):
        result = self.page.evaluate("""async () => {
          const THREE = await import('three');
          const {createConcaveEarth} = await import('../concave_earth.js');
          const model = createConcaveEarth(new THREE.Scene());
          model.setAngularDisks(true);
          const observer = new THREE.Vector3().fromArray(model.solarGeometry.observer);
          const distances = [], angles = [];
          for (let i = 0; i < 360; i++) {
            model.setMoonPhase(i * Math.PI / 180);
            const moon = model.moon.position.clone().divideScalar(model.kmToScene);
            const radius = model.moonBody.geometry.parameters.radius * model.moonBody.scale.x / model.kmToScene;
            distances.push(moon.distanceTo(observer));
            angles.push(2 * THREE.MathUtils.radToDeg(Math.asin(radius / moon.distanceTo(observer))));
          }
          model.setMoonPhase(0);
          const light = model.lunarGeometry.illuminated;
          model.setSunPhase(Math.PI);
          const opposite = model.lunarGeometry.illuminated;
          model.dispose();
          return [Math.min(...distances), Math.max(...distances),
            angles.reduce((a,b) => a+b) / angles.length, light + opposite];
        }""")
        for actual, expected in zip(result, (6420.6329134, 8863.72042063, .51760570355, 1)):
            self.assertAlmostEqual(actual, expected, places=7)

    def check_lunar_controls(self):
        page = self.page
        self.assertEqual(page.locator("#moon-diameter").inner_text(), "68,59 км")
        self.assertEqual("".join(page.locator("#lunar-count").inner_text().split()), "4296из4296")
        self.assertTrue(page.locator("#moon-label").is_visible())
        phase = page.locator("#moon-phase")
        solar = page.locator("#phase").input_value()
        phase.fill("90")
        self.assertEqual(page.locator("#moon-angle").inner_text(), "0,61212°")
        self.assertEqual("".join(page.locator("#moon-distance").inner_text().split()), "6420,6км")
        before = page.locator("#scene").screenshot()
        phase.fill("270")
        self.assertNotEqual(before, page.locator("#scene").screenshot())
        self.assertEqual(page.locator("#moon-angle").inner_text(), "0,44340°")
        self.assertEqual(page.locator("#phase").input_value(), solar)
        page.locator("#moon").uncheck()
        self.assertTrue(page.locator("#moon-key").is_hidden())
        self.assertTrue(page.locator("#moon-label").is_hidden())
        page.locator("#track").uncheck()
        page.locator("#moon").check()
        self.assertTrue(page.locator("#moon-key").is_hidden())
        page.locator("#track").check()
        self.assertTrue(page.locator("#moon-key").is_visible())
        page.locator("#play").click()
        page.wait_for_function("Number(document.querySelector('#moon-phase').value) > 271")
        phase.fill("143.2")
        self.assertTrue(page.get_by_role("button", name="▶ Пуск").is_visible())

    def test_ray_endpoints_length_and_tangent(self):
        result = self.page.evaluate("""async () => {
          const THREE = await import('three');
          const {setArc} = await import('./optics.mjs');
          const a = new THREE.Vector3(0,29,0), b = new THREE.Vector3(23,0,0);
          const geo = new THREE.BufferGeometry();
          const positions = new THREE.BufferAttribute(new Float32Array(65*3), 3);
          geo.setAttribute('position', positions);
          const ray = new THREE.Line(geo);
          return [0, 28.95, 51.58, 60].map(deg => {
            setArc(ray, a, b, deg * Math.PI / 180);
            const point = i => new THREE.Vector3().fromBufferAttribute(positions, i);
            const length = geo.attributes.lineDistance.getX(64) / a.distanceTo(b);
            const turn = point(1).sub(a).angleTo(b.clone().sub(a)) * 180/Math.PI;
            return [deg, point(0).distanceTo(a), point(64).distanceTo(b), length, turn];
          });
        }""")
        for deg, first, last, ratio, turn in result:
            self.assertLess(max(first, last), 1e-6)
            angle = math.radians(deg)
            self.assertAlmostEqual(ratio, angle / math.sin(angle) if angle else 1, delta=.0001)
            self.assertAlmostEqual(turn, deg * 63 / 64, delta=.001)

    def test_synchronized_utc_and_spectrum(self):
        page = self.page
        page.goto(self.standalone.as_uri())
        page.locator('#project-epoch').wait_for()
        self.assertEqual(page.locator('#site-observations tr').count(), 6)
        self.assertEqual(page.locator('#station-summary tr').count(), 7)
        self.assertEqual(page.locator('#laser-years tr').count(), 15)
        page.locator('#joint').screenshot(path=self.output / 'joint.png')
        page.locator('#epoch').fill('0')
        first = page.locator('#epoch-value').inner_text()
        page.locator('#next-epoch').click()
        self.assertNotEqual(first, page.locator('#epoch-value').inner_text())
        page.locator('#project-epoch').click()
        self.assertEqual(page.locator('#epoch-tag').inner_text(), page.locator('#epoch-value').inner_text())
        t = page.locator('#epoch-value').inner_text().split()[1]
        h, m, s = map(int, t.split(':'))
        angle = ((h*3600 + m*60 + s)/240 + 2.1223) % 360
        self.assertAlmostEqual(float(page.locator('#phase').input_value()), angle, delta=.051)
        self.assertTrue(page.get_by_role('button', name='▶ Пуск').is_visible())
        page.locator('#phase').fill('180')
        self.assertTrue(page.locator('#epoch-tag').is_hidden())
        before = page.locator('#contrasts').inner_text()
        page.locator('#sky-type').select_option('cloudy')
        self.assertNotEqual(before, page.locator('#contrasts').inner_text())
        self.assertEqual(page.locator('#spectrum polyline').count(), 2)
        self.assertEqual(page.locator('#aligned').inner_text(), '679')
        page.locator('#fields').screenshot(path=self.output / 'fields.png')
        page.set_viewport_size({"width": 390, "height": 844})
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_sky_relief_and_bending(self):
        page = self.page
        page.goto(self.standalone.as_uri())
        page.locator('#viewport[data-renderer="webgl"]').wait_for()
        self.assertIn('522,5 м', page.locator('#location').inner_text())
        page.locator('#map').click()
        # Chromium rounds the centre click to a screen pixel, wider than a DEM cell.
        coords = page.locator('#location').inner_text().split('·')[0]
        for coordinate in coords.replace('°', '').split('/'):
            self.assertLess(abs(float(coordinate.replace(',', '.'))), 1)
        page.locator('#exaggerate').check()
        page.locator('#direct').click()
        self.assertEqual(''.join(page.locator('#bent-rejected').inner_text().split()), '3513')
        self.assertEqual(page.locator('#apparent').inner_text(), page.locator('#elevation').inner_text())
        page.locator('#fit-bend').click()
        self.assertEqual(''.join(page.locator('#bent-rejected').inner_text().split()), '2409')
        self.assertEqual(page.locator('#bend-value').inner_text(), '33,071°')
        page.locator('#phase').fill('270')
        page.locator('#sunset').click()
        self.assertEqual(page.locator('#apparent').inner_text(), '0,00°')
        self.assertEqual(page.locator('#glow-level').inner_text(), '10,70 Вт/м²')
        page.locator('#emission').uncheck()
        self.assertEqual(page.locator('#gas').evaluate('e => e.style.opacity'), '0')
        page.locator('#emission').check()
        page.locator('.experiments:has(#optics)').screenshot(path=self.output / 'twilight.png')
        page.locator('#relief').screenshot(path=self.output / 'relief.png')
        page.locator('#phase').fill('37')
        page.locator('.workspace').screenshot(path=self.output / 'crystal.png')
        for layer in ('land', 'patterns', 'crystal'):
            before = page.locator('#scene').screenshot()
            page.locator('#' + layer).uncheck()
            self.assertNotEqual(before, page.locator('#scene').screenshot(), layer)

    def test_catalogue_and_terrain_coordinates(self):
        result = self.page.evaluate("""async () => {
          const THREE = await import('three');
          const {createConcaveEarth} = await import('../concave_earth.js');
          const {sampleTerrain} = await import('./terrain.mjs');
          const {patterns} = await import('./atlas-data.mjs');
          const m = createConcaveEarth(new THREE.Scene());
          const groups = m.sky.children.filter(s => s.isPoints);
          const sirius = new THREE.Vector3().fromBufferAttribute(groups.at(-1).geometry.attributes.position, 0);
          const terrain = m.surface.geometry.attributes.position;
          const errors = [];
          for (const [lon,lat] of [[87,28], [0,0], [91,31], [-69,-26]]) {
            const p = new THREE.Vector3().fromBufferAttribute(terrain, (90-lat)*361 + 180+lon);
            const z = sampleTerrain(lon,lat).metres;
            errors.push(Math.abs((m.radius-p.length())/m.kmToScene*1000 - z));
          }
          m.dispose();
          return [groups.reduce((n,g) => n + g.geometry.attributes.position.count, 0),
            new Set(patterns.map(p => p[0])).size, Math.max(...errors),
            THREE.MathUtils.radToDeg(Math.atan2(-sirius.z,sirius.x)),
            THREE.MathUtils.radToDeg(Math.asin(sirius.y/17))];
        }""")
        self.assertEqual(result[:2], [5044, 88])
        self.assertLess(result[2], .5)
        self.assertAlmostEqual(result[3], 101.2872, places=4)
        self.assertAlmostEqual(result[4], -16.7161, places=4)

    def test_solar_file_urls(self):
        for path in (self.local_html, self.standalone):
            with self.subTest(path=path):
                page = self.page
                page.goto(path.as_uri())
                page.get_by_role("button", name="▶ Пуск").click()
                page.wait_for_function("Number(document.querySelector('#phase').value) > 1")
                page.locator("#nearest").click()
                self.assertEqual(page.locator("#diameter").inner_text(), "75,58 км")
                self.assertIn("1437 / 3215", page.locator("#comparison").inner_text())
                self.assertTrue(page.locator("#error").is_hidden())

    def test_no_webgl_canvas_and_standalone(self):
        page = self.page
        page.add_init_script("""
          const getContext = HTMLCanvasElement.prototype.getContext;
          HTMLCanvasElement.prototype.getContext = function(type, ...args) {
            return type === 'webgl2' ? null : getContext.call(this, type, ...args);
          };
        """)
        for url in (self.base + "/demos/solar-orbit.html", self.standalone.as_uri()):
            with self.subTest(url=url):
                page.goto(url)
                page.locator('#viewport[data-renderer="canvas"]').wait_for()
                page.get_by_role("button", name="▶ Пуск").click()
                page.wait_for_function("Number(document.querySelector('#phase').value) > 1")
                canvas = page.locator("#scene")
                page.locator("#nearest").click()
                self.check_lunar_controls()
                near = canvas.screenshot()
                page.locator("#farthest").click()
                self.assertNotEqual(near, canvas.screenshot())
                self.assertEqual(page.locator("#diameter").inner_text(), "75,58 км")
                page.locator("#phase").fill("45")
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(path=self.output / "solar-canvas.png")
                page.get_by_text("С поверхности", exact=True).click()
                self.assertTrue(page.locator("#zenith").is_visible())
                for layer in ("track", "stars"):
                    before = canvas.screenshot()
                    page.locator("#" + layer).uncheck()
                    self.assertNotEqual(before, canvas.screenshot())
                self.assertTrue(page.locator("#error").is_hidden())

    def test_solar_context_loss(self):
        page = self.page
        page.goto(self.base + "/demos/solar-orbit.html")
        page.locator('#viewport[data-renderer="webgl"]').wait_for()
        page.locator("#scene").evaluate("""canvas => {
          canvas.getContext('webgl2').getExtension('WEBGL_lose_context').loseContext();
        }""")
        page.locator('#viewport[data-renderer="canvas"]').wait_for()
        page.locator("#nearest").click()
        self.assertEqual(page.locator("#diameter").inner_text(), "75,58 км")
        page.locator("#play").click()
        page.wait_for_function("Number(document.querySelector('#phase').value) > 91")

    def test_solar_playback_and_surface_observation(self):
        page = self.page
        page.get_by_role("link", name="Солнце и Луна · симуляция орбит →").click()
        play = page.get_by_role("button", name="▶ Пуск")
        play.wait_for()
        self.assertTrue(page.locator("#error").is_hidden())
        phase = page.locator("#phase")
        page.locator("#comparison tbody tr").first.wait_for()
        self.assertIn("1437 / 3215", page.locator("#comparison").inner_text())
        page.locator("#station").select_option("bon")
        self.assertIn("202 / 422", page.locator("#comparison").inner_text())
        page.locator("#station").select_option("all")
        self.assertEqual(page.locator("#angular-diameter").inner_text(), "0,53253°")
        self.assertEqual("".join(page.locator("#center-distance").inner_text().split()), "5052,9км")
        self.check_lunar_controls()
        page.locator("#match-angle").click()
        self.assertEqual(page.locator("#angle-error").inner_text(), "0,00″")
        self.assertEqual(page.locator("#angular-diameter").inner_text(), "0,53354°")
        self.assertEqual(page.locator("#exact-diameter").inner_text(), "75,58 км")
        for button, degrees, angle, exact in (
            ("nearest", "90", "0,55454°", "72,71 км"),
            ("farthest", "270", "0,51294°", "78,61 км"),
        ):
            page.locator("#" + button).click()
            self.assertEqual(phase.input_value(), degrees)
            self.assertTrue(play.is_visible())
            self.assertEqual(page.locator("#disk-radius").inner_text(), "37,79 км")
            self.assertEqual(page.locator("#diameter").inner_text(), "75,58 км")
            self.assertEqual(page.locator("#angular-diameter").inner_text(), angle)
            self.assertEqual(page.locator("#exact-diameter").inner_text(), exact)
        for angle, elevation, azimuth, distance in (
            (0, "51,58°", "90,00°", "8131,5км"),
            (90, "49,83°", "0,00°", "7808,7км"),
            (180, "51,58°", "270,00°", "8131,5км"),
            (270, "53,37°", "180,00°", "8441,9км"),
            (360, "51,58°", "90,00°", "8131,5км"),
        ):
            phase.fill(str(angle))
            self.assertEqual(page.locator("#elevation").inner_text(), elevation)
            self.assertEqual(page.locator("#azimuth").inner_text(), azimuth)
            self.assertEqual("".join(page.locator("#distance").inner_text().split()), distance)
        play.click()
        page.wait_for_function("Number(document.querySelector('#phase').value) < 10")
        page.locator("#speed").fill("10")
        phase.fill("45")
        self.assertTrue(play.is_visible())
        page.screenshot(path=self.output / "solar-orbit.png", full_page=True)
        page.get_by_text("С поверхности", exact=True).click()
        self.assertTrue(page.locator("#zenith").is_visible())
        self.assertTrue(page.locator("#ray-key").is_hidden())
        # From the observer, north is up and east is left when looking into the zenith.
        for angle, axis, low, high in ((0, "left", 0, 50), (90, "top", 0, 50),
                                       (180, "left", 50, 100), (270, "top", 50, 100)):
            phase.fill(str(angle))
            position = page.locator("#sun-label").evaluate(
                "(label, axis) => parseFloat(label.style[axis])", axis)
            self.assertTrue(low < position < high)
        phase.fill("45")
        self.assertTrue(page.locator("#moon-label").is_visible())
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=self.output / "solar-observer.png")
        for layer in ("track", "stars"):
            before = page.locator("canvas").screenshot()
            page.locator("#" + layer).uncheck()
            self.assertNotEqual(before, page.locator("canvas").screenshot())
        page.set_viewport_size({"width": 390, "height": 844})
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assertTrue(page.locator("#sun-label").is_visible())
        page.screenshot(path=self.output / "solar-mobile.png", full_page=True)
