"""상식 규칙 승인(D-43): 결정표에서 사람이 고른 후보만 `rules/상식_규칙.yaml`로 옮깁니다.

실행: python -m hunter.approve_common 1,2,3,5      (결정표의 후보 번호)
      python -m hunter.approve_common 모두
- 승인한 후보에는 규칙 ID(R-COM-01…)를 붙이고 승인 날짜를 적습니다. 고르지 않은 후보는 '뺌'으로 남깁니다(초안 파일).
- 이 파일이 바뀌면 탐색 프로그램을 다시 잠가야 합니다(evaluation.freeze, D-38).
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DRAFT = ROOT / "rules" / "상식_규칙.draft.yaml"
OUT = ROOT / "rules" / "상식_규칙.yaml"


def main(argv=None) -> int:
    arg = (argv or sys.argv[1:] or [""])[0]
    doc = yaml.safe_load(DRAFT.read_text(encoding="utf-8"))
    cands = doc["rules"]
    pick = set(range(1, len(cands) + 1)) if arg in ("모두", "all") else {int(x) for x in arg.split(",") if x.strip()}
    approved = []
    for n, c in enumerate(cands, 1):
        c["approval"] = "승인" if n in pick else "뺌"
        c["decided"] = date.today().isoformat()
        if n in pick:
            approved.append({"rule_id": f"R-COM-{len(approved) + 1:02d}", "from": c["cand_id"], **{k: c[k] for k in (
                "statement", "why", "kind", "seq_a", "seq_b", "compare", "expect")}, "approval": "승인", "decided": c["decided"]})
    DRAFT.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    OUT.write_text(yaml.safe_dump({"note": "사람이 승인한 상식 규칙(AI가 제안, D-43). 'AI 함께' 탐색에서만 확인", "rules": approved},
                                  allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"상식 규칙 {len(approved)}개 승인 → {OUT.relative_to(ROOT)} (뺀 것 {len(cands) - len(approved)}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
