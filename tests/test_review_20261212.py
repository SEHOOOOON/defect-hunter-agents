"""2026-12-12 전체 검수에서 찾아 고친 것(D-139): 합격 표시·확인표·분모·AI 호출 다시 부르기."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from evaluation import report, sheet2
from hunter import claude_runner
from tools import final_report


def _crit(wait: int) -> dict:
    return {"찾기": {"값": "7/10", "비율": 0.8, "선": 0.7}, "찾기 v2": {"값": "8/10", "비율": 0.8, "선": 0.7, "영역 못 정함": 0},
            "헛경보": {"고친 판 잘못된 신고": 0, "그중 규칙 밖 의심": 0, "규칙 밖 의심 판정 대기": wait, "결함 없는 판 진짜 문제": 0,
                     "정확도": 0.9, "AI 호출만 정확도": 0.9, "채점 불가": 0, "결함 없는 판 실행": {"AI 미호출": 1, "AI 호출": 1},
                     "사람 판정": "사람 판정 반영", "선": "0건·0.80"},
            "사람 부담": {"한 건 평균(분)": 2.0, "이슈 수": 10, "선": 3.0}}


def test_의심_판정_대기면_실무_합격을_내지_않음():
    whole = lambda c: [x for x in final_report.criteria_lines(c) if "**실무 합격(" in x][0]  # noqa: E731
    assert "아직 아님" in whole(_crit(5))          # 예전엔 ② 칸이 '판정 전'인데 여기만 ✅ 합격
    assert "✅ 합격" in whole(_crit(0))


F_MD = """# F-R9-001 기준 밖 의심(규칙 밖 탐색관): 응답 없음 표시가 남아야 함

- **상태**: 기준 밖 의심(사람 판단) — 규칙 카드 위반이 아님
- **증상**: 잘못 나온 글 '1층 냉방 IDU-03'
- **요구사항대로라면**: 새로고침 뒤에도 '응답 없음'이 남아야 함
- **AI 이유**: REQ-CMD-004
- **근거 단계**: E-R9-00283 (화면 변화 묶음 R3-M036)
- **재현**: 새 창에서 2번 중 2번
- **재현 스크립트**: `runs/R9/candidates/F-R9-001/repro.py`

## 절차

1. 장비 카드 2번(IDU-01)을 누른다
2. 페이지를 새로고침한다
"""

X_MD = """# X-R9-001 기준 밖 의심: 일부만 반영되면 '일부만' 안내

- **상태**: 기준 밖 의심(사람 판단)
- **근거 관점**: 제품 자신과의 일관성
- **판정관 이유**: 같은 처지인데 안내가 다름
- **근거 묶음·관계**: G309 · 증거 E-R9-00598
- **재현**: 새 창에서 2번 중 2번
- **재현 스크립트**: `runs/R9/candidates/X-R9-001/repro.py`

## 의심한 변화 모양

- 대상 일부 반영 안 됨 / 안내: N대 적용 완료

## 절차

1. 잠금 켜기를 누른다
2. '적용' 버튼을 누른다
"""


def test_확인표가_의심의_절차를_보이고_실행번호는_숨김(tmp_path, monkeypatch):
    monkeypatch.setattr(sheet2, "ROOT", tmp_path)
    for sid, md in (("F-R9-001", F_MD), ("X-R9-001", X_MD)):
        d = tmp_path / "runs" / "R9" / "candidates" / sid
        d.mkdir(parents=True)
        (d / "suspect.md").write_text(md, encoding="utf-8")
    f = sheet2.explain("R9", "F-R9-001")
    assert f["한 일"] == ["장비 카드 2번(IDU-01)을 누른다", "페이지를 새로고침한다"]
    assert "응답 없음" in f["기대"] and "1층 냉방" in f["실제"] and f["설명"] == "REQ-CMD-004"
    x = sheet2.explain("R9", "X-R9-001")
    assert x["한 일"][0] == "잠금 켜기를 누른다" and "N대 적용 완료" in x["실제"] and "같은 처지" in x["설명"]
    assert x["기대"] == "일부만 반영되면 '일부만' 안내"    # 기대 줄이 없는 기준 밖 검토 의심은 제목에서(번호는 뺌)
    # 눈가림: 실행 번호(R9)가 확인표 칸에 들어가지 않음
    assert "R9" not in json.dumps([f, x], ensure_ascii=False)
    assert sheet2.explain("R9", "없는-의심") == {}


def test_결함_없는_판_의심은_심은_판_의심과_한_질문에_안_섞임(tmp_path, monkeypatch):
    monkeypatch.setattr(sheet2, "ROOT", tmp_path)
    monkeypatch.setattr(sheet2.report, "build", lambda *a, **k: {"arms": {}})
    jobs = []
    for run, target in (("A-clean-1", "clean"), ("A-MN-01-1", "boards/MN-01/virtual-controller.html")):
        d = tmp_path / "runs" / run
        d.mkdir(parents=True)
        sus = [{"id": f"F-{run}-001", "question_key": "같은 질문인가?", "expectation": "기대", "repro": {"reproduced": 2}},
               {"id": f"F-{run}-002", "question_key": "한 번만 재현", "expectation": "기대", "repro": {"reproduced": 1}}]
        (d / "ledger.json").write_text(json.dumps({"outside": {"suspects": sus}}, ensure_ascii=False), encoding="utf-8")
        jobs.append({"job": run, "arm": "ai_team", "target": target, "run_id": run, "status": "끝남"})
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"jobs": jobs}, ensure_ascii=False), encoding="utf-8")
    c = sheet2.collect(plan)
    groups = {g["kind"]: [i["issue"] for i in g["items"]] for g in c["ask"]}
    assert groups == {"규칙 밖 의심(결함 없는 판)": ["F-A-clean-1-001"], "규칙 밖 의심": ["F-A-MN-01-1-001"]}   # 1/2 재현은 빠짐


def test_실행이_모두_실패한_사본의_결함도_분모에_남음(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "ROOT", tmp_path)
    folder = tmp_path / "evaluation" / "practice" / "MN-09"
    folder.mkdir(parents=True)
    (folder / "spec.json").write_text(json.dumps({"variant_id": "MN-09", "defects": [
        {"defect_id": "D1", "group": "가", "layer": "1층", "type": 1, "area": "v2"},
        {"defect_id": "D2", "group": "라", "layer": "1층", "type": 2, "area": "v1"}]}), encoding="utf-8")
    (folder / "proof.json").write_text(json.dumps({"proofs": [{"defect_id": "D1", "observable": True},
                                                              {"defect_id": "D2", "observable": False}]}), encoding="utf-8")
    t = "evaluation/practice/MN-09/virtual-controller.html"
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"jobs": [
        {"job": f"A-MN-09-{s}", "arm": "ai_team", "target": t, "seed": s, "status": "실패", "run_id": None, "fail_reason": "구독 한도"}
        for s in (1, 2)]}), encoding="utf-8")
    res = report.build(plan, False)
    allk = res["defects_all"]
    assert set(allk) == {("MN-09", "D1"), ("MN-09", "D2")}
    assert allk[("MN-09", "D1")]["observable"] and not allk[("MN-09", "D2")]["observable"]
    assert allk[("MN-09", "D1")]["area"] == "v2" and allk[("MN-09", "D1")]["found_by"] is None
    a = res["arms"]["ai_team"]
    assert a["planned"]["MN-09"] == 2 and "MN-09" not in a["ran"]   # 'AI 호출'은 못 찾음으로 셈(D-136)


def test_JSON이_아닌_응답은_한_번_더_부름(monkeypatch):
    outs = [subprocess.CompletedProcess([], 1, stdout="Error: socket hang up", stderr=""),
            subprocess.CompletedProcess([], 0, stdout=json.dumps({"structured_output": {"ok": 1}, "usage": {}}), stderr="")]
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        return outs[len(calls) - 1]
    monkeypatch.setattr(claude_runner.subprocess, "run", fake_run)
    monkeypatch.setattr(claude_runner, "STOPPED", None)
    prompt = Path(__file__)
    so, log = claude_runner._call("탐색 설계관", prompt, "입력", {"type": "object"})
    assert so == {"ok": 1} and len(calls) == 2
    assert [r["result"] for r in log["calls"]] == ["JSON 아님(종료 코드 1)", "성공"]
    assert claude_runner.failed_calls(log["calls"]) == {}


def test_JSON이_아닌_응답이_계속되면_실패로_남음(monkeypatch):
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess([], 1, stdout="Error", stderr="")
    monkeypatch.setattr(claude_runner.subprocess, "run", fake_run)
    monkeypatch.setattr(claude_runner, "STOPPED", None)
    so, log = claude_runner._call("규칙 밖 탐색관", Path(__file__), "입력", {"type": "object"})
    assert so is None and len(calls) == 4   # 처음 + 기다렸다가 3번 더(D-140)
    assert claude_runner.failed_calls(log["calls"]) == {"규칙 밖 탐색관": 1}


def test_확인표는_판_이름을_가리고_근거_없는_진짜_결함은_잘못된_신고로(tmp_path, monkeypatch):
    """2026-12-12 사용자 결정(D-140 ⓐ+ⓑ): 화면에 판 이름(결함 없는 판)이 없고, 근거 번호 없는 '진짜 결함'은 풀 때 잘못된 신고."""
    import json as _j
    import yaml
    from evaluation import sheet2
    c = {"ask": [{"kind": "규칙 밖 의심(결함 없는 판)", "rule": None, "key": "q1",
                  "items": [{"arm": "x", "run": "R1", "variant": "clean", "issue": "F-1", "rule": None,
                             "kind": "규칙 밖 의심(결함 없는 판)", "title": "층 표시가 이상함"}]},
                 {"kind": "고친 판 v2 신고", "rule": None, "key": "q2",
                  "items": [{"arm": "x", "run": "R1", "variant": "고친 판 v2", "issue": "C-1", "rule": None,
                             "kind": "고친 판 v2 신고", "title": "잠김 수가 틀림"}]}],
         "matched_total": 0, "sample": []}
    monkeypatch.setattr(sheet2, "explain", lambda run, issue: None)
    md = sheet2.render(c, "p.json")
    assert "결함 없는 판" not in md.split("## 1부")[1] and "고친 판" not in md.split("## 1부")[1] and "clean" not in md
    assert "'진짜 결함'으로 볼 조건" in md
    monkeypatch.setattr(sheet2, "ROOT", tmp_path)
    (tmp_path / "docs" / "점검").mkdir(parents=True)
    (tmp_path / "evaluation" / "results").mkdir(parents=True)
    (tmp_path / "docs" / "점검" / "시트2_p_대응표.json").write_text(_j.dumps({**c, "ask": sheet2.ordered(c)}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "evaluation" / "results" / "사람_판정_눈가림.yaml").write_text(
        "1: {판정: 진짜 결함}\n2: {판정: 진짜 결함, 근거: 'REQ-007, Q3'}\n", encoding="utf-8")
    sheet2.unblind(tmp_path / "p.json")
    h = yaml.safe_load((tmp_path / "evaluation" / "results" / "사람_판정.yaml").read_text(encoding="utf-8"))
    got = {i: v["판정"] for d in h.values() for i, v in d.items()}
    first = sheet2.ordered(c)[0]["items"][0]["issue"]
    assert got[first] == "잘못된 신고" and sorted(got.values()) == ["잘못된 신고", "진짜 결함"]


def test_규칙_밖_의심_재현은_여러_번_나온_것_먼저():
    """2026-12-12 사용자 결정(D-140, U-47): 재현 상한 안에 들 의심을 여러 번 짚은 것부터(같으면 들어온 순서)."""
    from hunter.free_hunt import by_times
    a = {"question_key": "q-a", "symptom": "wrong_text", "quote": "층1"}
    b = {"question_key": "q-b", "symptom": "no_change", "element": "잠김 수"}
    c = {"question_key": "q-c", "symptom": "wrong_text", "quote": "온도"}
    kept = [a, b, c, dict(b), {"question_key": "q-z", "symptom": "no_change", "element": "잠김 수"}, dict(c)]
    order, times = by_times(kept, [a, b, c])
    assert [x["question_key"] for x in order] == ["q-b", "q-c", "q-a"]   # b: 같은 증상 3번, c: 같은 질문 2번, a: 1번
    assert (times[id(b)], times[id(c)], times[id(a)]) == (3, 2, 1)

