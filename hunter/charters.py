"""기본 차터: 비교군 '코드만'(PLAN 8-2 가)이 쓰는 체계적 조합 차터와 1단계 한 줄 흐름 차터.

- AI 없이, 미리 정한 방식으로 '요청 종류 × 조건'을 차례로 만들고, 예산이 남으면 같은 틀을 장비·값만 바꿔 되풀이합니다.
- 씨앗(seed)이 같으면 같은 차터가 나옵니다(재실행 가능).
- 이 파일은 결함 위치를 모르는 상태에서 SRS의 기능 목록과 조건 목록만 보고 만든 것입니다(변형판·정답표를 보지 않음).
"""
from __future__ import annotations

import itertools
import random

SKELETON = {"charter_id": "CH-SKELETON", "goal": "설정 온도를 하한 너머까지 내려 본다(K-01 경로, 한 줄 흐름)",
            "cells": ["온도×기본"],
            "steps": [{"name": "select_card", "args": {"dev_id": 1}}] + [{"name": "temp_down"}] * 10 + [{"name": "apply"}]}

REQUESTS = ("전원", "모드", "온도", "풍량", "잠금", "변경 없음")
SINGLE = ("잠금", "오류", "VIEWER", "끊김", "복수", "화씨")
# 조건 1개와 2개 조합 모두(2-way). 결함 대부분이 조건 1~2개의 조합에서 나온다는 조합 시험 연구(Kuhn 외 2004)를 따름
CONDITIONS = ("기본",) + SINGLE + tuple("+".join(c) for c in itertools.combinations(SINGLE, 2))


def S(name: str, **args) -> dict:
    return {"name": name, **({"args": args} if args else {})}


def request_steps(req: str, rnd: random.Random) -> list[dict]:
    if req == "전원":
        return [S("set_power", on=True)]
    if req == "모드":
        return [S("set_mode", mode=rnd.choice(["HEAT", "FAN", "DRY", "AUTO"]))]
    if req == "온도":
        k = rnd.randint(1, 3)
        return [S(rnd.choice(["temp_up", "temp_down"]))] * k
    if req == "풍량":
        return [S("set_fan", fan=rnd.choice(["MED", "HIGH", "AUTO"]))]
    if req == "잠금":
        return [S("set_lock", on=rnd.choice([True, False]))]
    return []


def condition_charter(req: str, cond: str, rnd: random.Random, n: int) -> dict:
    devs = rnd.sample(range(1, 17), 3)
    d = devs[0]
    parts = set(cond.split("+"))
    pre, sel = [], []
    if "화씨" in parts:
        pre.append(S("switch_unit", unit="F"))
    if "잠금" in parts:
        pre += [S("select_card", dev_id=d), S("set_lock", on=True), S("apply")]
    if "오류" in parts:
        pre.append(S("setup_error", dev_id=d, code=rnd.choice(["CH05", "CH21"])))
    if "VIEWER" in parts:
        pre.append(S("setup_role", role="VIEWER"))
    if "복수" in parts:
        # 복수 선택을 켜도 지금 선택은 남습니다(처음 열면 4번, 준비 동작을 했으면 d). 이미 선택된 장비를 또 누르면 빠지므로 건너뜁니다.
        already = d if ("잠금" in parts or "오류" in parts) else 4
        sel = [S("toggle_multi")] + [S("select_card", dev_id=x) for x in devs if x != already]
    else:
        sel = [S("select_card", dev_id=d)]
    post = []
    if "끊김" in parts:
        post.append(S("setup_gateway", online=False))  # 선택한 뒤 끊음(끊긴 동안 카드는 눌리지 않음)
    req_steps = request_steps(req, rnd)
    if req == "잠금" and "잠금" in parts:
        req_steps = [S("set_lock", on=False)]  # 잠긴 장비에는 잠금 해제를 요청
    steps = pre + sel + post + req_steps + [S("apply")]
    return {"charter_id": f"CH-C{n:04d}", "goal": f"{req} 요청 × {cond}", "cells": [f"{req}×{c}" for c in parts], "steps": steps}


def sequence_charters(rnd: random.Random, n0: int) -> list[dict]:
    d, e, f = rnd.sample(range(1, 17), 3)
    seqs = [
        ("온도 하한 너머", [S("select_card", dev_id=d)] + [S("temp_down")] * 10 + [S("apply")]),
        ("온도 상한 너머", [S("select_card", dev_id=d)] + [S("temp_up")] * 8 + [S("apply")]),
        ("FAN·DRY를 거친 뒤 설정 온도 유지", [S("select_card", dev_id=d), S("temp_up"), S("temp_up"), S("apply"),
                                    S("set_mode", mode=rnd.choice(["FAN", "DRY"])), S("apply"),
                                    S("set_mode", mode=rnd.choice(["COOL", "HEAT", "AUTO"])), S("apply")]),
        ("화씨 ±1 뒤 섭씨로", [S("switch_unit", unit="F"), S("select_card", dev_id=d), S("temp_up"), S("temp_up"), S("apply"),
                          S("temp_down"), S("apply"), S("switch_unit", unit="C")]),
        ("화씨 범위 끝", [S("switch_unit", unit="F"), S("select_card", dev_id=d)] + [S("temp_down")] * 16 + [S("apply")]),
        ("새로고침 뒤 유지", [S("select_card", dev_id=d), S("set_power", on=True), S("set_mode", mode="HEAT"), S("apply"),
                        S("toggle_multi"), S("select_card", dev_id=e), S("refresh")]),
        ("게이트웨이 끊김·복구 뒤 값", [S("select_card", dev_id=d), S("set_mode", mode="DRY"), S("set_fan", fan="HIGH"),
                              S("set_lock", on=True), S("apply"), S("setup_error", dev_id=e, code="CH21"),
                              S("setup_gateway", online=False), S("setup_gateway", online=True)]),
        ("오류 넣기·해제", [S("setup_error", dev_id=d, code="CH05"), S("setup_clear_error", dev_id=d),
                       S("set_power", on=True), S("apply")]),
        ("복수 선택 해제 뒤 적용", [S("toggle_multi"), S("select_card", dev_id=d), S("select_card", dev_id=e),
                            S("select_card", dev_id=d), S("set_fan", fan="MED"), S("apply")]),
        ("복수 선택 켰다 끄기", [S("toggle_multi"), S("select_card", dev_id=d), S("select_card", dev_id=e), S("toggle_multi"),
                          S("select_card", dev_id=f), S("set_power", on=True), S("apply")]),
        ("편집만 하고 다른 장비 선택", [S("select_card", dev_id=d), S("set_mode", mode="HEAT"), S("temp_up"),
                               S("select_card", dev_id=e), S("apply")]),
        ("게이트웨이 끊긴 동안 복수 선택", [S("toggle_multi"), S("select_card", dev_id=d), S("select_card", dev_id=e),
                                  S("setup_gateway", online=False), S("setup_gateway", online=True), S("apply")]),
    ]
    return [{"charter_id": f"CH-S{n0 + i:04d}", "goal": g, "cells": [], "steps": st} for i, (g, st) in enumerate(seqs)]


def systematic(seed: int = 0, rounds: int = 20) -> list[dict]:
    """요청 6종 × 조건 22종(없음 1, 1개 6, 2개 조합 15) + 순서 차터 12개를 한 바퀴로, 장비·값을 바꿔 rounds바퀴까지 만듭니다(예산에서 끊김)."""
    rnd = random.Random(seed)
    out, n = [], 0
    for _ in range(rounds):
        for cond in CONDITIONS:
            for req in REQUESTS:
                n += 1
                out.append(condition_charter(req, cond, rnd, n))
        out += sequence_charters(rnd, n + 1)
        n += 12
    return out
