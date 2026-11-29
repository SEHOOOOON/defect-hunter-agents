"""엔진 자체 시험 8: 기준 밖 의심(D-41) — 관계 가설, 행동 지도, 기준 밖 검토 연결(AI 대신 가짜 응답)."""
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

from hunter import anomaly, loop, oracle
from hunter.explore import Explorer

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "target/clean_v2/virtual-controller.html"
DV05 = ROOT / "evaluation/dev_bank/DV-05/virtual-controller.html"
UNDO = {"relation_id": "MR-T1", "hypothesis": "+ 한 번 뒤 − 한 번이면 대기값이 그대로", "heuristic": "제품 자신과의 일관성",
        "seq_a": [{"name": "select_card", "args": {"dev_id": 3}}, {"name": "temp_up"}, {"name": "temp_down"}],
        "seq_b": [{"name": "select_card", "args": {"dev_id": 3}}], "compare": ["pending"], "expect": "same"}
ROUND = {"relation_id": "MR-T2", "hypothesis": "°C→°F→°C 왕복 뒤 화면은 처음과 같음", "heuristic": "제품 자신과의 일관성",
         "seq_a": [{"name": "switch_unit", "args": {"unit": "F"}}, {"name": "switch_unit", "args": {"unit": "C"}}],
         "seq_b": [{"name": "select_card", "args": {"dev_id": 4}}], "compare": ["cards", "devices"], "expect": "same"}


def _explorer(browser, target, tmp_path):
    return Explorer(browser, target, oracle.load_rules(), "RT", tmp_path, 200)


def test_관계_가설_정상판은_맞고_DV05는_어긋남(tmp_path):
    with sync_playwright() as p:
        b = p.chromium.launch()
        ex = _explorer(b, CLEAN, tmp_path)
        ex.run_relations([UNDO, ROUND])
        ex5 = _explorer(b, DV05, tmp_path / "dv5")
        (tmp_path / "dv5").mkdir()
        ex5.run_relations([UNDO])
        b.close()
    assert [r["result"] for r in ex.relations] == ["맞음", "맞음"]
    assert ex5.relations[0]["result"] == "어긋남" and "setTemp" in ex5.relations[0]["diffs"][0]


def test_행동_지도가_온도_걸음_크기를_적음():
    def rec(name, before_t, after_t):
        dev = [{"id": 1, "name": "IDU-00", "status": "STOP", "currentTemp": 25.0, "setTemp": 24, "mode": "COOL",
                "fanSpeed": "LOW", "locked": False, "errorCode": None}]
        def st(t):
            return {"internal": {"devices": dev, "pending": {"id": 1, "status": "STOP", "setTemp": t, "mode": "COOL",
                                                             "fanSpeed": "LOW", "locked": False},
                                 "selected": [1], "multi": False, "gateway_online": True, "role": "ADMIN", "unit": "C"},
                    "screen": {"cards": {"1": "x"}, "card_cls": {"1": "c"}, "panel_temp": f"{t}°C", "overview": {},
                               "panel": {"active": True}}}
        return {"id": f"E-{name}-{after_t}", "action": {"name": name}, "ok": True, "before": st(before_t), "state": st(after_t),
                "toasts": []}
    g = anomaly.behavior_map([rec("temp_up", 24, 25), rec("temp_down", 25, 23)])
    sigs = {k[0]: list(v) for k, v in g.items()}
    assert "대기 setTemp +1.00" in sigs["temp_up"][0] and "대기 setTemp -2.00" in sigs["temp_down"][0]


def test_기준_밖_검토_연결과_재현(monkeypatch):
    # 재현 스크립트는 자기 위치에서 저장소를 찾으므로, 실행 폴더는 실제처럼 저장소 안 runs/ 아래에 둡니다.
    tmp_path = ROOT / "runs" / "RT-시험"
    shutil.rmtree(tmp_path, ignore_errors=True)
    tmp_path.mkdir(parents=True)
    try:
        _review(tmp_path, monkeypatch)
    finally:
        shutil.rmtree(tmp_path, ignore_errors=True)


def _review(tmp_path, monkeypatch):
    def fake_call(role, prompt, user_input, schema, max_turns=2, **kw):
        assert "## 행동 지도" in user_input and "MR-T1" in user_input
        item = {"item_id": "O-1", "refs": ["MR-T1"], "verdict": "suspicious", "heuristic": "제품 자신과의 일관성",
                "expectation": "+ 와 − 는 같은 걸음이어야 함", "reason": "되돌린 뒤 대기값이 1도 낮음", "evidence_ids": []}
        ex_ = holder["ex"]
        item["evidence_ids"] = [ex_.relations[0]["evidence"][0]]
        bad = {**item, "item_id": "O-2", "refs": ["G999"]}  # 없는 묶음 → 인용 검사에서 버려져야 함
        assert "## 이미 결함으로 정한 것" not in user_input  # 결함 심은 판에는 알려진 결함 목록을 주지 않음(D-56)
        known = {**item, "item_id": "O-3", "known_id": "K-09"}  # 이미 정한 결함 → 새 의심으로 올리지 않음
        fake_known = {**item, "item_id": "O-4", "known_id": "K-99"}  # 없는 알려진 결함 ID → 버림
        return {"items": [item, bad, known, fake_known]}, {"calls": []}

    holder = {}
    monkeypatch.setattr(loop.claude_runner, "call", fake_call)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ex = _explorer(b, DV05, tmp_path)
        holder["ex"] = ex
        ex.run_relations([UNDO])
        b.close()
    calls, out = loop.review_outside(tmp_path, ex, oracle.load_rules(), DV05, "RT", lambda s: None)
    assert out["dropped_by_citation"] == 3 and out["suspicious"] == 1  # 목록이 없으니 K-09도 '없는 ID'로 버림
    assert out["known_refound"] == []
    s = out["suspects"][0]
    assert s["repro"]["reproduced"] == 2 and s["status"].startswith("기준 밖 의심")


def test_알려진_결함_목록은_원본에만():
    assert loop.load_known(loop.ORIGINAL) and loop.load_known(CLEAN) == []


def test_승인한_상식_규칙이_어긋나면_신고(monkeypatch):
    import yaml
    tmp = ROOT / "runs" / "RT-상식"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        f = tmp / "상식_규칙.yaml"
        f.write_text(yaml.safe_dump({"rules": [{"rule_id": "R-COM-T1", "statement": "+ 한 번 뒤 − 한 번이면 그대로", "why": "되돌리기",
                                                "kind": "되돌리기", "seq_a": UNDO["seq_a"] + [{"name": "apply"}],
                                                "seq_b": UNDO["seq_b"] + [{"name": "apply"}], "compare": ["devices"],
                                                "expect": "same", "approval": "승인"}]}, allow_unicode=True), encoding="utf-8")
        monkeypatch.setattr(loop, "COMMON_RULES", f)
        with sync_playwright() as p:
            b = p.chromium.launch()
            ex = _explorer(b, DV05, tmp)
            found, used = loop.check_common_rules(tmp, ex, DV05, "RT", lambda s: None)
            ex_c = _explorer(b, CLEAN, tmp)
            found_c, _ = loop.check_common_rules(tmp, ex_c, CLEAN, "RC", lambda s: None)
            b.close()
        assert len(found) == 1 and found[0]["repro"]["reproduced"] == 2 and used > 0
        assert found_c == []  # 고친 판에서는 맞음
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_요약은_드문_묶음도_빠뜨리지_않음():
    """2026-11-28 리허설: 묶음이 많을 때 한 번만 나온 동작이 잘려 판정관이 못 봤던 문제."""
    from hunter import anomaly
    groups = {}
    for i in range(300):  # 흔한 묶음 300개(조건만 다름)
        groups[("set_temp", (("delta", 1),), (f"조건{i}",))] = {("대기 setTemp +1.00",): (50, [f"S{i}"])}
    groups[("toggle_multi", (), ("드문조건",))] = {("드문 모양",): (1, ["S-드문"])}
    s = anomaly.summarize(groups)
    assert any(x.get("모양") == "드문 모양" for x in s)
    assert s[0]["모양"] == "드문 모양"  # 갈리지 않는 묶음은 드문 것부터
    assert len(s) == 2  # 같은 조작·같은 모양은 조건을 모아 한 줄로


def test_의미_판정관도_알려진_결함을_따로_냄():
    from hunter import semantic
    cands = [{"candidate_id": "S-1", "rules": ["R-NOTIFY-001-2"], "evidence_ids": ["E-1"], "kind": "apply_notice", "template": "t"}]
    known = loop.load_known()
    text = semantic.judge_input(cands, {}, [], known)
    assert "K-07" in text and "Q" not in text.split("## 후보")[1][:5]
    j = {"candidate_id": "S-1", "verdict": "defect", "rule_ids": ["R-NOTIFY-001-2"], "evidence_ids": ["E-1"], "reason": "r"}
    ok, bad = semantic.check_citations([{**j, "known_id": "K-07"}], cands, {k["id"] for k in known})
    assert len(ok) == 1 and not bad
    ok, bad = semantic.check_citations([{**j, "known_id": "K-99"}], cands, {k["id"] for k in known})
    assert not ok and "알려진 결함" in bad[0]["dropped"]
