"""엔진 자체 시험 3: 한 줄 흐름(AI 없이). 원본에서는 K-01을 찾고, 정상판에서는 0건이어야 합니다(PLAN 11절)."""
import json
import shutil
from pathlib import Path

from hunter import issues, oracle, run

ROOT = Path(__file__).resolve().parents[1]


def _run(target):
    before = set((ROOT / "runs").glob("R[0-9][0-9][0-9]"))
    assert run.main(["--target", target, "--no-ai"]) == 0
    new = sorted(set((ROOT / "runs").glob("R[0-9][0-9][0-9]")) - before)
    assert len(new) == 1
    ledger = json.loads((new[0] / "ledger.json").read_text(encoding="utf-8"))
    return new[0], ledger


def test_원본에서_K01을_찾고_2번_재현():
    out, ledger = _run("original")
    try:
        assert ledger["counts"]["confirmed"] == 1
        f = ledger["found"][0]
        assert f["rule_id"] == "R-TEMP-001-1" and f["layer"] == "1층"
        assert f["repro"]["reproduced"] == 2
        # K-01은 1단계에서 I-001로 확정했으므로, 같은 증상이면 새 이슈 없이 '이미 확정된 결함'으로 기록됩니다(PLAN 10-5).
        assert f.get("known_issue") == "I-001"
        script = (ROOT / f["repro"]["script"]).read_text(encoding="utf-8")
        assert "temp_down" in script and script.count("'temp_down'") == 9
    finally:
        shutil.rmtree(out)


def test_정상판에서는_0건():
    out, ledger = _run("clean")
    try:
        assert ledger["counts"]["candidates"] == 0
    finally:
        shutil.rmtree(out)


def test_감지기_범위_규칙():
    rule = next(r for r in oracle.load_rules() if r["id"] == "R-TEMP-001-1")
    state = {"internal": {"devices": [{"id": 1, "mode": "COOL", "setTemp": 15}, {"id": 2, "mode": "FAN", "setTemp": 10}]}}
    v = oracle.check(rule, state)
    assert [x["device"] for x in v] == [1]  # FAN 모드는 범위 규칙의 대상이 아님


def test_원인_분석_입력에_힌트_주석이_없음():
    rule = next(r for r in oracle.load_rules() if r["id"] == "R-TEMP-001-1")
    steps = [{"name": "select_card", "args": {"dev_id": 1}}] + [{"name": "temp_down"}] * 9 + [{"name": "apply"}]
    t = issues.cause_input(rule, {"device": 1, "field": "setTemp", "actual": 15, "expected": "16~30"}, steps,
                           ROOT / "target/original/virtual-controller.html")
    assert "Bug Injected" not in t and "adjustPanelTemp" in t
