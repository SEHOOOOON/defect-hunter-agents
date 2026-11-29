"""엔진 자체 시험 7: 탐색 루프 연결(AI 대신 가짜 응답). 실제 AI는 부르지 않습니다."""
from pathlib import Path

from playwright.sync_api import sync_playwright

from hunter import charters, loop, oracle
from hunter.explore import Explorer

ROOT = Path(__file__).resolve().parents[1]


def test_라운드가_설계관_차터를_검사해_실행하고_멈춤(tmp_path, monkeypatch):
    # 세션 공용 브라우저(pw_browser)를 쓰지 않습니다. 이 시험이 먼저 돌며 공용 브라우저를 띄우면,
    # 뒤의 한 줄 흐름 시험(run.main이 Playwright를 따로 엶)과 충돌합니다(2026-11-28 확인).
    sent = []

    def fake_call(role, prompt, user_input, schema, max_turns=2, **kw):
        sent.append(user_input)
        chs = {"charters": [
            {"charter_id": f"CH-A{len(sent) + 1}1", "goal": "VIEWER 복수 적용", "cells": ["모드×VIEWER+복수"],
             "steps": [{"name": "setup_role", "args": {"role": "VIEWER"}}, {"name": "toggle_multi"},
                       {"name": "select_card", "args": {"dev_id": 7}}, {"name": "set_mode", "args": {"mode": "HEAT"}},
                       {"name": "open_drawer"}, {"name": "apply"}]}]}
        return chs, {"calls": [{"role": role, "prompt_version": "test", "input_tokens": 0, "output_tokens": 0,
                                "total_cost_usd": 0.0, "seconds": 0.0, "result": "success"}]}

    monkeypatch.setattr(loop.claude_runner, "call", fake_call)
    rules = oracle.load_rules()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ex = Explorer(browser, ROOT / "target/clean_v2/virtual-controller.html", rules, "RT", tmp_path, 40)
        calls, rounds, stopped = loop.ai_rounds(ex, rules, 40, 6, lambda s: None, base=[charters.SKELETON])
        browser.close()
    assert rounds[0]["actions"] == 12 and len(calls) >= 1
    assert "## 라운드 요약" in sent[0] and "CH-A2" in sent[0]          # 요약과 차터 ID 접두어를 넘김
    assert any("목록 밖 동작: open_drawer" in d for d in ex.dropped)  # 목록 밖 동작은 버림
    assert ex.n_actions <= 40 and (stopped.startswith("예산 다 씀") or stopped in ("두 라운드 연속 새 칸 없음", "라운드 상한"))
    # D-77: 첫 설계관 라운드 뒤 남은 예산이 50동작 미만이면 다시 부르지 않음(40동작 예산이라 1번만)
    assert len(sent) == 1 and stopped.startswith("예산 다 씀(남은")
