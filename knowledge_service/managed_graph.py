"""Idempotent Neo4j synchronization confined to an explicit project namespace.

Legacy KEUM nodes and all foreign nodes/relationships remain untouched. A
foreign relationship attached to a stale managed node blocks removal; no
DETACH DELETE or global graph cleanup is used.
"""
from __future__ import annotations

from .runtime_state import canonical, digest, graph_revision


class ForeignRelationshipConflict(ValueError):
    pass


def desired(graph, scope):
    revision = graph_revision(graph)
    nodes = [{"id": row["id"], "kind": row["kind"], "label": row["label"],
              "record_json": canonical(row)} for row in graph["nodes"]]
    edges = [{"source": row["source"], "target": row["target"], "kind": row["kind"],
              "status": row["status"], "edge_key": digest([row["source"], row["target"], row["kind"]]),
              "record_json": canonical(row)} for row in graph["edges"]]
    return {"scope": scope, "graph_sha256": revision, "nodes": nodes, "edges": edges}


def compare(desired_state, observed_nodes, observed_edges):
    def compare_rows(expected, actual, key):
        wanted = {row[key]: row for row in expected}
        found, duplicates, changed = {}, [], []
        for row in actual:
            identifier = row.get(key)
            if identifier in found:
                duplicates.append(identifier)
            found[identifier] = row
            if identifier in wanted and any(row.get(k) != v for k, v in wanted[identifier].items()):
                changed.append(identifier)
            if row.get("graph_sha256") != desired_state["graph_sha256"]:
                changed.append(identifier)
        return {"expected_count": len(expected), "observed_count": len(actual),
                "missing": sorted(set(wanted) - set(found)), "stale": sorted(set(found) - set(wanted), key=str),
                "changed": sorted(set(changed), key=str), "duplicates": duplicates}
    nodes = compare_rows(desired_state["nodes"], observed_nodes, "id")
    edges = compare_rows(desired_state["edges"], observed_edges, "edge_key")
    current = all(not values[key] for values in (nodes, edges) for key in ("missing", "stale", "changed", "duplicates"))
    return {"schema": "keum.managed-graph-audit.v1", "scope": desired_state["scope"],
            "graph_sha256": desired_state["graph_sha256"], "current": current,
            "status": "current" if current else "stale_or_incomplete", "nodes": nodes, "edges": edges,
            "foreign_data_modified": False, "legacy_unmanaged_data_modified": False}


def audit(tx, graph, scope):
    state = desired(graph, scope)
    nodes = [dict(row) for row in tx.run("""
        MATCH (n:KEUMManaged {scope:$scope})
        RETURN n.id AS id,n.kind AS kind,n.label AS label,n.record_json AS record_json,n.graph_sha256 AS graph_sha256
        """, scope=scope)]
    edges = [dict(row) for row in tx.run("""
        MATCH (a:KEUMManaged {scope:$scope})-[r:KEUM_LINK {scope:$scope}]->(b:KEUMManaged {scope:$scope})
        RETURN a.id AS source,b.id AS target,r.kind AS kind,r.status AS status,r.edge_key AS edge_key,
               r.record_json AS record_json,r.graph_sha256 AS graph_sha256
        """, scope=scope)]
    return compare(state, nodes, edges)


def synchronize(tx, graph, scope):
    state = desired(graph, scope)
    node_ids = [row["id"] for row in state["nodes"]]
    # Serialize writers for this namespace before inspecting/removing stale data.
    tx.run("MERGE (s:KEUMManagedState {scope:$scope}) SET s.lock=coalesce(s.lock,0)+1", scope=scope).consume()
    blocked = tx.run("""
        MATCH (n:KEUMManaged {scope:$scope})-[r]-()
        WHERE (n.id IS NULL OR NOT n.id IN $ids) AND NOT (
            type(r)='KEUM_LINK' AND coalesce(r.scope,'')=$scope AND
            'KEUMManaged' IN labels(startNode(r)) AND 'KEUMManaged' IN labels(endNode(r)) AND
            coalesce(startNode(r).scope,'')=$scope AND coalesce(endNode(r).scope,'')=$scope)
        RETURN count(r) AS blocked
        """, scope=scope, ids=node_ids).single()["blocked"]
    if blocked:
        raise ForeignRelationshipConflict("Foreign relationships protect stale managed nodes; no graph changes committed")
    before = audit(tx, graph, scope)
    # Rebuild only this namespace's owned relationships. This also repairs
    # duplicate/misbound edge keys instead of retaining corrupt additive data.
    if not before["current"]:
        tx.run("""
            MATCH (a:KEUMManaged {scope:$scope})-[r:KEUM_LINK {scope:$scope}]->(b:KEUMManaged {scope:$scope})
            DELETE r
            """, scope=scope).consume()
    tx.run("""
        UNWIND $rows AS row MERGE (n:KEUMManaged {scope:$scope,id:row.id})
        SET n.kind=row.kind,n.label=row.label,n.record_json=row.record_json,n.graph_sha256=$revision
        """, rows=state["nodes"], scope=scope, revision=state["graph_sha256"]).consume()
    tx.run("""
        MATCH (n:KEUMManaged {scope:$scope}) WHERE n.id IS NULL OR NOT n.id IN $ids DELETE n
        """, scope=scope, ids=node_ids).consume()
    tx.run("""
        UNWIND $rows AS row
        MATCH (a:KEUMManaged {scope:$scope,id:row.source}),(b:KEUMManaged {scope:$scope,id:row.target})
        MERGE (a)-[r:KEUM_LINK {scope:$scope,edge_key:row.edge_key}]->(b)
        SET r.kind=row.kind,r.status=row.status,r.record_json=row.record_json,r.graph_sha256=$revision
        """, rows=state["edges"], scope=scope, revision=state["graph_sha256"]).consume()
    after = audit(tx, graph, scope)
    if not after["current"]:
        raise ValueError("Managed graph synchronization did not converge; transaction rolled back")
    tx.run("MATCH (s:KEUMManagedState {scope:$scope}) SET s.graph_sha256=$revision", scope=scope,
           revision=state["graph_sha256"]).consume()
    return {"schema": "keum.managed-graph-sync.v1", "status": "synchronized", "scope": scope,
            "nodes": len(state["nodes"]), "edges": len(state["edges"]), "graph_sha256": state["graph_sha256"],
            "before": before, "after": after, "foreign_data_modified": False, "legacy_unmanaged_data_modified": False}


def ensure_constraints(driver, database):
    driver.execute_query("CREATE CONSTRAINT keum_managed_scope_id IF NOT EXISTS FOR (n:KEUMManaged) REQUIRE (n.scope,n.id) IS UNIQUE", database_=database)
    driver.execute_query("CREATE CONSTRAINT keum_managed_state_scope IF NOT EXISTS FOR (n:KEUMManagedState) REQUIRE n.scope IS UNIQUE", database_=database)
