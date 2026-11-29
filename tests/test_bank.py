"""엔진 자체 시험 5: 평가 틀(변형판 만들기·힌트 검사). 브라우저 없이 봅니다."""
import pytest

from evaluation import bank

CLEAN = "function applyPanelCommands() {\n  let appliedCount = 0;\n  devices.forEach(d => d.x = 1);\n}\n"


def test_힌트_주석과_이름을_반려():
    v = CLEAN.replace("let appliedCount = 0;", "let appliedCount = 0; // bug here")
    assert any("주석" in p for p in bank.hint_check(CLEAN, v))
    v2 = CLEAN.replace("let appliedCount = 0;", "let bugInjected = true; let appliedCount = 0;")
    assert any("힌트" in p for p in bank.hint_check(CLEAN, v2))


def test_정상판에_있던_이름은_힌트로_치지_않음():
    v = CLEAN.replace("d.x = 1", "d.x = 2")
    assert bank.hint_check(CLEAN, v) == []


def test_찾을_글은_정확히_한_번():
    with pytest.raises(ValueError):
        bank.apply_patches(CLEAN, [{"defect_id": "T", "patches": [{"search": "d", "replace": "e"}]}])
    out = bank.apply_patches(CLEAN, [{"defect_id": "T", "patches": [{"search": "d.x = 1", "replace": "d.x = 2"}]}])
    assert "d.x = 2" in out


def test_유형으로_묶음과_층을_정함():
    from evaluation import seal
    assert set(seal.GROUP_OF) == set(range(1, 23))           # 유형 22종이 모두 묶음에 들어감
    assert seal.LAYER2 == {14, 20, 21, 22}                    # 의미 유형 중 안내·문구는 2층
    assert sum(sum(p["groups"].values()) + p["outside"] for p in seal.PARTS) == 36  # 출제 요청 합계: 묶음 33 + 유형표 밖 3
