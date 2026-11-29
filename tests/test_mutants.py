"""자동 변이 생성기 시험(D-54): 범위 안 제어 함수만, 줄 하나만 바꾸고, 찾을 글은 한 번만 나옴."""
from evaluation import mutants
from evaluation.bank import CLEAN


def test_제어_함수만_찾음():
    text = CLEAN.read_text(encoding="utf-8")
    ranges = mutants.function_ranges(text)
    assert len(ranges) >= 12 and all(lo < hi for lo, hi in ranges)


def test_변이는_찾을_글이_한_번만_나오고_문구는_안_바꿈():
    text = CLEAN.read_text(encoding="utf-8")
    lines = text.split("\n")
    cands = mutants.candidates(text)
    assert cands
    for c in cands[:30]:
        p = mutants.unique_patch(lines, c["line"], c["new"])
        if p:
            assert text.count(p["search"]) == 1
            assert "showToast(" not in lines[c["line"]]
