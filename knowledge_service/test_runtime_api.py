from contextlib import ExitStack
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from knowledge_service import api
from knowledge_service.test_runtime_state import graph


class RuntimeApiTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)
        self.cache = self.stack.enter_context(patch.object(api, "graph_cache"))
        self.cache.return_value.snapshot.return_value = {"graph": graph(), "graph_sha256": "a" * 64}
        self.stack.enter_context(patch.object(api, "client", return_value=MagicMock()))
        self.vector = self.stack.enter_context(patch.object(api, "vector_audit", return_value={"current": True}))
        self.model = self.stack.enter_context(patch.object(api, "llm_audit", return_value={"current": True}))
        self.encoder = self.stack.enter_context(patch.object(api, "encoder"))
        self.encoder.return_value.get_sentence_embedding_dimension.return_value = 384
        self.driver = self.stack.enter_context(patch.object(api, "neo_driver"))
        self.neo = self.driver.return_value.__enter__.return_value.session.return_value.__enter__.return_value
        self.neo.execute_read.return_value = {"current": True}

    def test_current_state_is_ready_and_force_refreshes_graph(self):
        response = self.client.get("/ready")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(response.json()["checks"].values()))
        self.cache.return_value.snapshot.assert_called_once_with(force=True)
        self.encoder.assert_called_once_with(api.embedding_identity()["model"], api.embedding_identity()["revision"])

    def test_live_dependencies_with_missing_model_or_stale_index_are_unready(self):
        for dependency, key in ((self.vector, "current_index"), (self.model, "configured_model")):
            with self.subTest(key=key):
                dependency.return_value = {"current": False}
                response = self.client.get("/ready")
                self.assertEqual(response.status_code, 503)
                self.assertFalse(response.json()["checks"][key])
                dependency.return_value = {"current": True}

    def test_stale_graph_and_embedding_mismatch_are_unready(self):
        self.neo.execute_read.return_value = {"current": False}
        self.assertEqual(self.client.get("/ready").status_code, 503)
        self.neo.execute_read.return_value = {"current": True}
        self.encoder.return_value.get_sentence_embedding_dimension.return_value = 96
        self.assertEqual(self.client.get("/ready").status_code, 503)

    def test_dependency_exception_does_not_expose_credentials(self):
        self.model.side_effect = ValueError("secret-credential-in-provider-message")
        response = self.client.get("/ready")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret-credential", response.text)
        self.assertEqual(response.json()["details"]["model"]["error_type"], "ValueError")
        self.cache.return_value.snapshot.side_effect = FileNotFoundError("secret-path")
        self.assertNotIn("secret-path", self.client.get("/ready").text)

    def test_health_remains_bootstrap_liveness_and_semantic_search_fails_closed(self):
        self.model.return_value = {"current": False}
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.vector.return_value = {"current": False}
        self.assertEqual(self.client.get("/search?q=Example&semantic=true").status_code, 409)
        self.encoder.assert_not_called()

    def test_import_constraints_and_transaction_share_nondefault_database(self):
        driver = self.driver.return_value.__enter__.return_value
        self.neo.execute_write.return_value = {"status": "synchronized"}
        with patch.dict(os.environ, {"NEO4J_DATABASE": "project-database"}), patch.object(api.managed_graph, "ensure_constraints") as constraints:
            result = api.neo_import()
        self.assertEqual(result["status"], "synchronized")
        constraints.assert_called_once_with(driver, "project-database")
        driver.session.assert_called_once_with(database="project-database")


if __name__ == "__main__":
    unittest.main()
