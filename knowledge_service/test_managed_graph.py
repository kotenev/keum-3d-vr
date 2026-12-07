import copy
import unittest
from unittest.mock import MagicMock, patch

from knowledge_service import managed_graph as managed
from knowledge_service.test_runtime_state import graph


class ManagedGraphTests(unittest.TestCase):
    def test_constraints_use_the_explicit_working_database(self):
        driver = MagicMock()
        managed.ensure_constraints(driver, "project-database")
        self.assertEqual(driver.execute_query.call_count, 2)
        for call in driver.execute_query.call_args_list:
            self.assertEqual(call.kwargs["database_"], "project-database")

    def observed(self):
        expected = managed.desired(graph(), "project")
        nodes = [{**row, "graph_sha256": expected["graph_sha256"]} for row in expected["nodes"]]
        edges = [{**row, "graph_sha256": expected["graph_sha256"]} for row in expected["edges"]]
        return expected, nodes, edges

    def test_audit_finds_stale_missing_changed_and_duplicate_owned_records(self):
        expected, nodes, edges = self.observed()
        self.assertTrue(managed.compare(expected, nodes, edges)["current"])
        changed = copy.deepcopy(edges)
        changed[0]["record_json"] = "tampered"
        for n, e in ((nodes[:-1], edges), (nodes, edges + edges), (nodes, changed),
                     (nodes + [{**nodes[0], "id": "stale"}], edges),
                     ([{**nodes[0], "graph_sha256": "old"}, nodes[1]], edges)):
            result = managed.compare(expected, n, e)
            self.assertFalse(result["current"])
            self.assertFalse(result["foreign_data_modified"])

    def test_foreign_relation_blocks_before_any_project_data_mutation(self):
        tx = MagicMock()
        tx.run.return_value.single.return_value = {"blocked": 1}
        with self.assertRaises(managed.ForeignRelationshipConflict):
            managed.synchronize(tx, graph(), "project")
        queries = [call.args[0] for call in tx.run.call_args_list]
        self.assertEqual(len(queries), 2)
        self.assertNotIn("DELETE", "\n".join(queries))
        self.assertIn("coalesce(r.scope", queries[1])

    def test_nonconvergent_sync_raises_so_managed_transaction_rolls_back(self):
        tx = MagicMock()
        tx.run.return_value.single.return_value = {"blocked": 0}
        with patch.object(managed, "audit", return_value={"current": False}), self.assertRaisesRegex(ValueError, "rolled back"):
            managed.synchronize(tx, graph(), "project")
        queries = [call.args[0] for call in tx.run.call_args_list]
        self.assertFalse(any("DETACH DELETE" in query for query in queries))
        for query in queries:
            if "DELETE" in query:
                self.assertIn("KEUMManaged {scope:$scope}", query)

    def test_current_owned_graph_is_idempotent_without_relation_deletion(self):
        tx = MagicMock()
        tx.run.return_value.single.return_value = {"blocked": 0}
        with patch.object(managed, "audit", return_value={"current": True}):
            result = managed.synchronize(tx, graph(), "project")
        self.assertEqual(result["status"], "synchronized")
        self.assertFalse(any("DELETE r" in call.args[0] for call in tx.run.call_args_list))


if __name__ == "__main__":
    unittest.main()
