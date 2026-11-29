"""반씩 되돌리기 검증(분석 계획 v2 5-3, 통합 작업 목록 5절 ②-(3)): 결함이 많은 사본에서 '반씩 되돌리기'가 '하나씩 되돌리기'와
같은 원인을 짚는지 봉인 밖 연습 사본의 실제 신고로 대조합니다. 다르면 본 평가 채점은 하나씩 되돌리기로 합니다.

- 대상: 계획 파일에서 '끝남'인 일 중, 판의 결함이 match.HALVING_FROM개 이상인 연습 사본(봉인 판은 열지 않음 — 연습 폴더만)
- 신고마다: 반씩(causes, 이유 포함) vs 하나씩(one_by_one). 하나씩이 원인 둘 이상이면 반씩은 '조합(사람 확인)'이어야 맞음으로 봄.

실행: python -m evaluation.check_halving evaluation/plans/연습_v2.json  → evaluation/results/반씩_검증.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation import match, report  # noqa: E402


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    plan = json.loads((ROOT / args[0]).read_text(encoding="utf-8"))
    rows = []
    for job in plan["jobs"]:
        if job["status"] != "끝남" or job["target"].startswith("p3-sealed") or job["target"] in ("clean", "original"):
            continue
        folder = report.variant_folder(job["target"])
        if folder is None:
            continue
        spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
        if len(spec["defects"]) < match.HALVING_FROM:
            continue
        minus = match.minus_variants(folder, spec)
        led = json.loads((ROOT / "runs" / job["run_id"] / "ledger.json").read_text(encoding="utf-8"))
        for f in led.get("found", []):
            rp = f.get("repro") or {}
            if rp.get("reproduced", 0) < 2 or "script" not in rp:
                continue
            script = ROOT / rp["script"]
            why: dict = {}
            half = match.causes(script, minus, folder, spec, why)
            one = match.one_by_one(script, minus)
            if len(one) == 1:
                ok = half == one
            elif len(one) > 1:
                ok = not half and why.get("how") == "여러 결함 조합"
            else:
                ok = not half
            rows.append({"run": job["run_id"], "issue": f["id"], "half": half, "half_how": why.get("how"), "one_by_one": one, "agree": ok})
            print(f"  {job['run_id']} {f['id']}: 반씩 {half or '-'}({why.get('how')}) · 하나씩 {one or '-'} → {'같음' if ok else '다름'}", flush=True)
    out = ROOT / "evaluation" / "results" / "반씩_검증.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    agree = sum(r["agree"] for r in rows)
    out.write_text(json.dumps({"plan": args[0], "checked": len(rows), "agree": agree, "rows": rows}, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(f"반씩 되돌리기 검증: 신고 {len(rows)}건 중 하나씩 방식과 같음 {agree}건 → {out.relative_to(ROOT).as_posix()}")
    return 0 if rows and agree == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
