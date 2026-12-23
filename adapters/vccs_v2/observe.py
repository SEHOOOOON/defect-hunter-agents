"""우리 가상 관제 화면(v2 판)의 어댑터: 기록 한 단계의 상태에서 식에 쓰는 낱말을 만듭니다(v3 2단계, D-171).

제품마다 바뀌는 것은 이 파일(낱말 이름·어디서 보나·읽는 법)뿐이어야 합니다. 검사 식은 rules/v2/식.yaml.
"""
from __future__ import annotations

import re

# 낱말 → 어디서 보나(D-165: '내부 포함'은 셋 다, '화면·API만'은 화면·API)
VIEWS = {
    "장비": "내부", "그룹": "내부", "처리중": "내부", "응답없음": "내부", "시험고장": "내부", "재부팅중": "내부", "이력길이": "내부", "이력끝": "내부",
    "예약": "내부", "시계": "내부", "거르기": "내부", "역할": "내부", "선택": "내부", "선택순서": "내부", "게이트웨이": "내부",
    "화면_그룹표시": "화면", "화면_배지": "화면", "화면_보이는카드": "화면", "화면_거르기알림": "화면", "화면_그룹목록": "화면",
    "화면_예약목록": "화면", "화면_오늘목록": "화면", "화면_현황판": "화면", "화면_현황판열": "화면",
}


def _gone(sch: dict) -> dict:
    """v3 판은 지운 그룹의 예약을 'X:이름'으로 적음. 이름만 떼어 견주는 식이 같은 이름의 새 그룹으로 잘못 알지 않게 화면 글('지운 그룹 이름')로 바꿈(12-23)."""
    t = sch.get("target") or ""
    return {**sch, "target": f"X:지운 그룹 {t[2:]}"} if t.startswith("X:") else sch


def _ints(d) -> dict:
    return {int(k): v for k, v in (d or {}).items()}


def observe(state: dict) -> dict:
    it, v, sc = state["internal"], state["internal"].get("v2") or {}, state["screen"].get("v2") or {}
    return {
        "장비": {d["id"]: d for d in it["devices"]}, "그룹": v.get("groups", []), "처리중": set(v.get("processing", [])),
        "응답없음": set(v.get("no_response", [])), "시험고장": set(v.get("fail_set", [])), "재부팅중": set(v.get("rebooting", [])), "이력길이": v.get("history_len", 0),
        "이력끝": v.get("history_tail") or [], "예약": [_gone(x) for x in v.get("schedules", [])], "시계": v.get("clock", {}),
        "거르기": v.get("state_filter") or "", "역할": it.get("role"), "선택": set(it.get("selected") or []), "선택순서": list(it.get("selected") or []),
        "게이트웨이": it.get("gateway_online"),
        "화면_그룹표시": _ints(sc.get("group_tags")), "화면_배지": _ints(sc.get("badges")),
        "화면_보이는카드": sc.get("visible_cards"), "화면_거르기알림": sc.get("filter_note") or "",
        "화면_그룹목록": sc.get("group_list") or [], "화면_예약목록": sc.get("schedule_list") or [],
        "화면_오늘목록": sc.get("today_list") or [], "화면_현황판": sc.get("op_table") or {}, "화면_현황판열": sc.get("op_columns") or [],
        "화면_카드글": _ints(state["screen"].get("cards")), "화면_카드꼴": _ints(state["screen"].get("card_cls")),
        "화면_패널": state["screen"].get("panel") or {}, "화면_패널장비": state["screen"].get("panel_unit"),
        "화면_패널온도": state["screen"].get("panel_temp"), "화면_요약": state["screen"].get("overview") or {},
        "화면_지금안내": state["screen"].get("toast_now"), "화면_패널알림": sc.get("panel_note") or "", "화면_선택알림": sc.get("selinfo") or "",
        "대기값": it.get("pending"), "여러대": bool(it.get("multi")), "단위": it.get("unit"),
        "화면갱신대기": bool(v.get("render_pending")), "지금시각": (state.get("timing") or {}).get("now"),
        "재부팅기록": (state.get("timing") or {}).get("reboots") or [], "화면갱신_최대": (state.get("timing") or {}).get("render_max") or 0,
        "편집항목": v.get("edited"),
        "화면_제어글": state["screen"].get("area_text") or "",
        # 사람이 지은 이름(그룹·예약, 지운 그룹은 이력 안 따옴표): 화면 문구가 아니라 입력값(옛 검사기 2026-12-06 리허설에서 배운 점)
        "사용자이름": {str(x.get("name") or "") for x in list(v.get("groups") or []) + list(v.get("schedules") or []) if isinstance(x, dict)}
                     | {m for h in (v.get("history_tail") or []) if isinstance(h, dict) for m in re.findall(r"'([^']{1,40})'", str(h.get("detail") or ""))},
    }


VIEWS.update({"동작": "동작", "인자": "동작", "전": "동작", "페이지오류": "화면", "사람동작": "동작", "API": "API", "안내": "화면", "새이력": "내부", "명령": "내부",
              "요청때_바쁨": "내부", "화면_옛값장비": "내부",
              "화면_카드글": "화면", "화면_카드꼴": "화면", "화면_패널": "화면", "화면_패널장비": "화면", "화면_패널온도": "화면",
              "화면_요약": "화면", "화면_지금안내": "화면", "화면_패널알림": "화면", "화면_선택알림": "화면",
              "대기값": "내부", "여러대": "내부", "단위": "내부", "화면갱신대기": "내부", "지금시각": "내부", "재부팅기록": "내부", "화면갱신_최대": "내부",
              "화면_제어글": "화면", "사용자이름": "내부", "편집항목": "내부"})


def observe_step(step: dict) -> dict:
    """한 단계(동작 하나): 동작 뒤 낱말 + 전(동작 전 낱말) + 동작·API·안내·새 이력·명령 기록."""
    b, a = step["before"], step["state"]
    env = observe(a)
    env["전"] = observe(b)
    env["전"]["명령"] = ((b.get("timing") or {}).get("jobs") or [])
    env.update({"동작": step["action"]["name"], "인자": step["action"].get("args") or {},
                "안내": [t["text"] for t in step.get("toasts", [])], "명령": (a.get("timing") or {}).get("jobs") or [],
                # 브라우저가 잡은 페이지 오류와 '사람 동작인가'는 탐색 엔진이 남기는 값이라 제품과 상관없음
                # shortcut: 어댑터마다 같은 두 줄을 두게 됨, 어댑터가 둘 이상이 되면 엔진 쪽 기본 낱말로 옮김
                "페이지오류": step.get("page_errors") or [], "사람동작": step.get("kind") == "user"})
    from hunter.oracle_v2 import _stale_cards   # shortcut: 옛 검사기를 지울 때 이 파일로 옮김
    # 다시 그리기 전에 읽어 카드·상태 수가 아직 옛 값일 수 있는 장비(관찰의 한계라 어댑터 몫, 늦은지는 화면 갱신 카드가 봄)
    env["화면_옛값장비"] = _stale_cards(a) if step.get("ok") else set()
    last = (env["전"]["이력끝"] or [{}])[-1].get("n", 0)
    env["새이력"] = [h for h in env["이력끝"] if h.get("n", 0) > last]
    api = step.get("api")
    env["API"] = None
    if api:
        resp = api.get("response") if isinstance(api.get("response"), dict) else {}
        env["API"] = {"방법": api["method"], "경로": api["path"].split("?")[0], "주소": api["path"], "본문": api.get("body") or {},
                      "역할": api.get("role") or b["internal"]["role"] or "ADMIN", "상태": api.get("status"), "응답": api.get("response"),
                      "오류코드": (resp.get("error") or {}).get("code") if isinstance(resp.get("error"), dict) else None}
        # 요청이 페이지에 닿은 순간에도 처리 중·재부팅 중이던 장비(앞 상태를 읽은 뒤 풀린 장비는 뺌). 관찰이라 어댑터 몫
        from hunter.oracle_v2 import _free_at_request   # shortcut: 옛 검사기를 지울 때 이 함수를 이 파일로 옮김
        busy = env["전"]["처리중"] | env["전"]["재부팅중"]
        env["요청때_바쁨"] = {i for i in busy if not _free_at_request(i, b, a, api)}
    else:
        env["요청때_바쁨"] = set()
    return env


# 낱말 사전: 식을 쓰는 AI와 사람이 보는 설명(이 제품의 관찰을 쉬운 말로). 동작 뒤 값이 기본이고, 동작 전 값은 '전.낱말'
DESCRIBE = {
    "장비": "{장비 번호: {id, name, status(OPERATION·STOP·OFFLINE), currentTemp, setTemp, mode, fanSpeed, locked, errorCode}} — 장비의 실제 값",
    "그룹": "[{name, ids}] — 그룹 이름과 든 장비 번호", "처리중": "명령을 받아 처리 중인 장비 번호 집합",
    "응답없음": "명령에 응답하지 않은 장비 번호 집합(제품이 스스로 붙인 표시)",
    "시험고장": "시험 도구로 '응답하지 않음' 고장을 걸어 둔 장비 번호 집합(우리가 넣은 사실 — 제품 표시가 틀려도 믿을 수 있음, 12-20 D-182)", "재부팅중": "재부팅 중인 장비 번호 집합",
    "이력길이": "이력 줄 수", "이력끝": "최근 이력 [{n(번호), t(시각 글), type(제어·알람·예약…), device(장비 이름), detail}]",
    "예약": "[{no, name, days(요일 0~6), minute(0시부터 분), target(ALL·D:번호들·G:그룹·X:지운 그룹 이름), set{항목: 값}, enabled}]",
    "시계": "{day, minute} — 제품 안 예약 시계", "거르기": "상태 거르기 열쇠(run·stop·err·off·locked·busy·noresp, 없으면 빈 글)",
    "역할": "화면 사용자 권한(ADMIN·VIEWER)", "선택": "화면에서 고른 장비 번호 집합", "선택순서": "고른 장비 번호를 고른 순서대로 놓은 목록(마지막이 가장 최근)", "게이트웨이": "통신이 이어져 있으면 True",
    "화면_그룹표시": "{장비 번호: 카드에 보이는 그룹 이름(없으면 빈 글)}", "화면_배지": "{장비 번호: 카드 배지 글 목록(처리 중·응답 없음·재부팅 중…)}",
    "화면_보이는카드": "거르기 뒤 화면에 보이는 카드의 장비 번호 목록", "화면_거르기알림": "거르는 중 알림 글",
    "화면_그룹목록": "그룹 목록 줄 글들", "화면_예약목록": "예약 목록 줄 글들", "화면_오늘목록": "오늘의 예약 줄 글들",
    "화면_현황판": "{줄(운전·정지·통신 불가·에러): {열 이름: 수}}", "화면_현황판열": "현황판 열 이름 목록",
    "동작": "이번 동작 이름(동작 목록의 이름)", "인자": "이번 동작의 인자 {이름: 값}",
    "페이지오류": "이번 동작 중 브라우저가 잡은 페이지 오류 글 목록(없으면 빈 목록)", "사람동작": "이번 동작이 사람이 하는 조작이면 True(시험 도구로 넣은 사건이면 False)",
    "API": "API로 보낸 요청이면 {방법, 경로(? 앞), 주소(전체), 본문, 역할, 상태(번호), 오류코드, 응답}, 아니면 None. 성공 응답 모양: GET /api/devices {count, items[장비]}, GET /api/devices/{id} 장비 = {id, name, group(그룹 이름 또는 None), status, mode, setTemp, currentTemp, unit, fanSpeed, locked, errorCode, processing, noResponse, rebooting}, GET /api/status {counts{run, stop, off, err}, byGroup{그룹 이름: 같은 네 수}, ungrouped, avgCurrentTemp, unit}, GET /api/commands/{번호} {id, status(PENDING·DONE·PARTIAL·FAILED), devices[{id, result, durationMs}], durationMs}, POST /api/commands {commandId, status, accepted[{id}], rejected}, GET /api/history {count, items[{n, t, type, device, detail}]}, GET /api/groups·/api/schedules {items}",
    "안내": "이번 동작 중 뜬 안내(토스트) 글 목록", "새이력": "이번 동작 중 새로 생긴 이력 줄(이력끝과 같은 모양)",
    "명령": "명령 기록 [{id(장비), seq, sent(보낸 시각 ms), done(끝난 시각, 안 끝났으면 None), result(DONE·FAILED·PENDING…), set({항목: 요청한 값}, 바꿀 항목만 — 12-22 전 기록에는 없으니 c.get('set')으로 봄)}]",
    "요청때_바쁨": "API 요청이 제품에 닿은 순간에 처리 중·재부팅 중이던 장비 번호 집합(상태를 읽은 뒤 풀린 장비는 뺌)",
    "화면_옛값장비": "화면을 다시 그리기 전에 읽어 카드·상태 수가 아직 옛 값일 수 있는 장비 번호 집합",
    "화면_카드글": "{장비 번호: 카드에 보이는 글 전체(예: '❄️ 냉방 약풍 25.0°C 24.0°C 16.0 ~ 30.0 IDU-00')}. 잠금·통신 불가는 이 글로 보지 말 것(거르기로 숨은 카드는 옛 기록에서 숨은 글까지 읽힘, 12-22) — 화면_카드꼴의 locked·state-offline으로 봄",
    "화면_카드꼴": "{장비 번호: 카드의 class 글(예: 'ac-device-card mode-cool state-stop', 상태는 state-run·state-stop·state-error·state-offline, 잠금 표시는 locked, 고른 카드는 selected)}. 낱말 하나를 볼 때는 .split()으로 나눠서 봄",
    "화면_패널": "{active(제어 패널 열림), info(패널 정보 글), temp_up_disabled·temp_down_disabled(온도 올림·내림 단추가 막혔으면 True), limit(제한 온도 글), mode·fan·lock·power(켜진 단추 이름 목록 — 예: ['det-mode-cool'], ['det-fan-low'], ['det-lock-on-btn'](잠금)·['det-lock-off-btn'](해제), ['det-power-on-btn']·['det-power-off-btn'], 오류·통신 불가면 power는 빈 목록)}", "화면_패널장비": "제어 패널에 보이는 장비 이름",
    "화면_패널온도": "제어 패널에 보이는 설정 온도 글(예: '75°F')", "화면_요약": "{run: 운전 수 글, stop: 정지 수 글, error: 오류 수 글} — 위쪽 요약",
    "화면_지금안내": "지금 떠 있는 안내 글(없으면 None)", "화면_패널알림": "적용 단추 위 알림 글", "화면_선택알림": "선택 알림 글(예: '선택 1대')",
    "대기값": "제어 패널에서 고쳐 두고 아직 적용하지 않은 값 {id, status, setTemp, mode, fanSpeed, locked}(없으면 None)",
    "여러대": "여러 대 선택 모드면 True", "단위": "온도 단위('C' 또는 'F'). 장비 값은 늘 °C 정수로 저장",
    "화면갱신대기": "제품이 '화면을 다시 그릴 예정' 표시를 켜 두었으면 True(요구사항의 render_pending)",
    "지금시각": "제품 안 시각(ms, 명령 기록의 sent·done과 같은 잣대)",
    "재부팅기록": "[{id(장비), start(시작 ms), end(끝 ms, 안 끝났으면 None)}]",
    "화면갱신_최대": "지금까지 '화면을 다시 그릴 예정' 표시가 가장 오래 켜져 있던 시간(ms). 이번 단계에 늦었는지는 전.화면갱신_최대보다 늘었는지로 봄",
    "전": "동작 전 값 묶음: 전.장비, 전.처리중, 전.명령 …(위 낱말과 같은 이름)",
    "화면_제어글": "제어 영역(카드·패널·현황판)에 보이는 글 전체를 줄바꿈으로 이은 것 — 화면 문구 검사(영어·깨진 글자)는 이것만 봄",
    "편집항목": "패널에서 사람이 바꾸고 아직 적용하지 않은 항목 목록(비었으면 편집 중 아님, None이면 기록에 없음) — 요구사항의 '편집 중'",
    "사용자이름": "사람이 지은 이름의 집합(그룹·예약 이름, 이력에 따옴표로 남은 이름) — 화면 문구가 아니라 입력값이라 문구 검사에서 뺌"
}
assert set(DESCRIBE) == set(VIEWS), "낱말마다 설명이 있어야 함"
