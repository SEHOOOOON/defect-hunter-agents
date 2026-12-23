"""이슈 조립기와 원인 분석 입력 만들기 (PLAN 5절, docs/계약/03).

이슈의 절차·기대·실제·환경·증거는 기록에서 코드가 조립하고, 원인 분석관(AI)은 원인·수정 제안·심각도·요약만 씁니다.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 동작 → 관련 JS 함수(원인 분석관에게 줄 소스 부분)
ACTION_FUNCS = {
    "temp_up": ["adjustPanelTemp"], "temp_down": ["adjustPanelTemp"], "apply": ["applyPanelCommands", "syncPanelFromSelectedDevice"],
    "set_mode": ["setPanelMode"], "set_fan": ["setPanelFan"], "set_lock": ["setPanelLock"], "set_power": ["setPanelPower"],
    "select_card": ["selectUnit", "syncPanelFromSelectedDevice"], "switch_unit": ["switchTempUnit"],
    "toggle_multi": ["toggleMultiSelectMode"], "refresh": ["saveStateToLocalStorage", "window.onload"],
    "setup_error": ["injectSelectedError"], "setup_clear_error": ["clearSelectedError"], "setup_gateway": ["setGatewayState"],
}
# 화면 표시 규칙이면 그리기 함수도 줍니다.
SCREEN_FUNCS = ["renderGrid", "updatePanelUI"]
SCREEN_RULES = ("R-MONITOR", "R-MODE-001-2", "R-MODE-002-1", "R-MODE-002-2", "R-FAN-001-2", "R-TEMP-002-2", "R-TEMP-002-3",
                "R-STATE-001-1", "R-SELECT-001-1", "R-SELECT-001-4", "R-OVERVIEW", "R-ERROR-001-1", "R-GATEWAY-001-1",
                "R-GEN-001", "R-GEN-003", "R-ENV-001-1")


FANS = {"LOW": "약풍", "MED": "중풍", "HIGH": "강풍", "AUTO": "자동"}
MODES = {"COOL": "냉방", "HEAT": "난방", "FAN": "송풍", "DRY": "제습", "AUTO": "자동"}


def describe(step: dict) -> str:
    """동작을 사람이 읽는 문장으로 바꿉니다."""
    n, a = step["name"], step.get("args", {})
    return {
        "select_card": lambda: f"장비 카드 {a.get('dev_id')}번(IDU-{int(a.get('dev_id', 1)) - 1:02d})을 누른다",
        "toggle_multi": lambda: "복수 선택 버튼을 누른다",
        "set_power": lambda: f"전원 {'켜기' if a.get('on') else '끄기'}를 누른다",
        "set_mode": lambda: f"모드 '{MODES.get(a.get('mode'), a.get('mode'))}'를 누른다",
        "temp_up": lambda: "온도 + 버튼을 누른다",
        "temp_down": lambda: "온도 − 버튼을 누른다",
        "set_fan": lambda: f"풍량 '{FANS.get(a.get('fan'), a.get('fan'))}'를 누른다",
        "set_lock": lambda: f"잠금 {'켜기' if a.get('on') else '해제'}를 누른다",
        "apply": lambda: "'적용' 버튼을 누른다",
        "switch_unit": lambda: f"단위 '°{a.get('unit')}'를 누른다",
        "refresh": lambda: "페이지를 새로고침한다",
        "setup_error": lambda: f"(시험 도구) 장비 {a.get('dev_id')}번에 오류 {a.get('code')}를 넣는다",
        "setup_clear_error": lambda: f"(시험 도구) 장비 {a.get('dev_id')}번의 오류를 해제한다",
        "setup_gateway": lambda: f"(시험 도구) 게이트웨이를 {'복구' if a.get('online') else '끊는다'}",
        "setup_role": lambda: f"(시험 도구) 권한을 {'관리자로' if a.get('role') == 'ADMIN' else '보기 전용으로'} 바꾼다",
        **V2_DESCRIBE(a),
    }.get(n, lambda: f"{n} {a}")()


DAYS = "일월화수목금토"
FIELD_KO = {"status": "전원", "mode": "모드", "setTemp": "설정 온도", "fanSpeed": "풍량", "locked": "잠금"}


def set_text(st: dict) -> str:
    """{'status': 'OPERATION', 'fanSpeed': 'HIGH'} → '전원 켜기 · 풍량 강풍'"""
    out = []
    for k, v in (st or {}).items():
        if k == "status":
            out.append("전원 " + ("켜기" if v == "OPERATION" else "끄기" if v == "STOP" else str(v)))
        elif k == "mode":
            out.append("모드 " + MODES.get(v, str(v)))
        elif k == "fanSpeed":
            out.append("풍량 " + FANS.get(v, str(v)))
        elif k == "locked":
            out.append("잠금" if v is True else "잠금 해제" if v is False else f"잠금 {v}")
        elif k == "setTemp":
            out.append(f"설정 온도 {v}")
        else:
            out.append(f"{FIELD_KO.get(k, k)} {v}")
    return " · ".join(out) or "(바꿀 값 없음)"


def _target_text(t: str, ids) -> str:
    if t == "ALL":
        return "전체"
    if t == "DEV":
        return "장비 " + ", ".join(str(i) for i in ids or []) + "번"
    if t == "NG":
        return "그룹 밖 장비"
    return f"그룹 '{t[2:]}'" if t.startswith("G:") else str(t)


def V2_DESCRIBE(a: dict) -> dict:
    """v2 동작의 쉬운 문장(2026-12-02, 이슈 확인표를 혼자 보고 판정할 수 있게)."""
    st = {"run": "운전 중", "stop": "정지", "off": "통신 불가", "err": "에러", "locked": "잠김", "busy": "처리 중", "noresp": "응답 없음"}   # 화면의 이름
    who = (f" (권한 {a.get('role')})" if a.get("role") else "")
    return {
        "apply_nowait": lambda: "'적용' 버튼을 누르고 처리가 끝나기 전에 다음 동작을 한다",
        "group_create": lambda: f"'{a.get('name')}' 그룹을 만든다(장비 {', '.join(str(i) for i in a.get('dev_ids') or []) or '없음'})",
        "group_delete": lambda: f"'{a.get('name')}' 그룹을 지운다",
        "pick_state": lambda: f"현황판에서 {_target_text(a.get('key', ''), [])}의 '{st.get(a.get('state'), a.get('state'))}' 칸을 눌러 장비를 고른다",
        "quick_power": lambda: f"현황판에서 {_target_text(a.get('key', ''), [])}의 장비를 바로 {'켠다' if a.get('on') else '끈다'}",
        "building_off": lambda: "현황판에서 '건물 전체 끄기'를 두 번 눌러 확인한다",
        "state_filter": lambda: f"상태 필터를 '{st.get(a.get('value'), a.get('value')) or '전체'}'로 고른다",
        "schedule_create": lambda: (f"'{a.get('name')}' 예약을 만든다: {'·'.join(DAYS[d] for d in a.get('days') or [])}요일 {a.get('time_')}, "
                                    f"대상 {_target_text(a.get('target', ''), a.get('dev_ids'))}, {set_text(a.get('set_'))}"),
        "schedule_toggle": lambda: f"예약 {a.get('no')}번을 켜거나 끈다",
        "schedule_delete": lambda: f"예약 {a.get('no')}번을 지운다",
        "hist_filter": lambda: f"이력을 종류 '{a.get('type_') or '전체'}', 장비 '{a.get('device') or '전체'}'로 거른다",
        "api": lambda: f"API {a.get('method')} {a.get('path')}{(' ' + str(a.get('body'))) if a.get('body') is not None else ''}{who}",
        "local_temp": lambda: f"(현장 사건) 장비 {a.get('dev_id')}번 현장 리모컨으로 설정 온도 {int(a.get('delta', 0)):+d}",
        "local_power": lambda: f"(현장 사건) 장비 {a.get('dev_id')}번 현장 리모컨으로 {'켠다' if a.get('on') else '끈다'}",
        "room_temp": lambda: f"(현장 사건) 장비 {a.get('dev_id')}번 실내 온도가 {int(a.get('delta', 0)):+d}°C 바뀐다",
        "reboot": lambda: f"(현장 사건) 장비 {a.get('dev_id')}번이 재부팅한다(약 2초)",
        "set_fail": lambda: f"(현장 사건) 장비 {a.get('dev_id')}번이 명령에 {'응답하지 않게 된다' if a.get('on') else '다시 응답한다'}",
        "clock_advance": lambda: f"(시계) 시각을 {a.get('minutes')}분 앞으로 돌린다",
        "clock_set": lambda: f"(시계) {DAYS[int(a.get('day', 0)) % 7]}요일 {a.get('time_')}로 맞춘다",
        "wait": lambda: f"{int(a.get('ms', 0)) / 1000:.1f}초 기다린다",
    }


def compress(steps: list[dict]) -> list[str]:
    """같은 동작이 이어지면 'n번'으로 묶습니다."""
    out, prev, cnt = [], None, 0
    for s in steps + [None]:
        key = None if s is None else (s["name"], tuple(sorted(s.get("args", {}).items())))
        if key == prev:
            cnt += 1
            continue
        if prev is not None:
            out.append(describe(last) + (f" ({cnt}번)" if cnt > 1 else ""))
        prev, cnt, last = key, 1, s
    return out


def stripped_source(target: Path) -> str:
    """원인 분석관이 볼 소스: 원본은 힌트 주석 삭제판, 그 밖의 판은 한 줄 주석을 모두 지운 사본(D-24)."""
    target = Path(target).resolve()
    if target == (ROOT / "target/original/virtual-controller.html").resolve():
        return (ROOT / "target/stripped/virtual-controller.html").read_text(encoding="utf-8")
    lines = target.read_text(encoding="utf-8").split("\n")
    return "\n".join(l for l in lines if not re.match(r"^\s*//", l))


def related_functions(source: str, action_names: list[str], rule_id: str = "", max_lines: int = 220) -> str:
    """동작(과 화면 규칙이면 그리기 함수)에 관련된 JS 함수 본문만 잘라 줍니다."""
    names = [fn for a in action_names for fn in ACTION_FUNCS.get(a, [])]
    if rule_id.startswith(SCREEN_RULES):
        names += SCREEN_FUNCS
    parts = []
    for fn in dict.fromkeys(names):
        pat = r"\n(\s*)window\.onload = function\(" if fn == "window.onload" else rf"\n(\s*)function {fn}\("
        m = re.search(pat, source)
        if not m:
            continue
        start = m.start() + 1
        nxt = re.search(r"\n\s{4}(function \w+\(|window\.\w+ = function)", source[m.end():])
        body = source[start: m.end() + (nxt.start() if nxt else 0)].split("\n")[:max_lines]
        parts.append(f"// ── {fn} ──\n" + "\n".join(body))
    return "\n\n".join(parts)


def cause_input(rule: dict, violation: dict, steps: list[dict], target: Path) -> str:
    src = related_functions(stripped_source(target), [s["name"] for s in steps], rule["id"])
    where = f"장비 {violation['device']}번의" if violation.get("device") is not None else "화면의"
    return (
        "## 결함 (엔진이 찾아 2번 재현함)\n"
        f"- 규칙: {rule['id']} ({rule['source']}) — {rule.get('note', '')}\n"
        f"- 기대: {where} {violation['field']}가 {violation['expected']}\n"
        f"- 실제: {violation['actual']}\n"
        + (f"- 감지기 설명: {violation['detail']}\n" if violation.get("detail") else "")
        + "## 재현 절차\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(compress(steps), 1)) +
        "\n\n## 관련 소스(주석을 지운 사본에서 관련 함수만)\n```javascript\n" + src + "\n```\n"
    )


def split_steps(steps: list[dict]) -> tuple[list[dict], list[dict]]:
    """앞쪽에 몰린 준비 동작만 '준비 단계'로 나눕니다(hunter.repro와 같은 규칙)."""
    k = 0
    while k < len(steps) and steps[k]["name"].startswith("setup_"):
        k += 1
    if any(s["name"].startswith("setup_") for s in steps[k:]):
        return [], list(steps)
    return list(steps[:k]), list(steps[k:])


def issue_markdown(issue_id: str, rule: dict, violation: dict, steps: list[dict], step_ids: list[str],
                   repro: dict, env: dict, cause: dict | None, signature: str, occurrences: int = 1) -> str:
    setup, user = split_steps(steps)
    mixed = not setup and any(s["name"].startswith("setup_") for s in steps)
    where = f"장비 {violation['device']}번" if violation.get("device") is not None else "화면"
    sev = cause["severity_suggested"] if cause else "(원인 분석 전)"
    title = cause["summary"] if cause else f"{rule['id']} 위반: {where} {violation['field']} = {violation['actual']}"
    L = [f"# {issue_id} {title}", "",
         f"- **상태**: 결함 후보(사람 승인 전)",
         f"- **층**: {rule['layer']}{' (P1 기준)' if rule['layer'] == '1층' else ' (P3 추가 기준)'}",
         f"- **심각도 제안**: {sev} (확정은 사람)",
         f"- **규칙**: {rule['id']} — {rule['source']}", "",
         "## 재현 절차", ""]
    if mixed:
        L += ["**절차** (중간에 시험 도구 준비 동작이 섞여 있어 순서대로 적음)", ""]
    else:
        L += ["**준비 단계**", ""]
        L += [f"{i}. {t}" for i, t in enumerate(compress(setup), 1)] or ["- 없음(기본 상태: 정지·냉방·24°C·약풍·잠금 해제, ADMIN, 게이트웨이 온라인)"]
        L += ["", "**사용자 단계**", ""]
    L += [f"{i}. {t}" for i, t in enumerate(compress(user), 1)]
    L += ["", f"**실패한 단계**: 마지막 단계 뒤 {where}의 `{violation['field']}`", "",
          "## 기대 결과와 실제 결과", "",
          f"- 기대: `{violation['field']}`가 {violation['expected']} ({rule['source']})",
          f"- 실제: `{violation['field']}` = **{violation['actual']}**"]
    if violation.get("detail"):
        L += [f"- 감지기 설명: {violation['detail']}"]
    L += ["", "## 증거", "",
          f"- 단계 기록: {step_ids[0]} ~ {step_ids[-1]} (`steps.jsonl`)",
          f"- 재현: 새 창에서 {repro['runs']}번 중 **{repro['reproduced']}번 재현**",
          f"- 재현 스크립트: `{repro['script']}` (SHA-256 앞 16자리 `{repro['sha256'][:16]}`)", "",
          "## 환경", ""] + [f"- {k}: {v}" for k, v in env.items()]
    if cause:
        L += ["", "## 의심 원인 (원인 분석관 제안)", "",
              f"- 위치: {cause['suspected_cause']['location']}",
              f"- 설명: {cause['suspected_cause']['explanation']}", "",
              "## 수정 제안 (글로만 제안, 적용하지 않음)", "", cause["fix_suggestion"]]
    L += ["", "## 증상 서명", "", f"`{signature}` · 발생 횟수 {occurrences}", ""]
    return "\n".join(L)
