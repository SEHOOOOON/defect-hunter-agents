"""탐색 루프(PLAN 6-2, D-11, D-35)와 의미 판정 흐름(6-4).

- 비교군 'AI 팀'은 첫 바퀴에 비교군 '코드만'과 같은 체계적 차터 한 바퀴를 쓰고, 남은 예산을 탐색 설계관(AI)이 라운드마다 정합니다(D-35).
  예산·감지기·재현이 같으므로, 두 비교군의 차이가 곧 'AI가 고른 차터'의 몫입니다.
- 멈춤: 예산을 다 씀, 두 라운드 연속 새로 채운 칸 없음, 라운드 상한.
- 탐색 설계관에게는 제품 소스·SRS 원문·정상판을 주지 않습니다. 동작 목록, 승인된 규칙 요약, 라운드 요약만 줍니다.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import jsonschema
import yaml

from hunter import charters as charter_lib
from hunter import charters_v2, claude_runner, engine, patrol, probes, semantic
from hunter.explore import ALL_CELLS, UNREACHABLE, Explorer

ROOT = Path(__file__).resolve().parents[1]
DESIGNER_PROMPT = ROOT / "agents" / "explore_designer.md"
DESIGNER_PROMPT_V2 = ROOT / "agents" / "explore_designer_v2.md"  # v2 판(2026-12-01): v2 동작·v2 비교 틀
JUDGE_PROMPT = ROOT / "agents" / "semantic_judge.md"


def action_doc(v2: bool = False) -> str:
    """동작 목록 문서에서 사용자 동작·준비 동작·실행 오류 절만 잘라 줍니다(화면 요소 목록과 제외 범위는 뺌). v2 판이면 v2 동작 목록을 붙임."""
    text = (ROOT / "docs/계약/01_동작목록.md").read_text(encoding="utf-8").split("## 차터 형식")[0]
    if v2:
        text += "\n" + (ROOT / "docs/계약/01_동작목록_v2.md").read_text(encoding="utf-8")
    return text


def answers_for(target) -> list[dict]:
    """AI에게 줄 사용자 해석: v1 답변 + (v2 판이면) 규칙 카드 v2 답변(2026-12-03 전체 검수 A3: v2 해석이 안 갔음).
    v2 답변 파일은 {번호: {about, 답, ...}} 꼴이라 v1 꼴({q, about, answer})로 맞춤. 번호 앞에 'v2-'."""
    out = list(yaml.safe_load((ROOT / "rules/답변.yaml").read_text(encoding="utf-8")) or [])
    if target is not None and engine.is_v2(str(target)):
        for k, v in (yaml.safe_load((ROOT / "rules/v2/답변.yaml").read_text(encoding="utf-8")) or {}).items():
            if not isinstance(v, dict):
                continue
            extra = [str(x) for x, y in v.items() if x not in ("about", "답", "바꿈") and y is None]   # 쉼표 때문에 열쇠로 갈라진 답의 뒷부분
            out.append({"q": f"v2-{k}", "about": v.get("about", ""), "answer": ", ".join([str(v.get("답", ""))] + extra)})
    return out


def designer_files(target) -> tuple[Path, Path]:
    """(지침, 출력 스키마): v2 판이면 v2 것."""
    if engine.is_v2(str(target)):
        return DESIGNER_PROMPT_V2, ROOT / "docs/계약/schemas/charter_v2.schema.json"
    return DESIGNER_PROMPT, ROOT / "docs/계약/schemas/charter.schema.json"


def rule_summary(rules: list[dict]) -> str:
    L = []
    for r in rules:
        if r["template"] == "exclusion":
            continue
        p = r["params"]
        what = p.get("question") or p.get("rule") or p.get("condition") or p.get("expect") or p.get("compare") or \
            p.get("meaning") or p.get("must_include") or p.get("must_contain") or ""
        if not what:   # v2 카드는 설명 칸 이름이 여러 가지(2026-12-03 전체 검수 A4: 135줄 중 52줄이 번호만 나갔음)
            what = " · ".join(f"{k} {v}" for k, v in p.items() if k not in ("fields", "field", "when", "trigger") and v not in (None, "", []))[:160]
        when = p.get("when") or p.get("trigger") or ""
        fields = p.get("fields") or p.get("field") or ""
        L.append(f"- {r['id']} ({r['source']}, {r['layer']}, {r['template']}) 대상 {fields} {('· 조건 ' + str(when)) if when else ''} {('· ' + str(what)) if what else ''}".strip())
    return "\n".join(L)


def designer_input(ex: Explorer, rules: list[dict], round_no: int, budget_left: int, prefix: str, more: dict | None = None) -> str:
    """more: 피드백(D-184, patrol.feedback). 없으면 입력이 예전과 글자까지 같음."""
    s = ex.summary()
    cov = ex.coverage()
    v2 = engine.is_v2(str(ex.target))
    body = {
        "라운드": round_no, "남은 예산(동작 수)": budget_left, "차터 ID 접두어": prefix,
        "조건 조합 표": {"채운 칸": s["cells_filled"], "빈칸(도달 가능)": [c for c in cov["empty_cells"] if c not in UNREACHABLE],
                     "도달 불가 칸": "끊김 조건 칸 36개(끊긴 동안 패널이 비활성이라 적용 불가, SRS 차단 방식). 채우려 하지 말 것",
                     "적게 채운 칸(1~2번)": [c for c, n in cov["cell_counts"].items() if n <= 2]},
        "단서": s["hints"], "지금까지 나온 결함 후보(규칙·필드·동작)": s["candidates"],
        "보류 목록에 걸린 위반 수": dict(ex.held), "실행 오류 수": s["exec_errors"],
        "실행 오류 예": [e["error"] for e in ex.exec_errors[-5:]],
        "지난 차터(최근 10개)": s["charters"],
        "지난 관계 가설(되풀이하지 말 것)": [{k: r.get(k) for k in ("relation_id", "hypothesis", "result")} for r in ex.relations[-10:]],
        **(more or {}),
    }
    rs = rule_summary(rules) + (("\n" + rule_summary(engine.rules_v2())) if v2 else "")
    v2cells = ("\n\nv2 칸 이름: 'v2 기능×조건' (v2 기능: " + "·".join(charters_v2.FEATURES) + ", 조건: " + "·".join(charters_v2.CONDS) + ")") if v2 else ""
    return ("## 동작 목록\n\n" + action_doc(v2) + "\n## 승인된 규칙 요약(판정은 감지기가 함)\n\n" + rs +
            "\n\n## 조건 조합 표의 칸 이름 형식\n\n'요청×조건' (요청: 전원·모드·온도·풍량·잠금·변경 없음, 조건: 기본·잠금·오류·VIEWER·끊김·복수·화씨와 그 두 개 조합) "
            "그리고 그 밖의 전이 칸: " + ", ".join(ALL_CELLS[-8:]) + v2cells +
            "\n\n## 라운드 요약\n\n```json\n" + json.dumps(body, ensure_ascii=False, indent=1) + "\n```\n")


def common_prefix(seed: int, target=None) -> list[dict]:
    """두 방식 공통 앞부분의 차터(D-51·D-54): 조건 2개 조합 한 바퀴 + 조건 3개 조합 한 바퀴 + 상태가 섞인 복수 선택 한 바퀴
    + AI가 뽑은 시험 축(rules/시험축.yaml)을 3개씩 덮는 조합(파일이 있을 때).
    v2 판이면 맨 앞에 'v2 기능 16 × 조건 9' 한 바퀴와 v2 순서 시험을 둠(예산이 모자라도 v2 기능은 먼저 덮음, 2026-12-01)."""
    from hunter import input_model
    if target is not None and engine.is_v2(str(target)):
        # v2(2026-12-02 사용자 결정 D-109 'AI 호출이 주인공'): v1 조건 3개 조합(약 1,500동작)을 빼 AI가 방향을 고를 몫을 늘림.
        # 2026-12-05 사용자 결정 D-119 'AI 몫 50% 이상': 시험 축 조합을 축 3개씩(약 2,260동작) → 2개씩(약 530동작) 덮기로 줄임.
        # 7,000 중 코드 약 4,700(67%) → 약 3,000(43%), AI 약 2,300 → 약 4,000(57%). 두 방식이 똑같이 줄이므로 비교 공정성은 그대로
        # ('AI 미호출'은 줄어든 만큼 무작위 길게 누르기가 늘어남). v1 기능은 조건 2개 조합·섞인 상태·시험 축 2개씩 조합으로 여전히 시험
        from hunter import charters_v2
        return (charters_v2.systematic(seed) + charters_v2.sequences(seed) + charter_lib.systematic(seed, rounds=1)
                + probes.mixed(seed) + input_model.charters(seed=seed, t=2))
    v1 = charter_lib.systematic(seed, rounds=1) + probes.three_way(seed) + probes.mixed(seed) + input_model.charters(seed=seed)
    return v1


def probe_battery(seed: int, target=None) -> list[dict]:
    """두 방식 공통 비교 틀 묶음. v2 판이면 v2 비교 틀(API와 화면, 빠른 전원과 골라 적용 등)을 더함."""
    out = probes.battery(seed)
    if target is not None and engine.is_v2(str(target)):
        from hunter import charters_v2
        out = charters_v2.battery(seed) + out
    return out


# 2026-11-29(D-77): 둘째 설계관 라운드부터는 남은 예산이 이보다 적으면 AI를 다시 부르지 않음. 7,000동작 실행 3번에서
# 남은 112·22·5·9·2동작에 설계관을 불러 한 번에 17동작 이하만 썼음(호출 1번 ≈ API 환산 $0.2, 실제 청구 아님, 몇 분) →
# 본 평가 9번이면 열 번 넘게 거의 헛호출. 남기는 예산은 50동작 미만(0.7% 미만)이고 원장에 실제 누른 수가 남음
MIN_LEFT_FOR_DESIGNER = 50


def ai_rounds(ex: Explorer, rules: list[dict], budget: int, max_rounds: int, log, seed: int = 0,
              base: list[dict] | None = None, probes_first: list[dict] | None = None, free: bool = True,
              reach=None, wide: bool = False, feedback: bool = False, goal: bool = False) -> tuple[list, list, str]:
    """(AI 호출 기록, 라운드 기록, 멈춘 이유). base는 첫 라운드 차터(기본: 체계적 한 바퀴, 시험에서만 바꿈).
    v2 판이면 AI 몫을 탐색 설계관(규칙 기반)과 규칙 밖 탐색관(규칙 없이, D-117)이 반씩 씀: 라운드마다 지금까지 덜 누른 쪽을 부름.
    reach(patrol.watcher)·wide·feedback·goal은 균형 순찰(D-184)이고 기본은 꺼짐 = 예전과 같음.
    규칙 밖 탐색관 객체는 ex.free에 남겨 실행 끝에 마지막 검토·재현을 함(hunter/run.py)."""
    calls, rounds = [], []
    from hunter import free_hunt
    fh = free_hunt.FreeHunter(ex, log) if free and engine.is_v2(str(ex.target)) else None
    ex.free = fh
    t_start = time.time()   # 공통 앞부분부터 잼(동작당 걸린 초 어림, 2026-12-06)
    used = {"designer": 0, "free": 0}
    prompt, schema_path = designer_files(ex.target)
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    base = base if base is not None else common_prefix(seed, ex.target)
    CELLS = ex.all_cells()
    before = sum(1 for c in CELLS if ex.cells[c])
    ex.run_charters(base)
    filled = sum(1 for c in CELLS if ex.cells[c])
    rounds.append({"round": 1, "source": "공통 앞부분(코드)", "charters": len(base), "actions": ex.n_actions,
                   "new_cells": filled - before})
    log(f"  1회차(프로그램이 정한 조합, 조건 2개·3개): 탐색 계획 {len(base)}개, 누르기 {ex.n_actions}번, 해 본 조합 {filled}/{len(CELLS)}칸")
    if probes_first:
        n0, r0 = ex.n_actions, len(ex.relations)
        ex.run_relations(probes_first)
        rr = ex.relations[r0:]
        log(f"  비교 틀 묶음(프로그램): {len(rr)}개(어긋남 {sum(x.get('result') == '어긋남' for x in rr)}) · 누르기 {ex.n_actions - n0}번")
    if wide:
        n0 = ex.n_actions
        rounds.append({"round": 1, "source": "넓게(코드)", "charters": 0, "used": patrol.wide(ex, reach, seed, log), "actions": ex.n_actions - n0})
    if goal:
        n0 = ex.n_actions
        gcalls, gres = patrol.goals(ex, reach, int(patrol.SHARE["목적지"] * budget), log)
        calls += gcalls
        rounds.append({"round": 1, "source": "목적지 계획관", "charters": 0, "actions": ex.n_actions - n0, **gres})
        if gres["failed"]:   # 탐색에 쓰는 호출의 실패는 실행 실패(분석 계획 v2 4절) → AI를 더 부르지 않음
            return calls, rounds, "목적지 계획관 호출 실패(이 실행은 실패로 셈 — AI를 더 부르지 않음)"
    old = ex.tape.rest() if ex.tape else []   # AI 답이 저장되지 않은 끊긴 기록: 냈던 탐색 계획을 그대로 쓰고, 남은 예산만 AI가 새로 정함
    if old:
        n0 = ex.n_actions
        ex.run_charters(old)
        rounds.append({"round": 1, "source": "끊기기 전 기록", "charters": len(old), "actions": ex.n_actions - n0})
        log(f"  끊기기 전 기록을 이어 씀: 탐색 계획 {len(old)}개 · 누르기 {ex.n_actions - n0}번")
    free_cap = int(patrol.SHARE["자유"] * budget) if goal else budget
    last_trace: list[dict] = []   # 바로 앞 탐색 설계관 라운드에서 실제로 돈 것
    no_new = 0
    stopped = "라운드 상한"
    # 2026-12-06 보완(탐색·AI 점검): 탐색에 쓰는 호출이 (다시 부른 뒤에도) 실패하면 그 실행은 이미 '실패'(분석 계획 v2 4절)이므로
    # AI를 더 부르지 않고 바로 끝냄(사용량 아낌). 예전엔 규칙 밖 탐색관이 실패하면 매 라운드 같은 호출만 되풀이했음.
    # 호출은 성공했는데 계획을 비우거나 거의 안 낸 것은 연달아 2번일 때만 그만둠(예전엔 한 번이면 그만둠)
    d_empty = f_low = 0
    t_loop = t_start
    for r in range(2, max_rounds + 1):
        if ex.stopped:  # 판을 연달아 열지 못함 등(2026-11-29): AI를 더 부르지 않음
            stopped = ex.stopped
            break
        if claude_runner.STOPPED:  # 구독 한도로 AI를 멈춤(2026-12-06, D-126): 남은 라운드를 돌지 않고 끝냄 → 실행 '실패' → 클라우드가 초기화 뒤 다시
            stopped = f"구독 한도로 AI 멈춤({claude_runner.STOPPED[:80]})"
            break
        left = budget - ex.n_actions
        # 구독 한도 때 기다릴지 정할 '남은 일' 어림(동작당 걸린 초는 AI 부르는 시간 포함, 2026-12-06 보완)
        claude_runner.set_remaining(left, (time.time() - t_loop) / max(1, ex.n_actions))
        if left <= 0:
            stopped = "예산 다 씀"
            break
        if r > 2 and left < MIN_LEFT_FOR_DESIGNER:
            stopped = f"예산 다 씀(남은 {left}동작은 탐색 설계관을 다시 부르기엔 적음)"
            break
        if fh is not None and not fh.exhausted and used["free"] < min(used["designer"], free_cap):
            # 규칙 밖 탐색관 라운드(D-117): 아직 안 본 화면 변화 묶음 검토(공통 앞부분 포함 모든 단계) + 자기 탐색 계획
            n0, d0, k0 = ex.n_actions, len(ex.dropped), len(fh.kept)
            share = max(MIN_LEFT_FOR_DESIGNER, min(left, used["designer"] - used["free"] + 100, free_cap - used["free"]))
            chs = fh.review(r, f"요청함 — 차터 ID 접두어 CH-F{r}, 이번에 쓸 동작 약 {share}번(남은 예산 {left})")
            calls += fh.calls[fh.taken:]
            fh.taken = len(fh.calls)
            ex.run_charters(chs)
            got = ex.n_actions - n0
            used["free"] += got
            fh.actions += got
            f_low = f_low + 1 if (got < 10 and not fh.last_failed) else 0   # 호출 실패는 '할 일 없음'이 아님(2026-12-05 A4)
            if f_low >= 2:
                fh.exhausted = True   # 두 번 연달아 누를 계획을 거의 안 냄 → 다시 안 부름(남은 몫은 탐색 설계관이 씀)
            if fh.last_failed:
                rounds.append({"round": r, "source": "규칙 밖 탐색관", "charters": 0, "actions": got, "failed": True})
                stopped = "규칙 밖 탐색관 호출 실패(이 실행은 실패로 셈 — AI를 더 부르지 않음)"
                log(f"  {r}회차(AI 규칙 밖 탐색관): 호출 실패 → AI를 더 부르지 않고 끝냄")
                break
            rounds.append({"round": r, "source": "규칙 밖 탐색관", "charters": len(chs), "actions": got,
                           "dropped_steps": len(ex.dropped) - d0, "suspicions": len(fh.kept) - k0, "map_groups_total": len(fh.shown),
                           "goals": [c.get("goal", "") for c in chs]})
            log(f"  {r}회차(AI 규칙 밖 탐색관): 화면 변화 묶음 누계 {len(fh.shown)}개 검토 · 의심 {len(fh.kept) - k0}개 · 탐색 계획 {len(chs)}개 · "
                f"누르기 {got}번 · 목록 밖이라 버린 동작 {len(ex.dropped) - d0}개 · 결함 같은 곳 누계 {len(ex.candidates)}군데")
            continue
        more = patrol.feedback(reach, last_trace) if feedback else None
        out, clog = claude_runner.call("탐색 설계관", prompt, designer_input(ex, rules, r, left, f"CH-A{r}", more),
                                       schema, max_turns=2)
        calls += clog["calls"]
        chs = out.get("charters") if isinstance(out, dict) else None
        if out is None:   # 호출 실패(다시 부른 뒤에도) → 실행은 이미 '실패'. 더 부르지 않음
            stopped = (f"구독 한도로 AI 멈춤({claude_runner.STOPPED[:80]})" if claude_runner.STOPPED
                       else "탐색 설계관 응답 없음(호출 실패)")
            break
        if not isinstance(chs, list) or not chs:   # 호출은 됐는데 계획이 비었음 → 한 번은 다시 부름, 연달아 2번이면 끝
            d_empty += 1
            rounds.append({"round": r, "source": "탐색 설계관", "charters": 0, "actions": 0, "empty": True})
            if d_empty >= 2:
                stopped = "탐색 설계관이 연달아 2번 빈 계획을 냄"
                break
            continue
        d_empty = 0
        try:
            jsonschema.validate(out, schema)
            schema_ok = True
        except jsonschema.ValidationError as e:
            schema_ok = False  # 멈추지 않음: 목록 밖 동작·인자는 실행기의 차터 검사가 버림
            log(f"    탐색 설계관 출력이 스키마와 다름(목록 밖 단계는 버리고 실행): {str(e).splitlines()[0][:100]}")
        chs = [c for c in chs if isinstance(c, dict) and isinstance(c.get("steps"), list)]
        before = sum(1 for c in CELLS if ex.cells[c])
        n0, d0, r0, tr0 = ex.n_actions, len(ex.dropped), len(ex.relations), len(ex.trace)
        ex.run_charters(chs)
        last_trace = ex.trace[tr0:]
        ex.run_relations(out.get("relations") or [])  # 관계 가설(D-41)
        fams = [x for x in (out.get("families") or []) if isinstance(x, dict)][:6]  # 위험 가설을 코드가 펼침(D-51)
        frnd = __import__("random").Random(seed * 100 + r)
        fam_log = []
        for fam in fams:
            try:
                fch, frel = probes.expand_family(fam, frnd, f"FA{r}-{fam.get('family_id', 'F')}")
            except Exception as e:  # noqa: BLE001 — AI가 낸 위험 가설 하나가 잘못돼도 실행 전체를 멈추지 않음(2026-12-03 AI 확인용 시험이 찾음)
                ex.dropped.append(f"위험 가설 {fam.get('family_id')}({fam.get('template')}) 펼치기 실패: {type(e).__name__}: {str(e)[:60]}")
                fam_log.append({"family_id": fam.get("family_id"), "template": fam.get("template"), "hypothesis": fam.get("hypothesis"),
                                "charters": 0, "relations": 0, "error": f"{type(e).__name__}"})
                continue
            ex.run_charters(fch)
            ex.run_relations(frel)
            fam_log.append({"family_id": fam.get("family_id"), "template": fam.get("template"), "hypothesis": fam.get("hypothesis"),
                            "charters": len(fch), "relations": len(frel)})
        filled = sum(1 for c in CELLS if ex.cells[c])
        used["designer"] += ex.n_actions - n0
        rounds.append({"round": r, "source": "탐색 설계관", "charters": len(chs), "actions": ex.n_actions - n0,
                       "dropped_steps": len(ex.dropped) - d0, "new_cells": filled - before, "schema_ok": schema_ok,
                       "relations": [{k: x.get(k) for k in ("relation_id", "hypothesis", "result")} for x in ex.relations[r0:]],
                       "goals": [c.get("goal", "") for c in chs], "families": fam_log})
        rr = ex.relations[r0:]
        log(f"  {r}회차(AI 탐색 설계관): 탐색 계획 {len(chs)}개 · 관계 가설 {len(rr)}개(어긋남 {sum(x.get('result') == '어긋남' for x in rr)}) · "
            f"위험 가설 {len(fam_log)}개(펼친 시험 {sum(x['charters'] + x['relations'] for x in fam_log)}개) · 누르기 {ex.n_actions - n0}번 · 목록 밖이라 버린 동작 {len(ex.dropped) - d0}개 · 새로 해 본 조합 {filled - before}칸 · "
            f"결함 같은 곳 누계 {len(ex.candidates)}군데")
        # 2026-11-29: '두 라운드 연속 새 칸 없음'에서 멈추지 않음. 공통 앞부분이 조합 표를 거의 다 채워 AI가 일찍 멈추고
        # 예산을 남겨, AI 없이(예산을 다 씀)보다 덜 누르는 불공평이 생겼음. 예산 또는 라운드 상한까지 씀
        no_new = no_new + 1 if filled == before else 0
    else:
        stopped = "라운드 상한" if ex.n_actions < budget else "예산 다 씀"
    return calls, rounds, stopped


KNOWN_DEFECTS = ROOT / "rules" / "알려진_결함.yaml"


ORIGINAL = ROOT / "target" / "original" / "virtual-controller.html"


def load_known(target: Path | None = None) -> list[dict]:
    """사람이 이미 결함으로 정한 원본의 결함(D-44). 원본을 돌릴 때만 AI 판정관에게 넘깁니다(D-56: v2에는 없는 결함이라,
    다른 판에 넘기면 새 결함을 '알려진 것'으로 가릴 수 있음). target을 안 주면 목록 그대로(시험·채점용)."""
    if target is not None and Path(target).resolve() != ORIGINAL.resolve():
        return []
    items = yaml.safe_load(KNOWN_DEFECTS.read_text(encoding="utf-8")) if KNOWN_DEFECTS.exists() else []
    return [k for k in items if not k.get("retracted")]  # 철회한 것(임시 포함)은 넘기지 않음(D-55)


def judge(out_dir: Path, ex: Explorer, rules: list[dict], run_id: str, log, max_per_call: int = 40) -> tuple[list, dict]:
    """의미 후보를 묶어 의미 판정관에게 보내고, 인용 검사를 통과한 판정만 남깁니다."""
    from hunter.replay_check import records
    recs = list(records(out_dir))
    cands = semantic.candidates(ex.observations, recs, run_id)
    schema = json.loads((ROOT / "docs/계약/schemas/semantic_judgment.schema.json").read_text(encoding="utf-8"))
    answers = answers_for(ex.target)
    rule_by_id = {r["id"]: r for r in rules}
    if engine.is_v2(str(ex.target)):
        rule_by_id.update({r["id"]: r for r in engine.rules_v2()})
    known = load_known(ex.target)
    calls, ok, bad = [], [], []
    for i in range(0, len(cands), max_per_call):
        part = cands[i:i + max_per_call]
        res, clog = claude_runner.call("의미 판정관", JUDGE_PROMPT, semantic.judge_input(part, rule_by_id, answers, known), schema,
                                       max_turns=2)
        calls += clog["calls"]
        if not res:
            bad += [{"candidate_id": c["candidate_id"], "dropped": "판정관 응답 없음"} for c in part]
            continue
        jsonschema.validate(res, schema)
        o, b = semantic.check_citations(res["judgments"], part, {k["id"] for k in known})
        ok += o
        bad += b
    (out_dir / "semantic_candidates.json").write_text(json.dumps(cands, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out_dir / "semantic_judgments.json").write_text(json.dumps({"passed": ok, "dropped": bad}, ensure_ascii=False, indent=1) + "\n",
                                                     encoding="utf-8")
    counts = {"candidates": len(cands), "judged": len(ok), "dropped_by_citation": len(bad),
              "defect": sum(j["verdict"] == "defect" for j in ok), "ambiguous": sum(j["verdict"] == "ambiguous" for j in ok),
              "intended": sum(j["verdict"] == "intended" for j in ok), "known": sum(1 for j in ok if j.get("known_id"))}
    log(f"  안내 문구 판정(AI): 묶음 {counts['candidates']}개 → 결함 {counts['defect']}(그중 알려진 결함 {counts['known']}) · 사람이 볼 애매 {counts['ambiguous']} · 맞음 {counts['intended']}"
        f" · 근거가 틀려 버린 판정 {counts['dropped_by_citation']}")
    return calls, {"counts": counts, "defects": [j for j in ok if j["verdict"] == "defect"],
                   "ambiguous": [j for j in ok if j["verdict"] == "ambiguous"]}


def semantic_confirm(out_dir: Path, ex: Explorer, sem: dict, rule_by_id: dict, target: Path, env: dict, use_ai: bool,
                     log, run_id: str) -> tuple[list, list]:
    """의미 판정관이 '결함'으로 본 안내 후보를 재현해 보여 주고(2번), 원인 분석과 이슈 초안을 만듭니다(PLAN 6-3·6-4)."""
    from hunter import issues, repro
    found, calls = [], []
    if not sem:
        return found, calls
    cands = {c["candidate_id"]: c for c in json.loads((out_dir / "semantic_candidates.json").read_text(encoding="utf-8"))}
    obs_by_step = {o["step"]: o for o in ex.observations}
    schema = json.loads((ROOT / "docs/계약/schemas/cause_analysis.schema.json").read_text(encoding="utf-8"))
    seen_tpl: dict[str, dict] = {}
    for j in sem["defects"]:
        c = cands[j["candidate_id"]]
        if j.get("known_id"):  # 이미 결함으로 정한 것: 새 신고·원인 분석 없이 '알려진 결함 다시 찾음'으로만 남김(D-44)
            found.append({"id": j["candidate_id"], "rule_id": j["rule_ids"][0], "layer": "2층", "kind": "semantic",
                          "known_issue": j["known_id"], "status": "알려진 결함 다시 찾음", "reason": j["reason"],
                          "evidence": j["evidence_ids"], "occurrences": c.get("count", 1)})
            continue
        if c.get("kind") in ("apply_notice", "v2_notice") and c["template"] in seen_tpl:
            seen_tpl[c["template"]]["occurrences"] += c.get("count", 1)  # 같은 문구 틀은 이슈 하나로(발생 횟수만)
            seen_tpl[c["template"]].setdefault("also", []).append(j["candidate_id"])
            continue
        if c.get("kind") not in ("apply_notice", "v2_notice"):
            found.append({"id": j["candidate_id"], "rule_id": j["rule_ids"][0], "layer": "2층", "kind": "semantic",
                          "status": "의미 결함 후보(사람 확인, 재현 스크립트 없음)", "reason": j["reason"], "evidence": j["evidence_ids"]})
            continue
        o = obs_by_step.get(j["evidence_ids"][0])
        if not o:
            continue
        text = o.get("notice") or (o["toasts"][-1] if o["toasts"] else "")   # v2 안내는 그 안내 글(마지막 안내가 아닐 수 있음)
        cid = j["candidate_id"].replace("S-", "C-S")
        script = out_dir / "candidates" / cid / "repro.py"
        sha_ = repro.write_toast_script(script, j["rule_ids"], j["reason"], o["steps"], text, target, j.get("quote"))
        res = repro.run_script(script, times=2)
        rep = {"runs": 2, "reproduced": sum(r is True for r in res), "exec_errors": sum(r is None for r in res),
               "script": str(script.relative_to(ROOT)).replace("\\", "/"), "sha256": sha_}
        rule = rule_by_id[j["rule_ids"][0]]
        vio = {"rule_id": rule["id"], "device": None, "field": "toast", "expected": "안내의 뜻이 실제 처리 결과와 맞음",
               "actual": text, "detail": f"의미 판정관: {j['reason']}"}
        cause = None
        if use_ai and rep["reproduced"] == 2:
            cause, clog = claude_runner.call("원인 분석관", ROOT / "agents/cause_analyst.md",
                                             issues.cause_input(rule, vio, o["steps"], target), schema, max_turns=2)
            calls += clog["calls"]
        sig = f"{rule['id']}|toast|screen|{semantic.template(text)}"
        md = issues.issue_markdown(f"I-{run_id}-{cid[2:]}", rule, vio, o["steps"], o["step_ids"], rep, env, cause, sig,
                                   c.get("count", 1))
        md = md.replace("- **상태**: 결함 후보(사람 승인 전)", "- **상태**: 의미 결함 후보(의미 판정관 판정, 사람 승인 전)", 1)
        (script.parent / "issue.md").write_text(md, encoding="utf-8")
        found.append({"id": cid, "rule_id": rule["id"], "layer": rule["layer"], "kind": "semantic", "signature": sig,
                      "evidence": j["evidence_ids"], "repro": rep, "occurrences": c.get("count", 1),
                      "issue": str((script.parent / "issue.md").relative_to(ROOT)).replace("\\", "/"), "steps": o["steps"]})
        seen_tpl[c["template"]] = found[-1]
        log(f"  {cid}: 안내 문구 결함 신고 {rule['id']} '{text[:30]}' → 다시 해 보기 {rep['reproduced']}/2번 일어남")
    return found, calls


# ── 기준 밖 검토(D-41) ──
def _rel(p: Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(p)


OUTSIDE_PROMPT = ROOT / "agents" / "anomaly_review.md"


def _charter_prefixes(recs: list[dict]) -> dict:
    """단계 ID → 그 단계까지의 같은 차터 동작(실행 오류 난 단계는 뺌, 상태를 바꾸지 않았으므로)."""
    out, cur, ch = {}, [], object()
    for r in recs:
        if r.get("charter_id") != ch:
            ch, cur = r.get("charter_id"), []
        if r.get("ok"):
            cur = cur + [r["action"]]
        out[r["id"]] = list(cur)
    return out


def outside_input(summary: list[dict], rel_broken: list[dict], rules: list[dict], answers: list[dict], target=None) -> str:
    L = ["## 행동 지도(같은 조작·같은 조건 묶음별 변화 모양)", "", "```json",
         json.dumps(summary, ensure_ascii=False, indent=0), "```", "", "## 어긋난 관계 가설", ""]
    if rel_broken:
        L += ["```json", json.dumps([{k: r[k] for k in ("relation_id", "hypothesis", "heuristic", "expect", "compare", "diffs",
                                                         "evidence", "seq_a", "seq_b")} for r in rel_broken],
                                    ensure_ascii=False, indent=0), "```"]
    else:
        L.append("- 없음")
    rs = rule_summary(rules) + (("\n" + rule_summary(engine.rules_v2())) if target is not None and engine.is_v2(str(target)) else "")
    L += ["", "## 승인된 규칙 요약(참고)", "", rs, "", "## 사용자가 정한 해석(참고)", ""]
    L += [f"- {a['q']} {a['about']}: {a['answer']}" for a in answers]
    known = load_known(target)
    if known:  # 원본을 돌릴 때만(D-56)
        L += ["", "## 이미 결함으로 정한 것(원본에 있는 알려진 결함)", ""] + [f"- {k['id']}: {k['what']}" for k in known]
    return "\n".join(L) + "\n"


def review_outside(out_dir: Path, ex: Explorer, rules: list[dict], target: Path, run_id: str, log) -> tuple[list, dict]:
    """행동 지도와 어긋난 관계 가설을 의미 판정관이 기준 밖 관점으로 검토 → 인용 검사 → 의심은 재현 2번."""
    from hunter import anomaly, issues, repro
    from hunter.replay_check import records
    recs = list(records(out_dir))
    by_id = {r["id"]: r for r in recs}
    summary = anomaly.summarize(anomaly.behavior_map(recs))
    broken = [r for r in ex.relations if r.get("result") == "어긋남" and not r.get("common")]  # 상식 규칙은 따로 신고됨
    # 비교 틀이 많아져(D-51) 같은 틀의 어긋남이 여러 개일 수 있음: 틀마다 3개까지만 넘김(AI 입력 크기 제한, 나머지는 기록에만)
    seen_t: dict[str, int] = {}
    kept = []
    for r in broken:
        t = r.get("probe") or r["relation_id"]
        seen_t[t] = seen_t.get(t, 0) + 1
        if seen_t[t] <= 3:
            kept.append(r)
    broken = kept[:40]
    answers = answers_for(target)
    schema = json.loads((ROOT / "docs/계약/schemas/anomaly_review.schema.json").read_text(encoding="utf-8"))
    res, clog = claude_runner.call("의미 판정관(기준 밖 검토)", OUTSIDE_PROMPT, outside_input(summary, broken, rules, answers, target),
                                   schema, max_turns=2)
    calls = clog["calls"]
    items = (res or {}).get("items", []) if isinstance(res, dict) else []
    # 인용 검사: 묶음·관계 ID가 있고, 증거 ID가 그 묶음·관계의 증거 안에 있어야 함
    ev = {}
    for g in summary:
        ev[g["group_id"]] = set(g.get("증거", [])) | {e for v in g.get("변화 모양", []) for e in v["증거"]}
    for r in broken:
        ev[r["relation_id"]] = set(r["evidence"])
    ok, dropped = [], []
    known_ids = {k["id"] for k in load_known(ex.target)}
    from hunter import free_hunt
    for it in items:
        if not isinstance(it, dict):
            continue
        # 형식이 어긋난 항목 하나(칸 빠짐·빈 증거 목록·글이 아닌 ID)로 실행 전체가 멈추지 않게 먼저 거름(2026-12-05 전체 점검)
        bad = free_hunt._bad_fields(it, {"refs": list, "verdict": str, "heuristic": str, "expectation": str, "reason": str,
                                         "evidence_ids": list})
        refs = it.get("refs", []) if not bad else []
        allowed = set().union(*[ev[x] for x in refs if x in ev]) if refs else set()
        why = ("필수 칸이 비었거나 형식이 다름" if bad else
               "없는 묶음·관계 ID" if not refs or any(x not in ev for x in refs) else
               "그 묶음·관계에 없는 증거 ID" if not set(it.get("evidence_ids", [])) <= allowed else
               "없는 알려진 결함 ID" if it.get("known_id") and it["known_id"] not in known_ids else None)
        (dropped if why else ok).append({**it, **({"dropped": why} if why else {})})
    prefixes = _charter_prefixes(recs)
    rel_by_id = {r["relation_id"]: r for r in broken}
    suspects, questions = [], []
    # 의심과 규칙 질문 모두 다시 해 보기 파일을 붙입니다(사람 결정 2026-11-28: 질문에도 '이렇게 누르면 이렇게 된다'가 있어야 판단이 빠름).
    known_refound = [x for x in ok if x.get("known_id")]  # 이미 정한 결함을 다시 본 것: 새 의심으로 올리지 않음(D-44)
    fresh = [x for x in ok if not x.get("known_id")]
    work = [("X", x) for x in fresh if x["verdict"] == "suspicious"] + [("Q", x) for x in fresh if x["verdict"] == "rule_question"]
    count = {"X": 0, "Q": 0}
    for kind_, it in work:
        count[kind_] += 1
        sid = f"{kind_}-{run_id}-{count[kind_]:03d}"
        bucket = suspects if kind_ == "X" else questions
        title = "기준 밖 의심" if kind_ == "X" else "규칙 질문"
        script = out_dir / "candidates" / sid / "repro.py"
        ref = it["refs"][0]
        if ref in rel_by_id:
            r = rel_by_id[ref]
            sha_ = repro.write_outside_script(script, "relation", it, r["seq_a"], r["seq_b"], r["compare"], r["expect"], [], target)
            steps_info = {"seq_a": r["seq_a"], "seq_b": r["seq_b"]}
        else:
            e = it["evidence_ids"][0]
            rec = by_id.get(e)
            if not rec or not rec.get("before"):
                bucket.append({"id": sid, **it, "repro": None, "status": "재현 안 함(증거 단계를 찾지 못함)"})
                continue
            flagged = list(anomaly.change_sig(rec))
            sha_ = repro.write_outside_script(script, "behavior", it, prefixes[e], [], [], "same", flagged, target)
            steps_info = {"seq_a": prefixes[e], "flagged": flagged}
        resr = repro.run_script(script, times=2)
        rep = {"runs": 2, "reproduced": sum(x is True for x in resr), "exec_errors": sum(x is None for x in resr),
               "script": _rel(script), "sha256": sha_}
        if kind_ == "X":
            status = "기준 밖 의심(사람 판단)" if rep["reproduced"] == 2 else "경합 의심(사람 검토)" if rep["reproduced"] == 1 else "재현 안 됨(버림)"
        else:
            status = "규칙 질문(사람이 정함)" + ("" if rep["reproduced"] == 2 else f" · 다시 해 보기 {rep['reproduced']}/2번만 일어남")
        s = {"id": sid, "kind": "outside" if kind_ == "X" else "rule_question", **it, **steps_info, "repro": rep, "status": status}
        md = ["# " + sid + " " + title + ": " + it["expectation"], "",
              "- **상태**: " + status + " — 규칙 카드 위반이 아님. 결함인지와 규칙을 더할지는 사람이 정함",
              "- **근거 관점**: " + it["heuristic"], "- **판정관 이유**: " + it["reason"],
              "- **근거 묶음·관계**: " + ", ".join(it["refs"]) + " · 증거 " + ", ".join(it["evidence_ids"][:5]),
              f"- **재현**: 새 창에서 2번 중 {rep['reproduced']}번", f"- **재현 스크립트**: `{rep['script']}`", ""]
        if "flagged" in steps_info:
            md += ["## 의심한 변화 모양", "", "- " + " / ".join(steps_info["flagged"]), "",
                   "## 절차", ""] + [f"{i}. {t}" for i, t in enumerate(issues.compress(steps_info['seq_a']), 1)]
        else:
            r = rel_by_id[ref]
            md += ["## 관계 가설", "", "- " + r["hypothesis"] + f" (기대: {r['expect']}, 비교: {', '.join(r['compare'])})",
                   "- 다른 부분: " + "; ".join(r["diffs"][:5])]
        (script.parent / "suspect.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        bucket.append(s)
        log(f"  {sid}: {title} [{it['heuristic']}] {it['expectation'][:40]} → 다시 해 보기 {rep['reproduced']}/2번 일어남")
    out = {"groups": len(summary), "relations_tried": len(ex.relations), "relations_broken": len(broken),
           "judged": len(ok), "dropped_by_citation": len(dropped),
           "suspicious": len(suspects), "explained": sum(x["verdict"] == "explained" for x in ok),
           "rule_questions": questions, "suspects": suspects,
           "known_refound": [{"known_id": x["known_id"], "refs": x["refs"], "expectation": x["expectation"]} for x in known_refound]}
    (out_dir / "outside_review.json").write_text(json.dumps({"summary": summary, "relations": ex.relations, "judged": ok,
                                                            "dropped": dropped}, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")
    log(f"  규칙 밖 검토(AI): 같은 조작 묶음 {len(summary)}개 · 관계 가설 {len(ex.relations)}개 중 어긋남 {len(broken)} → 의심 {out['suspicious']} · "
        f"의도된 동작으로 설명됨 {out['explained']} · 사람이 정할 규칙 질문 {len(out['rule_questions'])} · 이미 정한 결함 다시 봄 {len(out['known_refound'])} · 근거가 틀려 버린 판정 {len(dropped)}")
    return calls, out


# ── 승인된 상식 규칙(D-43) ──
COMMON_RULES = ROOT / "rules" / "상식_규칙.yaml"


def load_common_rules() -> list[dict]:
    """사람이 승인한 상식 규칙(관계 모양). 없으면 빈 목록."""
    if not COMMON_RULES.exists():
        return []
    doc = yaml.safe_load(COMMON_RULES.read_text(encoding="utf-8")) or {}
    return [r for r in doc.get("rules", []) if r.get("approval") == "승인"]


def check_common_rules(out_dir: Path, ex: Explorer, target: Path, run_id: str, log) -> tuple[list, int]:
    """승인된 상식 규칙을 확인합니다. 어긋나면 다시 해 보기 2번 → 2번 다 일어나면 신고(추가 기준).
    탐색 예산과 따로 셉니다(두 방식의 탐색량을 같게 두려고)."""
    from hunter import issues, repro
    rules = load_common_rules()
    if not rules:
        return [], 0
    rels = [{"relation_id": r["rule_id"], "hypothesis": r["statement"], "heuristic": r["kind"], "seq_a": r["seq_a"],
             "seq_b": r["seq_b"], "compare": r["compare"], "expect": r["expect"], "common": True} for r in rules]
    need = sum(len(r["seq_a"]) + len(r["seq_b"]) for r in rels)
    n0, k0 = ex.n_actions, len(ex.relations)
    ex.budget += need
    ex.run_relations(rels)
    for r in ex.relations[k0:]:
        r["common"] = True
    used = ex.n_actions - n0
    found = []
    by_id = {r["rule_id"]: r for r in rules}
    for res in [r for r in ex.relations[k0:] if r.get("result") == "어긋남"]:
        rule = by_id[res["relation_id"]]
        cid = f"C-{run_id}-{res['relation_id']}"
        script = out_dir / "candidates" / cid / "repro.py"
        item = {"heuristic": rule["kind"], "expectation": rule["statement"], "reason": rule["why"]}
        sha_ = repro.write_outside_script(script, "relation", item, rule["seq_a"], rule["seq_b"], rule["compare"], rule["expect"], [],
                                          target)
        rr = repro.run_script(script, times=2)
        rep = {"runs": 2, "reproduced": sum(x is True for x in rr), "exec_errors": sum(x is None for x in rr),
               "script": _rel(script), "sha256": sha_}
        md = [f"# {cid} 상식 규칙 어긋남: {rule['statement']}", "",
              "- **상태**: 신고(사람 승인 전) · 추가 기준(AI가 제안하고 사람이 승인한 상식 규칙, D-43)",
              f"- **왜 당연한가**: {rule['why']}", f"- **A 절차**: " + " → ".join(issues.compress(rule["seq_a"])),
              f"- **B 절차**: " + " → ".join(issues.compress(rule["seq_b"])),
              f"- **같아야 하는 부분**: {', '.join(rule['compare'])} · 실제로 다른 점: " + "; ".join(res.get("diffs", [])[:5]),
              f"- **다시 해 보기**: 새 창에서 2번 중 {rep['reproduced']}번 · 파일 `{rep['script']}`", ""]
        (script.parent / "issue.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        log(f"  {cid}: 상식 규칙 어긋남 '{rule['statement'][:40]}' → 다시 해 보기 {rep['reproduced']}/2번 일어남")
        if rep["reproduced"] == 2:
            found.append({"id": cid, "rule_id": rule["rule_id"], "layer": "2층", "kind": "common_rule",
                          "signature": f"{rule['rule_id']}|relation", "evidence": res.get("evidence", []), "repro": rep,
                          "occurrences": 1, "issue": _rel(script.parent / "issue.md"), "steps": rule["seq_a"]})
    log(f"  상식 규칙 확인: {len(rules)}개 중 어긋남 {sum(r.get('result') == '어긋남' for r in ex.relations[k0:])} · 누르기 {used}번(탐색 예산과 따로)")
    return found, used
