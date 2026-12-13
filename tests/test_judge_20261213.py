"""2026-12-13 리허설 결함 없는 판 씨앗 2의 잘못된 신고(안내 숫자): 앞 단계 명령이 이번 단계 중에 끝나며 띄운 안내.

브라우저 없이 판정 코드에 상태 두 개(누르기 전·뒤)를 직접 대어 봄.
"""
from __future__ import annotations

from hunter import oracle_v2

NAMES = {1: "IDU-00", 16: "IDU-15"}


def _state(jobs, no_response=()):
    return {"internal": {"devices": [{"id": i, "name": n} for i, n in NAMES.items()], "selected": [],
                         "v2": {"no_response": list(no_response), "processing": [], "rebooting": []}},
            "timing": {"jobs": jobs}}


def _job(i, seq, result, sent, done):
    return {"id": i, "seq": seq, "result": result, "sent": sent, "done": done}


def _check(toasts, before_jobs, after_jobs):
    step = {"action": {"name": "quick_power"}, "toasts": [{"text": t} for t in toasts], "settled": True}
    out = []
    oracle_v2._apply_like(step, _state(before_jobs), _state(after_jobs, no_response=[16]), out)
    return [x for x in out if x[0] == "R-CMD-003-3"]


# 앞 단계('기다리지 않고 적용')에서 장비 16에 보낸 잠금 명령(묶음 5)이 누르기 전엔 처리 중 → 이번 단계 중에 실패로 끝남.
# 이번 단계(전체 빠른 켜기)는 장비 1에만 보냄(묶음 6, 성공).
BEFORE = [_job(16, 5, "PENDING", 1000, None)]
AFTER = [_job(16, 5, "FAILED", 1000, 1800), _job(1, 6, "DONE", 1500, 1900)]
LEFTOVER = "1대 중 1대가 응답하지 않아 적용되지 않았습니다(IDU-15). LOCK 상태 14대는 제어가 차단됨."


def test_앞_단계_명령이_끝나며_띄운_안내는_이번_단계와_견주지_않음():
    assert _check(["1대에 명령을 보냈습니다. 처리 중…", "1대 적용 완료", LEFTOVER], BEFORE, AFTER) == []


def test_이번_단계_안내_숫자가_틀리면_여전히_신고():
    out = _check(["2대 중 1대가 응답하지 않아 적용되지 않았습니다(IDU-15)."], BEFORE, AFTER)
    assert out and out[0][3] == "1대 중 0대()"


def test_앞_단계_묶음이_아직_안_끝났으면_그_묶음으로_통과시키지_않음():
    after = [_job(16, 5, "PENDING", 1000, None), _job(1, 6, "DONE", 1500, 1900)]
    assert _check([LEFTOVER], BEFORE, after)


def test_이번_단계_묶음의_안내는_그대로_맞으면_통과():
    after = [_job(16, 6, "FAILED", 1500, 1900), _job(1, 6, "DONE", 1500, 1900)]
    assert _check(["2대 중 1대가 응답하지 않아 적용되지 않았습니다(IDU-15)."], [], after) == []


def test_채점은_전제_안_맞음을_증상_그대로로_읽지_않음(monkeypatch):
    """2026-12-13 본 평가 전 검증(D-145): 결함 하나만 되돌린 판에서 재현이 '전제 안 맞음'이면 모름 → 원인에서 빼지 않고 사람에게."""
    from pathlib import Path
    from evaluation import match as M
    res = {"D1": ["pre"], "D2": [True]}   # 진짜 원인 D1을 되돌리니 앞 조건이 달라져 확인 못 함
    monkeypatch.setattr(M.repro, "run_script", lambda s, times=1, env_target=None: res[Path(env_target).name])
    assert M.passes(Path("s.py"), Path("D1")) is None
    why = {}
    assert M.one_by_one(Path("s.py"), {"D1": Path("D1"), "D2": Path("D2")}, why) == [] and why["exec_error"] == ["D1"]


def test_어려움_판정은_첫_차이에서_멈추고_판정은_같음(monkeypatch):
    """2026-12-13 D-150: 하나라도 다르면 '쉬움'이라 첫 차이 뒤는 돌리지 않음. 모두 같으면 끝까지 돌려 '어려움'."""
    from pathlib import Path
    from evaluation import hardness as H
    chs = [{"charter_id": f"C{i}", "steps": []} for i in range(288)]
    monkeypatch.setattr(H, "charters", lambda: chs)
    monkeypatch.setattr(H, "clean_snapshots", lambda b, c: {ch["charter_id"]: "같음" for ch in c})
    for differ_at, want_runs, want_hard in ((5, 6, False), (None, 288, True)):
        ran = []
        monkeypatch.setattr(H, "snapshot", lambda b, board, steps, ran=ran, d=differ_at: ran.append(1) or ("다름" if len(ran) - 1 == d else "같음"))
        r = H.check(Path("x.html"), browser=object())
        assert (len(ran), r["hard"], r["differing_charters"]) == (want_runs, want_hard, 0 if want_hard else 1)
