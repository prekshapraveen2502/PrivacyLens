"""
PrivacyLens web app.

    pip install streamlit
    streamlit run app.py

Pages
  Ask                   plain-English questions to the agent; every quote is checked against the graph
  Competency questions  run any of the 16 CQs (same code as eval/run_cqs.py)
  Compare services      what two policies say on the questions people ask most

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

AVATARS = {"user": ":material/person:", "assistant": ":material/policy:"}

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
INK, MUTED, PAPER, LINE, ACCENT, ACCENT_DARK, ACCENT_SOFT, MARK = (
    "#1B1F3B", "#5A5F73", "#FAFAFC", "#E4E5EE", "#4F46E5", "#3730A3", "#EEF0FF", "#FFE58A")
# Sidebar look: "navy" (dark panel) or "tint" (soft indigo panel). Change this one word to switch.
SIDEBAR = "navy"
if SIDEBAR == "navy":
    SIDEBAR_CSS = """
section[data-testid="stSidebar"] { background: #171A33; border-right: none; }
section[data-testid="stSidebar"] * { color: #C4C8E4; }
[data-testid="stSidebarNavLink"] { background: transparent !important; border-radius: 8px; }
[data-testid="stSidebarNavLink"]:hover { background: rgba(255, 255, 255, 0.07) !important; }
[data-testid="stSidebarNavLink"][aria-current="page"] { background: rgba(129, 140, 248, 0.22) !important; }
[data-testid="stSidebarNavLink"][aria-current="page"] * { color: #FFFFFF; }
"""
else:
    SIDEBAR_CSS = """
section[data-testid="stSidebar"] { background: #EEF0FB; border-right: 1px solid #E0E3F5; }
[data-testid="stSidebarNavLink"][aria-current="page"] { background: #FFFFFF !important; }
[data-testid="stSidebarNavLink"][aria-current="page"] * { color: #3730A3; }
"""

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&display=swap');
.stApp, .stMarkdown p, .stMarkdown li, label, input, textarea, .stButton button p {{
  font-family: 'IBM Plex Sans', system-ui, sans-serif; color: {INK};
}}
.stApp {{ background: {PAPER}; }}
h1, h2, h3 {{ font-family: 'IBM Plex Sans', sans-serif; font-weight: 600; letter-spacing: -0.01em; color: {INK}; }}
.pl-header {{ padding: 0.25rem 0 1.25rem; border-bottom: 1px solid {LINE}; margin-bottom: 1.5rem; }}
.pl-brand {{ font-size: 1.35rem; font-weight: 700; letter-spacing: -0.01em; color: {ACCENT}; }}
.pl-title {{ font-size: 2rem; font-weight: 600; letter-spacing: -0.015em; line-height: 1.2;
            margin: 0.2rem 0 0.45rem; color: {INK}; }}
.pl-sub {{ color: {MUTED}; font-size: 1.02rem; line-height: 1.55; max-width: 46rem; margin: 0; }}
.pl-meta {{ color: #8A909C; font-size: 0.85rem; margin-top: 0.7rem; }}
.pl-quote {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 1.05rem; line-height: 1.6;
  max-width: 46rem; margin: 0.2rem 0 0.15rem; }}
.pl-quote mark {{ background: linear-gradient(transparent 12%, {MARK} 12%, {MARK} 88%, transparent 88%);
  color: {INK}; padding: 0 0.15em; }}
.pl-source {{ color: {MUTED}; font-size: 0.85rem; margin: 0 0 1rem; }}
.pl-card {{ background: white; border: 1px solid {LINE}; border-radius: 10px; padding: 0.9rem 1.1rem 0.6rem;
            margin-bottom: 0.6rem; }}
.pl-topic {{ font-weight: 600; font-size: 1.02rem; margin: 0 0 0.5rem; }}
.pl-row {{ display: flex; align-items: center; gap: 0.6rem; margin: 0.25rem 0; }}
.pl-svc {{ min-width: 11rem; color: {MUTED}; }}
.pl-badge {{ display: inline-block; padding: 0.12rem 0.6rem; border-radius: 999px; font-size: 0.85rem; font-weight: 600; }}
.pl-yes {{ background: #F8E1DC; color: #9A3B2C; }}
.pl-may {{ background: #FCEFCF; color: #8A6410; }}
.pl-no {{ background: #DCEFE9; color: #1F6B57; }}
.pl-none {{ background: #ECEEF1; color: #5B6575; }}
.pl-missing mark {{ background: none; border-bottom: 2px dashed #B54A3C; }}
.pl-missing + .pl-source {{ color: #B54A3C; }}
.stButton button, .stFormSubmitButton button {{ border-radius: 8px; border: 1px solid {LINE}; color: {INK};
  background: white; box-shadow: 0 1px 2px rgba(27, 31, 59, 0.06); }}
.stButton button:hover {{ background: {ACCENT_SOFT}; color: {ACCENT_DARK}; border-color: {ACCENT}; }}
.stButton button[kind="primary"] {{ background: {ACCENT}; color: white; border-color: {ACCENT}; }}
.stButton button[kind="primary"]:hover {{ background: {ACCENT_DARK}; color: white; border-color: {ACCENT_DARK}; }}
.stButton button[kind="primary"] p {{ color: white; }}
.stButton button:focus-visible {{ outline: 2px solid {ACCENT}; outline-offset: 2px; }}
pre, code {{ font-size: 0.82rem !important; }}
{SIDEBAR_CSS}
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
        out["policies"] = cypher("MATCH (p:Policy) RETURN count(p) AS n")[0]["n"]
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
    """Look a quoted fragment up among the policy sentences in Neo4j. The agent often
    shortens a quote with '...', so each piece on either side of the '...' must appear
    in the same stored sentence. Each piece is matched on its opening words."""
    pieces = []
    for part in re.split(r"\s*(?:\.\.\.|…)\s*", clean(fragment)):
        p = normalise(part).strip(" .,;:'\"")
        if len(p.split()) >= 3:
            pieces.append(p[:70].rsplit(" ", 1)[0] if len(p) > 70 else p)
    if not pieces:
        return None
    rows = cypher("""
        MATCH (p:Policy)-[:HAS_FLOW]->(:Flow)-[:SUPPORTED_BY]->(st:Statement)
        WITH p, st, toLower(replace(replace(replace(replace(replace(st.text,
             '(opens in a new window)', ''), '‘', "'"), '’', "'"), '“', '"'), '”', '"')) AS t
        WHERE all(piece IN $pieces WHERE t CONTAINS piece)
        RETURN DISTINCT st.text AS text, p.id AS policy, p.region AS region,
               p.collectedOn AS collected LIMIT 1""", pieces=pieces)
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
    # Only sentence-length quotes are checked as evidence. A short phrase such as
    # "your contact information" appears in many policies, so matching it would
    # attribute it to whichever policy comes first.
    quotes = [q for q in dict.fromkeys(QUOTE.findall(turn["answer"]))
              if normalise(q) not in normalise(turn["question"]) and len(normalise(q).split()) >= 6]
    if quotes:
        st.markdown("##### Where this comes from")
        for q in quotes:
            render_quote(q)


# ---------------------------------------------------------------- page header
def page_header(title, subtitle, meta=None):
    meta_html = f'<div class="pl-meta">{meta}</div>' if meta else ""
    st.markdown(f'<div class="pl-header"><div class="pl-brand">PrivacyLens</div>'
                f'<div class="pl-title">{title}</div><p class="pl-sub">{subtitle}</p>{meta_html}</div>',
                unsafe_allow_html=True)


def graph_summary():
    """One line of counts for the Ask page header, read live from the graph."""
    s = status()
    parts = []
    if "services" in s:
        parts.append(f"{s['services']} services")
    if "policies" in s:
        parts.append(f"{s['policies']} policy documents")
    if "flows" in s:
        parts.append(f"{s['flows']:,} data practices")
    if "concepts" in s:
        parts.append(f"{s['concepts']} concepts in the ontology")
    return " · ".join(parts) or None


def connection_warnings():
    s = status()
    if "neo4j_error" in s:
        st.error("Can't reach the Neo4j graph. If it's hosted, check that the AuraDB instance is running; "
                 "locally, start the privacylens instance in Neo4j Desktop.")
    if "graphdb_error" in s:
        st.error("Can't query the ontology. Check the PRIVACYLENS_SPARQL setting, "
                 "or that GraphDB is running at http://localhost:7200.")


# ---------------------------------------------------------------- pages
EXAMPLES = [  # (button label, question sent to the agent)
    ("Does TikTok collect my phone contacts?",
     "Does TikTok collect my phone contacts?"),
    ("Who shares my data with advertisers?",
     "Which companies share my data with advertisers?"),
    ("Who shares location for advertising?",
     "Which services share any kind of location data for advertising?"),
    ("Can I stop OpenAI training on my data?",
     "Can I stop OpenAI from using my content to train its models?"),
]


def example_buttons(history):
    """Example questions in a 2 x 2 grid, so labels never get cut off.
    Questions already asked are hidden, so the next demo question is always one click away."""
    asked = {t["question"] for t in history}
    remaining = [ex for ex in EXAMPLES if ex[1] not in asked]
    if not remaining:
        return
    st.caption("Try one of these" if not history else "Try another")
    for i in range(0, len(remaining), 2):
        cols = st.columns(2)
        for col, (label, question) in zip(cols, remaining[i:i + 2]):
            if col.button(label, use_container_width=True, key=f"ex_{question}"):
                st.session_state["pending"] = question
                st.rerun()


def page_ask():
    page_header("Ask about a privacy policy",
                "What privacy policies say, and what it means under GDPR, the CCPA and India's DPDP Act. "
                "Ask in your own words: every quoted sentence is checked against the policy it came from.",
                meta=graph_summary())
    code = os.getenv("APP_ACCESS_CODE")
    if code and not st.session_state.get("unlocked"):
        st.info("The Ask page uses a paid AI model, so it needs an access code. "
                "The Compare services and Competency questions pages are open to everyone.")
        entered = st.text_input("Access code", type="password")
        if entered:
            if entered == code:
                st.session_state["unlocked"] = True
                st.rerun()
            else:
                st.error("That code isn't right.")
        return
    history = st.session_state.setdefault("history", [])
    question = st.chat_input("Ask about a service's data practices") or st.session_state.pop("pending", None)

    for turn in history:
        with st.chat_message("user", avatar=AVATARS["user"]):
            st.markdown(turn["question"])
        with st.chat_message("assistant", avatar=AVATARS["assistant"]):
            show_answer(turn)

    # Two fixed slots after the history: one for a new turn, one for the example
    # buttons. Writing the empty `tail` slot before the agent runs clears the old
    # buttons straight away, so they don't sit faded under the spinner.
    new_turn = st.container()
    tail = st.empty()

    if question:
        with new_turn:
            with st.chat_message("user", avatar=AVATARS["user"]):
                st.markdown(question)
            with st.chat_message("assistant", avatar=AVATARS["assistant"]):
                with st.spinner("Searching the policies"):
                    try:
                        answer, calls = agent_module().ask(question, trace=False)
                    except Exception as e:
                        st.error(f"The agent could not answer: {e}. Check that Neo4j, GraphDB and the API key are set up.")
                        return
                turn = {"question": question, "answer": answer, "calls": calls}
                show_answer(turn)
        history.append(turn)

    with tail.container():
        example_buttons(history)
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
    page_header("Competency questions",
                "The 16 questions PrivacyLens was built to answer. Each one runs live queries "
                "against the Neo4j graph, the RDF ontology or the SHACL validator.")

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


# Each topic: (question, find_flows filters, how to read the rows)
TOPICS = [
    ("Uses your data to train AI", dict(purpose_ids=["PL-012"]), "practice"),
    ("Lets you opt out of AI training", dict(purpose_ids=["PL-012"]), "opt_out"),
    ("Sells your data", dict(action_ids=["PL-016"]), "practice"),
    ("Shares your data with advertisers", dict(action_ids=["PL-015", "PL-016"], recipient_ids=["PL-018"]), "practice"),
    ("Shares your location", dict(action_ids=["PL-015", "PL-016"], data_ids=["PL-002"]), "practice"),
    ("Collects your precise location", dict(action_ids=["PL-014"], data_ids=["PL-003"]), "practice"),
]
VERDICT = {"does": ("Yes", "pl-yes"), "may": ("May", "pl-may"), "does_not": ("Says no", "pl-no"),
           "opt_yes": ("Yes, stated", "pl-no"), "none": ("Not stated", "pl-none")}


@st.cache_data(ttl=600, show_spinner=False)
def topic_rows(service_id, filters):
    agent_module()
    import tools
    rows = tools.find_flows(service_id=service_id, limit=50, **{k: list(v) for k, v in filters})
    return [r for r in rows if "direction_note" not in r]


def verdict(rows, kind):
    if kind == "opt_out":
        hits = [r for r in rows if r.get("opt_out") == "yes"]
        return ("opt_yes", hits) if hits else ("none", [])
    for level in ("does", "may", "does_not"):
        hits = [r for r in rows if r.get("certainty") == level]
        if hits:
            return level, hits
    return "none", []


def scorecard(a, b):
    names = {r["id"]: r["name"] for r in services()}
    for question, filters, kind in TOPICS:
        results = {svc: verdict(topic_rows(svc, tuple(sorted((k, tuple(v)) for k, v in filters.items()))), kind)
                   for svc in (a, b)}
        badges = "".join(
            f'<div class="pl-row"><span class="pl-svc">{names.get(svc, svc)}</span>'
            f'<span class="pl-badge {VERDICT[level][1]}">{VERDICT[level][0]}</span></div>'
            for svc, (level, _) in results.items())
        st.markdown(f'<div class="pl-card"><p class="pl-topic">{question}</p>{badges}</div>',
                    unsafe_allow_html=True)
        if any(hits for _, hits in results.values()):
            with st.expander(f"Why: {question.lower()}"):
                for svc, (level, hits) in results.items():
                    st.markdown(f"**{names.get(svc, svc)}**")
                    if not hits:
                        st.caption("The policy text in the graph doesn't address this.")
                    for r in hits[:2]:
                        st.markdown(f'<p class="pl-quote"><mark>{clean(r["sentence"])}</mark></p>'
                                    f'<p class="pl-source">{r["document"]} ({r.get("region", "")})</p>',
                                    unsafe_allow_html=True)
    st.caption("Yes = the policy states it · May = the policy says it may happen · "
               "Says no = the policy denies it · Not stated = nothing in the graph on this. "
               "Extracted automatically; read the sentences before relying on a verdict.")


def page_compare():
    page_header("Compare two services",
                "What two policies say on six questions people ask most. "
                "Open “Why” on any row to read the policy sentences behind it.")
    c1, c2 = st.columns(2)
    with c1:
        a = service_picker("Service", "cmp_a", default="meta")
    with c2:
        b = service_picker("Compare with", "cmp_b", default="tiktok")
    if st.button("Compare", type="primary"):
        st.session_state["cmp"] = (a, b)
    if st.session_state.get("cmp"):
        a, b = st.session_state["cmp"]
        with st.spinner("Reading both policies"):
            scorecard(a, b)



# ---------------------------------------------------------------- layout
PAGES = [  # (title, page function, icon, url path)
    ("Ask", page_ask, ":material/forum:", "ask"),
    ("Compare services", page_compare, ":material/compare_arrows:", "compare"),
    ("Competency questions", page_cqs, ":material/fact_check:", "questions"),
]

connection_warnings()

if hasattr(st, "navigation"):  # Streamlit 1.36+: real navigation links in the sidebar
    nav = st.navigation([
        st.Page(fn, title=title, icon=icon, default=True) if n == 0
        else st.Page(fn, title=title, icon=icon, url_path=path)
        for n, (title, fn, icon, path) in enumerate(PAGES)
    ])
    nav.run()
else:  # older Streamlit: fall back to the sidebar radio
    with st.sidebar:
        choice = st.radio("Go to", [p[0] for p in PAGES], label_visibility="collapsed")
    dict((title, fn) for title, fn, _, _ in PAGES)[choice]()
