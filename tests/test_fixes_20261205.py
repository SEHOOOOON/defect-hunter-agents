"""2026-12-05 로직 변경 점검에서 찾아 고친 것(브라우저·AI 없이).

- 규칙 밖 탐색관 결과 파일(free_hunt.json)의 의심 목록이 숫자에 덮이던 것
- 건물 전체 끄기 때 처리 중이던 앞 명령이 취소되지 않고 반영되는 것을 R-GRP-006-3으로 직접 봄(전에는 R-GRP-006-2로 대신 봐서 못 잡음)
"""
import json
from types import SimpleNamespace

from hunter import free_hunt, oracle_v2


def _st(devs, jobs, now=0):
    return {"internal": {"role": "ADMIN", "gateway_online": True, "devices": devs, "v2": {}}, "screen": {}, "timing": {"now": now, "jobs": jobs}}


def _d(i, fan="LOW", status="OPERATION"):
    return {"id": i, "status": status, "mode": "COOL", "setTemp": 24, "fanSpeed": fan, "locked": False}


def test_free_hunt_file_keeps_lists(tmp_path, monkeypatch):
    (tmp_path / "steps.jsonl").write_text("", encoding="utf-8")
    fh = free_hunt.FreeHunter.__new__(free_hunt.FreeHunter)
    fh.ex, fh.log = SimpleNamespace(out_dir=tmp_path, target="x"), (lambda *_: None)
    fh.shown, fh.calls, fh.taken, fh.actions, fh.reviewed_steps = set(), [], 0, 0, 0
    fh.kept = [{"question_key": "q1", "evidence_id": "E-1", "map_id": "R2-M001", "symptom": "no_change", "element": "카드5"}]
    fh.dropped = [{"question_key": "q2", "dropped": "없는 묶음·단계 ID"}]
    monkeypatch.setattr(fh, "review", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(free_hunt, "MAX_REPRO", 0)   # 재현(브라우저)은 하지 않음
    _, out = fh.finish(tmp_path, "x", "T")
    saved = json.loads((tmp_path / "free_hunt.json").read_text(encoding="utf-8"))
    assert saved["kept"] == 1 and saved["dropped_by_citation"] == 1            # 숫자
    assert saved["kept_items"][0]["question_key"] == "q1"                      # 목록이 남음(전에는 숫자에 덮임)
    assert saved["dropped_items"][0]["dropped"] == "없는 묶음·단계 ID"
    assert out["skipped_over_cap"] == 1


def test_building_off_must_cancel_pending_commands():
    b = _st([_d(i) for i in (4, 5, 6)], [{"id": i, "seq": 1, "sent": 100, "done": None, "result": "PENDING"} for i in (4, 5, 6)], now=150)
    old = [{"id": 4, "seq": 1, "sent": 100, "done": 190, "result": "DONE"},        # 끄기를 보내기 전에 끝남 → 대상 아님
           {"id": 5, "seq": 1, "sent": 100, "done": 700, "result": "CANCELLED"},   # 취소됨 → 맞음
           {"id": 6, "seq": 1, "sent": 100, "done": 650, "result": "DONE"}]        # 끄기 뒤에 반영됨 → 위반
    new = [{"id": i, "seq": 2, "sent": 200, "done": 900, "result": "DONE"} for i in (4, 5, 6)]
    a = _st([_d(4, "HIGH", "STOP"), _d(5, "LOW", "STOP"), _d(6, "HIGH", "STOP")], old + new, now=1000)
    out = []
    oracle_v2._cancel_check(b, a, out, "건물 전체 끄기")
    assert [(x[0], x[1], x[2]) for x in out] == [("R-GRP-006-3", 6, "fanSpeed")]


def test_cancel_check_is_judged_not_covered():
    assert "R-GRP-006-3" not in oracle_v2.COVERED_BY and "R-GRP-006-3" not in oracle_v2.UNJUDGED


# ---- 2026-12-05 사용자 결정(D-120) 판정 ----
def _st2(devs, sel, pend, edited, v2=None, toasts=()):
    s = {"internal": {"role": "ADMIN", "gateway_online": True, "devices": devs, "selected": sel, "pending": pend,
                      "v2": {"edited": edited, "processing": [], "rebooting": [], "no_response": [], **(v2 or {})}}, "screen": {}, "timing": {}}
    return s


def test_editing_reverted_button_is_not_editing():
    """U-14: 버튼을 눌렀다 원래 값으로 되돌리면(편집 항목에는 있으나 값이 같음) 편집 중 아님."""
    devs = [_d(3)]
    assert not oracle_v2._editing(_st2(devs, [3], {"id": 3, **{k: devs[0][k] for k in oracle_v2.PANEL_FIELDS}}, ["fanSpeed"]))
    assert oracle_v2._editing(_st2(devs, [3], {"id": 3, **{k: devs[0][k] for k in oracle_v2.PANEL_FIELDS}, "fanSpeed": "HIGH"}, ["fanSpeed"]))
    # 편집 항목이 아닌 칸이 달라도 편집 중 아님(적용해도 보내지 않음)
    assert not oracle_v2._editing(_st2(devs, [3], {"id": 3, **{k: devs[0][k] for k in oracle_v2.PANEL_FIELDS}, "mode": "HEAT"}, []))


def test_offline_error_device_counts_as_offline():
    """U-15: 통신이 끊긴 동안은 고장 장비도 '통신 불가'."""
    d = {"id": 6, "status": "OFFLINE", "errorCode": "CH05"}
    assert oracle_v2.STATE["통신 불가"](d) and not oracle_v2.STATE["에러"](d)
    assert not oracle_v2.FILTER["err"](d, {}) and oracle_v2.FILTER["off"](d, {})
    e = {"id": 7, "status": "ERROR", "errorCode": "CH05"}
    assert oracle_v2.STATE["에러"](e) and not oracle_v2.STATE["통신 불가"](e)


def test_render_limit_and_new_cards_judged():
    assert oracle_v2.UI_RENDER_LIMIT_MS == 1000 and "R-UI-001-1" not in oracle_v2.UNJUDGED
    src = open(oracle_v2.__file__, encoding="utf-8").read()
    for rid in ("R-CMD-002-8", "R-CMD-004-3", "R-SCH-011-1", "R-SCH-011-2"):
        assert f'"{rid}"' in src


def test_v2_selection_or_shown_change_clears_pressed():
    """결함 없는 판 7,000동작(V2FULL-20261205a)의 잘못된 신고 2건: 현황판 바로 켜기로 선택이 바뀌면 페이지는 편집을 지우는데
    판정의 '누른 값 기억'이 남아 적용 때 요청값을 잘못 셈. 예약·현장 조작으로 보이는 장비가 바뀔 때도 같음."""
    from hunter import oracle

    def step(name, sel_b, sel_a, devs_b=None, devs_a=None):
        db = devs_b or [_d(1)]
        return {"ok": True, "action": {"name": name},
                "before": {"internal": {"selected": sel_b, "devices": db}}, "state": {"internal": {"selected": sel_a, "devices": devs_a or db}}}

    ctx = oracle.Ctx()
    ctx.pressed = {"mode"}
    oracle.update_pressed(step("v2:quick_power", [4], [4, 1]), ctx)
    assert ctx.pressed == set()
    ctx.pressed = {"mode"}
    oracle.update_pressed(step("v2:pick_state", [4, 1], [4, 1]), ctx)   # 현황 칸 고르기는 같은 선택이면 편집이 남음
    assert ctx.pressed == {"mode"}
    oracle.update_pressed(step("v2:clock_advance", [1], [1], [_d(1)], [_d(1, fan="HIGH")]), ctx)
    assert ctx.pressed == set()
    ctx.pressed = {"mode"}
    oracle.update_pressed(step("v2:local_temp", [1], [1], [_d(1), _d(2)], [_d(1), _d(2, fan="HIGH")]), ctx)   # 안 보이는 장비만 바뀜
    assert ctx.pressed == {"mode"}


def test_free_hunt_no_count_cap_but_stops_near_job_end(tmp_path, monkeypatch):
    """2026-12-13 사용자 '재현 상한을 풀자'(D-146): 개수 상한은 없고, 일 끝 시각이 15분 안이면 남은 재현을 건너뜀."""
    (tmp_path / "steps.jsonl").write_text("", encoding="utf-8")
    fh = free_hunt.FreeHunter.__new__(free_hunt.FreeHunter)
    fh.ex, fh.log = SimpleNamespace(out_dir=tmp_path, target="x"), (lambda *_: None)
    fh.shown, fh.calls, fh.taken, fh.actions, fh.reviewed_steps, fh.dropped = set(), [], 0, 0, 0, []
    fh.kept = [{"question_key": f"q{i}", "evidence_id": f"E-{i}", "map_id": "R2-M001", "symptom": "no_change", "element": f"카드{i}"}
               for i in range(25)]
    monkeypatch.setattr(fh, "review", lambda *a, **k: [], raising=False)
    assert free_hunt.MAX_REPRO is None
    monkeypatch.setenv("DH_AI_STEP_END", str(free_hunt.time.time() + 10 * 60))   # 일 끝까지 10분
    _, out = fh.finish(tmp_path, "x", "T")
    assert out["tried"] == 0 and out["skipped_over_cap"] == 25
