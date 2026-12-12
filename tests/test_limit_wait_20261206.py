"""구독 한도 때 기다렸다 이어 하기·멈추기(2026-12-06 사용자 결정 D-126). 실제 AI는 부르지 않음."""
import json
import types
from datetime import datetime, timezone

import pytest

from hunter import claude_runner as cr

LIMIT = "You've hit your 5-hour limit · resets 7:50pm (UTC)"


@pytest.fixture(autouse=True)
def _reset(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "STOPPED", None)
    monkeypatch.setattr(cr, "STOPPED_AT", None)
    monkeypatch.setattr(cr, "WAITS", [])
    monkeypatch.delenv("DH_AI_STEP_END", raising=False)
    monkeypatch.setattr(cr, "REMAINING_EST_S", 120 * 60)
    slept = []
    monkeypatch.setattr(cr.time, "sleep", lambda s: slept.append(s))
    (tmp_path / "p.md").write_text("지침", encoding="utf-8")
    return slept


def _fake(monkeypatch, outputs):
    """subprocess.run을 차례로 outputs(dict=CLI JSON)를 내는 가짜로 바꿈."""
    seq = list(outputs)
    calls = []

    def run(args, **kw):
        calls.append(args)
        out = seq.pop(0)
        return types.SimpleNamespace(stdout=json.dumps(out), stderr="", returncode=1 if out.get("is_error") else 0)
    monkeypatch.setattr(cr.subprocess, "run", run)
    return calls


def test_초기화_시각_읽기():
    now = datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc).timestamp()
    assert cr.limit_wait_s(LIMIT, now) == (110 * 60) + cr.RESET_MARGIN_S          # 18:00 → 19:50 + 5분
    # 2026-12-12 D-140: 시각을 못 읽으면 30분 기다리지 않고 멈춤(UNREADABLE)
    assert cr.limit_wait_s("hit your limit · resets 3am (UTC)", now) == cr.UNREADABLE   # 9시간 뒤 = 5시간 창보다 김
    assert cr.limit_wait_s("hit your limit · resets 5:30pm (UTC)", now) == cr.UNREADABLE  # 지난 시각 = 다음 날(23시간 반 뒤)
    assert cr.limit_wait_s("You've hit your limit", now) == cr.UNREADABLE       # 시각 없음
    assert cr.limit_wait_s("You've hit your weekly limit · resets Dec 15, 7pm (UTC)", now) == cr.UNREADABLE   # 날짜가 붙은 주간 한도
    assert cr.limit_wait_s("형식 오류", now) is None


def test_한도면_기다렸다가_같은_호출을_다시(monkeypatch, tmp_path, _reset):
    ok = {"structured_output": {"a": 1}, "usage": {}, "total_cost_usd": 0.1}
    # 다시 열리는 시각을 지금부터 1시간 뒤로(D-140부터 5시간 창 밖 시각은 기다리지 않고 멈추므로, 시험이 실제 시계에 흔들리지 않게)
    from datetime import timedelta
    soon = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%I:%M%p").lstrip("0").lower()
    calls = _fake(monkeypatch, [{"is_error": True, "result": f"You've hit your 5-hour limit · resets {soon} (UTC)"}, ok])
    so, log = cr.call("탐색 설계관", tmp_path / "p.md", "입력", {})
    assert so == {"a": 1} and len(calls) == 2 and len(_reset) == 1
    assert [r["result"] for r in log["calls"]] == ["성공"]            # 한도로 못 한 시도는 호출로 안 셈
    assert cr.failed_calls(log["calls"]) == {} and len(cr.WAITS) == 1 and cr.STOPPED is None


def test_다시_열리는_시각을_못_읽으면_기다리지_않고_멈춤(monkeypatch, tmp_path, _reset):
    """2026-12-12 D-140: 주간 한도처럼 날짜가 붙거나 시각이 없으면 30분씩 기다리지 않고 멈추고, 표시를 남겨 클라우드가 자동으로 다시 돌리지 않음."""
    calls = _fake(monkeypatch, [{"is_error": True, "result": "You've hit your weekly limit · resets Dec 15, 7pm (UTC)"}])
    so, log = cr.call("탐색 설계관", tmp_path / "p.md", "입력", {})
    assert so is None and len(calls) == 1 and _reset == [] and cr.STOPPED and cr.UNREADABLE_MARK in cr.STOPPED


def test_마감_안에_못_깨면_AI를_멈추고_뒤_호출은_부르지_않음(monkeypatch, tmp_path, _reset):
    monkeypatch.setenv("DH_AI_STEP_END", str(cr.time.time() + 60))     # 1분 뒤가 일 끝
    calls = _fake(monkeypatch, [{"is_error": True, "result": LIMIT}])
    so, log = cr.call("규칙 밖 탐색관", tmp_path / "p.md", "입력", {})
    assert so is None and len(calls) == 1 and _reset == [] and cr.STOPPED and "hit your" in cr.STOPPED
    assert cr.STOPPED_AT and cr.STOPPED_AT.endswith("Z")   # 다시 돌리기가 초기화 시각을 셀 기준(2026-12-06 부작용 점검)
    assert cr.failed_calls(log["calls"]) == {"규칙 밖 탐색관": 1}
    so2, log2 = cr.call("의미 판정관", tmp_path / "p.md", "입력", {})
    assert so2 is None and len(calls) == 1 and log2["calls"][0]["result"].startswith("구독 한도로 AI 멈춤")


def test_한도가_아닌_오류는_기다렸다가_3번_더_다시(monkeypatch, tmp_path, _reset):
    """2026-12-12 D-140: 한도가 아닌 실패는 실행을 끝내지 않고 기다렸다가(실제 1분·5분·5분, 시험에선 0) 같은 호출을 3번 더."""
    calls = _fake(monkeypatch, [{"is_error": True, "result": "다른 오류"}] * 4)
    so, log = cr.call("탐색 설계관", tmp_path / "p.md", "입력", {})
    assert so is None and len(calls) == 4 and len(_reset) == 3 and cr.STOPPED is None
    assert cr.failed_calls(log["calls"]) == {"탐색 설계관": 1}      # 4번 시도가 한 호출로 셈
    assert cr.RETRY_WAITS_S == (0, 0, 0)


def test_한도가_아닌_오류_뒤_다시_부르면_성공으로_이어감(monkeypatch, tmp_path, _reset):
    ok = {"structured_output": {"a": 1}, "usage": {}, "total_cost_usd": 0.1}
    calls = _fake(monkeypatch, [{"is_error": True, "result": "다른 오류"}, {"is_error": True, "result": "다른 오류"}, ok])
    so, log = cr.call("의미 판정관", tmp_path / "p.md", "입력", {})
    assert so == {"a": 1} and len(calls) == 3 and cr.failed_calls(log["calls"]) == {}


def test_실제_기다림은_1분_5분_5분():
    src = open(cr.__file__, encoding="utf-8").read()
    assert "RETRY_WAITS_S = (60, 300, 300)" in src


def test_반복은_멈춘_뒤_다음_라운드에서_끝남(monkeypatch):
    from hunter import loop
    src = open(loop.__file__, encoding="utf-8").read()
    assert "if claude_runner.STOPPED:" in src and "구독 한도로 AI 멈춤" in src


def test_남은_일_어림으로_기다릴지_정함(monkeypatch):
    now = cr.time.time()
    monkeypatch.setenv("DH_AI_STEP_END", str(now + 300 * 60))           # 일 끝까지 300분
    cr.set_remaining(actions_left=3000, sec_per_action=0.5)            # 남은 일 25분 + 마지막 몫 30분 = 55분
    assert cr._may_wait(200 * 60)                                      # 200 + 55 + 여유 10 ≤ 300 → 기다림
    assert not cr._may_wait(240 * 60)                                  # 240 + 55 + 10 > 300 → 멈춤
    cr.set_remaining(actions_left=0, sec_per_action=0.5)               # 탐색 끝, 마지막 판정만 남음
    assert cr._may_wait(255 * 60)
