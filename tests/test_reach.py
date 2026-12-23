"""tools/reach.py — 도달을 재는 자. 손으로 만든 작은 기록으로 봄."""
import json
from pathlib import Path

from hunter import rule_expr
from tools import reach

DEV = {1: {"id": 1, "locked": False, "status": "STOP"}, 2: {"id": 2, "locked": True, "status": "STOP"}}
SPECS = {
    "A": {"언제": "동작 == 'api' and API is not None and API['상태'] == 409", "기대": "True"},
    "B": {"언제": "동작 == 'apply'", "대상": "[d for d in 장비 if d in 전.처리중]", "기대": "True"},
    "C": {"기대": "all(장비[d]['locked'] for d in 장비 if d in 처리중)"},
    "D": {"기대": "len(장비) == 2"},
    "E": {"언제": "동작 == 'x' or 동작 == 'y'", "기대": "True"},
}


def env(action, user=True, busy=(), api=None, args=None):
    before = {"장비": DEV, "처리중": set(busy), "재부팅중": set(), "선택": {1}, "게이트웨이": True, "대기값": {"setTemp": 16}}
    return {"장비": DEV, "처리중": set(), "동작": action, "인자": args or {}, "사람동작": user, "API": api, "전": before}


def seen(*envs):
    r = reach.Reach(SPECS, [(16, 30)])
    for n, e in enumerate(envs):
        r.see(e, f"S{n}")
    return r


def test_nearest_moment_tells_which_piece_is_missing():
    r = seen(env("apply"), env("api", api={"상태": 202}))
    near = r.nearest("A")
    assert near["단계"] == "S1" and near["거짓"] == ["API['상태'] == 409"] and len(near["참"]) == 2
    assert seen(env("apply")).nearest("A")["못 셈"] == ["API['상태'] == 409"]   # API가 없어 셀 수 없음 ≠ 거짓


def test_empty_target_is_not_reached():
    r = seen(env("apply"))
    assert r.fired["B"] == 0 and r.nearest("B")["대상 비었음"]
    assert seen(env("apply", busy=[2])).fired["B"] == 1


def test_paths_mixes_and_edges():
    r = seen(env("apply", busy=[2]), env("api", api={"상태": 409, "본문": {"set": {"setTemp": 31}}}, args={"ids": [1]}))
    assert dict(r.paths["B"]) == {"화면": 1} and set(r.mixes["B"]) == {"처리 중", "잠김"}
    assert dict(r.edges_hit["B"]) == {16: 1} and dict(r.edges_hit["A"]) == {31: 1} and dict(r.paths["A"]) == {"API": 1}
    assert reach.path_of("local_power", False) == "현장·사건"


def test_groups_cover_every_card_once():
    r = seen(*[env("apply")] * 20)
    g = reach.group(r.cards, r.fired, r.steps)
    assert g == {"A": "재는 카드", "B": "재는 카드", "C": "잴 수 없음", "D": "늘 켜짐", "E": "재는 카드"}
    assert r.nearest("E")["나눌 수 없음"]


def test_merge_keeps_reached_and_nearest():
    a, b = seen(env("apply")).result(), seen(env("api", api={"상태": 202})).result()
    m = reach.merge([a, b])
    assert m["단계 수"] == 2 and len(m["가까웠던 순간"]["A"]["참"]) == 2
    m = reach.merge([a, seen(env("api", api={"상태": 409})).result()])
    assert m["켜짐"]["A"] == 1 and "A" not in m["가까웠던 순간"]


def test_same_count_as_checker_on_real_state():
    """진짜 상태 표본에서 기존 검사기의 켜짐 수(Card.fired)와 같아야 이 자를 믿을 수 있음."""
    from adapters.vccs_v2 import observe as ad
    from tools.expr_compare import MODES, load_specs
    s = json.loads(Path(__file__).with_name("fixtures").joinpath("v2_state_sample.json").read_text(encoding="utf-8"))
    st = s.get("state", s)
    specs = load_specs()
    cards = rule_expr.load(specs)[0]
    r = reach.Reach(specs)
    for c in cards:
        c.fired = 0
    for name, args in (("apply", {}), ("select_card", {"dev_id": 1}), ("refresh", {})):
        e = ad.observe_step({"before": st, "state": st, "action": {"name": name, "args": args}, "ok": True, "kind": "user"})
        rule_expr.evaluate(cards, e, ad.VIEWS, MODES["내부"])
        r.see(e)
    assert {c.id: c.fired for c in cards if c.fired} == {k: v for k, v in r.fired.items() if v} and r.fired
