"""엔진 자체 시험 1: 제품 조작 기초(hunter/vccs)가 동작 목록대로 움직이는지 확인합니다.

- 결함을 찾는 시험이 아니라, 시험 도구가 맞게 누르고 맞게 읽는지 보는 시험입니다.
- 정상판(target/clean)에서 돌립니다. 원본과의 하한 차이(K-01)는 평가 틀 쪽 확인으로 한 번만 봅니다.
"""
from pathlib import Path

import pytest

from hunter.vccs import ACTIONS, ActionError, Vccs

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "target" / "clean" / "virtual-controller.html"
ORIGINAL = ROOT / "target" / "original" / "virtual-controller.html"


@pytest.fixture
def v(pw_browser):
    vc = Vccs(pw_browser, CLEAN).open()
    yield vc
    vc.close()


def dev(state, i):
    return next(d for d in state["internal"]["devices"] if d["id"] == i)


def test_열기_초기상태_외부요청차단(v):
    s = v.read_state()
    assert len(s["internal"]["devices"]) == 16
    d1 = dev(s, 1)
    assert (d1["status"], d1["mode"], d1["setTemp"], d1["fanSpeed"], d1["locked"]) == ("STOP", "COOL", 24, "LOW", False)
    assert s["internal"]["role"] == "ADMIN"
    assert s["internal"]["gateway_online"] is True
    assert s["internal"]["unit"] == "C"
    assert v.blocked_requests, "구글 글꼴 요청이 빈 응답으로 대체돼야 함"
    assert v.page_errors == []


def test_모드_적용(v):
    v.select_card(1)
    v.set_mode("HEAT")
    v.apply()
    s = v.read_state()
    assert dev(s, 1)["mode"] == "HEAT"
    assert "난방" in s["screen"]["cards"]["1"]
    assert v.events(), "적용 결과 안내가 기록돼야 함"


def test_적용_전에는_반영되지_않음(v):
    v.select_card(1)
    v.set_mode("HEAT")
    assert dev(v.read_state(), 1)["mode"] == "COOL"


def test_온도_하한_정상판16_원본15(pw_browser, v):
    v.select_card(1)
    for _ in range(10):
        v.temp_down()
    assert v.read_state()["internal"]["pending"]["setTemp"] == 16
    o = Vccs(pw_browser, ORIGINAL).open()
    try:
        o.select_card(1)
        for _ in range(10):
            o.temp_down()
        assert o.read_state()["internal"]["pending"]["setTemp"] == 15  # K-01(원본에만 있음)
    finally:
        o.close()


def test_VIEWER_차단(v):
    v.setup_role("VIEWER")
    assert v.read_state()["internal"]["role"] == "VIEWER"
    v.select_card(1)
    v.set_mode("HEAT")
    v.apply()
    assert dev(v.read_state(), 1)["mode"] == "COOL"
    assert v.page_errors == [], "준비 동작의 오류가 페이지 오류로 새면 안 됨"


def test_게이트웨이_끊김_차단과_복구(v):
    v.select_card(1)
    v.set_mode("HEAT")  # 끊기 전에 대기값을 만들어 둠
    v.setup_gateway(False)
    s = v.read_state()
    assert s["internal"]["gateway_online"] is False
    assert all(d["status"] == "OFFLINE" for d in s["internal"]["devices"])  # REQ-GATEWAY-001
    with pytest.raises(ActionError):
        v.select_card(2)  # 끊김 상태에서는 카드가 막힘(설계대로, 실행 오류로 분류)
    try:
        v.apply()
    except ActionError:
        pass  # 제어 패널이 막혀 있으면 실행 오류(결함 아님)
    assert dev(v.read_state(), 1)["mode"] == "COOL"
    v.setup_gateway(True)
    s = v.read_state()
    assert s["internal"]["gateway_online"] is True
    assert dev(s, 1)["status"] == "STOP"  # REQ-GATEWAY-002: 오류 아닌 장비는 STOP


def test_오류_장비_만들기와_해제(v):
    v.setup_error(2, "CH05")
    d2 = dev(v.read_state(), 2)
    assert (d2["status"], d2["errorCode"]) == ("ERROR", "CH05")
    v.setup_clear_error(2)
    d2 = dev(v.read_state(), 2)
    assert d2["errorCode"] is None


def test_복수_선택_일괄_적용(v):
    assert v.read_state()["internal"]["multi"] is False
    v.toggle_multi()
    assert v.read_state()["internal"]["multi"] is True
    for i in (1, 2, 3):
        v.select_card(i)
    v.set_fan("HIGH")
    v.apply()
    s = v.read_state()
    for i in (1, 2, 3):
        assert dev(s, i)["fanSpeed"] == "HIGH"
    assert dev(s, 9)["fanSpeed"] == "LOW"


def test_단위_전환은_내부값을_바꾸지_않음(v):
    v.select_card(1)
    v.switch_unit("F")
    s = v.read_state()
    assert s["internal"]["unit"] == "F"
    assert dev(s, 1)["setTemp"] == 24
    assert "°F" in (s["screen"]["panel_temp"] or "") + s["screen"]["cards"]["1"]


def test_새로고침_후_유지(v):
    v.select_card(1)
    v.set_mode("HEAT")
    v.apply()
    v.refresh()
    assert dev(v.read_state(), 1)["mode"] == "HEAT"


def test_QA_Drawer_열림은_실행_오류(v):
    v.select_card(1)
    v.page.evaluate("() => toggleQADrawer(true)")
    with pytest.raises(ActionError):
        v.set_mode("HEAT")


def test_오류_준비는_복수_선택_중에는_실행_오류(v):
    v.toggle_multi()
    v.select_card(1)
    before = v.read_state()["internal"]["selected"]
    with pytest.raises(ActionError):
        v.setup_error(2, "CH05")
    assert v.read_state()["internal"]["selected"] == before  # 선택 목록이 바뀌지 않음


def test_run이_단계_기록을_남김(v):
    step = v.run({"name": "select_card", "args": {"dev_id": 3}}, step_id="E-R000-0001")
    for f in ("id", "action", "kind", "ok", "state"):  # docs/계약/schemas/step_record 필수 칸
        assert f in step
    assert step["id"] == "E-R000-0001" and step["ok"] and step["kind"] == "user"
    bad = v.run({"name": "delete_everything"})
    assert bad["ok"] is False and "동작 목록에 없음" in bad["error"] and "id" in bad
    assert set(ACTIONS) >= {"select_card", "apply", "setup_role"}
