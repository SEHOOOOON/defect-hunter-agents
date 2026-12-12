"""본 평가 연속 실행기(5단계, PLAN 8-1). 실행을 한 번에 하나씩 차례로 돌리고, 끊기면 다음에 이어서 돌립니다.

- 시작 전에 엔진·평가 틀 고정을 확인합니다(다르면 시작하지 않음, PLAN 6-6).
- 실행 목록과 진행 상황은 계획 파일(JSON)에 둡니다. 끝난 실행은 run_id를 적어 두고 다시 돌리지 않습니다.
- 한 실행이 끊기면(사용량 한도·오류) 그 실행은 '처음부터 다시'입니다(PLAN 12). 계획 파일에 실패를 적고 그 실행기는 멈춥니다.
- 실행기를 여러 개(예: 3개) 띄우면 계획 파일에서 '대기' 일을 하나씩 가져갑니다(잠금 파일로 겹치지 않게, 2026-11-29).
  2단계에서 동시 실행 때 늘었던 실행 오류는 2026-11-29 기록으로 다시 보니 대부분 '끊긴 동안 카드 누르기'처럼
  동시 실행과 상관없는 것이었음(`docs/점검/자료조사_반복_20261129.md`).
- AI 사용량 상한(API 환산, 실제 청구 아님)에 닿으면 'AI 함께' 일은 더 시작하지 않고 'AI 없이'만 계속합니다.

- 실패 규칙(분석 계획 v2 4절, 2026-11-29): 종료 코드가 0이 아님·원장 없음·시간 상한 넘음·탐색에 쓰이는 AI 호출 실패·판을 연달아
  열지 못함이면 그 일은 '실패'. 실패한 일은 같은 씨앗으로 한 번만 다시(`run --retry-failed`), 두 번 실패하면 '실패'로 결과표에 남김.

실행:
  python -m evaluation.run_eval plan merged evaluation/plans/본평가_v2.json → 본 평가 계획(합친 사본; v2 판 3n + 2번, v1 판 4n + 6번)
  python -m evaluation.run_eval plan main  evaluation/plans/본평가.json [--ai-cap 70] → (옛) 결함 하나씩 판 85번 계획(분석 계획 v1)
  python -m evaluation.run_eval plan rehearsal evaluation/plans/리허설.json  → 개발용 변형판으로 작은 리허설 계획
  python -m evaluation.run_eval plan mutants evaluation/plans/변이.json      → 자동 변이판 'AI 없이' 짧게(결과표와 따로)
  python -m evaluation.run_eval run evaluation/plans/본평가.json [--only code_only] [--worker 1]   (실행기 여러 개를 따로 띄움)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEALED_TARGETS = ROOT.parent / "p3-sealed" / "targets"
# 2026-11-28 다시 잠금(D-48): 결정표 2·확인 탐색 반영 뒤의 지문. 옛 기록(엔진_20261128.json 등)은 이력으로 둠
# 평가 틀은 결과표에 '사람에게 넘어간 것'을 넣어 한 번 더 잠금(D-50, _3)
# 2026-11-29 다시 잠금(D-59): v2·검사 코드 정의를 맞추고 자료 조사 1~5회차를 반영한 뒤. 옛 기록은 이력으로 둠
# 07:12 첫 시작이 NaN에서 멈춰 고친 뒤 다시 잠금(D-60)
# 2026-11-29 오후 다시 잠금(D-64): 두 검수 반영·클라우드 코드 뒤. 클라우드는 실행 시작 때 지문을 자동으로 찍음(D-63 ④)
# 14:50 AI 짧은 연습이 찾은 보고서 버그(재현 기록 없는 신고에서 멈춤)를 고쳐 다시 잠금(D-65). 탐지·판정은 그대로
# 15:00 클라우드 빠른 확인이 찾은 두 곳(원장 형식의 실행 번호 조건, 공개 저장소에 계획 폴더 없음)을 고쳐 다시 잠금(D-66)
# 17:10 사람 검토 반영(사본 다시 만듦, 분석 계획 v2 실행표 22행)·미리 본 평가(smoke) 더해 평가 틀만 다시 잠금(D-68·D-69). 탐색 프로그램은 _5 그대로
# 17:40 시트 2 눈가림·분석 계획 v2 5-14(D-72) 뒤 잠금(엔진 _5·평가틀 _8)
# 22:20 원인 분석관 끄기 옵션(--no-cause, D-75: 미리 본 평가가 구독 5시간 한도에 걸림)을 더해 둘 다 다시 잠금. 탐지·판정은 그대로
# 22:40 자체 점검이 찾은 두 낭비를 고쳐 다시 잠금: 무작위 누르기가 꺼진 제어 판 동작을 고르지 않음(D-76), 남은 예산 50동작 미만이면
#       설계관을 다시 부르지 않음(D-77). 판정·규칙·채점은 그대로
FREEZES = [ROOT / "docs/고정/엔진_20261129_7.json", ROOT / "docs/고정/평가틀_20261129_10.json"]


def main_plan() -> list[dict]:
    """분석 계획 v1(docs/고정/분석계획_v1.md): AI 없이는 판마다 씨앗 1·2·3, AI 함께는 판마다 씨앗 1(고친 판 v2만 씨앗 2도).
    순서: 시험 문제판·어려운 시험 문제판 → 고친 판 → 원본을 두 방식으로 한 번씩 → AI 함께 고친 판 2번째 → AI 없이 2번째 → 3번째.
    사용량이 도중에 바닥나도 모든 판을 두 방식으로 한 번씩은 본 결과가 먼저 남게 하려는 순서입니다."""
    boards = sorted(SEALED_TARGETS.glob("EV-*/virtual-controller.html"))
    hard = sorted(SEALED_TARGETS.glob("HV-*/virtual-controller.html"))  # 어려운 시험 문제판(D-51)
    targets = [(b.relative_to(ROOT.parent).as_posix(), "C") for b in boards] + \
              [(b.relative_to(ROOT.parent).as_posix(), "D") for b in hard] + [("clean", "A"), ("original", "B")]
    jobs = []

    def add(arm, n, t, grp, seed):
        jobs.append({"job": f"{'K' if arm == 'code_only' else 'A'}{n:02d}-{seed}", "group": grp, "arm": arm, "target": t,
                     "budget": 7000, "seed": seed, "run_id": None, "status": "대기"})
    for n, (t, grp) in enumerate(targets, 1):
        add("ai_team", n, t, grp, 1)
        add("code_only", n, t, grp, 1)
    for n, (t, grp) in enumerate(targets, 1):
        if t == "clean":
            add("ai_team", n, t, grp, 2)
    for seed in (2, 3):
        for n, (t, grp) in enumerate(targets, 1):
            add("code_only", n, t, grp, seed)
    return jobs


def mutant_plan() -> list[dict]:
    """자동 변이판(연습용, D-54) 'AI 없이' 짧게 한 번씩. 본 평가 결과표와 섞지 않게 따로 계획 파일로 돌림(PLAN 4-2 표)."""
    jobs = []
    for d in sorted((ROOT / "evaluation" / "mutants").glob("MU-*/virtual-controller.html")):
        mid = d.parent.name
        jobs.append({"job": f"M{mid[3:]}", "group": "변이", "arm": "code_only", "target": d.relative_to(ROOT).as_posix(),
                     "budget": 2500, "seed": 1, "run_id": None, "status": "대기"})
    return jobs


def merged_plan(copies: list[dict] | None = None, targets: str = "p3-sealed/targets", budget: int = 7000) -> list[dict]:
    """분석 계획 v2 3절(D-61·D-62): 합친 사본 n장 × ('탐색 중 AI 미호출' 씨앗 1·2·3 + '탐색 중 AI 호출' 씨앗 1)
    + 고친 판 v2 두 방식 1번씩 + 맨 뒤에 첫째 보통 결함 사본·첫째 어려운 결함 사본의 'AI 호출' 씨앗 2·3 = 4n + 6번(v1 판).
    v2 판(분석계획_v2판, D-109·D-137): 사본마다 'AI 호출' 씨앗 1·2 + 'AI 미호출' 씨앗 1 + 고친 판 두 방식 1번씩 = 3n + 2번.
    순서: ① 사본마다 AI 호출 1·미호출 1을 번갈아 → ② v2 → ③ 미호출 2·3 → ④ AI 호출 2·3(사용자: 늘어난 실행은 맨 뒤).
    사본 목록은 합치기(evaluation/merge_bank.py)가 봉인 폴더에 남긴 targets/사본_목록.json(이름·종류만).
    targets: 사본 판 폴더(봉인 'p3-sealed/targets', 연습 'evaluation/practice_merged/targets', 클라우드 'boards')."""
    if copies is None:
        f = (ROOT.parent / targets if targets.startswith("p3-sealed") else ROOT / targets) / "사본_목록.json"
        if not f.exists():
            raise SystemExit("사본 목록이 없음: 먼저 python -m evaluation.merge_bank 로 사본을 만드세요")
        copies = json.loads(f.read_text(encoding="utf-8"))
    jobs = []
    v2 = _v2_eval()

    kinds = {c["name"]: c.get("kind") for c in copies}

    def add(arm, name, seed):
        t = "clean" if name == "clean" else f"{targets}/{name}/virtual-controller.html"
        jobs.append({"job": f"{'K' if arm == 'code_only' else 'A'}-{name}-{seed}", "group": name, "kind": kinds.get(name), "arm": arm, "target": t,
                     "budget": budget, "seed": seed, "run_id": None, "status": "대기"})
    for c in copies:
        add("ai_team", c["name"], 1)
        add("code_only", c["name"], 1)
    add("ai_team", "clean", 1)
    add("code_only", "clean", 1)
    if v2:   # v2(D-109): 'AI 호출'이 주인공 → 사본마다 AI 호출 씨앗 2를 더함(2번 중 1번 이상 = 찾음, D-137 — 예전엔 씨앗 2·3, 3번 중 2번). 'AI 미호출'은 씨앗 1만(짝 비교용)
        for seed in (2,):
            for c in copies:
                add("ai_team", c["name"], seed)
        return jobs
    for seed in (2, 3):
        for c in copies:
            add("code_only", c["name"], seed)
    reps = [next((c for c in copies if c["kind"] == k), None) for k in ("보통", "어려움")]
    for seed in (2, 3):
        for c in reps:
            if c:
                add("ai_team", c["name"], seed)
    return jobs


def _v2_eval() -> bool:
    """평가 틀 정상판이 v2 바탕이면 v2 본 평가(D-105)."""
    from evaluation.bank import CLEAN
    from hunter import engine
    return engine.is_v2(str(CLEAN))


def rehearsal_plan() -> list[dict]:
    jobs = []
    for n, v in enumerate(["DV-04", "DV-05", "DV-06"], 1):
        t = f"evaluation/dev_bank/{v}/virtual-controller.html"
        for arm in ("code_only", "ai_team"):
            jobs.append({"job": f"{'K' if arm == 'code_only' else 'A'}{n:02d}", "group": "리허설", "arm": arm, "target": t,
                         "budget": 1500, "seed": n, "run_id": None, "status": "대기"})
    return jobs


def target_arg(t: str) -> str:
    if t in ("clean", "original"):
        return t
    p = (ROOT.parent / t) if t.startswith("p3-sealed") else (ROOT / t)
    return str(p.resolve())


def check_freezes() -> bool:
    ok = True
    for f in FREEZES:
        r = subprocess.run([sys.executable, "-m", "evaluation.freeze", "check", str(f.relative_to(ROOT))], cwd=str(ROOT),
                           capture_output=True, text=True, encoding="utf-8")
        print(r.stdout.strip())
        ok &= r.returncode == 0
    return ok


class PlanLock:
    """계획 파일 옆의 잠금 파일로, 실행기 여러 개가 계획 파일을 동시에 고치지 않게 합니다."""
    def __init__(self, plan_path: Path):
        self.f = plan_path.with_suffix(".lock")

    def __enter__(self):
        import os
        import time
        for _ in range(600):
            try:
                self.fd = os.open(self.f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                time.sleep(0.5)
        raise RuntimeError(f"잠금을 5분 동안 못 얻음: {self.f} (다른 실행기가 죽었다면 이 파일을 지우세요)")

    def __exit__(self, *exc):
        import os
        os.close(self.fd)
        self.f.unlink(missing_ok=True)


def _load(plan_path: Path) -> dict:
    return json.loads(plan_path.read_text(encoding="utf-8"))


def _save(plan_path: Path, plan: dict) -> None:
    tmp = plan_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    import time
    for k in range(40):  # Windows는 다른 과정이 읽는 중이면 바꿔치기를 막음(2026-11-29 실행기 2가 이것으로 멈춤) → 잠깐 뒤 다시
        try:
            tmp.replace(plan_path)
            return
        except PermissionError:
            time.sleep(0.5)
    tmp.replace(plan_path)


def ai_spent(plan: dict) -> float:
    """끝난 일의 AI 사용량 합 + 도는 중인 'AI 함께' 일의 어림 몫(API 환산, 실제 청구 아님)."""
    done = sum((j.get("summary") or {}).get("cost_usd") or 0 for j in plan["jobs"] if j["status"] == "끝남")
    return done + sum(j.get("ai_reserve", 0) for j in plan["jobs"] if j["status"].startswith("도는 중"))


def claim(plan_path: Path, only: str | None, worker: str) -> dict | None:
    """'대기' 일 하나를 '도는 중'으로 바꿔 가져갑니다. AI 상한에 닿았으면 'AI 함께' 일은 건너뜁니다."""
    with PlanLock(plan_path):
        plan = _load(plan_path)
        cap, spent = plan.get("ai_cap_usd"), ai_spent(plan)
        for job in plan["jobs"]:
            if job["status"] != "대기" or (only and job["arm"] != only):
                continue
            if job["arm"] == "ai_team" and cap is not None and spent + 3.0 > cap:
                continue
            job["status"] = f"도는 중({worker})"
            job["started"] = datetime.now().isoformat(timespec="seconds")
            job["ai_reserve"] = 3.0 if job["arm"] == "ai_team" else 0  # 도는 중인 AI 일의 몫(한 번 약 $3로 어림)
            _save(plan_path, plan)
            return dict(job)
    return None


def retry_failed(plan_path: Path) -> int:
    """한 번 실패한 일만 '대기'로 되돌림. 두 번 실패한 일은 '실패'로 굳힘(결과표에 남김)."""
    n = 0
    with PlanLock(plan_path):
        plan = _load(plan_path)
        for job in plan["jobs"]:
            if job["status"].startswith("실패"):
                # 구독 한도로 끊긴 실패는 '한 번 다시' 횟수에 안 셈(D-88, 클라우드 다시돌리기.yml과 같게 5번까지,
                # 2026-12-05 전체 점검 C3: 예전엔 한도 실패도 횟수에 세어 한도에 두 번 걸리면 영구 '실패'가 됐음)
                if LIMIT_TAG in str(job.get("fail_reason") or "") and job.get("limit_retries", 0) < 5:
                    job["limit_retries"] = job.get("limit_retries", 0) + 1
                    job["tries"] = max(0, job.get("tries", 1) - 1)
                if job.get("tries", 1) < 2:
                    job.setdefault("earlier", []).append({k: job.get(k) for k in ("run_id", "fail_reason", "error")})
                    job.update(status="대기", run_id=None)
                    n += 1
                else:
                    job["status"] = "실패"
        _save(plan_path, plan)
    return n


def finish(plan_path: Path, job_id: str, **fields) -> None:
    with PlanLock(plan_path):
        plan = _load(plan_path)
        for job in plan["jobs"]:
            if job["job"] == job_id:
                job.update(fields)
                job.pop("ai_reserve", None)
        _save(plan_path, plan)


# 시간 상한(분석 계획 v2 3절): 넘으면 그 일은 '실패'
TIME_CAP_S = {"code_only": 240 * 60, "ai_team": 300 * 60}
# 탐색에 쓰이는 AI 역할: 이 호출이 끝내 실패하면 그 실행은 '실패'(원인 분석관 실패는 탐색·채점에 영향이 없어 기록만)
# 2026-12-05 전체 점검 C1: '규칙 밖 탐색관'(AI 몫의 절반, D-117)을 더함 — 예전엔 빠져 있어 끝내 실패해도 실행이 '유효'였음
EXPLORE_ROLES = ("탐색 설계관", "의미 판정관", "의미 판정관(기준 밖 검토)", "규칙 밖 탐색관")
LIMIT_RE = re.compile(r"hit your|usage limit|limit.*resets", re.I)   # 구독 한도 문구(클라우드 다시돌리기.yml과 같음)
LIMIT_TAG = "구독 한도"
MIN_ACTED_SHARE = 0.95   # 합격 기준 4절 '유효': 예정 동작의 95% 이상 누름


def limit_message(led: dict | None) -> str | None:
    """원장에 남은 구독 한도 문구(초기화 시각 포함) — 없으면 None. 한도로 멈춘 이유(counts.ai_stopped)를 먼저 보고, 없으면 실패 호출의
    결과·응답 앞부분·오류 출력에서 찾음(2026-12-06 보완: 예전엔 결과 글만 봐서, JSON이 아닌 응답의 한도 문구를 못 봤음)."""
    c = (led or {}).get("counts") or {}
    if c.get("ai_stopped"):
        return str(c["ai_stopped"])[:200]
    for x in (led or {}).get("calls") or []:
        if x.get("result") == "성공":
            continue
        for k in ("result", "stdout_head", "stderr"):
            t = str(x.get(k) or "")
            if LIMIT_RE.search(t):
                return t[:200]
    return None


def failure_reason(led: dict) -> str | None:
    """원장으로 본 실패 이유(분석 계획 v2 4절). 없으면 None."""
    c = led.get("counts") or {}
    if c.get("explore_stopped"):
        return f"탐색 멈춤: {c['explore_stopped']}"
    if c.get("late_errors"):   # 마무리 단계(판정관·기준 밖 검토 등)가 예외로 빠짐 → 결과 일부가 없음(2026-12-06 보완)
        return f"마무리 단계 오류: {'; '.join(c['late_errors'])[:150]}"
    bad = {r: n for r, n in (c.get("ai_failed") or {}).items() if r in EXPLORE_ROLES and n}
    if c.get("ai_stopped") and not bad:   # 한도로 AI를 멈춘 실행은 실패 호출 기록이 없어도 '실패'(2026-12-06 보완)
        return f"AI 호출 실패: 구독 한도로 AI 멈춤({LIMIT_TAG})"
    if bad:
        limit = bool(limit_message(led))
        return "AI 호출 실패: " + ", ".join(f"{r} {n}번" for r, n in bad.items()) + (f"({LIMIT_TAG})" if limit else "")
    # 2026-12-05 전체 점검 C7: 합격 기준 4절의 '예정 동작 95% 이상'(예전엔 코드에 없었음). 'AI 호출'만 끝에 하는 상식 규칙 확인은 뺌
    budget = (led.get("budget") or {}).get("actions") or 0
    acted = (c.get("actions") or 0) - (c.get("common_rule_actions") or 0)
    if budget and acted < budget * MIN_ACTED_SHARE:
        return f"예산 중단: 예정 {budget}동작 중 {acted}동작만 누름({acted / budget:.0%}, 멈춘 이유: {led.get('stopped')})"
    return None


def run(plan_path: Path, only: str | None, max_jobs: int | None, skip_freeze: bool, worker: str = "1") -> int:
    if not skip_freeze and not check_freezes():
        print("고정과 다름 → 시작하지 않음(PLAN 6-6). 바뀐 이유를 DECISIONS에 적고 새 고정을 만든 뒤 다시 하세요.")
        return 1
    done, fails_in_row = 0, 0
    while max_jobs is None or done < max_jobs:
        job = claim(plan_path, only, worker)
        if job is None:
            print(f"[실행기 {worker}] 가져갈 일이 없음 → 끝", flush=True)
            break
        args = [sys.executable, "-u", "-m", "hunter.run", "--target", target_arg(job["target"]),
                "--charters", "ai" if job["arm"] == "ai_team" else job.get("charters", "deep"), "--budget", str(job["budget"]),
                "--seed", str(job["seed"])]
        if job["arm"] == "code_only":
            args.append("--no-ai")
        else:
            args.append("--no-cause")  # 원인 분석관은 두 방식 모두 부르지 않음(D-75, 클라우드 설정과 같음)
        print(f"[실행기 {worker}] [{job['job']}] {job['arm']} · {job['target']} · 씨앗 {job['seed']} 시작 {datetime.now().strftime('%H:%M')}", flush=True)
        try:
            r = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                               env={**__import__('os').environ, "PYTHONIOENCODING": "utf-8"}, timeout=TIME_CAP_S.get(job["arm"]))
            out_text, rc = r.stdout, r.returncode
            err = (r.stderr or r.stdout)[-1500:]
        except subprocess.TimeoutExpired as e:
            out_text = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            rc, err = -1, f"시간 상한 {TIME_CAP_S.get(job['arm']) // 60}분 넘음"
        m = re.search(r"^\[([A-Za-z0-9_-]+)\] 시험하는 판", out_text, re.M)
        run_id = m.group(1) if m else None
        ledger = ROOT / "runs" / (run_id or "-") / "ledger.json"
        why = None
        if rc == 0 and ledger.exists():
            why = failure_reason(json.loads(ledger.read_text(encoding="utf-8")))
            err = why or err
        if rc != 0 or not ledger.exists() or why:
            finish(plan_path, job["job"], status="실패(처음부터 다시)", run_id=run_id, error=err,
                   fail_reason=why or (err if rc == -1 else f"종료 코드 {rc}" if rc != 0 else "결과 기록 파일 없음"),
                   tries=job.get("tries", 0) + 1)
            fails_in_row += 1
            # 2026-11-29: 일 하나가 실패해도 다음 일로 넘어감(평가 전체가 서지 않게). 두 번 연달아 실패하면 사용량 한도 같은
            # 전체 문제일 수 있어 그 실행기는 멈춤. 실패한 일은 계획 파일에 남아 결과 보고서에 '실패'로 적힘
            print(f"  실패({fails_in_row}번 연달아) → {'이 실행기는 멈춤' if fails_in_row >= 2 else '다음 일로'}.\n  {err[-200:]}", flush=True)
            if fails_in_row >= 2:
                return 2
            continue
        fails_in_row = 0
        led = json.loads(ledger.read_text(encoding="utf-8"))
        summary = {"actions": led["counts"]["actions"], "confirmed": led["counts"]["confirmed"],
                   "exec_errors": led["counts"].get("exec_errors"),
                   "outside": len(((led.get("outside") or {}).get("suspects")) or []),
                   "cost_usd": round(sum(c.get("total_cost_usd") or 0 for c in led["calls"]), 3)}
        finish(plan_path, job["job"], status="끝남", run_id=run_id, summary=summary, ended=datetime.now().isoformat(timespec="seconds"),
               tries=job.get("tries", 0) + 1)
        print(f"  끝남 {run_id} · {summary}", flush=True)
        done += 1
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "run"])
    ap.add_argument("a")
    ap.add_argument("b", nargs="?")
    ap.add_argument("--only", choices=["code_only", "ai_team"])
    ap.add_argument("--max-jobs", type=int)
    ap.add_argument("--skip-freeze-check", action="store_true", help="리허설에서만(엔진을 고치는 중일 때)")
    ap.add_argument("--worker", default="1", help="실행기 이름(여러 개를 띄울 때 구별용)")
    ap.add_argument("--ai-cap", type=float, help="plan 만들 때: AI 사용량 상한(API 환산 달러, 실제 청구 아님)")
    ap.add_argument("--targets", default="p3-sealed/targets", help="plan merged: 사본 판 폴더(연습은 evaluation/practice_merged/targets)")
    ap.add_argument("--budget", type=int, default=7000, help="plan merged: 1회 동작 예산(본 평가 7,000, 연습은 줄여도 됨)")
    ap.add_argument("--retry-failed", action="store_true",
                    help="run 전에: 한 번 실패한 일만 '대기'로 되돌림(같은 씨앗, 두 번째 실패는 그대로 '실패', 분석 계획 v2 4절)")
    a = ap.parse_args(argv)
    if a.cmd == "plan" and a.a not in ("main", "mutants", "merged", "rehearsal"):
        ap.error(f"계획 종류는 main·merged·mutants·rehearsal 중 하나: {a.a}")  # 2026-11-29(검수): 틀린 이름이 리허설 계획이 됐음
    if a.cmd == "run" and a.retry_failed:
        print(f"다시 돌릴 일 {retry_failed(ROOT / a.a)}개")
    if a.cmd == "plan":
        jobs = (merged_plan(targets=a.targets, budget=a.budget) if a.a == "merged" else
                {"main": main_plan, "mutants": mutant_plan}.get(a.a, rehearsal_plan)())
        out = ROOT / a.b
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"made": datetime.now().isoformat(timespec="seconds"), "kind": a.a, "ai_cap_usd": a.ai_cap, "jobs": jobs},
                                  ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"계획 {len(jobs)}개 → {a.b}")
        return 0
    return run(ROOT / a.a, a.only, a.max_jobs, a.skip_freeze_check, a.worker)


if __name__ == "__main__":
    sys.exit(main())
