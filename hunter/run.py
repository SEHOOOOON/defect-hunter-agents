"""탐색 1회 실행. 실행: python -m hunter.run --target original [--charters systematic] [--budget 2000] [--headed] [--no-ai | --no-cause]

- 차터: `skeleton`(1단계 한 줄 흐름, 정해진 차터 하나) 또는 `systematic`(비교군 '코드만'의 체계적 조합 차터).
  탐색 설계관(AI)이 라운드마다 차터를 내는 탐색 루프는 3단계에서 붙입니다.
- 흐름: 실행·감지(explore) → 후보마다 단계 줄이기 → 증상 서명으로 중복 묶기 → 재현 스크립트 2번 → (AI) 원인 분석 → 이슈 초안
- 결과: runs/R###/ 에 steps.jsonl, candidates/, ledger.json
"""
from __future__ import annotations

import argparse
import random
import hashlib
import json
import platform
import re
import sys
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path

import jsonschema
from playwright.sync_api import sync_playwright

from hunter import charters as charter_lib
from hunter import claude_runner, engine, issues, loop, patrol, oracle, repro, resume
from hunter.explore import Explorer

ROOT = Path(__file__).resolve().parents[1]
# 결함 없는 판 'clean' = v2 본 평가의 결함 없는 판(v2 바탕, 2026-12-02 D-109). v1 본 평가의 고친 판은 'clean_v1eval'(v1은 태그 p3-v1-final에서 재현)
TARGETS = {"original": "target/original/virtual-controller.html", "clean": "target/v2_base/virtual-controller.html",
           "clean_v1eval": "target/clean_v2/virtual-controller.html", "clean_v1": "target/clean/virtual-controller.html"}
MODE = {"skeleton": "한 줄 시연", "systematic": "AI 없이(옛 방식: 조건 2개 조합만)", "deep": "AI 없이", "ai": "AI 함께"}  # 화면에 보이는 쉬운 이름(docs/용어풀이.md)
PAGE_ERROR_RULE = {"id": "PAGE-ERROR", "source": "사용자 동작 중 페이지 오류(AGENTS 4-1)", "layer": "2층", "note": ""}
SKELETON_CHARTER = charter_lib.SKELETON  # 1단계 이름 유지(시험·문서에서 씀)


def next_run_id() -> str:
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    nums = [int(p.name[1:]) for p in runs.glob("R[0-9][0-9][0-9]") if p.is_dir()]
    return f"R{max(nums, default=0) + 1:03d}"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def rel(p: Path) -> str:
    return str(Path(p).relative_to(ROOT)).replace("\\", "/")


def known_issues() -> dict:
    """확정 이슈(issues/I-xxx/meta.json)의 증상 서명 → 이슈 ID. 같은 증상은 새 이슈를 만들지 않습니다(PLAN 10-5)."""
    out = {}
    for m in sorted((ROOT / "issues").glob("I-[0-9][0-9][0-9]/meta.json")):
        meta = json.loads(m.read_text(encoding="utf-8"))
        out[meta["signature"]] = meta["id"]
    return out


def confirm(browser, target, out, run_id, ex: Explorer, rules, rule_by_id, env, use_ai, max_confirm, log,
            use_known: bool = True) -> tuple[list, list, list, list]:
    """후보 확인(PLAN 6-3): 줄이기 → 서명 묶기 → 재현 2번 → 원인 분석 → 이슈 초안.
    확정 이슈 서명(issues/)은 원본에서 확정한 것이라 원본 판에서만 씀(2026-11-29 검수: 다른 판에서는 원인 분석만 빠졌음)."""
    found, suspects, calls, cut = [], [], [], []
    known = known_issues() if use_known else {}
    by_sig: dict[str, dict] = {}
    for key, c in ex.candidates.items():
        vio = c["violation"]
        small, tries = repro.minimize(browser, target, c["steps"], rules, vio)
        sig = oracle.signature(vio, [s["name"] for s in small])
        occ = ex.occurrences[key]
        if sig in by_sig:
            by_sig[sig]["occurrences"] += occ
            continue
        by_sig[sig] = {"c": c, "small": small, "tries": tries, "occurrences": occ, "key": key}
    log(f"  결함 같은 곳 {len(ex.candidates)}군데 → 같은 증상끼리 묶으니 {len(by_sig)}가지")
    n = 0
    for sig, g in by_sig.items():
        if n >= max_confirm:  # 2026-11-29(검수): 끊긴 후보는 수만이 아니라 내용도 원장에 남김(결과표 한계)
            cut.append({"signature": sig, "rule_id": g["c"]["violation"]["rule_id"], "field": g["c"]["violation"]["field"],
                        "occurrences": g["occurrences"], "charter_id": g["c"].get("charter_id"),
                        "evidence": g["c"]["step_ids"][-1:]})
            continue
        n += 1
        cid = f"C-{run_id}-{n:03d}"
        c, small = g["c"], g["small"]
        vio = repro.observed(browser, target, small, rules, c["violation"])  # 줄인 절차에서 다시 본 기대·실제
        rule = rule_by_id.get(vio["rule_id"], PAGE_ERROR_RULE)
        script = out / "candidates" / cid / "repro.py"
        script_sha = repro.write_script(script, rule, vio, small, target)
        results = repro.run_script(script, times=2)
        rep = {"runs": 2, "reproduced": sum(r is True for r in results), "exec_errors": sum(r is None for r in results),
               "script": rel(script), "sha256": script_sha}
        where = f"장비 {vio['device']}번" if vio["device"] is not None else "화면"
        log(f"  {cid}: 규칙 {rule['id']} 어긋남 — {where} {vio['field']}={str(vio['actual'])[:40]} → 필요한 동작만 남기니 {len(small)}단계"
            f"({g['tries']}번 다시 해 봄) · 새 창에서 다시 해 보기 {rep['reproduced']}/2번 일어남")
        base = {"id": cid, "rule_id": rule["id"], "layer": rule["layer"], "kind": "value", "signature": sig, "charter_id": c.get("charter_id"),
                "evidence": c["step_ids"], "repro": rep, "occurrences": g["occurrences"], "steps": small}
        if rep["reproduced"] == 1:
            suspects.append({**base, "status": "경합 의심(사람 검토)"})
            continue
        if rep["reproduced"] == 0:
            suspects.append({**base, "status": "재현 안 됨(버림)" if not rep["exec_errors"] else "실행 오류(버림)"})
            continue
        if sig in known:
            # 이미 확정된 결함과 같은 증상: 원인 분석(AI)과 새 이슈 초안을 만들지 않고 발생만 기록합니다.
            found.append({**base, "known_issue": known[sig], "issue": f"issues/{known[sig]}/issue.md"})
            log(f"    → 이미 확정한 결함 {known[sig]}와 같은 것(새로 신고하지 않음)")
            continue
        cause = None
        if use_ai:
            schema = json.loads((ROOT / "docs/계약/schemas/cause_analysis.schema.json").read_text(encoding="utf-8"))
            cause, clog = claude_runner.call("원인 분석관", ROOT / "agents/cause_analyst.md",
                                             issues.cause_input(rule, vio, small, target), schema, max_turns=2)
            calls += clog["calls"]
            if cause:
                jsonschema.validate(cause, schema)
        md = issues.issue_markdown(f"I-{run_id}-{n:03d}", rule, vio, small, c["step_ids"], rep, env, cause, sig,
                                   g["occurrences"])
        (script.parent / "issue.md").write_text(md, encoding="utf-8")
        found.append({**base, "issue": rel(script.parent / "issue.md")})
    if cut:
        log(f"  확인 상한 {max_confirm}건에 닿아 나머지 {len(cut)}건은 확인하지 않음(원장의 cut_candidates에 남김)")
    return found, suspects, calls, cut


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="자율 결함 탐색팀: 탐색 1회")
    ap.add_argument("--target", default="original", help="original | clean | HTML 파일 경로")
    ap.add_argument("--charters", default="skeleton", choices=["skeleton", "systematic", "deep", "ai"],
                    help="skeleton(한 줄 흐름) | systematic(비교군 '코드만') | ai(비교군 'AI 팀': 체계적 한 바퀴 + 탐색 설계관 라운드)")
    ap.add_argument("--budget", type=int, default=2000, help="동작 수 예산(systematic·ai)")
    ap.add_argument("--rounds", type=int, default=24, help="라운드 상한(ai, 첫 라운드는 공통 앞부분). 예산을 다 쓸 때까지 돎. "
                    "v2는 탐색 설계관과 규칙 밖 탐색관이 번갈아 쓰므로 8 → 14(D-117), AI 몫이 약 4,000동작으로 늘어 14 → 24(D-119)")
    ap.add_argument("--no-free", action="store_true", help="규칙 밖 탐색관(AI)을 부르지 않음(시험용, D-117)")
    ap.add_argument("--no-judge", action="store_true", help="의미 판정관(AI)을 부르지 않음(ai에서만 부름)")
    ap.add_argument("--no-outside", action="store_true", help="기준 밖 검토(AI)를 부르지 않음(ai에서만 부름, D-41)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-confirm", type=int, default=100,
                    help="재현까지 확인할 증상 서명 수 상한(2026-11-29: 30 → 100, 결함 여럿을 합친 사본 때문. 넘은 것은 원장에 남김)")
    ap.add_argument("--headed", action="store_true", help="브라우저를 화면에 띄워 보면서 실행")
    ap.add_argument("--slow-ms", type=int, default=250, help="--headed일 때 동작 사이 쉬는 시간(밀리초, 시연용)")
    ap.add_argument("--no-ai", action="store_true", help="원인 분석관(AI)을 부르지 않음")
    ap.add_argument("--no-cause", action="store_true",
                    help="원인 분석관(AI)만 부르지 않음 — 탐색 설계관·의미 판정관·기준 밖 검토는 그대로(--charters ai와 같이 씀). "
                         "2026-11-29 D-75: 미리 본 평가에서 한 실행에 59번 불려 구독 5시간 한도에 걸림, 찾기·채점과 무관")
    ap.add_argument("--quick", action="store_true",
                    help="(개발 확인용, 본 평가에서 쓰지 않음) 'AI 호출'의 공통 앞부분을 v2 기능 시험 30개·v2 비교 틀로 줄여 AI 단계가 빨리 돌게 함(2026-12-03)")
    ap.add_argument("--wide", action="store_true", help="균형 순찰 '넓게'(코드만, D-184): 경계값·가서 더 해 보기·이어 누르기. deep과 ai에 똑같이 쓸 수 있음. 기본 꺼짐")
    ap.add_argument("--feedback", action="store_true", help="균형 순찰 '피드백'(ai, D-184): 탐색 설계관에게 계획의 실제 결과와 카드별 '어디까지 왔나'를 줌. 기본 꺼짐")
    ap.add_argument("--goal", action="store_true", help="균형 순찰 '목적지'(ai, D-184): 한 번도 못 간 카드 상황에만 AI를 부름. 기본 꺼짐")
    ap.add_argument("--routes", action="store_true", help="저장한 길(rules/v2/닿는_길.json, 약 470동작)을 공통 앞부분 뒤에 더함(코드만, 12-23). 다른 동작을 빼지 않게 예산도 그만큼 늘림. deep과 ai에 똑같이 씀. 기본 꺼짐")
    ap.add_argument("--run-id", help="실행 번호를 직접 정함(클라우드: 일마다 따로 도는 기계라 R001이 겹치므로 일 이름을 씀, 2026-11-29)")
    ap.add_argument("--resume", action="store_true", help="끊긴 실행을 이어 함(--run-id로 고름). 옛 기록은 <번호>.끊김N 폴더로 옮겨 남김(2026-12-24)")
    a = ap.parse_args(argv)
    if a.run_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}", a.run_id):
        sys.exit("--run-id는 영문·숫자·_·-만(40자 이하)")

    if (a.feedback or a.goal) and a.charters != "ai":
        sys.exit("--feedback·--goal은 AI를 쓰는 기능이라 --charters ai에서만 됨")
    if a.wide and a.charters not in ("ai", "deep"):
        sys.exit("--wide는 --charters ai 또는 deep에서만 됨")
    if a.routes and a.charters not in ("ai", "deep"):
        sys.exit("--routes는 --charters ai 또는 deep에서만 됨")
    target = (ROOT / TARGETS[a.target]) if a.target in TARGETS else Path(a.target).resolve()
    # 원장에는 절대 경로(사용자 폴더 이름)를 남기지 않음: 저장소 기준 상대 경로, 봉인 폴더는 '../p3-sealed/…'
    tname = a.target if a.target in TARGETS else (rel(target) if target.is_relative_to(ROOT) else
                                                   "../" + target.relative_to(ROOT.parent).as_posix() if target.is_relative_to(ROOT.parent)
                                                   else target.name)
    old = None
    if a.run_id:
        run_id = a.run_id
        out = ROOT / "runs" / run_id
        if a.resume:
            if not any((out / n).exists() for n in ("steps.jsonl", "steps.jsonl.gz")):
                sys.exit(f"--resume: runs/{run_id}에 이어 할 기록이 없음")
            was = json.loads((out / "실행_조건.json").read_text(encoding="utf-8"))["판"] if (out / "실행_조건.json").exists() else None
            if was and was != sha(target):
                sys.exit("--resume: 끊긴 실행과 다른 판이라 이어 할 수 없음")
            old = next(p for p in (out.with_name(f"{run_id}.끊김{n}") for n in range(1, 100)) if not p.exists())
            out.rename(old)
        out.mkdir(parents=True)  # 같은 번호가 이미 있으면 멈춤(기록을 덮어쓰지 않음)
    elif a.resume:
        sys.exit("--resume에는 --run-id가 필요함")
    else:  # 2026-11-29: 실행기 여러 개가 같은 순간 같은 번호를 고르면 하나가 멈췄음 → 폴더를 만드는 데 성공한 번호를 씀
        while True:
            run_id = next_run_id()
            out = ROOT / "runs" / run_id
            try:
                out.mkdir(parents=True)
                break
            except FileExistsError:
                continue
    rules = oracle.load_rules()
    # 판단 보류 목록은 원본(과 옛 고친 판)에만: v2와 결함 심은 판에는 그 결함이 없음(D-56)
    holds = oracle.load_holds() if a.target in ("original", "clean_v1") else []
    rule_by_id = {r["id"]: r for r in rules}
    if engine.is_v2(str(target)):   # v2 카드 위반 이슈가 '페이지 오류' 규칙으로 적히지 않게(2026-12-02)
        rule_by_id.update({r["id"]: r for r in engine.rules_v2()})
    chs = {"skeleton": [SKELETON_CHARTER], "systematic": charter_lib.systematic(a.seed), "deep": [], "ai": []}[a.charters]
    budget = sum(len(c["steps"]) for c in chs) if a.charters == "skeleton" else a.budget
    if a.routes and not engine.is_v2(str(target)):
        sys.exit("--routes는 v2 판에서만 됨")
    routes = patrol.route_charters(a.seed) if a.routes else []
    if a.routes and not routes:
        sys.exit("--routes: rules/v2/닿는_길.json이 없음")
    budget += sum(len(c["steps"]) for c in routes)
    lines = []

    def log(s: str) -> None:
        print(s)
        lines.append(s)

    v2n = f" + v2 카드 {len(engine.rules_v2())}개(v2 판)" if engine.is_v2(str(target)) else ""
    log(f"[{run_id}] 시험하는 판: {tname} · 규칙 카드 {len(rules)}개{v2n} · 방식: {MODE.get(a.charters, a.charters)} · 최대 {budget}동작")
    if a.charters == "ai":
        bad = claude_runner.preflight()
        if bad:
            log(f"[{run_id}] 시작 전 확인 실패 → 탐색하지 않음: {bad}")
            return 2
    t0 = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not a.headed, slow_mo=a.slow_ms if a.headed else 0)
        quiet = p.chromium.launch() if a.headed else browser  # 줄이기는 화면 없이 빠르게
        env = {"판": f"{tname} (SHA-256 {sha(target)[:16]})",
               "브라우저": f"Chromium {browser.version}", "Playwright": metadata.version("playwright"),
               "Python": platform.python_version(), "창 크기": "1440×900", "외부 글꼴": "차단(빈 응답)"}
        (out / "실행_조건.json").write_text(json.dumps({"판": sha(target), "방식": a.charters, "씨앗": a.seed, "예산": budget}, ensure_ascii=False) + "\n", encoding="utf-8")
        tape = claude_runner.TAPE = resume.Tape(out, old)
        ex = Explorer(browser, target, rules, run_id, out, budget, holds, tape=tape)
        if old:
            log(f"  끊긴 실행을 이어 함: 저장된 누르기 {tape.kept['steps']}번 · AI 답 {tape.kept['answers']}개를 되감은 뒤 이어 누름")
        balanced = {k: True for k in ("wide", "feedback", "goal") if getattr(a, k)}   # 켠 균형 순찰 스위치(D-184)
        reach = None
        if balanced:
            if not engine.is_v2(str(target)):
                sys.exit("--wide·--feedback·--goal은 v2 판에서만 됨")
            reach = patrol.watcher()
            ex.on_step = reach.on_step
        claude_runner.CALL_LOG = out / "calls.jsonl"   # AI 호출마다 한 줄씩 바로 남김(원장이 못 써져도 사용량 기록은 남음, 2026-12-06 보완)
        calls, rounds, stopped = [], [{"round": 1, "source": a.charters}], None
        if a.charters == "ai":
            if a.no_ai:
                sys.exit("--charters ai는 AI를 부르므로 --no-ai와 같이 쓸 수 없음")
            if a.quick:   # 확인용: 공통 앞부분을 줄여 탐색 설계관·판정관·기준 밖 검토가 짧은 예산 안에서 돌게 함
                from hunter import charters_v2
                calls, rounds, stopped = loop.ai_rounds(ex, rules, budget, a.rounds, log, a.seed, base=loop.common_prefix(a.seed, target)[:30] + routes,
                                                        probes_first=charters_v2.battery(a.seed), free=not a.no_free, reach=reach, **balanced)
            else:
                calls, rounds, stopped = loop.ai_rounds(ex, rules, budget, a.rounds, log, a.seed, base=loop.common_prefix(a.seed, target) + routes, probes_first=loop.probe_battery(a.seed, target),
                                                        free=not a.no_free, reach=reach, **balanced)
        elif a.charters == "deep":  # AI 없이(D-51): 공통 앞부분 + 비교 틀 묶음 + 남은 예산은 무작위 길게 누르기
            base = loop.common_prefix(a.seed, target) + routes
            ex.run_charters(base)
            n0 = ex.n_actions
            ex.run_relations(loop.probe_battery(a.seed, target))
            log(f"  조건 2개·3개 조합 {len(base)}개 → 누르기 {n0}번 · 비교 틀 묶음 누르기 {ex.n_actions - n0}번")
            if a.wide:
                patrol.wide(ex, reach, a.seed, log, walks=False)
            nw = ex.run_walks(random.Random(a.seed))
            log(f"  상태를 보며 무작위로 길게 누르기 {nw}번(남은 예산)")
            rounds = [{"round": 1, "source": "공통 앞부분(코드)", "charters": len(base)},
                      {"round": 2, "source": "비교 틀 묶음(코드)"}, {"round": 3, "source": f"무작위 길게 누르기 {nw}번(코드)"}]
        else:
            ex.run_charters(chs)
        t_explore = time.time() - t0
        log(f"  누르기: {ex.n_actions}번({t_explore:.0f}초) · 탐색 계획 {len(ex.charters_done)}개 · 눌러지지 않은 동작 {len(ex.exec_errors)}번 · "
            f"결함 같은 곳 {len(ex.candidates)}군데 · 판단 보류 목록에 걸려 세지 않은 것 {sum(ex.held.values())}번 · "
            f"눌렀는데 아무것도 안 바뀐 단서 {sum(ex.hints.values())}번")
        use_cause = not (a.no_ai or a.no_cause)  # 원인 분석관을 부를지(D-75)
        found, suspects, ccalls, cut = confirm(quiet, target, out, run_id, ex, rules, rule_by_id, env, use_cause, a.max_confirm, log,
                                               use_known=a.target == "original")
        calls += ccalls
        sem = None
        late_errors: list[str] = []   # 마무리 단계(판정관·상식 규칙·기준 밖 검토·규칙 밖 마지막 검토) 예외(2026-12-06 보완)

        def late(name, fn, default):
            """마무리 단계 하나가 예외를 내도 나머지와 원장 쓰기는 계속함. 예전엔 7,000동작·AI 사용량을 다 쓴 뒤 한 곳의 예외로
            원장이 통째로 안 써졌음. 예외가 난 실행은 원장에 남겨 '실패'로 셈(run_eval.failure_reason)."""
            try:
                return fn()
            except Exception as e:  # noqa: BLE001
                late_errors.append(f"{name}: {type(e).__name__}: {str(e)[:150]}")
                log(f"  마무리 단계 오류({name}): {type(e).__name__}: {str(e)[:150]} — 이 실행은 '실패'로 셈")
                return default

        if a.charters == "ai" and not a.no_judge:
            jcalls, sem = late("의미 판정관", lambda: loop.judge(out, ex, rules, run_id, log), ([], None))
            calls += jcalls
            sfound, scalls = late("안내 문구 확인", lambda: loop.semantic_confirm(out, ex, sem, rule_by_id, target, env, use_cause, log, run_id),
                                  ([], []))
            for x in sfound:   # 재현 스크립트가 있는 안내 문구 신고도 값 신고처럼 2번 중 2번일 때만 '찾은 것'(2026-12-05 전체 점검 A5)
                rp = x.get("repro")
                if rp is not None and rp.get("reproduced", 0) < 2:
                    suspects.append({**x, "status": "경합 의심(사람 검토)" if rp.get("reproduced") == 1 else
                                     "재현 안 됨(버림)" if not rp.get("exec_errors") else "실행 오류(버림)"})
                else:
                    found.append(x)
            calls += scalls
        common_used = 0
        if a.charters == "ai":  # AI가 제안·사람이 승인한 상식 규칙은 'AI 함께'에서만 씀(AI 없이 = AI가 전혀 안 들어감, D-43)
            cfound, common_used = late("상식 규칙", lambda: loop.check_common_rules(out, ex, target, run_id, log), ([], 0))
            found += cfound
        outside = None
        if a.charters == "ai" and not a.no_outside:
            ocalls, outside = late("기준 밖 검토", lambda: loop.review_outside(out, ex, rules, target, run_id, log), ([], None))  # D-41
            calls += ocalls
        free_out = None
        if getattr(ex, "free", None) is not None:   # 규칙 밖 탐색관 마지막 검토·재현(D-117). 의심은 기준 밖 의심과 같이 셈
            fcalls, free_out = late("규칙 밖 마지막 검토", lambda: ex.free.finish(out, target, run_id), ([], None))
            calls += fcalls
        if free_out is not None:
            outside = outside or {"suspects": [], "rule_questions": []}
            outside["suspects"] = (outside.get("suspects") or []) + free_out["suspects"]
            outside["free"] = {k: v for k, v in free_out.items() if k != "suspects"}
        if a.headed:
            quiet.close()
        browser.close()

    cov = ex.coverage()
    stopped = ex.stopped or stopped or ("예산 다 씀" if ex.n_actions >= budget else "차터 끝")
    ledger = {
        "run_id": run_id, "arm": "ai_team" if a.charters == "ai" else "code_only",
        "target": {"name": tname, "path": rel(target) if target.is_relative_to(ROOT) else tname, "sha256": sha(target)},
        "inputs": {"rule_cards_sha256": sha(ROOT / "rules/rule_cards.yaml"),
                   **({"rule_cards_v2_sha256": sha(ROOT / "rules/v2/rule_cards.yaml")} if engine.is_v2(str(target)) else {}),
                   "holds_sha256": sha(ROOT / "rules/보류_목록.yaml") if (ROOT / "rules/보류_목록.yaml").exists() else None,
                   "cause_prompt_sha256": sha(ROOT / "agents/cause_analyst.md"),
                   "designer_prompt_sha256": sha(loop.designer_files(target)[0]),
                   "judge_prompt_sha256": sha(ROOT / "agents/semantic_judge.md"),
                   "outside_prompt_sha256": sha(ROOT / "agents/anomaly_review.md"),
                   **({"free_prompt_sha256": sha(ROOT / "agents/free_hunter.md")} if free_out is not None else {}),
                   "common_rules_sha256": sha(ROOT / "rules/상식_규칙.yaml") if (ROOT / "rules/상식_규칙.yaml").exists() else None,
                   # 두 방식의 공통 앞부분이나 AI 입력을 바꾸는 파일(2026-12-05 전체 점검 A8)
                   "more_inputs_sha256": {p: sha(ROOT / p) for p in ("rules/시험축.yaml", "rules/답변.yaml", "rules/v2/답변.yaml",
                                                                     "rules/알려진_결함.yaml", "docs/v2/02_PRODUCT_SRS_v2.md",
                                                                     "docs/계약/01_동작목록.md", "docs/계약/01_동작목록_v2.md", *(["rules/v2/닿는_길.json"] if a.routes else []))
                                          if (ROOT / p).exists()},
                   "charters": a.charters, "seed": a.seed, "charter_count": len(ex.charters_done), **({"balanced_patrol": balanced} if balanced else {}), **({"quick": True} if a.quick else {}), **({"resumed": {**tape.kept, "input_differs": tape.differs}} if old else {}), **({"routes": len(routes)} if routes else {}),
                   "cause_analyst": use_cause},  # 원인 분석관을 불렀는지(D-75: 본 평가는 두 방식 모두 끔)
        "env": {**env, "Claude Code": claude_runner.cli_version() if calls else "(호출 없음)"},
        "budget": {"actions": budget, "rounds": a.rounds if a.charters == "ai" else 1, "max_confirm": a.max_confirm},
        "rounds": rounds, "semantic": sem,
        "outside": outside,  # 기준 밖 의심: 1·2층 결함 후보와 따로 셈(D-41)
        "calls": calls,
        "counts": {"actions": ex.n_actions, "exec_errors": len(ex.exec_errors), "dropped_steps": len(ex.dropped),
                   "candidates": len(ex.candidates), "signatures": len(found) + len(suspects), "confirmed": len(found),
                   "issues": len(found), "race_suspects": sum(s["status"].startswith("경합") for s in suspects),
                   "held": dict(ex.held), "hints": sum(ex.hints.values()), "semantic_observations": len(ex.observations),
                   "unsupported_rules": len(ex.unsupported), "common_rule_actions": common_used,
                   "cut_candidates": len(cut), "ai_failed": claude_runner.failed_calls(calls),
                   "explore_stopped": ex.stopped, "late_errors": late_errors,
                   "detector_errors": sum(n for h, n in ex.hints.items() if h.startswith(("감지기 오류", "감지기 일부 멈춤"))),
                   "ai_stopped": claude_runner.STOPPED,   # 구독 한도로 AI를 멈춘 이유(한도 문구 그대로, 2026-12-06 보완)
                   "ai_stopped_at": claude_runner.STOPPED_AT,   # 멈춘 시각(UTC). 다시 돌리기가 초기화 시각을 셀 기준
                   "ai_waits": list(claude_runner.WAITS),   # 구독 한도로 기다린 기록(D-126). seconds에는 기다린 시간도 들어 있음
                   "seconds": round(time.time() - t0, 1)},
        "coverage": cov,
        "stopped": stopped,
        "found": found, "suspects": suspects, "cut_candidates": cut,
        "exec_error_samples": ex.exec_errors[:20], "hint_top": dict(ex.hints.most_common(10)),
        "when": datetime.now().isoformat(timespec="seconds"),
    }
    jsonschema.validate(ledger, json.loads((ROOT / "docs/계약/schemas/ledger.schema.json").read_text(encoding="utf-8")))
    (out / "ledger.json").write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with open(out / "observations.jsonl", "w", encoding="utf-8") as f:
        for o in ex.observations:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    cost = sum(c.get("total_cost_usd") or 0 for c in calls)
    log(f"  해 본 조합: {cov['cells_filled']}/{cov['cells_total']}칸(조건 조합 표) · 화면의 버튼 {cov['visible_controls']}개 중 "
        f"동작 목록에 없는 것 {len(cov['unlisted_controls'])}개")
    suspects_all = ((ledger.get("outside") or {}).get("suspects")) or []
    nout = len(suspects_all)
    nknown = sum(1 for f in found if f.get("known_issue"))
    log(f"  결과: 새 신고 {len(found) - nknown}건(이미 정한 결함 다시 찾음 {nknown}건은 따로) · 규칙 밖 의심 {nout}건 · 두 번 중 한 번만 일어나 사람이 볼 것 {ledger['counts']['race_suspects']}건 · "
        f"AI 호출 {len(calls)}회(API 환산 약 ${cost:.3f}, 실제 청구 아님) · 기록 runs/{run_id}/ · 보고서 runs/{run_id}/보고서.html")
    # 두 길 비교 결과를 실행마다 남김(D-54: 규칙과 두 길 비교가 어긋나는 곳 찾기용)
    (out / "relations.json").write_text(json.dumps(ex.relations, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    from hunter import buttons, expr_report, report_run, suspect_view
    if engine.is_v2(str(target)):   # 사람이 볼 것을 돕는 덧붙임(12-23): 검사식으로 다시 보기, AI 의심 정리, 새 버튼. 원장과 따로 씀
        failed = []
        for name, extra in (("검사식 다시 보기", lambda: expr_report.write(out, target, log)),
                            ("AI 의심 정리", lambda: suspects_all and suspect_view.write(out, target, suspects_all, log)),
                            ("새 버튼 보기", lambda: buttons.write(out, target, log))):
            try:
                extra()
            except Exception as e:  # noqa: BLE001 — 원장은 이미 썼으므로 실행을 실패로 만들지 않되 조용히 넘기지 않음
                failed.append(f"{name} 실패: {type(e).__name__}: {str(e)[:150]}")
                log("  " + failed[-1])
        if failed:
            (out / "덧붙임_실패.json").write_text(json.dumps(failed, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "요약.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        report_run.write(out)  # 실행마다 HTML 보고서 한 장(PLAN 10-5)
    except Exception as e:  # noqa: BLE001 — 보기용 보고서 한 장이 실패해도 결과(원장)는 이미 썼으므로 실행을 실패로 만들지 않음(2026-11-29)
        (out / "보고서_오류.txt").write_text(f"{type(e).__name__}: {e}\n", encoding="utf-8")
        print(f"  (보기용 보고서를 못 만듦: {type(e).__name__} — 원장은 그대로, runs/{run_id}/보고서_오류.txt)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
