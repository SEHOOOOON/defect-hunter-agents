"""어려운 엣지케이스용 시험 생성기(D-51): 조건 3개 조합, 비교 틀(두 길 비교), 상태를 보며 무작위로 길게 누르기.

원칙: AI는 방향, 코드는 양. 여기 있는 것은 모두 코드가 만듭니다(AI 없음).
- 결함 위치를 모르는 상태에서, 시험 분야의 일반 관점(조합, 같은 일 두 가지 방법, 순서 바꾸기, 반복, 왕복, 규모 경계)으로만 만들었습니다.
- 비교 틀은 '관계 가설'과 같은 모양을 냅니다({relation_id, hypothesis, heuristic, seq_a, seq_b, compare, expect}).
  어긋남의 판단은 'AI 함께'에서만 규칙 밖 검토(AI)가 합니다. 두 방식 모두 비교 틀의 각 단계는 감지기가 규칙으로 검사합니다.
- 탐색 설계관(AI)은 같은 틀을 이름·매개변수로 골라 '위험 가설'을 내고, 코드가 여러 개로 펼칩니다(expand_family).
"""
from __future__ import annotations

import itertools
import math
import random

from hunter.charters import REQUESTS, SINGLE, condition_charter

S = lambda name, **a: {"name": name, **({"args": a} if a else {})}  # noqa: E731
TEMPLATES = {
    "하나씩_한번에": "여러 대를 한 번에 적용한 결과 = 하나씩 따로 적용한 결과(조건·대수를 바꿔 가며)",
    "편집_순서": "적용 전에 바꾸는 값의 순서만 다르면 결과가 같아야 함",
    "선택_순서": "여러 대를 고르는 순서만 다르면 결과가 같아야 함",
    "새로고침_끼우기": "적용 뒤 새로고침을 끼워도 장비 값과 선택이 같아야 함",
    "게이트웨이_왕복": "게이트웨이가 끊겼다 돌아와도 장비 설정값(모드·온도·풍량·잠금)은 같아야 함",
    "권한_왕복": "권한을 VIEWER로 바꿨다 ADMIN으로 돌려도 적용 결과가 같아야 함",
    "단위_왕복": "적용 전에 °F·°C를 여러 번 오가도 적용 결과와 대기값이 같아야 함(누적 오차)",
    "반복_적용": "같은 장비에 여러 번 적용한 뒤 마지막 값을 적용한 결과 = 처음부터 그 값을 적용한 결과",
    "섞인_상태": "상태가 서로 다른 장비(모드·전원·온도·풍량)를 함께 골라 한 가지만 바꿔 적용한 결과 = 장비마다 따로 그 한 가지만 바꿔 적용한 결과",
}
MIXED = ("모드", "전원", "온도", "풍량")
CONDS = ("기본", "화씨", "오류", "잠금")
COND_TEMPLATES = ("하나씩_한번에", "편집_순서", "게이트웨이_왕복")  # condition 매개변수를 받는 틀
COND_LAYER = ("화씨+잠금", "화씨+오류", "잠금+오류", "잠금", "오류", "화씨", "기본")  # AI가 조건을 안 정한 위험 가설을 펼칠 때 돌려 쓰는 순서


def _devs(rnd: random.Random, n: int) -> list[int]:
    return rnd.sample([d for d in range(1, 17) if d != 4], n)  # 4번은 처음 선택된 장비라 피함(선택 해제 혼동 방지)


def _request(rnd: random.Random, k: int | None = None) -> list[dict]:
    """요청 1~2개(전원·모드·온도·풍량)."""
    pool = [lambda: [S("set_power", on=True)], lambda: [S("set_mode", mode=rnd.choice(["HEAT", "DRY", "AUTO", "FAN"]))],
            lambda: [S(rnd.choice(["temp_up", "temp_down"]))] * rnd.randint(1, 3),
            lambda: [S("set_fan", fan=rnd.choice(["MED", "HIGH", "AUTO"]))]]
    out = []
    for f in rnd.sample(pool, k or rnd.randint(1, 2)):
        out += f()
    return out


def _condition(cond: str, d: int, rnd: random.Random) -> list[dict]:
    """조건 준비. 끝나면 장비 d가 (단일 선택으로) 선택되어 있음. '화씨+잠금'처럼 겹친 조건은 화씨 → 잠금 → 오류 순으로 이어 붙임
    (오류가 먼저면 잠금 적용이 막히므로 오류를 끝에 둠)."""
    if "+" in cond:
        parts = [c for c in ("화씨", "잠금", "오류") if c in cond.split("+")]
        out = [S("switch_unit", unit="F")] if "화씨" in parts else []
        if "잠금" in parts:
            out += [S("select_card", dev_id=d), S("set_lock", on=True), S("apply")]
        if "오류" in parts:
            out += [S("setup_error", dev_id=d, code=rnd.choice(["CH05", "CH21"]))]
        if out and out[-1]["name"] == "switch_unit":
            out.append(S("select_card", dev_id=d))
        return out or [S("select_card", dev_id=d)]
    if cond == "화씨":
        return [S("switch_unit", unit="F"), S("select_card", dev_id=d)]
    if cond == "오류":
        return [S("setup_error", dev_id=d, code=rnd.choice(["CH05", "CH21"]))]
    if cond == "잠금":
        return [S("select_card", dev_id=d), S("set_lock", on=True), S("apply")]
    return [S("select_card", dev_id=d)]


def _mixed_setup(devs: list[int], kind: str, rnd: random.Random) -> list[dict]:
    """장비마다 kind 값을 서로 다르게 해 둠(마지막 장비는 처음 상태 그대로). 단일 선택으로 하나씩 적용."""
    out = []
    modes = ["FAN", "DRY", "HEAT", "AUTO"]
    fans = ["HIGH", "MED", "AUTO"]
    for i, d in enumerate(devs[:-1]):
        out.append(S("select_card", dev_id=d))
        if kind == "모드":
            out.append(S("set_mode", mode=modes[i % 4]))
        elif kind == "전원":
            out.append(S("set_power", on=True))
        elif kind == "온도":
            out += [S("temp_up" if i % 2 == 0 else "temp_down")] * (i + 1)
        else:
            out.append(S("set_fan", fan=fans[i % 3]))
        out.append(S("apply"))
    return out


def _single_request(kind: str, rnd: random.Random) -> list[dict]:
    """섞은 것과 다른 한 가지만 바꾸는 요청."""
    pool = {"모드": [S("temp_up")], "전원": [S("set_fan", fan="HIGH")], "온도": [S("set_mode", mode="HEAT")], "풍량": [S("temp_down")]}
    other = [S("set_power", on=True)] if kind != "전원" else [S("set_mode", mode="AUTO")]
    return rnd.choice([pool[kind], other])


def mixed(seed: int) -> list[dict]:
    """상태가 섞인 복수 선택 한 바퀴(두 방식 공통): 섞는 값 4종 × 요청 2종 × 패널 기준 장비(먼저 고름/나중에 고름) × 대수 2·4."""
    rnd = random.Random(30_000 + seed)
    out, n = [], 0
    for kind in MIXED:
        for _ in range(2):
            for ref_last in (True, False):
                for k in (2, 4):
                    n += 1
                    devs = _devs(rnd, k)
                    order = devs if ref_last else list(reversed(devs))  # 처음 상태 장비(devs[-1])를 나중에/먼저 고름
                    req = _single_request(kind, rnd)
                    steps = _mixed_setup(devs, kind, rnd) + [S("select_card", dev_id=order[0]), S("toggle_multi")] + \
                        [S("select_card", dev_id=x) for x in order[1:]] + req + [S("apply")]
                    out.append({"charter_id": f"CH-M{n:04d}", "goal": f"{kind} 값이 서로 다른 {k}대에 한 가지만 바꿔 적용(패널 기준 장비 {'나중' if ref_last else '먼저'})",
                                "cells": [f"섞인 {kind}"], "steps": steps})
    return out


def one(template: str, rnd: random.Random, rid: str, params: dict | None = None) -> dict:
    """틀 하나를 매개변수로 펼친 관계 하나."""
    p = dict(params or {})
    if template == "하나씩_한번에":
        n = int(p.get("n_devices") or rnd.choice([2, 3, 5, 7, 9]))
        cond = p.get("condition") or rnd.choice(CONDS)
        devs = _devs(rnd, max(2, min(n, 12)))
        req = _request(rnd)
        pre = _condition(cond, devs[0], rnd)
        together = pre + [S("toggle_multi")] + [S("select_card", dev_id=x) for x in devs[1:]] + req + [S("apply")]
        apart = list(pre)
        for i, x in enumerate(devs):
            apart += ([] if i == 0 else [S("select_card", dev_id=x)]) + req + [S("apply")]
        hyp, seq_a, seq_b, comp = f"{len(devs)}대({cond}) 한 번에 = 하나씩", together, apart, ["devices"]
    elif template == "편집_순서":
        d = _devs(rnd, 1)[0]
        cond = p.get("condition") or rnd.choice(CONDS)
        edits = [[S("set_power", on=True)], [S("set_mode", mode=rnd.choice(["HEAT", "AUTO"]))], [S("temp_up")] * rnd.randint(1, 2),
                 [S("set_fan", fan=rnd.choice(["MED", "HIGH"]))]]
        order = edits[:]
        rnd.shuffle(order)
        pre = _condition(cond, d, rnd)
        hyp = f"편집 순서만 다름({cond})"
        seq_a = pre + [s for e in edits for s in e] + [S("apply")]
        seq_b = pre + [s for e in order for s in e] + [S("apply")]
        comp = ["devices", "pending"]
    elif template == "선택_순서":
        devs = _devs(rnd, int(p.get("n_devices") or rnd.choice([3, 4])))
        prior_dev = rnd.choice(devs)
        prior = [S("select_card", dev_id=prior_dev), S("set_fan", fan="HIGH"), S("apply")] if p.get("prior", rnd.random() < 0.5) else []
        req = _request(rnd, 1)
        rev = list(reversed(devs))
        mk = lambda ds: prior + [S("select_card", dev_id=ds[0]), S("toggle_multi")] + [S("select_card", dev_id=x) for x in ds[1:]] + req + [S("apply")]
        hyp, seq_a, seq_b, comp = f"{len(devs)}대 고르는 순서만 다름{'(앞서 한 대 풍량 바꿈)' if prior else ''}", mk(devs), mk(rev), ["devices"]
    elif template == "새로고침_끼우기":
        devs = _devs(rnd, rnd.choice([1, 2, 3]))
        body = [S("select_card", dev_id=devs[0])] + ([S("toggle_multi")] + [S("select_card", dev_id=x) for x in devs[1:]] if len(devs) > 1 else [])
        body += _request(rnd) + [S("apply")]
        hyp, seq_a, seq_b, comp = "적용 뒤 새로고침 끼우기", body, body + [S("refresh")], ["devices", "selected"]
    elif template == "게이트웨이_왕복":
        devs = _devs(rnd, rnd.choice([1, 2]))
        cond = p.get("condition") or rnd.choice(["기본", "잠금", "오류"])
        body = _condition(cond, devs[0], rnd)
        for x in devs[1:]:
            body += [S("select_card", dev_id=x)]
        body += [S("set_mode", mode=rnd.choice(["HEAT", "DRY"])), S("set_fan", fan="HIGH"), S("apply")]
        hyp = f"게이트웨이 끊김·복구 끼우기({cond})"
        seq_a, seq_b, comp = body, body + [S("setup_gateway", online=False), S("setup_gateway", online=True)], ["settings"]
    elif template == "권한_왕복":
        d = _devs(rnd, 1)[0]
        req = _request(rnd)
        hyp = "권한 왕복 끼우기"
        seq_a = [S("select_card", dev_id=d)] + req + [S("apply")]
        seq_b = [S("setup_role", role="VIEWER"), S("setup_role", role="ADMIN"), S("select_card", dev_id=d)] + req + [S("apply")]
        comp = ["devices"]
    elif template == "단위_왕복":
        d = _devs(rnd, 1)[0]
        r = int(p.get("repeats") or rnd.choice([3, 6, 10]))
        edits = [S(rnd.choice(["temp_up", "temp_down"]))] * rnd.randint(1, 3)
        hyp = f"적용 전 단위 왕복 {r}번"
        seq_a = [S("select_card", dev_id=d)] + edits + [S("apply")]
        seq_b = [S("select_card", dev_id=d)] + edits + [S("switch_unit", unit=u) for _ in range(r) for u in ("F", "C")] + [S("apply")]
        comp = ["devices", "pending"]
    elif template == "반복_적용":
        d = _devs(rnd, 1)[0]
        r = int(p.get("repeats") or rnd.choice([2, 3, 5]))
        field = p.get("field") or rnd.choice(["fan", "mode", "temp"])
        def edit(i):
            if field == "fan":
                return [S("set_fan", fan=["LOW", "MED", "HIGH", "AUTO"][i % 4])]
            if field == "mode":
                return [S("set_mode", mode=["HEAT", "COOL", "AUTO", "DRY"][i % 4])]
            return [S("temp_up" if i % 2 == 0 else "temp_down")]
        last = edit(r)
        hyp = f"같은 장비에 {r}번 적용한 뒤 마지막 값"
        seq_a = [S("select_card", dev_id=d)] + last + [S("apply")]
        seq_b = [S("select_card", dev_id=d)] + [s for i in range(r) for s in edit(i) + [S("apply")]] + last + [S("apply")]
        comp = ["devices"] if field != "temp" else ["settings"]
        if field == "temp":  # 온도 반복은 값이 쌓이므로 마지막 비교 대신 '왕복' 꼴로 맞춤
            seq_b = [S("select_card", dev_id=d)] + [s for _ in range(r) for s in [S("temp_up"), S("apply"), S("temp_down"), S("apply")]] + last + [S("apply")]
    elif template == "섞인_상태":
        kind = p.get("mixed") or rnd.choice(MIXED)
        devs = _devs(rnd, int(p.get("n_devices") or rnd.choice([2, 3, 4])))
        ref_last = p.get("ref_last", rnd.random() < 0.5)
        order = devs if ref_last else list(reversed(devs))
        req = _single_request(kind, rnd)
        setup = _mixed_setup(devs, kind, rnd)
        together = setup + [S("select_card", dev_id=order[0]), S("toggle_multi")] + [S("select_card", dev_id=x) for x in order[1:]] + req + [S("apply")]
        apart = setup + [s for x in devs for s in [S("select_card", dev_id=x)] + req + [S("apply")]]
        hyp = f"{kind} 값이 서로 다른 {len(devs)}대에 한 가지만 바꿔 적용: 함께 = 따로(패널 기준 장비 {'나중' if ref_last else '먼저'})"
        seq_a, seq_b, comp = together, apart, ["devices"]
    else:
        raise ValueError(f"모르는 틀: {template}")
    return {"relation_id": rid, "hypothesis": f"[{template}] {hyp}", "heuristic": TEMPLATES[template],
            "seq_a": seq_a, "seq_b": seq_b, "compare": comp, "expect": "same", "probe": template}


def battery(seed: int, per_template: int = 3) -> list[dict]:
    """두 방식 공통의 비교 틀 묶음(틀마다 per_template개)."""
    rnd = random.Random(10_000 + seed)
    out = []
    for t in TEMPLATES:
        for k in range(per_template):
            out.append(one(t, rnd, f"PB-{t}-{k + 1}"))
    return out


def three_way(seed: int) -> list[dict]:
    """조건 3개 조합 한 바퀴: 잠금·오류·VIEWER·끊김·복수·화씨에서 셋씩(20가지) × 요청 6종."""
    rnd = random.Random(20_000 + seed)
    out, n = [], 0
    for combo in itertools.combinations(SINGLE, 3):
        for req in REQUESTS:
            n += 1
            ch = condition_charter(req, "+".join(combo), rnd, n)
            ch["charter_id"] = f"CH-T{n:04d}"
            out.append(ch)
    return out


def expand_family(fam: dict, rnd: random.Random, prefix: str) -> tuple[list[dict], list[dict]]:
    """AI 위험 가설 하나 → (차터들, 관계들). template이 '조합'이면 조건 2~4개를 겹친 차터, 그 밖은 비교 틀."""
    count = max(1, min(int(fam.get("count") or 5), 12))
    t = fam.get("template")
    params = fam.get("params") or {}
    if t == "조합":
        conds = [c for c in params.get("conditions", []) if c in SINGLE][:4]
        reqs = [r for r in params.get("requests", []) if r in REQUESTS] or list(REQUESTS)
        chs = []
        for k in range(count):
            ch = condition_charter(rnd.choice(reqs), "+".join(conds) if conds else "기본", rnd, k + 1)
            ch["charter_id"] = f"{prefix}-{k + 1}"
            ch["goal"] = f"{fam.get('hypothesis', '')} ({ch['goal']})"
            chs.append(ch)
        return chs, []
    from hunter import charters_v2
    if t in charters_v2.TEMPLATES:  # v2 비교 틀(2026-12-01): 매개변수 그대로 count개
        out = []
        for k in range(count):
            r = charters_v2.one(t, rnd, f"{prefix}-{k + 1}", params)
            r["hypothesis"] = f"{fam.get('hypothesis', '')} — {r['hypothesis']}"
            out.append(r)
        return [], out
    if t not in TEMPLATES:
        return [], []
    rels = []
    for k in range(count):
        p = dict(params)
        # AI는 방향, 코드는 양(2026-11-29): AI가 조건을 정하지 않았으면 코드가 겹친 조건부터 돌려 가며 펼침.
        # 원본 기록에서 AI가 짠 절차는 겹친 위험 조건이 평균 0.7~1.3개로 코드의 조건 3개 조합(2.4개)보다 적었음
        # (LLM은 평범한 흐름을 고르기 쉽다는 연구와 같음, docs/점검/자료조사_반복_20261129.md 2회차)
        if t in COND_TEMPLATES and not p.get("condition"):
            p["condition"] = COND_LAYER[k % len(COND_LAYER)]
        r = one(t, rnd, f"{prefix}-{k + 1}", p)
        if t not in COND_TEMPLATES and k % 2 == 1:  # 조건 칸이 없는 틀은 절반을 화씨에서 시작(두 길 모두 같은 앞부분)
            pre = [S("switch_unit", unit="F")]
            r["seq_a"], r["seq_b"] = pre + r["seq_a"], pre + r["seq_b"]
            r["hypothesis"] += " · 화씨에서 시작"
        r["hypothesis"] = f"{fam.get('hypothesis', '')} — {r['hypothesis']}"
        rels.append(r)
    return [], rels


def walk_step(state: dict | None, rnd: random.Random, seen, sig_fn) -> dict:
    """상태를 보며 무작위로 고른 다음 동작. 안 가 본 (상태, 동작) 쪽으로 기울입니다(덜 해 본 것일수록 가중치 큼).
    제품 상태가 이상해 계산이 멈추면 상태를 모르는 것으로 보고 고름(2026-11-29)."""
    try:
        return _walk_step(state, rnd, seen, sig_fn)
    except Exception:  # noqa: BLE001
        return _walk_step(None, rnd, seen, sig_fn)


def _walk_step(state: dict | None, rnd: random.Random, seen, sig_fn) -> dict:
    i = (state or {}).get("internal") or {}
    multi, online, unit = i.get("multi"), i.get("gateway_online", True), i.get("unit", "C")
    cands = [
        S("select_card", dev_id=rnd.randint(1, 16)), S("select_card", dev_id=rnd.randint(1, 16)), S("toggle_multi"),
        S("set_power", on=rnd.random() < 0.5), S("set_mode", mode=rnd.choice(["COOL", "HEAT", "FAN", "DRY", "AUTO"])),
        S("temp_up"), S("temp_down"), S("set_fan", fan=rnd.choice(["LOW", "MED", "HIGH", "AUTO"])),
        S("set_lock", on=rnd.random() < 0.5), S("apply"), S("apply"),
        S("switch_unit", unit="F" if unit == "C" else "C"), S("refresh"),
        S("setup_gateway", online=not online), S("setup_role", role=rnd.choice(["ADMIN", "VIEWER"])),
    ]
    if not multi:
        cands += [S("setup_error", dev_id=rnd.randint(1, 16), code=rnd.choice(["CH05", "CH21"])),
                  S("setup_clear_error", dev_id=rnd.randint(1, 16))]
    if "v2" in i:  # v2 판이면 v2 동작도 후보(2026-12-01). v1 판은 후보·난수 순서가 그대로
        from hunter import charters_v2
        cands += charters_v2.walk_cands(state, rnd)
    sig = sig_fn(state)
    w = [1.0 / (1 + seen[(sig, c["name"])]) for c in cands]
    # 화면에 꺼져 보이는 것(통신불가 덮개가 씌워진 카드, 꺼진 온도 버튼)은 1/10만 고름(2026-11-29): 누르면 3초씩 기다려
    # 실행마다 약 4분을 버렸음. 0으로 두지 않는 것은 '꺼져 보이는데 실제로는 눌리는' 결함도 가끔은 건드려 보려는 것
    scr = (state or {}).get("screen") or {}
    cls, pan = scr.get("card_cls") or {}, scr.get("panel") or {}
    for n, c in enumerate(cands):
        off = (c["name"] == "select_card" and "state-offline" in str(cls.get(str(c["args"]["dev_id"])) or cls.get(c["args"]["dev_id"]) or "")) or \
              (c["name"] == "temp_up" and pan.get("temp_up_disabled")) or (c["name"] == "temp_down" and pan.get("temp_down_disabled"))
        if off:
            w[n] *= 0.1
        # 2026-11-29(D-76): 장비를 고르지 않아 제어 판이 꺼져 있으면(panel.active가 False) 제어 판 동작은 고르지 않음.
        # 이때는 탐색 프로그램이 누르기 전에 '전제 조건 안 맞음'으로 넘겨(vccs._require_panel_active) 아무것도 시험하지 않고
        # 예산만 썼음(고친 판 7,000동작 두 번에서 무작위 구간의 약 23%, 'AI 호출'의 같은 구간은 2.4%). 위의 1/10과 달리 0인 것은
        # 실제로 눌러 보지 않아 '꺼져 보이는데 눌리는' 결함을 건드릴 수도 없기 때문
        if c["name"] in PANEL_ACTIONS_V2 and pan.get("active") is False:
            w[n] = 0.0
    return rnd.choices(cands, weights=w, k=1)[0]


# 제어 판(det-control-section)이 켜져 있어야만 누를 수 있는 동작(hunter/vccs.py의 _panel_click)
PANEL_ACTIONS = frozenset({"set_power", "set_mode", "temp_up", "temp_down", "set_fan", "set_lock", "apply"})
PANEL_ACTIONS_V2 = PANEL_ACTIONS | {"apply_nowait"}  # v2 판의 '기다리지 않고 적용'도 제어 판이 켜져 있어야 함(2026-12-01)


def state_sig(state: dict | None) -> tuple:
    """무작위 걷기용 상태 요약(덜 가 본 상태를 알아보는 데만 씀). 제품 상태가 이상해 계산이 멈추면 '이상한 상태'(2026-11-29)."""
    try:
        return _state_sig(state)
    except Exception as e:  # noqa: BLE001
        return (f"이상한 상태({type(e).__name__})",)


def _state_sig(state: dict | None) -> tuple:
    if not state:
        return ("시작",)
    i = state["internal"]
    devs = {d["id"]: d for d in i["devices"]}
    sel = [devs[k] for k in i["selected"] if k in devs]
    n = len(sel)
    t = i["pending"].get("setTemp")
    # 온도가 숫자가 아니면(NaN 등) 글자로 둠(2026-11-29: 반올림에서 멈추지 않게)
    rt = lambda x: round(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else str(x)  # noqa: E731
    mixed_sel = len({(d.get("mode"), d.get("status"), d.get("fanSpeed"), rt(d.get("setTemp") or 0)) for d in sel}) > 1
    base = (i["multi"], i["unit"], i["role"], i["gateway_online"], mixed_sel, 0 if n == 0 else 1 if n == 1 else 2 if n <= 3 else 3 if n <= 6 else 4,
            any(d.get("locked") for d in sel), any(d.get("errorCode") for d in sel), i["pending"].get("mode") in ("FAN", "DRY"),
            isinstance(t, (int, float)) and (t <= 17 or t >= 29))
    if "v2" in i:  # v2 판: 그룹·예약 수, 처리 중·재부팅·응답 없음, 필터(2026-12-01)
        from hunter import charters_v2
        base += charters_v2.walk_sig(state)
    return base
