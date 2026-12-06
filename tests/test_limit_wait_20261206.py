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
    assert cr.limit_wait_s("hit your limit · resets 3am (UTC)", now) == cr.UNKNOWN_WAIT_S   # 9시간 뒤 = 5시간 창보다 김 → 잘못 읽음으로 보고 30분
    assert cr.limit_wait_s("hit your limit · resets 5:30pm (UTC)", now) == cr.UNKNOWN_WAIT_S  # 지난 시각 = 다음 날(23시간 반 뒤) → 같음
    assert cr.limit_wait_s("You've hit your limit", now) == cr.UNKNOWN_WAIT_S       # 시각 없음 → 30분
    assert cr.limit_wait_s("형식 오류", now) is None


def test_한도면_기다렸다가_같은_호출을_다시(monkeypatch, tmp_path, _reset):
    ok = {"structured_output": {"a": 1}, "usage": {}, "total_cost_usd": 0.1}
    calls = _fake(monkeypatch, [{"is_error": True, "result": LIMIT}, ok])
    so, log = cr.call("탐색 설계관", tmp_path / "p.md", "입력", {})
    assert so == {"a": 1} and len(calls) == 2 and len(_reset) == 1
    assert [r["result"] for r in log["calls"]] == ["성공"]            # 한도로 못 한 시도는 호출로 안 셈
    assert cr.failed_calls(log["calls"]) == {} and len(cr.WAITS) == 1 and cr.STOPPED is None


def test_마감_안에_못_깨면_AI를_멈추고_뒤_호출은_부르지_않음(monkeypatch, tmp_path, _reset):
    monkeypatch.setenv("DH_AI_STEP_END", str(cr.time.time() + 60))     # 1분 뒤가 일 끝
    calls = _fake(monkeypatch, [{"is_error": True, "result": LIMIT}])
    so, log = cr.call("규칙 밖 탐색관", tmp_path / "p.md", "입력", {})
    assert so is None and len(calls) == 1 and _reset == [] and cr.STOPPED and "hit your" in cr.STOPPED
    assert cr.STOPPED_AT and cr.STOPPED_AT.endswith("Z")   # 다시 돌리기가 초기화 시각을 셀 기준(2026-12-06 부작용 점검)
    assert cr.failed_calls(log["calls"]) == {"규칙 밖 탐색관": 1}
    so2, log2 = cr.call("의미 판정관", tmp_path / "p.md", "입력", {})
    assert so2 is None and len(calls) == 1 and log2["calls"][0]["result"].startswith("구독 한도로 AI 멈춤")


def test_한도가_아닌_오류는_예전처럼_한_번만_다시(monkeypatch, tmp_path, _reset):
    calls = _fake(monkeypatch, [{"is_error": True, "result": "다른 오류"}, {"is_error": True, "result": "다른 오류"}])
    so, log = cr.call("탐색 설계관", tmp_path / "p.md", "입력", {})
    assert so is None and len(calls) == 2 and _reset == [] and cr.STOPPED is None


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
