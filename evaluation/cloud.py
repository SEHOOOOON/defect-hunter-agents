"""클라우드(GitHub Actions) 본 평가 잇기(2026-11-29, `프로젝트3/클라우드_준비/계획.md`, 분석 계획 v2).

컴퓨터를 켜 두지 않아도 되도록, 일(실행) 하나하나를 GitHub의 따로 도는 기계에서 돌리고 채점 단계가 모읍니다.

- `matrix <quick|merged>`   : 실행 목록을 만들어 GitHub 출력 두 줄(matrix=…, ai_matrix=…)로 찍음. 계획 파일 evaluation/plans/클라우드.json도 씀.
                              quick = 빠른 확인(고친 판 v2에 '탐색 중 AI 미호출' 1번), merged = 본 평가(사본 n장, v2 판 3n + 2번·v1 판 4n + 6번),
                              rehearsal = 리허설(v2: 결함 없는 판 'AI 미호출' 2번 + 결함 8개 연습 사본·결함 없는 판 'AI 호출' 1번씩, 7,000동작 4번, D-132)
                              recheck = 리허설 다시 확인(결함 없는 판 'AI 미호출'·'AI 호출' 씨앗 1번씩, 7,000동작 2번, D-134)
- `check <실행 폴더>`         : 일 하나가 끝난 뒤 실패 규칙(분석 계획 v2 4절)으로 보고, 실패면 종료 코드 1(GitHub의 '실패한 일 다시 돌리기'가 그 일만 다시 돌림)
- `collect <내려받은 폴더> <quick|merged>` : 일마다 내려받은 기록(run-<일>)을 runs/<일>로 옮기고 계획 파일에 '끝남'·'실패'를 적음.
                              공개 저장소의 사본 판 경로(boards/…)는 채점용 봉인 경로(p3-sealed/targets/…)로 바꿈
- `publish <GitHub 실행 번호>` : 결과표·결과 보고서·지문만 results 가지의 <날짜>_<번호>/ 폴더에 커밋하고 올림
                              (시트 2는 정답 내용을 보여 주므로 올리지 않고, 결과를 내려받아 이 컴퓨터에서 만듦)

같은 계획을 matrix와 collect가 따로 만들어도 같은 일 목록이 나오도록, 일 목록은 저장소 내용(boards/사본_목록.json)으로만 정합니다.
"""
from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation import run_eval  # noqa: E402

BOARDS = "boards"  # 공개 저장소 안의 사본 판 폴더(D-62 ⑤: 판 파일만, 정답은 비공개 저장소)
PLAN = ROOT / "evaluation" / "plans" / "클라우드.json"
RESULT_FILES = ["evaluation/results/클라우드.md", "docs/결과_보고서.md", "docs/결과_보고서.json", "evaluation/plans/클라우드.json",
                "evaluation/results/지문_클라우드.json",
                "docs/점검/자체점검_클라우드.md"]  # 자체 점검(D-78), 리허설은 이것으로 밤사이 보완 에이전트가 봄(D-81)


def jobs_for(kind: str) -> list[dict]:
    if kind == "quick":
        return [{"job": "K-clean-1", "group": "clean", "arm": "code_only", "target": "clean", "budget": 7000, "seed": 1,
                 "run_id": None, "status": "대기"}]
    if kind == "merged":
        return run_eval.merged_plan(targets=BOARDS)
    if kind == "smoke":
        # 미리 본 평가(2026-11-29, 본 평가 전 클라우드 확인): 본 평가와 같은 길(사본 판·구독 토큰으로 AI·정답 저장소 열쇠·채점·
        # 고정 TC·결과 올리기)을 작게. 'AI 미호출'은 사본마다·v2에 씨앗 1번 1,000동작, 'AI 호출'은 첫째 보통·어려운 결함 사본에
        # 본 평가와 같은 7,000동작(2026-11-29 QA 검증: 탐색 설계관은 공통 앞부분 약 4,900동작 뒤에야 불려 600동작으로는 확인이 안 됨)
        jobs = run_eval.merged_plan(targets=BOARDS)
        # 'AI 호출'은 첫째 보통·어려운 결함 사본에만(v2는 모든 사본이 'AI 호출' 2번 — 예전 3번, D-137 — 이라 종류로 고름, 2026-12-02)
        firsts = {next((j["group"] for j in jobs if j.get("kind") == k), None) for k in ("보통", "어려움")} - {None}
        if not firsts:
            firsts = {j["group"] for j in jobs if j["arm"] == "ai_team" and j["seed"] == 2}
        out = []
        for j in jobs:
            if j["seed"] != 1 or (j["arm"] == "ai_team" and j["group"] not in firsts):
                continue
            out.append({**j, "budget": 7000 if j["arm"] == "ai_team" else 1000})
        return out
    if kind == "rehearsal":
        # 리허설(2026-11-29 22시 사용자 결정, D-80): 봉인한 시험 문제는 한 번 쓰면 끝이라 본 평가를 미루고, 봉인 안 쓰는
        # 연습 사본 2장(결함 10개·2개)과 고친 판 v2에 본 평가와 같은 방식·규모(7,000동작)로 돌려 자체 점검(낭비·이상 신호)을 봄.
        # 'AI 미호출' 5번(큰 연습 사본은 씨앗 3개로 다수결까지), 'AI 호출' 3번. 채점은 '결함 하나 되돌린 판'이 있는 이 컴퓨터에서
        # v2(2026-12-06 새벽 사용자 결정 D-124): 잠그기 전 확인을 겸함 — 결함 없는 v2 판 'AI 미호출' 씨앗 1·2·3(새 읽기 방식으로 잘못된 신고 0인지)
        # + v2 바탕 연습 사본 2장·결함 없는 판 'AI 호출' 1번씩(바뀐 AI 설정의 첫 실제 확인, 리허설을 잠금 앞으로 당김)
        # 2026-12-06 저녁 사용자 '3번은 너무 많다, 2번씩'(D-132): 'AI 미호출'은 결함 없는 판 씨앗 1·2, 'AI 호출'은 결함 없는 판(그 방식의
        # 잘못된 신고를 아직 끝까지 확인한 적 없음)과 결함 8개 연습 사본(MP-01, AI가 실제로 찾는지)만. 결함 2개 연습 사본(MP-02)은 뺌
        rows = [("K", "code_only", "clean", 1), ("K", "code_only", "clean", 2),
                ("A", "ai_team", "clean", 1), ("A", "ai_team", "MP-01", 1)]
        return [{"job": f"{p}-{g}-{s}", "group": g, "arm": arm, "budget": 7000, "seed": s, "run_id": None, "status": "대기",
                 "target": "clean" if g == "clean" else f"{PRACTICE}/{g}/virtual-controller.html"} for p, arm, g, s in rows]
    if kind == "recheck":
        # 2026-12-08 사용자 결정(D-134): 리허설 결함 없는 판 'AI 호출'에서 나온 15건을 고친 뒤, 결함 없는 판에서만 두 방식 1번씩 다시 봄
        # (잘못된 신고가 줄었는지, 화면 고침으로 'AI 미호출'에 새 신고가 생기지 않았는지). 결함 8개 연습 사본은 찾는 쪽을 안 바꿔 다시 안 돌림
        return [j for j in jobs_for("rehearsal") if j["group"] == "clean" and j["seed"] == 1]
    raise SystemExit(f"실행 종류는 quick, smoke, merged, rehearsal 또는 recheck: {kind}")


PRACTICE = "evaluation/practice_merged_v2"  # 봉인 밖 연습 사본(리허설용). v2 바탕(2026-12-05 연습 문제 10개를 v2 판에 합침, D-124). v1은 evaluation/practice_merged


def _compact(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def cmd_matrix(kind: str) -> int:
    jobs = jobs_for(kind)
    PLAN.parent.mkdir(parents=True, exist_ok=True)
    PLAN.write_text(json.dumps({"made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": f"cloud-{kind}",
                                "ai_cap_usd": None, "jobs": jobs}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    row = lambda j: {"job": j["job"], "target": j["target"], "seed": j["seed"], "budget": j["budget"]}
    print("matrix=" + _compact({"include": [row(j) for j in jobs if j["arm"] == "code_only"]}))
    print("ai_matrix=" + _compact({"include": [row(j) for j in jobs if j["arm"] == "ai_team"]}))
    print("kind=" + kind)
    return 0


def judge(run_dir: Path) -> tuple[str, str | None, dict | None]:
    """(상태, 실패 이유, 원장). 상태는 '끝남' 또는 '실패'."""
    ledger = run_dir / "ledger.json"
    rc_f = run_dir / "exit_code"
    rc = int(rc_f.read_text(encoding="utf-8").strip() or -1) if rc_f.exists() else None
    if not ledger.exists():
        why = ("시간 상한 넘음(결과 기록 파일 없음)" if rc == 124 else
               "결과 기록 파일 없음" + (f"(종료 코드 {rc})" if rc is not None else "(일이 중단되어 기록이 안 끝남)"))
        return "실패", why, None
    led = json.loads(ledger.read_text(encoding="utf-8"))
    if rc is None:   # 2026-12-06 보완: 종료 코드 파일이 없으면 일이 중간에 끊긴 것(취소·강제 종료) — 원장이 있어도 완주로 보지 않음
        return "실패", "종료 코드 없음(일이 중간에 끊김)", led
    if rc != 0:
        return "실패", ("시간 상한 넘음" if rc == 124 else f"종료 코드 {rc}"), led
    why = run_eval.failure_reason(led)
    return ("실패", why, led) if why else ("끝남", None, led)


def cmd_check(run_dir: str) -> int:
    status, why, led = judge(Path(run_dir))
    print(f"{Path(run_dir).name}: {status}" + (f" — {why}" if why else ""))
    msg = run_eval.limit_message(led) if led else None
    if status != "끝남" and msg:   # 다시돌리기.yml이 '실패한 단계' 기록에서 한도 문구와 초기화 시각을 읽음(2026-12-06 보완)
        at = ((led or {}).get("counts") or {}).get("ai_stopped_at")
        print(f"구독 한도 문구: {msg}" + (f" (멈춘 시각 {at})" if at else ""))
    return 0 if status == "끝남" else 1


def _tries(dl_dir: Path, job: str) -> list[tuple[int, Path]]:
    """일 하나의 시도별 내려받은 폴더(시도 번호 순). 결과물 이름은 run-<일>.try<시도>(2026-12-06 보완: 예전엔 run-<일> 하나를
    시도마다 덮어써서, 한도로 멈춘 앞 시도의 원장과 사용량이 사라졌음). 옛 이름 run-<일>은 시도 0으로 봄."""
    out = []
    for p in dl_dir.glob(f"run-{job}*"):
        rest = p.name[len(f"run-{job}"):]
        if rest == "":
            out.append((0, p))
        elif rest.startswith(".try") and rest[4:].isdigit():
            out.append((int(rest[4:]), p))
    return sorted(out)


def _cost(led: dict | None) -> float:
    return round(sum(c.get("total_cost_usd") or 0 for c in (led or {}).get("calls") or []), 3)


def cmd_collect(dl: str, kind: str) -> int:
    dl_dir = Path(dl)
    jobs = jobs_for(kind)
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    for j in jobs:
        dst = runs / j["job"]
        tries = _tries(dl_dir, j["job"])
        earlier = []
        for k, (n_try, src) in enumerate(tries):
            if dst.exists():   # 앞 시도(또는 이 컴퓨터의 옛 폴더)는 옆으로 옮기고 가장 나중 시도를 씀(2026-12-05 전체 점검 C6)
                n = 1
                while dst.with_name(f"{dst.name}.이전{n}").exists():
                    n += 1
                shutil.move(str(dst), str(dst.with_name(f"{dst.name}.이전{n}")))
            shutil.move(str(src), str(dst))
            if k < len(tries) - 1:   # 앞 시도의 상태·사용량은 기록으로 남김(사용량은 합계에 더함, AGENTS 3절)
                st, why0, led0 = judge(dst)
                earlier.append({"try": n_try, "status": st, "fail_reason": why0, "cost_usd": _cost(led0)})
        gz = dst / "steps.jsonl.gz"
        if gz.exists() and not (dst / "steps.jsonl").exists():
            with gzip.open(gz, "rb") as fi, open(dst / "steps.jsonl", "wb") as fo:
                shutil.copyfileobj(fi, fo)
        if earlier:
            j["earlier"] = earlier
        if j["target"].startswith(BOARDS + "/"):
            j["target"] = "p3-sealed/targets/" + j["target"][len(BOARDS) + 1:]  # 채점은 봉인 폴더의 정답을 봄
        if not dst.exists():
            j.update(status="실패", fail_reason="기록을 내려받지 못함(일이 시작되지 않았거나 올리기 실패)")
            continue
        status, why, led = judge(dst)
        j.update(status=status, run_id=j["job"])
        if why:
            j["fail_reason"] = why
        if led:
            j["summary"] = {"actions": led["counts"]["actions"], "confirmed": led["counts"]["confirmed"],
                            "exec_errors": led["counts"].get("exec_errors"), "cost_usd": _cost(led),
                            "ai_waits": len(led["counts"].get("ai_waits") or [])}
        if earlier:   # 이 일 전체가 쓴 사용량 = 앞 시도들 + 마지막 시도(앞 시도에서 쓴 것도 버리지 않고 셈)
            j["cost_all_tries_usd"] = round(sum(e["cost_usd"] for e in earlier) + (j.get("summary") or {}).get("cost_usd", 0), 3)
    PLAN.parent.mkdir(parents=True, exist_ok=True)  # 공개 저장소에는 옛 계획 폴더가 없음(2026-11-29 클라우드 빠른 확인이 찾음)
    PLAN.write_text(json.dumps({"made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": f"cloud-{kind}",
                                "ai_cap_usd": None, "jobs": jobs}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    done = sum(1 for j in jobs if j["status"] == "끝남")
    print(f"모음: 일 {len(jobs)}개 중 끝남 {done}, 실패 {len(jobs) - done} → {PLAN.relative_to(ROOT).as_posix()}")
    for j in jobs:
        if j["status"] != "끝남":
            print(f"  실패 {j['job']}: {j.get('fail_reason')}")
        if j.get("earlier"):
            print(f"  다시 돈 일 {j['job']}: 앞 시도 {len(j['earlier'])}번(사용량 합계 API 환산 약 ${j.get('cost_all_tries_usd', 0)}, 실제 청구 아님)")
    return 0


def _git(*args, cwd: Path) -> str:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 실패: {r.stderr.strip()[-300:]}")
    return r.stdout


def cmd_publish(gh_run: str) -> int:
    """results 가지에 결과 문서만 올림. GitHub Actions의 채점 단계(쓰기 권한은 이 단계에만)에서 씀."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    # 같은 저장소의 작업 트리(worktree)로 씀: 내려받기 단계가 남긴 인증 설정을 그대로 써서 올릴 수 있음
    work = ROOT.parent / "_results_branch"
    if work.exists():
        shutil.rmtree(work)
    has = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", "origin", "results"], cwd=str(ROOT),
                         capture_output=True).returncode == 0
    if has:
        _git("fetch", "--depth", "1", "origin", "results:refs/remotes/origin/results", cwd=ROOT)
        _git("worktree", "add", "-B", "results", str(work), "origin/results", cwd=ROOT)
    else:
        _git("worktree", "add", "--detach", str(work), cwd=ROOT)
        _git("checkout", "--orphan", "results", cwd=work)
        _git("rm", "-rf", "--quiet", ".", cwd=work)
    dest = work / f"{stamp}_{gh_run}"
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for rel in RESULT_FILES:
        p = ROOT / rel
        if p.exists():
            shutil.copy2(p, dest / p.name)
            n += 1
    _git("add", "-A", cwd=work)
    _git("-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
         "commit", "-m", f"결과 문서({stamp}, 실행 {gh_run})", cwd=work)
    _git("push", "origin", "results", cwd=work)
    print(f"results 가지에 문서 {n}개 올림 → {dest.name}/")
    return 0


def main(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    if not args:
        raise SystemExit(__doc__)
    cmd, rest = args[0], args[1:]
    if cmd == "matrix" and len(rest) == 1:
        return cmd_matrix(rest[0])
    if cmd == "check" and len(rest) == 1:
        return cmd_check(rest[0])
    if cmd == "collect" and len(rest) == 2:
        return cmd_collect(*rest)
    if cmd == "publish" and len(rest) == 1:
        return cmd_publish(rest[0])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
