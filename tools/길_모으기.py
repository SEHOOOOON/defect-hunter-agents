"""AI가 간 길을 정해진 시험으로 옮김: 잘 안 닿는 카드마다 그 상황까지 간 가장 짧은 순서를 결함 없는 판 기록에서 찾아 줄여 저장합니다.

'잘 안 닿는 카드' = AI 없이 누른 기록 가운데 어느 하나에서라도 검사할 상황이 10번 미만인 카드. 기록은 결함을 심지 않은 판 것만 씁니다.
기준과 셈법은 docs/점검/v3_탐색비교_계획_20261222.md에 미리 적었습니다. AI는 쓰지 않습니다.

실행: python tools/길_모으기.py <AI 없는 기록>,… <그 밖의 기록>,…     (브라우저 하나, 새 화면에서 확인. 결과 rules/v2/닿는_길.json, 이미 있으면 빠진 카드만)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import engine  # noqa: E402
from hunter.expr_report import shrink  # noqa: E402
from hunter.patrol import S, THIN  # noqa: E402
from hunter.replay_check import records  # noqa: E402
from tools.expr_compare import load_specs  # noqa: E402
from tools.reach import Reach  # noqa: E402

SPECS = load_specs()
OUT = ROOT / "rules/v2/닿는_길.json"
BOARD = ROOT / "target/v3_base/virtual-controller.html"
CLEAN = {"target/v2_base/virtual-controller.html", "target/v3_base/virtual-controller.html"}
post = lambda path, body, m="POST": S("api", method=m, path=path, body=body, role=None)  # noqa: E731
BOOK = lambda n: {"name": f"예약{n}", "days": [1], "time": "09:00", "target": "ALL", "set": {"setTemp": 24}}  # noqa: E731
BY_HAND = {   # 어느 기록도 닿은 적 없는 카드: 카드 글의 조건을 그대로 순서로 씀(결함·정답 안 봄). 새 화면에서 닿을 때만 저장.
    # 화씨로 착각한 값(R-API-004-7)은 hunter/charters_v2.py의 정해진 순서에 이미 있음
    "R-SCH-005-4": [post("/api/schedules", BOOK(n)) for n in range(1, 22)],   # 20개까지, 21번째는 거절
    "R-BATCH-002-2": [post("/api/devices/3", {"locked": True}, "PATCH"), S("wait", ms=1800), S("toggle_multi"), S("select_card", dev_id=2),
                      S("select_card", dev_id=3), S("set_power", on=True), S("apply")]}
TRY = 3   # 카드마다 짧은 순서 세 개까지 새 화면에서 해 봄


def walk(run: str) -> tuple[Reach, dict]:
    """기록 하나 → (카드마다 닿은 수, {카드: [짧은 순서 …]})."""
    led = json.loads((ROOT / run / "ledger.json").read_text(encoding="utf-8"))
    if led["target"]["path"] not in CLEAN:
        raise SystemExit(f"결함 없는 판의 기록이 아님: {run} ({led['target']['path']})")
    reach, routes, window, past = Reach(SPECS), {}, None, []
    for r in records(ROOT / run):
        if r.get("charter_id") != window:
            window, past = r.get("charter_id"), []
        if not r.get("ok"):
            continue
        past.append(r["action"])
        if r.get("before") and r.get("state"):
            for cid in reach.see(ad.observe_step(r)):
                best = routes.setdefault(cid, [])
                if len(best) < TRY or len(past) < len(best[-1]):   # 가장 짧은 것만 들고 있음
                    best[:] = sorted([*best, list(past)], key=len)[:TRY]
    return reach, routes


def fires(browser, steps: list[dict], card: str) -> bool:
    """새 화면에서 이 순서를 누르면 마지막 동작에서 그 카드를 검사하게 되나."""
    v = engine.open_vccs(browser, BOARD)
    try:
        rec = None
        for s in steps:
            rec = v.run(s)
            if not rec["ok"]:
                return False
        one = {k: x for k, x in SPECS.items() if k in ("공통", card)}
        return card in Reach(one).see(ad.observe_step(rec))
    finally:
        v.close()


def main(argv) -> int:
    from playwright.sync_api import sync_playwright
    off, more = (a.split(",") for a in argv[:2])
    got = [walk(r) for r in [*off, *more]]
    thin = [c.id for c in got[0][0].cards if min(g[0].fired[c.id] for g in got[:len(off)]) < THIN]
    print(f"잘 안 닿는 카드 {len(thin)}장", flush=True)
    rows, none = {}, []
    if OUT.exists():   # 이미 있는 길은 두고 빠진 카드만
        rows = {json.dumps(r["동작들"], ensure_ascii=False): r for r in json.loads(OUT.read_text(encoding="utf-8"))["길"]}
        thin = [c for c in thin if not any(c in r["카드"] for r in rows.values())]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for cid in thin:
            cands = {json.dumps(s, ensure_ascii=False): s for _, routes in got for s in routes.get(cid, [])}
            for s in sorted(cands.values(), key=len)[:TRY]:
                if fires(browser, s, cid):
                    s = shrink(lambda x: fires(browser, x, cid), s)  # noqa: B023
                    rows.setdefault(json.dumps(s, ensure_ascii=False), {"카드": [], "동작들": s})["카드"].append(cid)
                    print(cid, len(s), flush=True)
                    break
            else:
                s = BY_HAND.get(cid)
                if s and fires(browser, s, cid):   # 줄이지 않음: 카드 글이 여러 길을 말함
                    rows[json.dumps(s, ensure_ascii=False)] = {"카드": [cid], "동작들": s, "어디서": "카드 글로 씀"}
                    print(cid, len(s), "카드 글로 씀", flush=True)
                    continue
                none.append(cid)
                print(cid, "길 없음", len(cands), flush=True)
        browser.close()
    OUT.write_text(json.dumps({"어디서": {"AI 없는 기록": off, "그 밖": more}, "못 옮긴 카드": none, "길": list(rows.values())},
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"길 {len(rows)}개, 동작 {sum(len(r['동작들']) for r in rows.values())}번, 못 옮긴 카드 {none}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
