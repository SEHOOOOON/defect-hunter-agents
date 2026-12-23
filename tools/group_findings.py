"""한 실행의 신고를 같은 규칙 카드끼리 묶어 사람이 볼 줄을 줄입니다(v3 계획 4단계 6번). 버리지 않고 묶기만 합니다.

  python tools/group_findings.py runs/<번호>        → runs/<번호>/묶음.md (묶음마다 펼치면 모든 신고가 보임)

AI 의심(규칙 카드가 없는 F-·X-)은 묶지 않습니다: 사람이 '아님'으로 본 것이 5건뿐이라 섞어도 되는지 확인하지 못했습니다(12-22).
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def group(items: list[dict]) -> list[list[dict]]:
    """규칙 카드가 같은 신고끼리 묶음. 카드가 없으면 혼자. 나온 순서를 지키고 하나도 빼지 않음."""
    out: dict = {}
    for x in items:
        out.setdefault(x.get("rule_id") or x["id"], []).append(x)
    return list(out.values())


def items_of(run: Path) -> list[dict]:
    led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    return list(led.get("found") or []) + list((led.get("outside") or {}).get("suspects") or [])


def title(run: Path, x: dict) -> str:
    f = run / "candidates" / x["id"] / "issue.md"
    t = f.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ").strip() if f.exists() else ""
    return t or str(x.get("question_key") or x.get("expectation") or x.get("signature") or x.get("reason") or "")[:160]


def render(run: Path) -> str:
    items = items_of(run)
    groups = group(items)
    e = html.escape
    out = [f"# 묶어 본 신고 — {run.name}", "",
           f"신고 {len(items)}건을 {len(groups)}묶음으로 봅니다. 같은 규칙 카드의 신고만 묶었고, 버린 것은 없습니다.",
           "한 묶음 안에 원인이 다른 버그가 함께 있을 수 있으니, 고친 뒤에는 펼쳐서 모두 다시 확인하세요.", ""]
    for n, g in enumerate(groups, 1):
        line = lambda x: f"`{x['id']}` {e(title(run, x))}"
        if len(g) == 1:
            out += [f"{n}. {line(g[0])}", ""]
        else:
            out += [f"{n}. {line(g[0])} — 규칙 {g[0]['rule_id']}, {len(g)}건", "",
                    f"   <details><summary>{len(g)}건 모두 보기</summary>", "", *[f"   - {line(x)}" for x in g], "", "   </details>", ""]
    return "\n".join(out)


def main(argv) -> int:
    run = Path(argv[0])
    out = run / "묶음.md"
    out.write_text(render(run), encoding="utf-8", newline="\n")
    n = len(items_of(run))
    print(f"신고 {n}건 → {len(group(items_of(run)))}묶음: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
