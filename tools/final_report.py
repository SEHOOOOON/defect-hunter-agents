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

# v2 본 평가용(2026-12-05 전체 점검 C5, 결과 전): 범위·한계는 확정 분석 계획 docs/고정/분석계획_v2판.md 0·1·5·7절과 합격 기준에서 옮김.
# 위 SCOPE·LIMITS는 v1 본 평가 문장(사본 몇 개만 3번, 시험 문제 31개 등)이라 v2 보고서에 그대로 쓰면 틀린 한계가 인쇄됨
SCOPE_V2 = [
    "이 평가는 **넓힌 가상 중앙제어(v2: 그룹·예약·이력·페이지 안 API·처리 지연·현장 사건)와 준비한 결함 사본에서, 탐색·재현·채점 절차를 시험하는 시제품**의 평가입니다.",
    "말할 수 있는 것: ① 이 절차가 v2에서도 끝까지 돌아가는가 ② 실제로 쓸 도구('탐색 중 AI 호출')가 준비한 결함을 얼마나 찾는가 "
    "③ 같은 탐색 바탕 위에서 실행 중 AI를 붙인 전체 추가 효과(대조군 'AI 미호출'과 씨앗 1끼리 짝 비교).",
    "말할 수 없는 것: 실제 회사 제품에서 사람이나 기존 시험보다 낫다는 것, 'AI 탐색 설계관 하나가 이만큼 더 찾았다'는 것(③은 설계관·규칙 밖 탐색관·"
    "의미 판정관·기준 밖 검토·상식 규칙을 합친 효과).",
]
LIMITS_V2 = [
    "판이 작습니다: 화면 하나(HTML 파일)짜리 가상 제품입니다. 실제 제품에서는 재지 않았습니다.",
    "심은 결함을 잘 찾는 것이 실제 결함 발견으로 그대로 이어지지 않을 수 있습니다(합성 결함 연구, arXiv 2208.11088).",
    "시험 문제는 AI가 냈습니다(출제 모델 둘: claude-opus-5-5, claude-sonnet-5-5). 사람이 낸 문제로는 재지 않았습니다.",
    "두 방식 모두 본 평가 전에 AI가 만든 공통 시험 축을 씁니다. '탐색 중 AI 미호출'은 AI가 전혀 없는 방식이 아닙니다.",
    "'AI 호출'은 사본마다 2번(2번 중 1번 이상 찾으면 '찾음', 사용량 때문에 3번에서 줄임 D-137), 'AI 미호출'은 1번입니다. AI 추가 효과(합격 기준 ④)는 씨앗 1끼리 한 쌍 비교라 운을 가르지 못하고, 2번은 통계 권고(수십 번)보다 훨씬 적습니다. '2번 중 1번'은 한 번 돌렸을 때보다 넓게 셉니다 — 씨앗별 찾은 수를 함께 봐야 합니다.",
    "결함 여러 개를 한 사본에 합쳤습니다. 합치면서 넣지 못한 결함은 분모에서 빠졌고, 넣은 결함끼리도 서로 영향을 줄 수 있습니다.",
    "탐색·재현·채점이 같은 규칙 카드를 씁니다. 규칙 해석이 틀리면 함께 틀립니다. 결함 없는 판 잘못된 신고 0건은 판정을 그 판에 맞춰 고쳐 온 결과이기도 합니다.",
    "판정하지 않는 v2 규칙 카드가 8개 있고(이유는 hunter/oracle_v2.py), 화면 갱신은 요구사항 0.2초 대신 1초로 판정했습니다(사용자 결정 D-120).",
    "기준 밖 의심(규칙 밖 탐색관·기준 밖 검토)은 신고 정확도에 넣지 않고 따로 적습니다(결함 후보와 섞지 않는다는 작업 규칙).",
    "결함 없는 판에서 두 번 다 재현된 규칙 밖 의심은 사람이 '잘못된 신고'로 판정한 것만 합격 기준 ②에 셉니다(사용자 결정 D-138). 그래서 ②의 값은 판정한 사람의 기준에 기대고, "
    "규칙 밖 의심은 'AI 호출'만 내므로 이 판정에서는 방식 눈가림이 되지 않습니다. 규칙 카드 신고도 사람이 진짜 버그로 본 것은 ②에서 빼고 추가 발견으로 셉니다(D-140).",
    "이슈 초안에 원인·수정 제안을 쓰는 원인 분석관(AI)은 두 방식 모두 껐습니다(D-75·D-101). 이 숫자는 '찾기'만 재고 원인 제안의 질은 재지 않습니다.",
    "두 방식의 실제 누른 수는 조금 다릅니다: 'AI 호출'은 끝에 상식 규칙 확인을 예산 밖에서 더 누르고(D-43), 남은 예산이 50동작 미만이면 탐색 설계관을 다시 부르지 않습니다(D-77). "
    "예정 동작의 95%를 못 누른 실행은 '예산 중단'으로 결과에서 뺐습니다(합격 기준 4절).",
    "사용량 때문에 탐색 설계관·의미 판정관·기준 밖 검토(AI)는 생각 수준을 medium으로 낮춰 돌렸습니다(규칙 밖 탐색관만 기본값, 사용자 결정 D-137). 기본 수준이면 더 찾았을 수도 있습니다.",
    "다시 돌려도 끝내 유효가 안 된 실행은 찾은 비율의 분모(계획한 횟수)에 남겨 '못 찾음'처럼 셌습니다(보수적, 사용자 결정 D-136).",
    "판정 검사가 없는 부분: 여러 대 명령 API의 보기 전용·통신 끊김 거부와 값 반영, '응답 없음' 표시가 다음 성공·재부팅 끝에 지워지는지(사용자 결정 D-136). 이 부분의 결함은 놓칠 수 있습니다.",
    "AI(규칙 밖 탐색관·기준 밖 검토)는 엉뚱한 신고도 합니다. 리허설(2026-12-12)에서 결함을 심지 않은 판의 의심(두 번 다 재현) 15건 중 5건을 사람이 잘못된 신고로 봤습니다(D-143). "
    "본 평가의 실제 수는 합격 기준 ② 줄과 기준 밖 의심 정확도 줄에 있습니다.",
    "'결함 없는 판'은 결함을 일부러 심지 않은 판이라는 뜻입니다. 리허설에서 원래 있던 진짜 결함 10개가 나왔고 고치지 않았으므로(D-143) 시험 문제판에도 들어 있습니다 "
    "(목록 docs/점검/결함_심지_않은_판_원래_결함_20261213.md). 이 판에서 사람이 진짜 결함으로 본 것은 ②에서 빼고 따로 셉니다.",
    "규칙마다 그 조건이 실제로 몇 번 일어났는지는 세지 않았습니다. 위반 0건 규칙 일부는 '확인함'이 아니라 '그 상황이 안 일어남'일 수 있고, 넓이는 조건 조합 표로만 봤습니다(사용자 결정 D-136).",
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
    out = {"arms": {}, "hard": {}, "clean_fa": [], "load": {}, "authors": {}, "v2": any(d.get("area") for d in allk.values()),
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


TIME_FILE = ROOT / "evaluation" / "results" / "이슈확인표_시간.yaml"   # {시작: "HH:MM", 끝: "HH:MM"} — 사용자가 적음


def criteria(plan: Path, more: list[Path]) -> dict:
    """실무 합격 기준(docs/고정/실무_합격기준.md, 결과 전에 고정, D-83) 판정. 잰 값이 없으면 '아직'."""
    import datetime as _dt
    import yaml
    res = report.build(plan, True, more)   # 고정 TC 7개 기준선이 필요(TC가 놓친 결함)
    arms, allk = res["arms"], res["defects_all"]
    den = [k for k, d in allk.items() if d.get("observable", True)]
    code, ai, tc = arms.get("code_only"), arms.get("ai_team"), arms.get("baseline_tc")
    found = lambda a, k: bool(a and k[0] in a["ran"] and a["defects"].get(k, {}).get("found_by"))
    out = {}
    # ① TC가 놓친 P1 기준 결함 중 두 방식 중 하나라도 다수결로 찾은 비율(AI 1번뿐인 사본은 AI 미호출만 셈)
    v2_run = any(d.get("area") for d in allk.values())
    # v2(D-109 '실제로 쓸 도구는 AI 호출'): ①은 'AI 호출'이 찾은 결함(사본마다 2번 중 1번 이상, D-137 — 예전엔 3번 중 2번)으로 셈. v1은 예전대로 두 방식 중 하나
    got_by = (lambda k: found(ai, k)) if v2_run else \
        (lambda k: found(code, k) or (ai and ai["tries"].get(k[0], 0) >= 3 and found(ai, k)))  # noqa: E731
    if tc:
        missed = [k for k in den if allk[k].get("layer") == "1층" and k[0] in tc["ran"] and not found(tc, k)
                  and (not v2_run or allk[k].get("area") == "v1")]
        got = [k for k in missed if got_by(k)]
        out["찾기"] = {"값": f"{len(got)}/{len(missed)}", "비율": round(len(got) / len(missed), 3) if missed else None, "선": 0.70}
    # ①-나(v2 본 평가, D-107): 고정 TC는 v2 기능을 아예 모르므로 TC 비교 없이, 심은 v2 기능 1층 결함 중 찾은 비율. 같은 70% 선
    if v2_run:
        pool = [k for k in den if allk[k].get("layer") == "1층" and allk[k].get("area") == "v2"]
        got2 = [k for k in pool if got_by(k)]
        # 기능 영역(v1/v2)을 못 정한 1층 결함은 ①-가·①-나 어디에도 안 들어감 → 수를 같이 적음(2026-12-06 보완: 예전엔 조용히 빠짐)
        no_area = sum(1 for k in den if allk[k].get("layer") == "1층" and allk[k].get("area") not in ("v1", "v2"))
        out["찾기 v2"] = {"값": f"{len(got2)}/{len(pool)}", "비율": round(len(got2) / len(pool), 3) if pool else None, "선": 0.70,
                        "영역 못 정함": no_area}
    # ② 고친 판 잘못된 신고 0건 + 신고 정확도(사람 판정 뒤) 80%
    human = yaml.safe_load(report.HUMAN.read_text(encoding="utf-8")) if report.HUMAN.exists() else None
    # 2026-12-12 사용자 결정(D-140, U-42 '둘 다 진짜면 ②에서 뺌'): 결함 없는 판의 규칙 카드 신고도 규칙 밖 의심과 같게 —
    # 사람이 '잘못된 신고'로 본 것만 ②에 셈, '진짜 결함'이면 빼고 추가 발견으로(결함 없는 판이 완전히 깨끗하지 않았다고 따로 적음),
    # 판정 전이면 판정 대기. 예전엔 진짜 버그여도 신고는 늘 잘못된 신고(분석 계획 5절 16)라 'AI 호출'(의심을 냄)에만 유리했음
    verdict_of = lambda run, i: (((human or {}).get(run) or {}).get(i) or {}).get("판정")  # noqa: E731
    fa_v = [verdict_of(c["run"], i) for a in arms.values() for c in a.get("clean_fa", []) for i in c.get("ids", [])]
    fa = sum(1 for v in fa_v if v == "잘못된 신고")
    fa_wait = sum(1 for v in fa_v if v not in ("잘못된 신고", "진짜 결함")) + \
        sum(max(0, c["false_alarms"] - len(c.get("ids", []))) for a in arms.values() for c in a.get("clean_fa", []))   # 신고 ID 없는 옛 결과는 대기
    fa_real = sum(1 for v in fa_v if v == "진짜 결함")
    # 2026-12-06 사용자 결정(D-124): 결함 없는 판에서 2번 중 2번 재현된 규칙 밖 의심도 ②의 잘못된 신고로 셈(D-119 엄격).
    # 2026-12-12 사용자 결정(D-138, '사람이 가린 것만'): 그중 사람이 '잘못된 신고'로 판정한 것만 셈. '진짜 결함'은 추가 발견으로 따로,
    # 판정 전인 것은 '판정 대기'(② 판정 보류). 같은 실행에서 같은 단계를 짚은 의심(두 AI 역할이 같은 것을 냄)은 한 번만 셈.
    # 정확도(심은 판의 신고)에는 여전히 안 넣고 아래 참고 줄로 따로 셈
    o_clean, o_wait, o_real = clean_suspects(arms, human)
    # 결함 없는 판 실행이 방식마다 하나라도 끝났는지(2026-12-06 보완: 예전엔 결함 없는 판 실행이 모두 실패해도 '0건'으로 통과했음)
    clean_runs = {x: len(a.get("clean_fa", [])) for x, a in (("AI 미호출", code), ("AI 호출", ai)) if a}
    # 채점 불가(재현 스크립트 실행 오류로 짝을 못 정함)는 정확도 분모에서 빼고 따로 셈(2026-12-05 C2의 뜻, 2026-12-06 보완)
    unsc = lambda r: r["status"].startswith("짝 불명")  # noqa: E731
    base_rows = [r for a in (code, ai) if a for r in a["rows"] if not r["status"].startswith("알려진") and r.get("kind") != "outside"]
    rows = [r for r in base_rows if not unsc(r)]
    is_ok = lambda r: r["status"] in ("찾음", "중복") or bool(human and ((human.get(r["run"]) or {}).get(r.get("issue")) or {}).get("판정") == "진짜 결함")  # noqa: E731
    ok = sum(1 for r in rows if is_ok(r))
    ai_rows = [r for r in (ai or {}).get("rows", []) if r in rows]
    out["헛경보"] = {"고친 판 잘못된 신고": fa + o_clean, "그중 규칙 밖 의심": o_clean, "규칙 밖 의심 판정 대기": o_wait,
                   "결함 없는 판 진짜 문제": o_real, "신고 판정 대기": fa_wait, "결함 없는 판 진짜 신고": fa_real, "정확도": round(ok / len(rows), 3) if rows else None,
                   "AI 호출만 정확도": round(sum(1 for r in ai_rows if is_ok(r)) / len(ai_rows), 3) if ai_rows else None,
                   "채점 불가": len(base_rows) - len(rows), "결함 없는 판 실행": clean_runs,
                   "사람 판정": "사람 판정 반영" if human else "사람 판정 전 값", "선": "0건·0.80"}
    # ② 참고(2026-12-05 점검 문제점 2): 기준 밖 의심(규칙 밖 탐색관·기준 밖 검토)은 위 정확도에 안 들어감 → 의심을 많이 내도
    # 정확도가 안 떨어지는 빈틈이 없게 따로 셈. 합격선은 바꾸지 않음(확정 기준), 결과표에 나란히 적음
    orows = [r for a in (code, ai) if a for r in a["rows"] if not r["status"].startswith("알려진") and r.get("kind") == "outside"]
    o_ok = sum(1 for r in orows if r["status"] in ("찾음", "중복"))
    o_real = sum(1 for r in orows if r["status"] not in ("찾음", "중복") and human and
                 ((human.get(r["run"]) or {}).get(r.get("issue")) or {}).get("판정") == "진짜 결함")
    out["기준 밖 정확도"] = {"정확도": round((o_ok + o_real) / len(orows), 3) if orows else None, "맞음": o_ok + o_real, "전체": len(orows),
                         "결함 없는 판 의심": sum(c.get("outside_repro2", 0) for a in arms.values() for c in a.get("clean_fa", [])), "사람 판정": "사람 판정 반영" if human else "사람 판정 전 값"}
    # ⑤ 심지 않았는데 찾은 진짜 결함(2026-12-06 사용자 '우리가 심지 않은 것도 찾는 게 목표', D-131). 심은 결함은 실력을 재는 자이고,
    # 이것이 실제로 얻는 것. 사람이 이슈 확인표에서 '진짜 결함'으로 본 것 중 심은 결함과 맞지 않은 신고·규칙 밖 의심·결함 없는 판 신고.
    # 같은 버그가 여러 실행에서 나와도 한 번만 셈: 이슈 확인표의 질문 번호(같은 규칙·같은 제목끼리 묶은 것)로 셈
    out["심지 않은 진짜 결함"] = unplanted(plan, more, arms, human)
    # ③ 이슈 확인표 한 건에 걸린 시간(평균, 분)
    t = yaml.safe_load(TIME_FILE.read_text(encoding="utf-8")) if TIME_FILE.exists() else None
    # 2026-12-12 사용자 결정(D-140, U-41 '둘 다 적고 합격은 질문 기준'): 사람이 실제로 판정한 단위는 질문(같은 것끼리 묶음)이라
    # 합격은 질문 하나당 시간으로 봄. 예전처럼 항목(질문을 풀어 낸 신고·의심 하나하나) 수로 나눈 값도 v1과 견주려고 같이 적음
    n_q = sum(len(v) for v in (human or {}).values())
    qs = {v.get("질문") for d in (human or {}).values() for v in (d or {}).values() if isinstance(v, dict) and v.get("질문") is not None}
    n_ask = len(qs) or n_q   # 질문 번호가 없는 옛 판정이면 항목 수
    if t and t.get("시작") and t.get("끝") and n_q:
        # 따옴표 없는 10:30을 YAML이 630(60진수)으로, 10:30:15는 37815(초)로 읽음(2026-12-13 감사). 하루 분(1440) 이상이면 초. 초는 버림
        hm = lambda v: (f"{v // 3600}:{v // 60 % 60:02d}" if v >= 1440 else f"{v // 60}:{v % 60:02d}") if isinstance(v, int) else ":".join(str(v).split(":")[:2])  # noqa: E731
        mins = (_dt.datetime.strptime(hm(t["끝"]), "%H:%M") - _dt.datetime.strptime(hm(t["시작"]), "%H:%M")).seconds / 60
        out["사람 부담"] = {"한 건 평균(분)": round(mins / n_ask, 2), "질문 수": n_ask, "항목당(분)": round(mins / n_q, 2), "이슈 수": n_q, "선": 3.0}
    # ④ AI 가치(v2, D-100): 주 비교 = 씨앗 1끼리 짝 비교(두 방식 모두 씨앗 1로 돌린 사본). 같은 씨앗 = 같은 공통 앞부분
    if ai and code:
        pair = sorted({v for v, s in ai["seed_ran"] if s == 1 and (v, 1) in code["seed_ran"]})
        kp = [k for k in den if k[0] in pair]
        out["AI 가치 짝"] = {"AI 호출": sum(k in ai["seed_found"].get(1, set()) for k in kp),
                           "AI 미호출": sum(k in code["seed_found"].get(1, set()) for k in kp), "사본": pair, "선": 1.2}
    # ④ 보조(v1 방식): 같은 조건 비교(두 방식 모두 3번 돌린 사본)에서 AI 호출이 20% 이상 더 찾음
    if ai and code:
        same = {v for v in ai["ran"] if ai["tries"].get(v, 0) >= 3 and code["tries"].get(v, 0) >= 3}
        ks = [k for k in den if k[0] in same]
        out["AI 가치"] = {"AI 호출": sum(found(ai, k) for k in ks), "AI 미호출": sum(found(code, k) for k in ks), "사본": sorted(same), "선": 1.2}
    return out


def clean_suspects(arms: dict, human: dict | None) -> tuple[int, int, int]:
    """결함 없는 판에서 2번 다 재현된 규칙 밖 의심 → (사람이 '잘못된 신고'로 본 것, 판정 대기, '진짜 결함'으로 본 것) (D-138).
    잘못된 신고는 실행마다 증거 단계가 겹치는 것끼리 묶어 한 번만 셈. 옛 결과(의심 ID 없음)는 재현 수를 모두 '판정 대기'로 둠."""
    false_n = wait = real = 0
    for a in arms.values():
        for c in a.get("clean_fa", []):
            sus = c.get("outside2")
            if sus is None:
                wait += c.get("outside_repro2", 0)
                continue
            verdict = lambda i: (((human or {}).get(c["run"]) or {}).get(i) or {}).get("판정")  # noqa: E731
            bad = []
            for s in sus:
                v = verdict(s["id"])
                if v == "잘못된 신고":
                    bad.append(set(s.get("ev") or []) or {s["id"]})
                elif v == "진짜 결함":
                    real += 1
                else:
                    wait += 1
            groups: list[set] = []
            for ev in bad:   # 증거 단계가 겹치는 의심끼리 한 묶음
                hit = [g for g in groups if g & ev]
                merged = set(ev).union(*hit) if hit else set(ev)
                groups = [g for g in groups if g not in hit] + [merged]
            false_n += len(groups)
    return false_n, wait, real


def unplanted(plan: Path, more: list[Path], arms: dict, human: dict | None) -> dict:
    """심지 않았는데 사람이 '진짜 결함'으로 본 것을 방식별로 셈(질문 번호 = 같은 버그 묶음). 판정 전이면 수 대신 '사람 판정 전'."""
    # 실행 → 방식: 결과표 안의 실행(신고·결함 없는 판)에서, 그리고 실행 목록이 있으면 거기서(신고 없이 규칙 밖 의심만 낸 실행까지)
    arm_of = {r["run"]: x for x, a in arms.items() for r in a.get("rows", [])}
    arm_of.update({c["run"]: x for x, a in arms.items() for c in a.get("clean_fa", [])})
    for p in [plan, *(more or [])]:
        if Path(p).exists():
            arm_of.update({j["run_id"]: j.get("arm") for j in json.loads(Path(p).read_text(encoding="utf-8")).get("jobs", []) if j.get("run_id")})
    hit = {(r["run"], r["issue"]) for a in arms.values() for r in a.get("rows", []) if r["status"] in ("찾음", "중복")}
    judged = lambda run, i: ((human or {}).get(run) or {}).get(i)  # noqa: E731
    pending = human is None or any(
        (r.get("defect") is None and not r["status"].startswith("알려진") and not judged(r["run"], r["issue"]))
        for x, a in arms.items() if x != "baseline_tc" for r in a.get("rows", [])) or any(
        not judged(c["run"], i) for a in arms.values() for c in a.get("clean_fa", [])
        for i in c.get("ids", []) + [s["id"] for s in c.get("outside2", [])])
    real, no_q = {"ai_team": set(), "code_only": set()}, 0
    for run, d in (human or {}).items():
        for i, v in (d or {}).items():
            if (run, i) in hit or not isinstance(v, dict) or v.get("판정") != "진짜 결함" or arm_of.get(run) not in real:
                continue
            real[arm_of[run]].add(v.get("질문") or f"{run}/{i}")   # 질문 번호가 없는 옛 판정은 신고마다 셈
            no_q += not v.get("질문")
    ai, code = real["ai_team"], real["code_only"]
    return {"AI 호출": len(ai), "AI 미호출": len(code), "둘 다": len(ai & code), "AI 호출만": len(ai - code),
            "AI 미호출만": len(code - ai), "전체": len(ai | code), "사람 판정": "사람 판정 전" if pending else "사람 판정 반영",
            "질문 번호 없음": no_q}


def unplanted_lines(c: dict) -> list[str]:
    """결과 보고서 맨 위 줄: 심지 않았는데 찾은 진짜 결함(이 팀이 실제로 얻는 것)."""
    u = c.get("심지 않은 진짜 결함")
    L = ["## 심지 않았는데 찾은 진짜 결함(이 팀이 실제로 얻는 것)", "",
         "- 심은 결함(아래 합격 기준)은 실력을 재는 자이고, 이 수가 실제로 얻는 것입니다. 시험 문제판·결함 없는 판에서 나온 신고 중 "
         "심은 결함과 맞지 않았는데 사람이 이슈 확인표에서 '진짜 결함'으로 본 것입니다. 같은 버그가 여러 실행에서 나와도 한 번만 셉니다(이슈 확인표의 질문 하나 = 하나)."]
    if not u:
        return L + ["- 아직 셀 수 없음", ""]
    if u["사람 판정"] != "사람 판정 반영":
        return L + ["- 아직 사람 판정 전(이슈 확인표를 다 적은 뒤에 셈)", ""]
    L.append(f"- **모두 {u['전체']}개** — 'AI 호출'이 찾은 것 {u['AI 호출']}개, 'AI 미호출'이 찾은 것 {u['AI 미호출']}개 "
             f"(둘 다 {u['둘 다']} · AI 호출만 {u['AI 호출만']} · AI 미호출만 {u['AI 미호출만']})")
    if u.get("질문 번호 없음"):
        L.append(f"- 그중 {u['질문 번호 없음']}건은 질문 번호가 없는 옛 판정이라 신고마다 셈(같은 버그를 두 번 셌을 수 있음)")
    if c.get("찾기 v2"):
        L.append("- 'AI 호출'은 사본마다 2번, 'AI 미호출'은 1번 돌렸으므로 두 수를 같은 조건의 비교로 읽지 않습니다(D-109: 'AI 호출'이 실제로 쓸 도구, 'AI 미호출'은 대조군).")
    return L + [""]


def criteria_lines(c: dict) -> list[str]:
    mark = lambda ok: "✅ 넘음" if ok else "❌ 못 넘음"
    doc = "docs/고정/v2_합격기준.md" if c.get("찾기 v2") else "docs/고정/실무_합격기준.md"   # v2 본 평가는 v2 확정본(D-108)
    L = [f"## 실무 합격 기준 판정(`{doc}`, 결과 전에 고정)", "",
         "| 기준 | 합격선 | 잰 값 | 판정 |", "|---|---|---|---|"]
    f = c.get("찾기")
    f2 = c.get("찾기 v2")
    lab1 = "①-가 TC가 놓친 v1 기능 결함을 찾음" if f2 else "① TC가 놓친 P1 기준 결함을 찾음"
    L.append(f"| {lab1} | 70% 이상 | {f['값']} ({100 * f['비율']:.0f}%) | {mark(f['비율'] >= f['선'])} |" if f and f["비율"] is not None
             else f"| {lab1} | 70% 이상 | 아직(TC 기준선 없음) | - |")
    if f2:
        L.append(f"| ①-나 v2 기능 결함을 찾음(고정 TC는 v2 기능을 몰라 비교 없음) | 70% 이상 | {f2['값']} ({100 * f2['비율']:.0f}%) | {mark(f2['비율'] >= f2['선'])} |"
                 if f2["비율"] is not None else "| ①-나 v2 기능 결함을 찾음 | 70% 이상 | 아직 | - |")
    if f2 and f2.get("영역 못 정함"):
        L.append(f"| (참고) 기능 영역을 못 정해 ①-가·①-나 어디에도 안 든 1층 결함 | - | {f2['영역 못 정함']}개 | - |")
    h = c["헛경보"]
    acc_ok = h["정확도"] is not None and h["정확도"] >= 0.80
    acc_txt = "-" if h["정확도"] is None else f"{100 * h['정확도']:.0f}%"
    o_note = (f"(그중 규칙 밖 의심 {h['그중 규칙 밖 의심']}건)" if h.get("그중 규칙 밖 의심") else "") + \
        (f"(규칙 밖 의심 {h['규칙 밖 의심 판정 대기']}건 사람 판정 대기)" if h.get("규칙 밖 의심 판정 대기") else "") + \
        (f"(사람이 진짜 문제로 본 규칙 밖 의심 {h['결함 없는 판 진짜 문제']}건은 추가 발견으로 따로)" if h.get("결함 없는 판 진짜 문제") else "") + \
        (f"(신고 {h['신고 판정 대기']}건 사람 판정 대기)" if h.get("신고 판정 대기") else "") + \
        (f"(사람이 진짜 버그로 본 신고 {h['결함 없는 판 진짜 신고']}건은 빼고 추가 발견으로 — 결함 없는 판이 완전히 깨끗하지 않았음)"
         if h.get("결함 없는 판 진짜 신고") else "")
    cr = h.get("결함 없는 판 실행") or {}
    missing = [x for x, n in cr.items() if not n]
    fa_ok = h["고친 판 잘못된 신고"] == 0 and not missing
    extra = (f" · AI 호출만 {100 * h['AI 호출만 정확도']:.0f}%" if h.get("AI 호출만 정확도") is not None else "") +         (f" · 채점 불가 {h['채점 불가']}건(분모에서 뺌)" if h.get("채점 불가") else "")
    if missing:
        L.append(f"| ② 고친 판 잘못된 신고 · 신고 정확도 | 0건 · 80% 이상 | 아직 — 결함 없는 판 실행이 끝나지 않음({', '.join(missing)}) · "
                 f"{acc_txt}{extra} | - |")
    elif h["사람 판정"] != "사람 판정 반영" or h.get("규칙 밖 의심 판정 대기") or h.get("신고 판정 대기"):
        L.append(f"| ② 고친 판 잘못된 신고 · 신고 정확도 | 0건 · 80% 이상 | {h['고친 판 잘못된 신고']}건{o_note} · {acc_txt}{extra}"
                 f"(사람 판정 전 값) | {'판정 전' if h['고친 판 잘못된 신고'] == 0 else mark(False)} |")
    else:
        L.append(f"| ② 고친 판 잘못된 신고 · 신고 정확도 | 0건 · 80% 이상 | {h['고친 판 잘못된 신고']}건{o_note} · {acc_txt}{extra}({h['사람 판정']}) | "
                 f"{mark(fa_ok and acc_ok)} |")
    o = c.get("기준 밖 정확도")
    if o:   # 합격 판정에 안 씀(참고 줄, 2026-12-05)
        L.append(f"| (참고) 기준 밖 의심 정확도 — 합격 판정에 안 씀 | - | " +
                 (f"{o['맞음']}/{o['전체']}({100 * o['정확도']:.0f}%, {o['사람 판정']})" if o["정확도"] is not None else "의심 없음") +
                 f" · 결함 없는 판 의심 {o['결함 없는 판 의심']}건(그중 사람이 잘못된 신고로 본 것만 ②에 셈, D-138) | - |")
    p = c.get("사람 부담")
    L.append(f"| ③ 이슈 하나 확인 시간(평균, 질문 기준 D-140) | 3분 이내 | 질문당 {p['한 건 평균(분)']}분(질문 {p.get('질문 수', p['이슈 수'])}개)"
             f" · 참고: 항목당 {p.get('항목당(분)', p['한 건 평균(분)'])}분({p['이슈 수']}건) | {mark(p['한 건 평균(분)'] <= p['선'])} |" if p
             else "| ③ 이슈 하나 확인 시간(평균) | 3분 이내 | 아직(이슈 확인표 시간 기록 전) | - |")
    # 2026-12-12 검수: 결함 없는 판 규칙 밖 의심이 사람 판정 전이면 ②는 '판정 전'이므로 실무 합격도 내지 않음
    # (D-138 고침 뒤 ② 칸은 '판정 전'인데 이 줄만 '✅ 합격'으로 나왔음)
    whole = all([f and f["비율"] is not None and f["비율"] >= 0.70, (not f2) or (f2["비율"] is not None and f2["비율"] >= 0.70),
                 fa_ok and acc_ok and h["사람 판정"] == "사람 판정 반영" and not h.get("규칙 밖 의심 판정 대기") and not h.get("신고 판정 대기"),
                 p and p["한 건 평균(분)"] <= 3.0])
    ap = c.get("AI 가치 짝")
    if ap:
        okp = (ap["AI 호출"] >= ap["AI 미호출"] * ap["선"]) if ap["AI 미호출"] > 0 else ap["AI 호출"] > 0
        L.append(f"| ④ AI 가치(따로, 주 비교): 씨앗 1끼리 짝 비교에서 20% 이상 더 찾음 | 1.2배 | AI 호출 {ap['AI 호출']} · AI 미호출 {ap['AI 미호출']}"
                 f"({', '.join(ap['사본']) or '짝 사본 없음'}) | {mark(okp) if ap['사본'] else '-'} |")
    a = c.get("AI 가치")
    if a:
        ok4 = (a["AI 호출"] >= a["AI 미호출"] * a["선"]) if a["AI 미호출"] > 0 else a["AI 호출"] > 0
        L.append(f"| ④ 보조: 같은 조건 비교(3번 대 3번)에서 20% 이상 더 찾음 | 1.2배 | AI 호출 {a['AI 호출']} · AI 미호출 {a['AI 미호출']}"
                 f"({', '.join(a['사본']) or '같은 조건 사본 없음'}) | {mark(ok4) if a['사본'] else '-'} |")
    L += ["", f"- **실무 합격(①{'(가·나)' if f2 else ''}②③ 모두)**: {'✅ 합격' if whole else '❌ 아직 아님(위 표의 ❌·아직 칸)'}. ④는 따로 판정하며, 못 넘으면 'AI 없이도 충분'을 결과로 적습니다.", ""]
    return L


def render(b: dict, plan_name: str) -> str:
    an = report.ARM
    L = ["# 결과 보고서 — 자율 결함 탐색팀 본 평가", "",
         f"> 계획 `{plan_name}`의 실행으로 만든 요약입니다. 자세한 표는 `evaluation/results/{Path(plan_name).stem}.md`, "
         f"셈 규칙은 `docs/고정/{'분석계획_v2판.md' if b.get('v2') else '분석계획_v2.md'}`.",
         "> 모든 숫자는 실행 기록에서 코드가 뽑았습니다. AI 사용량은 API 환산 추정이며 실제 청구가 아닙니다(구독으로 실행).", "",
         "## 이 결과로 말할 수 있는 범위", ""] + [f"- {x}" for x in (SCOPE_V2 if b.get("v2") else SCOPE)] + ["", "## 읽는 법", ""] + [f"- {x}" for x in READING] + [""]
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
    L += ["", ("- v2 본 평가: '탐색 중 AI 호출'은 사본마다 2번 돌려 **1번 이상 찾은 결함**을 세고(D-137), '탐색 중 AI 미호출'은 사본마다 1번입니다. "
               "그래서 위 표의 두 방식은 기회 수가 다릅니다 — 같은 조건 비교는 씨앗 1끼리 짝 비교(합격 기준 ④)와 씨앗별 찾은 수로 봅니다." if b.get("v2") else
               "- '탐색 중 AI 미호출'은 사본마다 3번 돌려 **2번 이상 찾은 결함만** 셉니다(다수결)."),
          "- 95% 구간은 참고용입니다(결함끼리 서로 상관없다는 가정, 상관은 반영 안 함). 주 결과는 위 사본별 표입니다.", "",
          "## 2. 사람이 찾기 어려운 결함(어려운 시험 문제)", "",
          "- 어려운 결함 = 지금 방식(조건 2개 조합)으로는 고친 판과 차이가 안 보이도록 출제 때 걸러 받은 결함(D-51).", ""]
    L += [f"- {an.get(arm, arm)}: {h[0]}/{h[1]}" for arm, h in b["hard"].items() if h[1]] or ["- 어려운 결함 없음: 어렵게 노려 낸 결함 20개가 모두 짧은 체계적 시험에 보여, 어려운 사본을 따로 두지 않고 그 결함들을 보통 결함으로 씀(D-151)"]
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
    else:   # 클라우드는 사람 검토표를 받지 않음(정답 저장소에 올리지 않음, 2026-12-13 D-145) — '검토 안 함'으로 읽히지 않게
        L += ["", "## 사람의 시험 문제 검토(본 평가 전)", "", "- 검토 기록이 이 보고서를 만든 곳에 없음(클라우드 보고서는 검토 기록 없이 만듦, 집에서 다시 만들면 붙음)"]
    n = 5
    if len(b["authors"]) > 1:
        L += ["", "## 5. 출제 모델별 결함 수(찾은 비율은 결과표)", ""]
        L += [f"- {au}: 결함 {cnt}개" for au, cnt in sorted(b["authors"].items())]
        n = 6
    L += ["", f"## {n}. 한계", ""] + [f"- {x}" for x in (LIMITS_V2 if b.get("v2") else LIMITS)]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    args = argv or sys.argv[1:]
    plan, more = _plans(args)
    b = build(plan, more)
    try:
        b["criteria"] = criteria(plan, more)
        crit = unplanted_lines(b["criteria"]) + criteria_lines(b["criteria"])
    except Exception as e:  # noqa: BLE001 — 판정 실패가 보고서 전체를 막지 않게
        crit = ["## 실무 합격 기준 판정", "", f"- 판정을 만들지 못함: {type(e).__name__}: {e}", ""]
    text = render(b, plan.name)
    i = text.find("## 1. ")
    text = text[:i] + "\n".join(crit) + "\n" + text[i:] if i >= 0 else text + "\n".join(crit)
    out = ROOT / "docs" / "결과_보고서.md"
    out.write_text(text, encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(b, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"결과 보고서 → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
