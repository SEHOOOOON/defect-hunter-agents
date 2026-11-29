"""시트 1 재료(D-54): 원본 탐색 결과를 사람이 한 번에 볼 수 있게 모읍니다(AI 없음).

- 자동 확정: 승인된 규칙에 어긋나고 새 창에서 두 번 다 재현된 신고(이미 확정한 결함과 같은 것은 '다시 찾음'으로 따로).
- 사람에게 물을 것: 규칙 밖 의심·규칙 질문·안내 문구 '애매'를 같은 질문끼리 묶음(question_key, 없으면 기대 문장).
- 규칙과 두 길 비교의 어긋남: 두 길 비교가 어긋났는데 그 두 절차 어디에서도 규칙 위반이 안 나온 곳(규칙이 말하지 않거나 결함을 정답으로 굳혔을 수 있는 곳).
  두 절차의 기록을 감지기에 다시 대어(브라우저 없이), 두 길의 차이가 난 '장비·값'에 같은 장비·같은 값의 위반이 있었는지 봅니다.
  보류된 위반(이미 아는 결함)도 '규칙이 말함'으로 셉니다. 차이 문장을 읽지 못하면 위반이 하나라도 있으면 설명된 것으로 칩니다.

실행: python -m hunter.sheet runs/R024 runs/R025   → docs/점검/시트1_원본.md
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _title(run: Path, cid: str) -> str:
    f = run / "candidates" / cid / "issue.md"
    if f.exists():
        first = f.read_text(encoding="utf-8").split("\n", 1)[0]
        return first.lstrip("# ").strip()
    return ""


DIFF_RE = re.compile(r"장비 (\d+)번 (\w+):")


def diff_cells(diffs: list) -> set:
    """'장비 14번 locked: False ↔ True' → {(14, 'locked')}"""
    return {(int(m.group(1)), m.group(2)) for d in diffs or [] for m in [DIFF_RE.match(str(d))] if m}


def violated_charters(run: Path, ids: set) -> dict:
    """ids(두 길 비교 번호)에 속한 차터 기록을 감지기에 다시 대어, 비교 번호마다 위반이 난 (장비, 값) 묶음을 돌려줍니다."""
    from hunter import oracle
    from hunter.replay_check import records
    steps_f = run / "steps.jsonl"
    if not steps_f.exists() or not ids:
        return set()
    rules, holds = oracle.load_rules(), oracle.load_holds()
    out, ch, ctx = {}, object(), None
    for r in records(run):
        cid = str(r.get("charter_id", ""))
        rid = cid.split(":")[0]
        if rid not in ids:
            continue
        if cid != ch:
            ch, ctx = cid, oracle.Ctx()
        if not r.get("ok") or not r.get("before"):
            continue
        try:
            viol, _, _ = oracle.evaluate(rules, r, ctx, holds)
        except Exception:  # noqa: BLE001 — 감지기 오류는 '규칙이 말함'으로 치지 않음
            continue
        for v in viol:
            out.setdefault(rid, set()).add((v.get("device"), v.get("field")))
    return out


def collect(runs: list[Path]) -> dict:
    auto, known, questions, conflicts = [], Counter(), defaultdict(list), []
    for run in runs:
        led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
        rid = led["run_id"]
        for f in led.get("found", []):
            if f.get("known_issue"):
                known[f["known_issue"]] += 1
                continue
            if (f.get("repro") or {}).get("reproduced", 2) == 2:
                auto.append({"run": rid, "id": f["id"], "rule": f.get("rule_id"), "layer": f.get("layer"), "kind": f.get("kind"),
                             "steps": len(f.get("steps") or []), "title": _title(run, f["id"]) or f.get("reason", "")[:80]})
        out = led.get("outside") or {}
        for k in out.get("known_refound") or []:
            known[k["known_id"]] += 1
        for kind, items in (("규칙 밖 의심", out.get("suspects") or []), ("규칙 질문", out.get("rule_questions") or [])):
            for x in items:
                if kind == "규칙 밖 의심" and (x.get("repro") or {}).get("reproduced", 0) < 1:
                    continue
                key = x.get("question_key") or x.get("expectation", "")
                questions[key].append({"run": rid, "id": x["id"], "kind": kind, "expectation": x.get("expectation", ""),
                                       "reason": x.get("reason", ""), "repro": (x.get("repro") or {}).get("reproduced")})
        sj = run / "semantic_judgments.json"
        if sj.exists():
            for j in json.loads(sj.read_text(encoding="utf-8")).get("passed", []):
                if j.get("verdict") == "ambiguous":
                    questions[j.get("reason", "")[:60]].append({"run": rid, "id": j["candidate_id"], "kind": "안내 애매",
                                                                "expectation": "", "reason": j.get("reason", ""), "repro": None})
        # 규칙과 두 길 비교의 어긋남
        rel_f = run / "relations.json"
        rels = json.loads(rel_f.read_text(encoding="utf-8")) if rel_f.exists() else []
        broken = {r["relation_id"] for r in rels if r.get("result") == "어긋남" and not r.get("common")}
        viol_charters = violated_charters(run, broken)
        for r in rels:
            if r.get("result") != "어긋남" or r.get("common"):
                continue
            cells, hit = diff_cells(r.get("diffs")), viol_charters.get(r["relation_id"], set())
            explained = bool(cells & hit) if cells else bool(hit)
            if not explained:
                conflicts.append({"run": rid, "id": r["relation_id"], "hypothesis": r.get("hypothesis", ""),
                                  "diffs": (r.get("diffs") or [])[:3]})
    return {"auto": auto, "known": dict(known), "questions": dict(questions), "conflicts": conflicts}


def render(c: dict) -> str:
    L = ["# 시트 1 재료 — 원본 탐색 결과(자동 정리)", "",
         f"- 자동 확정(규칙 위반 + 두 번 재현): **{len(c['auto'])}건**",
         f"- 이미 아는 결함 다시 찾음: {sum(c['known'].values())}건 ({', '.join(f'{k} {v}' for k, v in sorted(c['known'].items())) or '없음'})",
         f"- 사람에게 물을 것: 서로 다른 질문 **{len(c['questions'])}개**(같은 질문끼리 묶기 전 {sum(len(v) for v in c['questions'].values())}건)",
         f"- 규칙은 아무 말이 없는데 두 길 비교가 어긋난 곳: {len(c['conflicts'])}건", "",
         "## A. 자동 확정(원본 결함 목록에 오름)", "", "| 실행 | 신고 | 규칙 | 층 | 필요한 동작 수 | 제목 |", "|---|---|---|---|---|---|"]
    L += [f"| {a['run']} | {a['id']} | {a['rule']} | {a['layer']} | {a['steps'] or '-'} | {a['title']} |" for a in c["auto"]] or ["| - | - | - | - | - | 없음 |"]
    L += ["", "## B. 사람에게 물을 것(같은 질문끼리 묶음)", ""]
    for n, (k, items) in enumerate(c["questions"].items(), 1):
        L.append(f"{n}. **{k}** — {len(items)}건({', '.join(sorted({i['kind'] for i in items}))})")
        ex = items[0]
        if ex["reason"]:
            L.append(f"   - 근거(첫 건): {ex['reason'][:220]}")
    if not c["questions"]:
        L.append("- 없음")
    L += ["", "## C. 규칙은 말이 없는데 두 길 비교가 어긋난 곳", ""]
    L += [f"- {x['run']} {x['id']}: {x['hypothesis']} — {'; '.join(x['diffs'])[:200]}" for x in c["conflicts"]] or ["- 없음"]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    runs = [Path(x) for x in (argv or sys.argv[1:])]
    c = collect(runs)
    out = ROOT / "docs" / "점검" / "시트1_원본.md"
    out.write_text(render(c), encoding="utf-8")
    (out.with_suffix(".json")).write_text(json.dumps(c, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"시트 1 재료: 자동 확정 {len(c['auto'])} · 다시 찾음 {sum(c['known'].values())} · 질문 {len(c['questions'])}개 · 어긋남 {len(c['conflicts'])} → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
