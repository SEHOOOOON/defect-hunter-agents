"""비교군 '고정 TC 7개 기준선'(옛 'P1 TC만', D-62 ①): P1 제품 TC 7개를 AI·탐색 없이 그대로 돌립니다.
결과는 'P1보다 낫다'가 아니라 '이 7개 TC와 이 예산의 탐색기의 차이'로만 씁니다.

- '잡음' = 정상판에서 통과하고 변형판에서 실패한 TC.
- 어느 결함을 잡았는지는 매칭 규칙(D-37)과 같은 방식: 그 TC를 '결함 X 하나만 되돌린 판'에서 돌려 통과하면 X를 잡은 것.
- 1층 결함으로만 견줍니다(P1 TC는 2층 기준을 보지 않음).

실행: python -m evaluation.baseline_tc evaluation/dev_bank/DV-01 [그 밖 변형판 폴더 ...]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.bank import CLEAN  # noqa: E402
from evaluation.match import minus_variants  # noqa: E402

PRODUCT_TCS = ["test_tc_mode_001_heat_mode_and_temp_apply", "test_tc_mode_002_fan_mode_temp_disabled",
               "test_tc_mode_003_dry_mode_then_cool_reactivation", "test_tc_lock_001_all_devices_full_inspection",
               "test_tc_err_001_ch05_fault_injection_control_block", "test_tc_int_002_multi_select_batch_control",
               "test_tc_temp_001_upper_limit_boundary"]


class TcRunError(RuntimeError):
    """시험 명령 자체가 실패함(TC 결과가 아님). 결과표에 '실패'로 적습니다(분석 계획 v2 5-12)."""


def run_tcs(target: Path, tests: list[str] = PRODUCT_TCS) -> dict[str, str]:
    """{TC 이름: passed|failed|skipped|error}.
    2026-11-29(검수 7번): 시험 명령의 종료 코드와 빠진 TC를 확인함. pytest 종료 코드 0(모두 통과)·1(실패한 시험 있음)만 정상이고,
    그 밖(수집 오류·사용법 오류 등)이거나 결과 파일이 없거나 TC가 하나라도 빠지면 TcRunError."""
    with tempfile.TemporaryDirectory(prefix="dh_tc_") as d:
        rep = Path(d) / "r.json"
        env = dict(os.environ, VCCS_TARGET_HTML=str(Path(target).resolve()), PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_controller.py",
                            "-k", " or ".join(tests), "--json-report", f"--json-report-file={rep}"],
                           cwd=str(ROOT / "baseline_tests"), env=env, capture_output=True, text=True, encoding="utf-8", timeout=900)
        if r.returncode not in (0, 1) or not rep.exists():
            raise TcRunError(f"시험 명령 실패(종료 코드 {r.returncode}): {(r.stdout + r.stderr).strip()[-300:]}")
        data = json.loads(rep.read_text(encoding="utf-8"))
    out = {}
    for t in data.get("tests", []):
        name = t["nodeid"].split("::")[-1].split("[")[0]
        out[name] = t["outcome"]
    missing = [t for t in tests if t not in out]
    if missing:
        raise TcRunError(f"결과에 빠진 TC: {missing}")
    return out


def evaluate(folder: Path, clean_result: dict | None = None) -> dict:
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    try:
        clean_r = clean_result or run_tcs(CLEAN)
        var_r = run_tcs(folder / "virtual-controller.html")
    except TcRunError as e:  # 결과표에 '실패'로 남김(빼지 않음)
        res = {"variant": spec["variant_id"], "failed": str(e)[:300],
               "defects": [{"defect_id": d["defect_id"], "layer": d.get("layer"), "group": d.get("group"), "found_by": None}
                           for d in spec["defects"]]}
        (folder / "baseline_tc.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return res
    not_clean = [t for t in PRODUCT_TCS if clean_r.get(t) != "passed"]  # 고친 판에서도 실패하는 TC는 아무것도 못 잡음(결과에 적음)
    caught_tcs = [t for t in PRODUCT_TCS if clean_r.get(t) == "passed" and var_r.get(t) == "failed"]
    minus = minus_variants(folder, spec)
    found, minus_err = {}, []
    for t in caught_tcs:
        for did, mp in minus.items():
            try:
                back = run_tcs(mp, [t]).get(t) == "passed"
            except TcRunError as e:
                # 결함 하나 되돌린 판에서 시험 명령이 실패해도 나머지 짝은 계속 봄(2026-12-05 전체 점검). 이 짝은 '못 가림'으로 따로 남김 —
                # 기준선(고정 TC)이 덜 찾은 것처럼 보일 수 있어 결과표에 그 수를 적음
                minus_err.append({"defect_id": did, "tc": t, "error": str(e)[:200]})
                continue
            if back:
                found.setdefault(did, []).append(t)
    res = {"variant": spec["variant_id"], "clean": clean_r, "variant_result": var_r, "caught_tcs": caught_tcs,
           "tc_failing_on_clean": not_clean, "minus_errors": minus_err,
           "defects": [{"defect_id": d["defect_id"], "layer": d.get("layer"), "group": d.get("group"),
                        "found_by": found.get(d["defect_id"])} for d in spec["defects"]]}
    (folder / "baseline_tc.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    a = ap.parse_args(argv)
    clean_r = run_tcs(CLEAN)
    print("정상판:", {k: v for k, v in clean_r.items()})
    for f in a.folders:
        r = evaluate(Path(f).resolve(), clean_r)
        got = sum(1 for d in r["defects"] if d["found_by"])
        print(f"{r['variant']}: " + (f"시험 명령 실패 — {r['failed']}" if r.get("failed") else
                                     f"고정 TC 7개가 잡은 결함 {got}/{len(r['defects'])} · 실패한 TC {r['caught_tcs']}"
                                     + (f" · 못 가린 짝 {len(r['minus_errors'])}개(시험 명령 실패)" if r.get("minus_errors") else "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
