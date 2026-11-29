"""이슈 승인 명령: 사람이 확정한 결함 후보를 issues/로 옮깁니다(PLAN 10-5).

실행: python -m hunter.approve C-R003-001 --decision 확정 [--known K-01] [--note "메모"]
- 확정: issues/I-001/ 에 issue.md와 repro.py를 두고, 목록(issues/목록.md)을 다시 만듭니다.
- 반려·중복: issues/로 옮기지 않고, 실행 폴더의 후보에 결정만 적습니다.
- 평가용 변형판에서 나온 후보는 issues/로 옮기지 않습니다(채점 전용).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISSUES = ROOT / "issues"
PRODUCT_TARGETS = {"original", "clean"}


def find_candidate(cid: str) -> tuple[Path, dict, dict]:
    run_id = cid.split("-")[1]
    run = ROOT / "runs" / run_id
    ledger = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    found = next((f for f in ledger.get("found", []) if f["id"] == cid), None)
    if found is None:
        sys.exit(f"후보를 찾지 못함: {cid}")
    return run / "candidates" / cid, ledger, found


def next_issue_id() -> str:
    nums = [int(p.name[2:]) for p in ISSUES.glob("I-[0-9][0-9][0-9]") if p.is_dir()]
    return f"I-{max(nums, default=0) + 1:03d}"


def rebuild_index() -> int:
    rows = []
    for d in sorted(ISSUES.glob("I-[0-9][0-9][0-9]")):
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        rows.append(f"| [{d.name}]({d.name}/issue.md) | {meta['title']} | {meta['layer']} | {meta['severity']} | "
                    f"{meta['status']} | {meta['occurrences']} | {meta.get('known') or '-'} | {meta['from']} |")
    text = ("# 확정 결함 목록\n\n- 원본판·정상판(실제 제품)에서 확정된 결함만 둡니다. 평가용 변형판의 이슈는 채점에만 씁니다.\n"
            "- 이 표는 `python -m hunter.approve`가 각 이슈의 meta.json에서 다시 만듭니다.\n\n"
            "| ID | 제목 | 층 | 심각도 | 상태 | 발생 횟수 | 알려진 결함 | 처음 나온 후보 |\n|---|---|---|---|---|---|---|---|\n"
            + "\n".join(rows) + "\n")
    (ISSUES / "목록.md").write_text(text, encoding="utf-8")
    return len(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="결함 후보 승인")
    ap.add_argument("candidate", help="예: C-R003-001")
    ap.add_argument("--decision", required=True, choices=["확정", "반려", "중복"])
    ap.add_argument("--known", default=None, help="알려진 결함 번호(예: K-01)")
    ap.add_argument("--severity", default=None, choices=["Critical", "Major", "Comment"], help="확정 심각도(없으면 제안 그대로)")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)

    cdir, ledger, found = find_candidate(a.candidate)
    today = date.today().isoformat()
    (cdir / "decision.json").write_text(json.dumps({"decision": a.decision, "date": today, "known": a.known, "note": a.note},
                                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if a.decision != "확정":
        print(f"{a.candidate}: {a.decision}로 기록(issues/로 옮기지 않음)")
        return 0
    if ledger["target"]["name"] not in PRODUCT_TARGETS:
        print(f"{a.candidate}: 평가용 판에서 나온 후보라 issues/로 옮기지 않음(채점 전용)")
        return 0

    md = (cdir / "issue.md").read_text(encoding="utf-8")
    old_id = re.match(r"# (I-R\d{3}-\d{3}) ", md).group(1)
    iid = next_issue_id()
    sev_line = re.search(r"- \*\*심각도 제안\*\*: (\S+)", md)
    severity = a.severity or (sev_line.group(1) if sev_line else "미정")
    title = md.splitlines()[0].replace(f"# {old_id} ", "")
    md = md.replace(f"# {old_id} ", f"# {iid} ", 1)
    md = md.replace("- **상태**: 결함 후보(사람 승인 전)",
                    f"- **상태**: 확정({today}, 사람 승인){' · 알려진 결함 ' + a.known + ' 재발견' if a.known else ''}"
                    f"\n- **심각도(확정)**: {severity}\n- **처음 나온 후보**: {a.candidate}({old_id})", 1)
    md = md.replace(f"`runs/{ledger['run_id']}/candidates/{a.candidate}/repro.py`", f"`issues/{iid}/repro.py`")
    if a.note:
        md += f"\n## 승인 메모\n\n{a.note}\n"
    out = ISSUES / iid
    out.mkdir(parents=True)
    (out / "issue.md").write_text(md, encoding="utf-8")
    shutil.copy2(cdir / "repro.py", out / "repro.py")
    meta = {"id": iid, "title": title, "layer": found["layer"], "severity": severity, "status": "확정",
            "occurrences": 1, "known": a.known, "from": a.candidate, "signature": found["signature"],
            "rule_id": found["rule_id"], "target": ledger["target"]["name"], "approved": today}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    n = rebuild_index()
    print(f"{a.candidate} → {iid} 확정(issues/{iid}/), 확정 결함 목록 {n}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
