"""
PrivacyLens: export the Neo4j flows as RDF, using the ontology's own classes and properties.

Reads   Neo4j (what policies say)
Writes  data/rdf/flows.ttl

The export lets the semantic-stack tools work on the facts, not only on the vocabulary:
SHACL validation (pipeline/validate_shacl.py) checks every flow against ontology/shapes.ttl.

Usage:
    python pipeline/export_rdf.py
"""
import hashlib
import os
import re
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, RDFS, XSD

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "rdf" / "flows.ttl"

BASE = "https://privacylens.example.org/"   # must match build_ontology.py
PL = Namespace(BASE + "ontology#")
C = Namespace(BASE + "concept/")
D = Namespace(BASE + "data/")

CERTAINTY = {"does": PL.Does, "may": PL.May, "does_not": PL.DoesNot}

QUERY = """
MATCH (s:Service)-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
RETURN s.id AS service_id, s.name AS service,
       p.id AS policy, p.region AS region, p.collectedOn AS collected_on,
       p.url AS url, p.documentType AS document_type,
       f.id AS flow, f.certainty AS certainty, f.optOut AS opt_out,
       [(f)-[:HAS_ACTION]->(c:Concept) | c.id] AS actions,
       [(f)-[:OF_DATA]->(c:Concept) | c.id] AS data_types,
       [(f)-[:FOR_PURPOSE]->(c:Concept) | c.id] AS purposes,
       [(f)-[:INFERRED_PURPOSE]->(c:Concept) | c.id] AS inferred_purposes,
       [(f)-[:TO_RECIPIENT]->(c:Concept) | c.id] AS recipients,
       [(f)-[:TO_ORGANISATION]->(o:Organisation) | o.name] AS organisations,
       [(f)-[:SUPPORTED_BY]->(st:Statement) | st.text] AS sentences
"""


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "unnamed"


def sha(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def main():
    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(ROOT / ".env")
    auth = (os.getenv("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"), auth=auth) as db:
        rows = [r.data() for r in db.execute_query(QUERY)[0]]

    g = Graph()
    for prefix, ns in [("pl", PL), ("c", C), ("d", D)]:
        g.bind(prefix, ns)

    for r in rows:
        svc = D["service/" + r["service_id"]]
        pol = D["policy/" + slug(r["policy"])]
        flow = D["flow/" + r["flow"]]

        g.add((svc, RDF.type, PL.Service))
        g.add((svc, RDFS.label, Literal(r["service"])))
        g.add((pol, RDF.type, PL.Policy))
        g.add((pol, RDFS.label, Literal(r["policy"])))
        g.add((pol, PL.ofService, svc))
        if r["region"]:
            g.add((pol, PL.region, Literal(r["region"])))
        if r["document_type"]:
            g.add((pol, PL.documentType, Literal(r["document_type"])))
        if r["url"]:
            g.add((pol, PL.sourceURL, Literal(r["url"], datatype=XSD.anyURI)))
        if r["collected_on"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r["collected_on"])):
            g.add((pol, PL.collectedOn, Literal(str(r["collected_on"]), datatype=XSD.date)))

        g.add((pol, PL.hasFlow, flow))
        g.add((flow, RDF.type, PL.Flow))
        for cid in r["actions"]:
            g.add((flow, PL.hasAction, C[cid]))
        for cid in r["data_types"]:
            g.add((flow, PL.concernsData, C[cid]))
        for cid in r["purposes"]:
            g.add((flow, PL.hasPurpose, C[cid]))
        for cid in r["inferred_purposes"]:
            g.add((flow, PL.inferredPurpose, C[cid]))
        for cid in r["recipients"]:
            g.add((flow, PL.recipientCategory, C[cid]))
        for name in r["organisations"]:
            org = D["organisation/" + slug(name)]
            g.add((org, RDF.type, PL.Organisation))
            g.add((org, RDFS.label, Literal(name)))
            g.add((flow, PL.recipient, org))
        if r["certainty"] in CERTAINTY:
            g.add((flow, PL.hasCertainty, CERTAINTY[r["certainty"]]))
        if r["opt_out"]:
            g.add((flow, PL.optOutAvailable, Literal(r["opt_out"])))
        for text in r["sentences"]:
            st = D["statement/" + sha(r["policy"] + "|" + text)]
            g.add((st, RDF.type, PL.Statement))
            g.add((st, PL.text, Literal(text)))
            g.add((flow, PL.supportedBy, st))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    g.serialize(OUT, format="turtle")
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(g)} triples from {len(rows)} flows")


if __name__ == "__main__":
    main()
