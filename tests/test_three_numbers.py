"""세 숫자(코드만 · AI가 직접 · 합쳐서)를 세는 법. 화면은 띄우지 않습니다."""
import importlib.util
import json
from pathlib import Path

import evaluation.match as em

spec = importlib.util.spec_from_file_location("v3_board", Path(__file__).resolve().parents[1] / "tools" / "v3_결함판.py")
vb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vb)


def test_judge_three():
    assert vb.judge_three("잡음", False, False) == {"코드로": "찾음", "AI가 직접": "못 찾음", "합쳐서": "찾음"}
    assert vb.judge_three("탐색에서 안 나옴", False, True) == {"코드로": "못 찾음", "AI가 직접": "찾음", "합쳐서": "찾음"}
    assert vb.judge_three("판정 불가(기록 없음)", False, False)["합쳐서"] == "판정 불가"


def test_three_drops_pairs_either_side_cannot_judge(tmp_path):
    f, x, u = "찾음", "못 찾음", "판정 불가"
    off = {"가": {"합쳐서": [f, x]}, "나": {"합쳐서": [x, u]}, "다": {"합쳐서": [f, x]}}
    on = {"가": {"코드로": [f, x], "AI가 직접": [x, f], "합쳐서": [f, f]},
          "나": {"코드로": [f, x], "AI가 직접": [x, f], "합쳐서": [f, f]},      # 둘째는 끔 쪽이 판정 불가 → 뺌
          "다": {"코드로": [x, u], "AI가 직접": [x, f], "합쳐서": [x, f]}}      # 둘째는 켬 쪽 코드가 판정 불가 → 뺌
    for n, d in (("off", off), ("on", on)):
        (tmp_path / n).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    r = vb.three(tmp_path / "off", tmp_path / "on")
    assert (r["견준 결함"], r["뺀 결함(판정 불가)"]) == (4, 2)
    assert (r["1 코드만(AI 끔)"], r["2 AI가 직접(AI 켬)"], r["3 합쳐서(AI 켬)"]) == (2, 1, 3)
    assert (r["켬만 찾음"], r["끔만 찾음"]) == (2, 1)
    assert r["묶음별"]["A 기존 기능"] == {"결함": 4, "코드만": 2, "AI가 직접": 1, "합쳐서": 3}


def test_match_counts_only_symptoms_the_defect_makes(tmp_path, monkeypatch):
    sealed, run = tmp_path / "봉인", tmp_path / "runs" / "T-explore-M"
    run.mkdir(parents=True), sealed.mkdir()
    (sealed / "정답.json").write_text(json.dumps({"결함": [{"결함 번호": d, "목표 카드": "R", "묶음 판 번호": "M", "몫": "이번"} for d in ("d1", "d2")]}), encoding="utf-8")
    item = lambda i, kind, n=2: {"id": i, "kind": kind, "repro": {"reproduced": n, "script": f"runs/x/candidates/{i}/repro.py"}}   # noqa: E731
    (run / "ledger.json").write_text(json.dumps({"found": [item("code", "value")], "outside": {"suspects": [
        item("ai", "outside"), item("always", "outside"), item("broken", "outside"), item("once", "outside", 1), item("loose", "outside")]}}), encoding="utf-8")
    loose = run / "candidates" / "loose" / "repro.py"
    loose.parent.mkdir(parents=True)
    loose.write_text("def test_outside_suspect():\n    pass\n", encoding="utf-8")
    bad = {"loose": {"d1"}, "code": {"d1"}, "ai": {"d2"}, "always": {"clean", "d1", "d2"}, "once": {"d1"}}

    def passes(script, target):
        where = "clean" if target == vb.CLEAN else target.parent.name
        return None if script.parent.name == "broken" else where not in bad[script.parent.name]

    monkeypatch.setattr(em, "passes", passes)
    vb.match(sealed, "M", tmp_path / "runs")
    got = json.loads((run / "맞춤.json").read_text(encoding="utf-8"))
    assert got["코드"] == {"d1": ["code"], "d2": []} and got["AI"] == {"d1": [], "d2": ["ai"]}
    assert got["AI(느슨)"] == {"d1": ["loose"], "d2": []}   # AI 칸에는 안 들어감
    assert got["수"]["신고"] == {"코드": 1, "AI": 3, "AI(느슨)": 1} and got["수"]["확인 못 한 신고"] == 1
