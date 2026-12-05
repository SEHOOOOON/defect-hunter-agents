"""v2 탐색의 '바꾼 구간만' 짧게 돌려 보기(2026-12-01, 프로젝트3 AGENTS 8-7-1): 짧은 탐색은 공통 앞부분에서 예산이 끝나
비교 틀과 무작위 걷기에 닿지 않으므로 따로 돌림. 결함 없는 v2 바탕에서 v2 비교 틀 4종×3과 무작위 걷기를 돌리고
비교 틀 결과·결함 같은 곳·실행 오류를 찍음. 실행: python tools/v2_part_check.py [걷기 동작 수=200] [씨앗=1]"""
from __future__ import annotations

import collections
import random
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import charters_v2, oracle  # noqa: E402
from hunter.explore import Explorer  # noqa: E402

WALK = int(sys.argv[1]) if len(sys.argv) > 1 else 200
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
T = ROOT / "target/v2_base/virtual-controller.html"
t0 = time.time()
with sync_playwright() as p, tempfile.TemporaryDirectory() as td:
    b = p.chromium.launch()
    ex = Explorer(b, T, oracle.load_rules(), "PART", Path(td), 100_000, [])
    ex.run_relations(charters_v2.battery(SEED))
    n_rel = ex.n_actions
    ex.budget = n_rel + WALK
    nw = ex.run_walks(random.Random(SEED))
    b.close()
print(f"비교 틀 {len(ex.relations)}개(누르기 {n_rel}번) · 걷기 {nw}번(누르기 {ex.n_actions - n_rel}번) · {time.time() - t0:.0f}초")
print("비교 틀 결과:", dict(collections.Counter(r["result"] for r in ex.relations)))
for r in ex.relations:
    if r["result"] != "맞음":
        print("  ", r["result"], r["hypothesis"][:80], str(r.get("diffs", ""))[:200])
print(f"실행 오류 {len(ex.exec_errors)}:", dict(collections.Counter(e["action"]["name"] for e in ex.exec_errors).most_common(8)))
print("실행 오류 예:", [e["error"][:70] for e in ex.exec_errors[:4]])
print(f"결함 같은 곳 {len(ex.candidates)}")
for k, c in ex.candidates.items():
    v = c["violation"]
    print("  ", k, "| 기대", str(v["expected"])[:80], "| 실제", str(v["actual"])[:80], "|", v.get("detail", "")[:40])
print("단서 상위:", dict(ex.hints.most_common(5)))
cov = ex.coverage()
print("v2 칸 채움(걷기·비교 틀만):", sum(1 for c in charters_v2.CELLS if c in cov["cell_counts"]), "/", len(charters_v2.CELLS))
