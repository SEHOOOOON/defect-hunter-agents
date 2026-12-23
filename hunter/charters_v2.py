"""v2 판 탐색용 시험 만들기(2026-12-01): 두 방식 공통 앞부분·무작위 걷기·비교 틀에 v2 기능을 넣습니다.

원칙은 v1과 같음: 결함 위치를 모르는 상태에서 v2 요구사항(docs/v2/02_PRODUCT_SRS_v2.md)의 기능 목록과 조건 목록만 보고 만듦.
- 'v2 기능 × 조건' 표(16 × 9 = 144칸)를 한 바퀴 돌고, 손으로 정한 순서 시험 몇 개를 더함.
- 시험 도구 중 '하네스 전용'(장비 수·성능 측정·초기화, D-96)은 쓰지 않음. 현장 리모컨·실내 온도·재부팅·응답 없음·통신·시계만 씀.
- 씨앗(seed)이 같으면 같은 시험이 나옵니다.
"""
from __future__ import annotations

import random
import re

S = lambda _act, **a: {"name": _act, **({"args": a} if a else {})}  # noqa: E731 — 인자에 name이 있어 동작 이름은 _act

FEATURES = ("그룹 만들기", "그룹 지우기", "현황 칸 고르기", "빠른 전원", "건물 전체 끄기", "상태 필터", "예약 실행", "예약 켜기·지우기",
            "이력 거르기", "API 읽기", "API 바꾸기", "현장 리모컨", "재부팅", "응답 없음", "실내 온도", "처리 중 겹치기")
CONDS = ("기본", "잠금", "오류", "VIEWER", "끊김", "화씨", "처리 중", "재부팅 중", "응답 없음")
CELLS = [f"{f}×{c}" for f in FEATURES for c in CONDS]
GROUP_NAMES = ("회의실", "사무실", "로비")
MODES = ("COOL", "HEAT", "FAN", "DRY", "AUTO")
FANS = ("LOW", "MED", "HIGH", "AUTO")

# 동작 → 기능(탐색 범위 칸을 세는 데만 씀)
ACTION_FEATURE = {"group_create": "그룹 만들기", "group_delete": "그룹 지우기", "pick_state": "현황 칸 고르기", "quick_power": "빠른 전원",
                  "building_off": "건물 전체 끄기", "state_filter": "상태 필터", "schedule_toggle": "예약 켜기·지우기",
                  "schedule_delete": "예약 켜기·지우기", "hist_filter": "이력 거르기", "local_temp": "현장 리모컨",
                  "local_power": "현장 리모컨", "reboot": "재부팅", "set_fail": "응답 없음", "room_temp": "실내 온도",
                  "apply_nowait": "처리 중 겹치기"}


# ── 동작 인자 검사(탐색 설계관이 낸 단계도 이것으로 거름) ──
def _int(v, lo, hi) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _set_ok(s) -> bool:
    if not isinstance(s, dict) or not s or not set(s) <= {"status", "mode", "setTemp", "fanSpeed", "locked"}:
        return False
    return (s.get("status", "STOP") in ("OPERATION", "STOP") and s.get("mode", "COOL") in MODES and s.get("fanSpeed", "LOW") in FANS
            and isinstance(s.get("locked", False), bool) and (("setTemp" not in s) or (isinstance(s["setTemp"], (int, float)) and not isinstance(s["setTemp"], bool))))


CHECK = {
    "apply_nowait": lambda a: a == {},
    "group_create": lambda a: set(a) == {"name", "dev_ids"} and isinstance(a["name"], str) and len(a["name"]) <= 20
    and isinstance(a["dev_ids"], list) and len(a["dev_ids"]) <= 16 and all(_int(x, 1, 16) for x in a["dev_ids"]),
    "group_delete": lambda a: set(a) == {"name"} and isinstance(a["name"], str),
    "pick_state": lambda a: set(a) == {"key", "state"} and isinstance(a["key"], str) and re.fullmatch(r"ALL|NG|G:.{1,20}", a["key"]) is not None
    and a["state"] in ("run", "stop", "off", "err"),
    "quick_power": lambda a: set(a) == {"key", "on"} and isinstance(a["on"], bool) and isinstance(a["key"], str)
    and re.fullmatch(r"ALL|NG|G:.{1,20}", a["key"]) is not None and not (a["key"] == "ALL" and not a["on"]),
    "building_off": lambda a: a == {},
    "state_filter": lambda a: set(a) == {"value"} and a["value"] in ("", "run", "stop", "err", "off", "locked", "busy", "noresp"),
    "schedule_create": lambda a: set(a) == {"name", "days", "time_", "target", "set_", "dev_ids"} and isinstance(a["name"], str)
    and isinstance(a["days"], list) and all(_int(x, 0, 6) for x in a["days"]) and isinstance(a["time_"], str)
    and re.fullmatch(r"\d\d:\d\d", a["time_"]) is not None and isinstance(a["target"], str)
    and re.fullmatch(r"ALL|DEV|G:.{1,20}", a["target"]) is not None and _set_ok(a["set_"])
    and isinstance(a["dev_ids"], list) and all(_int(x, 1, 16) for x in a["dev_ids"]),
    "schedule_toggle": lambda a: set(a) == {"no"} and _int(a["no"], 1, 99),
    "schedule_delete": lambda a: set(a) == {"no"} and _int(a["no"], 1, 99),
    "api": lambda a: set(a) == {"method", "path", "body", "role"} and a["method"] in ("GET", "POST", "PATCH", "PUT", "DELETE")
    and isinstance(a["path"], str) and a["path"].startswith("/api/") and a["role"] in (None, "ADMIN", "VIEWER")
    and (a["body"] is None or isinstance(a["body"], (dict, list))),
    "hist_filter": lambda a: set(a) == {"type_", "device"} and a["type_"] in ("", "제어", "예약", "알람", "현장", "통신", "접속")
    and isinstance(a["device"], str) and re.fullmatch(r"(IDU-(0\d|1[0-5]))?", a["device"]) is not None,
    "local_temp": lambda a: set(a) == {"dev_id", "delta"} and _int(a["dev_id"], 1, 16) and _int(a["delta"], -2, 2) and a["delta"] != 0,
    "local_power": lambda a: set(a) == {"dev_id", "on"} and _int(a["dev_id"], 1, 16) and isinstance(a["on"], bool),
    "room_temp": lambda a: set(a) == {"dev_id", "delta"} and _int(a["dev_id"], 1, 16) and a["delta"] in (-1, 1),
    "reboot": lambda a: set(a) == {"dev_id"} and _int(a["dev_id"], 1, 16),
    "set_fail": lambda a: set(a) == {"dev_id", "on"} and _int(a["dev_id"], 1, 16) and isinstance(a["on"], bool),
    "clock_advance": lambda a: set(a) == {"minutes"} and _int(a["minutes"], 1, 1500),
    "clock_set": lambda a: set(a) == {"day", "time_"} and _int(a["day"], 0, 6) and isinstance(a["time_"], str)
    and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", a["time_"]) is not None,
    "wait": lambda a: set(a) == {"ms"} and _int(a["ms"], 0, 3000),
}


def check_args(name: str, args: dict) -> bool:
    try:
        return bool(CHECK[name](args))
    except Exception:  # noqa: BLE001 — 모양이 이상한 인자는 버림
        return False


# ── 탐색 범위 칸(v2 기능 × 조건) ──
def cells_of(rec: dict) -> list[str]:
    """이 단계가 채운 'v2 기능 × 조건' 칸. 조건은 누르기 직전 상태에서 읽음."""
    if not rec.get("ok") or not rec.get("before"):
        return []
    b = rec["before"]["internal"]
    v = b.get("v2") or {}
    name, args = rec["action"]["name"], rec["action"].get("args", {}) or {}
    feat = ACTION_FEATURE.get(name)
    if name == "api":
        feat = "API 읽기" if args.get("method") == "GET" else "API 바꾸기"
    if name in ("clock_advance", "clock_set") and v.get("schedules"):
        feat = "예약 실행"
    if not feat:
        return []
    devs = b["devices"]
    conds = [c for c, on in (("잠금", any(d["locked"] for d in devs)), ("오류", any(d.get("errorCode") for d in devs)),
                             ("VIEWER", b["role"] == "VIEWER" or args.get("role") == "VIEWER"), ("끊김", not b["gateway_online"]),
                             ("화씨", b["unit"] == "F"), ("처리 중", bool(v.get("processing"))), ("재부팅 중", bool(v.get("rebooting"))),
                             # 응답 없음: 표시(no_response)는 명령을 보낸 뒤에야 생겨서, 시험 도구로 걸어 둔 장비(fail_set)도 봄(2026-12-03)
                             ("응답 없음", bool(v.get("no_response")) or bool(v.get("fail_set")))) if on] or ["기본"]
    return [f"{feat}×{c}" for c in conds]


# ── 공통 앞부분: v2 기능 × 조건 한 바퀴 ──
def _prep(cond: str, d: int, rnd: random.Random) -> tuple[list[dict], list[dict]]:
    """(앞 준비, 기능 바로 앞에 끼울 것). 화씨는 맨 앞, VIEWER·끊김은 준비가 다 끝난 뒤(잠금 적용 등이 막히지 않게)."""
    if cond == "화씨":
        return [S("switch_unit", unit="F")], []
    if cond == "잠금":
        return [S("select_card", dev_id=d), S("set_lock", on=True), S("apply")], []
    if cond == "오류":
        return [S("setup_error", dev_id=d, code=rnd.choice(["CH05", "CH21"]))], []
    if cond == "VIEWER":
        return [], [S("setup_role", role="VIEWER")]
    if cond == "끊김":
        return [], [S("setup_gateway", online=False)]
    if cond == "처리 중":
        return [], [S("select_card", dev_id=d), S("set_power", on=True), S("apply_nowait")]
    if cond == "재부팅 중":
        return [], [S("reboot", dev_id=d)]
    if cond == "응답 없음":
        return [S("set_fail", dev_id=d, on=True)], []
    return [], []


def _set(rnd: random.Random, unit: str = "C") -> dict:
    pool = [("status", rnd.choice(["OPERATION", "STOP"])), ("mode", rnd.choice(MODES)),
            ("setTemp", rnd.choice([18, 22, 26, 30]) if unit == "C" else rnd.choice([64, 72, 79, 86])),
            ("fanSpeed", rnd.choice(FANS)), ("locked", rnd.choice([True, False]))]
    return dict(rnd.sample(pool, rnd.randint(1, 3)))


def _feature(feat: str, d: int, e: int, rnd: random.Random, unit: str, pre_group: bool) -> tuple[list[dict], list[dict]]:
    """(조건 준비보다 먼저 할 것, 기능 동작). 그룹·예약처럼 '있어야 하는 것'은 조건을 걸기 전에 만들어 둠."""
    g = rnd.choice(GROUP_NAMES)
    mk = [S("group_create", name=g, dev_ids=[d, e])]
    if feat == "그룹 만들기":
        name = rnd.choice([g, g, f" {g} ", "열두자를넘는아주긴그룹이름", ""])
        return ([S("group_create", name=g, dev_ids=[e])] if rnd.random() < 0.3 else []), [S("group_create", name=name, dev_ids=[d, e])]
    if feat == "그룹 지우기":
        return mk, [S("group_delete", name=g)]
    if feat == "현황 칸 고르기":
        key = rnd.choice(["ALL", f"G:{g}", "NG"])
        return (mk if key != "ALL" else []), [S("pick_state", key=key, state=rnd.choice(["run", "stop", "err", "off"])),
                                              S("set_fan", fan=rnd.choice(["MED", "HIGH"])), S("apply")]
    if feat == "빠른 전원":
        key = rnd.choice([f"G:{g}", "NG", "ALL"])
        return (mk if key != "ALL" else []), [S("quick_power", key=key, on=True if key == "ALL" else rnd.random() < 0.6)]
    if feat == "건물 전체 끄기":
        return [S("quick_power", key="ALL", on=True)], [S("building_off")]
    if feat == "상태 필터":
        return [], [S("state_filter", value=rnd.choice(["run", "stop", "err", "off", "locked", "busy", "noresp"]))]
    if feat == "예약 실행":
        tgt = rnd.choice(["ALL", "DEV", f"G:{g}"])
        return ((mk if tgt.startswith("G:") else []) + [S("clock_set", day=1, time_="07:55"),
                S("schedule_create", name="예약", days=[1], time_="08:00", target=tgt, set_=_set(rnd, unit), dev_ids=[d] if tgt == "DEV" else [])]), \
            [S("clock_advance", minutes=10)]
    if feat == "예약 켜기·지우기":
        return [S("schedule_create", name="예약", days=[rnd.randint(0, 6)], time_="09:00", target="ALL", set_=_set(rnd, unit), dev_ids=[])], \
            [S("schedule_toggle", no=1), S("schedule_delete", no=1)]
    if feat == "이력 거르기":
        return [S("select_card", dev_id=d), S("set_power", on=True), S("apply")], \
            [S("hist_filter", type_=rnd.choice(["", "제어", "현장", "통신"]), device=rnd.choice(["", f"IDU-{d - 1:02d}"]))]
    if feat == "API 읽기":
        path = rnd.choice(["/api/devices", "/api/devices?unit=F", f"/api/devices/{d}", "/api/status", "/api/groups", "/api/schedules",
                           f"/api/devices?group={g}", "/api/devices?unit=K", "/api/devices/99"])
        return (mk if "group=" in path else []), [S("api", method="GET", path=path, body=None, role=None)]
    if feat == "API 바꾸기":
        ch = rnd.choice([
            S("api", method="PATCH", path=f"/api/devices/{d}", body=_set(rnd), role=None),
            S("api", method="POST", path="/api/commands", body={"deviceIds": [d, e], "set": _set(rnd)}, role=None),
            S("api", method="POST", path="/api/commands", body={"target": "ALL", "set": {"status": "STOP"}, "emergency": True}, role=None),
            S("api", method="POST", path="/api/groups", body={"name": g, "deviceIds": [d]}, role=None),
            S("api", method="POST", path="/api/schedules", body={"name": "예약", "days": [1], "time": "08:05", "set": _set(rnd), "target": "ALL"}, role=None),
            S("api", method="PATCH", path=f"/api/devices/{d}", body={"setTemp": rnd.choice([15, 31, 22.5, "24"])}, role=None),
        ])
        return [], [ch]
    if feat == "현장 리모컨":
        return [], [rnd.choice([S("local_temp", dev_id=d, delta=rnd.choice([-2, -1, 1, 2])), S("local_power", dev_id=d, on=rnd.random() < 0.6)])]
    if feat == "재부팅":
        return [S("select_card", dev_id=d), S("set_power", on=True), S("apply")], [S("reboot", dev_id=d), S("wait", ms=2200)]
    if feat == "응답 없음":
        return [], [S("set_fail", dev_id=d, on=True), S("select_card", dev_id=d), S("set_mode", mode="HEAT"), S("apply"),
                    S("set_fail", dev_id=d, on=False)]
    if feat == "실내 온도":
        return [], [S("room_temp", dev_id=d, delta=rnd.choice([-1, 1]))]
    if feat == "처리 중 겹치기":
        return [], [S("select_card", dev_id=d), S("set_power", on=True), S("apply_nowait"),
                    rnd.choice([S("building_off"), S("api", method="PATCH", path=f"/api/devices/{d}", body={"mode": "HEAT"}, role=None),
                                S("local_power", dev_id=d, on=False), S("refresh")])]
    raise ValueError(feat)


def systematic(seed: int = 0) -> list[dict]:
    """v2 기능 16 × 조건 9 한 바퀴(144개)."""
    rnd = random.Random(40_000 + seed)
    out, n = [], 0
    for feat in FEATURES:
        for cond in CONDS:
            n += 1
            d, e = rnd.sample([x for x in range(1, 17) if x != 4], 2)
            unit = "F" if cond == "화씨" else "C"
            pre_f, body = _feature(feat, d, e, rnd, unit, True)
            pre_c, just_before = _prep(cond, d, rnd)
            # 화씨는 예약 입력(화면 단위)보다 먼저 바꿔야 함
            steps = (pre_c + pre_f) if cond == "화씨" else (pre_f + pre_c)
            out.append({"charter_id": f"CH-V{n:04d}", "goal": f"{feat} × {cond}", "cells": [f"{feat}×{cond}"],
                        "steps": steps + just_before + body})
    return out


def sequences(seed: int = 0) -> list[dict]:
    """손으로 정한 v2 순서 시험(한 바퀴). 일반 시험 관점(경계·순서·왕복·겹침)으로만 만듦."""
    rnd = random.Random(41_000 + seed)
    d, e, f = rnd.sample([x for x in range(1, 17) if x != 4], 3)
    seqs = [
        ("자정 넘는 예약(일요일 23:55 → 월요일)", [S("schedule_create", name="밤", days=[1], time_="00:00", target="ALL", set_={"status": "STOP"}, dev_ids=[]),
                                         S("clock_set", day=0, time_="23:55"), S("clock_advance", minutes=10)]),
        ("같은 분 예약 둘(먼저 만든 것 → 나중 것)", [S("schedule_create", name="첫째", days=[1], time_="08:05", target="DEV", set_={"mode": "HEAT"}, dev_ids=[d]),
                                       S("schedule_create", name="둘째", days=[1], time_="08:05", target="DEV", set_={"mode": "DRY"}, dev_ids=[d]),
                                       S("clock_advance", minutes=10)]),
        ("그룹 예약 뒤 그룹 지우기", [S("group_create", name="회의실", dev_ids=[d, e]),
                           S("schedule_create", name="회의", days=[1], time_="09:00", target="G:회의실", set_={"status": "OPERATION"}, dev_ids=[]),
                           S("group_delete", name="회의실"), S("clock_advance", minutes=70)]),
        ("재부팅 중 예약 시각", [S("schedule_create", name="재부팅", days=[1], time_="08:01", target="DEV", set_={"setTemp": 20}, dev_ids=[d]),
                         S("reboot", dev_id=d), S("clock_advance", minutes=2), S("wait", ms=2200)]),
        ("처리 중 건물 전체 끄기", [S("toggle_multi"), S("select_card", dev_id=d), S("select_card", dev_id=e), S("set_power", on=True),
                            S("apply_nowait"), S("building_off")]),
        ("API로 잠근 뒤 화면 적용", [S("api", method="PATCH", path=f"/api/devices/{d}", body={"locked": True}, role=None), S("select_card", dev_id=d),
                            S("set_mode", mode="HEAT"), S("apply")]),
        ("화씨에서 API 읽기·쓰기", [S("switch_unit", unit="F"), S("api", method="PATCH", path=f"/api/devices/{d}", body={"setTemp": 80}, role=None),   # °F로 착각한 값: API는 늘 °C라 거절해야 함
                            S("api", method="POST", path="/api/commands", body={"deviceIds": [e], "set": {"setTemp": 80}}, role=None),
                            S("api", method="POST", path="/api/schedules", body={"name": "화씨", "days": [1], "time": "08:05", "set": {"setTemp": 80}, "target": "ALL"}, role=None),
                            S("api", method="PATCH", path=f"/api/devices/{d}", body={"setTemp": 26}, role=None),
                            S("api", method="GET", path=f"/api/devices/{d}?unit=F", body=None, role=None), S("select_card", dev_id=d)]),
        ("현장 리모컨 뒤 새로고침", [S("local_temp", dev_id=d, delta=2), S("local_power", dev_id=d, on=True), S("refresh")]),
        ("응답 없음 장비 섞어 적용", [S("set_fail", dev_id=e, on=True), S("toggle_multi"), S("select_card", dev_id=d), S("select_card", dev_id=e),
                              S("set_fan", fan="HIGH"), S("apply"), S("set_fail", dev_id=e, on=False)]),
        ("통신 끊긴 동안 예약 시각", [S("schedule_create", name="끊김", days=[1], time_="08:02", target="ALL", set_={"fanSpeed": "HIGH"}, dev_ids=[]),
                              S("setup_gateway", online=False), S("clock_advance", minutes=5), S("setup_gateway", online=True)]),
        ("필터 걸고 현황 칸 고르기", [S("state_filter", value="stop"), S("pick_state", key="ALL", state="stop"), S("set_power", on=True), S("apply")]),
        ("그룹 이름 다시 쓰기(지운 이름)", [S("group_create", name="로비", dev_ids=[d]), S("group_delete", name="로비"), S("group_create", name="로비", dev_ids=[e])]),
        ("시각 크게 넘기기(하루 넘음)", [S("schedule_create", name="매일", days=list(range(7)), time_="08:30", target="ALL", set_={"mode": "FAN"}, dev_ids=[]),
                                S("clock_advance", minutes=1500)]),
        ("보기 전용으로 API 쓰기", [S("api", method="PATCH", path=f"/api/devices/{d}", body={"status": "OPERATION"}, role="VIEWER"),
                            S("api", method="POST", path="/api/groups", body={"name": "보기", "deviceIds": [f]}, role="VIEWER")]),
        ("재부팅 뒤 운전 유지", [S("select_card", dev_id=d), S("set_power", on=True), S("set_mode", mode="HEAT"), S("apply"), S("reboot", dev_id=d),
                         S("wait", ms=2200), S("refresh")]),
        # 명령 → 처리 중 사건 → 확인(2026-12-03, 사용자 결정): 처리 도중 통신 끊김·고장·새로고침·응답 없음 판정이 실제로 쓰이게
        ("처리 중 통신 끊김(3대)", [S("select_card", dev_id=d), S("toggle_multi"), S("select_card", dev_id=e), S("select_card", dev_id=f),
                            S("set_mode", mode="HEAT"), S("set_fan", fan="HIGH"), S("apply_nowait"), S("setup_gateway", online=False),
                            S("setup_gateway", online=True)]),
        ("처리 중 고장", [S("select_card", dev_id=d), S("set_fan", fan="HIGH"), S("apply_nowait"), S("setup_error", dev_id=d, code="CH05")]),
        ("처리 중 새로고침(2대)", [S("select_card", dev_id=d), S("toggle_multi"), S("select_card", dev_id=e), S("set_power", on=True),
                            S("apply_nowait"), S("refresh")]),
        ("응답 없는 장비 섞인 API 명령 → 조회", [S("set_fail", dev_id=e, on=True),
                                       S("api", method="POST", path="/api/commands", body={"deviceIds": [d, e], "set": {"fanSpeed": "HIGH"}}, role=None),
                                       S("set_fail", dev_id=e, on=False)]),
    ]
    return [{"charter_id": f"CH-VS{i + 1:03d}", "goal": g, "cells": [], "steps": st} for i, (g, st) in enumerate(seqs)]


# ── 무작위 걷기 후보(v2 판일 때 v1 후보에 더함) ──
def walk_cands(state: dict | None, rnd: random.Random) -> list[dict]:
    i = (state or {}).get("internal") or {}
    v = i.get("v2") or {}
    groups = [g["name"] for g in v.get("groups", [])]
    schs = [s["no"] for s in v.get("schedules", [])]
    unit = i.get("unit", "C")
    dev = lambda: rnd.randint(1, 16)  # noqa: E731
    keys = ["ALL"] + (["NG"] + [f"G:{g}" for g in groups] if groups else [])   # 그룹이 없으면 현황판에 그룹 밖 열이 없음(못 누름 낭비, 2026-12-01)
    out = [
        S("apply_nowait"),
        S("group_create", name=rnd.choice(GROUP_NAMES), dev_ids=rnd.sample(range(1, 17), rnd.randint(1, 3))),
        S("pick_state", key=rnd.choice(keys), state=rnd.choice(["run", "stop", "off", "err"])),
        S("quick_power", key=rnd.choice(keys[1:]), on=rnd.random() < 0.5) if groups else S("quick_power", key="ALL", on=True),
        S("building_off"),
        S("state_filter", value=rnd.choice(["", "", "run", "stop", "err", "off", "locked", "busy", "noresp"])),
        S("schedule_create", name=rnd.choice(["아침", "점심", "저녁"]), days=[v.get("clock", {}).get("day", 1)],
          time_=rnd.choice(["08:05", "08:30", "09:00"]), target=rnd.choice(["ALL", "DEV"] + [f"G:{g}" for g in groups]),
          set_=_set(rnd, unit), dev_ids=rnd.sample(range(1, 17), rnd.randint(1, 2))),
        S("clock_advance", minutes=rnd.choice([1, 5, 30, 90])),
        S("hist_filter", type_=rnd.choice(["", "제어", "예약", "현장", "통신"]), device=rnd.choice(["", f"IDU-{dev() - 1:02d}"])),
        S("api", method="GET", path=rnd.choice(["/api/devices", "/api/devices?unit=F", "/api/status", "/api/groups", "/api/schedules"]), body=None, role=None),
        S("api", method="PATCH", path=f"/api/devices/{dev()}", body=_set(rnd), role=rnd.choice([None, None, "VIEWER"])),
        S("api", method="POST", path="/api/commands", body={"deviceIds": rnd.sample(range(1, 17), rnd.randint(1, 3)), "set": _set(rnd)}, role=None),
        S("local_temp", dev_id=dev(), delta=rnd.choice([-2, -1, 1, 2])), S("local_power", dev_id=dev(), on=rnd.random() < 0.5),
        S("room_temp", dev_id=dev(), delta=rnd.choice([-1, 1])), S("reboot", dev_id=dev()), S("set_fail", dev_id=dev(), on=rnd.random() < 0.4),
        S("wait", ms=2200),
    ]
    if groups:
        out.append(S("group_delete", name=rnd.choice(groups)))
    if schs:
        out += [S("schedule_toggle", no=rnd.choice(schs)), S("schedule_delete", no=rnd.choice(schs))]
    return out


def walk_sig(state: dict | None) -> tuple:
    """걷기 상태 요약의 v2 부분(덜 가 본 상태를 알아보는 데만 씀)."""
    v = ((state or {}).get("internal") or {}).get("v2") or {}
    return (min(len(v.get("groups", [])), 2), min(len(v.get("schedules", [])), 2), bool(v.get("processing")), bool(v.get("rebooting")),
            bool(v.get("no_response")), bool(v.get("state_filter")))


# ── 비교 틀(두 길 비교) v2 ──
TEMPLATES = {
    "API_화면": "같은 변경을 화면 적용으로 한 결과 = API로 한 결과(장비 값)",
    "빠른전원_고르기": "그룹 빠른 켜기·끄기 결과 = 그 그룹 장비를 골라 전원만 바꿔 적용한 결과",
    "예약_직접": "예약이 실행된 결과 = 같은 값을 같은 장비에 직접 적용한 결과",
    "재부팅_끼우기": "재부팅을 끼워도(끝날 때까지 기다림) 장비 설정값이 같아야 함",
}


def one(template: str, rnd: random.Random, rid: str, params: dict | None = None) -> dict:
    p = dict(params or {})
    d, e, f = rnd.sample([x for x in range(1, 17) if x != 4], 3)
    if template == "API_화면":
        ch = p.get("set") if isinstance(p.get("set"), dict) and _set_ok(p.get("set")) else \
            dict(rnd.sample([("status", "OPERATION"), ("mode", rnd.choice(["HEAT", "DRY", "AUTO"])), ("fanSpeed", rnd.choice(["MED", "HIGH"]))], rnd.randint(1, 3)))
        # 화면 동작으로 바꿀 수 있는 항목만(2026-12-03 AI 확인용 시험이 찾음: 설계관이 설정 온도를 넣자 멈췄음).
        # 처음 상태 24°C에서 온도 +/−를 그 차이만큼 누름, 잠금은 잠금 버튼. 모드를 먼저 눌러 송풍·제습이면 온도 버튼이 꺼지므로 온도는 모드보다 먼저
        ch = {k: v for k, v in ch.items() if k in ("status", "mode", "fanSpeed", "locked", "setTemp")}
        if isinstance(ch.get("setTemp"), (int, float)) and not isinstance(ch.get("setTemp"), bool):
            ch["setTemp"] = int(min(30, max(16, round(ch["setTemp"]))))
        else:
            ch.pop("setTemp", None)
        if ch.get("mode") in ("FAN", "DRY"):
            ch.pop("setTemp", None)   # 송풍·제습은 설정 온도를 받지 않음(화면 버튼도 꺼짐)
        if not ch:
            ch = {"status": "OPERATION"}
        screen = [S("select_card", dev_id=d)]
        if "setTemp" in ch:
            diff = ch["setTemp"] - 24
            screen += [S("temp_up" if diff > 0 else "temp_down")] * abs(diff)
        for k, val in ch.items():
            if k == "status":
                screen.append(S("set_power", on=val == "OPERATION"))
            elif k == "mode":
                screen.append(S("set_mode", mode=val))
            elif k == "fanSpeed":
                screen.append(S("set_fan", fan=val))
            elif k == "locked":
                screen.append(S("set_lock", on=bool(val)))
        hyp, a, b = f"장비 {d}번 {ch}: 화면 = API", screen + [S("apply")], [S("api", method="PATCH", path=f"/api/devices/{d}", body=ch, role=None)]
    elif template == "빠른전원_고르기":
        on = p.get("on", rnd.random() < 0.5)
        mk = [S("group_create", name="회의실", dev_ids=[d, e, f])]
        # 끄기 비교의 준비(먼저 켜 두기)는 화면 선택을 건드리지 않는 API로(빠른 켜기는 그룹 장비를 고른 채 남아, B 쪽 카드 누르기가 선택에서 빼 버림, 2026-12-01)
        pre = [S("api", method="POST", path="/api/commands", body={"deviceIds": [d, e, f], "set": {"status": "OPERATION"}}, role=None)] if not on else []
        a = mk + pre + [S("quick_power", key="G:회의실", on=on)]
        b = mk + pre + [S("select_card", dev_id=d), S("toggle_multi"), S("select_card", dev_id=e), S("select_card", dev_id=f),
                        S("set_power", on=on), S("apply")]
        hyp = f"그룹 3대 {'켜기' if on else '끄기'}: 빠른 전원 = 골라서 적용"
    elif template == "예약_직접":
        ch = {"mode": rnd.choice(["HEAT", "DRY", "AUTO"]), "fanSpeed": rnd.choice(["MED", "HIGH"])}
        a = [S("schedule_create", name="예약", days=[1], time_="08:05", target="DEV", set_=ch, dev_ids=[d]), S("clock_advance", minutes=10)]
        b = [S("select_card", dev_id=d), S("set_mode", mode=ch["mode"]), S("set_fan", fan=ch["fanSpeed"]), S("apply"), S("clock_advance", minutes=10)]
        hyp = f"장비 {d}번 {ch}: 예약 실행 = 직접 적용"
    elif template == "재부팅_끼우기":
        body = [S("select_card", dev_id=d), S("set_power", on=True), S("set_mode", mode=rnd.choice(["HEAT", "DRY"])), S("set_fan", fan="HIGH"), S("apply")]
        a, b = body, body + [S("reboot", dev_id=d), S("wait", ms=2200)]
        hyp = f"장비 {d}번 운전 중 재부팅 끼우기"
    else:
        raise ValueError(f"모르는 틀: {template}")
    return {"relation_id": rid, "hypothesis": f"[{template}] {hyp}", "heuristic": TEMPLATES[template],
            "seq_a": a, "seq_b": b, "compare": ["devices"], "expect": "same", "probe": template}


def battery(seed: int, per_template: int = 3) -> list[dict]:
    rnd = random.Random(42_000 + seed)
    return [one(t, rnd, f"PB2-{t}-{k + 1}") for t in TEMPLATES for k in range(per_template)]
