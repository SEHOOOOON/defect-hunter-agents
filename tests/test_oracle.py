"""엔진 자체 시험 4: 감지기 판정(브라우저 없이, 만든 상태로). 규칙 카드의 기대를 코드가 제대로 옮겼는지 봅니다."""
import copy

from hunter import explore, oracle


def dev(i, **kw):
    d = {"id": i, "name": f"IDU-{i - 1:02d}", "status": "STOP", "currentTemp": 25.0, "setTemp": 24, "mode": "COOL",
         "fanSpeed": "LOW", "locked": False, "errorCode": None}
    d.update(kw)
    return d


def internal(devs=None, pending=None, selected=(1,), multi=False, gateway=True, role="ADMIN", unit="C"):
    devs = devs or [dev(i) for i in range(1, 17)]
    sel = list(selected)
    base = next(d for d in devs if d["id"] == sel[-1]) if sel else {}
    pend = {**{k: base.get(k) for k in ("id", "status", "setTemp", "mode", "fanSpeed", "locked")}, **(pending or {})} if sel else {}
    return {"devices": devs, "pending": pend, "selected": sel, "multi": multi, "gateway_online": gateway, "role": role, "unit": unit}


def step(name, before, after, args=None, toasts=("안내",)):
    return {"id": "E-T-0001", "action": {"name": name, **({"args": args} if args else {})}, "kind": "user", "ok": True,
            "before": {"internal": before}, "state": {"internal": after}, "toasts": [{"text": t} for t in toasts]}


def rules_of(viol):
    return sorted({v[0] for v in viol})


def tc(st, ctx):
    """evaluate()와 같은 순서: 전이 검사 뒤 누른 값 기억 갱신(2026-11-29 분리)."""
    v = oracle.transition_checks(st, ctx)
    oracle.update_pressed(st, ctx)
    return v


def test_잠긴_장비의_풍량이_바뀌면_LOCK_위반():
    devs = [dev(i) for i in range(1, 17)]
    devs[0]["locked"] = True
    b = internal(copy.deepcopy(devs), pending={"fanSpeed": "HIGH"})
    a = internal(copy.deepcopy(devs))
    a["devices"][0]["fanSpeed"] = "HIGH"
    assert "R-LOCK-001-1" in rules_of(oracle.transition_checks(step("apply", b, a), oracle.Ctx()))


def test_누른_값은_권한_바꾸기를_지나도_요청으로_남음():
    """2026-11-29 v2 확인 탐색의 잘못된 신고 2건: 송풍을 누른 뒤 시험 도구로 권한을 바꾸고 적용 → 제품은 송풍을 적용(맞음).
    검사 코드가 준비 동작마다 '누른 값'을 지워 송풍을 '요청 안 한 값'으로 봤음. 장비를 다시 고르면 지우는 것은 그대로."""
    devs = [dev(i) for i in range(1, 17)]
    ctx = oracle.Ctx()
    s0 = internal(copy.deepcopy(devs))
    s1 = internal(copy.deepcopy(devs), pending={"mode": "FAN"})
    tc(step("set_mode", s0, s1, {"mode": "FAN"}), ctx)
    tc(step("setup_role", s1, s1, {"role": "ADMIN"}), ctx)
    a = internal(copy.deepcopy(devs))
    a["devices"][0]["mode"] = "FAN"
    a["pending"] = {**a["pending"], "mode": "FAN"}
    assert tc(step("apply", s1, a), ctx) == []
    # 장비를 다시 고르면 누른 값 기억이 지워짐 → 그 뒤 모드가 바뀌면 '요청 안 한 값'
    ctx2 = oracle.Ctx()
    tc(step("set_mode", s0, s1, {"mode": "FAN"}), ctx2)
    tc(step("select_card", s1, s0, {"dev_id": 1}), ctx2)
    assert "R-MODE-001-1" in rules_of(tc(step("apply", s0, a), ctx2))


def test_요청은_누른_값_중_바뀌는_장비가_있는_값():
    """해석 Q17·Q30(2026-11-29 다듬음): 이미 그 값인 장비뿐이면 누른 값도 요청이 아님. 여러 대 중 하나라도 바뀌면 요청."""
    devs = {d["id"]: d for d in [dev(i) for i in range(1, 17)]}
    devs[3]["locked"] = True
    pend = {"id": 5, "status": "STOP", "mode": "COOL", "setTemp": 24, "fanSpeed": "LOW", "locked": False}
    assert oracle.requested_fields(pend, devs, [5], {"locked"}) == set()  # 풀린 장비에 잠금 해제 → 요청 아님
    assert oracle.requested_fields(pend, devs, [3, 5], {"locked"}) == {"locked"}  # 잠긴 3번이 섞이면 요청
    assert oracle.requested_fields({**pend, "setTemp": 24}, devs, [5], {"setTemp"}) == set()  # +1 뒤 −1
    assert oracle.requested_fields({**pend, "mode": "FAN"}, devs, [5], {"mode"}) == {"mode"}


def test_의미_관찰의_요청은_누르지_않은_값을_넣지_않음():
    """R028 잘못된 신고: 송풍 15번 + 냉방 11번에 전원만 켬 → 15번 모드(누르지 않음)를 '요청했는데 반영 안 됨'으로 넘겼음."""
    devs = [dev(i) for i in range(1, 17)]
    devs[14]["mode"] = "FAN"
    b = internal(copy.deepcopy(devs), pending={"status": "OPERATION"}, selected=(15, 11), multi=True)
    a = internal(copy.deepcopy(devs), selected=(15, 11), multi=True)
    for k in (10, 14):
        a["devices"][k]["status"] = "OPERATION"
    obs = oracle.semantic_observations(step("apply", b, a), {"status"})[0]
    assert obs["partial"] == [] and obs["none_applied"] == [] and obs["requested"] == {"15": ["status"], "11": ["status"]}


def test_잠긴_장비의_잠금_해제는_허용():
    devs = [dev(i) for i in range(1, 17)]
    devs[0]["locked"] = True
    b = internal(copy.deepcopy(devs), pending={"locked": False, "fanSpeed": "HIGH"})
    a = internal(copy.deepcopy(devs))
    a["devices"][0]["locked"] = False  # 풍량은 차단, 잠금 해제만 반영(Q9)
    a["pending"] = {**a["pending"], "locked": False}
    assert oracle.transition_checks(step("apply", b, a), oracle.Ctx()) == []


def test_VIEWER_적용은_값이_그대로여야():
    b = internal(pending={"status": "OPERATION"}, role="VIEWER")
    a = internal(role="VIEWER")
    a["devices"][0]["status"] = "OPERATION"
    a["pending"]["status"] = "OPERATION"
    assert "R-AUTH-001-1" in rules_of(oracle.transition_checks(step("apply", b, a), oracle.Ctx()))


def test_선택하지_않은_장비가_바뀌면_BATCH_002_1():
    b = internal(pending={"mode": "HEAT"})
    a = internal()
    a["devices"][0]["mode"] = "HEAT"
    a["devices"][5]["mode"] = "HEAT"
    a["pending"]["mode"] = "HEAT"
    v = oracle.transition_checks(step("apply", b, a), oracle.Ctx())
    assert [x for x in v if x[0] == "R-BATCH-002-1" and x[1] == 6]


def test_화씨_더하기_1은_정수_섭씨로_한_칸():
    b = internal(unit="F")  # 24°C = 75.2°F → 화면 75°F
    a = internal(unit="F", pending={"setTemp": 25})  # 76°F → 24.4°C → 같은 24라 한 칸 더
    assert oracle.transition_checks(step("temp_up", b, a), oracle.Ctx()) == []
    wrong = internal(unit="F", pending={"setTemp": (76 - 32) * 5 / 9})  # 소수 °C(D-180으로 버그)
    assert "R-TEMP-002-4" in rules_of(oracle.transition_checks(step("temp_up", b, wrong), oracle.Ctx()))


def test_적용_전_편집만으로_장비가_바뀌면_CONTROL_001_1():
    b = internal()
    a = internal(pending={"mode": "HEAT"})
    a["devices"][0]["mode"] = "HEAT"
    assert "R-CONTROL-001-1" in rules_of(oracle.transition_checks(step("set_mode", b, a, {"mode": "HEAT"}), oracle.Ctx()))


def test_보류_목록에_걸리는지():
    holds = [{"id": "H-01", "rule_id": "R-GEN-001", "field": "text", "actual": "Lock"}]
    assert oracle.held_by({"rule_id": "R-GEN-001", "field": "text", "actual": "Lock"}, holds) == "H-01"
    assert oracle.held_by({"rule_id": "R-GEN-001", "field": "text", "actual": "Apply"}, holds) is None


def test_차터_검사가_목록_밖_동작을_버림():
    keep, dropped = explore.validate_charter({"steps": [
        {"name": "select_card", "args": {"dev_id": 3}}, {"name": "open_drawer"},
        {"name": "set_mode", "args": {"mode": "TURBO"}}, {"name": "select_card", "args": {"dev_id": True}},
        {"name": "apply"}]})
    assert [s["name"] for s in keep] == ["select_card", "apply"] and len(dropped) == 3


def test_평가_대상_규칙은_모두_구현되었거나_의미_규칙():
    rules = oracle.load_rules()
    evaluable = [r["id"] for r in rules if r["template"] != "exclusion"]
    assert len(evaluable) == 56
    missing = [r for r in evaluable if r not in oracle.IMPLEMENTED and r not in oracle.SEMANTIC]
    assert missing == []


def test_선택_목록에_없는_장비_번호가_있으면_위반이고_검사가_멈추지_않음():
    """2026-11-29 본 평가: 선택 목록에 정수 0(장비가 아닌 번호)이 들어간 판에서 적용 검사가 멈췄음."""
    devs = [dev(i) for i in range(1, 17)]
    b = internal(copy.deepcopy(devs), pending={"fanSpeed": "HIGH"}, selected=(0, 1), multi=True)
    b["pending"]["id"] = 1
    a = internal(copy.deepcopy(devs), selected=(0, 1), multi=True)
    a["devices"][0]["fanSpeed"] = "HIGH"
    st = step("apply", b, a)
    st["state"]["screen"] = {"cards": {str(i): "" for i in range(1, 17)}, "card_cls": {str(i): "" for i in range(1, 17)},
                             "panel": {"active": True, "temp_up_disabled": False, "temp_down_disabled": False, "info": "", "limit": "", "mode": [], "fan": [], "lock": [], "power": []}, "panel_temp": "24.0°C",
                             "area_text": "", "overview": {}, "panel_unit": "IDU-00"}
    ctx = oracle.Ctx()
    viol, _, obs = oracle.evaluate(oracle.load_rules(), st, ctx)
    assert "R-SELECT-001-1" in {v["rule_id"] for v in viol}  # 장비가 아닌 번호 = 위반
    assert obs and obs[0]["targets"] == [1]  # 안내 관찰은 장비만


def test_여러_대_중_하나를_빼면_패널은_남은_장비_중_마지막으로_고른_것_Q21():
    """사용자 결정 2026-11-29(D-62 ③): 2·5·3번 순서로 고르고 3번을 빼면 패널 기준은 5번. 2번이면 위반, 5번이면 통과."""
    devs = [dev(i) for i in range(1, 17)]
    b = internal(copy.deepcopy(devs), selected=(2, 5, 3), multi=True)
    good = internal(copy.deepcopy(devs), selected=(2, 5), multi=True)
    assert good["pending"]["id"] == 5
    assert "R-SELECT-001-1" not in rules_of(oracle.transition_checks(step("select_card", b, good, {"dev_id": 3}), oracle.Ctx()))
    bad = copy.deepcopy(good)
    bad["pending"]["id"] = 2
    v = oracle.transition_checks(step("select_card", b, bad, {"dev_id": 3}), oracle.Ctx())
    assert any(x[0] == "R-SELECT-001-1" and x[2] == "pending" for x in v)
    # 고르는 동작(빼기가 아님)에는 이 검사를 하지 않음
    b2 = internal(copy.deepcopy(devs), selected=(2, 5), multi=True)
    a2 = internal(copy.deepcopy(devs), selected=(2, 5, 3), multi=True)
    a2["pending"]["id"] = 2
    assert not any(x[0] == "R-SELECT-001-1" for x in oracle.transition_checks(step("select_card", b2, a2, {"dev_id": 3}), oracle.Ctx()))


def test_전이_검사가_멈춰도_누른_값_기억은_갱신됨():
    """2026-11-29 검수: 누른 값 기억 갱신이 검사 보호막 안에 있어, 검사가 멈추면 기억이 안 바뀌었음."""
    devs = [dev(i) for i in range(1, 17)]
    s0 = internal(copy.deepcopy(devs))
    s1 = internal(copy.deepcopy(devs), pending={"mode": "FAN"})
    st = step("set_mode", s0, s1, {"mode": "FAN"})
    st["before"]["internal"]["devices"] = [None]  # 앞 상태의 장비 목록이 이상해 전이 검사가 멈추는 경우
    st["state"] = {"internal": s1, "screen": None}  # 화면 정보도 없어 상태 검사가 멈추는 경우
    ctx = oracle.Ctx()
    oracle.evaluate(oracle.load_rules(), st, ctx)
    assert any(e.startswith("전이") for e in ctx.errors)  # 전이 검사가 실제로 멈췄고
    assert ctx.pressed == {"mode"}  # 그래도 기억은 갱신됨


def test_API_장비_수는_그_사이_끝난_명령만큼만_달라도_됨():
    """12-23: 켜기를 보내고 곧바로 GET /api/status를 부르면 응답(운전 0)과 0.2초 뒤 화면(운전 1)이 달라 잘못 신고했음."""
    from hunter import oracle_v2
    off, on = [{"internal": {"devices": [dev(1, status=x), dev(2)], "v2": {}}} for x in ("STOP", "OPERATION")]
    said = lambda run, b, a: oracle_v2._api_more("GET", "/api/status", None, "ADMIN", 200, {"counts": {"run": run, "stop": 2 - run, "off": 0, "err": 0}}, b, a, {})  # noqa: E731
    assert said(0, off, on) == [] and said(1, off, on) == []          # 그 사이 한 대가 켜짐: 앞 수도 뒤 수도 맞음
    assert said(0, on, on)[0][0] == "R-API-004-2"                      # 바뀐 것이 없는데 다르면 여전히 위반
    assert said(2, off, on) and said(2, off, off)                      # 한 대만 바뀌었는데 두 대가 켜졌다고 하면 위반
    bad = {"internal": {"devices": [dev(1, status="OPERATION"), dev(2, status="ERROR", errorCode="CH05")], "v2": {}}}
    was = {"internal": {"devices": [dev(1), dev(2, status="ERROR", errorCode="CH05")], "v2": {}}}
    assert said(1, was, bad)                                           # 다른 장비가 막 켜졌다고 오류를 정지로 센 것까지 봐주지는 않음
