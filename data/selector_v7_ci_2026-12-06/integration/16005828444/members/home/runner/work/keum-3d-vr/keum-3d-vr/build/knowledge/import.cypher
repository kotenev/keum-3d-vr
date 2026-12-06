CREATE CONSTRAINT keum_id IF NOT EXISTS FOR (n:KEUM) REQUIRE n.id IS UNIQUE;
LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row MERGE (n:KEUM {id:row.id}) SET n.kind=row.kind,n.label=row.label;
LOAD CSV WITH HEADERS FROM 'file:///edges.csv' AS row MATCH (a:KEUM {id:row.source}),(b:KEUM {id:row.target}) MERGE (a)-[r:KEUM_LINK {kind:row.kind}]->(b) SET r.status=row.status;
