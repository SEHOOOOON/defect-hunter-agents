"""검사식(rules/v2/식*.yaml)으로 실행 기록 전체를 다시 보고, 어긋난 규칙마다 꼭 필요한 동작만 남겨 새 창에서 2번 다시 해 봅니다(v2 계열 판만, AI 없음).

옛 검사기의 신고(원장 found)와 섞지 않고 runs/<번호>/검사식.json에 따로 씁니다. 예전 결과와 셈이 섞이지 않게 하려는 것입니다.
실행: python -m hunter.expr_report runs/<번호>     (hunter.run이 끝에 스스로 부름. 이미 있는 기록에도 쓸 수 있음)
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from hunter import engine, issues, oracle, rule_expr

ROOT = Path(__file__).resolve().parents[1]
TRY = 3             # 가장 짧은 사례가 시간차로만 생긴 것일 수 있어 셋까지 해 봄
MAX_SECONDS = 240   # 절차 줄이기에 쓰는 시간 상한. 넘으면 줄이지 않고, 두 배가 넘으면 '다시 해 보지 않음'으로 적음


def _cards():
    from tools.expr_compare import load_specs   # tools가 hunter를 불러와서 여기서 불러옴
    return rule_expr.load(load_specs())[0]


def _violations(cards, rec) -> tuple[list, list]:
    from adapters.vccs_v2 import observe as ad
    from tools.expr_compare import MODES
    viol, _, errs = rule_expr.evaluate(cards, ad.observe_step(rec), ad.VIEWS, MODES["내부"])
    return viol, errs


def scan(records, cards) -> tuple[dict, dict]:
    """({카드: {횟수, 사례}}, {카드: 계산 오류}). 사례 = 앞 동작이 짧은 것부터 TRY개, 저마다 (같은 창의 처음부터 그 단계까지 동작들, 단계, 본 값)."""
    found, errors, window, past = {}, {}, None, []
    for r in records:
        if r.get("charter_id") != window:   # 탐색 계획마다 새 창
            window, past = r.get("charter_id"), []
        if not r.get("ok"):
            continue
        past.append(r["action"])
        if not r.get("before") or not r.get("state"):
            continue
        viol, errs = _violations(cards, r)
        errors.update(errs)
        for cid in dict.fromkeys(v[0] for v in viol):
            f = found.setdefault(cid, {"횟수": 0, "사례": []})
            f["횟수"] += 1
            if len(f["사례"]) < TRY or len(past) < len(f["사례"][-1][0]):
                f["사례"] = sorted([*f["사례"], (list(past), r["id"], seen(next(v for v in viol if v[0] == cid)))], key=lambda x: len(x[0]))[:TRY]
    return found, errors


def seen(v: tuple) -> str:
    """위반 하나 (카드, 대상, 식, 값) → 사람이 볼 글."""
    who = v[1] if v[1] is not None and v[1] != v[3] else ""
    return (f"{who}: " if who != "" else "") + str(v[3])[:300]


def shrink(ok, steps: list[dict]) -> list[dict]:
    """큰 덩어리부터 하나씩 지워 봄. 끝나면 어느 한 동작을 더 지워도 ok가 깨짐."""
    size = max(1, len(steps) // 2)
    while True:
        i, cut = 0, False
        while i < len(steps):
            less = steps[:i] + steps[i + size:]
            if less and ok(less):
                steps, cut = less, True
            else:
                i += size
        if size == 1 and not cut:
            return steps
        size = max(1, size // 2)


def again(browser, target: Path, steps: list[dict], card) -> bool | None:
    """새 창에서 처음부터 다시 눌러 마지막 동작에서 같은 규칙이 또 어긋나나. 못 누른 동작이 있으면 None."""
    v = engine.open_vccs(browser, target)
    try:
        rec = None
        for s in steps:
            rec = v.run(s)
            if not rec["ok"]:
                return None
        return any(x[0] == card.id for x in _violations([card], rec)[0])
    finally:
        v.close()


def requirement(rule: dict) -> str:
    """카드가 가리키는 요구사항 문장(없으면 카드의 출처)."""
    srs = (ROOT / "docs/v2/02_PRODUCT_SRS_v2.md").read_text(encoding="utf-8")
    for req in re.findall(r"REQ-[A-Z]+-\d+", rule.get("source") or ""):
        if m := re.search(rf"^\| *{req} *\| *([^|]+)\|", srs, re.M):
            return f"{req} {m[1].strip()}"
    return rule.get("source") or ""


def expected(rule: dict) -> str:
    """'이래야 함' 글: 카드의 기대 문장, 없으면 카드 설명, 그것도 없으면 카드 값 중 한글로 적힌 것."""
    p = rule.get("params") or {}
    ko = lambda x: isinstance(x, str) and re.search("[가-힣]", x)  # noqa: E731
    if p.get("expect"):
        return " · ".join([p[k] for k in ("when", "screen") if ko(p.get(k))] + [str(p["expect"])])
    note = rule.get("note") or ""
    if re.match(r"\(1\d-\d|AI가 결함을", note):   # 카드를 만든 까닭이지 기대가 아님
        note = ""
    return p.get("rule") or note or " · ".join(str(x) for x in p.values() if ko(str(x))) or " · ".join(map(str, p.values()))


def write(run_dir: Path, target: Path, log=print) -> dict:
    from playwright.sync_api import sync_playwright

    from hunter.replay_check import records
    cards = _cards()
    by_id = {c.id: c for c in cards}
    rules = {r["id"]: r for r in [*oracle.load_rules(), *engine.rules_v2()]}
    found, errors = scan(records(run_dir), cards)
    rows, t0 = [], time.time()
    if found:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for cid, f in sorted(found.items(), key=lambda kv: len(kv[1]["사례"][0][0])):
                ok = lambda s: time.time() - t0 < MAX_SECONDS and again(browser, target, s, by_id[cid]) is True  # noqa: B023, E731
                hit = next((c for c in f["사례"] if ok(c[0])), None)   # 새 창에서 다시 일어나는 첫 사례
                steps, where, saw = hit or f["사례"][0]
                steps = shrink(ok, steps) if hit and len(steps) > 1 else steps
                tries = [again(browser, target, steps, by_id[cid]) for _ in range(2)] if time.time() - t0 < 2 * MAX_SECONDS else []
                rule = rules.get(cid, {})
                rows.append({"규칙": cid, "요구사항": requirement(rule), "횟수": f["횟수"], "단계": where, "이래야 함": expected(rule), "본 값": saw,
                             "다시 해 보기": f"{sum(t is True for t in tries)}/2" if tries and None not in tries else
                             "동작을 못 누름" if tries else "다시 해 보지 않음(시간 상한)",
                             "절차": issues.compress(steps), "덜 줄임": len(steps) > 1 and (hit is None or time.time() - t0 > MAX_SECONDS), "동작들": steps})
            browser.close()
    res = {"검사식 수": len(cards), "계산 오류": errors, "어긋난 규칙": rows}
    (Path(run_dir) / "검사식.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    twice = sum(r["다시 해 보기"] == "2/2" for r in rows)
    log(f"  검사식 {len(cards)}장으로 기록을 다시 봄(AI 없음): 어긋난 규칙 {len(rows)}가지 · 새 창에서 2번 다 다시 일어난 것 {twice}가지"
        + (f" · 계산 오류 {len(errors)}장" if errors else ""))
    return res


if __name__ == "__main__":
    run = Path(sys.argv[1])
    led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    write(run, ROOT / led["target"]["path"])
    from hunter import report_run
    print(report_run.write(run))
