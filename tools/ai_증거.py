"""AI가 찾은 엣지케이스의 근거를 다시 만듭니다: 버그마다 '다 고친 판'과 '그 고침만 뺀 판'에서 AI가 남긴 재현을 돌립니다.

두 판의 차이는 고침 하나뿐이라, 뺀 판에서만 증상이 나오면 원인까지 확인된 것입니다. 그 조건을 지키며 필요 없는 동작을 지워
'꼭 필요한 동작 수'(엣지케이스가 얼마나 깊은가)를 잽니다. AI는 쓰지 않습니다.

실행: python tools/ai_증거.py <결과.json> [고침 번호 …]     (끝난 것은 건너뜀, 브라우저 하나)
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import engine, rule_expr, screen_map  # noqa: E402
from hunter.expr_report import shrink  # noqa: E402
from hunter.repro import run_script  # noqa: E402
from tools.expr_compare import MODES, load_specs  # noqa: E402

A, B = "runs/A-clean-1/candidates/", "runs/R1212-A-clean-1/candidates/"   # 결함 없는 판(v2)에서 AI를 켠 7,000동작 실행 두 개
FROM = {"B01": B + "F-A-clean-1-010", "B02": A + "F-A-clean-1-006", "B03": B + "F-A-clean-1-001", "B05": A + "F-A-clean-1-002",
        "B07": B + "X-A-clean-1-003", "Q131": A + "F-A-clean-1-009", "Q141": A + "F-A-clean-1-004", "Q144": A + "F-A-clean-1-012",
        "Q145": A + "F-A-clean-1-016", "Q146": A + "F-A-clean-1-010", "Q149": A + "F-A-clean-1-019", "Q151": A + "F-A-clean-1-018",
        "Q152": A + "F-A-clean-1-003", "Q154": A + "F-A-clean-1-021"}

# 재부팅(약 2초) 안에 예약 시각이 와야 하는 시간 싸움이라 36동작 그대로는 때를 놓쳤음(12-23, 0/2). 그 예약만의 끝부분 9동작으로 봄
TAIL = {"Q145": (9, {"schedule_create": {"time_": "08:05"}}, "예약 1번 실행(재부팅 뒤): 풍량 강풍 · 잠금 해제")}

# 재현 스크립트가 없는 의심. U62는 재현 상한에 걸렸던 것(R1212-A-clean-1 단계 E-A-clean-1-05520, 원래 40동작). 뜻에 필요한 동작만 손으로 옮김
HAND = {"U66": (35, "ac-device-card mode-cool state-run locked", [   # AI를 끈 기록(K-clean-1 04416)을 AI에게 보여 준 시험에서 나옴
    {"name": "pick_state", "args": {"key": "ALL", "state": "stop"}}, {"name": "set_lock", "args": {"on": True}},
    {"name": "quick_power", "args": {"key": "ALL", "on": True}}]),
    "U62": (40, "예약에 쓰임", [
    {"name": "group_create", "args": {"name": "관리", "dev_ids": [3]}},
    {"name": "schedule_create", "args": {"name": "관리예약", "days": [1], "time_": "08:05", "target": "G:관리", "set_": {"status": "OPERATION"}, "dev_ids": []}},
    {"name": "api", "args": {"method": "PATCH", "path": "/api/schedules/1", "body": {"enabled": False}, "role": None}}])}


def build(skip: set[str]) -> str:
    spec = importlib.util.spec_from_file_location("build_v3", ROOT / "target/v3_base/build_v3.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.build(skip)


def hit(browser, board: Path, steps: list[dict], quote: str) -> bool:
    v = engine.open_vccs(browser, board)
    try:
        last = None
        for s in steps:
            last = v.run(s)
            if not last["ok"]:
                return False
        return bool(last) and quote in screen_map.text_after(last)
    finally:
        v.close()


def fired(browser, board: Path, steps: list[dict]) -> set[str]:
    """이 동작들을 누르는 동안 위반이 난 검사식 카드(AI 없이도 알아챌 수 있는가)."""
    cards, _ = rule_expr.load(load_specs())
    v, out = engine.open_vccs(browser, board), set()
    try:
        for s in steps:
            rec = v.run(s)
            viol, _, errs = rule_expr.evaluate(cards, ad.observe_step(rec), ad.VIEWS, MODES["내부"])
            if errs:
                raise RuntimeError(f"검사식 계산 오류: {errs[:2]}")
            out |= {x[0] for x in viol}
    finally:
        v.close()
    return out


def main(argv) -> int:
    out = Path(argv[0])
    res = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    tmp = Path(tempfile.mkdtemp())
    fixed = tmp / "fixed.html"
    fixed.write_text(build(set()), encoding="utf-8", newline="\n")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for no in argv[1:] or [*FROM, *HAND]:
            if no in res:
                continue
            only = tmp / f"{no}.html"
            only.write_text(build({no}), encoding="utf-8", newline="\n")
            script = ROOT / FROM.get(no, "") / "repro.py"
            text = "" if no in HAND else script.read_text(encoding="utf-8")
            row = {"재현": FROM.get(no, "tools/ai_증거.py HAND")}
            if no in HAND:
                whole, quote, steps = HAND[no]
            if no in HAND or (m := re.search(r"^STEPS = (.*)$", text, re.M)):
                if no not in HAND:
                    steps, quote = eval(m[1]), eval(re.search(r"^QUOTE = (.*)$", text, re.M)[1])  # noqa: S307 — 우리 도구가 쓴 파일
                    whole = len(steps)
                if no in TAIL:
                    n, change, quote = TAIL[no]
                    steps = [{**s, "args": {**(s.get("args") or {}), **change.get(s["name"], {})}} for s in steps[-n:]]
                row |= {"증상 글": quote, "그 버그만 있는 판": [hit(browser, only, steps, quote) for _ in range(2)],
                        "다 고친 판": [hit(browser, fixed, steps, quote) for _ in range(2)], "처음 동작 수": whole}
                if all(row["그 버그만 있는 판"]) and not any(row["다 고친 판"]):
                    few = shrink(lambda s: hit(browser, only, s, quote) and not hit(browser, fixed, s, quote), steps)
                    row |= {"꼭 필요한 동작 수": len(few), "동작": few}
            else:   # 두 조작을 견주는 재현
                row |= {"그 버그만 있는 판": run_script(script, 2, only), "다 고친 판": run_script(script, 2, fixed)}
            res[no] = row
            out.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
            print(no, {k: v for k, v in row.items() if k != "동작"}, flush=True)
        for no, row in res.items():
            key = "되먹인 뒤 잡는 검사식" if "잡는 검사식" in row else "잡는 검사식"   # 처음 값은 찾았을 때의 식, 뒤 값은 그 버그를 카드로 옮긴 뒤의 식
            if key in row or not all(row["그 버그만 있는 판"]):
                continue
            only = tmp / f"{no}.html"
            only.write_text(build({no}), encoding="utf-8", newline="\n")
            steps = row.get("동작") or eval(re.search(r"^SEQ_A = (.*)$", (ROOT / row["재현"] / "repro.py").read_text(encoding="utf-8"), re.M)[1])  # noqa: S307
            row[key] = sorted(fired(browser, only, steps) - fired(browser, fixed, steps))
            out.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
            print(no, key, row[key] or "없음", flush=True)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
