"""Runs the 5 required test queries against a running server and saves JSON + a log into docs/.
Usage: python scripts/run_test_queries.py [base_url]    (default http://localhost:4000)
"""
import json
import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4000"
QUERIES = [
    "Football lovers in Washington DC in USA",
    "Digital marketing agency owners in New York USA",
    "Startup founders in London UK",
    "Cricket lovers in Ahmedabad India",
    "Restaurant owners in Dubai UAE",
]
out = Path(__file__).resolve().parents[1] / "docs"
out.mkdir(exist_ok=True)
log = []
for i, q in enumerate(QUERIES, 1):
    t = time.time()
    r = httpx.post(f"{BASE}/prospect-discovery", params={"debug": "true"}, json={"query": q}, timeout=120)
    dt = time.time() - t
    body = r.json()
    (out / f"result_{i}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False))
    n = body.get("total_prospects", 0)
    line = f"[{i}] {q!r}: HTTP {r.status_code}, {n} prospects, {dt:.1f}s"
    print(line)
    log.append(line)
    for p in body.get("prospects", [])[:5]:
        print("    ", p["name"], "|", p.get("location"), "|", ", ".join(l["platform"] for l in p["social_link"]))
(out / "test_run.log").write_text("\n".join(log) + "\n")
