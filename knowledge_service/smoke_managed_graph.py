"""Exercise scoped sync/rollback on an explicitly disposable CI Neo4j instance."""
import json
import os
import uuid

from knowledge_service import managed_graph
from knowledge_service.api import neo_driver
from knowledge_service.runtime_state import project_scope


def run():
    if os.getenv("KEUM_SYNC_SMOKE_DISPOSABLE") != "1":
        raise ValueError("Set KEUM_SYNC_SMOKE_DISPOSABLE=1 only for a disposable test instance")
    probe = uuid.uuid4().hex
    scope = project_scope()[:24] + ".sync-test-" + probe[:16]
    graph = {"nodes": [{"id": "alpha", "label": "Alpha", "kind": "test"},
                       {"id": "beta", "label": "Beta", "kind": "test"}],
             "edges": [{"source": "alpha", "target": "beta", "kind": "related", "status": "test"}]}
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    with neo_driver() as driver, driver.session(database=database) as session:
        managed_graph.ensure_constraints(driver, database)
        try:
            first = session.execute_write(managed_graph.synchronize, graph, scope)
            second = session.execute_write(managed_graph.synchronize, graph, scope)
            assert first["after"]["current"] and second["before"]["current"] and second["after"]["current"]
            session.run("""
                MATCH (a:KEUMManaged {scope:$scope,id:'alpha'}),(b:KEUMManaged {scope:$scope,id:'beta'})
                CREATE (s:KEUMManaged {scope:$scope,id:'stale'})
                CREATE (f:KEUMSyncSentinel {probe:$probe})
                CREATE (s)-[:KEUM_LINK {scope:$scope,edge_key:'stale'}]->(a)
                CREATE (s)-[:FOREIGN_LINK {probe:$probe}]->(f)
                CREATE (a)-[:FOREIGN_LINK {probe:$probe}]->(f)
                CREATE (a)-[:KEUM_LINK {scope:$scope,edge_key:'duplicate-or-corrupt'}]->(b)
                """, scope=scope, probe=probe).consume()
            before = session.execute_read(managed_graph.audit, graph, scope)
            assert not before["current"] and before["nodes"]["stale"] == ["stale"]
            try:
                session.execute_write(managed_graph.synchronize, graph, scope)
            except managed_graph.ForeignRelationshipConflict:
                pass
            else:
                raise AssertionError("Foreign relationship did not block deletion")
            assert session.execute_read(managed_graph.audit, graph, scope) == before, "Blocked transaction changed owned graph"
            session.run("""
                MATCH (:KEUMManaged {scope:$scope,id:'stale'})-[r:FOREIGN_LINK {probe:$probe}]->(:KEUMSyncSentinel {probe:$probe})
                DELETE r
                """, scope=scope, probe=probe).consume()
            repaired = session.execute_write(managed_graph.synchronize, graph, scope)
            assert repaired["after"]["current"]
            survivor = session.run("""
                MATCH (:KEUMManaged {scope:$scope,id:'alpha'})-[r:FOREIGN_LINK {probe:$probe}]->(f:KEUMSyncSentinel {probe:$probe})
                RETURN count(r) AS relations,count(DISTINCT f) AS nodes
                """, scope=scope, probe=probe).single()
            assert survivor["relations"] == 1 and survivor["nodes"] == 1
            return {"schema": "keum.managed-graph-smoke.v1", "status": "passed", "scope": scope,
                    "idempotent_second_sync": True, "stale_owned_data_removed": True,
                    "foreign_relationship_blocked_deletion": True, "blocked_transaction_rolled_back": True,
                    "foreign_node_and_retained_relationship_preserved": True,
                    "execution_environment": "disposable_ci_database"}
        finally:
            # Only records created by this probe; no global or DETACH deletion.
            session.run("MATCH ()-[r:FOREIGN_LINK {probe:$probe}]->() DELETE r", probe=probe).consume()
            session.run("""
                MATCH (:KEUMManaged {scope:$scope})-[r:KEUM_LINK {scope:$scope}]->(:KEUMManaged {scope:$scope}) DELETE r
                """, scope=scope).consume()
            session.run("MATCH (n:KEUMManaged {scope:$scope}) DELETE n", scope=scope).consume()
            session.run("MATCH (s:KEUMManagedState {scope:$scope}) DELETE s", scope=scope).consume()
            session.run("MATCH (f:KEUMSyncSentinel {probe:$probe}) DELETE f", probe=probe).consume()


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False))
