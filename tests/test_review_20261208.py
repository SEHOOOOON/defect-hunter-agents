"""2026-12-08 GitHub 리허설 결함 없는 판 'AI 호출' 15건 분석에서 고친 것의 시험(D-133).

- 화면: 처리 중 실패 안내를 이유별로 나눔, '응답 없음' 표시는 정말 답하지 않은 장비만, 선택 수를 고를 때마다 바로 맞춤
- 판정: 사용자가 지은 그룹 이름의 영어는 영어 문구로 보지 않음, 실패 안내 숫자·이름 검사가 새 문구를 읽음
- AI 입력: 그 단계 앞 조건에 장비의 잠김·오류·재부팅 중을 넣음
- 다시 해 보기: 마지막 동작 앞 조건이 원래와 다르면 '전제 안 맞음'(종료 코드 4)
"""
from pathlib import Path

from hunter import repro, screen_map

TARGET = Path(__file__).resolve().parents[1] / "target/v2_base/virtual-controller.html"


def _internal(**kw):
    base = {"role": "ADMIN", "gateway_online": True, "multi": False, "unit": "C", "selected": 4,
            "devices": [{"id": 16, "errorCode": "CH21"}, {"id": 4, "locked": True}],
            "v2": {"rebooting": [4], "no_response": [], "processing": []}}
    base.update(kw)
    return base


def test_AI에게_주는_조건에_장비의_오류_잠김_재부팅이_들어감():
    rec = {"action": {"name": "local_power", "args": {"dev_id": 16, "on": True}}, "before": {"internal": _internal()}}
    c = screen_map._cond(rec)
    assert "16번 오류 CH21" in c and "4번 잠김·재부팅 중" in c, c


def test_조건에_특별한_장비가_없으면_장비_상태를_붙이지_않음():
    rec = {"action": {"name": "select_card", "args": {"dev_id": 2}},
           "before": {"internal": _internal(devices=[], v2={"rebooting": [], "no_response": []})}}
    assert "장비 상태" not in screen_map._cond(rec)


def test_전제_비교값과_종료_코드_4는_전제_안_맞음():
    f = screen_map.pre_facts(_internal())
    assert f == {"통신": True, "권한": "ADMIN", "재부팅 중": [4], "처리 중": [], "잠김": [4], "오류": [16]}
    assert repro.classify(repro.PRE_RC, "") == "pre"
    assert repro.classify(0, "") is False and repro.classify(3, "") is None


def test_화면_의심_재현_스크립트에_전제가_들어감(tmp_path):
    item = {"symptom": "no_change", "element": "카드15", "expectation": "재부팅 중 표시", "reason": "시험"}
    s = tmp_path / "repro.py"
    repro.write_screen_script(s, item, [{"name": "reboot", "args": {"dev_id": 15}}], TARGET, {"재부팅 중": [15]})
    body = s.read_text(encoding="utf-8")
    compile(body, str(s), "exec")
    assert "PRE = {'재부팅 중': [15]}" in body and f"returncode={repro.PRE_RC}" in body


def test_처리_중_실패_안내가_이유별로_나뉘고_선택_수가_바로_바뀜():
    """리허설에서 규칙 밖 탐색관이 찾은 화면 문제 3가지를 실제로 눌러 확인하고, 판정 코드도 위반 0인지 봄."""
    import time
    from playwright.sync_api import sync_playwright
    from hunter import engine, oracle
    rules, holds = oracle.load_rules(), oracle.load_holds()
    A = lambda n, **kw: {"name": n, "args": kw}
    with sync_playwright() as p:
        b = p.chromium.launch()
        v = engine.open_vccs(b, TARGET)
        ctx = engine.new_ctx(TARGET)
        out = {}
        steps = [A("group_create", name="B동", dev_ids=[5, 6]),
                 A("set_fail", dev_id=3, on=True), A("select_card", dev_id=3), A("toggle_multi"), A("select_card", dev_id=4),
                 A("select_card", dev_id=6), A("select_card", dev_id=7), A("select_card", dev_id=7),
                 A("set_power", on=True), A("apply_nowait"), A("reboot", dev_id=4)]
        viol = []
        for k, s in enumerate(steps):
            st = v.run(s, f"E-T-{k:03d}")
            assert st["ok"], (s, st.get("error"))
            viol += engine.evaluate(rules, st, ctx, holds)[0]
            out[k] = st
        time.sleep(2.5)
        st = v.run(A("refresh"), "E-T-999")
        viol += engine.evaluate(rules, st, ctx, holds)[0]
        b.close()
    sel = lambda k: out[k]["state"]["screen"]["v2"]["selinfo"]
    assert sel(6) == "선택 4대" and sel(7) == "선택 3대", (sel(6), sel(7))   # 고르고 뺄 때마다 바로
    toasts = [t["text"] for t in out[10]["toasts"]]
    assert any("3대 중 2대가 적용되지 않았습니다(응답 없음: IDU-02 · 재부팅 중: IDU-03)" in t for t in toasts), toasts
    badges = st["state"]["screen"]["v2"]["badges"]
    bd = lambda i: badges.get(str(i), badges.get(i)) or []
    assert "응답 없음" in bd(3) and "응답 없음" not in bd(4), badges
    assert not viol, [(x["rule_id"], x.get("device"), x.get("actual")) for x in viol]
