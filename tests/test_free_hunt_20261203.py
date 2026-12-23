"""규칙 밖 탐색관(D-117): 화면 변화 지도·인용 검사·나눠 보내기·라운드 흐름(브라우저·AI 없이)."""
import json
from types import SimpleNamespace

from hunter import free_hunt, screen_map


def _scr(card5="❄️ 냉방 약풍 24.0°C IDU-04", toast_today=None, sel="선택 1대"):
    return {"cards": {"5": card5, "6": "❄️ 냉방 약풍 24.0°C IDU-05"}, "card_cls": {"5": "ac-device-card mode-cool", "6": "ac-device-card mode-cool"},
            "panel": {"info": "ID: 5", "limit": "제한 온도: 16.0 ~ 30.0 (°C)", "mode": [], "fan": [], "lock": [], "power": [],
                      "temp_up_disabled": False, "temp_down_disabled": False, "active": True},
            "panel_temp": "24.0°C", "panel_unit": "°C", "overview": {"run": "0"},
            "v2": {"today_list": toast_today or [], "selinfo": sel, "badges": {}, "group_tags": {}}}


def _state(scr):
    return {"internal": {"role": "ADMIN", "gateway_online": True, "multi": False, "unit": "C", "selected": [5], "v2": {}}, "screen": scr}


def _rec(i, name, before, after, toasts=(), charter="CH-T1", args=None):
    return {"id": f"E-T-{i:05d}", "action": {"name": name, **({"args": args} if args else {})}, "ok": True, "charter_id": charter,
            "before": _state(before), "state": _state(after), "toasts": [{"text": t} for t in toasts]}


def test_map_groups_and_merges_cards():
    a, b = _scr(), _scr(card5="🔒 잠금 ❄️ 냉방 약풍 24.0°C IDU-04")
    recs = [_rec(1, "apply", a, b, ["1대 적용 완료"]), _rec(2, "apply", a, b, ["1대 적용 완료"]), _rec(3, "temp_up", a, a)]
    groups, keys = screen_map.build(recs)
    assert len(keys) == 2
    ap = next(g for g in groups if g["동작"] == "apply")
    assert ap["횟수"] == 2 and ap["바뀐 요소"] == ["카드"] and ap["안내 모양"] == ["N대 적용 완료"]
    assert groups[0]["동작"] == "temp_up"           # 드문 것부터
    again, _ = screen_map.build(recs, shown=keys)
    assert again == []                                # 이미 본 묶음은 다시 안 보냄


def test_same_change_on_many_cards_is_one_line():
    a = _scr()
    a["cards"]["6"] = a["cards"]["5"].replace("04", "05")
    b = json.loads(json.dumps(a))
    for k in ("5", "6"):
        b["cards"][k] = b["cards"][k].replace("냉방", "난방")
    _, raw = screen_map.step_diff(_rec(1, "apply", a, b))
    assert any(r.startswith("카드 2개(5·6)") for r in raw)


def test_api_actions_grouped_by_shape_not_values():
    a = _scr()
    r1 = _rec(1, "api", a, a, args={"method": "PATCH", "path": "/api/devices/3", "body": {"setTemp": 22}, "role": None})
    r2 = _rec(2, "api", a, a, args={"method": "PATCH", "path": "/api/devices/9", "body": {"setTemp": 28}, "role": None})
    r1["api"] = r2["api"] = {"status": 200, "response": {"ok": True}}
    assert screen_map.shape(r1) == screen_map.shape(r2)
    assert any(x.startswith("API 응답: 200") for x in screen_map.step_diff(r1)[1])


def test_citation_check():
    fh = free_hunt.FreeHunter.__new__(free_hunt.FreeHunter)
    fh.kept, fh.dropped = [], []
    a, b = _scr(), _scr(toast_today=["08:00 예약 — IDU-04"])
    rec = _rec(7, "schedule_toggle", a, b, ["예약을 껐습니다."])
    groups = [{"map_id": "R3-M001", "예시": [{"id": rec["id"]}]}]
    recs = {rec["id"]: rec}
    base = {"map_id": "R3-M001", "evidence_id": rec["id"], "expectation": "끈 예약은 오늘 예약에 없어야 함", "reason": "REQ-SCH", "question_key": "q"}
    fh._check([{**base, "symptom": "wrong_text", "quote": "08:00 예약"},            # 화면에 있음 → 남김
               {**base, "symptom": "wrong_text", "quote": "없는 글입니다"},          # 없음 → 버림
               {**base, "symptom": "no_change", "element": "카드5"},               # 실제로 안 바뀜 → 남김
               {**base, "symptom": "no_change", "element": "오늘 예약"},            # 실제로 바뀜 → 버림
               {**base, "map_id": "R3-M999", "symptom": "wrong_text", "quote": "08:00 예약"}], groups, recs)
    assert len(fh.kept) == 2 and len(fh.dropped) == 3


def test_split_chunks():
    groups = [{"map_id": f"M{i}", "x": "가" * 100} for i in range(10)]
    parts = free_hunt._split(groups, 350)
    assert sum(len(p) for p in parts) == 10 and all(len(json.dumps(p, ensure_ascii=False)) < 800 for p in parts)


def test_review_round_with_fake_ai(tmp_path, monkeypatch):
    a, b = _scr(), _scr(card5="🔒 잠금 ❄️ 냉방 약풍 24.0°C IDU-04")
    lines_ = [_rec(1, "select_card", a, a, args={"dev_id": 5}), _rec(2, "apply", a, b, ["1대 적용 완료"])]
    lines_[0].pop("before")
    lines_[1].pop("before")   # records()가 앞 단계 상태로 채움
    lines_[0]["before"] = _state(a)
    (tmp_path / "steps.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines_) + "\n", encoding="utf-8")
    seen = {}

    def fake_call(role, prompt, text, schema, max_turns=2):
        seen["text"] = text
        mid = json.loads(text.split("```json\n")[-1].split("\n```")[0])[0]
        return ({"suspicions": [{"map_id": mid["map_id"], "evidence_id": mid["예시"][0]["id"], "symptom": "no_change", "element": "카드6",
                                 "expectation": "x", "reason": "y", "question_key": "z"}],
                 "charters": [{"charter_id": "CH-F2-1", "goal": "g", "steps": [{"name": "refresh"}]}]},
                {"calls": [{"role": role, "total_cost_usd": 0.01}]})

    monkeypatch.setattr(free_hunt.claude_runner, "call", fake_call)
    fh = free_hunt.FreeHunter(SimpleNamespace(out_dir=tmp_path, target="x"), log=lambda *_: None)
    chs = fh.review(2, "요청함")
    assert chs and chs[0]["charter_id"] == "CH-F2-1"
    assert "요구사항 문서(SRS v2)" in seen["text"] and "규칙 카드" not in seen["text"].split("## 화면 변화 지도")[1]
    assert len(fh.kept) == 1 and len(fh.calls) == 1
    assert fh.review(3, None) == [] and len(fh.calls) == 1   # 새 묶음이 없고 계획 요청도 없으면 AI를 안 부름


def test_report_counts_backed_by_rule_free_ai():
    from evaluation import report
    arms = {"ai_team": {"defects": {("V1", k): {"found_by": k} for k in "abc"}, "ran": {"V1"},
                        "src": {("V1", "a"): {"규칙 밖 탐색"}, ("V1", "b"): {"규칙 밖 탐색", "공통"}, ("V1", "c"): {"규칙 밖 방향"}}},
            "code_only": {"defects": {}, "ran": {"V1"}}}
    text = "\n".join(report.contribution_section(arms, [("V1", "a"), ("V1", "b"), ("V1", "c")]))
    line = next(x for x in text.splitlines() if "판정 코드가 놓친 것" in x)
    assert "1개(그중 규칙 밖 탐색관 1개)" in line and "V1/a" in line and "V1/b" not in line and "V1/c" not in line
    assert "| " + report.SOURCE_NAME["규칙 밖 방향"] + " | 1 | 1 |" in text


def test_history_popup_rows_in_map():
    """2026-12-05 점검 문제점 5: 이력 팝업 표(이력 거르기 단계의 hist_rows)를 지도·인용 검사가 읽음."""
    a = _scr()
    r = _rec(1, "hist_filter", a, a, args={"type_": "예약", "device": ""})
    r["hist_rows"] = [["4", "월 08:00", "예약", "-", "예약 1번 끔"], ["3", "월 08:00", "예약", "-", "예약 추가"]]
    _, raw = screen_map.step_diff(r)
    assert any(x.startswith("이력 화면(거른 결과): 2줄") and "예약 1번 끔" in x for x in raw)
    assert "이력 화면" in screen_map.shape(r)[1]
    assert "예약 1번 끔" in screen_map.text_after(r)
    r2 = _rec(2, "hist_filter", a, a, args={"type_": "알람", "device": ""})
    r2["hist_rows"] = []
    assert "이력 화면(비었음)" in screen_map.shape(r2)[1]   # 빈 결과는 다른 묶음


def test_citation_check_sees_what_ai_saw_in_api_answer():
    """AI에게 보여 준 API 응답·페이지 오류를 인용하면 남고, 지어낸 인용은 버려짐(U-49, 2026-12-22)."""
    fh = free_hunt.FreeHunter.__new__(free_hunt.FreeHunter)
    fh.kept, fh.dropped = [], []
    a = _scr()
    rec = _rec(8, "api", a, a, args={"method": "PATCH", "path": "/api/devices/3", "body": {"setTemp": 22}, "role": None})
    rec["api"] = {"status": 200, "response": {"applied": True, "ignoredFields": ["status", "mode"], "note": "가" * 300, "tail": "끝에 있는 값"}}
    rec["page_errors"] = ["TypeError: x is undefined"]
    groups, _ = screen_map.build([rec])
    it = lambda q: {"map_id": groups[0]["map_id"], "evidence_id": rec["id"], "symptom": "wrong_text", "quote": q,
                    "expectation": "기대", "reason": "이유", "question_key": q}
    shown = [x for x in groups[0]["예시"][0]["차이"] if x.startswith("API 응답")][0]
    good = ['"ignoredFields": ["status", "mode"]', "API 응답: 200", "끝에 있는 값", "x is undefined", shown]   # shown: 줄여서 '…'로 끝난 줄 그대로
    bad = ['"ignoredFields": ["locked"]', "API 응답: 409", "명령을 보냈습니다"]
    fh._check([it(q) for q in good + bad], groups, {rec["id"]: rec})
    assert [x["quote"] for x in fh.kept] == good[:-1] + [shown.rstrip("…")] and [x["quote"] for x in fh.dropped] == bad
