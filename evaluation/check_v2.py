"""고친 판 v2 확인(D-54): 사람이 확정한 원본 결함마다, 원본에서는 일어나고 v2에서는 안 일어나는지 직접 해 봅니다(AI 없음).

실행: python -m evaluation.check_v2
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter.vccs import Vccs  # noqa: E402

S = lambda n, **a: {"name": n, **({"args": a} if a else {})}  # noqa: E731
BOARDS = {"원본": ROOT / "target/original/virtual-controller.html", "v2": ROOT / "target/clean_v2/virtual-controller.html"}


def run(browser, board, steps):
    v = Vccs(browser, board).open()
    toasts = []
    try:
        for s in steps:
            r = v.run(s)
            toasts += [t["text"] for t in r.get("toasts") or []]
        st = v.read_state()
    finally:
        v.close()
    return st, toasts


def dev(st, k):
    return next(d for d in st["internal"]["devices"] if d["id"] == k)


# (결함, 설명, 절차, 결함이 일어났는가를 판단하는 함수)
CASES = [
    ("K-04", "잠긴 카드에 영어 'Lock'", [S("select_card", dev_id=3), S("set_lock", on=True), S("apply")],
     lambda st, t: "Lock" in (st["screen"]["cards"].get("3") or st["screen"]["cards"].get(3) or "")),
    ("K-05", "오류 코드가 카드에 안 보임", [S("setup_error", dev_id=5, code="CH05")],
     lambda st, t: "CH05" not in (st["screen"]["cards"].get("5") or st["screen"]["cards"].get(5) or "")),
    ("K-06", "여러 대 선택 중 단위를 바꾸면 마지막 장비만 강조",
     [S("toggle_multi"), S("select_card", dev_id=2), S("select_card", dev_id=3), S("switch_unit", unit="F")],
     lambda st, t: sum("selected" in (st["screen"]["card_cls"].get(str(k)) or st["screen"]["card_cls"].get(k) or "") for k in (2, 3, 4)) < 3),
    ("K-09", "게이트웨이 끊김·복구 때 선택에서 장비가 빠짐",
     [S("toggle_multi"), S("select_card", dev_id=2), S("select_card", dev_id=3), S("setup_gateway", online=False), S("setup_gateway", online=True)],
     lambda st, t: sorted(st["internal"]["selected"]) != [2, 3, 4]),
    ("K-09", "선택이 빈 채 게이트웨이가 바뀌면 선택 목록에 장비가 아닌 값(null)이 들어감(2026-11-29 무작위 걷기에서 찾음)",
     [S("toggle_multi"), S("select_card", dev_id=4), S("setup_gateway", online=False)],
     lambda st, t: any(not isinstance(x, int) for x in st["internal"]["selected"])),
    ("K-12", "화씨 +1 뒤 −1이면 내부 온도가 처음과 다름",
     [S("switch_unit", unit="F"), S("select_card", dev_id=2), S("temp_up"), S("temp_down")],
     lambda st, t: abs(st["internal"]["pending"]["setTemp"] - 24) > 1e-6),
    ("K-13", "새로고침하면 화씨가 섭씨로 돌아감", [S("switch_unit", unit="F"), S("refresh")],
     lambda st, t: st["internal"]["unit"] != "F"),
    ("K-15", "이미 섭씨인데 °C를 누르면 전환 안내", [S("switch_unit", unit="C")],
     lambda st, t: any("전환 완료" in x for x in t)),
    ("K-16", "송풍·냉방을 함께 골라 온도만 올리면 모드가 바뀜",
     [S("select_card", dev_id=1), S("set_mode", mode="FAN"), S("apply"), S("select_card", dev_id=1), S("toggle_multi"),
      S("select_card", dev_id=2), S("temp_up"), S("apply")],
     lambda st, t: dev(st, 1)["mode"] != "FAN"),
    ("K-14", "잠긴 장비를 섞어 모드만 바꾸면 잠금이 풀림",
     [S("select_card", dev_id=3), S("set_lock", on=True), S("apply"), S("select_card", dev_id=3), S("toggle_multi"),
      S("select_card", dev_id=5), S("set_mode", mode="HEAT"), S("apply")],
     lambda st, t: dev(st, 3)["locked"] is not True),
    ("K-07", "바꾼 값 없이 적용하면 차단 안내(‘변경 없음’이어야 함)", [S("setup_error", dev_id=3, code="CH21"), S("apply")],
     lambda st, t: not t or "변경된 설정 항목이 없습니다" not in t[-1]),
    ("K-08", "막힌 이유가 둘(오류·잠금)인데 하나만 보임",
     [S("select_card", dev_id=5), S("set_lock", on=True), S("apply"), S("setup_error", dev_id=3, code="CH05"),
      S("toggle_multi"), S("select_card", dev_id=5), S("select_card", dev_id=7), S("set_power", on=True), S("apply")],
     lambda st, t: not t or not ("에러" in t[-1] and "LOCK" in t[-1])),
    ("K-03", "잠긴 장비에 잠금 해제만 되고 나머지가 막혔는데 '모두 성공' 안내",
     [S("select_card", dev_id=3), S("set_lock", on=True), S("apply"), S("select_card", dev_id=3), S("toggle_multi"),
      S("select_card", dev_id=5), S("set_lock", on=False), S("set_power", on=True), S("apply")],
     lambda st, t: not t or "성공적으로 적용" in t[-1]),
    ("K-10", "잠김·오류인 장비를 여러 대로 막으면 '잠금' 이유만",
     [S("select_card", dev_id=3), S("set_lock", on=True), S("apply"), S("setup_error", dev_id=3, code="CH05"),
      S("toggle_multi"), S("select_card", dev_id=6), S("set_lock", on=True), S("apply"),
      S("select_card", dev_id=6), S("select_card", dev_id=6), S("set_power", on=True), S("apply")],
     lambda st, t: not t or "에러" not in t[-1]),
    ("K-17", "보기 전용(VIEWER)으로 보다 새로고침하면 관리자(ADMIN)가 됨(예시 결정 5)",
     [S("setup_role", role="VIEWER"), S("refresh")], lambda st, t: st["internal"]["role"] != "VIEWER"),
]

# v2가 지켜야 할 동작(원본과 상관없이): 고치면서 생길 수 있는 구멍을 막는 확인
V2_MUST = [
    ("예시 결정 4", "패널 기준 장비가 잠기지 않았어도, 여러 대 중 잠긴 장비는 '잠금 해제'를 누르면 풀림",
     [S("select_card", dev_id=3), S("set_lock", on=True), S("apply"), S("select_card", dev_id=3), S("toggle_multi"),
      S("select_card", dev_id=5), S("set_lock", on=False), S("apply")],
     lambda st, t: dev(st, 3)["locked"] is False),
    ("예시 결정 4", "온도를 +1 했다가 −1 하고 적용하면 다른 장비 온도를 덮지 않음",
     [S("select_card", dev_id=2), S("temp_up"), S("temp_up"), S("apply"), S("select_card", dev_id=2), S("toggle_multi"),
      S("select_card", dev_id=5), S("temp_up"), S("temp_down"), S("set_fan", fan="HIGH"), S("apply")],
     lambda st, t: dev(st, 2)["setTemp"] == 26 and dev(st, 2)["fanSpeed"] == "HIGH"),
    ("Q17·예시 결정 4", "이미 풀린 오류 장비에 '잠금 해제'만 누르고 적용하면 '변경 없음'(바뀌는 장비가 없는 값은 요청이 아님, 2026-11-29)",
     [S("setup_error", dev_id=13, code="CH05"), S("select_card", dev_id=13), S("set_lock", on=False), S("apply")],
     lambda st, t: bool(t) and "변경된 설정 항목이 없습니다" in t[-1]),
    ("Q30", "송풍 장비와 냉방 장비를 함께 골라 전원만 켜면 둘 다 켜지고 모드는 그대로, 안내는 성공",
     [S("select_card", dev_id=15), S("set_mode", mode="FAN"), S("apply"), S("select_card", dev_id=15), S("toggle_multi"),
      S("select_card", dev_id=11), S("set_power", on=True), S("apply")],
     lambda st, t: dev(st, 15)["mode"] == "FAN" and dev(st, 11)["mode"] == "COOL" and dev(st, 15)["status"] == "OPERATION"
     and dev(st, 11)["status"] == "OPERATION" and bool(t) and "성공" in t[-1]),
    ("Q30", "권한을 바꿔도 누른 값은 남음(송풍 누름 → 권한 ADMIN → 적용 = 송풍)",
     [S("select_card", dev_id=8), S("set_mode", mode="FAN"), S("setup_role", role="ADMIN"), S("apply")],
     lambda st, t: dev(st, 8)["mode"] == "FAN"),
]


def main() -> int:
    bad = 0
    with sync_playwright() as p:
        b = p.chromium.launch()
        for kid, what, steps, happened in CASES:
            res = {}
            for name, board in BOARDS.items():
                st, t = run(b, board, steps)
                res[name] = happened(st, t)
            ok = res["원본"] and not res["v2"]
            bad += not ok
            print(f"{'됨' if ok else '확인 필요'} · {kid} {what}: 원본 {'일어남' if res['원본'] else '안 일어남'}, v2 {'일어남' if res['v2'] else '안 일어남'}")
        b.close()
    print(f"확인 {len(CASES)}개 중 '원본에서 일어나고 v2에서 안 일어남' {len(CASES) - bad}개")
    with sync_playwright() as p:
        b = p.chromium.launch()
        for kid, what, steps, ok_fn in V2_MUST:
            st, t = run(b, BOARDS["v2"], steps)
            ok = ok_fn(st, t)
            bad += not ok
            print(f"{'됨' if ok else '확인 필요'} · v2 동작({kid}) {what}")
        b.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
