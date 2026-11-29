"""본 평가 결과 보고서(한 장, 쉬운 말): 결과표(evaluation/report.py)의 셈을 그대로 쓰고, 처음 보는 사람이 읽을 요약만 덧붙입니다.

- 숫자는 모두 실행 기록에서 코드로 뽑습니다(손으로 옮기지 않음, AGENTS 4절). 판정·셈 규칙은 분석 계획 v2(docs/고정/분석계획_v2.md).
- 결과표를 만들 때 채점(되돌린 판에서 재현 스크립트)이 브라우저를 씁니다. 본 평가가 도는 중이면 느려질 수 있습니다.

실행: python tools/final_report.py evaluation/plans/본평가.json  → docs/결과_보고서.md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation import report  # noqa: E402

# 말할 수 있는 범위(분석 계획 v2 0절). 결과를 보기 전에 정한 문장이라 결과에 따라 바꾸지 않습니다.
SCOPE = [
    "이 평가는 **한 가상 화면과 준비한 결함판에서 탐색·재현·채점 절차를 시험하는 시제품**의 평가입니다.",
    "말할 수 있는 것: 이 절차가 끝까지 돌아가는가, 준비한 결함판에서 탐색 중에 AI를 부르면 더 찾는가.",
    "말할 수 없는 것: 실제 회사 제품에서 사람이나 기존 시험보다 낫다는 것.",
]

# 한계(분석 계획 v2·통합 작업 목록 2절, 결과 전에 정함)
LIMITS = [
    "판이 작습니다: 화면 하나(HTML 파일)짜리 가상 제품입니다. 실제 제품에서는 재지 않았습니다.",
    "심은 결함을 잘 찾는 것이 실제 결함 발견으로 그대로 이어지지 않을 수 있습니다(합성 결함 연구, arXiv 2208.11088).",
    "시험 문제는 AI가 냈습니다(출제 모델 둘: claude-opus-5-5, claude-sonnet-5-5). 사람이 낸 문제로는 재지 않았습니다.",
    "두 방식 모두 본 평가 전에 AI가 만든 공통 시험 축을 씁니다. '탐색 중 AI 미호출'은 AI가 전혀 없는 방식이 아닙니다.",
    "'탐색 중 AI 호출'은 두 사본에서만 3번, 나머지는 1번이라 그 사본들의 비교는 '예비 비교'입니다. 3번도 통계 권고(수십 번)보다 적습니다.",
    "결함 여러 개를 한 사본에 합쳤습니다. 합치면서 넣지 못한 결함은 분모에서 빠졌고(0절에 수와 이유), 넣은 결함끼리도 서로 영향을 줄 수 있습니다. "
    "'어려움'은 결함 하나씩일 때 잰 것이고 합친 뒤 다시 재지 않았습니다.",
    "탐색·재현·채점이 같은 규칙 카드를 씁니다. 규칙 해석이 틀리면 함께 틀립니다. 고친 판 v2도 규칙과 완전히 독립된 기준은 아닙니다.",
    "'탐색 중 AI 호출'이 예산(7,000번)을 다 쓰지 않고 멈춰도 채우지 않았습니다(채우면 두 방식이 섞임). 실제 누른 수는 결과표에 있습니다.",
    "본 평가 첫 시작이 탐색 프로그램 결함(NaN에서 멈춤)으로 멈췄고, 오류 기록에서 한 시험 문제판에 'NaN 온도' 결함이 있다는 단서를 작업자가 알게 됐습니다(D-60). "
    "고침은 '숫자가 아닌 값에서 멈추지 않기'라는 일반 고침으로 했습니다. 작업자가 본 단서는 이것과 '장비가 아닌 번호' 두 가지입니다.",
    "결함 하나가 숫자가 아닌 값(NaN)을 만들면 신고가 여러 건 나올 수 있습니다(채점에서는 같은 결함으로 묶임).",
    "본 평가 준비 중 문서 대조를 맡긴 보조 에이전트 하나가 지시를 어기고 봉인 폴더 파일을 읽었습니다(D-73). 그 보고에는 봉인 내용이 없었고 작업자는 정답을 보지 않았으며, 탐색 프로그램은 이미 잠겨 있었고 시험 문제 사본도 그 전에 만들어졌습니다.",
    "시험 문제 36개 중 사람이 '이상함'·'중복'으로 본 5개를 빼고 31개로 시험했습니다(D-67). 사람 검토는 한 사람이 했습니다.",
    "본 평가에서는 이슈 초안에 원인·수정 제안을 쓰는 원인 분석관(AI)을 두 방식 모두 껐습니다(D-75, 구독 사용량 한도). 그래서 이 숫자는 '찾기'만 재고, 원인 제안의 질은 재지 않습니다.",
    "두 방식의 실제 누른 수는 조금 다릅니다: 'AI 호출'은 끝에 상식 규칙 확인(약 124동작)을 예산 밖에서 더 누르고(D-43), 남은 예산이 50동작 미만이면 탐색 설계관을 다시 부르지 않아 그만큼 덜 누릅니다(D-77). 그래서 실제 누른 수와 천 번당 찾은 수를 나란히 적습니다.",
]

# 읽는 법(2026-11-29 자료 조사 반영: 단위·판정 주체·표본을 분명히)
READING = [
    "**신고 하나**는 '새 창에서 두 번 다 재현된 증상 서명 하나'입니다(같은 증상이 여러 번 나와도 하나).",
    "**'찾음' 맞추기는 코드가 합니다**: 신고의 재현 스크립트를 '결함 하나만 되돌린 판'에서 돌려 증상이 사라지면 그 결함을 찾은 것입니다. AI는 안내 문구의 뜻 판정과 규칙 밖 검토에만 쓰입니다.",
    "**결함 없는 판(고친 판 v2)의 잘못된 신고 0건**은 아래 3절에 실행 수·누른 수와 함께 적습니다(0이 '없다는 증명'이 아니라 그만큼 눌러 보고 없었다는 뜻).",
]


def human_review() -> dict | None:
    """사람의 시험 문제 검토 기록(봉인 폴더의 사람_검토_*.json, 결함 ID와 답만). 가장 최근 것."""
    fs = sorted((ROOT.parent / "p3-sealed").glob("사람_검토_*.json"))
    return json.loads(fs[-1].read_text(encoding="utf-8")) if fs else None


def _plans(args: list[str]) -> tuple[Path, list[Path]]:
    return ROOT / args[0], [ROOT / a for a in args[1:]]


def build(plan: Path, more: list[Path]) -> dict:
    res = report.build(plan, False, more)
    arms, allk = res["arms"], res["defects_all"]
    den = [k for k, d in allk.items() if d.get("observable", True)]
    out = {"arms": {}, "hard": {}, "clean_fa": [], "load": {}, "authors": {},
           "sections": report.tested_section(res) + report.by_board_section(res, den) + report.not_done_section(res)}
    for arm, a in arms.items():
        mine = [k for k in den if k[0] in a["ran"]]
        got = [k for k in mine if a["defects"].get(k, {}).get("found_by")]
        lo, hi = report.cp_interval(len(got), len(mine))
        rows = [r for r in a["rows"] if not r["status"].startswith("알려진")]
        rep = [r for r in rows if r.get("kind") != "outside"]
        ok = sum(1 for r in rep if r["status"] in ("찾음", "중복"))
        # 층별(2026-11-29 QA 검증): '추가 기준'·'규칙 밖'은 'AI 호출'에만 판정관이 있어 합계는 AI 쪽에 구조적으로 유리 →
        # 두 방식이 같은 조건인 'P1 기준'(1층)을 따로 보임
        by_layer = {ly: [sum(1 for k in got if allk[k].get("layer") == ly), sum(1 for k in mine if allk[k].get("layer") == ly)]
                    for ly in ("1층", "2층", "기준 밖")}
        out["arms"][arm] = {"runs": a["runs"], "found": len(got), "total": len(mine), "ci": [round(lo, 3), round(hi, 3)],
                            "by_layer": by_layer,
                            "reports": len(rep), "reports_matched": ok, "cost": a["cost"],  # 반올림은 표에서 한 번만(결과표와 같은 값)
                            "by_seed": dict(a["by_seed"]) if "by_seed" in a else {}}
        hk = [k for k in mine if allk[k].get("hard")]
        out["hard"][arm] = [sum(1 for k in hk if a["defects"].get(k, {}).get("found_by")), len(hk)]
        out["clean_fa"] += [{"arm": arm, **c} for c in a["clean_fa"]]
        loads = a["load"]
        if loads:
            keys = report.LOAD_TO_HUMAN
            out["load"][arm] = {"runs": len(loads), "per_run": round(sum(sum(l.get(k, 0) for k in keys) for l in loads) / len(loads), 1)}
    for k, au in (res.get("author") or {}).items():
        if k in set(den):
            out["authors"][au] = out["authors"].get(au, 0) + 1
    rv = human_review()
    if rv:  # 사람 판단 보류 결함을 넣은 점수·뺀 점수를 함께(2026-11-29 사용자 검토)
        hold = set(rv.get("hold") or [])
        out["review"] = {"drop": rv.get("drop") or [], "hold": sorted(hold), "layer": rv.get("layer") or {}, "note": rv.get("note", ""),
                         "without_hold": {}}
        for arm, a in arms.items():
            mine = [k for k in den if k[0] in a["ran"] and k[1] not in hold]
            got = [k for k in mine if a["defects"].get(k, {}).get("found_by")]
            out["review"]["without_hold"][arm] = [len(got), len(mine)]
    return out


def render(b: dict, plan_name: str) -> str:
    an = report.ARM
    L = ["# 결과 보고서 — 자율 결함 탐색팀 본 평가", "",
         f"> 계획 `{plan_name}`의 실행으로 만든 요약입니다. 자세한 표는 `evaluation/results/{Path(plan_name).stem}.md`, 셈 규칙은 `docs/고정/분석계획_v2.md`.",
         "> 모든 숫자는 실행 기록에서 코드가 뽑았습니다. AI 사용량은 API 환산 추정이며 실제 청구가 아닙니다(구독으로 실행).", "",
         "## 이 결과로 말할 수 있는 범위", ""] + [f"- {x}" for x in SCOPE] + ["", "## 읽는 법", ""] + [f"- {x}" for x in READING] + [""]
    L += b.get("sections") or []
    L += ["## 1. 심은 결함을 얼마나 찾았나(모든 사본을 더함)", "",
          "| 방식 | 실행 수 | 찾은 결함 / 시험한 결함 | 참고: 95% 구간 | 신고 수 | 그중 심은 결함과 맞은 신고 | AI 사용량 |", "|---|---|---|---|---|---|---|"]
    for arm, x in b["arms"].items():
        pct = f"{100 * x['found'] / x['total']:.0f}%" if x["total"] else "-"
        L.append(f"| {an.get(arm, arm)} | {x['runs']} | {x['found']}/{x['total']} ({pct}) | {100 * x['ci'][0]:.0f}~{100 * x['ci'][1]:.0f}% | "
                 f"{x['reports']} | {x['reports_matched']} | ${x['cost']:.2f} |")
    L += ["", "### 층별(공정한 비교는 'P1 기준' 줄)", "",
          "- 'P1 기준' 결함은 두 방식이 같은 규칙 카드로 판정하므로 탐색 능력을 같은 조건에서 견줍니다. "
          "'추가 기준'(안내 문구의 뜻)과 '규칙 밖' 결함은 **'탐색 중 AI 호출'에만 판정관(AI)이 있어** 'AI 미호출'은 구조적으로 찾기 어렵습니다 — 이 두 줄의 차이는 '판정관을 붙인 효과'로 읽습니다.", "",
          "| 방식 | P1 기준 | 추가 기준 | 규칙 밖 |", "|---|---|---|---|"]
    for arm, x in b["arms"].items():
        bl = x.get("by_layer") or {}
        L.append(f"| {an.get(arm, arm)} | " + " | ".join(f"{bl.get(ly, [0, 0])[0]}/{bl.get(ly, [0, 0])[1]}" for ly in ("1층", "2층", "기준 밖")) + " |")
    L += ["", "- '탐색 중 AI 미호출'은 사본마다 3번 돌려 **2번 이상 찾은 결함만** 셉니다(다수결). '탐색 중 AI 호출'도 3번 돌린 사본은 같은 다수결입니다.",
          "- 95% 구간은 참고용입니다(결함끼리 서로 상관없다는 가정, 상관은 반영 안 함). 주 결과는 위 사본별 표입니다.", "",
          "## 2. 사람이 찾기 어려운 결함(어려운 시험 문제)", "",
          "- 어려운 결함 = 지금 방식(조건 2개 조합)으로는 고친 판과 차이가 안 보이도록 출제 때 걸러 받은 결함(D-51).", ""]
    L += [f"- {an.get(arm, arm)}: {h[0]}/{h[1]}" for arm, h in b["hard"].items() if h[1]] or ["- 아직 돌린 어려운 판 없음"]
    L += ["", "## 3. 결함이 없어야 하는 고친 판 v2에서 나온 잘못된 신고", ""]
    def _acts(run):  # 0건의 표본 크기(누른 수)를 같이 적음(2026-11-29 자료 조사)
        f = ROOT / "runs" / run / "ledger.json"
        return json.loads(f.read_text(encoding="utf-8"))["counts"]["actions"] if f.exists() else "?"
    L += [f"- {an.get(c['arm'], c['arm'])} {c['run']}: 신고 {c['false_alarms']}건 · 규칙 밖 의심 {c['outside']}건 · 누른 수 {_acts(c['run'])}번"
          for c in b["clean_fa"]] or ["- 아직 돌린 실행 없음"]
    L += ["", "## 4. 사람에게 넘어간 양(실무 부담)", ""]
    L += [f"- {an.get(arm, arm)}: 실행 {x['runs']}번, 실행 1번에 평균 {x['per_run']}건" for arm, x in b["load"].items()] or ["- 없음"]
    rv = b.get("review")
    if rv:
        L += ["", "## 사람의 시험 문제 검토(본 평가 전)", "",
              f"- 사람이 '이상함'·'중복'으로 뺀 결함 {len(rv['drop'])}개(사본을 만들기 전에 뺌, 0절 분모에 들어가지 않음)"
              + (f" — {rv['note']}" if rv.get("note") else ""),
              f"- 층을 사람이 정한 결함 {len(rv['layer'])}개", f"- 사람도 판단을 보류한 결함 {len(rv['hold'])}개: 아래는 그 결함을 뺀 점수(위 표는 넣은 점수)"]
        L += [f"  - {an.get(arm, arm)}: {x[0]}/{x[1]}" for arm, x in rv["without_hold"].items()]
    n = 5
    if len(b["authors"]) > 1:
        L += ["", "## 5. 출제 모델별 결함 수(찾은 비율은 결과표)", ""]
        L += [f"- {au}: 결함 {cnt}개" for au, cnt in sorted(b["authors"].items())]
        n = 6
    L += ["", f"## {n}. 한계", ""] + [f"- {x}" for x in LIMITS]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    args = argv or sys.argv[1:]
    plan, more = _plans(args)
    b = build(plan, more)
    out = ROOT / "docs" / "결과_보고서.md"
    out.write_text(render(b, plan.name), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(b, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"결과 보고서 → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
