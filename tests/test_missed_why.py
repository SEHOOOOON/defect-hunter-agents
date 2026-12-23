"""놓친 까닭 가르기(tools/놓친까닭.py): 만든 글로 갈래마다 하나씩."""
import importlib

m = importlib.import_module("tools.놓친까닭")
C = [("a", "A", "x"), ("b", "B", "y"), ("c", "C", "z")]


def why(bad, seen=(), sus=(), c2=C, orig=None):
    return m.classify(C, c2, bad, bad, orig or bad, set(seen), set(sus))[0]


def test_갈래():
    ai = [C[0], ("q", "Q", "w"), C[2]]
    assert why(C) == m.WHY[0]
    assert why([C[0], ("b", "B", "w"), C[2]]) == m.WHY[1]
    assert why([C[0], ("b", "Q", "w"), C[2]], seen=[1]) == m.WHY[2]
    assert why(ai, seen=[0, 2]) == m.WHY[3]
    assert why(ai, seen=[1]) == m.WHY[4]
    assert why(ai, seen=[1], sus=[1]) == m.WHY[5]
    assert why(ai, seen=[1], c2=[C[0], ("흔들림", "흔들림", "흔들림"), C[2]]) == m.WHY[0]   # 결함 없는 판끼리도 다르면 흔적이 아님
    assert why(ai[:2]).startswith("가를 수 없음")
