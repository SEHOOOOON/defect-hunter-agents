"""식 검사기(hunter/rule_expr.py): 안전 막기, 그리고 상태를 일부러 틀리게 바꿨을 때 옛 검사기와 같은 카드를 잡는지."""
import copy
import json
from pathlib import Path

import pytest
import yaml

from adapters.vccs_v2 import observe as ad
from hunter import oracle_v2, rule_expr

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "tests/fixtures/v2_state_sample.json").read_text(encoding="utf-8"))
CARDS, BAD = rule_expr.load(yaml.safe_load((ROOT / "rules/v2/식.yaml").read_text(encoding="utf-8")))
ALL = {"내부", "화면", "API"}


ESCAPE = ('[x for k in [0] for g in [(g.gi_frame.f_back.f_back.f_back.f_globals for k in [0])] for x in g][0]'
          '["re"].enum.sys.modules["os"].getpid()')   # 2026-12-19 검증 보고서가 찾은 실제 탈출 식


@pytest.mark.parametrize("src", ['__import__("os")', "x.__class__", '"{0}".format(x)', "(lambda: 1)()", ESCAPE,
                                 '"a" * 4000000000', '찾기("(a+)+$", "aaaa")', "f.gi_frame"])
def test_blocks_unsafe(src):
    with pytest.raises((ValueError, SyntaxError)):
        rule_expr.compile_expr(src)


STATE_IDS = {"R-GRP-001-1", "R-GRP-001-5", "R-CMD-004-1", "R-LOCAL-004-2", "R-HIST-002-1", "R-HIST-002-2", "R-TEMP-001-V2-2",
             "R-GRP-002-3", "R-SCH-001-2"}   # 상태만 보는 카드


def _step(s, action="wait", api=None):
    return {"before": BASE, "state": s, "action": {"name": action, "args": {}}, "toasts": [], **({"api": api} if api else {})}


def _both(s):
    old = {t[0] for t in oracle_v2.invariant_checks(s)} & STATE_IDS
    new, blind, errs = rule_expr.evaluate(CARDS, ad.observe_step(_step(s)), ad.VIEWS, ALL)
    assert not errs and not blind
    return old, {v[0] for v in new} & STATE_IDS


def _v(s):
    return s["internal"]["v2"]


def _sc(s):
    return s["screen"]["v2"]


def _first_dev(s):
    return next(iter(_sc(s)["badges"]))


BREAK = {
    "R-CMD-004-1": lambda s: _sc(s)["badges"].__setitem__(_first_dev(s), ["응답 없음"]),
    "R-LOCAL-004-2": lambda s: _sc(s)["badges"].__setitem__(_first_dev(s), ["재부팅 중"]),
    "R-HIST-002-2": lambda s: _v(s).__setitem__("history_len", 501),
    "R-HIST-002-1": lambda s: _v(s)["history_tail"][-1].__setitem__("n", _v(s)["history_tail"][-1]["n"] + 5),
    "R-GRP-001-1": lambda s: _v(s)["groups"].append({"name": "둘째", "ids": list(_v(s)["groups"][0]["ids"][:1])}),
    "R-TEMP-001-V2-2": lambda s: _v(s)["schedules"][0].setdefault("set", {}).__setitem__("setTemp", 31),
    "R-GRP-001-5": lambda s: _sc(s)["group_tags"].__setitem__(next(iter(_sc(s)["group_tags"])), "엉뚱한 그룹"),
    "R-GRP-002-3": lambda s: _sc(s).__setitem__("group_list", []),
    "R-SCH-001-2": lambda s: _sc(s).__setitem__("schedule_list", []),
}


def test_base_agrees():
    assert not BAD
    old, new = _both(BASE)
    assert old == new == set()


@pytest.mark.parametrize("rid", sorted(BREAK))
def test_broken_state_caught_like_old(rid):
    s = copy.deepcopy(BASE)
    BREAK[rid](s)
    old, new = _both(s)
    assert rid in new and new == old


def test_screen_only_mode_marks_internal_cards_blind():
    _, blind, _ = rule_expr.evaluate(CARDS, ad.observe_step(_step(BASE)), ad.VIEWS, {"화면", "API"})
    assert STATE_IDS <= blind                # 상태 카드 9장은 모두 내부(그룹·이력 등)를 씀
    assert "R-API-002-1" not in blind        # API 응답만 보는 카드는 화면·API만 방식에서도 판정


@pytest.mark.parametrize("resp,bad", [({"error": {"code": "BUSY", "message": "처리 중"}}, False), ({"error": "BUSY"}, True)])
def test_api_error_format(resp, bad):
    api = {"method": "PATCH", "path": "/api/devices/1", "body": {"mode": "COOL"}, "status": 409, "response": resp}
    new, _, errs = rule_expr.evaluate(CARDS, ad.observe_step(_step(BASE, "api", api)), ad.VIEWS, ALL)
    assert not errs and (("R-API-002-1" in {v[0] for v in new}) is bad)
