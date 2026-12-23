"""끊긴 실행 이어 하기(hunter/resume.py): 되감은 뒤 이어 간 결과가 안 끊긴 것과 같은지. AI는 부르지 않습니다."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from hunter import claude_runner, loop, oracle, resume
from hunter.explore import Explorer

ROOT = Path(__file__).resolve().parents[1]
V3 = ROOT / "target/v3_base/virtual-controller.html"
BASE = [{"charter_id": "CH-B1", "goal": "g", "steps": [{"name": "select_card", "args": {"dev_id": 1}}, {"name": "set_mode", "args": {"mode": "HEAT"}}, {"name": "apply"}]}]
STEPS = [{"name": "select_card", "args": {"dev_id": 7}}, {"name": "temp_up"}, {"name": "temp_up"}, {"name": "temp_down"}, {"name": "apply"}]


def run(out, budget, browser, monkeypatch, old=None, fail_at=None):
    """(탐색기, 진짜로 부른 AI 역할들). 규칙 밖 탐색관은 부를 때마다 의심 하나씩 냄."""
    asked = []

    def fake(role, prompt, user_input, schema, *a):
        asked.append(role)
        if len(asked) == fail_at:
            return None, {"calls": [{"role": role, "result": "오류"}]}
        ch = [{"charter_id": user_input.split("접두어")[-1].split()[0].strip(',":') + "-1", "goal": "g", "cells": [], "steps": STEPS * 3}]
        so = {"charters": ch}
        if role == "규칙 밖 탐색관":
            groups = json.loads(user_input.rsplit("```json\n", 1)[1].split("\n```")[0])
            so["suspicions"] = [{"evidence_id": g["예시"][0]["id"] if isinstance(g["예시"][0], dict) else g["예시"][0], "map_id": g["map_id"],
                                 "question_key": g["map_id"], "expectation": "x", "reason": "y", "symptom": "wrong_text", "quote": "없는 글"} for g in groups[:1]]
        return so, {"calls": [{"role": role, "result": "성공"}]}

    out.mkdir()
    monkeypatch.setattr(claude_runner, "_call", fake)
    monkeypatch.setattr(claude_runner, "TAPE", resume.Tape(out, old))
    monkeypatch.setattr(claude_runner, "CALL_LOG", None)
    ex = Explorer(browser, V3, oracle.load_rules(), "RT", out, budget, tape=claude_runner.TAPE)
    ex.result = loop.ai_rounds(ex, ex.rules, budget, 12, lambda s: None, base=BASE)
    return ex, asked


def look(ex):
    f = ex.free
    return {"누름": [(r["id"], r["charter_id"], r["action"]) for r in resume._lines(ex.out_dir / "steps.jsonl")], "의심": f.kept + f.dropped,
            "본 묶음": sorted(map(str, f.shown)), "조합": ex.cells, "후보": sorted(map(str, ex.candidates)), "호출": len(ex.result[0])}


def cut(src, dst, steps, answers):
    dst.mkdir()
    lines = (src / "steps.jsonl").read_bytes().splitlines(keepends=True)
    (dst / "steps.jsonl").write_bytes(b"".join(lines[:steps]) + lines[steps][:200])   # 마지막 줄은 쓰다가 끊김
    if answers is not None:
        rows = [a for a in resume._lines(src / resume.ANSWERS) if a["steps"] <= steps][:answers]
        (dst / resume.ANSWERS).write_text("".join(json.dumps(a, ensure_ascii=False) + "\n" for a in rows), encoding="utf-8")


def test_끊긴_실행을_이어_하면_안_끊긴_것과_같음(tmp_path, monkeypatch):
    with sync_playwright() as p:
        b = p.chromium.launch()
        full, asked = run(tmp_path / "full", 120, b, monkeypatch)
        want = look(full)
        assert "규칙 밖 탐색관" in asked and "탐색 설계관" in asked and want["의심"]
        n_ans = len(asked)
        # ① 계획 하나를 누르던 도중에 끊김
        cut(tmp_path / "full", tmp_path / "c1", 50, 99)
        ex, more = run(tmp_path / "r1", 120, b, monkeypatch, old=tmp_path / "c1")
        assert look(ex) == want
        assert 0 < len(resume._lines(tmp_path / "c1" / resume.ANSWERS)) == n_ans - len(more)   # 이미 받은 답은 다시 부르지 않음
        assert ex.tape.differs == 0
        # ② AI 답이 저장되지 않은 옛 기록: 누른 것은 그대로, 남은 만큼만 새로 누름
        cut(tmp_path / "full", tmp_path / "c2", 50, None)
        ex, _ = run(tmp_path / "r2", 120, b, monkeypatch, old=tmp_path / "c2")
        got = look(ex)["누름"]
        assert [x[2] for x in got[:50]] == [x[2] for x in want["누름"][:50]] and 50 < len(got) <= 120
        # ③ AI 부르기가 실패해 끝난 실행: 실패한 곳부터 다시 부름
        run(tmp_path / "f", 120, b, monkeypatch, fail_at=n_ans)
        ex, more = run(tmp_path / "r3", 120, b, monkeypatch, old=tmp_path / "f")
        assert len(more) == 1 and look(ex) == want
        # ④ 다른 기록을 이어 붙이면 멈춤
        rows = (tmp_path / "c1" / "steps.jsonl").read_text(encoding="utf-8", errors="ignore").replace("HEAT", "COOL")
        (tmp_path / "c1" / "steps.jsonl").write_text(rows, encoding="utf-8")
        with pytest.raises(resume.ResumeError):
            run(tmp_path / "r4", 120, b, monkeypatch, old=tmp_path / "c1")
        b.close()
