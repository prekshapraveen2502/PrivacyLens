"""
PrivacyLens: validate the graph with SHACL.

Data   ontology/privacylens.ttl (vocabulary + schema) + data/rdf/flows.ttl (from export_rdf.py)
Shapes ontology/shapes.ttl
Writes eval/results/shacl_report.ttl (the full SHACL report)

Usage:
    python pipeline/export_rdf.py          # first, whenever Neo4j changes
    python pipeline/validate_shacl.py
    python pipeline/validate_shacl.py --service uber --examples 5
"""
import argparse
from collections import Counter
from pathlib import Path

from rdflib import Graph, Namespace
from rdflib.namespace import RDF, RDFS, SKOS

ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY = ROOT / "ontology" / "privacylens.ttl"
SHAPES = ROOT / "ontology" / "shapes.ttl"
FLOWS = ROOT / "data" / "rdf" / "flows.ttl"
REPORT = ROOT / "eval" / "results" / "shacl_report.ttl"

PL = Namespace("https://privacylens.example.org/ontology#")
SH = Namespace("http://www.w3.org/ns/shacl#")


def short(node):
    if node is None:
        return ""
    s = str(node)
    return s.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def load_data():
    if not FLOWS.exists():
        raise SystemExit(f"{FLOWS.relative_to(ROOT)} not found: run  python pipeline/export_rdf.py  first.")
    g = Graph()
    g.parse(ONTOLOGY, format="turtle")
    g.parse(FLOWS, format="turtle")
    return g


def validate(data=None):
    """Run SHACL. Returns (conforms, results, data graph); each result is a dict."""
    from pyshacl import validate as shacl_validate
    data = data if data is not None else load_data()
    shapes = Graph().parse(SHAPES, format="turtle")
    conforms, report, text = shacl_validate(data, shacl_graph=shapes, inference="none",
                                            allow_warnings=True)
    if not hasattr(report, "serialize"):
        raise SystemExit(f"SHACL could not run: {text}")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    report.serialize(REPORT, format="turtle")
    results = []
    for r in report.subjects(RDF.type, SH.ValidationResult):
        results.append({
            "focus": report.value(r, SH.focusNode),
            "severity": short(report.value(r, SH.resultSeverity)),
            "message": str(report.value(r, SH.resultMessage) or short(report.value(r, SH.sourceShape))),
            "path": short(report.value(r, SH.resultPath)),
        })
    return conforms, results, data


def describe(data, focus):
    """Service, policy, data types and sentence for a flow (or the node's label otherwise)."""
    policy = next(data.subjects(PL.hasFlow, focus), None)
    if policy is None:
        label = data.value(focus, SKOS.prefLabel) or data.value(focus, RDFS.label) or short(focus)
        return {"service": "-", "policy": "-", "data_types": str(label), "sentence": ""}
    service = data.value(policy, PL.ofService)
    statement = data.value(focus, PL.supportedBy)
    return {
        "service": str(data.value(service, RDFS.label) or short(service)),
        "policy": str(data.value(policy, RDFS.label) or short(policy)),
        "data_types": ", ".join(sorted(str(data.value(d, SKOS.prefLabel) or short(d))
                                       for d in data.objects(focus, PL.concernsData))),
        "sentence": str(data.value(statement, PL.text) or "") if statement else "",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--service", help="only show results for this service name or id (e.g. uber)")
    ap.add_argument("--examples", type=int, default=3, help="examples to show per message")
    args = ap.parse_args()

    conforms, results, data = validate()
    rows = [{**r, **describe(data, r["focus"])} for r in results]
    if args.service:
        key = args.service.lower()
        rows = [r for r in rows if key in r["service"].lower() or key in r["policy"].lower()]

    flows = len(set(data.subjects(RDF.type, PL.Flow)))
    print(f"SHACL: {flows} flows checked; schema conforms: {'yes' if not any(r['severity'] == 'Violation' for r in results) else 'no'}")
    print(f"Report: {REPORT.relative_to(ROOT)}\n")
    by_msg = Counter((r["severity"], r["message"]) for r in rows)
    if not by_msg:
        print("No violations or warnings.")
    for (severity, message), n in sorted(by_msg.items()):
        print(f"[{severity}] {message}  ({n})")
        for r in [x for x in rows if x["message"] == message][:args.examples]:
            print(f"    {r['service']} | {r['policy']} | {r['data_types']}")
            if r["sentence"]:
                print(f"      \"{r['sentence'][:180]}\"")
        print()
    flows_flagged = Counter(r["service"] for r in rows if r["severity"] == "Warning")
    if flows_flagged:
        print("Warnings by service: " + ", ".join(f"{s} {n}" for s, n in flows_flagged.most_common()))


if __name__ == "__main__":
    main()
