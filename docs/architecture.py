"""Draw the PrivacyLens architecture diagram.

Writes docs/architecture.png. Run from the repo root:

    pip install diagrams          # also needs Graphviz: brew install graphviz
    python docs/architecture.py
"""

from pathlib import Path

from diagrams import Cluster, Diagram, Edge
from diagrams.generic.storage import Storage
from diagrams.onprem.client import Client, Users
from diagrams.onprem.database import Neo4J
from diagrams.programming.flowchart import Document, MultipleDocuments
from diagrams.programming.language import Python

OUT = str(Path(__file__).resolve().parent / "architecture")

# "spline" draws curved edges with labels next to them; the library default ("ortho")
# draws right-angled lines and leaves edge labels floating far from their edges.
GRAPH = {"fontsize": "20", "fontname": "Helvetica", "pad": "0.6", "nodesep": "0.6", "ranksep": "0.9", "splines": "spline"}
NODE = {"fontsize": "11", "fontname": "Helvetica"}
EDGE = {"fontsize": "10", "fontname": "Helvetica", "color": "#5A5F73"}


def style(color):
    """Background and border for one phase."""
    return {"bgcolor": color, "fontsize": "13", "fontname": "Helvetica", "labeljust": "l", "pencolor": "#C9CCE6"}


with Diagram("PrivacyLens: Hybrid Knowledge Graph and Agentic Architecture", filename=OUT, outformat="png",
             show=False, direction="LR", graph_attr=GRAPH, node_attr=NODE, edge_attr=EDGE):

    with Cluster("1 · Corpus collection", graph_attr=style("#F4F4F6")):
        manifest = Document("manifest.csv\n(URL, region,\ncollection date)")
        collect = Python("collect_policies.py")
        texts = MultipleDocuments("Policy texts\n13 documents,\n8 services")
        manifest >> collect >> texts

    with Cluster("2 · Vocabulary and ontology", graph_attr=style("#EAF2DF")):
        dpv = Document("W3C DPV\nvocabulary")
        laws = Document("Law texts\n(GDPR, CCPA, DPDP)")
        vocab = Document("Controlled vocabulary\n94 concepts")
        build = Python("build_ontology.py")
        ttl = Document("privacylens.ttl\nSKOS + OWL ontology\n(viewable in Protégé)")
        [dpv, laws] >> vocab
        vocab >> build >> ttl

    with Cluster("3 · Construction pipeline", graph_attr=style("#EEEEFB")):
        extract = Python("extract_flows.py\nLLM fills a fixed schema")
        quote = Python("Quote check\n(reject sentences\nnot in the policy)")
        certainty = Python("postprocess_flows.py\ncertainty rules\n(does · may · does not)")
        load = Python("load_neo4j.py")
        extract >> quote >> certainty >> load

    with Cluster("4 · Hybrid knowledge graph", graph_attr=style("#E3F3EE")):
        neo4j = Neo4J("Neo4j\nwhat policies say\n(flows + source sentences)")
        onto = Storage("GraphDB locally · rdflib hosted\nwhat terms mean\n(hierarchy, laws, rights)")
        infer = Python("infer_purposes.py\npurposes across sections")

    with Cluster("5 · Validation", graph_attr=style("#F4F4F6")):
        export = Python("export_rdf.py\nflows -> flows.ttl")
        shacl = Python("validate_shacl.py\n(pyshacl)")
        export >> shacl

    with Cluster("6 · Answering", graph_attr=style("#FAEEDD")):
        agent = Python("Agent\nLLM + 8 tools")
        cqs = Python("run_cqs.py\n16 competency questions\n(no LLM)")
        app = Client("Streamlit app\nAsk · Compare services ·\nCompetency questions\n(quotes verified in Neo4j)")

    with Cluster("Evaluation", graph_attr=style("#F4F4F6")):
        evaluate = Python("eval_agent.py · compute_metrics.py\n(dev + held-out questions,\nprecision sample)")

    users = Users("Consumers · Developers\nBusinesses · Researchers")

    # Building the graph
    texts >> extract
    vocab >> Edge(label="allowed concept IDs", style="dashed") >> extract
    ttl >> Edge(label="load") >> onto
    load >> Edge(label="flows + sentences") >> neo4j
    infer >> Edge(label="inferred purposes") >> neo4j
    neo4j - Edge(label="shared concept IRIs", style="dashed", color="#4F46E5") - onto

    # Validation: flows exported from Neo4j, checked against the SHACL shapes
    neo4j >> export

    # Answering. "<<" keeps the arrow pointing at the store being queried
    # while laying the answering layer out to the right of the graph.
    neo4j << Edge(label="Cypher") << agent
    onto << Edge(label="SPARQL") << agent
    neo4j << cqs
    onto << cqs
    agent << app
    cqs << app
    app << Edge(label="question") << users
    agent << Edge(label="tests", style="dashed") << evaluate
