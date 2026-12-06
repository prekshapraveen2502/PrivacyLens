# PrivacyLens

A knowledge graph and question-answering agent for understanding what online services say they do with personal data, including AI training, and what that means under GDPR, the CCPA and India's DPDP Act.

**Live app:** [privacylens-damg6310.streamlit.app](https://privacylens-damg6310.streamlit.app)

Built for DAMG 6300: Knowledge Graphs with GenAI/DBs (Northeastern University, Fall 2026).

## What it does

Privacy policies are long and spread one story across many sections. PrivacyLens reads them, turns every data practice into a node in a knowledge graph, and lets you ask questions in plain English, such as "Does Uber sell my personal information to train AI?" Every answer quotes the exact policy sentence it rests on, and the app checks each quote against the graph.

The web app has three pages:

- **Ask:** plain-English questions to an agent that answers only from the graph, with each quoted sentence matched to its policy and collection date.
- **Competency questions:** the 16 questions PrivacyLens was designed to answer, each run as real queries.
- **Compare and check:** two services side by side, and a SHACL validation of the whole graph.

## Built on PoliGraph

PrivacyLens builds on PoliGraph (Cui et al., USENIX Security 2023), which represents a whole privacy policy as a knowledge graph so that statements made in different sections can be connected.

| From PoliGraph | In PrivacyLens |
|---|---|
| Entities and data types as nodes; collection edges with purposes | Each data practice is a Flow node linked to its action, data type, purpose, recipient, certainty and source sentence |
| Inference through the data-type hierarchy | The hierarchy lives in the ontology; queries and the agent expand concepts through it |
| Local definitions kept apart from a law-based global ontology | Each flow keeps the policy's own wording (LocalTerm) next to the shared concept |
| Purposes inferred across sections (Definitions 2.3-2.4) | `pipeline/infer_purposes.py`, stored separately from stated purposes |

What PrivacyLens adds:

- **LLM extraction** into a fixed schema, with a quote check that drops any record whose sentence is not in the policy.
- **Certainty on every flow** (does, may, does not), corrected by rules where the LLM turns "may" into "does".
- **Three laws:** 19 rights and 25 disclosure requirements across GDPR, the CCPA and the DPDP Act, each with its legal reference.
- **AI model training** as a purpose of its own.
- **SHACL validation** of the graph, including checks for likely extraction errors.
- **An agent** with 8 tools over both stores, evaluated on development and held-out question sets.

## Architecture

```
policies (13 documents, 8 services)
   │  collect_policies.py
   ▼
LLM extraction ──► quote check ──► certainty rules
   │  extract_flows.py               postprocess_flows.py
   ▼
Neo4j (what policies say)            GraphDB / rdflib (what terms mean)
  Service → Policy → Flow              SKOS vocabulary + OWL ontology
  Flow → action, data, purpose,        hierarchy, laws, rights,
         recipient, Statement          disclosure requirements
   │                                     │
   └──────── shared concept IDs ─────────┘
                    │
   competency questions (run_cqs.py) · SHACL (validate_shacl.py) · agent (agent/)
                    │
                Streamlit app (app.py)
```

The two stores are joined by concept IDs: every Concept node in Neo4j carries the same IRI as the concept in the ontology. A question such as "which services share any kind of location data for advertising?" asks the ontology which concepts count as location data, then asks Neo4j which flows involve any of them.

## The knowledge graph

| | |
|---|---|
| Corpus | 13 documents (privacy policies, regional notices, terms of service) from 8 services: LinkedIn, Meta, OpenAI, Spotify, TikTok, Uber, X, Zoom |
| Neo4j | 1,189 flows, 962 source sentences, 805 policy wordings, 47 named organisations |
| Vocabulary | 94 concepts: 14 data types, 5 purposes, 6 actions, 2 recipient categories, 8 roles, 19 rights, 1 control, 39 disclosure-requirement concepts |
| Ontology | SKOS concepts with broader/narrower links and mappings to the W3C Data Privacy Vocabulary; OWL classes, properties and defined classes (e.g. `AITrainingFlow`) |
| Validation | SHACL shapes in `ontology/shapes.ttl` |

## Competency questions

All 16 run as queries: `python eval/run_cqs.py --cq CQ5 --service meta` (add `--explain` to print the queries).

| CQ | Question | Answered from |
|---|---|---|
| CQ1 | Which services use user content to train AI models, and does each offer an opt-out? | Neo4j |
| CQ2 | Can I refuse AI training on my content, and does it differ between the EU and California? | Neo4j + ontology |
| CQ3 | Which services share any kind of location data for advertising? | Ontology, then Neo4j |
| CQ4 | Which personal data does a service collect, including data it doesn't call personal? | Ontology, then Neo4j |
| CQ5 | What rights do I have over a service's use of my data for advertising, in California, the EU and India? | Ontology + Neo4j |
| CQ6 | How do two services (or one service's regional policies) differ? Includes Jaccard similarity | Neo4j |
| CQ7 | Which disclosures required by a law are missing from a policy? | Ontology + SHACL |
| CQ8 | Which collected data types have no purpose stated anywhere in the policy? | SHACL |
| CQ9 | My policy meets one law's requirements; what else must I disclose under another? | Ontology |
| CQ10 | Who does a vendor share or sell data with, which data, for what purposes? | Neo4j |
| CQ11 | Does a vendor allow AI training on customer data, and can it be turned off? | Neo4j |
| CQ12 | Which named companies receive data from the most services? | Neo4j |
| CQ13 | How many services mention AI training, and how many offer an opt-out? | Neo4j |
| CQ14 | Which policies call data non-personal or anonymous when the ontology classifies it as personal? | Ontology + Neo4j |
| CQ15 | Which exact sentence, from which policy and collection date, supports a claim? | Neo4j |
| CQ16 | For each right, which law and jurisdiction does it come from? | Ontology |

## Results

**Extraction precision** (60 flows sampled across services, labeled with Claude's help and reviewed by me):
core practice correct 88.3% (95% CI 78-94%); every field correct 53.3% (95% CI 41-65%). PoliGraph reports 90.4% precision for its collection edges, on a different dataset.

**Quote check and certainty rules** (extraction baseline): 57 of 1,383 raw records rejected because their sentence was not in the policy; 105 of 1,326 accepted records corrected from "does" to "may".

**Hierarchy:** 63% of location flows (42 of 67) are found only through the data-type hierarchy.

**Purpose inference:** all 120 collection statements with no purpose in their own sentence received a purpose stated elsewhere in the same policy. In a 20-link sample, 13 inferred purposes plausibly apply; 5 of the 7 that don't come from sentences that are not real practices (extraction errors).

**SHACL:** the whole graph conforms to the structural shapes. Text checks flag 38 flows as likely extraction errors; on the hand-labeled sample they catch 5 of 7 known wrong flows and flag 1 of 32 correct ones.

**Agent (agent-v1):** 92% correct on 13 development questions (24 of 26 answers, used for tuning); on 9 held-out questions written before the agent saw them, 50% correct, 83% correct or partial, with 93% of quoted sentences found in the graph. Weakest area: nuance (conditions, opt-outs, regional differences).

**Agent-v2** fixed the cause of the held-out failures on cross-service questions (results were cut off at 50 rows sorted by service name) and separates selling from sharing. It has not been re-scored, since the held-out set has been seen.

## Running it

### Hosted

The live app runs on Streamlit Community Cloud with the graph in Neo4j AuraDB Free. Ontology queries run in-process with rdflib over `ontology/privacylens.ttl` (set `PRIVACYLENS_SPARQL=local`), so no GraphDB server is needed.

### Locally

Requires Python 3.11+, Neo4j (Desktop or AuraDB) and GraphDB Free. Protégé is optional, for viewing the ontology.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD, GRAPHDB_URL, GRAPHDB_REPO, OPENAI_API_KEY
python scripts/check_setup.py
```

Build the graph:

```bash
python pipeline/collect_policies.py      # policies listed in data/manifest.csv -> data/policies/
python pipeline/build_ontology.py        # vocabulary -> ontology/privacylens.ttl
# load ontology/privacylens.ttl into the GraphDB repository "privacylens"
python pipeline/extract_flows.py         # LLM extraction -> data/extracted/
python pipeline/postprocess_flows.py     # certainty rules (no LLM calls)
python pipeline/load_neo4j.py            # -> Neo4j
python pipeline/infer_purposes.py        # purposes inferred across each policy
python pipeline/export_rdf.py            # flows -> data/rdf/flows.ttl
python pipeline/validate_shacl.py        # SHACL report
```

Use it:

```bash
python eval/run_cqs.py                   # all 16 competency questions
python agent/agent.py "Does Zoom use my meeting recordings to train AI?" --trace
streamlit run app.py
```

Evaluate:

```bash
python eval/eval_agent.py                                  # development set
python eval/eval_agent.py --set eval/heldout_set.json      # held-out set
python eval/compute_metrics.py score --flows eval/flows.csv --labeled eval/precision_sample.csv
```

## Repository structure

| Folder | Contents |
|---|---|
| `app.py` | Streamlit web app |
| `agent/` | Agent (`agent.py`) and its tools (`tools.py`) |
| `pipeline/` | Collection, ontology build, extraction, certainty rules, loading, purpose inference, RDF export, SHACL validation |
| `ontology/` | Controlled vocabulary, ontology (Turtle), SHACL shapes |
| `eval/` | Competency questions, agent evaluation sets and scripts, metrics |
| `data/` | `manifest.csv` (corpus, URLs, collection dates) and extracted records |
| `queries/` | Cypher and SPARQL queries |
| `scripts/` | Setup check and utilities |
| `docs/` | Learning log (`LEARNING_LOG.md`), competency questions, architecture |

Policy texts in `data/policies/` are not committed: they are copyrighted by their publishers.

## Known limitations

- **Small corpus:** 13 documents from 8 services, and no policy from India, so the DPDP layer has rules but no Indian policy to apply them to.
- **Extraction errors:** reversed direction ("sends your information to us" stored as sharing), list items and headings stored as practices, and user-rights sentences stored as collection. SHACL flags many of these for review.
- **Tables and lists:** rows whose collection verb is only in a table heading are often missed.
- **Disclosure checks:** CQ7 can check 3 of 12 GDPR disclosure requirements from the graph; retention periods, legal bases and contact details are not extracted.
- **Inferred purposes** mean "may apply": inheriting through generic "personal data" can over-reach.
- **Named organisations** include generic phrases ("third parties"), which affects CQ12. Entity resolution is future work.
- **LLM variability:** extraction and answers can vary between runs; the graph is built from a saved extraction baseline.

## Future work

Table- and list-aware extraction, entity resolution for recipients, policies from India, extracting retention and legal basis, and moving the hosted app to a containerized cloud deployment.

## Disclaimer

PrivacyLens summarizes what privacy policies state. It does not provide legal advice.
