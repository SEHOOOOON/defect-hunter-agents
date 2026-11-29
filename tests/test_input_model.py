"""시험 축(입력 모델, D-54) 시험: 목록 밖 동작 걸러 내기, 축 3개씩 빠짐없이 덮기, 제약 지키기, 차터 이어 붙이기(AI 없음)."""
import itertools

from hunter import input_model as im
from hunter.explore import validate_charter

S = lambda n, **a: {"name": n, **({"args": a} if a else {})}  # noqa: E731
MODEL = {"factors": [
    {"factor_id": "F01", "name": "시작 상태", "why": "", "phase": "준비", "levels": [
        {"level_id": "F01-1", "name": "처음 그대로", "steps": []},
        {"level_id": "F01-2", "name": "2번 송풍", "steps": [S("select_card", dev_id=2), S("set_mode", mode="FAN"), S("apply")]}]},
    {"factor_id": "F02", "name": "고르기", "why": "", "phase": "선택", "levels": [
        {"level_id": "F02-1", "name": "한 대", "steps": [S("select_card", dev_id=2)]},
        {"level_id": "F02-2", "name": "두 대", "steps": [S("select_card", dev_id=2), S("toggle_multi"), S("select_card", dev_id=3)]}]},
    {"factor_id": "F03", "name": "요청", "why": "", "phase": "요청", "levels": [
        {"level_id": "F03-1", "name": "온도 올림", "steps": [S("temp_up"), S("apply")]},
        {"level_id": "F03-2", "name": "풍량", "steps": [S("set_fan", fan="HIGH")]},
        {"level_id": "F03-3", "name": "틀린 동작", "steps": [S("fly")]}]},
    {"factor_id": "F04", "name": "끼우기", "why": "", "phase": "끼우기", "levels": [
        {"level_id": "F04-1", "name": "없음", "steps": []},
        {"level_id": "F04-2", "name": "새로고침", "steps": [S("refresh")]}]},
    {"factor_id": "F05", "name": "두 번째 선택 축", "why": "", "phase": "선택", "levels": [
        {"level_id": "F05-1", "name": "a", "steps": []}, {"level_id": "F05-2", "name": "b", "steps": []}]}],
    "constraints": [{"a": "F01-2", "b": "F04-2", "why": "시험용 제약"}]}


def test_목록_밖_동작과_두_번째_선택_축은_버림():
    m = im.clean_model(MODEL)
    assert [f["factor_id"] for f in m["factors"]] == ["F01", "F02", "F03", "F04"]
    assert any("fly" in d for d in m["dropped"]) and any("F05" in d for d in m["dropped"])
    req = next(f for f in m["factors"] if f["factor_id"] == "F03")
    assert all(s["name"] != "apply" for l in req["levels"] for s in l["steps"])  # 요청 단계의 apply는 뺌(프로그램이 붙임)


def test_축_3개씩_빠짐없이_덮고_제약을_지킴():
    m = im.clean_model(MODEL)
    rows = im.covering(m, 0)
    fs = m["factors"]
    bad = {"F01-2", "F04-2"}
    want = {tuple(zip(c, v)) for c in itertools.combinations(range(len(fs)), 3)
            for v in itertools.product(*[[l["level_id"] for l in fs[i]["levels"]] for i in c]) if not bad <= set(v)}
    got = {tuple((i, r[fs[i]["factor_id"]]) for i in c) for r in rows for c in itertools.combinations(range(len(fs)), 3)}
    assert want <= got
    assert not any(r["F01"] == "F01-2" and r["F04"] == "F04-2" for r in rows)
    assert im.covering(m, 0) == rows  # 같은 씨앗이면 같은 조합


def test_차터는_단계_순서대로_이어_붙이고_적용을_한_번_넣음():
    chs = im.charters(MODEL, 0)
    assert chs and all(not validate_charter(c)[1] for c in chs)
    for c in chs:
        names = [s["name"] for s in c["steps"]]
        assert names.count("apply") >= 1
        i = names.index("refresh") if "refresh" in names else None
        if i is not None:
            assert i == len(names) - 2  # 끼우기는 적용 바로 앞


def test_저장된_시험_축이_있으면_목록_안_동작만_씀():
    model = im.load()
    if model is None:
        return
    chs = im.charters(model, 0)
    assert all(not validate_charter(c)[1] for c in chs)
