"""Synthetic archive and provenance regressions; no atmosphere solver is used."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from labs.concave.advanced import artifacts, study
from labs.concave.advanced.settings import Experiment
from labs.concave.advanced.test_artifacts import experiment_fixture
from .test_atmosphere_convergence import write_synthetic_study

AUDIT_PATH = Path(__file__).resolve().parents[1] / "data/atmosphere_limits_2026-12-08/audit_campaign.py"
spec = importlib.util.spec_from_file_location("keum_campaign_audit_test_target", AUDIT_PATH)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def archive_fixture(root, names):
    here = root / "package"
    here.mkdir()
    archive = here / "campaign.zip"
    members = {name: b'{"synthetic_archive_member":true}\n' for name in names}
    with zipfile.ZipFile(archive, "w") as stream:
        for name, raw in members.items():
            stream.writestr(name, raw)
    raw = archive.read_bytes()
    manifest = {"schema": "keum.atmosphere-campaign-archive.v1",
                "archive": {"path": archive.name, "bytes": len(raw), "sha256": audit.sha(raw)},
                "files": {name: {"bytes": len(raw), "sha256": audit.sha(raw)} for name, raw in members.items()}}
    (here / "campaign-manifest.json").write_text(json.dumps(manifest))
    return here, manifest


def study_fixture(output):
    (output / "studies").mkdir(parents=True)
    subplan, checkpoints = write_synthetic_study(output / "studies/clear")
    plan = {"source_binding": subplan["source_binding"], "study_plans": {"clear": subplan}, "aliases": {}}
    records, results = {}, {}
    for name, checkpoint in checkpoints.items():
        alias = "study:clear:" + name
        task = alias.replace(":", "-")
        plan["aliases"][alias] = task
        results[alias] = deepcopy(checkpoint["result"])
        records[task] = {"wall_seconds": checkpoint["wall_seconds"]}
    analysis = audit.analyze_study(output / "studies/clear")
    study._write_new(output / "clear-height-convergence.json", analysis)
    return plan, records, results, checkpoints


def rewrite_study(output, subplan, checkpoints):
    directory = output / "studies/clear"
    (directory / "plan.json").write_text(json.dumps(subplan))
    for name, checkpoint in checkpoints.items():
        (directory / (name + ".json")).write_text(json.dumps(checkpoint))
    (directory / "report.json").write_text(json.dumps(study._report(subplan, checkpoints, {})))
    analysis = audit.analyze_study(directory)
    (output / "clear-height-convergence.json").write_text(json.dumps(analysis))
    # This is the former audit's entire study check. A self-consistent substitute
    # passes it; the new check must additionally bind it to campaign raw tasks.
    assert audit.analyze_study(directory) == audit.read(output / "clear-height-convergence.json")


def refinement_fixture():
    base = Experiment.from_dict({"duration_s": 0, "vertical_refinement": 1}).to_dict()
    variants = {"baseline": {}, "time_step_half": {"coupling_step_s": base["coupling_step_s"] / 2},
                "spectral_step_half": {"uv_step_nm": base["uv_step_nm"] / 2, "visible_step_nm": base["visible_step_nm"] / 2},
                "angular_double": {"n_streams": base["n_streams"] * 2},
                "vertical_double": {"vertical_refinement": 2}}
    specimen = experiment_fixture()
    plan = {"source_binding": specimen["source_binding"], "refinement_variants": list(variants), "aliases": {}}
    records, results = {}, {}
    for index, (name, changes) in enumerate(variants.items()):
        alias = "refinement:" + name
        task = alias.replace(":", "-")
        plan["aliases"][alias] = task
        result = deepcopy(specimen)
        result["parameters"] = {**base, **changes}
        result["history"][-1]["surface_direct_W_m2"] = 100 + index
        result["diagnostics"]["relative_element_column_drift"]["O"] = -1e-10 * (index + 1)
        results[alias] = result
        records[task] = {"wall_seconds": 1.5 + index}
    return plan, records, results


class CampaignAuditTests(unittest.TestCase):
    def test_restore_preserves_all_declared_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            here, manifest = archive_fixture(root, ("plan.json", "records/example.json"))
            output = root / "build/restored"
            with patch.object(audit, "ROOT", root), patch.object(audit, "HERE", here):
                self.assertEqual(audit.restore(output), manifest)
            self.assertEqual(audit.inventory(output), manifest["files"])

    def test_all_archive_paths_are_preflighted_before_any_output_write(self):
        for unsafe in ("C:/outside.json", "C:outside.json", r"..\outside.json",
                       r"\\server\share\outside.json", "../outside.json", "/outside.json",
                       "nested/../outside.json", "./alias.json", "nested//alias.json"):
            with self.subTest(member=unsafe), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                # The safe member comes first: rejecting a later member must
                # leave even that first member unwritten.
                here, _ = archive_fixture(root, ("valid/first.json", unsafe))
                output = root / "build/restored"
                with patch.object(audit, "ROOT", root), patch.object(audit, "HERE", here):
                    with self.assertRaisesRegex(ValueError, "Unsafe archive member"):
                        audit.restore(output)
                self.assertFalse(output.exists())
                self.assertFalse((root / "build/outside.json").exists())

    def test_study_checks_exact_raw_tasks_without_changing_any_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            plan, records, results, _ = study_fixture(output)
            before = audit.inventory(output)
            actual = audit.audit_studies(output, plan, records, results.__getitem__)
            self.assertEqual(actual["clear"], audit.read(output / "clear-height-convergence.json"))
            self.assertEqual(audit.inventory(output), before)

    def test_self_consistent_study_for_another_case_is_not_campaign_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            plan, records, results, checkpoints = study_fixture(output)
            original = plan["study_plans"]["clear"]
            with patch.object(study, "source_binding", return_value=plan["source_binding"]):
                substitute = study.make_plan({**original["parameters"], "case": "overcast"},
                                             variants=deepcopy(original["variants"]))
            foreign = {}
            for name, checkpoint in checkpoints.items():
                value = deepcopy(checkpoint["result"])
                value["parameters"]["case"] = "overcast"
                foreign[name] = study._checkpoint(substitute, name, value, checkpoint["wall_seconds"])
            rewrite_study(output, substitute, foreign)
            with self.assertRaisesRegex(ValueError, "Study plan differs from campaign"):
                audit.audit_studies(output, plan, records, results.__getitem__)

    def test_rehashed_checkpoint_result_or_timing_must_match_raw_campaign_record(self):
        for changed in ("result", "wall_seconds"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary)
                plan, records, results, checkpoints = study_fixture(output)
                subplan = plan["study_plans"]["clear"]
                raw = deepcopy(checkpoints["height_2"]["result"])
                wall = checkpoints["height_2"]["wall_seconds"]
                if changed == "result":
                    raw["warnings"].append("Self-consistent foreign raw result fixture")
                else:
                    wall += 1
                checkpoints["height_2"] = study._checkpoint(subplan, "height_2", raw, wall)
                rewrite_study(output, subplan, checkpoints)
                with self.assertRaisesRegex(ValueError, "Study checkpoint differs from campaign"):
                    audit.audit_studies(output, plan, records, results.__getitem__)

    def test_refinement_summary_must_match_raw_tasks_and_recorded_timings(self):
        plan, records, results = refinement_fixture()
        expected = audit.rebuild_refinement(plan, records, results.__getitem__)
        artifacts.validate_refinement(expected, expected_binding=plan["source_binding"])
        audit.audit_refinement(expected, plan, records, results.__getitem__)
        self.assertEqual(expected["runs"]["vertical_double"]["wall_seconds"], 5.5)
        self.assertEqual(expected["runs"]["vertical_double"]["maximum_atom_relative_drift"], 5e-10)
        self.assertEqual(expected["runs"]["vertical_double"]["relative_change_from_baseline"]["surface_direct_W_m2"], 4 / 104)
        for changed in ("metrics", "wall_seconds", "maximum_atom_relative_drift", "diffuse_relative_balance_error"):
            with self.subTest(changed=changed):
                substitute = deepcopy(expected)
                if changed == "metrics":
                    # Scaling every row preserves all internal relative changes.
                    for run in substitute["runs"].values():
                        run["metrics"] = {key: 2 * value for key, value in run["metrics"].items()}
                else:
                    substitute["runs"]["baseline"][changed] += .1
                artifacts.validate_refinement(substitute, expected_binding=plan["source_binding"])
                with self.assertRaisesRegex(ValueError, "Refinement differs from campaign"):
                    audit.audit_refinement(substitute, plan, records, results.__getitem__)

    def test_comparison_metadata_and_packet_only_change_are_bound_to_plan(self):
        binding = {"sha256": "a" * 64, "files_sha256": {"synthetic-only.txt": "b" * 64}}
        schema = "keum.atmosphere-limits-campaign.v1"
        plan = {"schema": schema, "source_binding": binding, "plan_sha256": "c" * 64,
                "aliases": {"gallery:clear": "clear"}, "gallery_cases": ["clear"],
                "physical_comparisons": ["clear"], "monte_carlo_comparison": "Same scene and seed"}
        completion = {"schema": schema, "aliases": deepcopy(plan["aliases"])}
        gallery = {"schema": "keum.atmosphere-gallery.v2", "mode": "declared_screened_reference_examples",
                   "results": {"clear": {}}, "observational_validation": False}
        screen = {"schema": "keum.upper-screen-comparison.v1", "plan_sha256": plan["plan_sha256"],
                  "source_binding": deepcopy(binding), "cases": {"clear": {}}, "observational_validation": False}
        mc = {"schema": "keum.monte-carlo-resolution-comparison.v1", "description": plan["monte_carlo_comparison"],
              "source_binding": deepcopy(binding), "summaries": {count: {"n_packets": int(count)} for count in ("2000", "20000")}}
        results = {"components:" + count: {"parameters": {"n_packets": int(count), "seed": 7},
                   "monte_carlo": {"summary": deepcopy(summary)}} for count, summary in mc["summaries"].items()}
        arguments = (plan, completion, gallery, screen, mc, results)
        audit.audit_metadata(*arguments[:-1], results.__getitem__)
        mutations = (
            (0, lambda v: v.update(schema="other")),
            (1, lambda v: v.update(schema="other")),
            (1, lambda v: v.update(aliases={})),
            (2, lambda v: v.update(mode="other")),
            (2, lambda v: v["results"].update(extra={})),
            (2, lambda v: v.update(observational_validation=True)),
            (3, lambda v: v.update(schema="other")),
            (3, lambda v: v.update(plan_sha256="d" * 64)),
            (3, lambda v: v.update(source_binding={})),
            (3, lambda v: v.update(cases={})),
            (3, lambda v: v.update(observational_validation=True)),
            (4, lambda v: v.update(schema="other")),
            (4, lambda v: v.update(description="Independent replications")),
            (4, lambda v: v.update(source_binding={})),
            (4, lambda v: v["summaries"].update(extra={})),
            (5, lambda v: v["components:2000"]["parameters"].update(n_packets=1000)),
            (5, lambda v: v["components:20000"]["parameters"].update(seed=8)),
            (5, lambda v: v["components:20000"]["monte_carlo"]["summary"].update(n_packets=2000)),
        )
        for index, (argument, mutate) in enumerate(mutations):
            with self.subTest(mutation=index):
                changed = [deepcopy(value) for value in arguments]
                mutate(changed[argument])
                with self.assertRaises(ValueError):
                    audit.audit_metadata(*changed[:-1], changed[-1].__getitem__)

    def test_resume_prohibits_pool_construction_and_restores_guarded_functions(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "evidence.json").write_bytes(b'{"synthetic":true}\n')
            before = audit.inventory(output)
            plan, records = {"fixture": "plan"}, {"fixture": "record"}
            calls = []
            def unguarded(*args, **kwargs):
                calls.append("numerical path")
            runner = SimpleNamespace(ProcessPoolExecutor=unguarded, calculate=unguarded, run_experiment=unguarded)
            runner.execute = lambda _output, workers: (plan, records)
            audit.audit_resume(output, runner, plan, records)
            for route in ("ProcessPoolExecutor", "calculate", "run_experiment"):
                with self.subTest(route=route):
                    runner.execute = lambda _output, workers: getattr(runner, route)()
                    with self.assertRaisesRegex(AssertionError, "Unexpected numerical execution"):
                        audit.audit_resume(output, runner, plan, records)
                    for attribute in ("ProcessPoolExecutor", "calculate", "run_experiment"):
                        self.assertIs(getattr(runner, attribute), unguarded)
            self.assertEqual(calls, [])
            self.assertEqual(audit.inventory(output), before)


if __name__ == "__main__":
    unittest.main()
