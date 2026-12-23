"""식 검사기(hunter/rule_expr.py): 안전 막기, 그리고 상태를 일부러 틀리게 바꿨을 때 옛 검사기와 같은 카드를 잡는지."""
import copy
import json
import re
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


def _temp31(s):
    """예약 온도를 범위 밖(31)으로 — 화면 예약 목록 글도 같이 바꿈(12-20: 화면=내부 카드가 이제 설정 온도 숫자도 봐서,
    내부만 바꾸면 그 카드도 함께 울림. 이 시험은 범위 카드 하나만 보려는 것)."""
    x = _v(s)["schedules"][0]
    t0 = (x.get("set") or {}).get("setTemp")
    x.setdefault("set", {})["setTemp"] = 31
    unit = ad.observe_step(_step(s))["단위"]   # 화면은 화면 단위로 보임(표본은 °F)
    shown = f"설정 {round(31 * 1.8 + 32) if unit == 'F' else 31}°{unit}"
    head = f"{x['no']}{x.get('name') or ''}"
    _sc(s)["schedule_list"] = [(re.sub(r"설정 [0-9.]+°[CF]", shown, r) if "설정 " in r else r + shown)
                               if r.startswith(head) else r for r in _sc(s)["schedule_list"]]


BREAK = {
    "R-CMD-004-1": lambda s: _sc(s)["badges"].__setitem__(_first_dev(s), ["응답 없음"]),
    "R-LOCAL-004-2": lambda s: _sc(s)["badges"].__setitem__(_first_dev(s), ["재부팅 중"]),
    "R-HIST-002-2": lambda s: _v(s).__setitem__("history_len", 501),
    "R-HIST-002-1": lambda s: _v(s)["history_tail"][-1].__setitem__("n", _v(s)["history_tail"][-1]["n"] + 5),
    "R-GRP-001-1": lambda s: _v(s)["groups"].append({"name": "둘째", "ids": list(_v(s)["groups"][0]["ids"][:1])}),
    "R-TEMP-001-V2-2": lambda s: _temp31(s),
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


def _late_finish(value, response=None):
    """장비 하나에 보낸 '설정온도 +1'이 이번 단계에서 끝남. value = 끝난 뒤 장비 값, response = 끝나기 전에 받은 API 목록의 값."""
    from tools.expr_compare import load_specs
    b, s = copy.deepcopy(BASE), copy.deepcopy(BASE)
    d = next(x for x in s["internal"]["devices"] if not x["errorCode"] and x["status"] != "OFFLINE")
    old = d["setTemp"]
    job = {"id": d["id"], "seq": 999, "sent": 0, "set": {"setTemp": old + 1}}
    for x, end in ((b, {"done": None, "result": "PENDING"}), (s, {"done": 900, "result": "DONE"})):
        x.setdefault("timing", {})["now"] = 1000
        x["timing"]["jobs"] = [{**job, **end}]
        x["internal"]["gateway_online"] = True
    b["internal"]["v2"]["processing"], s["internal"]["v2"]["processing"] = [d["id"]], []
    d["setTemp"] = old + value
    api = None if response is None else {"method": "GET", "path": "/api/devices", "body": None, "status": 200, "response": {
        "items": [{"id": d["id"], "unit": "C", "setTemp": old + response, "currentTemp": d["currentTemp"]}]}}
    specs = load_specs()
    cards, bad = rule_expr.load({k: specs[k] for k in ("공통", "R-CONTROL-001-4", "R-API-004-5")})
    new, _, errs = rule_expr.evaluate(cards, ad.observe_step({**_step(s, "api" if api else "wait", api), "before": b}), ad.VIEWS, ALL)
    assert not bad and not errs
    return {v[0] for v in new}


def test_late_finish_must_match_request():
    assert "R-CONTROL-001-4" not in _late_finish(1)   # 요청값대로 끝남
    assert "R-CONTROL-001-4" in _late_finish(0)       # 성공이라는데 값이 그대로


def test_api_answer_before_finish_is_ok():
    assert "R-API-004-5" not in _late_finish(1, response=0)   # 답한 뒤에 끝남(12-22 오경보)
    assert "R-API-004-5" not in _late_finish(1, response=1)
    assert "R-API-004-5" in _late_finish(1, response=5)       # 앞 값도 뒤 값도 아님


def test_deleted_group_schedule_is_not_new_group():
    """v3 판은 지운 그룹의 예약을 'X:이름'으로 적음. 같은 이름의 새 그룹으로 읽으면 잘못된 신고가 남(12-23 AI 켠 실행이 드러냄)."""
    s = copy.deepcopy(BASE)
    name = _v(s)["groups"][0]["name"]
    _v(s)["schedules"][0]["target"] = "X:" + name
    o = ad.observe_step(_step(s))
    assert o["예약"][0]["target"].startswith("X:") and o["예약"][0]["target"][2:] not in [g["name"] for g in o["그룹"]]
    assert _v(s)["schedules"][0]["target"] == "X:" + name   # 기록은 그대로


@pytest.mark.parametrize("word, n", [("관리자", 0), ("보기 전용", 21), ("서울", 8), ("ADMIN", 0), ("", 0)])
def test_final_consonant(word, n):
    assert rule_expr.FUNCS["받침"](word) == n
