"""규칙 카드 초안으로 사람 검토표(rules/검토표.md)를 만듭니다. 실행: python -m hunter.review_sheet"""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"id", "name", "status", "mode", "setTemp", "currentTemp", "fanSpeed", "locked", "errorCode", "role",
           "gateway_online", "unit", "selected", "multi", "pending", "cards", "panel_temp", "overview", "toast"}
# 엔진에 이미 있는 동작 때문에 생긴 질문(지침 v1에서 준비 동작 목록을 빠뜨림) → 답을 미리 적음
ENGINE_ANSWERS = {
    "REQ-ERROR-002 오류 해제 방법": "이미 있음: 준비 동작 setup_clear_error(시험 도구). 오류 해제는 '준비 단계'로 적고, 해제 뒤 상태만 규칙으로 봄",
    "REQ-GATEWAY-002 게이트웨이 복구 방법": "이미 있음: 준비 동작 setup_gateway(online=true)",
}


def flag(rule):
    p = rule.get("params", {})
    names = [p["field"]] if isinstance(p.get("field"), str) else []
    names += [f for f in p.get("fields", []) if isinstance(f, str)] if isinstance(p.get("fields"), list) else []
    bad = [n for n in names if n not in ALLOWED]
    return f"값 이름 고침 필요: {', '.join(bad)}" if bad else ""


def main():
    rules = yaml.safe_load((ROOT / "rules/rule_cards.draft.yaml").read_text(encoding="utf-8"))
    qs = yaml.safe_load((ROOT / "rules/questions.draft.yaml").read_text(encoding="utf-8"))
    log = json.loads((ROOT / "rules/생성기록.json").read_text(encoding="utf-8"))
    ok_call = [c for c in log["calls"] if c["result"] == "성공"][0]
    L = ["# 규칙 카드 검토표 (초안, 사람 승인 전)", "",
         f"- 만든 것: 기준 정리관 AI 1회({log['when']}, {ok_call['model']}, 출력 {ok_call['output_tokens']}토큰, API 환산 약 ${ok_call['total_cost_usd']:.2f}, 실제 청구 아님)",
         f"- 규칙 {len(rules)}개, 질문 {len(qs)}개. 이 표는 `python -m hunter.review_sheet`가 초안 파일에서 만든 것입니다.",
         "- 승인하면 `rules/rule_cards.yaml`로 확정하고, 정상판에서 위반이 0인지 확인합니다(PLAN 10-2).", "",
         "## 1. 답이 필요한 질문", ""]
    n = 0
    for q in qs:
        if q["about"] in ENGINE_ANSWERS:
            continue
        n += 1
        L.append(f"**Q{n}. {q['about']}**")
        L.append(f"- {q['question']}")
        for i, o in enumerate(q.get("options", []), 1):
            L.append(f"  - ({i}) {o}")
        L.append("")
    L += ["## 2. 엔진에 이미 있어서 제가 답한 질문", ""]
    for q in qs:
        if q["about"] in ENGINE_ANSWERS:
            L.append(f"- **{q['about']}** → {ENGINE_ANSWERS[q['about']]}")
    L += ["", "## 3. 규칙 목록", "", "| ID | 출처 | 틀 | 확인 | 내용 | 표시 |", "|---|---|---|---|---|---|"]
    for r in rules:
        p = json.dumps(r.get("params", {}), ensure_ascii=False)
        if len(p) > 140:
            p = p[:140] + "…"
        note = (r.get("note") or "").replace("|", "/").replace("\n", " ")
        cell = (p + (f" — {note[:100]}" if note else "")).replace("|", "/")
        L.append(f"| {r['id']} | {r['source'].replace('|', '/')} | {r['template']} | {r['check']} | {cell} | {flag(r)} |")
    (ROOT / "rules/검토표.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"검토표: 질문 {n}개(사용자) + {len(qs) - n}개(엔진에 있음), 규칙 {len(rules)}개, 표시 {sum(1 for r in rules if flag(r))}개")




def v1_sheet():
    """규칙 카드 v1을 층별 목록(rules/규칙카드_v1_보기.md)으로 만듭니다. 실행: python -m hunter.review_sheet v1"""
    rules = yaml.safe_load((ROOT / "rules/rule_cards.yaml").read_text(encoding="utf-8"))
    L = ["# 규칙 카드 v1 보기 (층별)", "",
         "- 1층 = P1 기준 그대로(SRS + QA_JUDGMENT_RULES v0.2). 면접 핵심 주장과 P1 TC 비교는 1층으로만 합니다(D-30).",
         "- 2층 = P3 추가 기준(안내·문구, P3가 새로 정한 해석, 승인한 일반 규칙). 결과는 따로 셉니다.",
         "- 이 파일은 `python -m hunter.review_sheet v1`이 `rules/rule_cards.yaml`에서 만듭니다.", ""]
    for layer in ("1층", "2층", "공통"):
        rs = [r for r in rules if r["layer"] == layer]
        L += [f"## {layer} ({len(rs)}개)", "", "| ID | 출처 | 틀 | 확인 | 승인 | 내용 |", "|---|---|---|---|---|---|"]
        for r in rs:
            note = (r.get("note") or json.dumps(r["params"], ensure_ascii=False)[:120]).replace("|", "/").replace("\n", " ")
            L.append(f"| {r['id']} | {r['source'].replace('|', '/')} | {r['template']} | {r['check']} | {r['approval']} | {note[:150]} |")
        L.append("")
    (ROOT / "rules/규칙카드_v1_보기.md").write_text("\n".join(L), encoding="utf-8")
    print("v1 보기:", {lay: sum(1 for r in rules if r["layer"] == lay) for lay in ("1층", "2층", "공통")})


if __name__ == "__main__":
    import sys
    v1_sheet() if sys.argv[1:] == ["v1"] else main()
