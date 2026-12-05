"""tools/self_audit.py — 동작 사이가 오래 빈 곳(절전·멈춤 의심)을 느린 동작과 따로 센다(2026-12-05)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import self_audit  # noqa: E402


def _run(tmp_path, times, cids):
    d = tmp_path / "run"
    d.mkdir()
    (d / "ledger.json").write_text(json.dumps({"run_id": "T", "arm": "code_only", "budget": {"actions": len(times)},
                                               "counts": {"actions": len(times)}}), encoding="utf-8")
    with open(d / "steps.jsonl", "w", encoding="utf-8") as f:
        for i, (t, c) in enumerate(zip(times, cids)):
            f.write(json.dumps({"charter_id": c, "t": t, "ok": True, "action": {"name": "a", "args": {"i": i}},
                                "before": {"internal": {"x": i}}, "state": {"internal": {"x": i + 1}}}) + "\n")
    return self_audit.audit(d)


def test_long_gap_is_stall_not_slow(tmp_path):
    # 같은 계획 안에서 3초(느림)·2,000초(절전) — 절전은 느린 동작에 안 넣고 따로 셈
    info, flags = _run(tmp_path, [0, 1, 4, 2004, 2005], ["CH-W1"] * 5)
    ph = info["phases"]["무작위 누르기"]
    assert ph["slow"] == 1 and ph["slow_s"] == 3
    assert info["stall_n"] == 1 and info["stall_s"] == 2000
    assert any("절전·멈춤 의심" in f for f in flags)


def test_gap_between_plans_is_stall_too(tmp_path):
    info, _ = _run(tmp_path, [0, 1, 500, 501], ["CH-W1", "CH-W1", "CH-W2", "CH-W2"])
    assert info["stall_n"] == 1 and info["window_open_s"] == 0


def test_no_gap_no_flag(tmp_path):
    info, flags = _run(tmp_path, [0, 1, 2, 3], ["CH-W1"] * 4)
    assert info["stall_n"] == 0 and not any("절전" in f for f in flags)
