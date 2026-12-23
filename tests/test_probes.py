"""어려운 엣지케이스 생성기(D-51) 시험: 조건 3개 조합, 비교 틀, AI 위험 가설 펼치기, 무작위 길게 누르기."""
import random
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

from hunter import loop, oracle, probes
from hunter.explore import Explorer, validate_charter

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "target/clean_v2/virtual-controller.html"


def test_조건_3개_조합은_20가지_곱하기_요청_6종():
    chs = probes.three_way(0)
    assert len(chs) == 120
    assert all(len(c["cells"]) == 3 for c in chs)
    assert all(not validate_charter(c)[1] for c in chs)


def test_비교_틀은_모든_틀을_목록_안_동작으로_만듦():
    rels = probes.battery(0)
    assert {r["probe"] for r in rels} == set(probes.TEMPLATES)
    for r in rels:
        assert not validate_charter({"steps": r["seq_a"]})[1] and not validate_charter({"steps": r["seq_b"]})[1]
        assert r["expect"] == "same" and r["compare"]
    assert probes.battery(0) == probes.battery(0)  # 씨앗이 같으면 같음(다시 돌릴 수 있게)


def test_AI_위험_가설을_코드가_펼침():
    chs, rels = probes.expand_family({"family_id": "F1", "hypothesis": "네 조건이 겹치면 위험", "template": "조합",
                                      "params": {"conditions": ["잠금", "오류", "복수", "화씨", "끊김"]}, "count": 20},
                                     random.Random(1), "FA2-F1")
    assert len(chs) == 12 and not rels  # count는 12까지
    assert all(len(c["cells"]) == 4 for c in chs)  # 조건은 4개까지
    chs, rels = probes.expand_family({"family_id": "F2", "hypothesis": "많은 장비", "template": "하나씩_한번에",
                                      "params": {"n_devices": 9}, "count": 2}, random.Random(1), "FA2-F2")
    assert not chs and len(rels) == 2 and "9대" in rels[0]["hypothesis"]
    assert probes.expand_family({"template": "없는틀", "count": 3}, random.Random(1), "X") == ([], [])


def test_AI가_조건을_안_정하면_코드가_겹친_조건부터_돌려_펼침():
    """AI는 방향, 코드는 양(2026-11-29): 조건을 비운 위험 가설은 화씨+잠금 등 겹친 조건으로 펼침. AI가 정한 조건은 그대로."""
    _, rels = probes.expand_family({"hypothesis": "여러 대", "template": "하나씩_한번에", "params": {}, "count": 7},
                                   random.Random(2), "FA2-F9")
    for cond, r in zip(probes.COND_LAYER, rels):
        assert f"({cond})" in r["hypothesis"]
        assert not validate_charter({"steps": r["seq_a"]})[1] and not validate_charter({"steps": r["seq_b"]})[1]
    lock_err = rels[2]["seq_a"]  # 잠금+오류: 잠금 적용 뒤에 오류(오류가 먼저면 잠금 적용이 막힘)
    names = [s["name"] for s in lock_err]
    assert names.index("set_lock") < names.index("setup_error")
    _, rels = probes.expand_family({"hypothesis": "잠금만", "template": "하나씩_한번에", "params": {"condition": "잠금"}, "count": 3},
                                   random.Random(2), "FA2-F8")
    assert all("(잠금)" in r["hypothesis"] for r in rels)
    _, rels = probes.expand_family({"hypothesis": "순서", "template": "선택_순서", "params": {}, "count": 2}, random.Random(2), "FA2-F7")
    assert rels[1]["seq_a"][0] == {"name": "switch_unit", "args": {"unit": "F"}} == rels[1]["seq_b"][0]
    assert rels[0]["seq_a"][0]["name"] != "switch_unit"


def test_무작위_걷기는_복수_선택_중_오류_넣기를_고르지_않음():
    rnd = random.Random(3)
    seen = __import__("collections").Counter()
    st = {"internal": {"multi": True, "gateway_online": True, "unit": "C", "role": "ADMIN", "devices": [], "selected": [], "pending": {}}}
    for _ in range(200):
        s = probes.walk_step(st, rnd, seen, probes.state_sig)
        assert s["name"] not in ("setup_error", "setup_clear_error")
        assert not validate_charter({"steps": [s]})[1]


def test_무작위_걷기는_화면에_꺼져_보이는_동작을_덜_고름():
    """통신불가 덮개가 씌워진 카드·꺼진 온도 버튼은 1/10만(0은 아님: 꺼져 보이는데 눌리는 결함도 가끔 건드림)."""
    import collections
    base = {"internal": {"multi": False, "gateway_online": False, "unit": "C", "role": "ADMIN", "devices": [], "selected": [], "pending": {}}}
    off = {**base, "screen": {"card_cls": {str(k): "ac-device-card state-offline" for k in range(1, 17)},
                              "panel": {"temp_up_disabled": True, "temp_down_disabled": True}}}
    on = {**base, "screen": {"card_cls": {str(k): "ac-device-card" for k in range(1, 17)}, "panel": {}}}
    cnt = {}
    for name, st in (("off", off), ("on", on)):
        rnd, seen, c = random.Random(5), collections.Counter(), collections.Counter()
        for _ in range(3000):
            c[probes.walk_step(st, rnd, seen, probes.state_sig)["name"]] += 1
        cnt[name] = c
    for a in ("select_card", "temp_up", "temp_down"):
        assert 0 < cnt["off"][a] < cnt["on"][a] / 4


def test_무작위_걷기는_제어_판이_꺼져_있으면_제어_판_동작을_고르지_않음():
    """D-76: 장비를 고르지 않아 제어 판이 꺼져 있으면 탐색 프로그램이 누르지 않고 넘김 → 고르면 예산만 씀."""
    import collections
    base = {"internal": {"multi": False, "gateway_online": True, "unit": "C", "role": "ADMIN", "devices": [], "selected": [], "pending": {}}}
    cnt = {}
    for name, active in (("off", False), ("on", True)):
        st = {**base, "screen": {"card_cls": {}, "panel": {"active": active}}}
        rnd, seen, c = random.Random(7), collections.Counter(), collections.Counter()
        for _ in range(2000):
            c[probes.walk_step(st, rnd, seen, probes.state_sig)["name"]] += 1
        cnt[name] = c
    assert all(cnt["off"][a] == 0 for a in probes.PANEL_ACTIONS)
    assert all(cnt["on"][a] > 0 for a in probes.PANEL_ACTIONS)
    assert cnt["off"]["select_card"] > cnt["on"]["select_card"]


def test_무작위_걷기가_예산_안에서_돌고_고친_판에서_후보_없음():
    out = ROOT / "runs" / "RT-걷기"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ex = Explorer(b, CLEAN, oracle.load_rules(), "RTW", out, 60, oracle.load_holds())
            n = ex.run_walks(random.Random(0), walk_len=25)
            b.close()
        assert ex.n_actions == 60 and n >= 3
        # 옛 화면(v1 고친 판)은 화씨 ±1을 소수 °C로 저장해 새 기준(D-180-결정4)에는 어긋남 — 이 규칙만 뺌
        assert not [k for k in ex.candidates if k[0] != "R-TEMP-002-4"]
        assert sum(ex.walk_seen.values()) == 60
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_공통_앞부분은_조건_2개와_3개_조합():
    base = loop.common_prefix(0)
    assert sum(1 for c in base if c["charter_id"].startswith("CH-T")) == 120
    assert sum(1 for c in base if c["charter_id"].startswith("CH-C")) == 132


def test_상태가_섞인_복수_선택을_만듦():
    # 사용자 지적(2026-11-28): '1번 송풍·2번 냉방을 함께 골라 온도를 바꾸면?' 같은 시험이 조건 조합 표에 없었음
    chs = probes.mixed(0)
    assert len(chs) == 32 and all(not validate_charter(c)[1] for c in chs)
    assert all(any(s["name"] == "toggle_multi" for s in c["steps"]) for c in chs)
    assert any("set_mode" in [s["name"] for s in c["steps"][:3]] for c in chs)  # 앞서 한 대를 다른 모드로 바꿔 둠
    r = probes.one("섞인_상태", random.Random(2), "X", {"mixed": "모드", "n_devices": 2})
    assert r["compare"] == ["devices"] and r["seq_a"] != r["seq_b"]


def test_숫자가_아닌_온도에서도_멈추지_않음():
    """2026-11-29 본 평가 첫 실행이 설정 온도 NaN에서 멈췄음 → 반올림·상태 요약·행동 지도가 멈추지 않고, 감지기는 위반으로 잡음."""
    nan = float("nan")
    assert oracle.jsround(nan) != oracle.jsround(nan)  # NaN 그대로(비교하면 '다름')
    assert oracle.jsround(oracle.f_of(24)) == 75
    st = {"internal": {"multi": True, "gateway_online": True, "unit": "F", "role": "ADMIN", "selected": [1, 2],
                       "devices": [{"id": 1, "mode": "COOL", "status": "STOP", "fanSpeed": "LOW", "setTemp": nan, "locked": False},
                                   {"id": 2, "mode": "COOL", "status": "STOP", "fanSpeed": "LOW", "setTemp": 24, "locked": False}],
                       "pending": {"id": 2, "mode": "COOL", "setTemp": nan}}}
    assert probes.state_sig(st)
    rules = oracle.load_rules()
    viol = [r for r in oracle.range_checks(rules, st) if r[2] == "setTemp"]
    assert viol and viol[0][1] == 1  # NaN 온도는 범위 밖으로 잡힘


def test_재현_스크립트는_NaN_값도_파이썬_글자로_박힘(tmp_path):
    """실제 값이 NaN인 위반도 스크립트가 시작은 되어야 함(nan이 그대로 박히면 이름 오류)."""
    from hunter import repro
    rule = {"id": "R-TEMP-001-1", "source": "REQ-TEMP-001", "layer": "1층"}
    viol = {"rule_id": "R-TEMP-001-1", "device": 2, "field": "setTemp", "actual": float("nan"), "expected": "16~30"}
    f = tmp_path / "repro.py"
    repro.write_script(f, rule, viol, [{"name": "select_card", "args": {"dev_id": 2}}, {"name": "temp_up"}, {"name": "apply"}],
                       loop.ORIGINAL)
    src = f.read_text(encoding="utf-8")
    compile(src, str(f), "exec")
    want_line = next(line for line in src.splitlines() if line.startswith("WANT = "))
    assert eval(want_line[len("WANT = "):])["actual"] == "nan"  # 파이썬 글자로 읽힘(nan 이름 오류 없음)


def test_화면이_깨져도_조작기가_멈추지_않고_페이지_오류로_남김(tmp_path):
    """2026-11-29: NaN이 저장된 뒤 새로고침하면 화면 초기화가 멈춰 상태를 못 읽었음 → 조작기가 멈추지 않고 '깨짐' + 페이지 오류."""
    from hunter.vccs import Vccs
    src = (Path(__file__).resolve().parents[1] / "target/clean_v2/virtual-controller.html").read_bytes().decode("utf-8")
    a = "        pendingState.setTemp = target;"
    assert src.count(a) == 1
    board = tmp_path / "virtual-controller.html"
    board.write_bytes(src.replace(a, "        pendingState.setTemp = (target > 25) ? NaN : target;", 1).encode("utf-8"))
    rules = oracle.load_rules()
    S = lambda n, **k: {"name": n, **({"args": k} if k else {})}  # noqa: E731
    with sync_playwright() as p:
        b = p.chromium.launch()
        v = Vccs(b, board).open()
        ctx, got = oracle.Ctx(), []
        try:
            for s in [S("select_card", dev_id=2), S("temp_up"), S("temp_up"), S("apply"), S("refresh")]:
                r = v.run(s)
                viol, _, _ = oracle.evaluate(rules, r, ctx)
                got.append((s["name"], r.get("broken", False), {x["rule_id"] for x in viol}))
        finally:
            v.close()
            b.close()
    assert "R-TEMP-001-1" in got[3][2]  # 적용 뒤 NaN 온도 = 범위 밖
    assert got[4][1] and "PAGE-ERROR" in got[4][2]  # 새로고침 뒤 깨짐 + 페이지 오류
