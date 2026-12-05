"""의미 판정관이 짚은 '뜻이 틀린 조각'(2026-12-02): 인용 검사와 문구 재현 스크립트가 조각만 보는지."""
import tempfile
from pathlib import Path

from hunter import repro, semantic

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "target/v2_base/virtual-controller.html"


def test_조각은_관찰한_안내에_있어야_씀():
    cands = [{"candidate_id": "S-1", "rules": ["R-X"], "evidence_ids": ["E-1"], "items": [{"evidence_id": "E-1", "안내": "3대 모두 적용되었습니다"}]}]
    ok, bad = semantic.check_citations([{"candidate_id": "S-1", "verdict": "defect", "rule_ids": ["R-X"], "evidence_ids": ["E-1"],
                                         "reason": "r", "quote": "모두 적용"}], cands)
    assert ok[0]["quote"] == "모두 적용" and not bad
    ok, _ = semantic.check_citations([{"candidate_id": "S-1", "verdict": "defect", "rule_ids": ["R-X"], "evidence_ids": ["E-1"],
                                       "reason": "r", "quote": "없는 글"}], cands)
    assert "quote" not in ok[0] and ok[0]["quote_dropped"] == "없는 글"


def test_문구_재현_스크립트는_조각만_봄():
    steps = [{"name": "select_card", "args": {"dev_id": 3}}, {"name": "set_power", "args": {"on": True}}, {"name": "apply"}]
    # 재현 스크립트는 자기 위치에서 저장소를 찾으므로 저장소 안 임시 폴더에 만듦
    with tempfile.TemporaryDirectory(dir=ROOT / "runs") as d:
        s1, s2 = Path(d) / "a" / "repro.py", Path(d) / "b" / "repro.py"
        # 관찰한 글 전체는 다르지만(오탈자가 고쳐진 셈) 조각 '적용 완료'는 그대로 → 재현(시험 실패 = True)
        repro.write_toast_script(s1, ["R-X"], "시험", steps, "1대 적용 완료됨", V2, quote="적용 완료")
        # 조각이 관찰 글에 없으면 쓰지 않고 글 전체 비교 → 글이 달라 재현 안 됨
        repro.write_toast_script(s2, ["R-X"], "시험", steps, "1대 적용 완료됨", V2, quote="모두 실패")
        assert repro.run_script(s1, times=1) == [True]
        assert repro.run_script(s2, times=1) == [False]
