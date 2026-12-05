"""결과표 보완(2026-12-02, D-100): AI 기여 나누기와 놓친 원인 '실행 무효'. 가짜 실행 기록으로만 봄(봉인 자료 안 씀)."""
import json
import shutil

from evaluation import report

ROOT = report.ROOT


def _run(run_id, found, steps, outside=()):
    d = ROOT / "runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "ledger.json").write_text(json.dumps({"found": found, "outside": {"suspects": [{"id": x} for x in outside]}}), encoding="utf-8")
    (d / "steps.jsonl").write_text("\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8")
    return d


def test_신고_출처():
    d = _run("RT-SRC", [{"id": "C1", "kind": "value", "evidence": ["E-1"]}, {"id": "C2", "kind": "value", "evidence": ["E-2"]},
                        {"id": "C3", "kind": "semantic"}, {"id": "C4", "kind": "value", "charter_id": "PB2-API_화면-1:B"},
                        {"id": "C5", "kind": "value", "evidence": ["E-3"]}],
             [{"id": "E-1", "charter_id": "CH-V0012"}, {"id": "E-2", "charter_id": "CH-A3-2"}, {"id": "E-3", "charter_id": "FA2-F1-3:A"}],
             outside=["O1"])
    try:
        report._SRC_CACHE.clear()
        got = {i: report.issue_source("RT-SRC", i) for i in ("C1", "C2", "C3", "C4", "C5", "O1", "없음")}
        assert got == {"C1": "공통", "C2": "AI 방향", "C3": "의미", "C4": "공통", "C5": "AI 방향", "O1": "기준 밖", "없음": "모름"}
    finally:
        shutil.rmtree(d)


def test_기여_표():
    arms = {"ai_team": {"defects": {("V1", "a"): {"found_by": "C1"}, ("V1", "b"): {"found_by": "C2"}}, "ran": {"V1"},
                        "src": {("V1", "a"): {"공통"}, ("V1", "b"): {"AI 방향"}}},
            "code_only": {"defects": {("V1", "a"): {"found_by": "X"}}, "ran": {"V1"}}}
    text = "\n".join(report.contribution_section(arms, [("V1", "a"), ("V1", "b")]))
    assert "| " + report.SOURCE_NAME["AI 방향"] + " | 1 | 1 |" in text
    assert "| " + report.SOURCE_NAME["공통"] + " | 1 | 0 |" in text
    assert "V1/b" in text
