"""옛 탐색이 올린 결함 후보마다, 새 식 검사기가 같은 자리에서 위반을 내는지 봅니다(v3 2단계 합격선 ① '심은 결함 100%', D-163).

정답(어느 후보가 어느 심은 결함인지)은 이 도구가 모릅니다. 출제 세션이 자기 맞춰 보기 결과(후보 → 심은 결함)와 이 표를 이어
'옛 탐색이 찾은 심은 결함 중 새 검사기도 잡는 것'을 셉니다. 엔진 쪽은 그 합계만 받습니다.

실행: python tools/expr_found.py runs/<번호> [runs/<번호> …] [--tag 이름]
→ tools/out/새검사기_후보별_<이름>.json  {실행: {후보 id: {카드, 증거 단계, 그 단계 새 위반 카드, 같은 카드 그 단계, 같은 카드 실행 어디서든}}}
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import rule_expr  # noqa: E402
from hunter.replay_check import records  # noqa: E402
from tools.expr_compare import MODES, load_specs  # noqa: E402


def one(run: str, specs: dict) -> dict:
    run_dir = ROOT / run
    ledger = json.loads((run_dir / "ledger.json").read_text(encoding="utf-8"))
    found = [f for f in ledger.get("found", []) if f.get("repro", {}).get("reproduced", 0) >= 2]
    want = {e for f in found for e in (f.get("evidence") or f.get("evidence_ids") or []) if str(e).startswith("E-")}
    cards = rule_expr.load(specs)[0]
    at, anywhere = {}, set()
    for r in records(run_dir):
        if not r.get("ok") or not r.get("before") or not r.get("state"):
            continue
        new = {v[0] for v in rule_expr.evaluate(cards, ad.observe_step(r), ad.VIEWS, MODES["내부"])[0]}
        anywhere |= new
        if r["id"] in want:
            at[r["id"]] = new
    out = {}
    for f in found:
        evs = [e for e in (f.get("evidence") or f.get("evidence_ids") or []) if str(e).startswith("E-")]
        here = sorted(set().union(*(at.get(e, set()) for e in evs))) if evs else []
        out[f["id"]] = {"카드": f.get("rule_id"), "증거 단계": evs, "그 단계 새 위반 카드": here,
                        "같은 카드 그 단계": f.get("rule_id") in here, "같은 카드 실행 어디서든": f.get("rule_id") in anywhere}
    return out


def main(argv) -> int:
    tag = argv[argv.index("--tag") + 1] if "--tag" in argv else "기본"
    runs = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--tag")]
    specs = load_specs()
    with ProcessPoolExecutor(max_workers=min(len(runs), 6)) as ex:
        res = dict(zip(runs, ex.map(one, runs, [specs] * len(runs))))
    p = ROOT / "tools" / "out" / f"새검사기_후보별_{tag}.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for r, rows in res.items():
        n = len(rows)
        print(r, f"후보 {n} · 같은 카드 그 단계 {sum(v['같은 카드 그 단계'] for v in rows.values())} · "
                 f"같은 카드 어디서든 {sum(v['같은 카드 실행 어디서든'] for v in rows.values())}")
    print("→", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
