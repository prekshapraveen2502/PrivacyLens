"""
PrivacyLens: infer purposes across a policy (PoliGraph's inference, Definitions 2.3-2.4).

Many policies say what they collect in one section and why in another. A collection
flow with no purpose in its own sentence inherits the purposes the SAME policy states
for the same data type, or for a BROADER data type (a purpose stated for "personal data"
applies to location, contact details, and so on). Hierarchy comes from the ontology.

Writes (Flow)-[:INFERRED_PURPOSE {basis, via, sources, rule}]->(Concept) in Neo4j.
Inferred links are kept apart from stated ones (FOR_PURPOSE), so every answer can say
which purposes a policy states directly and which are inferred.

Usage:
    python pipeline/infer_purposes.py          # re-run after any reload; it replaces old inferences
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
from run_cqs import sparql  # same SPARQL helper as the competency questions

HIERARCHY = """
SELECT ?child ?ancestor WHERE {
  ?c skos:inScheme pl:DataTypeScheme ; skos:notation ?child ; skos:broader* ?a .
  ?a skos:notation ?ancestor .
}"""

COUNT_MISSING = """
MATCH (:Policy)-[:HAS_FLOW]->(f:Flow)-[:HAS_ACTION]->(:Concept {id: 'PL-014'})
WHERE f.certainty <> 'does_not' AND NOT EXISTS { (f)-[:FOR_PURPOSE]->() }
RETURN count(DISTINCT f) AS n,
       count(DISTINCT CASE WHEN EXISTS { (f)-[:INFERRED_PURPOSE]->() } THEN f END) AS inferred,
       count(DISTINCT CASE WHEN EXISTS { (f)-[r:INFERRED_PURPOSE]->() WHERE r.basis = 'same data type' }
                           THEN f END) AS same_type
"""

INFER = """
MATCH (p:Policy)-[:HAS_FLOW]->(f:Flow)-[:HAS_ACTION]->(:Concept {id: 'PL-014'})
WHERE f.certainty <> 'does_not' AND NOT EXISTS { (f)-[:FOR_PURPOSE]->() }
MATCH (f)-[:OF_DATA]->(d:Concept)
WITH p, f, d, coalesce($ancestors[d.id], [d.id]) AS covers
MATCH (p)-[:HAS_FLOW]->(g:Flow)-[:FOR_PURPOSE]->(pu:Concept)
WHERE g <> f AND g.certainty <> 'does_not'
  AND EXISTS { (g)-[:HAS_ACTION]->(ga:Concept) WHERE ga.label IN ['Collect', 'Use'] }
MATCH (g)-[:OF_DATA]->(gd:Concept) WHERE gd.id IN covers
WITH f, pu, collect(DISTINCT g.id) AS sources, collect(DISTINCT gd.label) AS via,
     max(CASE WHEN gd.id = d.id THEN 1 ELSE 0 END) AS same
MERGE (f)-[r:INFERRED_PURPOSE]->(pu)
SET r.basis = CASE same WHEN 1 THEN 'same data type' ELSE 'broader data type' END,
    r.via = via, r.sources = sources[0..20],
    r.rule = 'purpose inheritance within a policy (PoliGraph Def. 2.3-2.4)'
RETURN count(r) AS links
"""


def main():
    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(ROOT / ".env")

    ancestors = {}
    for r in sparql(HIERARCHY):
        ancestors.setdefault(r["child"], []).append(r["ancestor"])
    print(f"Hierarchy from the ontology: {len(ancestors)} data types and their broader types")

    auth = (os.getenv("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"), auth=auth) as db:
        db.execute_query("MATCH ()-[r:INFERRED_PURPOSE]->() DELETE r")
        before = db.execute_query(COUNT_MISSING)[0][0]["n"]
        links = db.execute_query(INFER, ancestors=ancestors)[0][0]["links"]
        after = db.execute_query(COUNT_MISSING)[0][0]

    inferred, same = after["inferred"], after["same_type"]
    print(f"\nCollection flows with no purpose in their own sentence: {before}")
    print(f"  purpose inferred from elsewhere in the same policy:      {inferred}")
    print(f"    for the same data type:                              {same}")
    print(f"    only through a broader data type:                    {inferred - same}")
    print(f"  no purpose stated anywhere in the policy:              {before - inferred}")
    print(f"\nWrote {links} INFERRED_PURPOSE links.")


if __name__ == "__main__":
    main()
