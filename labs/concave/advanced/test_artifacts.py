"""Artifact-boundary regressions; synthetic fixtures are never scientific evidence."""
import copy
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import artifacts
from .cli import _read_checkpoint
from .coupled import ROOT, source_binding
from .settings import Experiment


def experiment_fixture(case="clear", *, binding=None):
    """Small synthetic schema fixture; it is not a solver output or validation run."""
    parameters = Experiment.from_dict({"case": case, "duration_s": 0}).to_dict()
    return {
        "schema": "keum.atmosphere-experiment.v2", "status": "completed",
        "parameters": parameters, "source_binding": binding or source_binding(),
        "grid": {"wavelengths_nm": [300, 550, 830], "z_edges_m": [0, 1000, 2000], "z_centres_m": [500, 1500]},
        "radiation": {
            "direct_down_flux_W_m2_nm": [[.1, 1, .2], [.2, 1.1, .3], [.3, 1.2, .4]],
            "diffuse_down_flux_W_m2_nm": [[.2, .4, .1], [.2, .3, .1], [0, 0, 0]],
            "budget": {"scope": "Synthetic schema fixture only"},
            "convergence": {"n_streams": 4, "direct_geometry": "spherical", "diffuse_geometry": "plane_parallel_column",
                            "quadrature_phase_normalization_correction": [0, 0, 0], "maximum_sub_layer_optical_depth": [.1, .2, .1]}},
        "initial_concentrations_m3": {"O3": [1e18, 2e18], "O1D": [1, 2]},
        "concentrations_m3": {"O3": [1e18, 2e18], "O1D": [1, 2]},
        "photolysis_rates_s1": {"J_O3_O1D": [1e-5, 2e-5]},
        "history": [{"time_s": 0, "solar_elevation_deg": parameters["solar_elevation_deg"],
                     "surface_direct_W_m2": 100, "surface_diffuse_W_m2": 30, "diffuse_balance_relative_error": 1e-12,
                     "species_columns_m2": {"O3": 3e21, "O1D": 3000},
                     "emission_lines": {"A_5577": {"vertical_R": 1}, "A_6300": {"vertical_R": 2}}}],
        "diagnostics": {"source_unchanged_during_run": True, "relative_element_column_drift": {"O": 0, "H": 0, "N": 0},
                        "charge_column_change_m2": 0, "resolution_convergence_tested": False, "observational_validation": False},
        "display": {"srgb": [.4, .6, .9]},
        "warnings": ["Synthetic packaging test, not a physical experiment", "</script><img src=x onerror=alert(1)>"]}


def components_fixture(*, binding=None):
    """Sparse synthetic data exercises unvisited cells and relative-error display."""
    return {
        "schema": "keum.atmosphere-components.v1", "source_binding": binding or source_binding(),
        "clouds": {"x_m": [0, 100], "z_m": [0, 100], "array_order": "[z][x]",
                   "frames": [{"time_s": 0, "water_slice_kg_m3": [[0, 0], [.1, .1]], "direct_transmission": [[1, 1], [.8, .8]]}]},
        "refraction": {"distance_m": [0, 100], "height_m": [0, 2], "straight_height_m": [0, 1]},
        "ionosphere": {"z_m": [100000, 110000], "concentrations_m3": {"e": [1e9, 2e9]}},
        "monte_carlo": {"x_m": [0, 100], "z_m": [0, 100], "array_order": "[z][x]",
                        "actinic_xz_photons_m2_s_nm": [[10, 0], [20, 40]],
                        "standard_error_xz": [[1, 0], [5, 60]],
                        "relative_standard_error_xz": [[.1, 0], [.25, 1.5]],
                        "sampled_mask_xz": [[True, False], [True, True]],
                        "summary": {"n_packets": 4, "unvisited_voxels": 1, "sampled_voxel_fraction": .75,
                                    "median_relative_standard_error_sampled": .25}}}


def boundary_fixture(mode="reference_o2"):
    """Synthetic import contract, not an actual upper-atmosphere calculation."""
    value = experiment_fixture()
    enabled = mode != "none"
    transmission = [math.exp(-1), 1., 1.] if enabled else [1., 1., 1.]
    value["parameters"]["upper_boundary_screen"] = mode
    value["upper_boundary"] = {
        "mode": mode, "enabled": enabled,
        "diagnostics": {"fixture": "synthetic import contract"} if enabled else None,
        "final_boundary": {
            "wavelengths_nm": value["grid"]["wavelengths_nm"].copy(),
            "boundary_altitude_m": value["grid"]["z_edges_m"][-1],
            "solar_zenith_deg": 90-value["history"][-1]["solar_elevation_deg"],
            "optical_depth": [1., 0., 0.], "transmittance": transmission.copy(),
            "shadowed": False,
        } if enabled else None,
    }
    value["radiation"]["external_direct_screen"] = {
        "enabled": enabled, "top_boundary_transmittance": transmission.copy(),
    }
    return value


class ArtifactTests(unittest.TestCase):
    def test_adaptive_evidence_requires_its_used_grid_source_and_per_band_bound(self):
        value = experiment_fixture()
        value["parameters"].update(spectral_grid_policy="source_adaptive", source_relative_tolerance=.01)
        edges = (120.5, 181., 200., 240., 280., 300., 340., 400.)
        solar_hash = value["source_binding"]["files_sha256"]["labs/concave/advanced/data/solar_reference.json"]
        value["diagnostics"]["solar"] = {"source_adaptive_grid": {
            "point_count": 3, "relative_tolerance": .01, "source_file_sha256": solar_hash,
            "all_source_band_bounds_passed": True, "atmospheric_convergence_established": False,
            "one_sided_physics_boundaries": True,
            "bands": [{"interval_nm": list(edges[i:i+2]), "reference_energy_W_m2": 2.,
                       "error_upper_bound_W_m2": .01, "relative_error_upper_bound": .005}
                      for i in range(len(edges)-1)]}}
        self.assertIs(artifacts.validate_experiment(value), value)
        for change in (lambda d: d.update(point_count=4),
                       lambda d: d.update(relative_tolerance=.02),
                       lambda d: d.update(source_file_sha256="0"*64),
                       lambda d: d.update(atmospheric_convergence_established=True),
                       lambda d: d["bands"].pop(),
                       lambda d: d["bands"][0].update(error_upper_bound_W_m2=.1)):
            changed = copy.deepcopy(value)
            change(changed["diagnostics"]["solar"]["source_adaptive_grid"])
            with self.assertRaises(ValueError):
                artifacts.validate_experiment(changed)
        missing = copy.deepcopy(value)
        del missing["diagnostics"]["solar"]
        with self.assertRaises(ValueError):
            artifacts.validate_experiment(missing)

    @classmethod
    def setUpClass(cls):
        cls.archive = json.loads((ROOT / "demos/atmosphere-gallery.json").read_bytes())

    def test_existing_gallery_components_and_refinements_are_accepted_as_archival_evidence(self):
        before = copy.deepcopy(self.archive)
        self.assertIs(artifacts.validate_gallery(self.archive), self.archive)
        self.assertEqual(self.archive, before)
        self.assertIs(artifacts.validate_components(self.archive["components"]), self.archive["components"])
        legacy = copy.deepcopy(self.archive["components"])
        legacy.pop("source_unchanged_during_run", None)
        self.assertIs(artifacts.validate_components(legacy), legacy)
        partial = {"schema": "keum.atmosphere-gallery.v2", "results": {"night": self.archive["results"]["night"]}}
        self.assertIs(artifacts.validate_gallery(partial), partial)

    def test_internal_integrity_does_not_claim_current_checkout_identity(self):
        binding = self.archive["results"]["clear"]["source_binding"]
        # A caller's different expected manifest is never silently relabelled.
        expected = copy.deepcopy(binding)
        expected["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "current implementation"):
            artifacts.validate_gallery(self.archive, expected_binding=expected)
        value = experiment_fixture()
        value["source_binding"]["files_sha256"]["test-file"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "digest"):
            artifacts.validate_experiment(value)

    def test_real_mutations_of_present_evidence_are_rejected_before_export_and_preflight(self):
        from .smoke import _validate_inputs
        from .viewer import validate_gallery
        changes = [
            lambda v: v["components"]["source_binding"].update(sha256="0" * 64),
            lambda v: v["validation"]["coupled"]["source_binding"].update(sha256="0" * 64),
            lambda v: v["validation"]["coupled"].update(source_unchanged_during_study=False),
            lambda v: v["results"]["clear"]["parameters"].update(case="night"),
            lambda v: v["validation"]["coupled"]["runs"]["baseline"].update(source_unchanged_during_run=False),
            lambda v: v["validation"]["coupled"]["runs"]["time_step_half"]["parameters"].update(coupling_step_s=20),
            lambda v: v["validation"]["coupled"]["runs"]["angular_double"]["relative_change_from_baseline"].update(red_6300_R=0),
            lambda v: v["components"].update(source_unchanged_during_run=False),
        ]
        with patch("labs.concave.advanced.viewer.source_binding", return_value=self.archive["results"]["clear"]["source_binding"]):
            for change in changes:
                candidate = copy.deepcopy(self.archive)
                change(candidate)
                for check in (artifacts.validate_gallery, validate_gallery, _validate_inputs):
                    with self.subTest(change=changes.index(change), check=check.__name__), self.assertRaises(ValueError):
                        check(candidate)

    def test_historical_disort_requires_the_actual_archived_report(self):
        evidence = self.archive["validation"]["disort"]
        self.assertIs(artifacts.validate_disort(evidence), evidence)
        for change in (lambda v: v.update(passed=False),
                       lambda v: v.update(solar_normal_irradiance_W_m2_nm=True),
                       lambda v: v["reference"].update(version="current"),
                       lambda v: v["acceptance"].update(finest_max_layer_actinic_relative_error=1)):
            candidate = copy.deepcopy(evidence)
            change(candidate)
            with self.assertRaisesRegex(ValueError, "archived"):
                artifacts.validate_disort(candidate)

    def test_checkpoint_reuse_checks_case_parameters_completion_and_fields(self):
        value = experiment_fixture()
        binding, parameters = value["source_binding"], value["parameters"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "case.json"
            path.write_text(json.dumps(value))
            self.assertEqual(_read_checkpoint(path, binding=binding, case="clear", parameters=parameters), value)
            for change in (lambda v: v.update(status="running"),
                           lambda v: v["parameters"].update(case="night"),
                           lambda v: v["parameters"].update(duration_s=120),
                           lambda v: v["radiation"].pop("budget"),
                           lambda v: v["radiation"]["direct_down_flux_W_m2_nm"][0].pop()):
                candidate = copy.deepcopy(value)
                change(candidate)
                path.write_text(json.dumps(candidate))
                with self.assertRaises(ValueError):
                    _read_checkpoint(path, binding=binding, case="clear", parameters=parameters)

    def test_component_uncertainty_shapes_and_derived_statistics_are_checked(self):
        specimen = components_fixture()
        self.assertIs(artifacts.validate_components(specimen), specimen)
        for change in (lambda c: c["monte_carlo"]["sampled_mask_xz"][0].pop(),
                       lambda c: c["monte_carlo"]["sampled_mask_xz"][0].__setitem__(1, True),
                       lambda c: c["monte_carlo"]["relative_standard_error_xz"][0].__setitem__(0, 0),
                       lambda c: c["monte_carlo"]["summary"].update(unvisited_voxels=0),
                       lambda c: c["monte_carlo"]["summary"].update(unvisited_voxels=True),
                       lambda c: c["monte_carlo"]["summary"].update(median_relative_standard_error_sampled=0),
                       lambda c: c["clouds"]["frames"][0]["direct_transmission"][0].pop(),
                       lambda c: c["refraction"]["height_m"].pop(),
                       lambda c: c["ionosphere"]["concentrations_m3"]["e"].__setitem__(0, float("nan"))):
            candidate = copy.deepcopy(specimen)
            change(candidate)
            with self.assertRaises(ValueError):
                artifacts.validate_components(candidate)

    def test_nonfinite_numbers_or_inconsistent_layers_are_not_presentable(self):
        for change in (lambda v: v["history"][0].update(surface_direct_W_m2=float("inf")),
                       lambda v: v["parameters"].update(case=[]),
                       lambda v: v["parameters"].update(geometry={}),
                       lambda v: v["grid"]["z_centres_m"].__setitem__(0, 1001),
                       lambda v: v["concentrations_m3"]["O3"].pop(),
                       lambda v: v["display"]["srgb"].__setitem__(0, -1)):
            candidate = experiment_fixture()
            change(candidate)
            with self.assertRaises(ValueError):
                artifacts.validate_experiment(candidate)

    def test_completed_history_requires_endpoints_and_the_declared_solar_trajectory(self):
        specimen = self.archive["results"]["sunset"]
        for change in (lambda v: v["history"].pop(),
                       lambda v: v["history"].pop(0),
                       lambda v: v["history"].append(copy.deepcopy(v["history"][-1])),
                       lambda v: v["history"][0].update(time_s=-1),
                       lambda v: v["history"][-1].update(time_s=v["parameters"]["duration_s"] + 1),
                       lambda v: v["history"][-1].update(solar_elevation_deg=v["parameters"]["solar_elevation_deg"])):
            candidate = copy.deepcopy(specimen)
            change(candidate)
            with self.assertRaises(ValueError):
                artifacts.validate_experiment(candidate)
        rounded = copy.deepcopy(specimen)
        rounded["history"][-1]["solar_elevation_deg"] += 1e-10
        self.assertIs(artifacts.validate_experiment(rounded), rounded)

    def test_legacy_and_explicit_boundary_modes_keep_unchanged_valid_data(self):
        legacy = experiment_fixture()
        legacy["parameters"].pop("surface_altitude_m")
        legacy["parameters"].pop("upper_boundary_screen")
        for value in (legacy, boundary_fixture("none"), boundary_fixture()):
            before = copy.deepcopy(value)
            self.assertIs(artifacts.validate_experiment(value), value)
            self.assertEqual(value, before)

    def test_disabled_screen_rejects_active_or_nonunit_radiation_evidence(self):
        original = boundary_fixture("none")
        changes = (
            lambda v: v["radiation"]["external_direct_screen"].update(enabled=True),
            lambda v: v["radiation"]["external_direct_screen"]["top_boundary_transmittance"].__setitem__(0, .5),
            lambda v: v["radiation"]["external_direct_screen"]["top_boundary_transmittance"].pop(),
            lambda v: v["upper_boundary"].update(diagnostics={"active": True}),
            lambda v: v["upper_boundary"].update(final_boundary={"transmittance": [.5, 1, 1]}),
        )
        for index, change in enumerate(changes):
            value = copy.deepcopy(original)
            change(value)
            with self.subTest(mutation=index), self.assertRaises(ValueError):
                artifacts.validate_experiment(value)

    def test_present_boundary_evidence_requires_both_blocks_and_nonempty_diagnostics(self):
        for mode in ("none", "reference_o2"):
            original = boundary_fixture(mode)
            for block in ("upper_boundary", "external_direct_screen"):
                value = copy.deepcopy(original)
                (value if block == "upper_boundary" else value["radiation"]).pop(block)
                with self.subTest(mode=mode, block=block), self.assertRaises(ValueError):
                    artifacts.validate_experiment(value)
        value = boundary_fixture()
        value["upper_boundary"]["diagnostics"] = {}
        with self.assertRaises(ValueError):
            artifacts.validate_experiment(value)

    def test_omitted_surface_parameter_still_requires_sea_level_grid(self):
        value = experiment_fixture()
        value["parameters"].pop("surface_altitude_m")
        value["grid"]["z_edges_m"][0] = 213.
        with self.assertRaisesRegex(ValueError, "surface altitude"):
            artifacts.validate_experiment(value)
        value["parameters"]["surface_altitude_m"] = 213.
        self.assertIs(artifacts.validate_experiment(value), value)


if __name__ == "__main__":
    unittest.main()
