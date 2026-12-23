"""균형 순찰(D-184): 끄면 예전과 같음, 켜면 가짜 AI로 끝까지 돎, 예산을 안 넘음. 실제 AI는 부르지 않습니다."""
import json
import random
import re
from pathlib import Path

import jsonschema
from playwright.sync_api import sync_playwright

from hunter import charters, charters_v2, loop, oracle, patrol
from hunter.explore import Explorer

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "target/v2_base/virtual-controller.html"
S = patrol.S


def test_경계값은_한계_아래_같음_위를_모두_만들고_동작_검사를_지남():
    chs = patrol.edge_charters([(16, 30)])
    asked = {s["args"]["body"].get("setTemp") for c in chs for s in c["steps"] if s["name"] == "api" and s["args"]["method"] == "PATCH"}
    assert asked == {15, 16, 17, 29, 30, 31}
    from hunter.explore import validate_charter
    assert all(not validate_charter(c)[1] for c in chs)


def test_순서_변형은_뼈대를_지키고_장비를_한꺼번에_바꿈():
    from hunter.explore import validate_charter
    base = [S("group_create", name="로비", dev_ids=[3, 5]), S("api", method="PATCH", path="/api/devices/3", body={"mode": "HEAT"}, role=None),
            S("select_card", dev_id=3), S("apply")]
    for k in range(60):
        what, new = patrol.vary(base, random.Random(k))
        assert not validate_charter({"steps": new})[1], what
        assert [s["name"] for s in new[:3]] == [s["name"] for s in base[:3]] and new[-1] == base[-1] and len(new) > len(base)
        d = new[2]["args"]["dev_id"]
        assert new[0]["args"]["dev_ids"][0] == d and new[1]["args"]["path"] == f"/api/devices/{d}"   # 같은 장비는 계속 같은 장비
    assert base[2]["args"]["dev_id"] == 3   # 원래 순서는 안 바뀜


def test_피드백은_실제_실행과_까닭을_말함():
    a, b = S("select_card", dev_id=3), S("apply")
    ok = {"차터": "가", "계획": [a, b], "실행": [a, b], "못 누름": [], "버림": []}
    no = {"차터": "나", "계획": [a, b], "실행": [a], "못 누름": [{"동작": b, "까닭": "버튼이 꺼져 있음"}], "버림": ["목록 밖 동작: x"]}
    x, y = patrol.what_happened([ok, no])
    assert "모두 실행" in x["결과"]
    assert y["실제로 실행된 순서"] == ['select_card {"dev_id": 3}'] and y["못 한 동작과 까닭"] == ["목록 밖 동작: x", "apply: 버튼이 꺼져 있음"]


def test_AI에게_주는_글에_정답이나_공식_시험_표시가_없음():
    r = patrol.watcher()
    text = json.dumps(patrol.feedback(r, []), ensure_ascii=False) + patrol.goal_input(r, [c.id for c in r.cards[:8]], {}, 100) \
        + patrol.GOAL_PROMPT.read_text(encoding="utf-8")
    assert not re.search(r"공식|카드48|정답|결함판|p3-sealed|virtual-controller|시험에 쓰는", text)


def _run(tmp_path, monkeypatch, budget, **on):
    """가짜 AI로 ai_rounds를 끝까지. → (탐색기, 도달, 라운드, 보낸 글)"""
    sent = []

    def fake(role, prompt, user_input, schema, max_turns=2, **kw):
        sent.append((role, user_input))
        steps = [S("select_card", dev_id=7), S("set_mode", mode="HEAT"), S("apply")]
        if role == "목적지 계획관":
            ids = re.findall(r'"rule_id": "([^"]+)"', user_input)
            out = {"plans": [{"rule_id": ids[0], "steps": [], "impossible": "동작 목록에 없음"}] + [{"rule_id": i, "steps": steps} for i in ids[1:]]
                   + [{"rule_id": "R-없는카드", "steps": steps}]}
            jsonschema.validate({"plans": out["plans"][:-1]}, schema)   # 마지막 하나는 일부러 섞은, 부탁하지 않은 카드
        else:
            out = {"charters": [{"charter_id": f"CH-A{len(sent)}", "goal": "시험", "cells": [], "steps": steps + [S("open_drawer"), S("temp_up")]}] * 4}
        return out, {"calls": [{"role": role, "prompt_version": "t", "input_tokens": 0, "output_tokens": 0, "total_cost_usd": 0.0,
                                "seconds": 0.0, "result": "success"}]}
    monkeypatch.setattr(loop.claude_runner, "call", fake)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ex = Explorer(b, V2, oracle.load_rules(), "RT", tmp_path, budget)
        r = patrol.watcher() if on else None
        ex.on_step = r.on_step if r else None
        _, rounds, _ = loop.ai_rounds(ex, ex.rules, budget, 6, lambda s: None, base=[charters.SKELETON], probes_first=charters_v2.battery(0)[:1],
                                      free=False, reach=r, **on)
        b.close()
    return ex, r, rounds, sent


def test_모두_켜도_끝까지_돌고_예산을_안_넘음(tmp_path, monkeypatch):
    few = patrol.edge_charters([(16, 30)])[:3]
    monkeypatch.setattr(patrol, "edge_charters", lambda *a: few)   # 시험을 짧게
    ex, r, rounds, sent = _run(tmp_path, monkeypatch, 150, wide=True, feedback=True, goal=True)
    assert ex.n_actions <= 150 and not [h for h in ex.hints if h.startswith("도달 세기 오류")]
    w, g = next(x for x in rounds if x["source"] == "넓게(코드)"), next(x for x in rounds if x["source"] == "목적지 계획관")
    assert w["used"]["가서 더 해 보기"] <= 30 and 0 < w["used"]["이어 누르기"] <= 15 and g["누르기"] <= 37
    asked = [re.findall(r'"rule_id": "([^"]+)"', t) for role, t in sent if role == "목적지 계획관"]
    assert asked and max(sum(c in x for x in asked) for c in {c for x in asked for c in x}) <= patrol.GOAL_TRIES   # 카드마다 많아야 2번
    assert g["AI가 못 만든다고 한 것"] and all(x[0] not in y for i, x in enumerate(asked) for y in asked[i + 1:])   # 포기한 카드는 다시 안 물음
    d = [t for role, t in sent if role == "탐색 설계관"]
    assert d and "아직 한 번도 못 만든 상황" in d[0]


def test_끄면_새_단계도_새_칸도_없음(tmp_path, monkeypatch):
    ex, _, rounds, sent = _run(tmp_path, monkeypatch, 60)
    assert [x["source"] for x in rounds if "목적지" in x["source"] or "넓게" in x["source"]] == []
    assert sent and all(w not in t for _, t in sent for w in ("어디까지 왔나", "실제로 어떻게 됐나", "얇게 닿은"))


def test_결함_판이_어느_결함_없는_판에서_왔는지_가림(tmp_path):
    import importlib
    from pathlib import Path
    m = importlib.import_module("tools.v3_결함판")
    for base in ("v2_base", "v3_base"):
        text = (Path(m.ROOT) / "target" / base / "virtual-controller.html").read_text(encoding="utf-8")
        board = tmp_path / f"{base}.html"
        assert "target < 16" in text
        board.write_text(text.replace("target < 16", "target < 15", 1), encoding="utf-8")
        assert m.built_from(board) == base
    assert len(m.LOCKED) == len(set(m.LOCKED)) and all((Path(m.ROOT) / f).exists() for f in m.LOCKED)


def test_저장한_길은_모두_동작_검사를_지나고_그대로_한_번_바꿔서_두_번():
    chs = patrol.route_charters(3)
    saved = json.loads(patrol.ROUTES.read_text(encoding="utf-8"))["길"]
    assert len(chs) == 3 * len(saved) and [c["steps"] for c in chs[::3]] == [r["동작들"] for r in saved]
    assert len({c["charter_id"] for c in chs}) == len(chs)
    from hunter.explore import validate_charter
    assert all(not validate_charter(c)[1] for c in chs)
