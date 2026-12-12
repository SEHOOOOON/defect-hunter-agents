"""2026-12-10 리허설 다시 확인(결함 없는 판) 분석에서 고친 것의 시험.

- 판정: 그 단계 안에서 재부팅이 끝난 장비는 '그대로' 검사에서 뺌, '처리 끝나기 전 적용' 뒤 편집 기억을 지움(고른 장비가 모두 바쁘면 남김),
  없는 장비 API 요청이 거부돼도 판정 코드가 멈추지 않음
- AI 입력(변화 요약): 누르지 않은 값과 송풍·제습 장비의 온도를 '요청'으로 세지 않음
- 화면: 숫자로 끝나는 이름의 조사, 뺀 장비를 잠김 차단 수에 또 세지 않음, 아무것도 적용 안 됐으면 '일부만 적용'을 붙이지 않음
"""
import copy
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from hunter import anomaly, engine, oracle, oracle_v2

TARGET = Path(__file__).resolve().parents[1] / "target/v2_base/virtual-controller.html"
A = lambda n, **kw: {"name": n, "args": kw}


@pytest.fixture(scope="module")
def page():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _play(browser, steps, waits=None):
    """절차를 새 창에서 눌러 단계 기록과 판정 위반·판정 코드 오류를 돌려줌. waits: {단계 번호: 그 단계 뒤 쉴 초}."""
    rules, holds = oracle.load_rules(), oracle.load_holds()
    v = engine.open_vccs(browser, TARGET)
    ctx = engine.new_ctx(TARGET)
    recs, viol, errs = [], [], []
    try:
        for k, s in enumerate(steps):
            st = v.run(s, f"E-T-{k:03d}")
            assert st["ok"], (k, s, st.get("error"))
            viol += [(k, x["rule_id"], x.get("device"), x.get("field")) for x in engine.evaluate(rules, st, ctx, holds)[0]]
            errs += list(ctx.errors)
            ctx.errors.clear()
            recs.append(st)
            if waits and k in waits:
                time.sleep(waits[k])
    finally:
        v.close()
    return recs, viol, errs


def toasts(rec):
    return " / ".join(t["text"] for t in rec.get("toasts") or [])


# ---------- 판정 ----------

def test_처리_끝나기_전_적용_뒤_편집_기억을_지움(page):
    """리허설 신고 C-A-clean-1-001: 재부팅으로 빠졌던 장비를 나중에 '요청한 난방이 안 됨'으로 봤음(화면은 편집을 이미 지웠음)."""
    steps = [A("toggle_multi"), A("select_card", dev_id=5), A("select_card", dev_id=6), A("set_mode", mode="HEAT"), A("apply_nowait"),
             A("reboot", dev_id=5), A("set_fan", fan="HIGH"), A("apply_nowait"), A("hist_filter", type_="제어", device=""), A("apply")]
    recs, viol, errs = _play(page, steps)
    assert "변경된 설정 항목이 없습니다" in toasts(recs[-1])   # 화면은 편집이 없다고 봄
    assert not viol and not errs, (viol, errs)


def test_고른_장비가_모두_바쁘면_편집_기억이_남음(page):
    """모두 재부팅 중이면 화면이 적용 전에 멈춰 편집(강풍)이 남고, 재부팅이 끝난 뒤 '적용'이 강풍을 보냄 → '요청 안 한 값이 바뀜'이 아님.
    (처리 중은 길이가 들쭉날쭉해 2초 걸리는 재부팅으로 '모두 바쁨'을 만듦)"""
    steps = [A("select_card", dev_id=5), A("set_fan", fan="HIGH"), A("reboot", dev_id=5), A("apply"),
             A("wait", ms=2600), A("apply")]
    recs, viol, errs = _play(page, steps)
    assert "적용할 수 없습니다" in toasts(recs[3]), toasts(recs[3])
    d5 = {d["id"]: d for d in recs[-1]["state"]["internal"]["devices"]}[5]
    assert d5["fanSpeed"] == "HIGH", d5
    assert not viol and not errs, (viol, errs)


def test_없는_장비_API_요청이_거부돼도_판정이_멈추지_않음(page):
    recs, viol, errs = _play(page, [A("api", method="PATCH", path="/api/devices/99", body={"status": "OPERATION"})])
    assert recs[0]["api"]["status"] == 404
    assert not viol and not errs, (viol, errs)


def _quick_power_rec(page):
    """그룹(장비 10번) 바로 켜기 단계 기록. 장비 1번은 그룹 밖."""
    recs, viol, errs = _play(page, [A("group_create", name="회의실", dev_ids=[10]), A("quick_power", key="G:회의실", on=True)])
    assert not viol and not errs, (viol, errs)
    return recs[-1]


def _v2_of(state):
    return state["internal"].setdefault("v2", {})


def test_단계_안에서_재부팅이_끝난_그룹_밖_장비는_그대로_검사에서_뺌(page):
    """리허설 신고 C-K-clean-1-001: GitHub가 느려 재부팅이 그룹 켜기 단계 안에서 끝나 장비 1번이 재부팅 전 '운전'으로 돌아옴."""
    rec = copy.deepcopy(_quick_power_rec(page))
    d1 = {d["id"]: d for d in rec["state"]["internal"]["devices"]}[1]
    d1["status"] = "OPERATION"                               # 재부팅 끝: 재부팅 전 상태로 돌아옴
    _v2_of(rec["before"])["rebooting"] = [1]
    _v2_of(rec["state"])["rebooting"] = []
    out = oracle_v2.action_checks(rec, engine.new_ctx(TARGET))
    assert not [x for x in out if x[0] == "R-GRP-005-4"], out
    # 대조: 재부팅이 끝나지 않았는데 값이 바뀌면 그대로 잡음
    _v2_of(rec["state"])["rebooting"] = [1]
    out = oracle_v2.action_checks(rec, engine.new_ctx(TARGET))
    assert [x for x in out if x[0] == "R-GRP-005-4" and x[1] == 1], out


# ---------- AI 입력(변화 요약) ----------

def test_변화_요약은_누르지_않은_값과_송풍_온도를_요청으로_세지_않음(page):
    """리허설 기준 밖 의심 X-A-clean-1-001: 송풍 장비(14번)와 냉방 장비(6번)에 온도 +만 했는데 '일부 반영 안 됨'으로 요약했음."""
    steps = [A("select_card", dev_id=14), A("set_mode", mode="FAN"), A("apply"), A("select_card", dev_id=14), A("toggle_multi"),
             A("select_card", dev_id=6), A("temp_up"), A("apply")]
    recs, viol, errs = _play(page, steps)
    assert not viol and not errs, (viol, errs)
    sig = anomaly.change_sig(recs[-1])
    assert "대상 일부 모두 반영" in sig and not any("반영 안 됨" in x or "일부 반영" in x for x in sig), sig


# ---------- 화면 ----------

@pytest.mark.parametrize("name,josa", [("층1", "을"), ("층2", "를"), ("HALL", "을"), ("로비", "를"), ("회의실", "을")])
def test_그룹_이름_조사(page, name, josa):
    recs, _, _ = _play(page, [A("group_create", name=name, dev_ids=[2])])
    assert f"그룹 '{name}'{josa} 만들었습니다" in toasts(recs[0]), toasts(recs[0])


def test_재부팅_중이라_뺀_잠긴_장비를_잠김_차단_수에_또_세지_않음(page):
    """리허설 의심 F-A-clean-1-003: 고른 14대인데 '보냄 1 + 재부팅 중이라 뺀 1 + LOCK 13'으로 합이 15였음."""
    steps = [A("select_card", dev_id=13), A("set_lock", on=True), A("apply"), A("select_card", dev_id=11), A("set_lock", on=True), A("apply"),
             A("toggle_multi"), A("select_card", dev_id=12), A("select_card", dev_id=13), A("reboot", dev_id=13), A("set_mode", mode="DRY"),
             A("apply")]
    recs, viol, errs = _play(page, steps)
    t = toasts(recs[-1])
    sel = recs[-1]["before"]["internal"]["selected"] if recs[-1].get("before") else recs[-2]["state"]["internal"]["selected"]
    assert sorted(sel) == [11, 12, 13], sel
    assert "재부팅 중이라 뺀 장비: IDU-12" in t and "LOCK 상태 1대는 제어가 차단됨" in t and "LOCK 상태 2대" not in t, t
    assert not viol and not errs, (viol, errs)


def test_뺀_장비만_잠겨_있으면_잠김_안내가_없음(page):
    steps = [A("select_card", dev_id=13), A("set_lock", on=True), A("apply"), A("select_card", dev_id=12), A("toggle_multi"),
             A("select_card", dev_id=13), A("reboot", dev_id=13), A("set_mode", mode="DRY"), A("apply")]
    recs, viol, errs = _play(page, steps)
    t = toasts(recs[-1])
    assert "재부팅 중이라 뺀 장비: IDU-12" in t and "LOCK" not in t and "일부만" not in t, t
    assert not viol and not errs, (viol, errs)


def test_실패_안내의_일부만_적용은_실제로_적용된_장비가_있을_때만(page):
    """잠긴 4번 + 응답 없는 3번: 적용 0대 → '일부만' 없음. 잠긴 4번 + 응답 없는 3번 + 정상 5번: 적용 1대 → '일부만' 있음."""
    def last_toast(extra):
        steps = [A("select_card", dev_id=4), A("set_lock", on=True), A("apply"), A("set_fail", dev_id=3, on=True), A("toggle_multi"),
                 A("select_card", dev_id=3)] + extra + [A("set_power", on=True), A("apply_nowait"), A("wait", ms=2500)]
        recs, viol, errs = _play(page, steps)
        assert not viol and not errs, (viol, errs)
        return toasts(recs[-1])
    t0 = last_toast([])
    assert "응답하지 않아" in t0 and "LOCK 상태 1대는 제어가 차단됨" in t0 and "일부만" not in t0, t0
    t1 = last_toast([A("select_card", dev_id=5)])
    assert "응답하지 않아" in t1 and "일부만 적용되었습니다" in t1, t1


# ---------- 2026-12-10 사용자 결정(D-136) ----------

@pytest.mark.parametrize("body,ok", [({"name": "회의실", "deviceIds": [99]}, True),     # 이름 중복 + 없는 장비: 409·400 둘 다 맞음(화면은 409)
                                     ({"name": "로비", "deviceIds": [99]}, True)])      # 이름 새것 + 없는 장비: 400만 맞음(화면도 400)
def test_오류가_여럿_맞으면_어느_것으로_답해도_맞음(page, body, ok):
    recs, viol, errs = _play(page, [A("group_create", name="회의실", dev_ids=[10]), A("api", method="POST", path="/api/groups", body=body)])
    assert recs[-1]["api"]["status"] == (409 if body["name"] == "회의실" else 400)
    assert not viol and not errs, (viol, errs)


def test_이름_중복만이면_409만_맞음():
    """판정이 너무 느슨해지지 않았는지: 장비 번호가 맞고 이름만 중복인데 400으로 답하면 잡음."""
    st = {"internal": {"devices": [{"id": 10}, {"id": 11}], "v2": {"groups": [{"name": "회의실", "ids": [10]}]}, "role": "ADMIN"}}
    for status, code, bad in ((400, "BAD_REQUEST", True), (409, "DUPLICATE", False)):
        out = oracle_v2._api_more("POST", "/api/groups", {"name": "회의실", "deviceIds": [11]}, "ADMIN", status,
                                  {"error": {"code": code, "message": "x"}}, st, st, {})
        assert bool([x for x in out if x[2] == "api.status"]) is bad, (status, out)
    out = oracle_v2._api_more("POST", "/api/groups", {"name": "로비", "deviceIds": [99]}, "ADMIN", 409,
                              {"error": {"code": "DUPLICATE", "message": "x"}}, st, st, {})
    assert [x for x in out if x[2] == "api.status"], out   # 이름이 새것이면 409 DUPLICATE는 틀림


def test_이름_중복과_다른_그룹_장비가_겹치면_둘_다_맞고_보기_전용은_403만():
    """2026-12-12 올릴 변경 검토: D-136(오류가 여럿 맞으면 어느 것이든 맞음)을 한 경우만 받던 것을 넓힘."""
    st = {"internal": {"devices": [{"id": 10}, {"id": 11}], "v2": {"groups": [{"name": "회의실", "ids": [10]}, {"name": "로비", "ids": [11]}]},
                       "role": "ADMIN"}}
    def bad(role, status, code):
        out = oracle_v2._api_more("POST", "/api/groups", {"name": "회의실", "deviceIds": [11]}, role, status,
                                  {"error": {"code": code, "message": "x"}}, st, st, {})
        return bool([x for x in out if x[2] == "api.status"])
    assert not bad("ADMIN", 409, "DUPLICATE") and not bad("ADMIN", 409, "IN_OTHER_GROUP")
    assert bad("ADMIN", 400, "BAD_REQUEST") and bad("ADMIN", 201, None)
    assert not bad("VIEWER", 403, "FORBIDDEN") and bad("VIEWER", 409, "DUPLICATE")


# ---------- 2026-12-12 사용자 결정(D-137): 사용량 줄이기 ----------

def test_규칙_밖_탐색관만_기본값_나머지_탐색_역할은_medium():
    from hunter import claude_runner as cr
    for role in ("탐색 설계관", "의미 판정관", "의미 판정관(기준 밖 검토)"):
        a = cr.build_args("지침", {"type": "object"}, "claude-opus-5-5", 2, cr.EFFORT_BY_ROLE.get(role))
        assert a[a.index("--effort") + 1] == "medium" and "--bare" not in a and a[a.index("--tools") + 1] == "", role
    assert "--effort" not in cr.build_args("지침", {"type": "object"}, "claude-opus-5-5", 2, cr.EFFORT_BY_ROLE.get("규칙 밖 탐색관"))

