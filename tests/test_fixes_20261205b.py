"""2026-12-05 전체 점검 수정(브라우저 없이 짧게 확인)."""
import json
import subprocess
import sys
from pathlib import Path

from hunter import repro

ROOT = Path(__file__).resolve().parents[1]


def _run_pytest(tmp_path, body):
    f = tmp_path / "test_x.py"
    f.write_text(body, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rf", "-p", "no:cacheprovider", str(f)],
                       capture_output=True, text=True, encoding="utf-8", env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "COLUMNS": "4000"})
    return repro.classify(r.returncode, r.stdout)


def test_repro_only_assert_failure_counts(tmp_path):
    # A2: 확인문 실패만 재현, 다른 파이썬 오류(창 열기 시간 초과 등)는 실행 오류
    assert _run_pytest(tmp_path, "def test_a():\n    hit = [1]\n    assert not hit, f'R-X 위반: 기대 1, 실제 2'\n") is True
    assert _run_pytest(tmp_path, "def test_a():\n    raise TimeoutError('창 열기 시간 초과')\n") is None
    assert _run_pytest(tmp_path, "def test_a():\n    assert 1 == 1\n") is False
    assert _run_pytest(tmp_path, "import pytest\ndef test_a():\n    pytest.exit('실행 오류', returncode=3)\n") is None


def test_repro_timeout_is_exec_error(tmp_path, monkeypatch):
    # A3: 재현 스크립트가 시간 초과로 멈춰도 실행 전체가 죽지 않고 '실행 오류'
    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="pytest", timeout=300)
    monkeypatch.setattr(repro.subprocess, "run", boom)
    assert repro.run_script(tmp_path / "x.py", times=2, retries_on_exec_error=0) == [None, None]


def test_free_hunter_marks_only_answered_chunks(monkeypatch):
    # A4: 호출이 실패한 묶음은 '본 것'으로 안 적어 다음 라운드에 다시 보냄. A9: 지난 의심은 들어온 순서로
    from tests.test_free_hunt_20261203 import _rec, _scr
    from hunter import free_hunt
    a, b = _scr(), _scr(card5="🔒 잠금 ❄️ 냉방 약풍 24.0°C IDU-04")
    recs = {r["id"]: r for r in [_rec(1, "apply", a, b, ["1대 적용 완료"]), _rec(2, "temp_up", a, a)]}
    fh = free_hunt.FreeHunter.__new__(free_hunt.FreeHunter)
    fh.shown, fh.calls, fh.kept, fh.dropped, fh.last_failed, fh.reviewed_steps = set(), [], [], [], False, 0
    fh.schema, fh.base = {}, ""
    fh._records = lambda: recs
    monkeypatch.setattr(free_hunt, "CHUNK", 1)          # 묶음 하나씩 따로 보냄
    answers = iter([None, {"suspicions": []}])           # 첫 묶음 실패, 둘째 성공
    monkeypatch.setattr(free_hunt.claude_runner, "call", lambda *a, **k: (next(answers), {"calls": [{}]}))
    fh.review(1, None)
    assert fh.last_failed and len(fh.shown) == 1
    answers = iter([{"suspicions": []}])
    fh.review(2, None)                                   # 실패했던 묶음만 다시 감
    assert not fh.last_failed and len(fh.shown) == 2
    fh.kept = [{"question_key": k} for k in ("나", "가", "다")]
    assert fh._input([], "1/1", "요청 안 함").index("- 나") < fh._input([], "1/1", "요청 안 함").index("- 가")


# ---- 판정부(B1~B4): 결함 없는 판 실제 기록에서 뽑은 단계(tests/data)를 고쳐서 봄 ----
def _steps():
    return json.loads((ROOT / "tests/data/v2_steps_20261205.json").read_text(encoding="utf-8"))


def _judge(seq):
    from hunter import engine
    rules = __import__("hunter.oracle", fromlist=["x"]).load_rules()
    ctx = engine.new_ctx("target/v2_base/virtual-controller.html")
    out = []
    for s in seq:
        v, _, _ = engine.evaluate(rules, s, ctx)
        out += v
    return out, ctx


def _ids(viol, rid):
    return [v for v in viol if v["rule_id"] == rid]


def test_slow_command_is_violation():
    ap = _steps()["apply"]
    viol, _ = _judge([ap])
    assert not _ids(viol, "R-CMD-001-1")                       # 그대로는 위반 없음(결함 없는 판)
    new = {j["seq"] for j in ap["before"]["timing"]["jobs"] if j.get("done") is not None}
    for j in ap["state"]["timing"]["jobs"]:
        if j["seq"] not in new and j.get("result") == "DONE":
            j["done"] = j["sent"] + 2000                       # 2.0초 뒤 반영(1.7초 상한 넘음)
    viol, _ = _judge([ap])
    assert any(v["field"] == "delay" and "1.7초" in v["expected"] for v in _ids(viol, "R-CMD-001-1"))


def test_slow_reboot_is_violation_and_old_record_not_timed():
    r1, r2 = _steps()["reboot"]
    viol, _ = _judge([r1, r2])
    assert not _ids(viol, "R-LOCAL-004-1")
    i = int(r1["action"]["args"]["dev_id"])
    rb = next(x for x in reversed(r2["state"]["timing"]["reboots"]) if x["id"] == i)
    rb["end"] = rb["start"] + 3000                             # 3.0초 걸린 재부팅(끝난 뒤에 읽음)
    viol, _ = _judge([r1, r2])
    assert any("2.2초" in v["expected"] for v in _ids(viol, "R-LOCAL-004-1"))
    r1, r2 = _steps()["reboot"]
    for s in (r1, r2):                                          # 재부팅 시각 기록이 없는 옛 기록: 시간은 재지 않음(B3)
        s["state"]["timing"].pop("reboots", None)
        s["before"]["timing"].pop("reboots", None)
    viol, _ = _judge([r1, r2])
    assert not _ids(viol, "R-LOCAL-004-1")


def test_one_broken_check_group_does_not_hide_others(monkeypatch):
    from hunter import oracle_v2
    ap = _steps()["apply"]
    for j in ap["state"]["timing"]["jobs"]:
        if j.get("result") == "DONE":
            j["done"] = j["sent"] + 2000
    monkeypatch.setattr(oracle_v2, "_hist_kind_checks", lambda *a, **k: 1 / 0)   # 한 묶음이 오류
    viol, ctx = _judge([ap])
    assert _ids(viol, "R-CMD-001-1") and any("v2 이력 종류" in e for e in ctx.errors)


def _api_viol(body, role, status, code=None, online=True):
    from hunter import oracle_v2
    s = _steps()["api_cmd"]
    s["api"].update(body=body, role=role, status=status, response={"error": {"code": code, "message": "m"}} if code else {"ok": True})
    s["api"].pop("command_after", None)
    s["before"]["internal"]["gateway_online"] = online
    return [x[0] for x in oracle_v2.api_checks(s, s["before"], s["state"])]


def test_bulk_command_temp_out_of_range_is_400():
    # B10: 여러 대 명령도 설정 온도 16~30 정수 밖은 400(°F로 보낸 듯한 80)
    body = {"deviceIds": [2, 5], "set": {"setTemp": 80}}
    assert "R-API-004-7" in _api_viol(body, None, 202)
    assert "R-API-004-7" not in _api_viol(body, None, 400, "BAD_REQUEST")
    assert "R-API-004-7" not in _api_viol(body, "VIEWER", 400, "BAD_REQUEST")       # 값 검사가 권한보다 먼저
    assert "R-API-004-7" not in _api_viol({"deviceIds": [2], "set": {"setTemp": 24}}, None, 202)


def test_emergency_bad_shape_order_matches_page():
    # B9: 모양이 틀린 건물 전체 끄기를 보기 전용으로 보내면 403(페이지)·400 둘 다 맞음, 202는 틀림
    body = {"target": "G:A", "set": {"status": "STOP"}, "emergency": True}
    assert "R-GRP-006-8" not in _api_viol(body, "VIEWER", 403, "FORBIDDEN")
    assert "R-GRP-006-8" not in _api_viol(body, "VIEWER", 400, "BAD_REQUEST")
    assert "R-GRP-006-8" in _api_viol(body, "VIEWER", 202)
    assert "R-GRP-006-8" in _api_viol(body, "ADMIN", 403, "FORBIDDEN")              # 관리자면 400이어야 함
    ok = {"target": "ALL", "set": {"status": "STOP"}, "emergency": True}
    assert "R-GATEWAY-001-V2-1" in _api_viol(ok, "ADMIN", 400, "BAD_REQUEST", online=False)


def test_busy_names_part():
    # B12: 재부팅 중 장비를 '처리 중이라 뺀 장비' 쪽에 적으면 못 통과, 모두 바쁠 때 한 문장으로 함께 부른 것은 통과
    from hunter.oracle_v2 import _busy_part
    ok = "1대 적용 완료. 처리 중이라 뺀 장비: IDU-01. 재부팅 중이라 뺀 장비: IDU-02."
    assert "IDU-02" in _busy_part(ok, "재부팅 중") and "IDU-02" not in _busy_part(ok, "처리 중")
    wrong = "1대 적용 완료. 처리 중이라 뺀 장비: IDU-01, IDU-02."
    assert "IDU-02" not in _busy_part(wrong, "재부팅 중")
    both = "처리 중·재부팅 중인 장비라 적용할 수 없습니다(IDU-01, IDU-02). 잠시 후 다시 시도하세요."
    assert "IDU-01" in _busy_part(both, "처리 중") and "IDU-02" in _busy_part(both, "재부팅 중")


def _match_with(tmp_path, monkeypatch, results):
    """심은 결함 2개짜리 사본에서 이슈 하나를 채점. results: 판 이름 → passes 결과(True 통과/False 증상/None 실행 오류)."""
    from evaluation import match as M
    run, folder = tmp_path / "run", tmp_path / "v"
    run.mkdir(parents=True), folder.mkdir(parents=True)
    spec = {"variant_id": "T", "defects": [{"defect_id": d, "group": "가", "layer": "1층", "type": 1} for d in ("D1", "D2")]}
    (folder / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    (folder / "proof.json").write_text(json.dumps({"proofs": [{"defect_id": d, "observable": True} for d in ("D1", "D2")]}), encoding="utf-8")
    led = {"run_id": "R", "arm": "code_only", "found": [{"id": "C-1", "rule_id": "R-X", "repro": {"reproduced": 2, "script": "s.py"}}]}
    (run / "ledger.json").write_text(json.dumps(led), encoding="utf-8")
    monkeypatch.setattr(M, "minus_variants", lambda f, s: {"D1": Path("D1"), "D2": Path("D2")})
    monkeypatch.setattr(M, "passes", lambda script, p: results[Path(p).name if Path(p).name in results else "clean"])
    return M.match(run, folder)


def test_match_exec_error_is_unscorable_not_false_alarm(tmp_path, monkeypatch):
    # C2: 되돌린 판에서 재현 스크립트가 실행 오류면 '채점 불가'(예전엔 '심은 결함 아님: 헛경보 후보')
    r = _match_with(tmp_path, monkeypatch, {"D1": None, "D2": False, "clean": False})
    assert r["rows"][0]["status"].startswith("짝 불명") and r["unscorable"] == 1
    r = _match_with(tmp_path / "b", monkeypatch, {"D1": True, "D2": False, "clean": True})
    assert r["rows"][0]["status"] == "찾음" and r["rows"][0]["defect"] == "D1"
    r = _match_with(tmp_path / "c", monkeypatch, {"D1": False, "D2": False, "clean": False})
    assert r["rows"][0]["status"].startswith("심은 결함 아님")
    r = _match_with(tmp_path / "d", monkeypatch, {"D1": False, "D2": False, "clean": None})
    assert r["rows"][0]["status"].startswith("짝 불명")


def test_failure_reason_free_hunter_limit_and_95(tmp_path):
    from evaluation import run_eval
    assert "규칙 밖 탐색관" in run_eval.failure_reason({"counts": {"ai_failed": {"규칙 밖 탐색관": 1}}})       # C1
    lim = {"counts": {"ai_failed": {"탐색 설계관": 1}}, "calls": [{"role": "탐색 설계관", "result": "오류: You've hit your limit · resets 3pm"}]}
    assert run_eval.LIMIT_TAG in run_eval.failure_reason(lim)                                              # C3 표시
    assert run_eval.failure_reason({"budget": {"actions": 7000}, "counts": {"actions": 6600}}).startswith("예산 중단")   # C7
    assert run_eval.failure_reason({"budget": {"actions": 7000}, "counts": {"actions": 7124, "common_rule_actions": 124}}) is None
    # C3: 한도 실패는 '한 번 다시' 횟수에 안 셈
    plan = tmp_path / "p.json"
    plan.write_text(json.dumps({"jobs": [{"job": "A", "status": "실패(처음부터 다시)", "tries": 2, "fail_reason": "AI 호출 실패: 탐색 설계관 1번(구독 한도)"},
                                         {"job": "B", "status": "실패(처음부터 다시)", "tries": 2, "fail_reason": "종료 코드 1"}]}), encoding="utf-8")
    assert run_eval.retry_failed(plan) == 1
    jobs = {j["job"]: j for j in json.loads(plan.read_text(encoding="utf-8"))["jobs"]}
    assert jobs["A"]["status"] == "대기" and jobs["B"]["status"] == "실패"


def test_malformed_ai_items_are_dropped_not_crash():
    # 탐색 엔진 지적 11: AI 응답 항목의 칸이 빠지거나 형식이 달라도 실행이 멈추지 않고 '버림'으로 감
    from tests.test_free_hunt_20261203 import _rec, _scr
    from hunter import free_hunt
    assert free_hunt._bad_fields({"a": "x", "b": ["y"]}, {"a": str, "b": list}) is False
    assert free_hunt._bad_fields({"a": "  ", "b": ["y"]}, {"a": str, "b": list}) is True      # 빈 글
    assert free_hunt._bad_fields({"a": "x", "b": []}, {"a": str, "b": list}) is True          # 빈 목록
    assert free_hunt._bad_fields({"a": "x", "b": [{"k": 1}]}, {"a": str, "b": list}) is True  # 글이 아닌 원소
    assert free_hunt._bad_fields({"b": ["y"]}, {"a": str, "b": list}) is True                 # 칸 빠짐
    fh = free_hunt.FreeHunter.__new__(free_hunt.FreeHunter)
    fh.kept, fh.dropped, fh.base = [], [], ""
    a, b = _scr(), _scr(toast_today=["08:00 예약 — IDU-04"])
    rec = _rec(7, "schedule_toggle", a, b, ["예약을 껐습니다."])
    groups = [{"map_id": "R3-M001", "예시": [{"id": rec["id"]}]}]
    base = {"map_id": "R3-M001", "evidence_id": rec["id"], "expectation": "e", "reason": "r", "question_key": "q",
            "symptom": "wrong_text", "quote": "08:00 예약"}
    fh._check([base, {**base, "question_key": None}, {k: v for k, v in base.items() if k != "reason"},
               {**base, "evidence_id": ["x"]}, "글 하나"], groups, {rec["id"]: rec})
    assert len(fh.kept) == 1 and len(fh.dropped) == 3
    assert all(d["dropped"] == "필수 칸이 비었거나 형식이 다름" for d in fh.dropped)
    fh._input([], "1/1", "요청 안 함")      # 남은 것만 지난 의심으로 씀(KeyError 없음)


def test_outside_review_malformed_items_dropped(tmp_path, monkeypatch):
    # 같은 보강을 기준 밖 검토(의미 판정관)에도: 칸이 빠지거나 빈 증거 목록인 항목은 '버림', 실행은 계속
    from types import SimpleNamespace
    from hunter import claude_runner, loop, replay_check
    monkeypatch.setattr(replay_check, "records", lambda out_dir: [])
    monkeypatch.setattr(loop, "outside_input", lambda *a, **k: "")
    monkeypatch.setattr(loop, "answers_for", lambda target: [])
    monkeypatch.setattr(loop, "load_known", lambda target=None: [])
    rel = {"relation_id": "H1", "result": "어긋남", "evidence": ["E-1"]}
    good = {"item_id": "i1", "refs": ["H1"], "verdict": "explained", "heuristic": "과거 버전과 일관성", "expectation": "e", "reason": "r",
            "evidence_ids": ["E-1"]}
    items = [good, {**good, "evidence_ids": []}, {k: v for k, v in good.items() if k != "verdict"}, {**good, "refs": [{"x": 1}]}, "글"]
    monkeypatch.setattr(claude_runner, "call", lambda *a, **k: ({"items": items}, {"calls": [{}]}))
    ex = SimpleNamespace(relations=[rel], target=ROOT / "target/v2_base/virtual-controller.html")
    calls, out = loop.review_outside(tmp_path, ex, [], ex.target, "T", lambda *a: None)
    assert out["judged"] == 1 and out["dropped_by_citation"] == 3 and out["explained"] == 1
    dropped = json.loads((tmp_path / "outside_review.json").read_text(encoding="utf-8"))["dropped"]
    assert {d["dropped"] for d in dropped} == {"필수 칸이 비었거나 형식이 다름"}


def test_baseline_minus_run_error_does_not_stop(tmp_path, monkeypatch):
    # 고정 TC 기준선: 결함 하나 되돌린 판에서 시험 명령이 실패해도 나머지 짝은 계속, 못 가린 짝은 따로 남김
    from evaluation import baseline_tc
    (tmp_path / "spec.json").write_text(json.dumps({"variant_id": "V", "defects": [{"defect_id": "D1"}, {"defect_id": "D2"}]}), encoding="utf-8")
    tcs = baseline_tc.PRODUCT_TCS
    def fake_run(path, only=None):
        p = str(path)
        if p.endswith("D1.html"):
            raise baseline_tc.TcRunError("창 열기 실패")
        if p.endswith("D2.html"):
            return {t: "passed" for t in (only or tcs)}
        return {t: ("failed" if t == tcs[0] and "virtual-controller" in p else "passed") for t in (only or tcs)}
    monkeypatch.setattr(baseline_tc, "run_tcs", fake_run)
    monkeypatch.setattr(baseline_tc, "minus_variants", lambda folder, spec: {"D1": tmp_path / "D1.html", "D2": tmp_path / "D2.html"})
    r = baseline_tc.evaluate(tmp_path, {t: "passed" for t in tcs})
    by = {d["defect_id"]: d["found_by"] for d in r["defects"]}
    assert by == {"D1": None, "D2": [tcs[0]]}
    assert [e["defect_id"] for e in r["minus_errors"]] == ["D1"]


def test_candidate_steps_skip_failed_actions(tmp_path, monkeypatch):
    # A1: 눌러지지 않은 동작(실행 오류)은 결함 후보·의미 관찰의 절차에 넣지 않음(다시 해 보기가 그 동작에서 멈추지 않게)
    import io
    from collections import Counter
    from types import SimpleNamespace
    from hunter import explore
    steps = [{"name": "select_device", "args": {"id": 1}}, {"name": "no_such_button"}, {"name": "temp_up"}, {"name": "apply"}]

    class FakeV:
        page = None
        def run(self, s, step_id):
            ok = s["name"] != "no_such_button"
            return {"id": step_id, "ok": ok, "error": None if ok else "목록 밖", "state": {}, "toasts": []}
        def close(self):
            pass
    monkeypatch.setattr(explore.engine, "open_vccs", lambda browser, target: FakeV())
    monkeypatch.setattr(explore.engine, "new_ctx", lambda target: SimpleNamespace(errors=[]))
    monkeypatch.setattr(explore, "cells_of", lambda rec: [])
    monkeypatch.setattr(explore, "hint_of", lambda rec: None)
    def fake_eval(rules, rec, ctx, holds=None):
        if rec["id"].endswith("00004"):   # 마지막 '적용'에서 위반 하나와 관찰 하나
            return ([{"rule_id": "R-X", "device": 1, "field": "temp", "actual": 25}], set(), [{"kind": "toast"}])
        return [], set(), []
    monkeypatch.setattr(explore.engine, "evaluate", fake_eval)
    ex = explore.Explorer.__new__(explore.Explorer)
    for k, v in dict(stopped=False, browser=None, target="t", hints=Counter(), exec_errors=[], open_fail_streak=0, inventory={"x": 1},
                     n_actions=0, budget=100, run_id="T", cells=Counter(), occurrences=Counter(), candidates={}, held=Counter(),
                     observations=[], rules=[], holds=None, unsupported=set(), charters_done=[], trace=[], on_step=None).items():
        setattr(ex, k, v)
    r = ex._one({"charter_id": "CH-1"}, steps, io.StringIO())
    cand = next(iter(ex.candidates.values()))
    assert [s["name"] for s in cand["steps"]] == ["select_device", "temp_up", "apply"]
    assert cand["step_ids"] == ["E-T-00001", "E-T-00003", "E-T-00004"]
    assert [s["name"] for s in ex.observations[0]["steps"]] == ["select_device", "temp_up", "apply"]
    assert len(r["steps"]) == 4 and not r["complete"]      # 관계 가설 비교용 기록은 그대로(실행 오류가 있으면 비교 안 함)


# ---- 결함 없는 판 씨앗 2·3(7,000동작)이 낸 시간 차이 잘못된 신고(2026-12-05): 실제 기록 + 진짜 결함 모양으로 바꾼 대조 ----
def _race(key):
    import copy
    return copy.deepcopy(json.loads((ROOT / "tests/data/v2_race_steps_20261205.json").read_text(encoding="utf-8"))[key])


def _judge_mid(seq):
    """기록 중간 단계로 판정(첫 단계의 '처음 상태' 검사가 같은 장비·항목을 먼저 차지하지 않게)."""
    from hunter import engine
    rules = __import__("hunter.oracle", fromlist=["x"]).load_rules()
    ctx = engine.new_ctx("target/v2_base/virtual-controller.html")
    ctx.first = False
    out = []
    for s in seq:
        v, _, _ = engine.evaluate(rules, s, ctx)
        out += v
    return out, ctx


def test_api_busy_freed_before_request_not_flagged():
    r = _race("api_busy_freed")              # 읽을 땐 처리 중, 요청이 닿기 전(3311ms)에 끝나고 새 명령은 3426ms에 받음
    v, _ = _judge_mid([r])
    assert not _ids(v, "R-CMD-002-7")
    for j in r["state"]["timing"]["jobs"]:   # 대조: 새 명령을 앞 명령이 끝나기 전에 받았다면 → 거절했어야 함
        if j["id"] == 8 and j["seq"] == 2:
            j["sent"] = 3300
    v, _ = _judge_mid([r])
    assert _ids(v, "R-CMD-002-7")


def test_api_reboot_ended_before_request_not_flagged():
    r = _race("reboot_freed")                # 재부팅 끝 2900ms, 새 명령 3034ms
    v, _ = _judge_mid([r])
    assert not _ids(v, "R-LOCAL-004-4")
    for x in r["state"]["timing"]["reboots"]:
        if x["id"] == 14:
            x["end"] = 3100                  # 대조: 재부팅 중에 받음
    v, _ = _judge_mid([r])
    assert _ids(v, "R-LOCAL-004-4")


def test_error_after_command_done_not_flagged():
    r = _race("error_after_done")            # 이력: 제어(명령 반영) → 오류 넣음
    v, _ = _judge_mid([r])
    assert not _ids(v, "R-CMD-005-1") and not _ids(v, "R-CMD-005-2")
    tail = r["state"]["internal"]["v2"]["history_tail"]
    tail[-2:] = [tail[-1], tail[-2]]         # 대조: 고장이 먼저였는데 명령이 반영됨 → 잡혀야 함
    v, _ = _judge_mid([r])
    assert _ids(v, "R-CMD-005-2")


def test_card_before_redraw_not_flagged():
    r = _race("card_stale")                  # 명령 끝 0.04초 뒤, 다시 그릴 예정 표시가 켜진 채 읽음
    v, _ = _judge_mid([r])
    assert not [x for x in _ids(v, "R-MONITOR-001-2") if x["device"] == 4]
    r["state"]["internal"]["v2"]["render_pending"] = False   # 대조: 다시 그린 뒤에도 옛 값이면 잡힘
    v, _ = _judge_mid([r])
    assert [x for x in _ids(v, "R-MONITOR-001-2") if x["device"] == 4]


def test_baseline_minus_errors_shown_in_report():
    # 고정 TC 기준선에서 결함 하나 되돌린 판의 시험 명령이 실패한 짝은 결과표 '끝나지 않은 일'에 '일부 못 가림'으로 남음
    from evaluation import report
    assert report.tc_not_done("MP-01", {"defects": [], "minus_errors": []}) == []
    rows = report.tc_not_done("MP-01", {"defects": [], "minus_errors": [{"defect_id": "D2", "tc": "TC-1", "error": "x"},
                                                                       {"defect_id": "D1", "tc": "TC-2", "error": "y"}]})
    assert len(rows) == 1 and rows[0]["status"] == "일부 못 가림" and "2짝" in rows[0]["why"] and "D1, D2" in rows[0]["why"]
    failed = report.tc_not_done("MP-02", {"failed": "창 열기 실패", "defects": []})
    assert failed[0]["status"] == "실패" and failed[0]["job"] == "TC-MP-02"
    text = "\n".join(report.not_done_section({"not_done": rows + failed}))
    assert "| TC-MP-01-되돌린 판 | 고정 TC 7개 기준선 | MP-01 | - | 일부 못 가림 | 인프라 실패 |" in text


def test_not_run_jobs_are_not_called_failures():
    # 연습 잇기(2026-12-05): 안 돌린 'AI 호출' 일(대기)이 결과표에 '인프라 실패'로 보이던 것
    from evaluation import report
    assert report.run_state("", "대기") == "안 돎"
    assert report.run_state("", "실패") == "인프라 실패"
    assert report.run_state("AI 호출 실패: 로그인", "실패") == "AI 실패"
    text = "\n".join(report.not_done_section({"not_done": [{"job": "A-MP-01-1", "arm": "ai_team", "target": "x/MP-01/v.html",
                                                             "seed": 1, "status": "대기", "why": ""}]}))
    assert "| 대기 | 안 돎 |" in text
