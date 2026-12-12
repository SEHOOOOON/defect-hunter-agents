"""2026-11-29 두 검수(통합 작업 목록 1-1·1-2)로 고친 것의 자체 시험. 브라우저 없이 흉내로 봅니다."""
from pathlib import Path

from evaluation import merge_bank, run_eval
from hunter import claude_runner, explore


def test_같은_모양_결함은_같은_사본에_넣지_않음(monkeypatch):
    """검수 8번: 탐색은 같은 모양(규칙·값·장비/화면·동작)의 둘째 결함을 신고하지 않으므로 다른 사본으로 보냄."""
    monkeypatch.setattr(merge_bank, "differs", lambda *a, **k: True)
    monkeypatch.setattr(merge_bank, "_w", lambda p, t: p)
    key = ("위반", "R-MODE-001-1", "mode", False, "apply")
    d1 = {"defect_id": "A", "patches": [{"search": "aa", "replace": "AA"}]}
    d2 = {"defect_id": "B", "patches": [{"search": "bb", "replace": "BB"}]}
    copy = {"name": "MN-01", "text": "aa bb cc", "acc": []}
    assert merge_bank.try_add(None, copy, d1, [{"name": "apply"}], {key}, "aa bb cc", Path(".")) is None
    assert merge_bank.try_add(None, copy, d2, [{"name": "apply"}], {key}, "aa bb cc", Path(".")) == "같은 모양"
    other = {"name": "MN-02", "text": "aa bb cc", "acc": []}
    assert merge_bank.try_add(None, other, d2, [{"name": "apply"}], {key}, "aa bb cc", Path(".")) is None
    # 모양이 다르면 같은 사본에 들어감
    d3 = {"defect_id": "C", "patches": [{"search": "cc", "replace": "CC"}]}
    assert merge_bank.try_add(None, copy, d3, [{"name": "apply"}], {("문구", "N대 적용")}, "aa bb cc", Path(".")) is None


def test_판을_연달아_못_열면_무작위_누르기가_멈춤(monkeypatch, tmp_path):
    """검수 1번: 열기 실패는 누른 수가 늘지 않아 끝없이 돌았음 → 3번 연달아 실패하면 멈추고 이유를 남김."""
    def broken(*a, **k):
        raise TimeoutError("첫 화면이 안 뜸")
    # 2026-12-01: 판 열기가 hunter.engine.open_vccs로 옮겨감(v1·v2 판 고르기). 같은 열기 실패를 그쪽에서 냄
    monkeypatch.setattr(explore.engine, "open_vccs", broken)
    import random
    ex = explore.Explorer(None, tmp_path / "x.html", [], "R999", tmp_path, budget=100)
    n = ex.run_walks(random.Random(1))
    assert n == explore.OPEN_FAIL_STOP and ex.stopped and ex.n_actions == 0


def test_AI_호출_실패_세기():
    """검수 10번: 다시 부른 뒤 성공하면 실패 아님, 끝내 못 받으면 역할별로 셈."""
    recs = [{"role": "탐색 설계관", "attempt": 1, "result": "형식 오류"}, {"role": "탐색 설계관", "attempt": 2, "result": "성공"},
            {"role": "의미 판정관", "attempt": 1, "result": "시간 초과(600초)"}, {"role": "의미 판정관", "attempt": 2, "result": "형식 오류"},
            {"role": "원인 분석관", "attempt": 1, "result": "JSON 아님(종료 코드 1)"}]
    assert claude_runner.failed_calls(recs) == {"의미 판정관": 1, "원인 분석관": 1}


def test_실패_규칙():
    """분석 계획 v2 4절: 탐색에 쓰이는 AI 호출 실패·탐색 멈춤은 실패, 원인 분석관 실패는 기록만."""
    assert run_eval.failure_reason({"counts": {"ai_failed": {"원인 분석관": 2}}}) is None
    assert "의미 판정관" in run_eval.failure_reason({"counts": {"ai_failed": {"의미 판정관": 1}}})
    assert "멈춤" in run_eval.failure_reason({"counts": {"explore_stopped": "판을 3번 연달아 열지 못함"}})


def test_본_평가_실행표_순서와_수(monkeypatch):
    """분석 계획 v2 3절(v1 본 평가): 4n + 6번, 늘어난 'AI 호출' 4번(첫째 보통·첫째 어려움 사본의 씨앗 2·3)은 맨 뒤."""
    monkeypatch.setattr(run_eval, "_v2_eval", lambda: False)
    copies = [{"name": "MN-01", "kind": "보통"}, {"name": "MN-02", "kind": "보통"}, {"name": "MH-01", "kind": "어려움"}]
    jobs = run_eval.merged_plan(copies)
    assert len(jobs) == 4 * len(copies) + 6
    tail = [(j["arm"], j["group"], j["seed"]) for j in jobs[-4:]]
    assert tail == [("ai_team", "MN-01", 2), ("ai_team", "MH-01", 2), ("ai_team", "MN-01", 3), ("ai_team", "MH-01", 3)]
    assert sum(1 for j in jobs if j["arm"] == "code_only" and j["target"] != "clean") == 3 * len(copies)
    assert len({j["job"] for j in jobs}) == len(jobs)


def test_v2_본_평가_실행표(monkeypatch):
    """v2(D-109 'AI 호출이 주인공'): 사본마다 AI 호출 씨앗 1·2·3 + AI 미호출 씨앗 1, 결함 없는 판 두 방식 1번씩 = 3n + 2번(D-137, 사본마다 AI 호출 씨앗 1·2)."""
    monkeypatch.setattr(run_eval, "_v2_eval", lambda: True)
    copies = [{"name": "MN-01", "kind": "보통"}, {"name": "MN-02", "kind": "보통"}, {"name": "MH-01", "kind": "어려움"}]
    jobs = run_eval.merged_plan(copies)
    assert len(jobs) == 3 * len(copies) + 2 and len({j["job"] for j in jobs}) == len(jobs)
    assert sum(1 for j in jobs if j["arm"] == "ai_team" and j["target"] != "clean") == 2 * len(copies)
    assert sum(1 for j in jobs if j["arm"] == "code_only" and j["target"] != "clean") == len(copies)
    assert [(j["arm"], j["seed"]) for j in jobs[:2]] == [("ai_team", 1), ("code_only", 1)]   # 짝 비교가 먼저
    assert sorted((j["arm"], j["seed"]) for j in jobs if j["target"] == "clean") == [("ai_team", 1), ("code_only", 1)]
    assert {j["seed"] for j in jobs if j["arm"] == "ai_team"} == {1, 2}


def test_실행_보고서는_재현_스크립트_없는_신고도_씀(tmp_path):
    """2026-11-29 AI 짧은 연습(R058)이 찾음: AI 쪽 '알려진 결함 다시 찾음'·'의미 결함 후보'는 재현 기록이 없어 보고서가 멈췄음."""
    import json
    from hunter import report_run
    led = {"run_id": "RT", "arm": "ai_team", "target": {"name": "t"}, "stopped": "예산 다 씀", "when": "-", "calls": [],
           "counts": {"actions": 10, "exec_errors": 0, "held": {}},
           "coverage": {"cells_filled": 1, "cells_total": 2},
           "found": [{"id": "S-1", "layer": "2층", "rule_id": "R-X", "known_issue": "K-03", "status": "알려진 결함 다시 찾음"},
                     {"id": "C-1", "layer": "1층", "rule_id": "R-Y", "repro": {"reproduced": 2}, "issue": "runs/RT/candidates/C-1/issue.md"}]}
    (tmp_path / "ledger.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    html = report_run.write(tmp_path).read_text(encoding="utf-8")
    assert "S-1" in html and "-/2" in html and "2/2" in html


def test_시트2_눈가림은_방식을_가리고_답을_풀어_씀(monkeypatch, tmp_path):
    """D-72: 시트 2 화면에는 방식·실행 번호·이슈 번호가 없고, 질문 번호로 적은 답을 대응표로 풀어 결과표가 읽는 꼴로 씀."""
    import json
    import yaml
    from evaluation import sheet2
    c = {"ask": [{"kind": "신고", "rule": "R-X", "key": "k", "items": [
        {"arm": "탐색 중 AI 호출", "run": "A-MN-01-1", "variant": "MN-01", "issue": "C-A-MN-01-1-003", "title": "R-X 위반: 장비 1번"},
        {"arm": "탐색 중 AI 미호출", "run": "K-MN-01-2", "variant": "MN-01", "issue": "C-K-MN-01-2-001", "title": "R-X 위반: 장비 1번"}]}],
         "matched_total": 1, "sample": [{"arm": "탐색 중 AI 미호출", "run": "K-MN-02-1", "variant": "MN-02", "issue": "C-K-1",
                                          "defect": "EV-09-b", "title": "R-Y 위반"}]}
    md = sheet2.render(c, "본평가.json")
    assert "A-MN-01-1" not in md and "K-MN" not in md and "탐색 중 AI 호출이" not in md and "| 탐색 중" not in md
    monkeypatch.setattr(sheet2, "ROOT", tmp_path)
    (tmp_path / "docs" / "점검").mkdir(parents=True)
    (tmp_path / "evaluation" / "results").mkdir(parents=True)
    (tmp_path / "docs" / "점검" / "시트2_본평가_대응표.json").write_text(json.dumps({**c, "ask": sheet2.ordered(c)}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "evaluation" / "results" / "사람_판정_눈가림.yaml").write_text("1: {판정: 진짜 결함, 근거: REQ-004, 묶음: 표시}\n", encoding="utf-8")
    (tmp_path / "evaluation" / "results" / "표본_점검_눈가림.yaml").write_text("1: 맞음\n", encoding="utf-8")
    sheet2.unblind(tmp_path / "본평가.json")
    human = yaml.safe_load((tmp_path / "evaluation" / "results" / "사람_판정.yaml").read_text(encoding="utf-8"))
    assert human["A-MN-01-1"]["C-A-MN-01-1-003"]["판정"] == "진짜 결함" and "K-MN-01-2" in human
    smp = yaml.safe_load((tmp_path / "evaluation" / "results" / "표본_점검.yaml").read_text(encoding="utf-8"))
    assert smp == {"K-MN-02-1/C-K-1": "맞음"}
