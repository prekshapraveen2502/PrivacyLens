"""
PrivacyLens web app.

    pip install streamlit
    streamlit run app.py

Pages
  Ask                   plain-English questions to the agent; every quote is checked against the graph
  Competency questions  run any of the 16 CQs (same code as eval/run_cqs.py)
  Compare and check     compare two services; validate the whole graph with SHACL

Needs Neo4j and GraphDB running, and OPENAI_API_KEY in .env (for Ask).
"""
import contextlib
import importlib.util
import io
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import streamlit as st

ROOT = Path(__file__).resolve().parent
for sub in ("agent", "eval", "pipeline"):
    sys.path.insert(0, str(ROOT / sub))

st.set_page_config(page_title="PrivacyLens", page_icon="🔍", layout="wide")

# On Streamlit Cloud, settings come from the app's secrets; locally they come from .env.
SETTINGS = ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD", "OPENAI_API_KEY", "OPENAI_AGENT_MODEL",
            "PRIVACYLENS_SPARQL", "APP_ACCESS_CODE", "GRAPHDB_URL", "GRAPHDB_REPO")
try:
    for key in SETTINGS:
        if key in st.secrets:
            os.environ.setdefault(key, str(st.secrets[key]))
except Exception:
    pass  # no secrets file: running locally with .env

# ---------------------------------------------------------------- look and feel
INK, MUTED, PAPER, LINE, TEAL, MARK = "#1E2A3B", "#5B6575", "#FBFBF9", "#E3E5E8", "#2F6F6A", "#FFE58A"
st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&display=swap');
.stApp, .stMarkdown p, .stMarkdown li, label, input, textarea, .stButton button p {{
  font-family: 'IBM Plex Sans', system-ui, sans-serif; color: {INK};
}}
.stApp {{ background: {PAPER}; }}
h1, h2, h3 {{ font-family: 'IBM Plex Sans', sans-serif; font-weight: 600; letter-spacing: -0.01em; color: {INK}; }}
.pl-lede {{ color: {MUTED}; font-size: 1.02rem; max-width: 46rem; margin: -0.4rem 0 1.4rem; }}
.pl-quote {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 1.05rem; line-height: 1.6;
  max-width: 46rem; margin: 0.2rem 0 0.15rem; }}
.pl-quote mark {{ background: linear-gradient(transparent 12%, {MARK} 12%, {MARK} 88%, transparent 88%);
  color: {INK}; padding: 0 0.15em; }}
.pl-source {{ color: {MUTED}; font-size: 0.85rem; margin: 0 0 1rem; }}
.pl-missing mark {{ background: none; border-bottom: 2px dashed #B54A3C; }}
.pl-missing + .pl-source {{ color: #B54A3C; }}
.stButton button, .stFormSubmitButton button {{ border-radius: 6px; border: 1px solid {TEAL}; color: {TEAL}; background: white; }}
.stButton button:hover {{ background: {TEAL}; color: white; border-color: {TEAL}; }}
.stButton button:focus-visible {{ outline: 2px solid {TEAL}; outline-offset: 2px; }}
pre, code {{ font-size: 0.82rem !important; }}
section[data-testid="stSidebar"] {{ background: white; border-right: 1px solid {LINE}; }}
[data-testid="stHeaderActionElements"] {{ display: none; }}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- connections
@st.cache_resource
def neo4j_driver():
    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(ROOT / ".env")
    auth = (os.getenv("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"])
    return GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"), auth=auth)


@st.cache_resource
def agent_module():
    spec = importlib.util.spec_from_file_location("privacylens_agent", ROOT / "agent" / "agent.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@st.cache_resource
def cq_module():
    import run_cqs
    return run_cqs


def cypher(query, **params):
    return [r.data() for r in neo4j_driver().execute_query(query, **params)[0]]


@st.cache_resource(show_spinner="Exporting the graph to RDF for SHACL")
def ensure_rdf_export():
    """Write data/rdf/flows.ttl from Neo4j once per app start (SHACL, CQ7 and CQ8 need it)."""
    import export_rdf
    with contextlib.redirect_stdout(io.StringIO()):
        export_rdf.main()
    return True


@st.cache_data(ttl=60)
def status():
    out = {}
    try:
        out["flows"] = cypher("MATCH (f:Flow) RETURN count(f) AS n")[0]["n"]
        out["services"] = cypher("MATCH (s:Service) RETURN count(s) AS n")[0]["n"]
    except Exception as e:
        out["neo4j_error"] = str(e)
    try:
        rows = cq_module().sparql("SELECT (COUNT(?c) AS ?n) WHERE { ?c a skos:Concept }")
        out["concepts"] = int(rows[0]["n"])
    except Exception as e:
        out["graphdb_error"] = str(e)
    return out


@st.cache_data(ttl=300)
def services():
    return cypher("MATCH (s:Service) RETURN s.id AS id, s.name AS name ORDER BY s.name")


# ---------------------------------------------------------------- quotes and grounding
QUOTE = re.compile(r"[“\"]([^”\"]{25,})[”\"]")


def clean(text):
    return (text or "").replace("(opens in a new window)", "").replace("**", "")


def normalise(text):
    text = clean(text).lower()
    for a, b in (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'), ("…", " "), ("...", " ")):
        text = text.replace(a, b)
    return " ".join(text.split())


def find_sentence(fragment):
    """Look a quoted fragment up among the policy sentences in Neo4j. Matches on the
    opening words, since the agent often shortens a quote with '...'."""
    frag = normalise(fragment).strip(" .'\"")
    head = frag[:70].rsplit(" ", 1)[0] if len(frag) > 70 else frag
    rows = cypher("""
        MATCH (p:Policy)-[:HAS_FLOW]->(:Flow)-[:SUPPORTED_BY]->(st:Statement)
        WITH p, st, toLower(replace(replace(replace(replace(replace(st.text,
             '(opens in a new window)', ''), '‘', "'"), '’', "'"), '“', '"'), '”', '"')) AS t
        WHERE t CONTAINS $head
        RETURN DISTINCT st.text AS text, p.id AS policy, p.region AS region,
               p.collectedOn AS collected LIMIT 1""", head=head)
    return rows[0] if rows else None


def render_quote(fragment):
    hit = find_sentence(fragment)
    if hit:
        st.markdown(f'<p class="pl-quote"><mark>{clean(fragment)}</mark></p>'
                    f'<p class="pl-source">Found in {hit["policy"]} ({hit["region"]}), '
                    f'collected {hit["collected"] or "date not recorded"}</p>', unsafe_allow_html=True)
    else:
        st.markdown(f'<p class="pl-quote pl-missing"><mark>{clean(fragment)}</mark></p>'
                    f'<p class="pl-source">Couldn\'t match this to a stored policy sentence. '
                    f'The agent may have reworded it.</p>',
                    unsafe_allow_html=True)


def show_answer(turn):
    st.markdown(clean(turn["answer"]))
    quotes = [q for q in dict.fromkeys(QUOTE.findall(turn["answer"]))
              if normalise(q) not in normalise(turn["question"])]
    if quotes:
        st.markdown("##### Where this comes from")
        for q in quotes:
            render_quote(q)


# ---------------------------------------------------------------- pages
def page_ask():
    st.title("Ask about a privacy policy")
    st.markdown('<p class="pl-lede">Ask in your own words. Every answer is built from policy text in the graph, '
                'and each quoted sentence is checked against the policy it came from.</p>',
                unsafe_allow_html=True)
    code = os.getenv("APP_ACCESS_CODE")
    if code and not st.session_state.get("unlocked"):
        st.info("The Ask page uses a paid AI model, so it needs an access code. "
                "The Competency questions and Compare and check pages are open to everyone.")
        entered = st.text_input("Access code", type="password")
        if entered:
            if entered == code:
                st.session_state["unlocked"] = True
                st.rerun()
            else:
                st.error("That code isn't right.")
        return
    history = st.session_state.setdefault("history", [])

    examples = ["Does Uber sell my personal information to train large language models?",
                "Which services share any kind of location data for advertising?",
                "Can I stop OpenAI from using my content to train its models?"]
    if not history:
        st.markdown("Try one of these:")
        cols = st.columns(len(examples))
        for col, ex in zip(cols, examples):
            if col.button(ex, use_container_width=True):
                st.session_state["pending"] = ex
                st.rerun()

    for turn in history:
        with st.chat_message("user"):
            st.markdown(turn["question"])
        with st.chat_message("assistant"):
            show_answer(turn)

    question = st.chat_input("Ask about a service's data practices") or st.session_state.pop("pending", None)
    if question:
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Searching the policies"):
                try:
                    answer, calls = agent_module().ask(question, trace=False)
                except Exception as e:
                    st.error(f"The agent could not answer: {e}. Check that Neo4j, GraphDB and the API key are set up.")
                    return
            turn = {"question": question, "answer": answer, "calls": calls}
            show_answer(turn)
        history.append(turn)

    if history and st.button("Clear conversation"):
        st.session_state["history"] = []
        st.rerun()


# Which inputs each CQ uses
NEEDS = {
    "service": {"CQ2", "CQ4", "CQ5", "CQ6", "CQ7", "CQ8", "CQ10", "CQ11", "CQ15"},
    "other": {"CQ6"}, "law": {"CQ7"}, "laws": {"CQ9"}, "text": {"CQ15"},
}
LAWS = ["GDPR", "CCPA", "DPDP"]


def run_cq(cq_id, args):
    """Run a CQ from run_cqs.py, keeping its printed text and its tables in order."""
    rc = cq_module()
    question, stores, fn = rc.CQS[cq_id]
    segments, buf = [], io.StringIO()

    def flush():
        text = buf.getvalue()
        if text.strip():
            segments.append(("text", text))
        buf.seek(0)
        buf.truncate()

    def table(rows, columns):
        flush()
        segments.append(("table", [{c: r.get(c, "") for c in columns} for r in rows]))

    rc.SHOW_HOOK = table
    try:
        with contextlib.redirect_stdout(buf):
            fn(neo4j_driver(), args)
    finally:
        rc.SHOW_HOOK = None
    flush()
    return segments


def render(segments):
    import pandas as pd
    for kind, content in segments:
        if kind == "table":
            st.dataframe(pd.DataFrame(content), use_container_width=True, hide_index=True)
        elif any(k in content for k in ("MATCH ", "SELECT ", "Cypher", "SPARQL")):
            st.code(content.strip("\n"), language=None)
        else:
            for line in content.strip("\n").splitlines():
                line = line.strip()
                if line.startswith("- \"") or line.startswith('"'):
                    st.markdown(f'<p class="pl-quote"><mark>{line.lstrip("- ").strip(chr(34))}</mark></p>',
                                unsafe_allow_html=True)
                elif line:
                    st.markdown(line)


def service_picker(label, key, default="uber"):
    svcs = services()
    ids = [s["id"] for s in svcs]
    names = {s["id"]: s["name"] for s in svcs}
    return st.selectbox(label, ids, index=ids.index(default) if default in ids else 0,
                        format_func=lambda i: names[i], key=key)


def page_cqs():
    rc = cq_module()
    st.title("Competency questions")
    st.markdown('<p class="pl-lede">The 16 questions PrivacyLens was built to answer. Each runs real queries '
                'against Neo4j, GraphDB or the SHACL validator.</p>', unsafe_allow_html=True)

    order = sorted(rc.CQS, key=lambda k: int(k[2:]))
    cq_id = st.selectbox("Question", order, format_func=lambda k: f"{k}: {rc.CQS[k][0]}")
    st.caption(f"Answered from {rc.CQS[cq_id][1]}")

    args = SimpleNamespace(service="uber", other="tiktok", by_region=False, text="large language models",
                           law="GDPR", from_law="CCPA", to_law="DPDP", explain=False)
    cols = st.columns(3)
    if cq_id in NEEDS["service"]:
        with cols[0]:
            args.service = service_picker("Service", "cq_service")
    if cq_id in NEEDS["other"]:
        with cols[1]:
            args.by_region = st.toggle("Compare its regional policies instead", value=False)
            if not args.by_region:
                args.other = service_picker("Compare with", "cq_other", default="tiktok")
    if cq_id in NEEDS["law"]:
        with cols[1]:
            args.law = st.selectbox("Law", LAWS)
    if cq_id in NEEDS["laws"]:
        with cols[0]:
            args.from_law = st.selectbox("Policy already meets", LAWS, index=1)
        with cols[1]:
            args.to_law = st.selectbox("Launching under", LAWS, index=2)
    if cq_id in NEEDS["text"]:
        with cols[1]:
            args.text = st.text_input("Words from the claim", value=args.text)
    args.explain = st.checkbox("Show the queries used")

    if st.button(f"Run {cq_id}", type="primary"):
        if cq_id in ("CQ7", "CQ8"):
            ensure_rdf_export()
        with st.spinner(f"Running {cq_id}"):
            try:
                render(run_cq(cq_id, args))
            except Exception as e:
                st.error(f"{cq_id} could not run: {e}")


def page_compare():
    st.title("Compare and check")
    st.markdown('<p class="pl-lede">Put two services side by side, or check the whole graph against '
                'the SHACL rules.</p>', unsafe_allow_html=True)

    st.subheader("Compare two services")
    c1, c2 = st.columns(2)
    with c1:
        a = service_picker("Service", "cmp_a", default="meta")
    with c2:
        b = service_picker("Compare with", "cmp_b", default="tiktok")
    if st.button("Compare"):
        args = SimpleNamespace(service=a, other=b, by_region=False, explain=False)
        render(run_cq("CQ6", args))

    st.subheader("Check the graph")
    st.markdown("SHACL checks every flow, policy and concept against the rules in `ontology/shapes.ttl`: "
                "structural violations, and gaps such as data shared without a stated recipient.")
    if st.button("Run SHACL validation"):
        import pandas as pd
        from validate_shacl import describe, validate
        ensure_rdf_export()
        with st.spinner("Checking 1,000+ flows"):
            try:
                _, results, data = validate()
            except SystemExit as e:
                st.error(str(e))
                return
        rows = [{**r, **describe(data, r["focus"])} for r in results]
        violations = [r for r in rows if r["severity"] == "Violation"]
        warnings = [r for r in rows if r["severity"] == "Warning"]
        m1, m2, m3 = st.columns(3)
        m1.metric("Schema", "Conforms" if not violations else f"{len(violations)} violations")
        m2.metric("Collected, no purpose anywhere",
                  sum(1 for r in warnings if r["message"].startswith("Data is collected")))
        m3.metric("Shared, no recipient stated",
                  sum(1 for r in warnings if r["message"].startswith("Data is shared")))
        if warnings:
            df = pd.DataFrame(warnings)[["service", "policy", "message", "data_types", "sentence"]]
            st.bar_chart(df["service"].value_counts())
            pick = st.selectbox("Show warnings for", ["All services"] + sorted(df["service"].unique()))
            st.dataframe(df if pick == "All services" else df[df["service"] == pick],
                         use_container_width=True, hide_index=True)
        for r in violations:
            st.error(f"{r['message']} ({r['policy']} {r['data_types']})")


# ---------------------------------------------------------------- layout
with st.sidebar:
    st.markdown("## PrivacyLens")
    st.caption("What privacy policies say, and what it means under GDPR, the CCPA and India's DPDP Act.")
    page = st.radio("Go to", ["Ask", "Competency questions", "Compare and check"], label_visibility="collapsed")
    s = status()
    st.divider()
    if "neo4j_error" in s:
        st.error("Neo4j isn't reachable. Start the privacylens instance in Neo4j Desktop.")
    else:
        st.caption(f"{s['flows']:,} data practices from {s['services']} services")
    if "graphdb_error" in s:
        st.error("GraphDB isn't reachable. Start GraphDB and check http://localhost:7200.")
    else:
        st.caption(f"{s['concepts']} vocabulary concepts in the ontology")

{"Ask": page_ask, "Competency questions": page_cqs, "Compare and check": page_compare}[page]()
