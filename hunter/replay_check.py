"""기록 다시 판정: 실행 기록(steps.jsonl)을 브라우저 없이 감지기에 다시 대어 위반을 셉니다.

- 감지기를 고친 뒤 같은 기록으로 다시 확인할 때 씁니다(탐색을 다시 하지 않음).
- 기록에는 차터의 첫 단계에만 '이전 상태'가 있고, 나머지는 바로 앞 단계의 상태를 이전 상태로 씁니다(explore.py와 같음).
- v2 판 기록(상태에 v2 부분이 있음)이면 v2 판정(v1 카드 + v2 카드)으로 다시 대어 봄(2026-12-01).
실행: python -m hunter.replay_check runs/R005
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from hunter import engine, oracle


def records(run_dir: Path):
    prev, cur_ch = None, None
    p = Path(run_dir) / "steps.jsonl"
    gz = p.with_name("steps.jsonl.gz")
    import gzip   # GitHub에서 받은 기록은 압축되어 있음(12-20 결함 심기 세션 알림)
    with (open(p, encoding="utf-8") if p.exists() or not gz.exists() else gzip.open(gz, "rt", encoding="utf-8")) as f:
        for line in f:
            r = json.loads(line)
            if r.get("charter_id") != cur_ch or "before" in r:
                cur_ch, prev = r.get("charter_id"), None
            if "before" not in r:
                r["before"] = prev
            prev = r.get("state")
            yield r


def main(argv=None) -> int:
    run_dir = Path((argv or sys.argv[1:])[0])
    rules, holds = oracle.load_rules(), oracle.load_holds()
    first = next((r for r in records(run_dir) if r.get("state")), None)
    v2 = bool(first and "v2" in first["state"].get("internal", {}))
    if v2:
        from hunter.oracle_v2 import CtxV2
        holds = []  # 판단 보류 목록은 원본에만(D-56)
    counts, held, examples = Counter(), Counter(), {}
    ctx, ch, prev_keys = None, object(), set()
    n = 0
    for r in records(run_dir):
        if r.get("charter_id") != ch:
            ch, ctx, prev_keys = r.get("charter_id"), (CtxV2() if v2 else oracle.Ctx()), set()
        if not r.get("ok") or not r.get("before"):
            continue
        n += 1
        viol, _, _ = engine.evaluate(rules, r, ctx, holds)
        now = set()
        for v in viol:
            k = (v["rule_id"], v["device"], v["field"], str(v["actual"]))
            now.add(k)
            if k in prev_keys:
                continue
            if v.get("held"):
                held[v["held"]] += 1
                continue
            key = (v["rule_id"], v["field"], r["action"]["name"])
            counts[key] += 1
            examples.setdefault(key, {"step": r["id"], "charter": ch, "device": v["device"], "expected": str(v["expected"])[:80],
                                      "actual": str(v["actual"])[:80], "detail": v.get("detail", "")})
        prev_keys = now
    print(f"{'v2 판 · ' if v2 else ''}판정한 단계 {n}개 · 새 위반 {sum(counts.values())}번(종류 {len(counts)}) · 보류 {dict(held)}")
    for key, c in counts.most_common():
        print(f"  {c:4d}  {key}  예: {examples[key]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")   # 기록의 ❄ 같은 글자를 cp949 화면이 못 찍어 멈췄음(2026-12-13)
    sys.exit(main())
