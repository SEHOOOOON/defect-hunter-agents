"""식 검사기(hunter/rule_expr.py)를 옛 검사기와 같은 기록에 대어 단계·카드마다 위반 여부를 견줍니다(v3 2단계, D-163).

실행: python tools/expr_compare.py runs/<번호> [runs/<번호> …] [--mode 내부|화면] [--tag 이름] [--hand] [--all] [--jobs 3]
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import engine, oracle, rule_expr  # noqa: E402
from hunter.oracle_v2 import CtxV2  # noqa: E402
from hunter.replay_check import records  # noqa: E402

MODES = {"내부": {"내부", "화면", "API"}, "화면": {"화면", "API"}}


def compare(run_dir: Path, cards, allowed) -> Counter:
    rules, all_ids = oracle.load_rules(), {c.id for c in cards}
    v2_ids = {r["id"] for r in engine.rules_v2()}   # v2 카드는 v2 판에만(MH-01·MN-03처럼 v1 바탕 판 기록에는 대지 않음, 2026-12-19)
    c, ctx, ch = Counter(), None, object()
    for r in records(run_dir):
        if r.get("charter_id") != ch:
            ch, ctx = r.get("charter_id"), CtxV2()
        if not r.get("ok") or not r.get("before") or not r.get("state"):
            continue
        v2 = (r["state"].get("internal") or {}).get("v2") is not None
        ids = all_ids if v2 else all_ids - v2_ids
        use = cards if v2 else [x for x in cards if x.id in ids]
        old_all = {v["rule_id"] for v in engine.evaluate(rules, r, ctx, [])[0]}
        old = old_all & ids
        for rid in old_all - ids:   # 식이 없는 카드(못씀·문제)의 옛 위반도 분모에 넣으려고 셈(2026-12-19 검증 발견 5)
            c[("옛 위반(식 없음)", rid)] += 1
        new, blind, errs = rule_expr.evaluate(use, ad.observe_step(r), ad.VIEWS, allowed)
        new = {v[0] for v in new}
        for e in errs:
            c[("계산 오류", e[0])] += 1
        for rid in ids - blind:
            c[(("같음 위반" if rid in new else "같음 통과") if (rid in old) == (rid in new) else ("새 것만 위반" if rid in new else "옛 것만 위반"), rid)] += 1
        for rid in blind:
            c[("못 봄", rid)] += 1
    return c


def _compare_specs(run_dir: Path, specs: dict, allowed) -> Counter:
    """다른 프로세스에서 부르는 몫: 식은 프로세스마다 다시 읽음(컴파일한 식은 넘길 수 없음)."""
    return compare(run_dir, rule_expr.load(specs)[0], allowed)


def totals(summary: dict) -> dict:
    """합격선(D-163)을 여러 잣대로: 건수(전체·식 있는 카드·AI 초안·손) + 카드 단위 + 결함 없는 판 새 것만(2026-12-19 검증 발견 4·5)."""
    def rate(rows):
        hit = sum(v.get("같음 위반", 0) for v in rows)
        base = hit + sum(v.get("옛 것만 위반", 0) + v.get("옛 위반(식 없음)", 0) for v in rows)
        return f"{hit}/{base} = {hit / base:.1%}" if base else "옛 위반 없음"
    rows = list(summary.values())
    has_old = [v for v in rows if v.get("같음 위반", 0) + v.get("옛 것만 위반", 0) + v.get("옛 위반(식 없음)", 0)]
    return {"옛 위반 잡은 비율(전체 카드)": rate(rows),
            "옛 위반 잡은 비율(식 있는 카드)": rate([v for v in rows if v["판정"] != "식 없음"]),
            "옛 위반 잡은 비율(AI 초안 그대로)": rate([v for v in rows if not v["손"] and not v["고침"] and v["판정"] != "식 없음"]),
            "옛 위반 잡은 비율(사람이 고친 초안)": rate([v for v in rows if v["고침"]]),
            "옛 위반 잡은 비율(손으로 쓴 것)": rate([v for v in rows if v["손"]]),
            "카드 단위(옛 위반 있던 카드)": dict(Counter(
                "식 없음" if v["판정"] == "식 없음" else "모두 잡음" if not v.get("옛 것만 위반") else
                "하나도 못 잡음" if not v.get("같음 위반") else "일부 잡음" for v in has_old)),
            "새 것만 위반(전체)": sum(v.get("새 것만 위반", 0) for v in rows),
            "새 것만 위반(결함 없는 판)": sum(v.get("결함 없는 판 새 것만", 0) for v in rows),
            "결함 없는 판에서 새 것만 낸 카드 수": sum(1 for v in rows if v.get("결함 없는 판 새 것만"))}


def load_specs(hand_only: bool = False) -> dict:
    """손 > 사람이 고친 초안 > AI 초안(문제·못씀 없는 것) 순으로 합친 식 묶음."""
    specs = yaml.safe_load((ROOT / "rules/v2/식.yaml").read_text(encoding="utf-8"))
    if hand_only:
        return specs
    q = ROOT / "rules/v2/식_고침.yaml"
    fixed = (yaml.safe_load(q.read_text(encoding="utf-8")) or {}) if q.exists() else {}
    specs.update({k: v for k, v in fixed.items() if k not in specs})
    draft = ROOT / "rules/v2/식_초안.yaml"
    if draft.exists():
        specs.update({k: v for k, v in (yaml.safe_load(draft.read_text(encoding="utf-8")) or {}).items()
                      if k not in specs and not v.get("문제") and not v.get("못씀")})
    return specs


def main(argv) -> int:
    mode = argv[argv.index("--mode") + 1] if "--mode" in argv else "내부"
    runs = [Path(a) for a in argv if a.startswith("runs") and ".이전" not in a]   # runs/*.이전1 = v1 시절 옛 실행(커밋에서도 뺌), 본 평가 기록 아님(12-19 발견: 23개 대신 28개를 견줌)
    flag_vals = {argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("--mode", "--tag", "--jobs")}
    stray = [a for a in argv if not a.startswith("--") and a not in flag_vals and not a.startswith("runs")]
    if stray or not runs:   # 12-20: runs/ 밖 경로를 말없이 버려 '위반 0'처럼 보였음 — 멈추고 알림
        sys.exit(f"기록 폴더는 runs/ 아래 경로만 받습니다. 안 받은 것: {stray or '(없음 — 기록이 하나도 없음)'}")
    specs = load_specs("--hand" in argv)
    hand = set(yaml.safe_load((ROOT / "rules/v2/식.yaml").read_text(encoding="utf-8"))) - {"공통"}
    fixed = yaml.safe_load((ROOT / "rules/v2/식_고침.yaml").read_text(encoding="utf-8")) or {} if (ROOT / "rules/v2/식_고침.yaml").exists() else {}
    cards, bad = rule_expr.load(specs)
    old_ids = set(re.findall(r'"(R-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)"', (ROOT / "hunter/oracle.py").read_text(encoding="utf-8")
                             + (ROOT / "hunter/oracle_v2.py").read_text(encoding="utf-8")))
    print(f"식 {len(cards)}장(손 {len(hand)}) 읽음, 읽기 실패 {len(bad)} · 보는 방식 {mode}")
    tot, clean = Counter(), Counter()
    # 기록끼리는 서로 상관없어 동시에 셈(사용자 12-19 '병렬로'). 4코어라 3개까지, 1개는 다른 일 몫으로 남김
    workers = max(1, min(int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 3, len(runs)))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(_compare_specs, runs, [specs] * len(runs), [MODES[mode]] * len(runs)))
    for rd, one in zip(runs, results):
        tot += one
        if "clean" in rd.name:   # 결함 없는 판: 새 것만 위반은 잘못된 신고 후보
            clean += one
    by = {}
    for (k, rid), n in tot.items():
        by.setdefault(rid, Counter())[k] = n
    summary = {}
    for rid in sorted(by):
        c = by[rid]
        kind = ("식 없음" if rid not in {x.id for x in cards} else "못 봄" if c["못 봄"] else "계산 오류" if c["계산 오류"] else "옛 검사기에 번호 없음" if rid not in old_ids
                else "어긋남" if c["옛 것만 위반"] or c["새 것만 위반"] else "같음")
        summary[rid] = {"판정": kind, "손": rid in hand, "고침": rid in fixed and rid not in hand, **dict(c),
                        **({"결함 없는 판 새 것만": clean[("새 것만 위반", rid)]} if clean[("새 것만 위반", rid)] else {})}
        if kind != "같음" or "--all" in argv:
            print(f"  {rid:18s} {kind:8s} {dict(c)}")
    k = Counter(v["판정"] for r, v in summary.items() if not v["손"] and not v["고침"] and v["판정"] != "식 없음")
    print(f"AI 초안 그대로 {sum(k.values())}장: {dict(k)} · 사람이 고친 초안 {Counter(v['판정'] for v in summary.values() if v['고침'])}"
          f" · 손으로 쓴 것 {Counter(v['판정'] for v in summary.values() if v['손'])}")
    tag = f"_{argv[argv.index('--tag') + 1]}" if "--tag" in argv else ""   # 일부 기록만 볼 때 전체 결과를 덮지 않게
    out = ROOT / "tools/out" / f"식_비교_{mode}{tag}.json"
    total = totals(summary)
    for k2, v in total.items():
        print(f"  {k2}: {v}")
    out.write_text(json.dumps({"runs": [str(r) for r in runs], "읽기 실패": bad, "합계": total, "카드": summary},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
