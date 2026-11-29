"""탐색 루프(PLAN 6-2, D-11, D-35)와 의미 판정 흐름(6-4).

- 비교군 'AI 팀'은 첫 바퀴에 비교군 '코드만'과 같은 체계적 차터 한 바퀴를 쓰고, 남은 예산을 탐색 설계관(AI)이 라운드마다 정합니다(D-35).
  예산·감지기·재현이 같으므로, 두 비교군의 차이가 곧 'AI가 고른 차터'의 몫입니다.
- 멈춤: 예산을 다 씀, 두 라운드 연속 새로 채운 칸 없음, 라운드 상한.
- 탐색 설계관에게는 제품 소스·SRS 원문·정상판을 주지 않습니다. 동작 목록, 승인된 규칙 요약, 라운드 요약만 줍니다.
"""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import yaml

from hunter import charters as charter_lib
from hunter import claude_runner, probes, semantic
from hunter.explore import ALL_CELLS, UNREACHABLE, Explorer

ROOT = Path(__file__).resolve().parents[1]
DESIGNER_PROMPT = ROOT / "agents" / "explore_designer.md"
JUDGE_PROMPT = ROOT / "agents" / "semantic_judge.md"


def action_doc() -> str:
    """동작 목록 문서에서 사용자 동작·준비 동작·실행 오류 절만 잘라 줍니다(화면 요소 목록과 제외 범위는 뺌)."""
    text = (ROOT / "docs/계약/01_동작목록.md").read_text(encoding="utf-8")
    return text.split("## 차터 형식")[0]


def rule_summary(rules: list[dict]) -> str:
    L = []
    for r in rules:
        if r["template"] == "exclusion":
            continue
        p = r["params"]
        what = p.get("question") or p.get("rule") or p.get("condition") or p.get("expect") or p.get("compare") or ""
        when = p.get("when") or p.get("trigger") or ""
        fields = p.get("fields") or p.get("field") or ""
        L.append(f"- {r['id']} ({r['source']}, {r['layer']}, {r['template']}) 대상 {fields} {('· 조건 ' + str(when)) if when else ''} {('· ' + str(what)) if what else ''}".strip())
    return "\n".join(L)


def designer_input(ex: Explorer, rules: list[dict], round_no: int, budget_left: int, prefix: str) -> str:
    s = ex.summary()
    cov = ex.coverage()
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
    }
    return ("## 동작 목록\n\n" + action_doc() + "\n## 승인된 규칙 요약(판정은 감지기가 함)\n\n" + rule_summary(rules) +
            "\n\n## 조건 조합 표의 칸 이름 형식\n\n'요청×조건' (요청: 전원·모드·온도·풍량·잠금·변경 없음, 조건: 기본·잠금·오류·VIEWER·끊김·복수·화씨와 그 두 개 조합) "
            "그리고 그 밖의 전이 칸: " + ", ".join(ALL_CELLS[-8:]) +
            "\n\n## 라운드 요약\n\n```json\n" + json.dumps(body, ensure_ascii=False, indent=1) + "\n```\n")


def common_prefix(seed: int) -> list[dict]:
    """두 방식 공통 앞부분의 차터(D-51·D-54): 조건 2개 조합 한 바퀴 + 조건 3개 조합 한 바퀴 + 상태가 섞인 복수 선택 한 바퀴
    + AI가 뽑은 시험 축(rules/시험축.yaml)을 3개씩 덮는 조합(파일이 있을 때)."""
    from hunter import input_model
    return charter_lib.systematic(seed, rounds=1) + probes.three_way(seed) + probes.mixed(seed) + input_model.charters(seed=seed)


# 2026-11-29(D-77): 둘째 설계관 라운드부터는 남은 예산이 이보다 적으면 AI를 다시 부르지 않음. 7,000동작 실행 3번에서
# 남은 112·22·5·9·2동작에 설계관을 불러 한 번에 17동작 이하만 썼음(호출 1번 ≈ API 환산 $0.2, 실제 청구 아님, 몇 분) →
# 본 평가 9번이면 열 번 넘게 거의 헛호출. 남기는 예산은 50동작 미만(0.7% 미만)이고 원장에 실제 누른 수가 남음
MIN_LEFT_FOR_DESIGNER = 50


def ai_rounds(ex: Explorer, rules: list[dict], budget: int, max_rounds: int, log, seed: int = 0,
              base: list[dict] | None = None, probes_first: list[dict] | None = None) -> tuple[list, list, str]:
    """(AI 호출 기록, 라운드 기록, 멈춘 이유). base는 첫 라운드 차터(기본: 체계적 한 바퀴, 시험에서만 바꿈)."""
    calls, rounds = [], []
    schema = json.loads((ROOT / "docs/계약/schemas/charter.schema.json").read_text(encoding="utf-8"))
    base = base if base is not None else common_prefix(seed)
    before = sum(1 for c in ALL_CELLS if ex.cells[c])
    ex.run_charters(base)
    filled = sum(1 for c in ALL_CELLS if ex.cells[c])
    rounds.append({"round": 1, "source": "공통 앞부분(코드): 2조건·3조건 조합", "charters": len(base), "actions": ex.n_actions,
                   "new_cells": filled - before})
    log(f"  1회차(프로그램이 정한 조합, 조건 2개·3개): 탐색 계획 {len(base)}개, 누르기 {ex.n_actions}번, 해 본 조합 {filled}/{len(ALL_CELLS)}칸")
    if probes_first:
        n0, r0 = ex.n_actions, len(ex.relations)
        ex.run_relations(probes_first)
        rr = ex.relations[r0:]
        log(f"  비교 틀 묶음(프로그램): {len(rr)}개(어긋남 {sum(x.get('result') == '어긋남' for x in rr)}) · 누르기 {ex.n_actions - n0}번")
    no_new = 0
    stopped = "라운드 상한"
    for r in range(2, max_rounds + 1):
        if ex.stopped:  # 판을 연달아 열지 못함 등(2026-11-29): AI를 더 부르지 않음
            stopped = ex.stopped
            break
        left = budget - ex.n_actions
        if left <= 0:
            stopped = "예산 다 씀"
            break
        if r > 2 and left < MIN_LEFT_FOR_DESIGNER:
            stopped = f"예산 다 씀(남은 {left}동작은 탐색 설계관을 다시 부르기엔 적음)"
            break
        out, clog = claude_runner.call("탐색 설계관", DESIGNER_PROMPT, designer_input(ex, rules, r, left, f"CH-A{r}"),
                                       schema, max_turns=2)
        calls += clog["calls"]
        chs = out.get("charters") if isinstance(out, dict) else None
        if not isinstance(chs, list) or not chs:
            stopped = "탐색 설계관 응답 없음(형식 오류)"
            break
        try:
            jsonschema.validate(out, schema)
            schema_ok = True
        except jsonschema.ValidationError as e:
            schema_ok = False  # 멈추지 않음: 목록 밖 동작·인자는 실행기의 차터 검사가 버림
            log(f"    탐색 설계관 출력이 스키마와 다름(목록 밖 단계는 버리고 실행): {str(e).splitlines()[0][:100]}")
        chs = [c for c in chs if isinstance(c, dict) and isinstance(c.get("steps"), list)]
        before = sum(1 for c in ALL_CELLS if ex.cells[c])
        n0, d0, r0 = ex.n_actions, len(ex.dropped), len(ex.relations)
        ex.run_charters(chs)
        ex.run_relations(out.get("relations") or [])  # 관계 가설(D-41)
        fams = [x for x in (out.get("families") or []) if isinstance(x, dict)][:6]  # 위험 가설을 코드가 펼침(D-51)
        frnd = __import__("random").Random(seed * 100 + r)
        fam_log = []
        for fam in fams:
            fch, frel = probes.expand_family(fam, frnd, f"FA{r}-{fam.get('family_id', 'F')}")
            ex.run_charters(fch)
            ex.run_relations(frel)
            fam_log.append({"family_id": fam.get("family_id"), "template": fam.get("template"), "hypothesis": fam.get("hypothesis"),
                            "charters": len(fch), "relations": len(frel)})
        filled = sum(1 for c in ALL_CELLS if ex.cells[c])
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
    answers = yaml.safe_load((ROOT / "rules/답변.yaml").read_text(encoding="utf-8"))
    rule_by_id = {r["id"]: r for r in rules}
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
        if c.get("kind") == "apply_notice" and c["template"] in seen_tpl:
            seen_tpl[c["template"]]["occurrences"] += c.get("count", 1)  # 같은 문구 틀은 이슈 하나로(발생 횟수만)
            seen_tpl[c["template"]].setdefault("also", []).append(j["candidate_id"])
            continue
        if c.get("kind") != "apply_notice":
            found.append({"id": j["candidate_id"], "rule_id": j["rule_ids"][0], "layer": "2층", "kind": "semantic",
                          "status": "의미 결함 후보(사람 확인, 재현 스크립트 없음)", "reason": j["reason"], "evidence": j["evidence_ids"]})
            continue
        o = obs_by_step.get(j["evidence_ids"][0])
        if not o:
            continue
        text = o["toasts"][-1] if o["toasts"] else ""
        cid = j["candidate_id"].replace("S-", "C-S")
        script = out_dir / "candidates" / cid / "repro.py"
        sha_ = repro.write_toast_script(script, j["rule_ids"], j["reason"], o["steps"], text, target)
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
    L += ["", "## 승인된 규칙 요약(참고)", "", rule_summary(rules), "", "## 사용자가 정한 해석(참고)", ""]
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
    answers = yaml.safe_load((ROOT / "rules/답변.yaml").read_text(encoding="utf-8"))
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
    for it in items:
        refs = it.get("refs", [])
        allowed = set().union(*[ev[x] for x in refs if x in ev]) if refs else set()
        why = ("없는 묶음·관계 ID" if not refs or any(x not in ev for x in refs) else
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
