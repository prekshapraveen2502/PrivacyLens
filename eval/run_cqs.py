"""
PrivacyLens: run competency questions against the knowledge graph.

Each competency question (CQ) is a question a user or agent would ask. Here each one is
answered by real queries:
  * Neo4j (Cypher) holds what policies SAY: services, policies, flows, sentences.
  * GraphDB (SPARQL) holds what terms MEAN: the vocabulary hierarchy and laws.
  * Hybrid CQs ask GraphDB first (e.g. "which data types count as location data?"),
    then pass those concept IDs to Neo4j ("which flows involve any of them?").

Usage:
    python eval/run_cqs.py                     # run all CQs
    python eval/run_cqs.py --cq CQ3            # run one
    python eval/run_cqs.py --cq CQ4 --service meta
    python eval/run_cqs.py --cq CQ6 --service meta --other tiktok
    python eval/run_cqs.py --cq CQ6 --service uber --by-region
    python eval/run_cqs.py --cq CQ10 --service uber
    python eval/run_cqs.py --cq CQ15 --service uber --text "large language models"
    python eval/run_cqs.py --explain           # also print the queries used
"""
import argparse
import os
import textwrap
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
PREFIXES = """PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX c: <https://privacylens.example.org/concept/>
PREFIX pl: <https://privacylens.example.org/ontology#>
PREFIX dcterms: <http://purl.org/dc/terms/>
"""


# ---------------------------------------------------------------- store helpers

_LOCAL_GRAPH = None


def _local_sparql(query):
    """Run SPARQL in-process with rdflib over ontology/privacylens.ttl (no GraphDB server).
    Used by the hosted app; same queries, same result format as GraphDB."""
    global _LOCAL_GRAPH
    if _LOCAL_GRAPH is None:
        from rdflib import Graph
        _LOCAL_GRAPH = Graph().parse(ROOT / "ontology" / "privacylens.ttl", format="turtle")
    rows = []
    for row in _LOCAL_GRAPH.query(PREFIXES + query):
        rows.append({k: str(v) for k, v in row.asdict().items() if v is not None})
    return rows


def sparql(query):
    """GraphDB by default; set PRIVACYLENS_SPARQL=local to run in-process (hosted app)."""
    if os.getenv("PRIVACYLENS_SPARQL", "").lower() == "local":
        return _local_sparql(query)
    base = os.getenv("GRAPHDB_URL", "http://localhost:7200")
    repo = os.getenv("GRAPHDB_REPO", "privacylens")
    r = requests.post(f"{base}/repositories/{repo}", data={"query": PREFIXES + query},
                      headers={"Accept": "application/sparql-results+json"}, timeout=30)
    r.raise_for_status()
    return [{k: v["value"] for k, v in b.items()} for b in r.json()["results"]["bindings"]]


def concepts_under(concept_id, include_self=True):
    """IDs of a concept and everything below it in the hierarchy (asked of GraphDB)."""
    path = "skos:broader*" if include_self else "skos:broader+"
    rows = sparql(f"SELECT ?id ?label WHERE {{ ?x {path} c:{concept_id} ; "
                  f"skos:notation ?id ; skos:prefLabel ?label . }}")
    return rows


SHOW_HOOK = None  # the web app sets this to render tables itself instead of printing them


def show(rows, columns):
    if not rows:
        print("    (no results)")
        return
    rows = [{k: ", ".join(map(str, v)) if isinstance(v, list) else v for k, v in r.items()} for r in rows]
    if SHOW_HOOK:
        SHOW_HOOK(rows, columns)
        return
    widths = {c: min(max(len(c), *(len(str(r[c])) for r in rows)), 90) for c in columns}
    print("    " + "  ".join(c.ljust(widths[c]) for c in columns))
    print("    " + "  ".join("-" * widths[c] for c in columns))
    for r in rows:
        print("    " + "  ".join(str(r[c])[:90].ljust(widths[c]) for c in columns))


def explain(label, query, enabled):
    if enabled:
        print(f"\n  {label}:")
        print(textwrap.indent(textwrap.dedent(query).strip(), "      "))


# ---------------------------------------------------------------- competency questions

def cq1(db, args):
    """Which services say they use data to train AI models, and can users opt out?"""
    q = """
    MATCH (s:Service)-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
          -[:FOR_PURPOSE]->(:Concept {id: 'PL-012'})
    MATCH (f)-[:OF_DATA]->(d:Concept)
    RETURN s.name AS service, p.region AS region, f.certainty AS certainty,
           f.optOut AS opt_out, count(DISTINCT f) AS flows,
           count(DISTINCT CASE WHEN f.llmCertainty <> f.certainty THEN f END) AS corrected,
           count(DISTINCT CASE WHEN any(x IN coalesce(f.reviewFlags, []) WHERE NOT x STARTS WITH 'corrected') THEN f END) AS to_review,
           collect(DISTINCT d.label)[0..3] AS data_types
    ORDER BY service, region, certainty
    """
    explain("Cypher (Neo4j)", q, args.explain)
    rows, _, _ = db.execute_query(q)
    show([r.data() for r in rows], ["service", "region", "certainty", "opt_out", "flows", "corrected", "to_review", "data_types"])


def cq3(db, args):
    """Which services share any kind of location data for advertising or with ad partners?"""
    location = concepts_under("PL-002")
    explain("SPARQL (GraphDB): every concept under Location data",
            "SELECT ?id ?label WHERE { ?x skos:broader* c:PL-002 ; skos:notation ?id ; skos:prefLabel ?label . }",
            args.explain)
    print(f"  GraphDB: location data includes {', '.join(r['label'] for r in location)}")
    q = """
    MATCH (s:Service)-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)-[:HAS_ACTION]->(a:Concept)
    WHERE a.id IN ['PL-015', 'PL-016'] AND f.certainty <> 'does_not'
    MATCH (f)-[:OF_DATA]->(d:Concept) WHERE d.id IN $data
    OPTIONAL MATCH (f)-[:FOR_PURPOSE]->(pu:Concept)
    OPTIONAL MATCH (f)-[:TO_RECIPIENT]->(rc:Concept)
    WITH s, p, d, a, f, pu, rc
    WHERE pu.id = 'PL-010' OR rc.id = 'PL-018'
    RETURN s.name AS service, p.region AS region, a.label AS action,
           d.label AS data_type, f.optOut AS opt_out, count(DISTINCT f) AS flows
    ORDER BY service, region
    """
    explain("Cypher (Neo4j), with those IDs passed in as $data", q, args.explain)
    rows, _, _ = db.execute_query(q, data=[r["id"] for r in location])
    show([r.data() for r in rows], ["service", "region", "action", "data_type", "opt_out", "flows"])


def cq4(db, args):
    """Which personal data does a service collect, including data its policy doesn't call personal?"""
    personal = concepts_under("PL-001", include_self=False)
    explain("SPARQL (GraphDB): every concept below Personal data",
            "SELECT ?id ?label WHERE { ?x skos:broader+ c:PL-001 ; skos:notation ?id ; skos:prefLabel ?label . }",
            args.explain)
    print(f"  GraphDB: {len(personal)} data types count as personal data")
    q = """
    MATCH (s:Service {id: $service})-[:PUBLISHES]->(:Policy)-[:HAS_FLOW]->(f:Flow)
          -[:HAS_ACTION]->(:Concept {id: 'PL-014'})
    MATCH (f)-[:OF_DATA]->(d:Concept) WHERE d.id IN $personal
    MATCH (f)-[:DESCRIBED_AS]->(t:LocalTerm)
    RETURN d.label AS shared_concept, collect(DISTINCT t.phrase)[0..4] AS policy_wording
    ORDER BY shared_concept
    """
    explain("Cypher (Neo4j), with those IDs passed in as $personal", q, args.explain)
    print(f"  Service: {args.service}")
    rows, _, _ = db.execute_query(q, service=args.service, personal=[r["id"] for r in personal])
    show([r.data() for r in rows], ["shared_concept", "policy_wording"])


def cq12(db, args):
    """Which named companies receive data from the most services?"""
    q = """
    MATCH (s:Service)-[:PUBLISHES]->(:Policy)-[:HAS_FLOW]->(:Flow)-[:TO_ORGANISATION]->(o:Organisation)
    RETURN o.name AS organisation, count(DISTINCT s) AS services,
           collect(DISTINCT s.name) AS from_services
    ORDER BY services DESC, organisation LIMIT 10
    """
    explain("Cypher (Neo4j)", q, args.explain)
    rows, _, _ = db.execute_query(q)
    show([r.data() for r in rows], ["organisation", "services", "from_services"])


# Shared pieces for the CQs below
DOC = "coalesce(p.name, p.id)"
FLOW_COLUMNS = ["region", "action", "data_type", "purpose", "recipient", "organisation", "certainty", "opt_out"]
FLOW_RETURN = f"""
       p.region AS region, {DOC} AS document,
       [(f)-[:HAS_ACTION]->(c:Concept) | c.label] AS action,
       [(f)-[:OF_DATA]->(c:Concept) | c.label] AS data_type,
       [(f)-[:FOR_PURPOSE]->(c:Concept) | c.label] AS purpose,
       [(f)-[:TO_RECIPIENT]->(c:Concept) | c.label] AS recipient,
       [(f)-[:TO_ORGANISATION]->(o:Organisation) | o.name] AS organisation,
       f.certainty AS certainty, f.optOut AS opt_out,
       [(f)-[:SUPPORTED_BY]->(st:Statement) | st.text][0] AS sentence"""


def show_flows(rows):
    """Flow rows as a table, then each distinct source sentence once."""
    show(rows, FLOW_COLUMNS)
    sentences = []
    for r in rows:
        if r.get("sentence") and r["sentence"] not in sentences:
            sentences.append(r["sentence"])
    if sentences:
        print("\n    Source sentences:")
        for t in sentences[:8]:
            print(f"    - \"{t[:200]}\"")
        if len(sentences) > 8:
            print(f"    ... and {len(sentences) - 8} more")


def cq6(db, args):
    """How do two services differ in data types, recipients and AI training?
    With --by-region: how does one service's policy differ between regions?"""
    if args.by_region:
        q_regions = "MATCH (s:Service {id: $service})-[:PUBLISHES]->(p:Policy) RETURN DISTINCT p.region AS region ORDER BY region"
        regions = [r["region"] for r in db.execute_query(q_regions, service=args.service)[0]]
        if len(regions) < 2:
            print(f"  {args.service} has one region in the corpus ({', '.join(map(str, regions))}); nothing to compare.")
            return
        sides = [(args.service, regions[0]), (args.service, regions[1])]
        names = [f"{args.service} {regions[0]}", f"{args.service} {regions[1]}"]
    else:
        sides = [(args.service, None), (args.other, None)]
        names = [args.service, args.other]

    q = """
    MATCH (s:Service {id: $service})-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
    WHERE f.certainty <> 'does_not' AND ($region IS NULL OR p.region = $region)
    OPTIONAL MATCH (f)-[:HAS_ACTION]->(a:Concept)
    OPTIONAL MATCH (f)-[:OF_DATA]->(d:Concept)
    OPTIONAL MATCH (f)-[:FOR_PURPOSE]->(pu:Concept)
    OPTIONAL MATCH (f)-[:TO_RECIPIENT]->(r:Concept)
    RETURN DISTINCT a.label AS action, d.label AS data_type,
           coalesce(pu.label, '-') AS purpose, coalesce(r.label, '-') AS recipient
    """
    explain("Cypher (Neo4j), run once per side; a practice = (action, data type, purpose, recipient)", q, args.explain)
    a, b = [{(r["action"], r["data_type"], r["purpose"], r["recipient"])
             for r in (x.data() for x in db.execute_query(q, service=svc, region=reg)[0])}
            for svc, reg in sides]

    def part(practices, i):
        return {x[i] for x in practices if x[i] and x[i] != "-"}

    rows = []
    for aspect, i in (("data types", 1), ("recipients", 3), ("purposes", 2)):
        pa, pb = part(a, i), part(b, i)
        rows.append({"aspect": aspect, f"only {names[0]}": ", ".join(sorted(pa - pb)) or "-",
                     "both": ", ".join(sorted(pa & pb)) or "-", f"only {names[1]}": ", ".join(sorted(pb - pa)) or "-"})
    ai = ["yes" if any(x[2] == "AI model training" for x in side) else "not stated" for side in (a, b)]
    rows.append({"aspect": "AI training", f"only {names[0]}": ai[0], "both": "", f"only {names[1]}": ai[1]})

    print(f"  Comparing {names[0]} and {names[1]} ('does not' statements left out)")
    show(rows, ["aspect", f"only {names[0]}", "both", f"only {names[1]}"])
    jaccard = len(a & b) / len(a | b) if a | b else 0.0
    print(f"\n  Practice similarity (Jaccard): {jaccard:.2f}  "
          f"({len(a & b)} shared of {len(a | b)} distinct practices)")


def cq10(db, args):
    """If we use vendor X, who does it share or sell data with, which data, for what purposes?"""
    q = f"""
    MATCH (s:Service {{id: $service}})-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
          -[:HAS_ACTION]->(a:Concept)
    WHERE a.id IN ['PL-015', 'PL-016']
    RETURN {FLOW_RETURN}
    ORDER BY certainty, region
    """
    explain("Cypher (Neo4j)", q, args.explain)
    print(f"  Service: {args.service}")
    rows = [r.data() for r in db.execute_query(q, service=args.service)[0]]
    groups = {}
    for r in rows:
        key = tuple(", ".join(r[c]) if isinstance(r[c], list) else str(r[c]) for c in FLOW_COLUMNS)
        g = groups.setdefault(key, {**dict(zip(FLOW_COLUMNS, key)), "flows": 0, "sentence": r["sentence"]})
        g["flows"] += 1
    grouped = sorted(groups.values(), key=lambda g: (g["certainty"], g["action"], -g["flows"]))
    show(grouped, FLOW_COLUMNS + ["flows"])
    print(f"\n  {len(rows)} flows grouped into {len(grouped)} distinct practices.")


def cq11(db, args):
    """Does vendor X allow AI training on customer data, and can it be turned off?
    'Does not' statements are kept: they are part of the answer."""
    q = f"""
    MATCH (s:Service {{id: $service}})-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
          -[:FOR_PURPOSE]->(:Concept {{id: 'PL-012'}})
    RETURN {FLOW_RETURN}
    ORDER BY certainty, region
    """
    explain("Cypher (Neo4j)", q, args.explain)
    print(f"  Service: {args.service}")
    rows, _, _ = db.execute_query(q, service=args.service)
    show_flows([r.data() for r in rows])


def cq13(db, args):
    """How many services mention AI training, which data types, how many offer an opt-out?"""
    q = """
    MATCH (s:Service)-[:PUBLISHES]->(:Policy)-[:HAS_FLOW]->(f:Flow)-[:FOR_PURPOSE]->(:Concept {id: 'PL-012'})
    WHERE f.certainty <> 'does_not'
    OPTIONAL MATCH (f)-[:OF_DATA]->(d:Concept)
    WITH s, count(DISTINCT f) AS flows, collect(DISTINCT d.label) AS data_types,
         collect(DISTINCT f.optOut) AS opt_outs
    RETURN s.name AS service, flows, data_types,
           CASE WHEN 'yes' IN opt_outs THEN 'yes' ELSE 'not stated' END AS opt_out
    ORDER BY service
    """
    explain("Cypher (Neo4j)", q, args.explain)
    rows = [r.data() for r in db.execute_query(q)[0]]
    total = db.execute_query("MATCH (s:Service) RETURN count(s) AS n")[0][0]["n"]
    show(rows, ["service", "flows", "data_types", "opt_out"])
    with_opt_out = sum(1 for r in rows if r["opt_out"] == "yes")
    print(f"\n  {len(rows)} of {total} services state AI-training use (does or may); "
          f"{with_opt_out} of them state an opt-out.")


def collection_dates():
    """Policy file name -> collection date, from data/manifest.csv.
    The manifest has no file-name column; files are named
    <service_id>_<document_type>_<region>.txt (e.g. uber_supplemental_notice_us.txt)."""
    import csv
    path = ROOT / "data" / "manifest.csv"
    if not path.exists():
        return {}
    dates = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            name = f"{r['service_id']}_{r['document_type']}_{r['region'].lower()}.txt"
            dates[name] = r.get("collected_on", "")
    return dates


def cq15(db, args):
    """Which exact sentence, from which policy and collection date, supports a claim about service X?"""
    q = f"""
    MATCH (s:Service {{id: $service}})-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(:Flow)-[:SUPPORTED_BY]->(st:Statement)
    WHERE toLower(st.text) CONTAINS toLower($text)
    RETURN DISTINCT {DOC} AS document, p.region AS region, p.collectedOn AS collected_on,
           st.text AS sentence
    ORDER BY document
    """
    explain("Cypher (Neo4j)", q, args.explain)
    print(f"  Service: {args.service}   claim contains: \"{args.text}\"")
    rows = [r.data() for r in db.execute_query(q, service=args.service, text=args.text)[0]]
    dates = collection_dates()
    for r in rows:
        r["collected_on"] = r.get("collected_on") or dates.get(Path(str(r["document"])).name, "not recorded")
    show(rows, ["document", "region", "collected_on"])
    for r in rows:
        print(f"    - \"{r['sentence'][:220]}\"")


# ---------------------------------------------------------------- law layer (GraphDB)

RIGHTS_QUERY = """
SELECT ?law ?lawName ?jurisdiction ?right ?note ?about
WHERE {
  ?l a pl:Law ; rdfs:label ?lawName ; pl:appliesIn ?j ; pl:grantsRight ?r .
  ?j rdfs:label ?jurisdiction .
  ?r skos:prefLabel ?right .
  BIND(STRAFTER(STR(?l), "#") AS ?law)
  OPTIONAL { ?r skos:note ?note }
  OPTIONAL { ?r pl:rightConcerns ?x . ?x skos:prefLabel ?about }
}
"""
# No GROUP_CONCAT: rdflib (the hosted app) fails on it over unbound OPTIONAL values,
# so rows are combined in rights_by_law().

# Which law applies to a policy, from the policy's region.
REGION_LAWS = {"EEA": ["GDPR"], "US": ["CCPA"], "India": ["DPDP"], "Global": ["GDPR", "CCPA", "DPDP"]}


def rights_by_law(args):
    explain("SPARQL (GraphDB): every right, the law that grants it, where it applies, what it concerns",
            RIGHTS_QUERY, args.explain)
    rights = {}
    for r in sparql(RIGHTS_QUERY):
        key = (r["law"], r["right"])
        row = rights.setdefault(key, {"law": r["law"], "lawName": r["lawName"],
                                      "jurisdiction": r["jurisdiction"], "right": r["right"],
                                      "ref": "", "_about": []})
        if r.get("note"):
            row["ref"] = r["note"].replace("Legal reference: ", "")
        if r.get("about") and r["about"] not in row["_about"]:
            row["_about"].append(r["about"])
    rows = []
    for key in sorted(rights):
        row = rights[key]
        about = row.pop("_about")
        row["concerns"] = ", ".join(sorted(about)) or "personal data in general"
        rows.append(row)
    return rows


def cq16(db, args):
    """For each right or requirement in an answer, which law and jurisdiction does it come from?"""
    rows = rights_by_law(args)
    show(rows, ["right", "law", "jurisdiction", "ref"])
    print(f"\n  {len(rows)} rights across {len({r['law'] for r in rows})} laws.")


def cq5(db, args):
    """If I live in California, what rights do I have over service X's use of my data for
    advertising, and which of those also apply in the EU and India?"""
    ad_terms = {r["label"] for r in sparql(
        "SELECT ?label WHERE { c:PL-010 skos:broader* ?x . ?x skos:prefLabel ?label . }")}
    explain("SPARQL (GraphDB): Advertising and every broader purpose",
            "SELECT ?label WHERE { c:PL-010 skos:broader* ?x . ?x skos:prefLabel ?label . }", args.explain)

    q = """
    MATCH (s:Service {id: $service})-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
    WHERE f.certainty <> 'does_not'
      AND (EXISTS { (f)-[:FOR_PURPOSE]->(:Concept {id: 'PL-010'}) }
           OR EXISTS { (f)-[:TO_RECIPIENT]->(:Concept {id: 'PL-018'}) })
    RETURN p.region AS region, count(f) AS ad_flows,
           collect(DISTINCT f.optOut) AS opt_out_values
    ORDER BY region
    """
    explain("Cypher (Neo4j): the service's advertising flows by policy region", q, args.explain)
    print(f"  Service: {args.service}")
    flows = [r.data() for r in db.execute_query(q, service=args.service)[0]]
    for r in flows:
        r["opt_out_stated"] = "yes" if "yes" in r.pop("opt_out_values") else "not stated"
    show(flows, ["region", "ad_flows", "opt_out_stated"])

    rows = rights_by_law(args)
    for r in rows:
        about = {x.strip() for x in r["concerns"].split(",")}
        r["about_advertising"] = "yes" if about & ad_terms else "general"
    print("\n  Rights by jurisdiction (\"yes\" = the right is specifically about advertising or marketing):")
    show(rows, ["jurisdiction", "right", "about_advertising", "ref"])


def cq2(db, args):
    """For service X, can I refuse AI training on my content and keep my account?
    Does the answer differ between the EU and California?"""
    q = """
    MATCH (s:Service {id: $service})-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)
          -[:FOR_PURPOSE]->(:Concept {id: 'PL-012'})
    OPTIONAL MATCH (f)-[:SUPPORTED_BY]->(st:Statement)
    RETURN p.region AS region, f.certainty AS certainty, f.optOut AS opt_out,
           count(DISTINCT f) AS flows, collect(DISTINCT st.text) AS sentences
    ORDER BY region, certainty
    """
    explain("Cypher (Neo4j): the service's AI-training flows by policy region", q, args.explain)
    print(f"  Service: {args.service}")
    flows = [r.data() for r in db.execute_query(q, service=args.service)[0]]
    show(flows, ["region", "certainty", "opt_out", "flows"])
    for t in dict.fromkeys(t for r in flows for t in r["sentences"]):
        print(f"    - \"{t.replace('(opens in a new window)', '')[:200]}\"")

    rights = [r for r in rights_by_law(args) if "Opt-out" in r["concerns"] and r["law"] in ("GDPR", "CCPA")]
    print("\n  Rights that let a person stop or refuse a use of their data (EU vs California):")
    show(rights, ["jurisdiction", "right", "concerns", "ref"])

    regions = {r["region"] for r in flows}
    print("\n  Reading the answer:")
    if not flows:
        print("    The graph has no AI-training statement for this service.")
    elif all(r["certainty"] == "does_not" for r in flows):
        print("    Every AI-training statement is a 'does not': the policy says the content isn't used for it.")
    else:
        stated = "an opt-out is stated" if any(r["opt_out"] == "yes" for r in flows) else "no opt-out is stated"
        print(f"    The policy states AI-training use ({', '.join(sorted(regions))} policies) and {stated}.")
    print("    Whether training is a condition of keeping the account is not recorded in the graph;")
    print("    the legal rights above apply where their conditions are met (e.g. withdrawing consent")
    print("    only where processing is based on consent).")


# ---------------------------------------------------------------- CQ14

NON_PERSONAL_WORDS = ["non-personal", "nonpersonal", "anonymous", "anonymized", "anonymised", "aggregated",
                      "de-identified", "deidentified", "pseudonymized", "pseudonymised"]


def cq14(db, args):
    """Which policies describe a data type as 'non-personal' or 'anonymous' when the
    ontology classifies it as personal data? (PoliGraph Section 5.2, 'correct definitions')"""
    personal = concepts_under("PL-001")
    explain("SPARQL (GraphDB): Personal data and every concept below it",
            "SELECT ?id ?label WHERE { ?x skos:broader* c:PL-001 ; skos:notation ?id ; skos:prefLabel ?label . }",
            args.explain)
    q = """
    MATCH (s:Service)-[:PUBLISHES]->(p:Policy)-[:HAS_FLOW]->(f:Flow)-[:DESCRIBED_AS]->(t:LocalTerm)
    WHERE any(w IN $words WHERE toLower(t.phrase) CONTAINS w)
    MATCH (f)-[:OF_DATA]->(d:Concept) WHERE d.id IN $personal
    OPTIONAL MATCH (f)-[:SUPPORTED_BY]->(st:Statement)
    RETURN s.name AS service, t.phrase AS policy_wording, d.label AS ontology_concept,
           count(DISTINCT f) AS flows, collect(DISTINCT st.text) AS sentences
    ORDER BY service, flows DESC
    """
    explain("Cypher (Neo4j), with those IDs passed in as $personal", q, args.explain)
    rows = [r.data() for r in db.execute_query(q, words=NON_PERSONAL_WORDS,
                                                personal=[r["id"] for r in personal])[0]]
    show([{k: v for k, v in r.items() if k != "sentences"} for r in rows],
         ["service", "policy_wording", "ontology_concept", "flows"])
    print(f"\n  {len(rows)} candidates across {len({r['service'] for r in rows})} services.")
    for t in dict.fromkeys(t for r in rows for t in r["sentences"]):
        print(f"    - \"{t[:200]}\"")
    print("\n  These are candidates for review, not violations: de-identified data can be")
    print("  non-personal if it truly can't identify someone. PoliGraph reports the same pattern.")


# ---------------------------------------------------------------- CQ8 (SHACL)

def cq8(db, args):
    """Which data types collected in a policy have no stated purpose? Answered by SHACL:
    ontology/shapes.ttl, CollectPurposeShape, run over the RDF export of the flows."""
    import sys
    sys.path.insert(0, str(ROOT / "pipeline"))
    from validate_shacl import describe, validate

    explain("SHACL (ontology/shapes.ttl), CollectPurposeShape", """
    SELECT $this WHERE {
      $this pl:hasAction c:PL-014 .                          # Collect
      FILTER NOT EXISTS { $this pl:hasCertainty pl:DoesNot }
      FILTER NOT EXISTS { $this pl:hasPurpose ?purpose }
    }""", args.explain)
    _, results, data = validate()
    gaps = [{**r, **describe(data, r["focus"])} for r in results
            if r["message"].startswith("Data is collected but no purpose")]
    inferred = [{**r, **describe(data, r["focus"])} for r in results
                if r["message"].startswith("Purpose not in the same statement")]
    print(f"  Collection statements without a purpose in their own sentence: {len(gaps) + len(inferred)}")
    print(f"    purpose inferred from elsewhere in the same policy: {len(inferred)}")
    print(f"    no purpose stated anywhere in the policy:           {len(gaps)}\n")

    per_service = {}
    for g in gaps:
        per_service[g["service"]] = per_service.get(g["service"], 0) + 1
    show([{"service": k, "no_purpose_anywhere": v} for k, v in sorted(per_service.items())],
         ["service", "no_purpose_anywhere"])

    key = args.service.lower()
    mine = [g for g in gaps if key in g["service"].lower() or key in g["policy"].lower()]
    by_type = {}
    for g in mine:
        t = by_type.setdefault((g["policy"], g["data_types"]), {"policy": g["policy"],
                               "data_type": g["data_types"], "flows": 0, "sentence": g["sentence"]})
        t["flows"] += 1
    print(f"\n  {args.service}: data collected with no purpose stated anywhere in the policy")
    show(sorted(by_type.values(), key=lambda t: -t["flows"]), ["policy", "data_type", "flows"])
    for t in list(by_type.values())[:5]:
        if t["sentence"]:
            print(f"    - \"{t['sentence'][:200]}\"")
    print("\n  The same check runs on any policy put through the pipeline, so a draft policy")
    print("  can be checked before publishing.")


# ---------------------------------------------------------------- disclosure requirements (CQ7, CQ9)

REQUIREMENTS_QUERY = """
SELECT ?law ?requirement ?topicId ?topic ?ref WHERE {
  ?l a pl:Law ; pl:requiresDisclosure ?r .
  BIND(STRAFTER(STR(?l), "#") AS ?law)
  ?r skos:prefLabel ?requirement ; skos:closeMatch ?t .
  ?t skos:notation ?topicId ; skos:prefLabel ?topic .
  OPTIONAL { ?r dcterms:source ?ref }
}
ORDER BY ?law ?ref
"""

# Disclosure topics PrivacyLens can check from the graph; everything else is "not extracted".
CHECKABLE = {"PL-026": "data types", "PL-027": "purposes", "PL-028": "recipients",
             "PL-029": "sale or sharing", "PL-037": "opt-out of sale or sharing"}


def requirements(args):
    explain("SPARQL (GraphDB): each law's disclosure requirements and the topic each maps to",
            REQUIREMENTS_QUERY, args.explain)
    rows = sparql(REQUIREMENTS_QUERY)
    for r in rows:
        r.setdefault("ref", "")
        r["topic"] = r["topic"].replace("Disclosure: ", "")
    return rows


def cq9(db, args):
    """My policy meets the California requirements in the ontology. What else would I
    need to disclose to launch in India? (A set difference over disclosure topics.)"""
    have, need = args.from_law.upper(), args.to_law.upper()
    rows = requirements(args)
    covered = {r["topicId"] for r in rows if r["law"] == have}
    target = [r for r in rows if r["law"] == need]
    extra = [r for r in target if r["topicId"] not in covered]
    already = [r for r in target if r["topicId"] in covered]
    print(f"  Going from {have} to {need}: {len(extra)} additional disclosures, "
          f"{len(already)} already covered by {have} requirements.\n")
    print("  Additional disclosures needed:")
    show(extra, ["requirement", "topic", "ref"])
    print(f"\n  Already covered by a {have} requirement on the same topic:")
    show(already, ["requirement", "topic", "ref"])
    print("\n  Based on the requirements recorded in the ontology; not legal advice.")


def cq7(db, args):
    """Which disclosures required by GDPR are missing from a policy? Each GDPR requirement
    is checked against the policy's flows (SHACL warnings for purposes and recipients);
    requirements PrivacyLens doesn't extract are reported as such."""
    import sys
    sys.path.insert(0, str(ROOT / "pipeline"))
    from rdflib import Namespace
    from rdflib.namespace import RDF, RDFS
    from validate_shacl import validate

    PLN = Namespace("https://privacylens.example.org/ontology#")
    CN = Namespace("https://privacylens.example.org/concept/")
    law = args.law.upper()
    regions = {"GDPR": {"EEA", "Global"}, "CCPA": {"US", "Global"}, "DPDP": {"India", "Global"}}[law]

    reqs = [r for r in requirements(args) if r["law"] == law]
    _, results, data = validate()
    no_purpose = {r["focus"] for r in results if r["message"].startswith("Data is collected but no purpose")}
    no_recipient = {r["focus"] for r in results if r["message"].startswith("Data is shared or sold but no recipient")}

    policies = []
    for pol in data.subjects(RDF.type, PLN.Policy):
        svc = data.value(pol, PLN.ofService)
        sid = str(svc).rsplit("/", 1)[-1]
        if sid == args.service and str(data.value(pol, PLN.region)) in regions:
            policies.append(pol)
    if not policies:
        print(f"  {args.service} has no policy in the graph that {law} applies to ({', '.join(sorted(regions))}).")
        return

    def status(topic, flows):
        live = [f for f in flows if data.value(f, PLN.hasCertainty) != PLN.DoesNot]
        collected = [f for f in live if (f, PLN.hasAction, CN["PL-014"]) in data]
        shared = [f for f in live if data.value(f, PLN.hasAction) in (CN["PL-015"], CN["PL-016"])]
        if topic == "PL-026":
            types = {d for f in collected for d in data.objects(f, PLN.concernsData)}
            return ("stated", f"{len(types)} data types") if types else ("not found", "no collection statements")
        if topic == "PL-027":
            if not collected:
                return "not found", "no collection statements"
            direct = sum(1 for f in collected if (f, PLN.hasPurpose, None) in data)
            missing = sum(1 for f in collected if f in no_purpose)
            inferred = len(collected) - direct - missing
            detail = f"{direct} stated in the same sentence, {inferred} inferred from elsewhere, {missing} not stated anywhere"
            return ("stated" if missing == 0 else "partly"), detail
        if topic == "PL-028":
            if not shared:
                return "not found", "no sharing statements"
            ok = len([f for f in shared if f not in no_recipient])
            return ("stated" if ok == len(shared) else "partly"), f"{ok} of {len(shared)} sharing statements name a recipient"
        if topic == "PL-029":
            any_ss = [f for f in flows if data.value(f, PLN.hasAction) in (CN["PL-015"], CN["PL-016"])]
            return ("stated", f"{len(any_ss)} sale/sharing statements") if any_ss else ("not found", "")
        if topic == "PL-037":
            opt = [f for f in shared if str(data.value(f, PLN.optOutAvailable)) == "yes"]
            return ("stated", f"{len(opt)} sharing statements with an opt-out") if opt else ("not found", "")
        return "not extracted", "PrivacyLens does not extract this yet"

    for pol in policies:
        flows = list(data.objects(pol, PLN.hasFlow))
        print(f"\n  Policy: {data.value(pol, RDFS.label)}  ({len(flows)} flows)")
        rows = []
        for r in reqs:
            st, detail = status(r["topicId"], flows)
            rows.append({"requirement": r["requirement"], "ref": r["ref"], "status": st, "detail": detail})
        show(rows, ["requirement", "ref", "status", "detail"])
        counts = {k: sum(1 for x in rows if x["status"] == k) for k in ("stated", "partly", "not found", "not extracted")}
        checked = len(rows) - counts["not extracted"]
        print(f"\n  {checked} of {len(rows)} {law} disclosures can be checked from the graph: "
              f"{counts['stated']} stated, {counts['partly']} partly, {counts['not found']} not found. "
              f"{counts['not extracted']} are not extracted yet.")
    print("  Purposes stated elsewhere in the policy count, through purpose inference")
    print("  (pipeline/infer_purposes.py); inferred purposes are reported separately.")


CQS = {
    "CQ1": ("Which services say they use data to train AI models, and can users opt out?", "Neo4j", cq1),
    "CQ2": ("Can I refuse AI training on my content for service X, and does it differ between the EU and California?",
            "Neo4j + GraphDB", cq2),
    "CQ3": ("Which services share any kind of location data for advertising?", "GraphDB + Neo4j", cq3),
    "CQ4": ("Which personal data does a service collect, including data it doesn't call personal?",
            "GraphDB + Neo4j", cq4),
    "CQ5": ("What rights do I have over service X's use of my data for advertising, in California, the EU and India?",
            "GraphDB + Neo4j", cq5),
    "CQ6": ("How do two services (or one service's regional policies) differ in data, recipients and AI training?",
            "Neo4j", cq6),
    "CQ7": ("Which disclosures required by a law (default GDPR) are missing from a policy?",
            "GraphDB + SHACL", cq7),
    "CQ8": ("Which data types collected in a policy have no stated purpose?", "SHACL (RDF export)", cq8),
    "CQ9": ("My policy meets one law's requirements; what else must I disclose under another?",
            "GraphDB", cq9),
    "CQ10": ("If we use vendor X, who does it share or sell data with, which data, for what purposes?",
             "Neo4j", cq10),
    "CQ11": ("Does vendor X allow AI training on customer data, and can it be turned off?", "Neo4j", cq11),
    "CQ12": ("Which named companies receive data from the most services?", "Neo4j", cq12),
    "CQ13": ("How many services mention AI training, which data, and how many offer an opt-out?",
             "Neo4j", cq13),
    "CQ14": ("Which policies call a data type non-personal or anonymous when the ontology classifies it as personal?",
             "GraphDB + Neo4j", cq14),
    "CQ15": ("Which exact sentence, from which policy and collection date, supports a claim?", "Neo4j", cq15),
    "CQ16": ("For each right, which law and jurisdiction does it come from?", "GraphDB", cq16),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cq", help="run one CQ, e.g. CQ3")
    parser.add_argument("--service", default="uber", help="service id, e.g. uber, meta, zoom (CQ4, CQ6, CQ10, CQ11, CQ15)")
    parser.add_argument("--other", default="tiktok", help="second service for CQ6")
    parser.add_argument("--by-region", action="store_true", help="CQ6: compare one service's regional policies")
    parser.add_argument("--text", default="large language models", help="claim wording to look up for CQ15")
    parser.add_argument("--law", default="GDPR", help="CQ7: law to check a policy against (GDPR, CCPA, DPDP)")
    parser.add_argument("--from-law", default="CCPA", help="CQ9: the law the policy already meets")
    parser.add_argument("--to-law", default="DPDP", help="CQ9: the law to launch under")
    parser.add_argument("--explain", action="store_true", help="print the queries used")
    args = parser.parse_args()

    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(ROOT / ".env")
    auth = (os.getenv("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"])

    selected = [args.cq.upper()] if args.cq else list(CQS)
    with GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"), auth=auth) as db:
        for cq_id in selected:
            if cq_id not in CQS:
                print(f"Unknown CQ: {cq_id}. Available: {', '.join(CQS)}")
                continue
            question, stores, fn = CQS[cq_id]
            print("\n" + "=" * 78)
            print(f"{cq_id}: {question}")
            print(f"Answered from: {stores}")
            print("=" * 78)
            fn(db, args)


if __name__ == "__main__":
    main()
