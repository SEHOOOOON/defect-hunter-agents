"""검사식 다시 보기(hunter/expr_report.py): 버그가 남은 옛 판에서는 찾고 다시 일어나며, 고친 판에서는 안 나옵니다."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from hunter import engine, expr_report, report_run

ROOT = Path(__file__).resolve().parents[1]
STEPS = [("T1", {"name": "toggle_multi"}), ("T1", {"name": "setup_gateway", "args": {"online": False}}),
         ("T1", {"name": "toggle_multi"}), ("T2", {"name": "switch_unit", "args": {"unit": "F"}}),
         ("T2", {"name": "setup_gateway", "args": {"online": False}})]


@pytest.mark.parametrize("board, bug", [("target/v2_base", True), ("target/v3_base", False)])
def test_버그가_남은_판에서만_나오고_가장_짧은_절차를_고름(tmp_path, board, bug):
    target = ROOT / board / "virtual-controller.html"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v, now, lines = None, None, []
        for i, (window, step) in enumerate(STEPS, 1):
            if window != now:
                v, now = engine.open_vccs(browser, target), window
            lines.append(json.dumps({**v.run(step), "id": f"E-T-{i:05d}", "charter_id": window}, ensure_ascii=False))
        browser.close()
    (tmp_path / "steps.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    res = expr_report.write(tmp_path, target, log=lambda s: None)
    assert not res["계산 오류"]
    row = next((r for r in res["어긋난 규칙"] if r["규칙"] == "R-GATEWAY-002-2"), None)   # 통신이 끊기면 모두 '정지'로 세는 버그
    assert bool(row) is bug
    if bug:
        assert (row["횟수"], row["단계"], len(row["동작들"]), row["다시 해 보기"]) == (3, "E-T-00002", 1, "2/2")
        assert row["요구사항"].startswith("REQ-GATEWAY-002 ") and "정지 수" in row["이래야 함"] and "'stop': '16'" in row["본 값"]
        assert row["동작들"][0]["name"] == "setup_gateway"   # 기록에서는 2동작이었지만 상관없는 앞 동작은 뺌
    else:
        assert res["어긋난 규칙"] == []


def test_보고서에_따로_나오고_옛_기록은_그대로(tmp_path):
    led = {"run_id": "T", "arm": "code_only", "target": {"name": "x"}, "counts": {"actions": 1, "exec_errors": 0}, "calls": [],
           "coverage": {"cells_filled": 0, "cells_total": 1}, "stopped": "끝"}
    (tmp_path / "ledger.json").write_text(json.dumps(led), encoding="utf-8")
    assert "검사식이 본 어긋남" not in report_run.render(tmp_path)          # 검사식.json이 없는 예전 실행
    (tmp_path / "검사식.json").write_text(json.dumps({"검사식 수": 1, "계산 오류": {}, "어긋난 규칙": [
        {"규칙": "R-X", "요구사항": "<b>", "이래야 함": "꺼짐", "본 값": "켜짐", "횟수": 3, "단계": "E-1", "절차": ["누른다"], "다시 해 보기": "2/2"}]}), encoding="utf-8")
    html = report_run.render(tmp_path)
    assert "검사식이 본 어긋남" in html and "누른다 ← 이때 보입니다" in html and "&lt;b&gt;" in html
    assert "꺼짐" in html and "켜짐" in html and "검사식이 본 어긋남 1가지" in html
