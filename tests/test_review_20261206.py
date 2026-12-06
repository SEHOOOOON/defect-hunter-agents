"""2026-12-06 리허설 전 1~4단계 약점 점검(검토 6갈래)에서 고친 것의 시험. 브라우저 없이 도는 것만."""
import json
from pathlib import Path

from evaluation import cloud, run_eval
from hunter import oracle_v2
from tools import final_report


# ── 클라우드: 시도별 결과물·종료 코드 없음·한도 문구 ─────────────────────────────────────────

def _ledger(cost, ai_stopped=None):
    return {"counts": {"actions": 7000, "confirmed": 0, "ai_stopped": ai_stopped, "ai_waits": []},
            "calls": [{"role": "탐색 설계관", "attempt": 1, "result": "성공", "total_cost_usd": cost}],
            "budget": {"actions": 7000}}


def _run_dir(p: Path, cost, rc="0", ai_stopped=None):
    p.mkdir(parents=True)
    (p / "ledger.json").write_text(json.dumps(_ledger(cost, ai_stopped)), encoding="utf-8")
    if rc is not None:
        (p / "exit_code").write_text(rc, encoding="utf-8")


def test_종료_코드가_없으면_원장이_있어도_실패(tmp_path):
    _run_dir(tmp_path / "r", 1.0, rc=None)
    st, why, _ = cloud.judge(tmp_path / "r")
    assert st == "실패" and "종료 코드 없음" in why


def test_시도별_결과물을_모두_받아_마지막_시도를_쓰고_사용량은_더함(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "ROOT", tmp_path)
    monkeypatch.setattr(cloud, "PLAN", tmp_path / "evaluation" / "plans" / "클라우드.json")
    dl = tmp_path / "_dl"
    _run_dir(dl / "run-K-clean-1.try1", 2.5, ai_stopped="You've hit your 5-hour limit · resets 7:50pm (UTC)")
    _run_dir(dl / "run-K-clean-1.try2", 4.0)
    assert [n for n, _ in cloud._tries(dl, "K-clean-1")] == [1, 2]
    cloud.cmd_collect(str(dl), "quick")
    plan = json.loads((tmp_path / "evaluation" / "plans" / "클라우드.json").read_text(encoding="utf-8"))
    j = plan["jobs"][0]
    assert j["status"] == "끝남" and j["summary"]["cost_usd"] == 4.0
    assert j["earlier"][0]["try"] == 1 and j["earlier"][0]["status"] == "실패"
    assert j["cost_all_tries_usd"] == 6.5
    assert (tmp_path / "runs" / "K-clean-1.이전1" / "ledger.json").exists()


def test_한도로_멈춘_실행은_실패이고_한도_문구가_남음():
    led = _ledger(1.0, ai_stopped="You've hit your 5-hour limit · resets 7:50pm (UTC)")
    assert run_eval.LIMIT_TAG in run_eval.failure_reason(led)
    assert "resets 7:50pm" in run_eval.limit_message(led)
    # 응답이 JSON이 아니어서 한도 문구가 결과 글이 아닌 응답 앞부분에만 있던 경우도 찾음
    led2 = {"counts": {}, "calls": [{"result": "JSON 아님(종료 코드 1)", "stdout_head": "You've hit your limit · resets 3am (UTC)"}]}
    assert "resets 3am" in run_eval.limit_message(led2)


# ── 합격 판정: 결함 없는 판 실행이 없으면 '통과'가 아님 ───────────────────────────────────────

def _crit(clean_runs, human=True):
    return {"헛경보": {"고친 판 잘못된 신고": 0, "그중 규칙 밖 의심": 0, "정확도": 0.9, "AI 호출만 정확도": 0.85, "채점 불가": 1,
                    "결함 없는 판 실행": clean_runs, "사람 판정": "사람 판정 반영" if human else "사람 판정 전 값", "선": "0건·0.80"}}


def test_결함_없는_판_실행이_없으면_2번은_아직():
    row = next(x for x in final_report.criteria_lines(_crit({"AI 미호출": 1, "AI 호출": 0})) if x.startswith("| ②"))
    assert "아직" in row and "AI 호출" in row and "✅" not in row
    ok = next(x for x in final_report.criteria_lines(_crit({"AI 미호출": 1, "AI 호출": 1})) if x.startswith("| ②"))
    assert "✅" in ok and "채점 불가 1건" in ok and "AI 호출만 85%" in ok
    pre = next(x for x in final_report.criteria_lines(_crit({"AI 미호출": 1, "AI 호출": 1}, human=False)) if x.startswith("| ②"))
    assert "판정 전" in pre and "✅" not in pre


# ── 판정 ──────────────────────────────────────────────────────────────────────────────────

def _d(i, status="STOP", **kw):
    return {"id": i, "name": f"{i}F", "status": status, "mode": "COOL", "setTemp": 24, "fanSpeed": "LOW", "locked": False,
            "errorCode": None, "currentTemp": 25.0, **kw}


def _state(devs, role="ADMIN", online=True, **v2):
    v = {"clock": {"day": 1, "minute": 480}, "schedules": [], "groups": [], "rebooting": [], "processing": [], "no_response": [],
         "history_tail": [], "history_len": 0, **v2}
    return {"internal": {"devices": devs, "role": role, "gateway_online": online, "selected": [], "unit": "C", "v2": v},
            "screen": {"cards": {}}}


def _step(name, args, b, a):
    return {"ok": True, "action": {"name": name, "args": args}, "before": b, "state": a, "toasts": []}


def test_보기_전용에서_그룹_일괄_켜기가_값을_바꾸면_잡음():
    b = _state([_d(1), _d(2)], role="VIEWER")
    a = _state([_d(1, "OPERATION"), _d(2)], role="VIEWER")
    out = oracle_v2.action_checks(_step("quick_power", {"key": "ALL", "on": True}, b, a), oracle_v2.CtxV2())
    assert any(x[0] == "R-GRP-005-2" and x[1] == 1 for x in out)
    a2 = _state([_d(1), _d(2)], role="VIEWER")
    out2 = oracle_v2.action_checks(_step("quick_power", {"key": "ALL", "on": True}, b, a2), oracle_v2.CtxV2())
    assert not any(x[0] == "R-GRP-005-2" for x in out2)


def test_오래된_응답_없음_장비도_v1_판정에서_빼지_않음():
    b = _state([_d(1), _d(2)], no_response=[2])
    a = _state([_d(1), _d(2, setTemp=30)], no_response=[2])
    a["timing"] = {"jobs": []}
    p = oracle_v2._patched_for_v1(_step("temp_up", {}, b, a))
    assert p["before"]["internal"]["devices"][1]["setTemp"] == 24   # 덮어쓰지 않음 → v1이 '바뀌면 안 됨'을 봄
    # 이번 단계에 새로 응답 없음이 된 장비는 예전처럼 뺌
    b2 = _state([_d(1), _d(2)])
    p2 = oracle_v2._patched_for_v1(_step("temp_up", {}, b2, a))
    assert p2["before"]["internal"]["devices"][1]["setTemp"] == 30


def test_재부팅이_고장을_지우면_잡고_사이에_고장_풀기가_있으면_안_견줌():
    ctx = oracle_v2.CtxV2()
    pre = _d(3, "ERROR", errorCode="E1")
    b = _state([_d(1), pre])
    a = _state([_d(1), dict(pre)], rebooting=[3])
    a["timing"] = {"jobs": [], "reboots": [{"id": 3, "start": 0, "end": None}], "now": 100}
    oracle_v2.action_checks(_step("reboot", {"dev_id": 3}, b, a), ctx)
    assert 3 in ctx.reboot
    b2 = a
    a2 = _state([_d(1), _d(3, "STOP")])
    a2["timing"] = {"jobs": [], "reboots": [{"id": 3, "start": 0, "end": 2050}], "now": 2100}
    out = oracle_v2.action_checks(_step("refresh_view", {}, b2, a2), ctx)
    assert any(x[0] == "R-LOCAL-004-5" and x[1] == 3 for x in out), out
    # 재부팅 사이에 고장 풀기를 했으면 재부팅 전 값과 견주지 않음
    ctx2 = oracle_v2.CtxV2()
    oracle_v2.action_checks(_step("reboot", {"dev_id": 3}, b, a), ctx2)
    oracle_v2.action_checks(_step("setup_clear_error", {"dev_id": 3}, a, a), ctx2)
    out2 = oracle_v2.action_checks(_step("refresh_view", {}, b2, a2), ctx2)
    assert not any(x[0] == "R-LOCAL-004-5" for x in out2), out2


def test_마무리_단계_오류가_있으면_실패():
    led = {"counts": {"late_errors": ["기준 밖 검토: KeyError: 'x'"]}, "calls": [], "budget": {"actions": 0}}
    assert "마무리 단계 오류" in run_eval.failure_reason(led)


def test_한도로_멈춘_실행의_판단_줄에_멈춘_시각이_남음(tmp_path, capsys):
    # 2026-12-06 부작용 점검: 다시 돌리기가 일이 끝난 시각을 기준으로 초기화를 세면, 그 사이 이미 지난 초기화를 내일로 읽어
    # 5시간 40분을 헛되이 기다렸음 → 판단 줄에 멈춘 시각을 남기고 다시 돌리기가 그것을 기준으로 씀
    _run_dir(tmp_path / "r", 1.0, ai_stopped="You've hit your 5-hour limit · resets 7:50pm (UTC)")
    p = tmp_path / "r" / "ledger.json"
    led = json.loads(p.read_text(encoding="utf-8"))
    led["counts"]["ai_stopped_at"] = "2026-12-06T18:00:00Z"
    p.write_text(json.dumps(led), encoding="utf-8")
    assert cloud.cmd_check(str(tmp_path / "r")) == 1
    out = capsys.readouterr().out
    assert "구독 한도 문구: You've hit your 5-hour limit · resets 7:50pm (UTC) (멈춘 시각 2026-12-06T18:00:00Z)" in out


# ── 심지 않았는데 찾은 진짜 결함(2026-12-06 사용자 '심지 않은 것도 찾는 게 목표', D-131) ─────────────────────

def _arms():
    row = lambda run, i, st, d=None: {"run": run, "issue": i, "status": st, "defect": d}  # noqa: E731
    return {"ai_team": {"rows": [row("A1", "I-1", "찾음", "D1"), row("A1", "I-2", "심은 결함 아님"), row("A2", "I-9", "심은 결함 아님")],
                        "clean_fa": [{"run": "AC", "ids": ["I-5"]}]},
            "code_only": {"rows": [row("K1", "I-3", "심은 결함 아님")], "clean_fa": []}}


def test_심지_않은_진짜_결함은_질문_번호로_한_번만_세고_방식별로_나눔(tmp_path):
    plan = tmp_path / "p.json"
    plan.write_text(json.dumps({"jobs": [{"run_id": "A1", "arm": "ai_team"}, {"run_id": "A2", "arm": "ai_team"},
                                         {"run_id": "AC", "arm": "ai_team"}, {"run_id": "K1", "arm": "code_only"}]}), encoding="utf-8")
    human = {"A1": {"I-2": {"판정": "진짜 결함", "질문": 1}, "I-1": {"판정": "진짜 결함", "질문": 9}},   # I-1은 심은 결함과 맞음 → 안 셈
             "A2": {"I-9": {"판정": "진짜 결함", "질문": 1}},                                         # 같은 질문 → 한 번
             "AC": {"I-5": {"판정": "진짜 결함", "질문": 2}},                                         # 결함 없는 판에서 찾은 진짜 버그
             "K1": {"I-3": {"판정": "진짜 결함", "질문": 1}}}
    u = final_report.unplanted(plan, [], _arms(), human)
    assert (u["AI 호출"], u["AI 미호출"], u["둘 다"], u["AI 호출만"], u["AI 미호출만"], u["전체"]) == (2, 1, 1, 1, 0, 2)
    assert u["사람 판정"] == "사람 판정 반영"
    lines = "\n".join(final_report.unplanted_lines({"심지 않은 진짜 결함": u}))
    assert "모두 2개" in lines and "'AI 호출'이 찾은 것 2개" in lines
    # 판정 안 한 신고가 남으면 수를 내지 않음
    del human["K1"]
    u2 = final_report.unplanted(plan, [], _arms(), human)
    assert u2["사람 판정"] == "사람 판정 전"
    assert "사람 판정 전" in "\n".join(final_report.unplanted_lines({"심지 않은 진짜 결함": u2}))
