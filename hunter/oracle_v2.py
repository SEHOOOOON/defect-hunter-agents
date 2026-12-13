"""v2 판정(2026-12-01, 규칙 카드 v2 D-103): v1 판정(hunter/oracle.py, v1 카드 70개)을 그대로 쓰고, v2 카드(149개, 2026-12-05) 중 탐색으로 볼 수 있는 것을 더함.

- 검사는 카드 하나가 아니라 '동작마다 무엇이 맞아야 하나'로 묶음. 묶음마다 어느 카드를 대표하는지 규칙 ID로 남김(v1과 같은 방식).
- 판정 시점: VccsV2.run이 처리 중이 끝날 때까지 기다린 뒤의 상태(state)와, 명령을 보낸 직후 상태(mid)를 씀.
- 앞 단계가 '기다리지 않고 적용'이라 처리 중이던 장비는, 이번 단계 동안 그 명령이 늦게 반영되므로 v1의 '바뀌면 안 됨' 검사에서 뺌.
- 판정하지 않는 카드(UNJUDGED): 서버 모드 동시성(SRV — 확인 시험 v2_부하시험이 봄), 안내 문장의 뜻(2층 semantic — 의미 판정관 몫) 등. 아래 UNJUDGED 참고.
- 2026-12-05 사용자 결정 반영: 통신이 끊긴 동안 고장 장비도 '통신 불가'(U-15), 버튼을 눌렀다 되돌려 패널 값 = 장비 값이면 편집 중 아님(U-14),
  예약이 패널에 보이는 장비를 바꾸면 현장 조작과 같게(U-16, R-SCH-011), 응답 없음 표시는 새로고침 뒤에도 남음(U-18, R-CMD-004-3),
  재부팅 중 장비는 안내에서 '재부팅 중'으로 부름(U-20, R-CMD-002-8), 화면 갱신은 1초로 판정(R-UI-001-1).
"""
from __future__ import annotations

import copy
import re
import time

from hunter import oracle

CONTROL = ("status", "mode", "setTemp", "fanSpeed", "locked")
STATE = {
    "운전": lambda d: d["status"] == "OPERATION" and not d.get("errorCode"),
    "정지": lambda d: d["status"] not in ("OPERATION", "OFFLINE") and not d.get("errorCode"),
    "통신 불가": lambda d: d["status"] == "OFFLINE",                          # 2026-12-05 사용자 결정 U-15: 끊긴 동안은 고장 장비도 통신 불가
    "에러": lambda d: bool(d.get("errorCode")) and d["status"] != "OFFLINE",
}
PICK_KEY = {"run": "운전", "stop": "정지", "off": "통신 불가", "err": "에러"}
FILTER = {
    "run": lambda d, v: d["status"] == "OPERATION" and not d.get("errorCode"), "stop": lambda d, v: d["status"] == "STOP" and not d.get("errorCode"),
    "err": lambda d, v: bool(d.get("errorCode")) and d["status"] != "OFFLINE", "off": lambda d, v: d["status"] == "OFFLINE", "locked": lambda d, v: bool(d.get("locked")),
    "busy": lambda d, v: d["id"] in v["processing"] or d["id"] in v["rebooting"], "noresp": lambda d, v: d["id"] in v["no_response"],
}
# 다른 검사가 함께 보는 카드(v1 COVERED_BY와 같은 방식): 카드 → 그 일을 보는 검사
COVERED_BY = {
    "R-SCH-003-1": "예약 실행 결과 비교(_schedule_effect): 같은 시각 예약을 목록 순서로 차례로 적용한 기대값과 견줌",
    "R-SCH-004-1": "_schedule_effect: 잠김(해제 제외)·오류·처리 중 장비는 기대값에서 건너뜀", "R-SCH-004-3": "_schedule_effect: 통신 끊김이면 기대 변화 없음",
    "R-SCH-004-4": "_schedule_effect: 잠긴 장비는 잠금 해제만", "R-SCH-005-1": "_schedule_effect: 출발 시각은 빼고 도착 시각까지 분마다",
    "R-SCH-007-1": "_schedule_effect: 송풍·제습이면 설정 온도 뺌", "R-SCH-008-1": "_schedule_effect: 꺼 둔 예약은 실행 목록에서 뺌",
    "R-SCH-010-1": "_schedule_effect: 자정을 넘으면 요일을 바꿔 셈", "R-LOCK-001-V2-1": "_schedule_effect: 잠금 해제 예약",
    "R-GRP-008-2": "R-GRP-008-1 칸마다 상태로 센 수와 견줌(합도 같아짐)", "R-OVERVIEW-001-V2-1": "v1 R-OVERVIEW-001-2(합 = 장비 수)",
    "R-CMD-002-2": "v1 적용 검사(요청값 반영, 처리 중 장비는 앞 상태를 맞춰 뺌)", "R-CMD-003-2": "v1 적용 검사", "R-BATCH-001-V2-1": "v1 적용 검사",
    "R-BATCH-002-V2-1": "R-CMD-003-1(새로 응답 없음이 된 장비는 값 그대로)", "R-CMD-006-1": "v1 R-GATEWAY-001-1 + R-GATEWAY-001-V2-1(API 503)",
    "R-LOCAL-004-3": "R-CMD-002-3·5(재부팅 중 장비는 적용에서 빠짐 안내·이력) + R-LOCAL-004-4(API 409)",
    "R-API-004-7": "API 제어 검사: 설정 온도 16~30 정수 밖은 400(80을 °F로 해석하지 않음)", "R-TEMP-001-V2-API": "API 제어 검사: 정수가 아니면 400",
    "R-GRP-005-3": "_apply_like: 일괄도 보낸 직후 값 그대로·처리 중(R-CMD-001-1·2와 같은 검사)",
    "R-API-002-3": "API 제어 검사: 권한 → 통신 → 처리 중 → 고장 → 잠김 순서로 기대 번호를 정함",
}
UNJUDGED_WHY = {"R-GRP-006-1": "탐색 동작이 두 번 누름을 한 번에 함(첫 번째만 누른 상태는 관찰 안 함)"}
# 2026-12-03(전체 검수 A6): R-LOCAL-003-1·3, R-CMD-006-2·3, R-PERSIST-001-V2-CMD, R-UI-001-1을 판정하게 됨(명령 기록·관찰 기록으로).
# R-LOCAL-003-2는 의미 판정관(AI) 몫, R-UI-001-2는 화면과 내부를 언제 견줄지 정할 수 없어, 서버 모드 카드는 탐색이 서버를 안 써서 판정 안 함
UNJUDGED = set(UNJUDGED_WHY) | {"R-SRV-001-1", "R-SRV-002-1", "R-SRV-003-1", "R-SRV-003-2", "R-UI-001-2",
            "R-LOCAL-003-2", "R-PERSIST-001-V2-2"}
# R-UI-001-1(화면 갱신 0.2초)은 12-03에 판정을 넣었다가 되돌림: 탐색 프로그램이 상태를 읽는 일이 페이지와 같은 작업 줄에서 돌아,
# 컴퓨터가 바쁘면 페이지 타이머가 늦게 돌아 375ms가 나옴(결함 없는 판). 2026-12-05 사용자 결정: 1초로 느슨하게 판정(UI_RENDER_LIMIT_MS)


class CtxV2(oracle.Ctx):
    def __init__(self):
        super().__init__()
        self.reboot = {}   # 장비 → (시작 시각, 재부팅 전 장비 값, 그사이 시계 동작이 있었나)


def _dev(s):
    return {d["id"]: d for d in s["internal"]["devices"]}


def _v2(s):
    return s["internal"].get("v2") or {}


def _sc(s):
    return s["screen"].get("v2") or {}


def _name(s, i):
    return _dev(s).get(i, {}).get("name", f"#{i}")


def _group_of(v, i):
    return next((g["name"] for g in v.get("groups", []) if i in g["ids"]), None)


def _new_hist(b, a):
    n0 = _v2(b).get("history_len", 0)
    tail = _v2(a).get("history_tail", [])
    last_b = (_v2(b).get("history_tail") or [{}])[-1].get("n", 0) if _v2(b).get("history_tail") else 0
    return [h for h in tail if h.get("n", 0) > last_b] if tail else []


def _toasts(step):
    return [t["text"] for t in step.get("toasts", [])]


# ── 늘 맞아야 하는 것(상태 검사) ──
def invariant_checks(s: dict) -> list[tuple]:
    out, v, sc, dev = [], _v2(s), _sc(s), _dev(s)
    if not v:
        return out
    seen = {}
    for g in v.get("groups", []):   # R-GRP-001-1 장비는 한 그룹에만
        for i in g["ids"]:
            if i in seen:
                out.append(("R-GRP-001-1", i, "group", seen[i], g["name"], "장비가 두 그룹에 듦"))
            seen[i] = g["name"]
    for i, tag in (sc.get("group_tags") or {}).items():   # R-GRP-001-5 카드 그룹 이름
        i = int(i)
        if i in dev and (tag or None) != _group_of(v, i):
            out.append(("R-GRP-001-5", i, "group_tag", _group_of(v, i), tag, "카드의 그룹 이름 = 장비가 든 그룹"))
    op, cols = sc.get("op_table") or {}, sc.get("op_columns") or []
    if op and cols:   # R-GRP-008-1·2 현황판 수
        want_cols = ["전체"] + [g["name"] for g in v.get("groups", [])]
        ungrouped = [i for i in dev if _group_of(v, i) is None]
        if v.get("groups") and ungrouped:
            want_cols.append("그룹 밖")
        if cols != want_cols:
            out.append(("R-GRP-008-1", None, "op_columns", want_cols, cols, "현황판 열 = 전체·그룹마다·그룹 밖"))
        else:
            ids_of = {"전체": list(dev), "그룹 밖": ungrouped, **{g["name"]: g["ids"] for g in v.get("groups", [])}}
            for row, f in STATE.items():
                for col in cols:
                    want = sum(1 for i in ids_of[col] if i in dev and f(dev[i]))
                    got = (op.get(row) or {}).get(col)
                    if got != want:
                        out.append(("R-GRP-008-1", None, f"op:{row}:{col}", want, got, "현황판 수 = 장비 상태로 센 수"))
    badges = sc.get("badges") or {}
    for i, bl in badges.items():   # R-CMD-004-1 응답 없음 표시
        i = int(i)
        want = i in v.get("no_response", []) and i not in v.get("processing", [])
        if ("응답 없음" in bl) != want:
            out.append(("R-CMD-004-1", i, "badge", "응답 없음" if want else "없음", bl, "카드 '응답 없음' = no_response"))
        if ("재부팅 중" in bl) != (i in v.get("rebooting", [])):
            out.append(("R-LOCAL-004-2", i, "badge", "재부팅 중" if i in v.get("rebooting", []) else "없음", bl, "재부팅 중 표시"))
    flt = v.get("state_filter") or ""
    vis = sc.get("visible_cards")
    if vis is not None:   # R-GRP-007-1 거른 화면
        want = sorted(i for i, d in dev.items() if not flt or (flt in FILTER and FILTER[flt](d, v)))
        if sorted(vis) != want:
            out.append(("R-GRP-007-1", None, "visible_cards", want, sorted(vis), f"상태 거르기 '{flt}'"))
        note = sc.get("filter_note") or ""
        if flt and not re.search(rf"\({len(want)}대\)", note):
            out.append(("R-GRP-007-2", None, "filter_note", f"({len(want)}대)", note, "거르는 중 알림의 대수"))
        if not flt and note:
            out.append(("R-GRP-007-2", None, "filter_note", "숨김", note, "거르지 않으면 알림 없음"))
    tail = v.get("history_tail") or []
    for x, y in zip(tail, tail[1:]):   # R-HIST-002-1 번호 1씩
        if y["n"] != x["n"] + 1:
            out.append(("R-HIST-002-1", None, "history.n", x["n"] + 1, y["n"], "이력 번호는 1씩"))
            break
    if v.get("history_len", 0) > 500:
        out.append(("R-HIST-002-2", None, "history_len", "≤500", v["history_len"], ""))
    for sch in v.get("schedules", []):   # R-TEMP-001-V2-2
        t = (sch.get("set") or {}).get("setTemp")
        if t is not None and not (isinstance(t, int) and 16 <= t <= 30):
            out.append(("R-TEMP-001-V2-2", None, f"schedule{sch['no']}.setTemp", "16~30 정수", t, ""))
    gl = [r for r in (sc.get("group_list") or []) if "그룹 없음" not in r]   # R-GRP-002-3 그룹 목록
    if len(gl) != len(v.get("groups", [])) or any(not any(g["name"] in r and f"{len(g['ids'])}대" in r for r in gl) for g in v.get("groups", [])):
        out.append(("R-GRP-002-3", None, "group_list", [(g["name"], len(g["ids"])) for g in v.get("groups", [])], gl[:4], "그룹 목록 = 그룹(이름·대수)"))
    sl = [r for r in (sc.get("schedule_list") or []) if "예약 없음" not in r]   # R-SCH-001-2 예약 목록
    if len(sl) != len(v.get("schedules", [])) or any(not any((x.get("name") or "") in r for r in sl) for x in v.get("schedules", [])):
        out.append(("R-SCH-001-2", None, "schedule_list", [x.get("name") for x in v.get("schedules", [])], sl[:4], "예약 목록 = 예약"))
    today = [x for x in v.get("schedules", []) if v.get("clock", {}).get("day") in x.get("days", [])]
    tl = sc.get("today_list") or []
    shown = [x for x in tl if "오늘 예약 없음" not in x]
    if len(shown) != len(today):   # R-SCH-001-3
        out.append(("R-SCH-001-3", None, "today_list", len(today), len(shown), "오늘의 예약 수"))
    for x in today:
        # 이름이 같은 예약이 여럿일 수 있어(2026-12-03 무작위 걷기가 찾은 판정 실수) 시각·이름이 맞는 줄 중 하나라도 표시가 맞으면 됨
        hm = f"{x['minute'] // 60:02d}:{x['minute'] % 60:02d}"
        cand = [t for t in shown if (x.get("name") or "") in t and hm in t] or [t for t in shown if (x.get("name") or "") in t]
        want_off = not x.get("enabled", True)
        if cand and not any(("(꺼 둠)" in t) == want_off for t in cand):
            out.append(("R-SCH-001-3", None, f"today:{x['no']}", "꺼 둠 표시" if want_off else "표시 없음", cand[0], ""))
    return out


# ── 명령 기록(페이지가 남긴 장비별 보낸·끝난 시각, 2026-12-01) ──
# '보낸 직후' 상태를 읽는 순간은 컴퓨터 속도에 따라 늦어질 수 있어(느릴 때 0.3초를 넘김), 시각으로 판정함:
# 0.3초 이상 뒤에 반영됐나는 명령 기록으로, '값 그대로·처리 중'은 읽기가 끝날 때까지 아직 처리 중이던 장비만 봄
def _done_before_error(i, bd, hist) -> bool:
    """이 단계 이력에서 그 장비 명령이 반영된 '제어' 줄이 '오류 넣음'보다 앞이면, 명령은 고장 전에 끝난 것(받는 게 맞음).
    2026-12-05 결함 없는 판 씨앗 3: 상태를 읽은 순간엔 처리 중이었지만 고장을 넣기 전에 명령이 끝났는데 '처리 중 고장'으로 잘못 신고
    (명령이 0.3~1.5초라 새 창에서도 같은 순서로 일어나 재현 2/2). 고장이 먼저면 이력도 '오류 넣음'이 앞이라 진짜 결함은 그대로 잡힘."""
    nm = (bd.get(i) or {}).get("name")
    k_ctl = next((n for n, h in enumerate(hist) if h.get("type") == "제어" and h.get("device") == nm and "오류 상태" not in (h.get("detail") or "")), None)
    k_err = next((n for n, h in enumerate(hist) if h.get("type") == "알람" and "오류 넣음" in (h.get("detail") or "")), None)
    return k_ctl is not None and k_err is not None and k_ctl < k_err


def _jobs(s):
    return ((s or {}).get("timing") or {}).get("jobs") or []


def _new_jobs(b, a):
    top = max((j["seq"] for j in _jobs(b)), default=0)
    return [j for j in _jobs(a) if j["seq"] > top]


def _cancel_check(b, a, out, how):
    """R-GRP-006-3: 건물 전체 끄기를 보낸 순간 그 장비에 아직 처리 중이던 앞 명령은 취소되어야 함(반영되면 안 됨).
    명령 기록으로 봄: 끄기를 보낸 시각에 끝나지 않았던 앞 명령이 DONE으로 끝나면 위반. 누르기 직전에 끝난 명령은 대상이 아님
    (2026-12-05 점검: 이전에는 R-GRP-006-2(결국 STOP)로 대신 봐서, 앞 명령의 풍량·모드가 끄기 뒤에 반영돼도 못 잡았음)."""
    nj = _new_jobs(b, a)
    if not nj:
        return
    t_send, top, ids = min(j["sent"] for j in nj), min(j["seq"] for j in nj), {j["id"] for j in nj}
    bd, ad = _dev(b), _dev(a)
    for o in _jobs(a):
        if o["id"] in ids and o["seq"] < top and o["sent"] <= t_send and o["done"] is not None and o["done"] > t_send and o["result"] == "DONE":
            i = o["id"]
            fs = [f for f in ("mode", "setTemp", "fanSpeed", "locked") if i in bd and i in ad and ad[i].get(f) != bd[i].get(f)] or ["command"]
            for f in fs:
                out.append(("R-GRP-006-3", i, f, (bd.get(i) or {}).get(f, "앞 명령 취소"), (ad.get(i) or {}).get(f, "앞 명령 반영됨"),
                            f"{how}: 처리 중이던 앞 명령은 취소"))


def _busy_at_send(a, j):
    """새 명령 j를 보낸 순간 같은 장비의 앞 명령이 아직 처리 중이었나."""
    return any(o["id"] == j["id"] and o["seq"] < j["seq"] and o["sent"] <= j["sent"] and (o["done"] is None or o["done"] > j["sent"])
               for o in _jobs(a))


def _free_at_request(i, b, a, api) -> bool:
    """앞 상태에서 처리 중·재부팅 중이던 장비가 이 API 요청이 페이지에 닿은 순간에는 이미 풀려 있었나(페이지 시각으로).
    요청이 받아들여져(202) 새 명령이 생긴 경우에만 그 명령의 보낸 시각으로 알 수 있음. 2026-12-05 결함 없는 판 씨앗 2·3:
    상태를 읽은 뒤 요청을 보내기 전에 앞 명령·재부팅이 끝나 페이지가 맞게 받아 준 것을 '거절해야 함'으로 잘못 신고(재현 0/2)."""
    if api.get("status") != 202:
        return False
    new = [j for j in _new_jobs(b, a) if j["id"] == i and j.get("sent") is not None]
    if not new:
        return False
    j = min(new, key=lambda x: x["seq"])
    v = _v2(b)
    if i in v.get("processing", []):
        earlier = [o for o in _jobs(a) if o["id"] == i and o["seq"] < j["seq"]]
        if not earlier or _busy_at_send(a, j):   # 처리 중이 명령 기록에 없으면(다른 까닭) 풀렸다고 못 봄
            return False
    if i in v.get("rebooting", []):
        rb = next((r for r in reversed((a.get("timing") or {}).get("reboots") or [])
                   if r["id"] == i and r.get("start") is not None and r["start"] <= j["sent"]), None)
        if not rb or rb.get("end") is None or rb["end"] > j["sent"]:
            return False
    return True


BOTH_BUSY = "처리 중·재부팅 중"


def _busy_part(t: str, word: str) -> str:
    """안내 글에서 '처리 중'/'재부팅 중' 장비 이름을 찾을 부분(R-CMD-002-8).
    2026-12-05 전체 점검 B12: 예전엔 그 말 뒤 글 전체를 봐서 재부팅 중 장비를 '처리 중이라 뺀 장비' 쪽에 잘못 적어도 통과할 수 있었음 →
    그 말 뒤부터 다른 말 앞까지로 좁힘. 고른 장비가 모두 바쁠 때 페이지가 한 문장으로 '처리 중·재부팅 중인 장비라 …(A, B)'라고 하면
    둘을 함께 부른 것이라 그 뒤 전체를 봄."""
    if BOTH_BUSY in t:
        return t.split(BOTH_BUSY, 1)[1]
    other = "처리 중" if word == "재부팅 중" else "재부팅 중"
    return t.split(word, 1)[1].split(other, 1)[0] if word in t else ""


# ── 동작마다 ──
def _apply_like(step, b, a, out):
    """화면 적용·그룹 일괄: 0.3초 이상 뒤 반영·보낸 직후 값 그대로+처리 중(CMD-001), 처리 중 장비에는 안 보냄(CMD-002-1),
    응답 없음 장비 그대로(CMD-003-1·BATCH-002-V2), 안내 숫자(CMD-003-3)."""
    mid = step.get("mid")
    bd, ad = _dev(b), _dev(a)
    jobs = _new_jobs(b, a)
    mid_now = ((mid or {}).get("timing") or {}).get("now")
    md, mv = (_dev(mid), _v2(mid)) if mid else ({}, {})
    for j in jobs:
        i = j["id"]
        if j["result"] == "DONE" and j["done"] is not None and j["done"] - j["sent"] < 290:
            out.append(("R-CMD-001-1", i, "delay", "0.3초 이상 뒤에 반영", f"{j['done'] - j['sent']:.0f}ms 뒤 반영", "명령 기록"))
        if mid and mid_now is not None and (j["done"] is None or j["done"] > mid_now):   # 읽기가 끝날 때까지 처리 중이던 장비
            if any(md[i].get(f) != bd[i].get(f) for f in CONTROL):
                out.append(("R-CMD-001-1", i, "mid", "보낸 직후에는 값 그대로", {f: md[i].get(f) for f in CONTROL}, "0.3초 이상 뒤에 반영"))
            elif i not in mv.get("processing", []):
                out.append(("R-CMD-001-2", i, "processing", "처리 중", mv.get("processing"), "보낸 직후 처리 중 표시"))
        reboot_all_along = i in _v2(b).get("rebooting", []) and i in mv.get("rebooting", [])
        if _busy_at_send(a, j) or reboot_all_along:
            out.append(("R-CMD-002-1", i, "command", "처리 중·재부팅 중 장비에는 보내지 않음", f"묶음 {j['seq']}로 보냄", "처리 중 장비"))
    if not step.get("settled", True):
        out.append(("R-CMD-001-1", None, "settled", "1.7초 안에 처리 끝", "2.5초 넘게 처리 중", ""))
    new_nr = set(_v2(a).get("no_response", [])) - set(_v2(b).get("no_response", []))
    for i in new_nr:
        for f in CONTROL:
            if ad[i].get(f) != bd[i].get(f):
                out.append(("R-CMD-003-1", i, f, bd[i].get(f), ad[i].get(f), "응답하지 않은 장비는 값 그대로"))
    sent = {j["id"] for j in jobs}
    failed = ({j["id"] for j in jobs if j.get("result") == "FAILED"} & sent) or \
        {i for i in sent if i in _v2(a).get("no_response", []) or _dev(a).get(i, {}).get("errorCode")}
    # 견줄 명령 묶음: 이번 단계에 보낸 묶음 + 앞 단계에서 보내 누르기 전에 처리 중이었고 이번 단계 중에 다 끝난 묶음(같은 묶음 번호끼리).
    # 2026-12-13 리허설 결함 없는 판 씨앗 2: '기다리지 않고 적용'한 잠금 명령이 다음 '전체 빠른 켜기' 중에 끝나며 띄운
    # '1대 중 1대가 응답하지 않아…'를 빠른 켜기(보낸 1대·실패 0대)와 견줘 잘못 신고(재현 2/2, 화면은 맞음).
    # 이력 쪽은 2026-12-01부터 앞 단계 명령이 남긴 것을 뺐는데 안내 숫자 쪽에는 빠져 있었음.
    pend_b = {j["seq"] for j in _jobs(b) if j.get("done") is None} - {j["seq"] for j in jobs}
    groups = [(sent, failed)]
    for q in sorted(pend_b):
        g = [j for j in _jobs(a) if j["seq"] == q]
        if g and all(j.get("done") is not None for j in g):
            groups.append(({j["id"] for j in g}, {j["id"] for j in g if j.get("result") == "FAILED"}))
    for t in _toasts(step):
        # 이유가 섞이면 '(응답 없음: A · 오류 상태: B · 통신 끊김: C · 재부팅 중: D)'로 나눠 적음(2026-12-08 화면 고침)
        m = re.search(r"(\d+)대 중 (\d+)대가 (?:응답하지 않아 )?적용되지 않았습니다\(([^)]*)\)", t)
        if m and sent:
            names = {x.strip() for p in m.group(3).split(" · ") for x in p.split(":")[-1].split(",")}
            # shortcut: 견줄 묶음 중 하나라도 숫자·이름이 맞으면 통과 — 앞 단계 묶음이 우연히 같은 숫자·같은 장비면 이번 단계의 틀린 안내를 놓침. 그런 놓침이 실제로 보이면 안내마다 묶음을 하나로 짝지음
            if not any(int(m.group(1)) == len(gs) and int(m.group(2)) == len(gf) and names == {_name(a, i) for i in gf}
                       for gs, gf in groups):
                out.append(("R-CMD-003-3", None, "toast", f"{len(sent)}대 중 {len(failed)}대({', '.join(sorted(_name(a, i) for i in failed))})", t, "안내 숫자·이름"))
    # 처리 중이라 뺀 장비: 누르기 전에도, 보낸 직후 읽을 때도 처리 중·재부팅 중이고 새 명령을 받지 않은 장비만(그사이 끝난 장비는 판단 안 함)
    busy = {i for i in (set(_v2(b).get("processing", [])) | set(_v2(b).get("rebooting", []))) & set(b["internal"]["selected"] or [])
            if i not in sent and (i in mv.get("processing", []) or i in mv.get("rebooting", []))}
    # 이 함수는 'apply'·'quick_power'에서만 불림('기다리지 않고 적용'은 보낸 직후 읽기(mid)가 없어 뺀 장비를 가릴 수 없음 —
    # 예전 조건의 apply_nowait는 닿지 않는 분기였음, 2026-12-05 전체 점검 B8)
    if busy and step["action"]["name"] == "apply":
        names = [_name(b, i) for i in busy]
        if not any(all(n in t for n in names) for t in _toasts(step)):
            out.append(("R-CMD-002-3", None, "toast", f"뺀 장비 이름 {names}", _toasts(step), "처리 중이라 뺀 장비 안내"))
        if not any(k in h.get("detail", "") for h in _new_hist(b, a) for k in ("처리 중이라", "재부팅 중이라")):
            out.append(("R-CMD-002-5", None, "history", "처리 중·재부팅 중이라 적용에서 뺌/거부", "없음", ""))
        # R-CMD-002-8(2026-12-05 사용자 결정 U-20): 재부팅 중 장비는 '재부팅 중'으로, 처리 중 장비는 '처리 중'으로 부름(이름이 그 말 뒤에 나와야 함)
        ts = _toasts(step)
        reb = {i for i in busy if i in _v2(b).get("rebooting", []) and i in mv.get("rebooting", [])}
        proc = {i for i in busy if i not in _v2(b).get("rebooting", []) and i not in mv.get("rebooting", [])}
        for i, word in [(i, "재부팅 중") for i in sorted(reb)] + [(i, "처리 중") for i in sorted(proc)]:
            if not any(word in t and _name(b, i) in _busy_part(t, word) for t in ts):
                out.append(("R-CMD-002-8", i, "toast", f"'{word}'으로 부름", ts, "처리 중·재부팅 중을 나눠 부름"))


def action_checks(step: dict, ctx: CtxV2) -> list[tuple]:
    out = []
    if not step.get("ok"):
        return out
    b, a = step["before"], step["state"]
    if not _v2(a):
        return out
    name, args = step["action"]["name"], step["action"].get("args", {})
    bd, ad, bv, av = _dev(b), _dev(a), _v2(b), _v2(a)
    role = b["internal"]["role"]
    hist = _new_hist(b, a)
    api_step = name == "api"
    pending_names = {_name(b, i) for i in bv.get("processing", [])}   # 앞 단계에서 보낸 명령이 이 단계 중에 끝나며 남긴 이력은 뺌(2026-12-01)
    for h in hist:   # R-HIST-004-1 (API) 표시는 API로 한 일에만
        if h.get("device") in pending_names:
            continue
        has = h.get("detail", "").startswith("(API)")
        if api_step and h.get("type") == "제어" and not has and "그룹" not in h.get("detail", ""):
            out.append(("R-HIST-004-1", None, "history", "(API) 붙음", h.get("detail"), "API로 한 제어"))
        if not api_step and has:
            out.append(("R-HIST-004-1" if name != "clock_advance" else "R-HIST-004-3", None, "history", "(API) 없음", h.get("detail"), "화면·시간이 일으킨 일"))
    done_before = {j["seq"] for j in _jobs(b) if j.get("done") is not None}
    for j in _jobs(a):   # R-CMD-001-1 늦은 쪽(B1): 이번 단계에 끝난 명령(화면·API·예약·그룹 어느 길이든)
        if j["seq"] not in done_before and j.get("result") == "DONE" and j.get("done") is not None and j["done"] - j["sent"] > CMD_LIMIT_MS:
            out.append(("R-CMD-001-1", j["id"], "delay", "1.7초 안에 반영", f"{j['done'] - j['sent']:.0f}ms 뒤 반영", "명령 기록"))
    if name in ("apply", "quick_power"):
        _guarded(ctx, "v2 적용", lambda: _apply_like(step, b, a, out))
    _guarded(ctx, "v2 이력 종류", lambda: _hist_kind_checks(step, b, a, name, args, hist, out))
    if name in ("apply", "apply_nowait") and role == "ADMIN":   # R-CMD-002-6 고른 장비가 모두 처리 중이면 보내지 않음(명령 기록으로)
        sel = set(b["internal"]["selected"] or [])
        busy = set(bv.get("processing", [])) | set(bv.get("rebooting", []))
        nj = _new_jobs(b, a)
        if sel and sel <= busy and nj and all(_busy_at_send(a, j) or (j["id"] in bv.get("rebooting", []) and j["id"] in _v2(step.get("mid") or a).get("rebooting", []))
                                             for j in nj):
            out.append(("R-CMD-002-6", None, "command", "보내지 않음", f"{len(nj)}대에 보냄", "모두 처리 중"))
    if name == "setup_error" and int(args["dev_id"]) in bv.get("processing", []) and not _done_before_error(int(args["dev_id"]), bd, hist):
        # R-CMD-005-1·2 명령 도착 때 고장이면 받지 않음
        i = int(args["dev_id"])
        for f in ("mode", "setTemp", "fanSpeed", "locked"):
            if ad[i].get(f) != bd[i].get(f):
                out.append(("R-CMD-005-1", i, f, bd[i].get(f), ad[i].get(f), "처리 중에 고장 → 명령 받지 않음"))
        if not any("오류 상태" in h.get("detail", "") for h in hist):
            out.append(("R-CMD-005-2", i, "history", "오류 상태라 적용되지 않음", [h.get("detail") for h in hist], ""))
    if name == "quick_power" and role == "ADMIN" and b["internal"]["gateway_online"] and args["key"] != "ALL":   # R-GRP-005-1·2
        key = args["key"]
        ids = next((g["ids"] for g in bv.get("groups", []) if "G:" + g["name"] == key), []) if key.startswith("G:") else [i for i in bd if _group_of(bv, i) is None]
        nr = set(av.get("no_response", []))
        for i in ids:
            if i in bv.get("processing", []) or i in _reboot_ended(b, a):
                continue   # 앞 명령이 끝나며 값이 바뀔 수 있음. 이 장비에 새로 보내지 않았는지는 R-CMD-002-1(명령 기록)이 봄
            d0, d1 = bd[i], ad[i]
            blocked = d0.get("locked") or d0.get("errorCode") or i in bv.get("processing", []) or i in bv.get("rebooting", [])
            want = d0["status"] if (blocked or i in nr) else ("OPERATION" if args["on"] else "STOP")
            if d1["status"] != want:
                out.append(("R-GRP-005-2" if blocked else "R-GRP-005-1", i, "status", want, d1["status"], f"그룹 일괄 {'켜기' if args['on'] else '끄기'}"))
    if name == "quick_power" and (role == "VIEWER" or not b["internal"]["gateway_online"]):
        # R-GRP-005-2: 보기 전용·통신이 끊긴 동안에는 일괄 켜기·끄기가 전부 막힘(2026-12-06 판정 점검 5: 예전엔 검사가 없었음).
        # 처리 중·재부팅 중 장비는 앞 명령이 끝나며 바뀔 수 있어 뺌
        busy = set(bv.get("processing", [])) | set(bv.get("rebooting", []))
        for i in bd:
            if i in busy:
                continue
            for f in CONTROL:
                if ad[i].get(f) != bd[i].get(f):
                    out.append(("R-GRP-005-2", i, f, bd[i].get(f), ad[i].get(f),
                                "보기 전용이라 일괄 막힘" if role == "VIEWER" else "통신이 끊겨 일괄 막힘"))
                    break
    if name == "building_off" and role == "ADMIN" and b["internal"]["gateway_online"] and bv.get("processing"):
        # 끌 명령을 보낸 순간 아직 처리 중이던 앞 명령이 있을 때만(누르기 직전에 끝난 명령은 취소할 것이 없음, 명령 기록으로 봄)
        nj = _new_jobs(b, a)
        t_send = min((j["sent"] for j in nj), default=None)
        top = min((j["seq"] for j in nj), default=0)
        pending_old = [o for o in _jobs(a) if t_send is not None and o["seq"] < top and o["sent"] <= t_send and (o["done"] is None or o["done"] > t_send)] \
            if _jobs(a) else [1]
        if pending_old and not any("취소" in h.get("detail", "") for h in hist):
            out.append(("R-GRP-006-4", None, "history", "건물 전체 끄기로 취소됨", [h.get("detail") for h in hist][-3:], ""))
        _cancel_check(b, a, out, "건물 전체 끄기")
    if name == "hist_filter" and step.get("hist_rows") is not None:   # R-HIST-003-1
        rows = [r for r in step["hist_rows"] if len(r) >= 5]
        t, dv = args.get("type_", ""), args.get("device", "")
        bad = [r for r in rows if (t and r[2] != t) or (dv and r[3] != dv)]
        if bad:
            out.append(("R-HIST-003-1", None, "history_list", f"종류 {t or '전체'}·장비 {dv or '전체'}만", bad[0], ""))
    if name == "quick_power" and role == "ADMIN" and b["internal"]["gateway_online"]:
        key = args["key"]
        ids = set(range(1, len(bd) + 1)) if key == "ALL" else set(next((g["ids"] for g in bv.get("groups", []) if "G:" + g["name"] == key), [])) if key.startswith("G:") else {i for i in bd if _group_of(bv, i) is None}
        for i in bd:   # R-GRP-005-4 그룹 밖 장비 그대로
            if i not in ids and i not in bv.get("processing", []) and i not in _reboot_ended(b, a):
                for f in CONTROL:
                    if ad[i].get(f) != bd[i].get(f):
                        out.append(("R-GRP-005-4", i, f, bd[i].get(f), ad[i].get(f), "일괄 대상 밖은 그대로"))
    if name == "building_off":
        if role == "VIEWER":
            for i in bd:
                if any(ad[i].get(f) != bd[i].get(f) for f in CONTROL):
                    out.append(("R-GRP-006-6", i, "status", bd[i]["status"], ad[i]["status"], "보기 전용은 건물 전체 끄기 막힘"))
        elif b["internal"]["gateway_online"]:
            # 응답 없음: 끝난 뒤 표시가 남은 장비 + 명령 기록에서 실패한 장비(재부팅 중에 도착해 실패하면 재부팅 끝에 표시가 지워짐, 2026-12-01)
            nr = set(av.get("no_response", [])) | {j["id"] for j in _new_jobs(b, a) if j["result"] == "FAILED"}
            for i, d in ad.items():
                if bd[i].get("errorCode") or bd[i]["status"] in ("ERROR", "OFFLINE"):
                    if d["status"] != bd[i]["status"] or d.get("errorCode") != bd[i].get("errorCode"):
                        out.append(("R-GRP-006-5", i, "status", bd[i]["status"], d["status"], "고장 장비는 그대로"))
                elif i not in nr:
                    if d["status"] != "STOP":
                        out.append(("R-GRP-006-2", i, "status", "STOP", d["status"], "잠김·처리 중 무시하고 끔"))
                    if d["locked"] != bd[i]["locked"]:
                        out.append(("R-GRP-006-2", i, "locked", bd[i]["locked"], d["locked"], "잠금은 그대로"))
    if name == "group_create":
        nm = str(args.get("name", "")).strip()
        ids = sorted(set(args.get("dev_ids") or []) or set(b["internal"]["selected"] or []))
        names = [g["name"] for g in bv.get("groups", [])]
        other = [i for i in ids if _group_of(bv, i) is not None]
        ok = role == "ADMIN" and nm and len(nm) <= 12 and nm not in names and ids and not other
        if ok:
            g = next((g for g in av.get("groups", []) if g["name"] == nm), None)
            if not g or sorted(g["ids"]) != ids or len(av["groups"]) != len(bv["groups"]) + 1:
                out.append(("R-GRP-002-1", None, "groups", {"name": nm, "ids": ids}, av.get("groups"), "그룹 만들기"))
        elif av.get("groups") != bv.get("groups"):
            rid = "R-AUTH-001-V2-1" if role == "VIEWER" else "R-GRP-001-2" if other else "R-GRP-002-2"
            out.append((rid, None, "groups", bv.get("groups"), av.get("groups"), "거부되어야 하는 그룹 만들기"))
        elif other and role == "ADMIN" and nm and len(nm) <= 12 and nm not in names:
            want = [_name(b, i) for i in other]
            if not any(all(w in t for w in want) for t in _toasts(step)):
                out.append(("R-GRP-001-3", None, "toast", f"겹친 장비 {want}", _toasts(step), ""))
    if name == "group_delete":
        nm = args.get("name")
        used = any(s_.get("enabled") and s_.get("target") == "G:" + str(nm) for s_ in bv.get("schedules", []))
        exists = any(g["name"] == nm for g in bv.get("groups", []))
        if exists and (used or role == "VIEWER"):
            if av.get("groups") != bv.get("groups"):
                out.append(("R-GRP-003-1" if used else "R-AUTH-001-V2-1", None, "groups", bv.get("groups"), av.get("groups"), "지우면 안 되는 그룹"))
        elif exists and any(g["name"] == nm for g in av.get("groups", [])):
            out.append(("R-GRP-003-3", None, "groups", f"{nm} 없어짐", av.get("groups"), ""))
    if name == "pick_state":
        key, st = args["key"], PICK_KEY.get(args["state"])
        ids = list(bd) if key == "ALL" else next((g["ids"] for g in bv.get("groups", []) if "G:" + g["name"] == key), []) if key.startswith("G:") else [i for i in bd if _group_of(bv, i) is None]
        want = sorted(i for i in ids if st and STATE[st](bd[i]))
        if sorted(a["internal"]["selected"]) != want:
            out.append(("R-GRP-004-1", None, "selected", want, sorted(a["internal"]["selected"]), f"현황 칸 {key}·{st}"))
    if name == "schedule_create":
        _schedule_create(args, b, a, role, out)
    if name in ("schedule_toggle", "schedule_delete"):
        no = int(args["no"])
        s0 = next((x for x in bv.get("schedules", []) if x["no"] == no), None)
        s1 = next((x for x in av.get("schedules", []) if x["no"] == no), None)
        if s0 and role == "VIEWER":
            if s1 != s0:
                out.append(("R-SCH-006-1", None, f"schedule{no}", s0, s1, "보기 전용은 못 바꿈"))
        elif s0:
            okd = (s1 is None) if name == "schedule_delete" else (s1 is not None and s1["enabled"] != s0["enabled"])
            if not okd:
                out.append(("R-SCH-008-2", None, f"schedule{no}", "지워짐" if name == "schedule_delete" else "켜기/끄기 바뀜", s1, ""))
            elif not any(re.search(rf"예약 {no}번 (켬|끔|삭제)", h.get("detail", "")) for h in hist):
                out.append(("R-SCH-008-3", None, "history", f"예약 {no}번 켬·끔·삭제", [h.get("detail") for h in hist], ""))
    if name in ("clock_advance", "clock_set"):
        _schedule_effect(step, b, a, name, args, out, ctx)
    if name in ("local_temp", "local_power"):
        i = int(args["dev_id"])
        d0, d1 = bd[i], ad[i]
        if not b["internal"]["gateway_online"]:
            ch = [f for f in CONTROL if d1.get(f) != d0.get(f)]
            hh = [h.get("detail") for h in hist if h.get("device") == d0["name"]]
            if (ch or hh) and i not in bv.get("processing", []) and i not in bv.get("rebooting", []):
                out.append(("R-LOCAL-002-3", i, ",".join(ch) or "history", {f: d0.get(f) for f in ch} or "이력 없음", {f: d1.get(f) for f in ch} or hh, "통신 끊긴 동안 현장 조작"))
        elif d0.get("locked") or d0.get("errorCode") or d0["status"] == "ERROR" or i in bv.get("rebooting", []):
            # 앞서 보낸 명령이 이 단계 중에 도착해 값(잠금 해제 등)을 바꾼 것은 현장 조작 탓이 아님(2026-12-05 전체 점검 B7)
            done_b = {j["seq"] for j in _jobs(b) if j.get("done") is not None}
            late = any(j["id"] == i and j["seq"] not in done_b and j.get("result") == "DONE" for j in _jobs(a))
            if not late and any(d1.get(f) != d0.get(f) for f in CONTROL):
                out.append(("R-LOCAL-002-1", i, "setTemp/status", "그대로", {f: d1.get(f) for f in ("setTemp", "status")}, "잠김·오류·재부팅 중 현장 조작"))
            if not any("무시" in h.get("detail", "") for h in hist):
                out.append(("R-LOCAL-002-2", i, "history", "무시", [h.get("detail") for h in hist], ""))
        elif i in bv.get("processing", []):
            pass   # 앞서 보낸 명령이 처리 중이면 그 명령이 늦게 도착해 현장 값을 덮는 게 맞음(늦게 온 쪽이 이김, 2026-12-03 AI 확인용 시험이 찾은 판정 실수)
        else:
            if name == "local_temp":
                want = min(30, max(16, d0["setTemp"] + int(args["delta"])))
                if d1["setTemp"] != want:
                    out.append(("R-LOCAL-001-1", i, "setTemp", want, d1["setTemp"], "현장 리모컨 설정 온도"))
            else:
                want = "OPERATION" if args["on"] else "STOP"
                if d1["status"] != want:
                    out.append(("R-LOCAL-001-1", i, "status", want, d1["status"], "현장 리모컨 전원"))
            if not any(h.get("type") == "현장" for h in hist):
                out.append(("R-LOCAL-001-2", i, "history", "현장", [h.get("detail") for h in hist], ""))
    if name == "room_temp":
        i = int(args["dev_id"])
        c = (a["screen"]["cards"].get(str(i)) or a["screen"]["cards"].get(i) or "")
        if a["internal"]["unit"] == "C" and f"{ad[i]['currentTemp']:.1f}" not in c:
            out.append(("R-MONITOR-001-V2-1", i, "currentTemp", ad[i]["currentTemp"], c[:60], "카드 현재 온도"))
    if name == "set_fail" and not args["on"]:
        i = int(args["dev_id"])
        if i in av.get("no_response", []):
            out.append(("R-CMD-004-2", i, "no_response", "빠짐", "남음", "'정상으로' 돌리면 표시 바로 지움"))
    if name == "reboot":
        i = int(args["dev_id"])
        if i not in bv.get("rebooting", []):
            # 누를 때 처리 중이던 장비는 늦게 도착한 명령이 값을 바꿀 수 있어 끝난 뒤 값을 견주지 않음(2026-12-06 판정 점검 3)
            ctx.reboot[i] = (time.time(), dict(bd[i]), i in bv.get("processing", []))
        if ad[i]["status"] != bd[i]["status"]:
            out.append(("R-LOCAL-004-2", i, "status", bd[i]["status"], ad[i]["status"], "재부팅 중에도 운전 상태 그대로"))
    if name == "refresh":   # 페이지 모드에서 새로고침하면 재부팅 타이머가 없어짐(3차 답 14와 같은 성격) → 시간 재기 멈춤
        ctx.reboot.clear()
    tm = a.get("timing") or {}
    for i, (t0, pre, clocked) in list(ctx.reboot.items()):   # 재부팅 끝 검사(시간·값)
        if name in ("clock_advance", "clock_set", "setup_gateway", "setup_error", "setup_clear_error"):
            # 시계 이동·통신 끊기/잇기·고장 넣기/풀기가 재부팅 사이에 있으면 '재부팅 전 값'이 기준이 아님 → 끝난 뒤 값을 견주지 않음
            # (통신·고장 쪽은 2026-12-06 판정 점검 3: 예전엔 복구 규칙으로 정지가 된 것을 '운전이어야'로 잘못 신고할 수 있었음)
            ctx.reboot[i] = (t0, pre, True)
            clocked = True
        # 시간은 페이지가 남긴 재부팅 시작·끝 시각으로 잼(2026-12-01: 판정 순간의 컴퓨터 시각은 느릴 때·기록 다시 대어 보기에서 틀어짐)
        rb = next((r for r in reversed(tm.get("reboots") or []) if r["id"] == i), None)
        if i in av.get("rebooting", []):
            # 페이지 시각 기록이 없는 옛 기록은 시간을 재지 않음(B3: 컴퓨터 시각은 기록 다시 대어 보기에서 틀어져 잘못 신고)
            long_ = (tm["now"] - rb["start"]) / 1000 if rb and tm.get("now") is not None else 0.0
            if long_ > 2.8:
                out.append(("R-LOCAL-004-1", i, "rebooting", "2.2초 안에 끝", f"{long_:.1f}초째 재부팅 중", ""))
                del ctx.reboot[i]
            continue
        el = (rb["end"] - rb["start"]) / 1000 if rb and rb.get("end") is not None else None   # B3: 기록 없으면 안 잼
        del ctx.reboot[i]
        if el is not None and el < 1.9:
            out.append(("R-LOCAL-004-1", i, "rebooting", "2.0초 이상", f"{el:.2f}초에 끝", ""))
        if el is not None and el > REBOOT_LIMIT_S:   # B2: 끝난 뒤에 읽어도 너무 오래 걸린 재부팅
            out.append(("R-LOCAL-004-1", i, "rebooting", "2.2초 안에 끝", f"{el:.2f}초에 끝", ""))
        if rb and any(j["id"] == i and j["result"] == "DONE" and j["done"] is not None and j["done"] >= rb["start"] for j in _jobs(a)):
            continue   # 재부팅 사이·뒤에 다른 명령(건물 전체 끄기 등)이 적용됨 → 재부팅 전 값과 견주지 않음
        d = ad[i]
        online = a["internal"]["gateway_online"]
        # 고장은 고장 그대로(REQ-LOCAL-004): 기준은 재부팅 '전' 고장 여부(2026-12-06 판정 점검 2: 예전엔 재부팅 '뒤' 값으로 기준을 정해
        # 재부팅이 고장을 지워 버려도 통과했음). 재부팅 사이 고장 넣기·풀기는 위에서 견주기를 건너뜀
        want = "OFFLINE" if not online else "ERROR" if pre.get("errorCode") else pre["status"] if pre["status"] in ("OPERATION", "STOP") else "STOP"
        if not clocked and d["status"] != want:
            out.append(("R-LOCAL-004-5", i, "status", want, d["status"], "재부팅 뒤 운전 상태"))
        if not clocked and online and pre.get("errorCode") and d.get("errorCode") != pre.get("errorCode"):
            out.append(("R-LOCAL-004-5", i, "errorCode", pre.get("errorCode"), d.get("errorCode"), "재부팅 뒤 고장 그대로"))
        if not clocked:
            for f in ("mode", "setTemp", "fanSpeed", "locked"):
                if d.get(f) != pre.get(f):
                    out.append(("R-LOCAL-004-5", i, f, pre.get(f), d.get(f), "재부팅 뒤 값 유지"))
    if name == "refresh":   # 그룹·예약·이력·응답 없음 표시 유지(응답 없음: 2026-12-05 사용자 결정 U-18)
        for f, rid in (("groups", "R-PERSIST-001-V2-1"), ("schedules", "R-SCH-001-5"), ("no_response", "R-CMD-004-3")):
            if av.get(f) != bv.get(f):
                out.append((rid, None, f, bv.get(f), av.get(f), "새로고침 뒤 유지"))
        if av.get("history_len", 0) < bv.get("history_len", 0):
            out.append(("R-HIST-002-3", None, "history_len", bv.get("history_len"), av.get("history_len"), "새로고침 뒤 이력"))
    if name == "api":
        out += api_checks(step, b, a)
    out += _guarded(ctx, "v2 추가 판정", lambda: _six_checks(step, b, a, name, ctx)) or []
    return out


def _reboot_ended(b, a) -> set:
    """이 단계 안에서 재부팅이 끝난 장비. 끝난 뒤 값은 재부팅 끝 검사(ctx.reboot)가 보므로 '그대로' 검사에서 뺌."""
    return set(_v2(b).get("rebooting", [])) - set(_v2(a).get("rebooting", []))


def _guarded(ctx, group, fn):
    """검사 묶음 하나가 이상한 상태에서 오류를 내도 같은 단계의 다른 v2 검사는 계속(2026-12-05 전체 점검 B4, v1 guard와 같은 방식)."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"{group}: {type(e).__name__}: {str(e)[:80]}")
        return None


PANEL_FIELDS = ("status", "mode", "setTemp", "fanSpeed", "locked")
# 2026-12-05 전체 점검 B1·B2: 늦은 쪽 상한도 판정(예전엔 2.5초 기다림이 끝나지 않을 때만 걸림). 페이지가 남긴 시각으로 잼.
# 결함 없는 판 14,000동작(12-03·12-05)에서 명령 1,475개 가장 긴 것 1.49초, 재부팅 163번 가장 긴 것 2.04초 → 여유를 둔 값
CMD_LIMIT_MS = 1750       # R-CMD-001-1: 0.3~1.5초(+여유 0.2초) 안에 반영
REBOOT_LIMIT_S = 2.4      # R-LOCAL-004-1: 2.0~2.2초 안에 끝
UI_RENDER_LIMIT_MS = 1000   # R-UI-001-1: 요구사항은 0.2초지만 읽는 쪽 속도에 흔들려 1초로 판정(2026-12-05 사용자 결정). 0이면 판정 안 함


def _editing(s) -> bool:
    """편집 중 = 패널 버튼으로 바꿔 둔 항목 중 적용하면 실제로 바뀌는 것이 있음(v1 '적용'의 요청 판단과 같음: 온도는 기준 장비와,
    나머지는 고른 장비 중 하나라도). 눌렀다 되돌려 패널 값 = 장비 값이면 편집 중 아님(2026-12-05 사용자 결정 U-14).
    편집 항목 목록(edited)이 없는 옛 기록은 패널 대기값과 기준 장비 값을 견줌."""
    it = s["internal"]
    pend, bd = it.get("pending") or {}, _dev(s)
    ref, ed = pend.get("id"), (it.get("v2") or {}).get("edited")
    if ed is None:
        return ref in bd and any(pend.get(f) != bd[ref].get(f) for f in PANEL_FIELDS)
    sel = [i for i in (it.get("selected") or []) if i in bd]
    return any(f in ed and ((ref not in bd or pend.get(f) != bd[ref].get(f)) if f == "setTemp" else any(bd[i].get(f) != pend.get(f) for i in sel))
               for f in PANEL_FIELDS)


def _six_checks(step, b, a, name, ctx=None) -> list[tuple]:
    """2026-12-03(전체 검수 A6) 더한 판정: 편집 값 다시 불러오기, 처리 도중 통신 끊김, 명령 조회 결과, 처리 중 새로고침, 화면 갱신 지연."""
    out = []
    bd, ad = _dev(b), _dev(a)
    tm_b, tm_a = b.get("timing") or {}, a.get("timing") or {}
    # R-UI-001-1: 화면 갱신 대기 표시는 요구사항 0.2초, 판정은 1초 안에 꺼져야 함(이 단계에서 가장 긴 시간이 늘어났으면 그 값으로 봄)
    if UI_RENDER_LIMIT_MS and tm_a.get("render_max", 0) > max(UI_RENDER_LIMIT_MS, tm_b.get("render_max", 0)):
        out.append(("R-UI-001-1", None, "render_pending", f"{UI_RENDER_LIMIT_MS / 1000:g}초 안에 꺼짐(요구사항 0.2초, 사용자 결정으로 느슨하게)",
                    f"{tm_a['render_max']:.0f}ms 켜져 있었음", "화면 갱신 지연"))
    # R-LOCAL-003-1·3: 현장 리모컨으로 패널에 보이는 장비의 제어 값이 바뀌면 패널 대기값 = 그 장비의 지금 값
    if name in ("local_temp", "local_power") and step.get("ok"):
        i = int(step["action"]["args"]["dev_id"])
        shown = set(b["internal"]["selected"] or [])
        pend_b, pend_a = b["internal"].get("pending") or {}, a["internal"].get("pending") or {}
        changed = any(ad[i].get(f) != bd[i].get(f) for f in PANEL_FIELDS)
        editing = _editing(b)
        if i in shown and changed and pend_a.get("id") in ad:
            r = ad[pend_a["id"]]
            diff = [f for f in PANEL_FIELDS if pend_a.get(f) != r.get(f)]
            if diff:
                out.append(("R-LOCAL-003-1" if editing else "R-LOCAL-003-3", i, ",".join(diff), {f: r.get(f) for f in diff},
                            {f: pend_a.get(f) for f in diff}, "현장에서 바뀐 뒤 패널 대기값 = 장비 지금 값"))
            # 안내: 편집 중이면 있어야 하고, 아니면 없어야 함. 버튼을 눌렀다 원래 값으로 되돌린 경우는 편집 중 아님(2026-12-05 사용자 결정 U-14;
            # 12-03에는 요구사항이 정하지 않아 봐줬음)
            # 편집 항목 목록(edited)이 없는 옛 기록은 '편집 중'을 정확히 셀 수 없어(처리 중인 적용 값이 대기값으로 남음) 안내 검사를 안 함
            known = (b["internal"].get("v2") or {}).get("edited") is not None
            notice = known and any("다시 불러왔" in t for t in _toasts(step))
            if known and i in shown and changed and editing and not notice:
                out.append(("R-LOCAL-003-1", i, "toast", "다시 불러왔다는 안내", _toasts(step), "편집 중이었음"))
            if not editing and notice:
                out.append(("R-LOCAL-003-3", i, "toast", "다시 불러왔다는 안내 없음", _toasts(step), "편집 중이 아니었음"))
    # R-SCH-011-1·2(2026-12-05 사용자 결정 U-16): 예약 운전이 패널에 보이는 장비의 제어 값을 바꾸면 현장 조작과 같게 —
    # 패널 대기값 = 장비 지금 값, 편집 중이었으면 '다시 불러왔다'는 안내가 있고 아니면 없음. 처리 중·재부팅 중 장비가 보이면 명령 반영과 섞여 판정 안 함
    if name in ("clock_advance", "clock_set") and step.get("ok"):
        shown = [i for i in (b["internal"]["selected"] or []) if i in bd and i in ad]
        busy = set(_v2(b).get("processing", [])) | set(_v2(b).get("rebooting", [])) | set(_v2(a).get("rebooting", []))
        moved = [i for i in shown if any(ad[i].get(f) != bd[i].get(f) for f in PANEL_FIELDS)]
        pend_a = a["internal"].get("pending") or {}
        if moved and not busy & set(shown) and pend_a.get("id") in ad:
            editing, rid = _editing(b), "R-SCH-011-1" if _editing(b) else "R-SCH-011-2"
            r = ad[pend_a["id"]]
            diff = [f for f in PANEL_FIELDS if pend_a.get(f) != r.get(f)]
            if diff:
                out.append((rid, moved[0], ",".join(diff), {f: r.get(f) for f in diff}, {f: pend_a.get(f) for f in diff}, "예약으로 바뀐 뒤 패널 대기값 = 장비 지금 값"))
            notice = any("다시 불러왔" in t for t in _toasts(step))
            if (_v2(b).get("edited") is not None) and editing != notice:   # 옛 기록은 안내 검사 안 함(위와 같음)
                out.append((rid, moved[0], "toast", "다시 불러왔다는 안내" + ("" if editing else " 없음"), _toasts(step),
                            "편집 중이었음" if editing else "편집 중이 아니었음"))
    # R-CMD-006-2: 처리 도중 통신이 끊기면 끊긴 뒤 도착한 명령은 실패(설정값 그대로), 이미 반영된 장비 설정값도 그대로
    if name == "setup_gateway" and not step["action"]["args"].get("online") and b["internal"]["gateway_online"]:
        off = next((g["at"] for g in reversed(tm_a.get("gw") or []) if not g["on"]), None)
        jobs = _jobs(a)
        if off is not None:
            late = [j for j in jobs if j["sent"] < off and j["done"] is not None and j["done"] > off]
            for j in late:
                if j["result"] == "DONE":
                    out.append(("R-CMD-006-2", j["id"], "command", "끊긴 뒤 도착한 명령은 실패", "적용됨", "처리 도중 통신 끊김"))
            t0 = tm_b.get("now", 0)
            applied_now = {j["id"] for j in jobs if j["result"] == "DONE" and j["done"] is not None and t0 < j["done"] <= off}
            for i in bd:
                if i in applied_now:
                    continue   # 이 단계 안, 끊기기 전에 반영된 장비(바뀌는 게 맞음)
                for f in ("mode", "setTemp", "fanSpeed", "locked"):
                    if ad[i].get(f) != bd[i].get(f):
                        out.append(("R-CMD-006-2", i, f, bd[i].get(f), ad[i].get(f), "통신이 끊겨도 설정값은 그대로"))
    # R-CMD-006-3: 명령 조회 결과(전체 상태)가 장비별 결과와 맞아야 함(처리 도중 끊김 → 하나라도 반영 PARTIAL, 하나도 없으면 FAILED)
    ca = (step.get("api") or {}).get("command_after")
    if isinstance(ca, dict) and isinstance(ca.get("devices"), list) and ca.get("devices"):
        res = [d.get("result") for d in ca["devices"]]
        if "PENDING" not in res:
            bad = [x for x in res if x in ("FAILED", "CANCELLED")]
            want = {"FAILED"} if len(bad) == len(res) else {"PARTIAL"} if bad else {"DONE", "PARTIAL"}   # 처음에 거부된 장비가 있으면 모두 반영돼도 PARTIAL
            if ca.get("status") not in want:
                out.append(("R-CMD-006-3", None, "command.status", "/".join(sorted(want)), ca.get("status"), f"장비별 결과 {res}"))
    # R-PERSIST-001-V2-CMD: 처리 중에 새로고침하면 그 명령은 취소 → 처리 중이던 장비는 누르기 전 값 그대로
    rb = step.get("refresh_busy")
    if name == "refresh" and isinstance(rb, dict) and rb.get("busy"):
        for i in rb["busy"]:
            was = (rb.get("vals") or {}).get(str(i)) or (rb.get("vals") or {}).get(i)
            if was and i in ad:
                now = [ad[i].get("status"), ad[i].get("mode"), ad[i].get("setTemp"), ad[i].get("fanSpeed"), bool(ad[i].get("locked"))]
                if now != list(was):
                    out.append(("R-PERSIST-001-V2-CMD", i, "device", was, now, "처리 중 새로고침 → 명령 취소"))
    return out


def _hist_kind_checks(step, b, a, name, args, hist, out):
    """R-HIST-001-1·2: 일이 일어나면 그 종류 이력이 남음(값이 실제로 바뀐 경우만 봄)."""
    bd, ad = _dev(b), _dev(a)
    changed = any(ad[i].get(f) != bd[i].get(f) for i in ad for f in CONTROL)
    types = {h.get("type") for h in hist}
    want = None
    if name in ("apply", "quick_power", "building_off") and changed:
        want = "제어"
    elif name in ("setup_error", "setup_clear_error") and any(ad[i].get("errorCode") != bd[i].get("errorCode") for i in ad):
        want = "알람"
    elif name == "setup_gateway" and a["internal"]["gateway_online"] != b["internal"]["gateway_online"]:
        want = "통신"
    elif name == "setup_role" and a["internal"]["role"] != b["internal"]["role"]:
        want = "접속"
    elif name in ("local_temp", "local_power") and changed:
        want = "현장"
    if want and want not in types:
        out.append(("R-HIST-001-2" if want == "제어" else "R-HIST-001-1", None, "history.type", want, sorted(t for t in types if t), name))


def _schedule_create(args, b, a, role, out):
    bv, av = _v2(b), _v2(a)
    nm = str(args.get("name", "")).strip()
    set_ = dict(args.get("set_") or {})
    days, tm, target = args.get("days") or [], str(args.get("time_", "")), args.get("target")
    F = b["internal"]["unit"] == "F"
    ok_t = True
    if "setTemp" in set_:
        t = set_["setTemp"]
        if F:
            ok_t = isinstance(t, int) and 61 <= t <= 86
            set_["setTemp"] = round((t - 32) / 1.8) if ok_t else t
        else:
            ok_t = isinstance(t, int) and 16 <= t <= 30
    ids = sorted(set(args.get("dev_ids") or []))
    ok = (role == "ADMIN" and nm and len(nm) <= 12 and days and re.fullmatch(r"\d\d:\d\d", tm) and set_ and ok_t
          and (target != "DEV" or ids) and len(bv.get("schedules", [])) < 20)
    if ok:
        new = [x for x in av.get("schedules", []) if x["no"] not in {y["no"] for y in bv.get("schedules", [])}]
        want_t = "D:" + ",".join(map(str, ids)) if target == "DEV" else target
        h, m = map(int, tm.split(":"))
        if (len(new) != 1 or new[0].get("name") != nm or sorted(new[0].get("days")) != sorted(days) or new[0].get("minute") != h * 60 + m
                or new[0].get("set") != set_ or new[0].get("target") != want_t or not new[0].get("enabled")):
            out.append(("R-SCH-001-4" if F and "setTemp" in set_ else "R-SCH-001-1", None, "schedules", {"name": nm, "set": set_, "target": want_t}, new, "예약 만들기"))
    elif av.get("schedules") != bv.get("schedules"):
        out.append(("R-SCH-006-1" if role == "VIEWER" else "R-SCH-002-1", None, "schedules", bv.get("schedules"), av.get("schedules"), "거부되어야 하는 예약"))


def _fire_expect(sch, dev, v, online, nr=frozenset()):
    """예약 하나를 실행했을 때 장비마다 기대 값(바뀔 장비만)과 셈(적용·건너뜀). 페이지와 같은 순서:
    잠김 → 오류 → 재부팅 중(끝난 뒤 실행, 적용으로 셈) → 응답 없음(nr: 이 단계 뒤 응답 없음인 장비, 건너뜀) → 처리 중(건너뜀)."""
    tgt = sch["target"]
    if tgt == "ALL":
        ids = list(dev)
    elif tgt.startswith("D:"):
        ids = [int(x) for x in tgt[2:].split(",") if x and int(x) in dev]
    else:
        ids = next((g["ids"] for g in v.get("groups", []) if "G:" + g["name"] == tgt), [])
    st = sch.get("set") or {}
    exp = {}
    if not online or not ids:
        return exp, 0, 0, ids
    ap = sk = 0
    for i in ids:
        d = dev[i]
        if (d.get("locked") and st.get("locked") is not False) or d.get("errorCode"):
            sk += 1
            continue
        if i in v.get("rebooting", []):
            ap += 1
            continue
        if i in nr or i in v.get("processing", []):
            sk += 1
            continue
        ap += 1
        if d.get("locked"):
            exp[i] = {"locked": False}
            continue
        ch = dict(st)
        if "setTemp" in ch and ch.get("mode", d["mode"]) in ("FAN", "DRY"):
            ch.pop("setTemp")
        exp[i] = ch
    return exp, ap, sk, ids


def _schedule_effect(step, b, a, name, args, out, ctx):
    bv, av, bd, ad = _v2(b), _v2(a), _dev(b), _dev(a)
    day, minute = bv["clock"]["day"], bv["clock"]["minute"]
    fired = []
    if name == "clock_advance":
        m = int(args["minutes"])
        if m < 1440:
            for _ in range(m):
                minute += 1
                if minute >= 1440:
                    minute, day = 0, (day + 1) % 7
                fired += [x for x in bv.get("schedules", []) if x.get("enabled") and day in x["days"] and x["minute"] == minute]
    else:
        d2 = int(args["day"]); h, mm = map(int, args["time_"].split(":"))
        fired = [x for x in bv.get("schedules", []) if x.get("enabled") and d2 in x["days"] and x["minute"] == h * 60 + mm]
    cur = {i: dict(d) for i, d in bd.items()}
    online = b["internal"]["gateway_online"]
    nr = frozenset(av.get("no_response", []))
    touched, counts = set(), []
    for sch in fired:
        exp, ap, sk, ids = _fire_expect(sch, cur, bv, online, nr)
        counts.append((sch.get("name") or f"예약 {sch['no']}", ap, sk, ids))
        for i, ch in exp.items():
            cur[i].update(ch)
            touched.add(i)
    nr_new = set(av.get("no_response", [])) - set(bv.get("no_response", []))
    for i in bd:
        if i in nr_new or i in bv.get("rebooting", []) or i in bv.get("processing", []):
            continue   # 응답 없음 넣은 장비·재부팅 뒤로 미룬 장비·앞 명령이 처리 중이던 장비(그 명령이 끝나며 바뀜)는 여기서 판정 안 함
        for f in CONTROL:
            if ad[i].get(f) != cur[i].get(f):
                rid = "R-SCH-005-2" if (name == "clock_set" or int(args.get("minutes", 0)) >= 1440) and i not in touched else "R-SCH-001-6"
                out.append((rid, i, f, cur[i].get(f), ad[i].get(f), f"예약 실행 결과({len(fired)}개 예약)"))
    hist = _new_hist(b, a)
    hd = " / ".join(h.get("detail", "") for h in hist)
    if (name == "clock_set" or int(args.get("minutes", 0)) >= 1440) and "사이의 예약은 실행 안 함" not in hd:   # R-SCH-005-3
        out.append(("R-SCH-005-3", None, "history", "사이의 예약은 실행 안 함", hd[-120:], name))
    cur2 = {i: dict(d) for i, d in bd.items()}   # 같은 시각 예약 여럿은 앞 예약이 적용된 값 위에서 봄(위 값 판정과 같게, 2026-12-06 판정 점검 9)
    for sch in fired:   # R-SCH-004-2 건너뜀 이력, R-GRP-003-4 대상 없음, R-SCH-007-2 송풍·제습
        nm = sch["no"]
        exp_mode = {i: d["mode"] for i, d in cur2.items()}
        exp, ap, sk, ids = _fire_expect(sch, cur2, bv, online, nr)
        for i, ch in exp.items():
            cur2[i].update(ch)
        if online and not ids and f"예약 {nm}번" in hd and "실행할 장비 없음" not in hd:
            out.append(("R-GRP-003-4", None, "history", f"예약 {nm}번 실행할 장비 없음", hd[-120:], ""))
        if online and sk and not re.search(rf"예약 {nm}번 (건너뜀|응답 없음)", hd):
            out.append(("R-SCH-004-2", None, "history", f"예약 {nm}번 건너뜀", hd[-120:], ""))
        st = sch.get("set") or {}
        # 실제로 적용된 장비만(2026-12-05 전체 점검 B6): 페이지는 처리 중·응답 없음으로 건너뛴 장비, 재부팅 중이라 뒤로 미룬 장비에는
        # 이 안내를 남기지 않음(예전엔 그런 장비만 송풍·제습이어도 안내를 요구해 잘못 신고할 수 있었음)
        applied = [i for i in ids if not bd[i].get("locked") and not bd[i].get("errorCode") and i not in bv.get("rebooting", [])
                   and i not in nr and i not in bv.get("processing", [])]
        if online and "setTemp" in st and any(st.get("mode", exp_mode.get(i, bd[i]["mode"])) in ("FAN", "DRY") for i in applied) \
                and "송풍·제습" not in hd:
            out.append(("R-SCH-007-2", None, "history", "송풍·제습이라 설정 온도는 적용 안 함", hd[-120:], ""))
    if fired and online:   # R-SCH-009-1 알림 숫자
        texts = " / ".join(_toasts(step))
        # 2026-12-06(GitHub 리허설 결함 없는 판 잘못된 신고 2건): 이름이 같은 예약 둘이 한 번에 돌면 이름만으로는 어느 안내가
        # 어느 예약 것인지 모름 → 이름별로 기대 숫자 묶음과 안내 숫자 묶음을 맞춰 보고, 기대 묶음에 없는 안내만 신고
        by_name: dict = {}
        for nm, ap, sk, ids in counts:
            if ids:
                by_name.setdefault(nm, []).append((ap, sk))
        for nm, want in by_name.items():
            left = list(want)
            for m in re.finditer(rf"예약 '{re.escape(nm)}' 실행: (\d+)대 적용(?:, (\d+)대 건너뜀)?", texts):
                got = (int(m.group(1)), int(m.group(2) or 0))
                if got in left:
                    left.remove(got)
                elif left:
                    ap, sk = left.pop(0)
                    out.append(("R-SCH-009-1", None, "toast", f"{ap}대 적용, {sk}대 건너뜀", m.group(0), nm))


def api_checks(step, b, a) -> list[tuple]:
    out, api = [], step.get("api") or {}
    if not api:
        return out
    method, path, body, role = api["method"], api["path"], api.get("body") or {}, api.get("role") or b["internal"]["role"] or "ADMIN"
    st, resp = api.get("status"), api.get("response") or {}
    bd, ad = _dev(b), _dev(a)
    if isinstance(st, int) and st >= 400:   # R-API-002-1 오류 형식
        e = resp.get("error") if isinstance(resp, dict) else None
        if not (isinstance(e, dict) and e.get("code") and e.get("message")):
            out.append(("R-API-002-1", None, "error", "{error:{code,message}}", resp, path))
    out += _api_more(method, path, body, role, st, resp, b, a, api)
    if method == "POST" and path.split("?")[0] == "/api/commands" and body.get("emergency") is True and st == 202:
        _cancel_check(b, a, out, "API 건물 전체 끄기")
    m = re.fullmatch(r"/api/devices/(\d+)", path.split("?")[0])
    if m and method == "PATCH":
        i = int(m.group(1))
        if i not in bd:
            want = (404, "NOT_FOUND")
        else:
            d, t = bd[i], body.get("setTemp")
            bad = (not body or any(k not in CONTROL for k in body) or ("setTemp" in body and not (isinstance(t, int) and not isinstance(t, bool) and 16 <= t <= 30))
                   or ("mode" in body and body["mode"] not in oracle.MODE_LABEL) or ("fanSpeed" in body and body["fanSpeed"] not in ("LOW", "MED", "HIGH", "AUTO"))
                   or ("status" in body and body["status"] not in ("OPERATION", "STOP")) or ("locked" in body and not isinstance(body["locked"], bool)))
            v = _v2(b)
            want = ((400, "BAD_REQUEST") if bad else (403, "FORBIDDEN") if role == "VIEWER" else (503, "GATEWAY_OFFLINE") if not b["internal"]["gateway_online"]
                    else (409, "BUSY") if (i in v.get("processing", []) or i in v.get("rebooting", [])) and not _free_at_request(i, b, a, api)
                    else (409, "DEVICE_ERROR") if d.get("errorCode")
                    else (423, "LOCKED") if d.get("locked") and body.get("locked") is not False else (202, None))
        code = (resp.get("error") or {}).get("code") if isinstance(resp, dict) else None
        if st != want[0] or (want[1] and code != want[1]):
            rid = {403: "R-AUTH-001-V2-2", 503: "R-GATEWAY-001-V2-1", 423: "R-LOCK-001-V2-2", 400: "R-TEMP-001-V2-1"}.get(want[0], "R-API-002-2")
            if want[0] == 409:
                rid = "R-LOCAL-004-4" if i in _v2(b).get("rebooting", []) else "R-CMD-002-7" if want[1] == "BUSY" else "R-ERROR-001-V2-1"
            if want[0] == 202:
                rid = "R-API-001-1"
            out.append((rid, i, "api.status", f"{want[0]} {want[1] or ''}".strip(), f"{st} {code or ''}".strip(), f"PATCH {path} {body}"))
        elif want[0] >= 400:   # 거부된 요청: 없는 장비(404)는 볼 값이 없고, 이 단계에 재부팅이 끝난 장비는 재부팅 끝 검사가 봄
            for f in (CONTROL if i in bd and i not in _reboot_ended(b, a) else ()):
                if ad[i].get(f) != bd[i].get(f) and i not in _v2(b).get("processing", []):
                    out.append(("R-API-002-1", i, f, bd[i].get(f), ad[i].get(f), "거부된 요청은 값 그대로"))
        elif i not in _v2(a).get("no_response", []):
            for f, val in body.items():
                if ad[i].get(f) != val and not (bd[i].get("locked") and f != "locked"):
                    out.append(("R-API-003-1", i, f, val, ad[i].get(f), "API 제어 반영"))
    if method == "GET" and path.split("?")[0] == "/api/devices" and st == 200:
        unit = re.search(r"unit=([A-Z])", path)
        F = bool(unit and unit.group(1) == "F")
        busy = set(_v2(b).get("processing", [])) | set(_v2(b).get("rebooting", []))
        for it in resp.get("items", []):
            d = ad.get(it.get("id")) or bd.get(it.get("id"))
            if not d or it.get("id") in busy:
                continue   # 앞 명령·재부팅이 응답 뒤에 끝나며 값이 바뀔 수 있음(2026-12-01)
            want_t = round(d["setTemp"] * 1.8 + 32) if F else d["setTemp"]
            for f, w in (("status", d["status"]), ("mode", d["mode"]), ("setTemp", want_t), ("locked", bool(d["locked"]))):
                if it.get(f) != w:
                    out.append(("R-API-004-5" if F and f == "setTemp" else "R-API-004-1", it["id"], f, w, it.get(f), "API 값 = 화면·내부 값"))
    if method == "GET" and path.split("?")[0] == "/api/devices" and re.search(r"unit=(?![CF]\b)", path):
        qcode = (resp.get("error") or {}).get("code") if isinstance(resp, dict) else None
        if st != 400 or qcode != "BAD_QUERY":   # 이름표까지(요구사항 REQ-API-004 '400 BAD_QUERY', 2026-12-05 전체 점검 B11)
            out.append(("R-API-004-6", None, "api.status", "400 BAD_QUERY", f"{st} {qcode or ''}".strip(), path))
    return out


def _api_more(method, path, body, role, st, resp, b, a, api) -> list[tuple]:
    """그룹·예약·여러 대 명령·현황·목록 API의 상태 번호와 값(REQ-API·GRP·SCH)."""
    out, bv, av, bd = [], _v2(b), _v2(a), _dev(b)
    code = (resp.get("error") or {}).get("code") if isinstance(resp, dict) else None
    p0 = path.split("?")[0]
    want = None
    if method == "POST" and p0 == "/api/groups":
        nm = body.get("name").strip() if isinstance(body.get("name"), str) else ""
        ids = body.get("deviceIds")
        okids = isinstance(ids, list) and ids and all(isinstance(x, int) and x in bd for x in ids)
        other = [x for x in (ids or []) if isinstance(x, int) and _group_of(bv, x) not in (None, nm)]
        bad_nm = not nm or len(nm) > 12
        dup = bool(nm) and any(g["name"] == nm for g in bv.get("groups", []))
        # 2026-12-10 사용자 결정(D-136): 보기 전용(403)이 먼저, 그 밖의 오류가 여럿 맞으면 그중 어느 것으로 답해도 맞음
        # (2026-12-12 올릴 변경 검토: 예전엔 '장비 번호 틀림 + 이름 중복' 한 경우만 받아 줬음 → 맞는 오류 모두로 넓힘)
        fits = ([(403, "FORBIDDEN", "R-AUTH-001-V2-2")] if role == "VIEWER" else
                [x for x, hit in (((400, "BAD_REQUEST", "R-GRP-002-4"), bad_nm or not okids), ((409, "DUPLICATE", "R-GRP-002-5"), dup),
                                  ((409, "IN_OTHER_GROUP", "R-GRP-001-4"), bool(other))) if hit])
        want = next((x for x in fits if x[0] == st and x[1] == code), fits[0] if fits else (201, None, "R-API-001-1"))
    elif method == "DELETE" and p0.startswith("/api/groups/"):
        nm = p0.split("/", 3)[3]
        exists = any(g["name"] == nm for g in bv.get("groups", []))
        used = any(s.get("enabled") and s.get("target") == "G:" + nm for s in bv.get("schedules", []))
        want = ((403, "FORBIDDEN", "R-AUTH-001-V2-2") if role == "VIEWER" else (404, "NOT_FOUND", "R-API-002-2") if not exists
                else (409, "IN_USE", "R-GRP-003-2") if used else (200, None, "R-API-001-1"))
    elif method == "POST" and p0 == "/api/schedules":
        nm = body.get("name").strip() if isinstance(body.get("name"), str) else ""
        t = (body.get("set") or {}).get("setTemp")
        bad = (not nm or len(nm) > 12 or not body.get("days") or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(body.get("time", "")))
               or not body.get("set") or (t is not None and not (isinstance(t, int) and 16 <= t <= 30)))
        want = ((403, "FORBIDDEN", "R-AUTH-001-V2-2") if role == "VIEWER" else (400, "BAD_REQUEST", "R-SCH-002-2") if bad
                else (409, "LIMIT", "R-SCH-005-4") if len(bv.get("schedules", [])) >= 20 else (201, None, "R-API-001-1"))
    elif method == "POST" and p0 == "/api/commands" and body.get("emergency") is True:
        bad_shape = body.get("target") != "ALL" or body.get("set") != {"status": "STOP"}
        deny = (403, "FORBIDDEN", "R-GRP-006-7") if role == "VIEWER" else \
            (503, "GATEWAY_OFFLINE", "R-GATEWAY-001-V2-1") if not b["internal"]["gateway_online"] else None
        if bad_shape and deny:
            # 2026-12-05 전체 점검 B9: 모양이 틀린 emergency를 보기 전용·통신 끊김에서 보내면 페이지는 대상·값 형식이 틀렸을 때만 400을
            # 먼저, 아니면 권한(403)·통신(503)을 먼저 냄. 요구사항은 '형식 오류와 권한이 겹칠 때' 순서를 정하지 않아 둘 다 맞음으로 봄
            # (예전엔 400만 맞음으로 봐서 결함 없는 판에서도 잘못 신고할 수 있었음)
            if st not in (400, deny[0]):
                out.append(("R-GRP-006-8", None, "api.status", f"400 또는 {deny[0]}", f"{st} {code or ''}".strip(), f"{method} {path}"))
            want = None
        else:
            want = (400, "BAD_REQUEST", "R-GRP-006-8") if bad_shape else deny
    elif method == "POST" and p0 == "/api/commands" and isinstance(body.get("set"), dict) and "setTemp" in body["set"] and \
            not (type(body["set"]["setTemp"]) is int and 16 <= body["set"]["setTemp"] <= 30):
        # R-API-004-7(2026-12-05 전체 점검 B10): 여러 대 명령도 쓰기 온도는 늘 °C — 16~30 정수 밖(예: °F로 보낸 듯한 80)은
        # 역할·통신과 상관없이 400(페이지도 값 검사를 권한보다 먼저 함). 예전엔 PATCH·예약에서만 봤음
        want = (400, "BAD_REQUEST", "R-API-004-7")
    elif method == "POST" and p0 == "/api/commands" and isinstance(body.get("deviceIds"), list) and st == 202 and role == "ADMIN":
        v = bv
        rej = {x["id"] for x in resp.get("rejected", [])}
        # 처리 중·재부팅 중이던 장비가 요청이 닿기 전에 풀렸으면 받아 주는 것이 맞음(2026-12-06 판정 점검 7: PATCH와 같은 시각 기준)
        should = {i for i in body["deviceIds"] if i in bd and (((i in v.get("processing", []) or i in v.get("rebooting", []))
                                                               and not _free_at_request(i, b, a, api)) or bd[i].get("errorCode")
                                                              or (bd[i].get("locked") and (body.get("set") or {}).get("locked") is not False))}
        if rej != should:
            out.append(("R-API-002-4", None, "rejected", sorted(should), sorted(rej), "여러 대 명령의 거부 목록"))
    if want and (st != want[0] or (want[1] and code != want[1])):
        out.append((want[2], None, "api.status", f"{want[0]} {want[1] or ''}".strip(), f"{st} {code or ''}".strip(), f"{method} {path}"))
    if method == "POST" and p0 == "/api/commands" and st == 409 and code != "NOTHING_ACCEPTED" and not body.get("emergency"):
        out.append(("R-API-002-5", None, "api.status", "409 NOTHING_ACCEPTED", f"{st} {code}", "받은 장비가 없음"))
    ca = api.get("command_after")   # R-API-003-2 명령 결과 = 실제 값 변화
    if isinstance(ca, dict) and ca.get("status") in ("DONE", "PARTIAL", "FAILED"):
        res = {x["id"]: x.get("result") for x in ca.get("devices", [])}
        nfail = sum(1 for r in res.values() if r != "DONE")
        rejected = len(resp.get("rejected", [])) if isinstance(resp, dict) else 0
        want_s = "FAILED" if res and nfail == len(res) else "PARTIAL" if nfail or rejected else "DONE"
        if ca["status"] != want_s:
            out.append(("R-API-003-2", None, "command.status", want_s, ca["status"], f"장비별 {res}, 거부 {rejected}"))
    if method == "GET" and st == 200 and isinstance(resp, dict):
        if p0 == "/api/status":   # R-API-004-2
            want_c = {k: sum(1 for d in _dev(a).values() if f(d)) for k, f in (("run", STATE["운전"]), ("stop", STATE["정지"]), ("off", STATE["통신 불가"]), ("err", STATE["에러"]))}
            if resp.get("counts") != want_c:
                out.append(("R-API-004-2", None, "status.counts", want_c, resp.get("counts"), ""))
        if p0 == "/api/devices" and "group=" in path:   # R-API-004-3
            g = re.search(r"group=([^&]*)", path).group(1)
            want_ids = sorted(i for i in _dev(a) if _group_of(av, i) == (None if g == "-" else g))
            if sorted(x["id"] for x in resp.get("items", [])) != want_ids:
                out.append(("R-API-004-3", None, "items", want_ids, [x["id"] for x in resp.get("items", [])], path))
        if p0 in ("/api/groups", "/api/schedules"):   # R-API-004-4
            key = p0.rsplit("/", 1)[1]
            if resp.get("items") != av.get(key):
                out.append(("R-API-004-4", None, key, av.get(key), resp.get("items"), path))
    return out


def _patched_for_v1(step: dict) -> dict:
    """앞 단계가 기다리지 않고 적용해서 처리 중이던 장비는, 이번 단계에 늦게 반영되므로 v1의 '바뀌면 안 됨' 검사에서 뺌.
    '기다리지 않고 적용' 단계 자체는 아직 반영 전이라 v1 적용 검사를 하지 않음. v2 동작은 v1 검사에 없는 이름이라 그대로 지나감."""
    st = copy.deepcopy(step)
    busy = set(_v2(st["before"]).get("processing", [])) | set(_v2(st["before"]).get("rebooting", []))
    sel0 = st["before"]["internal"].get("selected") or []
    st["all_busy"] = bool(sel0) and all(i in busy for i in sel0)   # 아래에서 선택을 줄이기 전 값(편집 기억 판단용)
    if st.get("state"):   # 이번에 응답하지 않은 장비(응답 없음)는 값이 안 바뀌는 게 맞음 → v1 적용 검사에서 빼고 R-CMD-003-1이 봄
        # 이번 단계에 새로 응답 없음이 됐거나 이번에 명령을 받은 장비만 뺌(2026-12-06 판정 점검 1: 예전엔 오래전부터 응답 없음인
        # 장비를 모든 단계에서 빼서, 그 장비 값이 멋대로 바뀌는 결함을 못 잡았음)
        nr_after = set(_v2(st["state"]).get("no_response", []))
        nr_before = set(_v2(st["before"]).get("no_response", []))
        got_job = {j["id"] for j in _new_jobs(st["before"], st["state"])} if "timing" in st["state"] else nr_after
        busy |= {i for i in nr_after if i not in nr_before or i in got_job}
    if busy and st.get("state"):
        ad = _dev(st["state"])
        for d in st["before"]["internal"]["devices"]:
            if d["id"] in busy:
                d.update({f: ad[d["id"]].get(f) for f in oracle.ALL_FIELDS})
    # 화면 적용에서 페이지가 처리 중·재부팅 중이라 뺀 장비(누르기 전에 바빴고 새 명령을 받지 않음)는 v1 '요청값 반영' 대상에서 뺌(2026-12-01).
    # 빠졌다는 안내·이력은 R-CMD-002-3·5, 바쁜 장비에 또 보냈는지는 R-CMD-002-1이 봄
    if st["action"]["name"] == "apply" and st.get("state") and "timing" in st["state"]:   # 명령 기록이 있는 기록(비어 있어도)
        bv0 = _v2(st["before"])
        nj = _new_jobs(st["before"], st["state"])
        sent = {j["id"] for j in nj}
        out_ = {i for i in set(bv0.get("processing", [])) | set(bv0.get("rebooting", [])) if i not in sent}
        # 보냈지만 응답이 없거나(응답 없음·재부팅 중 도착) 취소된 장비도 '요청값 반영' 대상이 아님(값 그대로는 R-CMD-003-1이 봄). 고장 장비는 v1 차단 검사가 보므로 남김
        bdev0 = _dev(st["before"])
        out_ |= {j["id"] for j in nj if j["result"] in ("FAILED", "CANCELLED") and j["id"] in bdev0
                 and not bdev0[j["id"]].get("errorCode") and bdev0[j["id"]]["status"] != "ERROR"}
        # 앞선 명령이 실패해 '응답 없음'으로 뒤처진 장비는 이번에 새로 반영되지 않았으면 대상에서 뺌(요청하지 않은 값은 보내지 않으므로
        # 패널 값과 달라도 맞음. 2026-12-03 결함 없는 판 7,000동작이 찾음)
        done_now = {j["id"] for j in nj if j["result"] == "DONE"}
        out_ |= {i for i in bv0.get("no_response", []) if i not in done_now}
        sel = st["before"]["internal"]["selected"] or []
        if out_ & set(sel):   # 모두 빠지면 빈 선택 = v1의 '선택 없음 → 장비 안 바뀜' 검사가 봄
            st["before"]["internal"]["selected"] = [i for i in sel if i not in out_]
            st["before"]["internal"]["panel_ref"] = sel[-1]   # 패널 기준 장비(마지막에 고른 장비)는 그대로
    if st["action"]["name"] in ("apply_nowait", "building_off", "quick_power", "api", "group_create", "group_delete", "pick_state", "state_filter",
                                "schedule_create", "schedule_toggle", "schedule_delete", "clock_advance", "clock_set", "local_temp", "local_power",
                                "room_temp", "reboot", "set_fail", "wait", "hist_filter"):
        st["action"] = {"name": "v2:" + st["action"]["name"], "args": st["action"].get("args", {})}
    return st


V2_NOTICE_KEYS = ("처리 중이라", "처리 중인 장비라", "재부팅 중이라", "재부팅 중인 장비라", "응답하지 않아", "예약 '", "다시 불러왔")


def _v2_notice_obs(step: dict) -> list[dict]:
    """v2 안내(처리 중이라 뺌·응답 없음·예약 실행 알림·편집 값 다시 불러옴)와 그때 상황. 뜻이 맞는지는 의미 판정관이 봄
    (카드 R-CMD-002-4·R-CMD-003-4·R-SCH-009-2·R-LOCAL-003-2)."""
    if not step.get("ok") or not step.get("toasts") or not step.get("state") or not _v2(step["state"]):
        return []
    texts = [t["text"] for t in step["toasts"]]
    notice = next((t for t in texts if any(k in t for k in V2_NOTICE_KEYS)), None)
    if not notice:
        return []
    b, a = step["before"], step["state"]
    nj = _new_jobs(b, a)
    nm = lambda ids: sorted(_name(a, i) for i in ids)  # noqa: E731
    bv = _v2(b)
    return [{"type": "v2_notice", "step": step["id"], "action": step["action"]["name"], "toasts": texts, "notice": notice,
             "context": {"동작": step["action"]["name"],
                         "누르기 전 처리 중·재부팅 중 장비": nm(set(bv.get("processing", [])) | set(bv.get("rebooting", []))),
                         "고른 장비": nm(b["internal"]["selected"] or []),
                         "명령을 보낸 장비": nm({j["id"] for j in nj}),
                         "응답 없어 적용 안 된 장비": nm({j["id"] for j in nj if j["result"] == "FAILED"}),
                         "취소된 장비": nm({j["id"] for j in nj if j["result"] == "CANCELLED"}),
                         "새 이력": [f"{h.get('type')} · {h.get('device')} · {h.get('detail')}" for h in _new_hist(b, a)][-12:]}}]


# 카드 글·색이 장비 값과 같은지 보는 v1 검사(규칙, 항목)와 장비 상태를 세어 맞추는 수 검사
CARD_CHECKS = {("R-MODE-001-2", "mode"), ("R-STATE-001-1", "locked"), ("R-STATE-001-1", "status"), ("R-FAN-001-2", "fanSpeed"),
               ("R-MONITOR-001-1", "currentTemp"), ("R-MONITOR-001-2", "setTemp"), ("R-TEMP-002-2", "currentTemp"), ("R-TEMP-002-2", "setTemp"),
               ("R-ERROR-001-1", "errorCode")}
COUNT_CHECKS = {"R-OVERVIEW-001-2", "R-GRP-008-1"}


def _stale_cards(a) -> set:
    """화면을 다시 그리기 전(페이지가 '다시 그릴 예정' 표시를 켬)에 읽었고, 방금(화면 갱신 판정 한도 안에) 명령·재부팅이 끝난 장비.
    그 장비 카드와 상태 수는 아직 옛 값일 수 있음 — 늦은지는 R-UI-001-1이 페이지 시각으로 봄."""
    if not a or not _v2(a).get("render_pending"):
        return set()
    tm = a.get("timing") or {}
    now, lim = tm.get("now"), UI_RENDER_LIMIT_MS or 1000
    if now is None:
        return set()
    ids = {j["id"] for j in tm.get("jobs") or [] if j.get("done") is not None and 0 <= now - j["done"] <= lim}
    return ids | {r["id"] for r in tm.get("reboots") or [] if r.get("end") is not None and 0 <= now - r["end"] <= lim}


def evaluate(rules_v1: list[dict], rules_v2: list[dict], step: dict, ctx: CtxV2, holds=None):
    """(위반, 판정 못 한 카드, 의미 관찰). v1 판정 + v2 판정."""
    viol, unsup, obs = oracle.evaluate(rules_v1, _patched_for_v1(step), ctx, holds)
    try:
        obs = list(obs) + _v2_notice_obs(step)   # v2 안내의 뜻(2층, 의미 판정관 몫, 2026-12-02)
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"v2 안내 관찰: {type(e).__name__}: {str(e)[:80]}")
    by = {r["id"]: r for r in rules_v2}
    raw = []
    for grp, fn in (("v2 상태", lambda: invariant_checks(step["state"])), ("v2 동작", lambda: action_checks(step, ctx))):
        try:
            raw += fn()
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"{grp}: {type(e).__name__}: {str(e)[:80]}")
    # 2026-12-05 전체 점검 B5: 예전 코드는 v1 위반과 같은 장비·항목이면 v2를 거르려 했으나 장비 번호 형식(숫자/글자)이 달라 한 번도
    # 걸러지지 않았음. 지금까지의 모든 실행이 '둘 다 남김'으로 돌았고, 재현은 규칙마다 따로라 하나가 재현 안 돼도 다른 하나가 남는
    # 편이 나아 그대로 둘 다 남김(같은 결함에 맞으면 채점에서 '중복'). v2끼리만 같은 장비·항목을 한 번으로.
    seen: set = set()
    for rid, dev, fld, exp, act, detail in raw:
        if rid not in by or by[rid].get("approval") != "승인":
            continue
        key = (str(dev), fld) if dev is not None else (rid, fld, str(act))
        if key in seen:
            continue
        seen.add(key)
        viol.append({"rule_id": rid, "layer": by[rid]["layer"], "kind": "value", "device": dev, "field": fld,
                     "expected": exp, "actual": act, "detail": detail})
    # 2026-12-05 결함 없는 판 씨앗 2: '기다리지 않고 적용' 직후 명령이 끝난 지 0.04초 만에 읽어, 아직 다시 그리기 전인 카드의 설정 온도가
    # 옛 값 → 잘못된 신고(재현 0/2). 다시 그리기 전 순간의 카드·상태 수 비교만 빼고, 화면 갱신이 늦은지는 R-UI-001-1이 시간으로 봄
    # (카드가 끝내 안 바뀌면 다음 단계에서 '다시 그릴 예정'이 꺼진 뒤 잡힘)
    stale = _stale_cards(step.get("state")) if step.get("ok") else set()
    if stale:
        viol = [v for v in viol if not ((v["rule_id"], v["field"]) in CARD_CHECKS and v["device"] in stale
                                        or v["rule_id"] in COUNT_CHECKS and v["device"] is None)]
    return viol, unsup, obs
