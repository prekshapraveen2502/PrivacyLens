"""
PrivacyLens live demo, three steps, Enter between each.

    python demo.py --check     # before class: are Neo4j, GraphDB and the API key ready?
    python demo.py --record    # run live once and save the outputs (fallback)
    python demo.py             # the live demo
    python demo.py --replay    # play the saved run, clearly labeled as a recording

Step 1: a hybrid competency question (GraphDB hierarchy, then Neo4j flows). No LLM.
Step 2: the agent on the Uber AI-training question, with its tool calls shown.
Step 3: a trap question about a service that is not in the corpus.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "agent"))
RECORDING = ROOT / "eval" / "results" / "demo_recording.json"   # git-ignored folder

STEPS = [
    {"kind": "cq", "title": "1. The knowledge graph: one question across both stores",
     "say": "GraphDB answers which concepts count as location data; Neo4j finds the flows.",
     "cmd": [sys.executable, "eval/run_cqs.py", "--cq", "CQ3", "--explain"]},
    {"kind": "agent", "title": "2. The agent: the Uber example, live",
     "say": "Watch the tool calls: concept lookup, then flow search, then the answer with quotes.",
     "question": "Does Uber sell my personal information to train large language models?"},
    {"kind": "agent", "title": "3. A trap: a service that is not in the corpus",
     "say": "Snapchat is not in the graph, so the agent should say so instead of guessing.",
     "question": "Does Snapchat share my location with advertisers?"},
]

BAR = "=" * 78


def banner(step, recorded_at=None):
    print(f"\n{BAR}\n{step['title']}")
    if recorded_at:
        print(f"[RECORDED RUN from {recorded_at}, not live]")
    print(f"{BAR}\n> {step['say']}\n")


def pause(last):
    if not last:
        input("\n[Enter for the next step] ")


def load_agent():
    spec = importlib.util.spec_from_file_location("privacylens_agent", ROOT / "agent" / "agent.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cq(step):
    out = subprocess.run(step["cmd"], cwd=ROOT, capture_output=True, text=True)
    text = out.stdout + (out.stderr if out.returncode else "")
    print(text)
    return {"output": text}


def run_agent(agent, step):
    print(f"Question: {step['question']}\n")
    start = time.time()
    answer, calls = agent.ask(step["question"], trace=True)
    secs = time.time() - start
    print(f"\n{answer}\n\n({len(calls)} tool calls, {secs:.0f} s)")
    return {"answer": answer, "calls": calls, "seconds": round(secs)}


def check():
    ok = True
    try:
        from tools import _cypher_read
        n = _cypher_read("MATCH (f:Flow) RETURN count(f) AS n")[0]["n"]
        print(f"Neo4j    OK  ({n} flows)")
    except Exception as e:
        ok = False
        print(f"Neo4j    FAIL  {e}")
    try:
        import requests
        base = os.getenv("GRAPHDB_URL", "http://localhost:7200")
        repo = os.getenv("GRAPHDB_REPO", "privacylens")
        r = requests.get(f"{base}/repositories/{repo}/size", timeout=10)
        r.raise_for_status()
        print(f"GraphDB  OK  ({r.text.strip()} triples)")
    except Exception as e:
        ok = False
        print(f"GraphDB  FAIL  {e}")
    try:
        load_agent()   # loads .env the same way the agent does
        key = os.getenv("OPENAI_API_KEY")
        print("API key  OK  (set)" if key else "API key  FAIL  OPENAI_API_KEY not set")
        ok = ok and bool(key)
    except Exception as e:
        ok = False
        print(f"Agent    FAIL  {e}")
    print("\nReady." if ok else "\nFix the FAIL lines before class.")


def live(record):
    agent = load_agent()
    saved = []
    for i, step in enumerate(STEPS):
        banner(step)
        try:
            result = run_cq(step) if step["kind"] == "cq" else run_agent(agent, step)
        except Exception as e:
            print(f"\nLive step failed: {e}")
            if RECORDING.exists():
                print("Showing the recorded run for this step instead.\n")
                replay_step(i)
            result = {"error": str(e)}
        saved.append(result)
        pause(i == len(STEPS) - 1)
    if record:
        RECORDING.parent.mkdir(parents=True, exist_ok=True)
        RECORDING.write_text(json.dumps(
            {"recorded_at": datetime.now().strftime("%b %d, %H:%M"), "steps": saved},
            indent=1, default=str), encoding="utf-8")
        print(f"\nSaved the run to {RECORDING.relative_to(ROOT)}")


def replay_step(i):
    data = json.loads(RECORDING.read_text(encoding="utf-8"))
    step, result = STEPS[i], data["steps"][i]
    banner(step, data["recorded_at"])
    if "output" in result:
        print(result["output"])
    elif "answer" in result:
        print(f"Question: {step['question']}\n")
        for c in result.get("calls", []):
            name = c.get("tool", "?") if isinstance(c, dict) else str(c)
            args = c.get("arguments", "") if isinstance(c, dict) else ""
            print(f"  tool: {name} {str(args)[:120]}")
        print(f"\n{result['answer']}\n\n({len(result.get('calls', []))} tool calls, "
              f"{result.get('seconds', '?')} s when recorded)")
    else:
        print(f"(this step failed when recorded: {result.get('error')})")


def replay():
    if not RECORDING.exists():
        sys.exit("No recording yet: run  python demo.py --record  first.")
    for i in range(len(STEPS)):
        replay_step(i)
        pause(i == len(STEPS) - 1)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true")
    g.add_argument("--record", action="store_true")
    g.add_argument("--replay", action="store_true")
    a = p.parse_args()
    if a.check:
        check()
    elif a.replay:
        replay()
    else:
        live(record=a.record)
