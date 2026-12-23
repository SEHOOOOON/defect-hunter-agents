"""실무용 두 버전 비교(tools/version_diff.py): 같은 절차의 차터만 견주고, 달라진 단계만 모양별로 묶는지. 브라우저·AI 없음."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("version_diff", ROOT / "tools" / "version_diff.py")
vd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vd)


def _state(mode, toast_lock="🔒 잠금"):
    devs = [{"id": 1, "status": "STOP", "mode": mode, "setTemp": 24, "fanSpeed": "LOW", "locked": False, "errorCode": None, "currentTemp": 25.3}]
    return {"internal": {"devices": devs, "selected": [1], "unit": "C", "role": "ADMIN", "gateway_online": True},
            "screen": {"cards": {"1": f"{toast_lock} {mode}"}}}


def _write(run: Path, recs: list[dict]):
    run.mkdir()
    (run / "steps.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")


def test_같은_절차만_견주고_달라진_단계만_묶음(tmp_path):
    s0 = _state("COOL")
    a = [{"charter_id": "C1", "action": {"name": "select_card", "args": {"dev_id": 1}}, "ok": True, "before": s0, "state": s0, "toasts": []},
         {"charter_id": "C1", "action": {"name": "apply"}, "ok": True, "state": _state("FAN"), "toasts": [{"text": "성공"}]},
         {"charter_id": "W1", "action": {"name": "refresh"}, "ok": True, "before": s0, "state": s0, "toasts": []}]
    b = [dict(a[0]), {**a[1], "state": _state("COOL"), "toasts": [{"text": "변경 없음"}]},
         {"charter_id": "W1", "action": {"name": "toggle_multi"}, "ok": True, "before": s0, "state": s0, "toasts": []}]
    _write(tmp_path / "A", a)
    _write(tmp_path / "B", b)
    r = vd.compare(tmp_path / "A", tmp_path / "B")
    assert r["charters_compared"] == 1 and r["charters_skipped"] == 1  # W1은 절차가 달라 뺌
    assert r["steps_compared"] == 2 and r["steps_differ"] == 1
    parts = {(g["action"], g["part"]) for g in r["groups"]}
    assert ("apply", "장비 값") in parts and ("apply", "안내") in parts and ("apply", "카드 글자") in parts
    assert all(g["action"] != "select_card" for g in r["groups"])  # 같은 결과인 단계는 안 나옴


def test_고른_모양을_동작_고정_시험_파일로_만듦(tmp_path):
    diff = {"A": "RA", "B": "RB", "groups": [
        {"action": "apply", "part": "카드 글자", "count": 1, "examples": [{"steps_so_far": [], "B": {}}]},
        {"action": "apply", "part": "안내", "count": 2, "examples": [{"steps_so_far": [{"name": "apply"}], "B": ["변경 없음"]}]}]}
    f = tmp_path / "d.json"
    f.write_text(json.dumps(diff, ensure_ascii=False), encoding="utf-8")
    out = vd.ROOT / "tools" / "pinned_test_tmp"
    try:
        made = vd.pin(f, [1, 2], out)
        assert len(made) == 1  # 카드 글자는 흔들리는 숫자가 섞여 만들지 않음
        src = made[0].read_text(encoding="utf-8")
        compile(src, str(made[0]), "exec")
        assert "변경 없음" in src and "PART = '안내'" in src
    finally:
        for p in out.glob("*"):
            p.unlink()
        out.rmdir()


def test_v2_기능의_달라짐도_보고_시각만_다른_이력은_안_셈():
    def rec(hist, stop, status):
        s0 = _state("COOL")
        s0["screen"]["overview"] = {"stop": "0"}
        s0["internal"]["v2"] = {"history_tail": [{"n": 1, "t": "월 08:00", "type": "제어", "device": "-", "detail": "앞"}]}
        s1 = json.loads(json.dumps(s0))
        s1["screen"]["overview"] = {"stop": stop}
        s1["internal"]["v2"]["history_tail"].append(hist)
        return {"ok": True, "before": s0, "state": s1, "toasts": [], "api": {"status": status, "response": {}}}
    row = {"n": 2, "t": "월 08:01", "type": "알람", "device": "IDU-01", "detail": "CH05"}
    a, b = vd.effect(None, rec(row, "1", 200)), vd.effect(None, rec({**row, "t": "월 09:00", "device": "-"}, "2", 409))
    assert {k for k in {**a, **b} if a.get(k) != b.get(k)} == {"새 이력", "화면의 요약", "API 응답"}
    assert a["새 이력"] == vd.effect(None, rec({**row, "t": "월 10:00"}, "1", 200))["새 이력"]


def test_실행_파일은_윈도우_줄_끝():
    raw = (ROOT / "새버전_탐색.bat").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n") > 5
