"""AI 의심 정리(hunter/suspect_view.py)와 새 버튼 알림(hunter/buttons.py)."""
import json

from hunter import report_run, suspect_view as sv


def state(enabled=True, status="STOP", rebooting=(), day=1):
    return {"internal": {"devices": [{"id": n, "status": status if n == 3 else "STOP", "mode": "COOL", "setTemp": 24, "fanSpeed": "LOW",
                                      "locked": False, "errorCode": None} for n in range(1, 17)],
                         "gateway_online": True, "role": "ADMIN",
                         "v2": {"clock": {"day": day, "minute": 480}, "rebooting": list(rebooting), "schedules": [
                             {"name": "아침", "enabled": enabled, "days": [1], "minute": 500}, {"name": "예약", "enabled": False, "days": [1], "minute": 510}]}}}


def rec(n, name, a, b):
    return {"id": f"E-T-{n:05d}", "action": {"name": name}, "before": a, "state": b}


def test_앞서_끈_예약과_재부팅을_사실로_붙임():
    window = [rec(1, "schedule_toggle", state(True), state(False)), rec(2, "reboot", state(False), state(False, rebooting=[3])),
              rec(3, "clock_advance", state(False, rebooting=[3]), state(False))]
    text = "\n".join(sv.facts(window, "예약 '아침'이 실행되지 않았고 IDU-02도 그대로임"))
    assert "켜거나 끈다」에서 켜짐, 월 08:20 → 꺼짐, 월 08:20" in text     # 언제 껐는지
    assert "IDU-02(장비 3번) 마지막 동작 직전: 정지 · 냉방 · 24°C · 약풍 · 재부팅 중. 그 전에 바뀐 일" in text and "‘재부팅 중’ 생김" in text
    assert "예약 '예약' 마지막" not in text                                      # 흔한 말과 같은 이름은 따옴표 안일 때만


def test_요일이_다른_예약을_알려_줌():
    text = "\n".join(sv.facts([rec(1, "wait", state(day=2), state(day=2))], "오늘 예약에 아무것도 없음"))
    assert "화면 시계 화요일 08:00" in text and "예약 '아침' 오늘 아님(월)" in text


def test_정리한_것이_없어도_의심은_모두_보고서에_나옴(tmp_path):
    led = {"run_id": "T", "arm": "ai_team", "target": {"name": "판"}, "counts": {"actions": 1, "exec_errors": 0}, "calls": [], "stopped": None,
           "coverage": {"cells_filled": 1, "cells_total": 2}, "outside": {"suspects": [{"id": "F-1", "expectation": "하나"}, {"id": "F-2", "expectation": "둘"}]}}
    (tmp_path / "ledger.json").write_text(json.dumps(led), encoding="utf-8")
    assert all(x in report_run.render(tmp_path) for x in ("하나", "둘", "2건"))
    (tmp_path / "의심.json").write_text(json.dumps([{"id": i, "사실": ["사실" + i], "동작들": [{"name": "refresh"}], "줄임": True} for i in ("F-1", "F-2")]), encoding="utf-8")
    (tmp_path / "버튼.json").write_text(json.dumps({"새로 생김": ["#btn-new"], "없어짐": []}), encoding="utf-8")
    page = report_run.render(tmp_path)
    led["outside"]["suspects"].append({"id": "F-3", "expectation": "정리에서 빠진 것"})
    assert all(x in page for x in ("하나", "둘", "사실F-1", "사실F-2", "#btn-new"))
    (tmp_path / "ledger.json").write_text(json.dumps(led), encoding="utf-8")
    assert "정리에서 빠진 것" in report_run.render(tmp_path)


def test_내부_번호를_읽을_수_있는_말로_바꿈():
    used: list[str] = []
    got = report_run.plain("E-A-1-00012에서 REQ-SCH-004·009는 R-SCH-004-2와도 어긋남(R3-M090). M201·M208에서도 같음", {"E-A-1-00012": "'적용' 버튼을 누른다"},
                           {"REQ-SCH-004": "가", "REQ-SCH-009": "나"}, used)
    assert got == "전체 기록의 12번째 동작('적용' 버튼을 누른다)에서 요구사항 1번·요구사항 2번은 요구사항 1번과도 어긋남. 다른 기록 2곳에서도 같음"
    assert used == ["REQ-SCH-004", "REQ-SCH-009"]
    assert "REQ-NONE-001" in report_run.plain("REQ-NONE-001은", {}, {}, [])   # 모르는 번호는 지우지 않음


def test_의심_카드는_사람에게_묻는_말이_제목이고_글을_그대로_끼워_넣지_않음(tmp_path):
    s = {"id": "F-1", "question_key": "꺼도 되나요?", "expectation": "<b>켜짐</b>", "reason": "", "quote": "꺼짐"}
    page = report_run.suspect_card(1, s, {"사실": [], "동작들": [{"name": "refresh"}, *[{"name": "apply"}, {"name": "refresh"}] * 5], "줄임": False}, {}, tmp_path)
    assert "<h3>1. 꺼도 되나요?</h3>" in page and "&lt;b&gt;켜짐" in page and "앞 준비 동작 5개 펼치기" in page and "← 이때 보입니다" in page
    v = {"사실": [], "동작들": [{"name": "refresh"}], "줄임": False}
    page = report_run.suspect_card(1, s, {**v, "다시 나옴": False}, {}, tmp_path)            # 지금은 안 나오는 의심을 나온다고 적지 않음
    assert "나오지 않았습니다" in page and "← 이때 보입니다" not in page
    assert "← 이때 보입니다" not in report_run.suspect_card(1, s, {**v, "견줄 동작들": [{"name": "apply"}]}, {}, tmp_path)


def test_바뀐_칸은_자리끼리_견줌():
    assert sv._diff("정지 · 자동 · 24°C · 약풍", "정지 · 냉방 · 24°C · 자동 · 잠김") == "자동 → 냉방 · 약풍 → 자동 · ‘잠김’ 생김"


def test_요구사항의_확인_기준도_보여_줌():
    assert "잠금" in report_run.requirements()["REQ-SCH-004"].split("확인 기준")[1]


def test_새_버튼을_카드와_팝업_안에서도_알아챔(tmp_path):
    from pathlib import Path

    from playwright.sync_api import sync_playwright

    from hunter import buttons
    page = (Path(sv.ROOT) / "target/v3_base/virtual-controller.html").read_text(encoding="utf-8")
    for a, b in (("<h3>예약 운전</h3>", '<h3>예약 운전</h3><button id="copy-book">예약 복사</button>'),
                 ('<span class="card-lock-indicator">', '<button>예약 보기</button><span class="card-lock-indicator">'),
                 ('id="v2-hist-filter"', 'id="v2-hist-filter-x"'),
                 ('+10분</button>', '+10분</button><button>+30분</button>')):   # 숫자만 다른 새 버튼
        assert page.count(a) == 1, a
        page = page.replace(a, b)
    board = tmp_path / "virtual-controller.html"
    board.write_text(page, encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        got = buttons.changed(browser, board)
        browser.close()
    assert "#copy-book" in got["새로 생김"] and any(x.endswith("button:예약 보기") for x in got["새로 생김"]), got
    assert "#vN-hist-filter" in got["없어짐"]
    assert any(x.endswith("button:+N분") for x in got["새로 생김"]), got


def test_절차를_줄여도_그때_상황은_남김(tmp_path):
    """'통신을 끊었는데 …' 의심에서 통신 끊기까지 지우면 사람이 AI 착각으로 넘김(12-23 검토)."""
    import json
    from pathlib import Path

    from playwright.sync_api import sync_playwright

    from hunter import engine
    board = Path(sv.ROOT) / "target/v3_base/virtual-controller.html"
    steps = [{"name": "select_card", "args": {"dev_id": 3}}, {"name": "setup_gateway", "args": {"online": False}},
             {"name": "switch_unit", "args": {"unit": "F"}}, {"name": "switch_unit", "args": {"unit": "C"}}]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v = engine.open_vccs(browser, board)
        recs = [{**v.run(s), "id": f"E-T-{n}", "charter_id": "CH-1"} for n, s in enumerate(steps, 1)]
        v.close()
        browser.close()
    (tmp_path / "steps.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    sus = {"seq_a": steps, "symptom": "wrong_text", "evidence_ids": ["E-T-4"]}
    rows = {r["id"]: r for r in sv.write(tmp_path, board, [{**sus, "id": "X-1", "quote": "IDU-02"}, {**sus, "id": "X-2", "quote": "IDU-02", "evidence_ids": ["없음"]}], log=lambda *_: None)}
    assert [s["name"] for s in rows["X-1"]["동작들"]] == ["setup_gateway", "switch_unit"], rows
    assert rows["X-1"]["줄임"] and rows["X-2"]["동작들"] == steps and not rows["X-2"]["줄임"]


def test_card_says_when_it_was_not_checked_again(tmp_path):
    from hunter import report_run
    card = lambda again: report_run.suspect_card(1, {"id": "F-1", "expectation": "기대"}, {"사실": [], "동작들": [], "줄임": False, "다시 나옴": again}, {}, tmp_path)  # noqa: E731
    assert "확인하지 못함" in card(None) and "만들 때도 나옴" in card(True)
    assert "나오지 않았습니다" in card(False) and "만들 때도 나옴" not in card(False)
