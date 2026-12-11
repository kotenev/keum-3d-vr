"""Driver controls with temporary unit fixtures; no model/network execution."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from scripts import selector_v11_repeats as driver


class RepeatDriverTests(unittest.TestCase):
    def setUp(self):
        self.plan = driver.read(driver.DEFAULT_PLAN)

    def test_exact_original_plan_and_order_are_required(self):
        driver.validate_plan(self.plan)
        for mutation in ("order", "gates", "model", "implementation"):
            plan = copy.deepcopy(self.plan)
            suite = plan["suites"]["fixture"]
            if mutation == "order":
                plan["schedule"][0], plan["schedule"][1] = plan["schedule"][1], plan["schedule"][0]
            elif mutation == "gates":
                suite["contract"]["configured_gates"]["min_exact_match"] = 0
            elif mutation == "model":
                suite["model_configuration"]["retries"] = 1
            else:
                suite["arms"]["candidate"]["implementation_sha256"]["selection_policy.py"] = "0" * 64
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, "immutable"):
                driver.validate_plan(plan)

    def test_cli_preserves_every_original_gate_budget_retrieval_and_full_cohort(self):
        for name, suite in self.plan["suites"].items():
            command = driver.evaluation_command("python", Path("/candidate"), name, suite,
                                                Path("/run/live.json"), Path("/run/model.json"))
            arguments = dict(zip(command[2::2], command[3::2]))
            contract = suite["contract"]
            self.assertEqual(arguments["--mode"], "live")
            self.assertEqual(arguments["--suite"], "full")
            self.assertNotIn("--limit", arguments)
            self.assertEqual(arguments["--retrieval"], contract["retrieval_mode"])
            self.assertEqual(float(arguments["--timeout"]), contract["evaluation_timeout_seconds"])
            self.assertEqual(float(arguments["--request-timeout"]), 60)
            for key, threshold in contract["configured_gates"].items():
                option = "--" + key.replace("_", "-")
                if threshold is None:
                    self.assertNotIn(option, arguments)
                else:
                    self.assertEqual(float(arguments[option]), threshold)

    def test_offline_command_cannot_select_live_mode_or_metadata(self):
        command = driver.evaluation_command("python", Path("/baseline"), "fixture", self.plan["suites"]["fixture"],
                                            Path("/run/offline.json"))
        self.assertEqual(command[command.index("--mode") + 1], "offline")
        self.assertNotIn("--model-metadata", command)

    def test_environment_overrides_inherited_model_configuration_without_credentials(self):
        with patch.dict("os.environ", {"KEUM_LLM_RETRIES": "2", "KEUM_LLM_BASE_URL": "http://wrong",
                                       "KEUM_LLM_API_KEY": "unit-test-placeholder", "KEUM_LLM_MODEL": "wrong"}):
            suite = self.plan["suites"]["fixture"]
            offline = driver.environment(Path("/candidate"), suite, "http://127.0.0.1:11434", False)
            live = driver.environment(Path("/candidate"), suite, "http://127.0.0.1:11434", True)
        self.assertNotIn("KEUM_LLM_BASE_URL", offline)
        self.assertNotIn("KEUM_LLM_API_KEY", live)
        self.assertEqual(live["KEUM_LLM_RETRIES"], "0")
        self.assertEqual(live["KEUM_LLM_BASE_URL"], "http://127.0.0.1:11434/v1")
        self.assertEqual(live["KEUM_LLM_RESPONSE_FORMAT"], "json_schema")
        self.assertEqual(live["KEUM_LLM_MODEL"], suite["model_identity"]["name"])

    def test_endpoint_requires_loopback_and_rejects_embedded_credentials(self):
        self.assertEqual(driver.endpoint_origin("http://127.0.0.1:11434/v1"), "http://127.0.0.1:11434")
        self.assertEqual(driver.endpoint_origin("http://localhost:11434/v1"), "http://127.0.0.1:11434")
        for endpoint in ("https://example.com", "http://x@127.0.0.1:11434", "http://127.0.0.1:11434/other",
                         "http://127.0.0.1:11434/?query=1", "http://127.0.0.1:bad"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                driver.endpoint_origin(endpoint)

    def test_docker_context_precedence_and_explicit_host_pinning(self):
        args = SimpleNamespace(docker="unit-docker")
        remote = [{"Endpoints": {"docker": {"Host": "ssh://unit-remote"}}}]
        with patch.dict("os.environ", {"DOCKER_CONTEXT": "remote", "DOCKER_HOST": "unix:///unit-local.sock"}), \
             patch.object(driver.subprocess, "check_output", return_value=json.dumps(remote)):
            with self.assertRaisesRegex(ValueError, "effective context"):
                driver.local_docker(args)
        local = [{"Endpoints": {"docker": {"Host": "unix:///unit-selected.sock"}}}]
        with patch.dict("os.environ", {"DOCKER_CONTEXT": "local", "DOCKER_HOST": "ssh://ignored"}), \
             patch.object(driver.subprocess, "check_output", return_value=json.dumps(local)) as inspect:
            prefix, env = driver.local_docker(args)
            self.assertEqual(prefix, ["unit-docker", "--host", "unix:///unit-selected.sock"])
            self.assertNotIn("DOCKER_CONTEXT", env)
            self.assertNotIn("DOCKER_HOST", env)
            driver.local_docker(args)
            self.assertEqual(inspect.call_count, 1)

    def test_port_binding_cannot_substitute_ipv4_and_ipv6_services(self):
        container = lambda ip: {"NetworkSettings": {"Ports": {"11434/tcp": [{"HostIp": ip, "HostPort": "11434"}]}}}
        driver.check_port_binding(container("127.0.0.1"), "http://127.0.0.1:11434")
        driver.check_port_binding(container("::1"), "http://[::1]:11434")
        for binding, endpoint in (("::1", "http://127.0.0.1:11434"), ("127.0.0.1", "http://[::1]:11434")):
            with self.assertRaisesRegex(ValueError, "address/port"):
                driver.check_port_binding(container(binding), endpoint)

    def test_actual_code_and_benchmark_byte_drift_is_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "concept_engine").mkdir()
            hashes = {}
            for name in driver.IMPLEMENTATION:
                path = root / "concept_engine" / name
                path.write_text("unit fixture " + name)
                hashes[name] = driver.file_sha(path)
            benchmark = root / driver.BENCHMARKS["fixture"]
            driver.write_new(benchmark, {"unit_fixture": True})
            plan = {"suites": {"fixture": {"arms": {"candidate": {"implementation_sha256": hashes}},
                    "contract": {"benchmark_file_sha256": driver.file_sha(benchmark),
                                 "benchmark_sha256": driver.protocol.canonical_sha(driver.read(benchmark)),
                                 "input_files_sha256": {}}}}}
            driver.verify_arm(root, plan, "candidate")
            source = root / "concept_engine/selection_policy.py"
            original = source.read_bytes()
            source.write_bytes(original + b" changed")
            with self.assertRaisesRegex(ValueError, "implementation drift"):
                driver.verify_arm(root, plan, "candidate")
            source.write_bytes(original)
            benchmark.write_bytes(benchmark.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "benchmark drift"):
                driver.verify_arm(root, plan, "candidate")

    def test_preflight_validates_context_and_hints_against_registered_cohort(self):
        report = driver.read(driver.ROOT / "data/selector_v11_experiments_2026-12-08/candidate-preflights/fixture.json")
        report["mode"] = "offline"  # Local unit fixture only, never persisted as experiment evidence.
        suite = self.plan["suites"]["fixture"]
        driver.check_preflight_report(report, suite, "candidate")
        altered = copy.deepcopy(report)
        altered["cases"][0]["query"] += " altered"
        with self.assertRaisesRegex(ValueError, "context"):
            driver.check_preflight_report(altered, suite, "candidate")
        altered = copy.deepcopy(report)
        altered["cases"][0]["selector_request_analysis_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "hints"):
            driver.check_preflight_report(altered, suite, "candidate")

    def test_dependency_drift_outside_six_reported_files_is_also_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dependency = root / "runtime-helper.py"
            dependency.write_text("unit original dependency")
            freeze = {"implementation_files_sha256": {dependency.name: driver.file_sha(dependency)}}
            driver.verify_frozen_files(root, freeze)
            dependency.write_text("unit changed dependency")
            with self.assertRaisesRegex(ValueError, "dependency drift"):
                driver.verify_frozen_files(root, freeze)

    def test_output_is_exclusive_and_cannot_enter_source_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = driver.reserve_output(root / "build/run", (root,))
            driver.write_new(output / "proof.json", {"original": True})
            with self.assertRaises(FileExistsError):
                driver.reserve_output(output, (root,))
            with self.assertRaises(ValueError):
                driver.reserve_output(root / "data/new-output", (root,))
            with self.assertRaises(FileExistsError):
                driver.write_new(output / "proof.json", {"original": False})
            self.assertTrue(driver.read(output / "proof.json")["original"])

    def test_schedule_keeps_all_sixty_slots_and_continues_quality_and_execution_failures(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, visited = Path(temporary), []
            def execute(slot, directory):
                visited.append(slot["run_id"])
                start = driver.read(directory / "attempt-start.json")
                return ({**start, "status": "failed" if len(visited) == 1 else "completed",
                         "finished_at": driver.now(), "failure_reason": "unit fixture failure" if len(visited) == 1 else None,
                         "outcome": "original_gates_failed", "unit_fixture": True}, False)
            ledger, interrupted = driver.run_schedule(self.plan, output, execute)
            self.assertEqual(visited, [row["run_id"] for row in self.plan["schedule"]])
            self.assertFalse(interrupted)
            self.assertEqual(len(ledger["attempts"]), 60)
            self.assertEqual(ledger["attempts"][0]["status"], "failed")
            self.assertEqual(driver.read(output / "journal.json")["completed_slots"], 60)
            original = (output / "attempt-ledger.json").read_bytes()
            with self.assertRaises(FileExistsError):
                driver.run_schedule(self.plan, output, execute)
            self.assertEqual((output / "attempt-ledger.json").read_bytes(), original)
            self.assertEqual(len(visited), 60)

    def test_interruption_preserves_attempt_and_leaves_future_slots_unexecuted(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, visited = Path(temporary), []
            def execute(slot, directory):
                visited.append(slot["run_id"])
                return ({**driver.read(directory / "attempt-start.json"), "status": "failed",
                         "finished_at": driver.now(), "failure_reason": "unit interrupted fixture"}, True)
            ledger, interrupted = driver.run_schedule(self.plan, output, execute)
            self.assertTrue(interrupted)
            self.assertEqual(len(visited), 1)
            self.assertTrue((output / "attempts" / visited[0] / "attempt.json").is_file())
            self.assertTrue(all(row["status"] is None for row in ledger["attempts"][1:]))

    def test_attempt_captures_runtime_failure_and_keyboard_interrupt_before_inference(self):
        slot = self.plan["schedule"][0]
        args = SimpleNamespace(candidate=driver.ROOT, baseline=driver.ROOT)
        for failure in (OSError("unit unavailable runtime"), KeyboardInterrupt("unit interruption")):
            with self.subTest(failure=type(failure).__name__), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary)
                directory = output / "attempt"
                directory.mkdir()
                driver.write_new(directory / "attempt-start.json", {**slot, "started_at": driver.now()})
                with patch.object(driver, "check_registration"), patch.object(driver, "host_fingerprint", return_value="unit-host"), \
                     patch.object(driver, "capture_runtime", side_effect=failure), patch.object(driver, "http_json") as http:
                    row, interrupted = driver.perform_attempt(args, self.plan, {}, slot, directory, output, "unit-host")
                self.assertEqual(row["status"], "failed")
                self.assertIsNone(row["report"])
                self.assertEqual(interrupted, isinstance(failure, KeyboardInterrupt))
                self.assertIn(type(failure).__name__, row["failure_reason"])
                self.assertEqual(row["log"]["sha256"], driver.file_sha(directory / "evaluation.log"))
                http.assert_not_called()

    def test_preflight_only_never_observes_runtime_or_calls_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "build/run"
            with patch.object(driver, "source_preflight"), patch.object(driver, "registration", return_value={"unit_fixture": True}), \
                 patch.object(driver, "capture_runtime") as runtime, patch.object(driver, "http_json") as http:
                result = driver.main(["--baseline", temporary, "--candidate", str(driver.ROOT),
                                      "--out", str(output), "--preflight-only"])
            self.assertEqual(result, 0)
            runtime.assert_not_called()
            http.assert_not_called()
            status = driver.read(output / "execution-status.json")
            self.assertFalse(status["model_inference_performed"])
            self.assertEqual(status["attempts_started"], 0)
            self.assertFalse((output / "attempt-ledger.json").exists())

    def test_live_preflight_blocker_does_not_consume_or_fabricate_attempts(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "build/run"
            with patch.object(driver, "source_preflight"), patch.object(driver, "registration", return_value={"unit_fixture": True}), \
                 patch.object(driver, "capture_runtime", side_effect=FileNotFoundError("unit missing docker")), \
                 patch.object(driver, "run_schedule") as schedule, patch.object(driver, "http_json") as http:
                result = driver.main(["--baseline", temporary, "--candidate", str(driver.ROOT), "--out", str(output), "--execute"])
            self.assertEqual(result, 3)
            self.assertEqual(driver.read(output / "execution-status.json")["status"], "blocked_before_first_attempt")
            self.assertFalse((output / "attempt-ledger.json").exists())
            schedule.assert_not_called()
            http.assert_not_called()

    def test_synthetic_success_and_post_runtime_failure_feed_original_and_supplemental_auditors(self):
        # All observations below are explicitly synthetic test fixtures in an
        # auto-removed temporary directory. No Docker/API/model is contacted.
        from evidence_tools.test_selector_v11_protocol import reports
        from knowledge_service.test_runtime_state import write_runtime_evidence
        for post_failure in (False, True):
            with self.subTest(post_runtime_failure=post_failure), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary)
                before, after, metadata = reports()
                plan = driver.protocol.make_plan({"fixture": before}, {"fixture": after}, repeats=2)
                args = SimpleNamespace(baseline=Path("/unit-baseline"), candidate=Path("/unit-candidate"),
                                       endpoint="http://127.0.0.1:11434", python="unit-python")
                registered = {"plan_sha256": driver.protocol.canonical_sha(plan), "endpoint": args.endpoint,
                              "original_output_directory": str(output), "python": {"executable": args.python},
                              "source_directories": {"baseline": str(args.baseline), "candidate": str(args.candidate)},
                              "warmup": {"path": "/api/generate", "payload": {"model": "synthetic", "prompt": "Ready"}, "timeout_seconds": 180}}
                def runtime(_args, _plan, directory):
                    if post_failure and directory.name == "runtime-after" and directory.parent.name == plan["schedule"][0]["run_id"]:
                        raise OSError("unit post-runtime failure")
                    write_runtime_evidence(directory)
                    container = driver.read(directory / "runtime-container.json")
                    container[0].update(Id="unit-synthetic-container", unit_fixture=True,
                                        NetworkSettings={"Ports": {"11434/tcp": [{"HostIp": "127.0.0.1", "HostPort": "11434"}]}})
                    (directory / "runtime-container.json").write_bytes(driver.json_bytes(container))
                    audit = driver.audit_ollama_runtime(container, driver.read(directory / "runtime-image.json"),
                                                       driver.read(directory / "ollama-version.json"))
                    (directory / "runtime-audit.json").write_bytes(driver.json_bytes(audit))
                    driver.write_new(directory / "observed-model-metadata.json", metadata)
                    driver.write_new(directory / "docker-connection.json", {"host": "unix:///unit-fixture.sock", "endpoint": args.endpoint})
                    return {**driver.audit_ollama_runtime_evidence(directory), "container_id": "unit-synthetic-container"}
                def evaluate(command, **kwargs):
                    report = copy.deepcopy(before if kwargs["cwd"] == args.baseline else after)
                    report.update(mode="live", generated_at=driver.now(), unit_fixture=True,
                                  model_metadata_file_sha256=driver.file_sha(Path(command[command.index("--model-metadata") + 1])))
                    driver.write_new(Path(command[command.index("--out") + 1]), report)
                    return SimpleNamespace(returncode=0)
                with patch.object(driver, "check_registration"), patch.object(driver, "host_fingerprint", return_value="unit-host"), \
                     patch.object(driver, "capture_runtime", side_effect=runtime), \
                     patch.object(driver, "http_json", return_value=driver.json_bytes({"done": True, "unit_fixture": True})), \
                     patch.object(driver.subprocess, "run", side_effect=evaluate):
                    ledger, interrupted = driver.run_schedule(plan, output, lambda slot, directory:
                        driver.perform_attempt(args, plan, registered, slot, directory, output, "unit-host"))
                self.assertFalse(interrupted)
                audited = driver.protocol.validate_attempts(plan, ledger, output)
                self.assertEqual(audited["status"], "complete_schedule_audited")
                self.assertEqual(sum(r["failed_attempts"] for r in audited["totals"].values()), int(post_failure))
                self.assertTrue(all(r["report"] is not None for r in ledger["attempts"]))
                supplemental = driver.audit_driver_evidence(plan, ledger, registered, output)
                self.assertEqual(supplemental["status"], "supplemental_evidence_audited")
                completed = next(r for r in ledger["attempts"] if r["status"] == "completed")
                target = output / "attempts" / completed["run_id"] / "warmup-response.json"
                target.write_bytes(target.read_bytes() + b"\n")
                with self.assertRaisesRegex(ValueError, "Supplemental evidence bytes changed"):
                    driver.audit_driver_evidence(plan, ledger, registered, output)


if __name__ == "__main__":
    unittest.main()
