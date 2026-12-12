"""결과표 셈 규칙(분석 계획 v1 2절)이 코드와 맞는지: 다수결, 정확 이항 구간. 브라우저·AI 없음."""
from collections import defaultdict

from evaluation import report


def _arm():
    return {"defects": {}, "tries": defaultdict(int), "hits": {}, "found_d": {}, "miss_d": {}}


def test_같은_판을_3번_돌리면_2번_이상_찾은_결함만_찾음():
    a = _arm()
    a["tries"]["EV-01"] = 3
    # 결함 x: 3번 중 2번 찾음, 결함 y: 3번 중 1번만, 결함 z: 한 번도 못 찾음
    a["hits"] = {("EV-01", "x"): 2, ("EV-01", "y"): 1}
    a["found_d"] = {("EV-01", "x"): {"found_by": ["I-1"]}, ("EV-01", "y"): {"found_by": ["I-2"]}}
    a["miss_d"] = {("EV-01", "x"): {"found_by": None}, ("EV-01", "y"): {"found_by": None}, ("EV-01", "z"): {"found_by": None}}
    report.consolidate(a)
    assert a["defects"][("EV-01", "x")]["found_by"] and a["defects"][("EV-01", "x")]["hits"] == "2/3"
    assert a["defects"][("EV-01", "y")]["found_by"] is None and a["defects"][("EV-01", "y")]["hits"] == "1/3"
    assert a["defects"][("EV-01", "z")]["found_by"] is None and a["defects"][("EV-01", "z")]["hits"] == "0/3"


def test_한_번만_돌린_판은_한_번_찾으면_찾음():
    a = _arm()
    a["tries"]["EV-02"] = 1
    a["hits"] = {("EV-02", "x"): 1}
    a["found_d"] = {("EV-02", "x"): {"found_by": ["I-1"]}}
    report.consolidate(a)
    assert a["defects"][("EV-02", "x")]["found_by"]



def test_같은_판을_2번_돌리면_1번_이상_찾은_결함이_찾음():
    """2026-12-12 사용자 결정(D-137): v2 본 평가 'AI 호출'은 사본마다 2번, 2번 중 1번 이상이면 찾음(계획한 횟수의 절반 이상)."""
    a = _arm()
    a["tries"]["MN-01"] = 2
    a["hits"] = {("MN-01", "x"): 2, ("MN-01", "y"): 1}
    a["found_d"] = {("MN-01", "x"): {"found_by": ["I-1"]}, ("MN-01", "y"): {"found_by": ["I-2"]}}
    a["miss_d"] = {("MN-01", "z"): {"found_by": None}}
    report.consolidate(a)
    d = a["defects"]
    assert d[("MN-01", "x")]["found_by"] and d[("MN-01", "x")]["hits"] == "2/2"
    assert d[("MN-01", "y")]["found_by"] and d[("MN-01", "y")]["hits"] == "1/2"
    assert d[("MN-01", "z")]["found_by"] is None and d[("MN-01", "z")]["hits"] == "0/2"
    # 계획 2번 중 1번이 실패해 못 돌았어도 분모는 계획한 횟수(2)
    b = _arm()
    b["tries"]["MN-02"] = 1
    b["planned"] = {"MN-02": 2}
    b["hits"] = {("MN-02", "x"): 1}
    b["found_d"] = {("MN-02", "x"): {"found_by": ["I-1"]}}
    report.consolidate(b)
    assert b["defects"][("MN-02", "x")]["hits"] == "1/2" and b["defects"][("MN-02", "x")]["found_by"]


def test_정확_이항_구간이_알려진_값과_같음():
    # 표준 표 값(Clopper–Pearson 95%)
    for k, n, lo, hi in [(0, 10, 0.0, 0.3085), (5, 10, 0.1871, 0.8129), (10, 10, 0.6915, 1.0), (7, 25, 0.1207, 0.4939)]:
        a, b = report.cp_interval(k, n)
        assert abs(a - lo) < 1e-3 and abs(b - hi) < 1e-3
