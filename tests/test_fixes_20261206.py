"""2026-12-06 GitHub 리허설(결함 없는 판 3번)에서 나온 잘못된 신고 7건 중 판정 쪽 원인 2가지를 고친 것의 시험."""
from hunter import oracle, oracle_v2


def _d(i, status="STOP"):
    return {"id": i, "status": status, "mode": "COOL", "setTemp": 24, "fanSpeed": "LOW", "locked": False, "errorCode": None}


def _sch(no, minute, target):
    return {"no": no, "name": "점심", "enabled": True, "days": [1], "minute": minute, "target": target, "set": {"status": "OPERATION"}}


def _schedule_step(toasts):
    v2 = {"clock": {"day": 1, "minute": 480}, "schedules": [_sch(1, 485, "ALL"), _sch(2, 510, "D:5,7")], "groups": [],
          "rebooting": [], "processing": [], "no_response": [], "history_tail": [], "history_len": 0}
    b = {"internal": {"devices": [_d(i) for i in range(1, 17)], "gateway_online": True, "v2": v2}}
    a = {"internal": {"devices": [_d(i, "OPERATION") for i in range(1, 17)], "gateway_online": True, "v2": dict(v2)}}
    step = {"ok": True, "action": {"name": "clock_advance", "args": {"minutes": 30}}, "before": b, "state": a,
            "toasts": [{"type": "toast", "text": t} for t in toasts]}
    out = []
    oracle_v2._schedule_effect(step, b, a, "clock_advance", {"minutes": 30}, out, None)
    return [x for x in out if x[0] == "R-SCH-009-1"]


def test_같은_이름_예약_둘의_안내를_서로_바꿔_짝짓지_않음():
    # 전체 장비 '점심'(16대)과 장비 2대 '점심'이 한 번에 돎 → 안내 둘 다 맞음
    assert _schedule_step(["예약 '점심' 실행: 16대 적용", "예약 '점심' 실행: 2대 적용"]) == []
    # 하나가 틀린 숫자면 그것만 신고
    bad = _schedule_step(["예약 '점심' 실행: 16대 적용", "예약 '점심' 실행: 3대 적용"])
    assert len(bad) == 1 and "3대 적용" in bad[0][4]


def _qp_step(sel_b, sel_a, busy=(), toasts=()):
    return {"ok": True, "action": {"name": "v2:quick_power"}, "toasts": [{"text": t} for t in toasts],
            "before": {"internal": {"selected": sel_b, "devices": [_d(1)], "v2": {"processing": [], "rebooting": list(busy)}}},
            "state": {"internal": {"selected": sel_a, "devices": [_d(1)]}}}


def test_바로_켜기는_선택이_같아도_적용을_거쳐_누른_값을_지움():
    ctx = oracle.Ctx()
    ctx.pressed = {"locked"}
    oracle.update_pressed(_qp_step([16, 1, 2], [16, 1, 2], busy=[15]), ctx)
    assert ctx.pressed == set()
    # 고른 장비가 모두 재부팅 중이면 적용 전에 멈춰 편집이 남음
    ctx.pressed = {"locked"}
    oracle.update_pressed(_qp_step([15], [15], busy=[15]), ctx)
    assert ctx.pressed == {"locked"}
    # 그룹이 비어 있으면 아무것도 안 함
    oracle.update_pressed(_qp_step([1], [1], toasts=["그룹에 장비가 없습니다."]), ctx)
    assert ctx.pressed == {"locked"}


def test_재부팅_중_장비뿐이면_바로_켜기를_다시_눌러도_화면과_안내가_맞음():
    """GitHub 리허설 결함 없는 판(씨앗 2)이 찾은 페이지 문제: 다른 장비가 이미 다 켜져 있고 한 대가 재부팅 중일 때 바로 켜기를
    다시 누르면 그 장비 카드가 '운전'으로 남고 '1대 … 적용되었습니다'가 떴음(내부는 정지). 재부팅(2초) 안에 눌러야 남."""
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    from hunter import engine
    target = Path(__file__).resolve().parents[1] / "target/v2_base/virtual-controller.html"
    with sync_playwright() as p:
        b = p.chromium.launch()
        v = engine.open_vccs(b, target)
        pg = v.page if hasattr(v, "page") else v._p()
        pg.evaluate("() => { window.__t = []; const o = window.showToast; window.showToast = (m, w) => { window.__t.push(m); return o(m, w); }; }")
        pg.evaluate("() => { v2Reboot(8); v2QuickPower('ALL', true); }")
        pg.wait_for_timeout(1500)
        pg.evaluate("() => v2QuickPower('ALL', true)")
        pg.wait_for_timeout(150)
        r = pg.evaluate("() => ({st: devices.find(d => d.id === 8).status, cls: document.getElementById('device-card-8').className, t: window.__t.slice(-1)[0]})")
        b.close()
    assert r["st"] == "STOP" and "state-stop" in r["cls"], r
    assert "적용할 장비가 없습니다" in r["t"] and "재부팅 중이라 뺀 장비" in r["t"] and "적용되었습니다" not in r["t"], r
