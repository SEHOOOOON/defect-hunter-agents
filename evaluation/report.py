"""결과표 생성기(PLAN 8-6): 계획 파일의 실행들을 원장에서 모아 비교군별·묶음별·층별 표를 만듭니다. 숫자는 손으로 옮기지 않습니다.

- 변형판 실행: 매칭 규칙(D-37)으로 이슈를 심은 결함에 맞춥니다(이미 맞춘 결과가 있으면 다시 쓰지 않음).
- 정상판 실행: 결함 후보(알려진·보류 제외)를 헛경보로, 기준 밖 의심은 따로 셉니다.
- 기존 회귀 TC(가-2): 변형판마다 한 번 돌린 결과(baseline_tc.json)를 씁니다. 1층으로만 견줍니다.
- AI 몫: 같은 판에서 'AI 팀'이 찾고 '코드만'이 못 찾은 결함.

실행: python -m evaluation.report evaluation/plans/리허설.json [--with-tc]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation import baseline_tc, match  # noqa: E402

LAYERS = ("1층", "2층", "기준 밖")
# 사람이 채우는 파일(본 평가 뒤). 없으면 '사람 판정 전'으로 표시합니다.
HUMAN = ROOT / "evaluation" / "results" / "사람_판정.yaml"   # {실행ID: {신고ID: {판정: 진짜 결함|잘못된 신고, 묶음: …}}}
MISSED = ROOT / "evaluation" / "results" / "놓친원인.yaml"   # {"판/결함/방식": 가|나|다|라}
# 놓친 원인(D-100 4분류, 2026-12-02 이름 맞춤): 열쇠는 옛 이름 그대로(사람이 적은 놓친원인.yaml과 맞음)
MISS_NAME = {"못 감": "도달 못 함(그 조작·조건까지 가지 않아 증상이 안 남)",
             "못 알아봄": "도달했지만 감지 못 함(증상은 났지만 규칙이 없거나 AI가 '설명됨'으로 봄)",
             "확인에서 빠짐": "재현 실패(찾았지만 새 창 다시 해 보기 실패·확인 상한)",
             "실행 무효": "실행 무효(그 판의 실행이 유효하지 않음: 인프라·AI 실패·예산 중단)",
             "묻힘": "묻힘(알려진 결함과 겉모습이 같음, v1 원본에만)"}
# AI 기여 나누기(D-100 보완 1): 찾은 신고가 어느 부분에서 나왔나
SOURCE_NAME = {"공통": "공통 탐색(두 방식이 같은 코드 조합·비교 틀)", "AI 방향": "실행 중 AI가 고른 방향(탐색 설계관의 차터·위험 가설·관계 가설)",
               "의미": "의미 판정(AI가 안내 문구의 뜻을 판정)", "기준 밖": "기준 밖 검토(AI)", "상식 규칙": "AI가 제안·사람이 승인한 상식 규칙",
               "걷기": "무작위 길게 누르기(코드)", "규칙 밖 탐색": "규칙 밖 탐색관의 의심(AI, 규칙 카드 없이 요구사항·화면으로 봄)",
               "규칙 밖 방향": "규칙 밖 탐색관이 고른 방향(그 AI의 탐색 계획에서 판정 코드가 잡음)", "모름": "알 수 없음"}
# 결함 묶음(D-23) 글자 → 쉬운 이름. 표에는 이름만 씁니다.
GROUP_NAME = {"가": "범위·단위", "나": "차단", "다": "대상·적용", "라": "표시", "마": "안내·문구", "바": "유지·일치", "밖": "규칙 밖"}
gname = lambda g: GROUP_NAME.get(g, g or "-")
AUTO_MIN = 3  # 자동 등록 후보: 묶음에서 맞은 신고가 이만큼 이상이고 잘못된 신고 0(D-46)


def human_load(led: dict) -> dict:
    """실행 하나에서 사람에게 넘어간 것과 프로그램이 이미 정한 기준으로 걸러 낸 것(실무 부담, D-50)."""
    sem = (led.get("semantic") or {}).get("counts") or {}
    out = led.get("outside") or {}
    found = led.get("found", [])
    return {
        "새 신고": sum(1 for f in found if not f.get("known_issue")),
        "안내 애매": sem.get("ambiguous", 0) or 0,
        # 전제 안 맞음(조건이 달라 확인 못 함, 2026-12-08)도 버리지 않고 사람에게 넘어간 것으로 셈
        "규칙 밖 의심": sum(1 for s in out.get("suspects") or [] if (s.get("repro") or {}).get("reproduced", 0) >= 1
                       or (s.get("repro") or {}).get("precondition_failed", 0) > 0),
        "규칙 질문": len(out.get("rule_questions") or []),
        "두 번 중 한 번만": sum(1 for s in led.get("suspects", []) if str(s.get("status", "")).startswith("경합")),
        "알려진 결함 다시 찾음": sum(1 for f in found if f.get("known_issue")) + len(out.get("known_refound") or []),
    }


LOAD_TO_HUMAN = ("새 신고", "안내 애매", "규칙 밖 의심", "규칙 질문", "두 번 중 한 번만")


def _yaml(path: Path) -> dict:
    import yaml
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def variant_folder(target: str) -> Path | None:
    p = (ROOT.parent / target) if target.startswith("p3-sealed") else (ROOT / target)
    if target in ("clean", "original"):
        return None
    folder = p.parent
    if folder.parent.name == "targets":  # 봉인: targets/EV-01 → EV-01(정답이 있는 폴더)
        folder = folder.parent.parent / folder.name
    return folder if (folder / "spec.json").exists() else None


_SRC_CACHE: dict = {}


def issue_source(run_id: str, issue_id: str) -> str:
    """신고 하나가 어느 부분에서 나왔나(SOURCE_NAME 열쇠). 실행 원장의 신고 종류와, 증거 단계가 속한 탐색 계획 번호로 정함."""
    if run_id not in _SRC_CACHE:
        rd = ROOT / "runs" / run_id
        led = json.loads((rd / "ledger.json").read_text(encoding="utf-8"))
        ch = {}
        sp = rd / "steps.jsonl"
        if sp.exists():
            for ln in sp.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    r = json.loads(ln)
                    ch.setdefault(r.get("id"), r.get("charter_id"))
        out_ids = {x["id"] for x in ((led.get("outside") or {}).get("suspects") or [])}
        _SRC_CACHE[run_id] = ({f["id"]: f for f in led.get("found", [])}, out_ids, ch)
    found, out_ids, ch = _SRC_CACHE[run_id]
    if issue_id in out_ids:
        return "규칙 밖 탐색" if str(issue_id).startswith("F-") else "기준 밖"
    f = found.get(issue_id) or {}
    if f.get("kind") == "semantic":
        return "의미"
    if f.get("kind") == "common_rule":
        return "상식 규칙"
    cid = f.get("charter_id") or next((ch.get(e) for e in reversed(f.get("evidence") or []) if ch.get(e)), None)
    if not cid:
        return "모름"
    base = cid.split(":")[0]
    if base.startswith("CH-F"):
        return "규칙 밖 방향"   # 규칙 밖 탐색관이 낸 탐색 계획에서 판정 코드가 잡은 것(D-117)
    if base.startswith(("CH-A", "FA")):
        return "AI 방향"
    if base.startswith("CH-W"):
        return "걷기"
    if base.startswith(("CH-C", "CH-S", "CH-T", "CH-M", "CH-V", "CH-IM", "PB-", "PB2-", "CH-SKELETON")):
        return "공통"
    return "AI 방향" if ":" in cid else "모름"   # 그 밖의 관계 가설 번호는 탐색 설계관이 낸 것


def spec_defects(folder: Path) -> tuple[str, list[dict]]:
    """(사본 이름, 결함 목록) — 채점 결과(match.py)의 결함 칸과 같은 모양, 아무도 못 찾음. 끝난 실행이 없는 사본을 분모에 남길 때 씀."""
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    pf = folder / "proof.json"
    proofs = json.loads(pf.read_text(encoding="utf-8")).get("proofs", []) if pf.exists() else []
    observable = {p["defect_id"] for p in proofs if p.get("observable")}
    return spec["variant_id"], [{"defect_id": d["defect_id"], "group": d.get("group"), "layer": d.get("layer"), "type": d.get("type"),
                                 "observable": d["defect_id"] in observable, "found_by": None, "pointed_by_question": None,
                                 "near_miss": None, "hard": d.get("hard"), "area": d.get("area"), "first_action": None}
                                for d in spec.get("defects", [])]


def load_match(run_id: str, folder: Path) -> dict:
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    f = ROOT / "runs" / run_id / f"match_{spec['variant_id']}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return match.match(ROOT / "runs" / run_id, folder)


def frac(a: int, b: int) -> str:
    return f"{a}/{b}" + (f" ({100 * a / b:.0f}%)" if b else "")


def cp_interval(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """정확 이항 구간(Clopper–Pearson, 분석 계획 2-9). 외부 라이브러리 없이 이항 누적 확률을 이분법으로 풂.
    아래 끝: P(X ≥ k; p) = (1−conf)/2 인 p, 위 끝: P(X ≤ k; p) = (1−conf)/2 인 p."""
    from math import comb
    if n == 0:
        return (0.0, 1.0)
    a = (1 - conf) / 2
    cdf = lambda x, p: sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(0, x + 1))

    def bisect(go_up):  # go_up(mid)가 참이면 답이 mid보다 큼
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if go_up(mid) else (lo, mid)
        return (lo + hi) / 2
    lower = 0.0 if k == 0 else bisect(lambda p: 1 - cdf(k - 1, p) < a)  # P(X ≥ k)는 p가 클수록 커짐
    upper = 1.0 if k == n else bisect(lambda p: cdf(k, p) > a)  # P(X ≤ k)는 p가 클수록 작아짐
    return (lower, upper)


def consolidate(a: dict) -> None:
    """같은 판을 여러 번 돌린 방식의 '찾음' = 계획한 횟수의 절반 이상 찾음(3번 중 2번, 2번 중 1번, 1번 중 1번).
    v1·v2 3번(분석 계획 2-2)은 예전 다수결과 같고, v2 본 평가 2번(D-137)은 2번 중 1번 이상."""
    for key in set(a["hits"]) | set(a["miss_d"]):
        # 분모는 계획한 횟수(무효·실패 실행 포함, 2026-12-05 전체 점검 C4: 예전엔 유효 실행 수라 3번 중 2번이 무효면 1번 찾음도 '찾음')
        tries, hits = max(a["tries"][key[0]], a.get("planned", {}).get(key[0], 0)), a["hits"].get(key, 0)
        if hits and hits * 2 >= tries:
            a["defects"][key] = {**a["found_d"][key], "hits": f"{hits}/{tries}"}
        else:
            base = a["miss_d"].get(key) or a["found_d"][key]
            a["defects"][key] = {**base, "found_by": None, "hits": f"{hits}/{tries}"}


def build(plan_path: Path, with_tc: bool, extra_plans: list[Path] | None = None) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    for ep in extra_plans or []:  # 여러 실행기로 나눠 돌린 계획 조각을 합침
        plan["jobs"] += json.loads(ep.read_text(encoding="utf-8"))["jobs"]
    arms = defaultdict(lambda: {"defects": {}, "ran": set(), "issues": 0, "matched": 0, "dup": 0, "unmatched": 0, "known": 0,
                                "outside_total": 0, "outside_matched": 0, "q_pointed": 0, "cost": 0.0, "coverage": [], "load": [], "runs": 0, "clean_fa": [], "rows": [],
                                "tries": defaultdict(int), "hits": {}, "found_d": {}, "miss_d": {}, "by_seed": defaultdict(int),
                                "seed_found": defaultdict(set), "seed_ran": set(), "src": {}, "invalid": set(), "planned": defaultdict(int)})  # 씨앗별 찾은 결함(짝 비교, 5-15), 출처·무효 실행
    defects_all = {}
    tc_done = {}
    res_author = {}  # 판 → 출제 모델(시험 문제판만)
    not_done = []  # 분석 계획 v2 4절: 모든 일은 '끝남' 또는 '실패'로 결과표에 남김(빼지 않음)
    ops = {"lost_cost": defaultdict(float), "retried": [], "waited": []}   # 운영 기록(분석 계획 v2 5-13·5-15, 2026-12-06 보완)
    for job in plan["jobs"]:
        # 실패하거나 다시 돌려 버려진 시도가 쓴 AI 사용량(끝난 실행 합계 밖) — 예전엔 끝난 실행만 더해 사용량이 낮게 보였음
        lost = sum(e.get("cost_usd") or 0 for e in job.get("earlier") or [])
        if job["status"] != "끝남":
            lost += (job.get("summary") or {}).get("cost_usd") or 0
        ops["lost_cost"][job["arm"]] += lost
        if job.get("earlier"):
            ops["retried"].append(f"{job['job']}(앞 시도 {len(job['earlier'])}번)")
        if (job.get("summary") or {}).get("ai_waits"):
            ops["waited"].append(f"{job['job']}({job['summary']['ai_waits']}번)")
        if job["status"] != "끝남" or not job.get("run_id"):
            vname = str(job["target"]).rstrip("/").split("/")[-2] if "/" in str(job["target"]) else str(job["target"])
            arms[job["arm"]]["invalid"].add(vname)
            arms[job["arm"]]["planned"][vname] += 1
            not_done.append({"job": job["job"], "arm": job["arm"], "target": job["target"], "seed": job.get("seed"),
                             "status": job["status"], "why": (job.get("fail_reason") or str(job.get("error") or ""))[:120]})
            # 2026-12-12 검수: 끝난 실행이 하나도 없는 사본의 결함도 분모에 남김(D-136 '끝내 실패한 실행도 분모에, 못 찾음처럼').
            # 예전엔 결함 목록을 끝난 실행의 채점 결과에서만 모아, 그 사본의 실행이 모두 실패하면 결함이 분모에서 통째로 빠졌음
            folder = variant_folder(job["target"]) if job["target"] not in ("clean", "original") else None
            if folder is not None:
                v, ds = spec_defects(folder)
                for d in ds:
                    defects_all.setdefault((v, d["defect_id"]), d)
                if with_tc and v not in tc_done:   # 고정 TC 기준선은 탐색 실행과 상관없이 판마다 한 번
                    f = folder / "baseline_tc.json"
                    tc_done[v] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else baseline_tc.evaluate(folder)
            continue
        a = arms[job["arm"]]
        led = json.loads((ROOT / "runs" / job["run_id"] / "ledger.json").read_text(encoding="utf-8"))
        a["runs"] += 1
        a["cost"] += sum(c.get("total_cost_usd") or 0 for c in led["calls"])
        a["load"].append({"run": job["run_id"], "target": job["target"], **human_load(led)})
        cov = led.get("coverage") or {}
        if cov.get("reachable_total"):
            a["coverage"].append(cov["reachable_filled"] / cov["reachable_total"])
        outside = (led.get("outside") or {}).get("suspects") or []
        a["outside_total"] += sum(1 for s in outside if (s.get("repro") or {}).get("reproduced") == 2)
        folder = variant_folder(job["target"])
        if job["target"] == "clean":
            fa = [f for f in led.get("found", []) if not f.get("known_issue")]
            a["clean_fa"].append({"run": job["run_id"], "false_alarms": len(fa), "outside": len(outside),
                                  "outside_repro2": sum(1 for s in outside if (s.get("repro") or {}).get("reproduced") == 2),
                                  # 2026-12-12 사용자 결정(D-138): ②에는 사람이 '잘못된 신고'로 가린 의심만 셈 → 의심 ID와 증거 단계를 넘김
                                  "outside2": [{"id": s["id"], "ev": list(s.get("evidence_ids") or [])} for s in outside
                                               if (s.get("repro") or {}).get("reproduced") == 2],
                                  "ids": [f["id"] for f in fa]})
            continue
        if folder is None:
            continue
        m = load_match(job["run_id"], folder)
        a["ran"].add(m["variant"])  # 이 비교군이 실제로 돌린 판(안 돌린 판의 결함은 '놓침'이 아니라 '안 돌림')
        sp = folder / "spec.json"
        if sp.exists():
            # 출제 모델 칸이 생기기 전(2026-11-28) 출제는 모두 기본 모델 claude-opus-5-5로 냄(잠금 기록 docs/고정/*의 model과 같음).
            # 2026-11-29(검수): 합친 사본은 결함마다 출제 모델이 달라 결함 단위로 읽음
            spj = json.loads(sp.read_text(encoding="utf-8"))
            for d0 in spj.get("defects", []):
                au = d0.get("author_model") or spj.get("author_model")
                res_author[(m["variant"], d0["defect_id"])] = au if au and not str(au).startswith("섞임") else "claude-opus-5-5"
        a["tries"][m["variant"]] += 1
        a["planned"][m["variant"]] += 1
        a["seed_ran"].add((m["variant"], job.get("seed")))
        for d in m["defects"]:
            key = (m["variant"], d["defect_id"])
            defects_all.setdefault(key, d)
            if d.get("found_by"):
                try:
                    a["src"].setdefault(key, set()).add(issue_source(job["run_id"], d["found_by"]))
                except (OSError, ValueError):
                    a["src"].setdefault(key, set()).add("모름")
                a["hits"][key] = a["hits"].get(key, 0) + 1
                a["found_d"].setdefault(key, d)
                a["seed_found"][job.get("seed")].add(key)
                if d.get("observable", True):
                    a["by_seed"][job.get("seed")] += 1
            else:
                a["miss_d"].setdefault(key, d)
        a["issues"] += m["issues"]
        a["matched"] += m["matched"]
        a["dup"] += m["duplicates"]
        a["unmatched"] += m["unmatched"]
        a["known"] += m.get("known", 0)
        a["q_pointed"] += sum(1 for d in m["defects"] if d.get("pointed_by_question") and not d.get("found_by"))
        a["outside_matched"] += sum(1 for r in m["rows"] if r.get("kind") == "outside" and r["status"] in ("찾음", "중복"))
        a["rows"] += [{**r, "run": job["run_id"], "variant": m["variant"]} for r in m["rows"]]
        if with_tc and m["variant"] not in tc_done:
            f = folder / "baseline_tc.json"
            tc_done[m["variant"]] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else baseline_tc.evaluate(folder)
    for arm in list(arms):
        consolidate(arms[arm])
    if with_tc and tc_done:
        t = arms["baseline_tc"]
        for v, r in tc_done.items():
            not_done += tc_not_done(v, r)
            if r.get("failed"):  # 시험 명령 실패: '실패'로 남김(분석 계획 v2 5-12)
                continue
            t["ran"].add(v)
            for d in r["defects"]:
                base = {k: x for k, x in defects_all.get((v, d["defect_id"]), d).items() if k != "first_action"}
                t["defects"][(v, d["defect_id"])] = {**base, "found_by": ",".join(d["found_by"] or []) or None}
    return {"plan": plan_path.name, "arms": arms, "defects_all": defects_all, "author": res_author, "not_done": not_done, "ops": ops,
            "merge": merge_summary(plan["jobs"])}


def merge_summary(jobs: list[dict]) -> list[dict] | None:
    """사본을 합칠 때 받은 수·뺀 수와 이유 분류(사본 폴더 옆 summary_merge.json, 수와 분류만 — 결함 내용은 없음).
    사본 판 경로 '<뿌리>/targets/<사본>/…'의 <뿌리>에서 찾음(봉인 p3-sealed, 연습 evaluation/practice_merged)."""
    for j in jobs:
        t = j.get("target") or ""
        if "/targets/" in t:
            root = t.split("/targets/")[0]
            f = (ROOT.parent / root if root.startswith("p3-sealed") else ROOT / root) / "summary_merge.json"
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    return None


# 쉬운 이름(docs/용어풀이.md). 2026-11-29 사용자 결정(D-62 ⑨·①): 공통 시험 축은 AI가 미리 만든 것이라 'AI 없이' 대신
# '탐색 중 AI 미호출', 'P1 TC만'은 'P1보다 낫다'로 읽히지 않게 '고정 TC 7개 기준선'
ARM = {"code_only": "탐색 중 AI 미호출", "ai_team": "탐색 중 AI 호출", "baseline_tc": "고정 TC 7개 기준선"}
LAYER_NAME = {"1층": "P1 기준", "2층": "추가 기준", "기준 밖": "규칙 밖"}


def render(res: dict) -> str:
    arms, allk = res["arms"], res["defects_all"]
    den = [k for k, d in allk.items() if d.get("observable", True)]
    an = lambda x: ARM.get(x, x)
    L = [f"# 결과표 — {res['plan']}", "",
         "- 읽는 법: '찾은 결함'은 결함 심은 판에 일부러 넣은 결함 중 몇 개를 찾았는지입니다(예: 4/7 = 7개 중 4개).",
         "- 분모는 그 방식으로 **실제로 돌려 본 판**의 결함만 셉니다. 아직 안 돌려 본 판은 '안 돌림'으로 적고 점수에 넣지 않습니다.",
         "- P1 기준 = P1과 같은 기준으로 본 결함, 추가 기준 = 안내 문구 등 P3에서 더 본 결함, 규칙 밖 = 규칙 카드로는 판정하지 않는 결함입니다.",
         "- 모든 숫자는 실행 기록에서 프로그램이 만든 것입니다(손으로 옮기지 않음). 용어는 `docs/용어풀이.md`.", "",
         "- 같은 판을 여러 번 돌린 방식(v1 본 평가는 'AI 미호출'이 3번, v2 본 평가는 'AI 호출'이 사본마다 2번)은 **계획한 횟수의 절반 이상 찾은 결함을 '찾음'**으로 셉니다(3번 중 2번, 2번 중 1번; D-137). "
         "분모는 계획한 횟수라 무효·실패 실행도 들어갑니다. 칸의 '1/2'는 2번 중 찾은 횟수이고, 씨앗별 찾은 수(한 번 돌렸을 때 찾는 양)는 따로 적습니다.",
         "- 두 방식 모두 **본 평가 전에 AI가 만든 공통 시험 축**(무엇을 어떤 조건에서 눌러 볼지 목록)을 똑같이 씁니다. '탐색 중 AI 미호출'은 'AI가 전혀 없는 방식'이 아닙니다.",
         "- 찾은 비율 옆 대괄호는 **참고용** 정확 이항 구간(95%)입니다. 결함끼리 서로 상관없다는 가정이 필요하고 상관은 반영하지 않았습니다. 주 결과는 '찾은 수 / 시험한 수'와 사본별 표입니다.", "",
         ] + tested_section(res) + by_board_section(res, den) + not_done_section(res) + [
         "## 1. 방식별로 찾은 결함(모든 판을 더함)", "",
         "| 방식 | 실행 수 | 찾은 결함(전체) | P1 기준 | 추가 기준 | 규칙 밖 | 신고 수 | 결함과 맞은 신고 | 같은 결함 겹친 신고 | 결함과 안 맞은 신고 | 알려진 결함 다시 찾음 | 규칙 밖 의심(맞음/전체) | 규칙 질문으로 자리만 짚음(찾은 결함에 안 넣음) | AI 사용량(API 환산) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, a in arms.items():
        mine = [k for k in den if k[0] in a["ran"]]
        got = [k for k in mine if a["defects"].get(k, {}).get("found_by")]
        by = {ly: frac(sum(1 for k in got if allk[k].get("layer") == ly), sum(1 for k in mine if allk[k].get("layer") == ly)) for ly in LAYERS}
        runs = a["runs"] if arm != "baseline_tc" else "-"
        lo, hi = cp_interval(len(got), len(mine))
        ci = f" [{100 * lo:.0f}~{100 * hi:.0f}%]" if mine else ""
        L.append(f"| {an(arm)} | {runs} | {frac(len(got), len(mine))}{ci} | {by['1층']} | {by['2층']} | {by['기준 밖']} | {a['issues']} | {a['matched']} | "
                 f"{a['dup']} | {a['unmatched']} | {a['known']} | {a['outside_matched']}/{a['outside_total']} | {a['q_pointed']} | ${a['cost']:.2f} |")
    for arm, a in arms.items():
        seeds = {sd: n for sd, n in a["by_seed"].items() if sd is not None}
        multi = [k for k, d in a["defects"].items() if str(d.get("hits", "1/1")).split("/")[1] not in ("1",)]
        if arm == "baseline_tc" or not multi:
            continue
        once = sorted(k for k, d in a["defects"].items() if d.get("hits", "").startswith("1/") and not d.get("found_by"))
        L.append(f"- {an(arm)}: 씨앗별 찾은 결함 수(판을 모두 더함) " + ", ".join(f"씨앗 {sd} {n}개" for sd, n in sorted(seeds.items())) +
                 (f" → 최소 {min(seeds.values())}, 최대 {max(seeds.values())}" if seeds else "") +
                 f". 1번만 찾아 '찾음'에 안 넣은 결함 {len(once)}개" + (": " + ", ".join(f"{v}/{d}" for v, d in once) if once else "") +
                 # D-137: 2번 중 1번이면 '찾음'이라 넓게 셈 → 매번 찾은 결함 수를 같이 적어 한 번 돌렸을 때의 양을 가늠하게 함
                 f". 돌린 횟수마다 모두 찾은 결함 {sum(1 for d in a['defects'].values() if d.get('found_by') and len(set(str(d.get('hits', '')).split('/'))) == 1)}개")
    L += ["", "## 2. 결함 묶음별(찾음/돌려 본 수)", "", "| 묶음 | 결함 수 | " + " | ".join(an(x) for x in arms) + " |",
          "|---|---|" + "---|" * len(arms)]
    for g in sorted({allk[k].get("group") for k in den}):
        ks = [k for k in den if allk[k].get("group") == g]
        L.append(f"| {gname(g)} | {len(ks)} | " + " | ".join(
            f"{sum(1 for k in ks if arms[x]['defects'].get(k, {}).get('found_by'))}/{sum(1 for k in ks if k[0] in arms[x]['ran'])}" for x in arms) + " |")
    L += ["", "## 3. 결함 하나하나", "", "- 괄호 안 숫자는 그 결함이 처음 드러난 누르기 순번입니다(작을수록 빨리 찾음).", "",
          "| 판 | 결함 | 묶음 | 기준 | " + " | ".join(an(x) for x in arms) + " |", "|---|---|---|---|" + "---|" * len(arms)]
    for k in sorted(den):
        d = allk[k]
        cells = []
        for x in arms:
            f = arms[x]["defects"].get(k, {})
            if k[0] not in arms[x]["ran"]:
                cells.append("안 돌림")
                continue
            h = f" {f['hits']}" if f.get("hits") and not str(f["hits"]).endswith("/1") else ""
            cells.append(("찾음" + h + (f" ({f['first_action']}번째)" if f.get("first_action") else "")) if f.get("found_by") else "놓침" + h)
        L.append(f"| {k[0]} | {k[1]} | {gname(d.get('group'))} | {LAYER_NAME.get(d.get('layer'), d.get('layer'))} | " + " | ".join(cells) + " |")
    if "ai_team" in arms and "code_only" in arms:
        both = [k for k in den if k[0] in arms["ai_team"]["ran"] and k[0] in arms["code_only"]["ran"]]
        share = [k for k in both if arms["ai_team"]["defects"].get(k, {}).get("found_by") and not arms["code_only"]["defects"].get(k, {}).get("found_by")]
        lost = [k for k in both if arms["code_only"]["defects"].get(k, {}).get("found_by") and not arms["ai_team"]["defects"].get(k, {}).get("found_by")]
        L += ["", "## 4. AI가 보탠 것(두 방식을 모두 돌려 본 판만 비교)", "",
              "- 비교한 판: " + (", ".join(f"{v}({compare_kind(arms, v)})" for v in sorted({k[0] for k in both})) or "없음"),
              "- '같은 조건 비교(3 대 3)' = 두 방식 모두 3번 돌려 다수결로 견줌. '예비 비교' = 한쪽이 1번뿐이라 운과 AI 효과를 가르지 못함. "
              "v2 본 평가는 'AI 미호출'이 1번이라 늘 예비 비교이고, 주 비교는 아래 '씨앗 1끼리 짝 비교'(분석 계획 v2판 5-6).",
              f"- 탐색 중 AI 호출일 때만 찾은 결함 {len(share)}개: " + (", ".join(f"{v}/{d}" for v, d in share) or "없음"),
              f"- 탐색 중 AI 미호출로는 찾았는데 AI 호출일 때 놓친 결함 {len(lost)}개: " + (", ".join(f"{v}/{d}" for v, d in lost) or "없음")]
        # 2026-11-29(D-79, 결과 전): 씨앗 1끼리 짝 비교(v1 보조, v2 주 비교 D-100). 씨앗이 같으면 공통 앞부분(v1 약 4,900·v2 약 2,980동작)이 똑같아
        # 차이는 그 뒤 구간(AI 설계 vs 무작위 누르기)과 AI 판정에서만 생김. '예비 비교'(AI 1번 vs 다수결 3번)를 보완
        pair = sorted({v for (v, sd) in arms["ai_team"]["seed_ran"] if sd == 1 and (v, 1) in arms["code_only"]["seed_ran"]})
        if pair:
            dset = {k for k in den if k[0] in pair}
            ai1 = arms["ai_team"]["seed_found"].get(1, set()) & dset
            co1 = arms["code_only"]["seed_found"].get(1, set()) & dset
            L += ["", "### 씨앗 1끼리 짝 비교(보조, 분석 계획 v2 5-15)", "",
                  "- 두 방식 모두 씨앗 1로 돌린 판만 견줌. 씨앗이 같으면 공통 앞부분이 똑같아, 차이는 그 뒤 구간과 AI 판정에서만 생김. "
                  "방식마다 1번씩이라 운을 가르지 못하는 것은 '예비 비교'와 같음.",
                  f"- 판 {len(pair)}장({', '.join(pair)}), 시험한 결함 {len(dset)}개 · AI 호출이 찾음 {len(ai1)}개 · AI 미호출이 찾음 {len(co1)}개 · "
                  f"둘 다 {len(ai1 & co1)}개 · AI 호출만 {len(ai1 - co1)}개 · AI 미호출만 {len(co1 - ai1)}개"]
    cfa = [r for a in arms.values() for r in a["clean_fa"]]
    if cfa:
        L += ["", "## 5. 고친 판에서 나온 잘못된 신고(0이어야 좋음)", "", "| 실행 | 신고(알려진 결함 제외) | 규칙 밖 의심(2번 중 2번 재현 / 전체) |", "|---|---|---|"]
        L += [f"| {r['run']} | {r['false_alarms']} | {r.get('outside_repro2', 0)} / {r['outside']} |" for r in cfa]
        L += ["", "- 합격 기준 ②의 잘못된 신고 = 신고 + 2번 중 2번 재현된 규칙 밖 의심 중 사람이 '잘못된 신고'로 판정한 것(같은 단계를 짚은 의심은 한 번; "
                  "2026-12-06 D-124 → 2026-12-12 사용자 결정 D-138). 사람이 '진짜 결함'으로 본 의심은 추가 발견으로 따로 셉니다."]
    L += ["", "## 6. 심은 결함과 안 맞은 신고(사람이 판단: 새로 찾은 진짜 결함인지, 잘못된 신고인지)", ""]
    um = [(x, r) for x, a in arms.items() for r in a["rows"] if r.get("defect") is None and not r["status"].startswith("알려진")]
    L += [f"- {an(x)} {r['run']} {r['issue']} ({r.get('rule_id')}): {r['status']}" for x, r in um] or ["- 없음"]
    authors = sorted({au for k, au in res.get("author", {}).items() if k in set(den)})
    if len(authors) > 1:
        L += ["", "## 출제 모델별(출제한 모델과 탐색 AI가 같으면 그 모델에 유리할 수 있어 나눠 봄, 탐색 AI는 claude-opus-5-5)", "",
              "| 출제 모델 | 결함 수 | " + " | ".join(an(x) for x in arms if x != "baseline_tc") + " |", "|---|---|" + "---|" * len([x for x in arms if x != "baseline_tc"])]
        for au in authors:
            ks = [k for k in den if res["author"].get(k) == au]
            L.append(f"| {au} | {len(ks)} | " + " | ".join(
                frac(sum(1 for k in ks if k[0] in arms[x]["ran"] and arms[x]["defects"].get(k, {}).get("found_by")),
                     sum(1 for k in ks if k[0] in arms[x]["ran"])) for x in arms if x != "baseline_tc") + " |")
    L += extra_sections(res, den)
    return "\n".join(L) + "\n"


def contribution_section(arms: dict, den: list) -> list[str]:
    """8-1. 'AI 호출'이 찾은 결함이 어느 부분에서 나왔나(D-100 보완 1). 표현: '같은 탐색 바탕 위에서 실행 중 AI가 방향을 고른 추가 효과'."""
    if "ai_team" not in arms:
        return []
    a, c = arms["ai_team"], arms.get("code_only")
    L = ["", "### 8-1. AI 기여 나눠 보기('AI 호출'이 찾은 결함의 출처)", "",
         "- 같은 결함을 여러 실행에서 찾았으면 출처를 모두 적습니다. '공통 탐색'은 두 방식이 똑같이 돌리는 부분이라, 그것만으로 찾은 결함은 AI 효과가 아닙니다.",
         "- 'AI 호출만 찾음' = 'AI 미호출'은 같은 판에서 못 찾은 결함입니다. 이것이 '같은 탐색 바탕 위에서 실행 중 AI가 방향을 고른 추가 효과'의 후보입니다.", "",
         "| 출처 | 'AI 호출'이 찾은 결함 | 그중 'AI 호출만 찾음' |", "|---|---|---|"]
    found = [k for k in den if a["defects"].get(k, {}).get("found_by")]
    only = {k for k in found if c and k[0] in c["ran"] and not c["defects"].get(k, {}).get("found_by")}
    for s, name in SOURCE_NAME.items():
        n = [k for k in found if s in a["src"].get(k, set())]
        if n:
            L.append(f"| {name} | {len(n)} | {sum(1 for k in n if k in only)} |")
    ai_only_src = [k for k in only if a["src"].get(k, set()) & {"AI 방향", "의미", "기준 밖", "상식 규칙", "규칙 밖 탐색", "규칙 밖 방향"}
                   and "공통" not in a["src"].get(k, set())]
    # 판정 코드가 놓친 것을 AI가 받친 수(D-117, 분석 계획 초안 5절 11): 출처가 규칙 카드 없이 본 AI 의심뿐인 결함
    # (규칙 밖 탐색관 의심·기준 밖 검토). 이런 결함은 판정 코드가 어느 실행에서도 신고하지 않은 것
    no_rule = {"규칙 밖 탐색", "기준 밖"}
    backed = sorted(k for k in found if a["src"].get(k) and a["src"][k] <= no_rule)
    backed_f = [k for k in backed if "규칙 밖 탐색" in a["src"][k]]
    L += ["", f"- 'AI 호출만 찾음' {len(only)}개 중 AI가 들어간 부분에서만 나온 것 {len(ai_only_src)}개: " +
          (", ".join(f"{v}/{d}" for v, d in sorted(ai_only_src)) or "없음") +
          ". 나머지는 공통 탐색에서 나왔지만 'AI 미호출' 실행에서는 안 나온 것(같은 판·같은 씨앗이어도 앞 실행의 상태·확인 상한 차이).",
          f"- **판정 코드가 놓친 것을 규칙 없이 본 AI가 받친 수**: {len(backed)}개(그중 규칙 밖 탐색관 {len(backed_f)}개): " +
          (", ".join(f"{v}/{d}" for v, d in backed) or "없음") +
          ". 판정 코드(규칙 카드)는 어느 실행에서도 신고하지 않았고, 규칙 카드 없이 요구사항·화면을 본 AI의 의심만 이 결함을 짚은 것. 사람 판단 전 '의심'이며, 짝짓기는 재현 스크립트로 함."]
    return L


def compare_kind(arms: dict, variant: str) -> str:
    n_ai, n_code = arms["ai_team"]["tries"].get(variant, 0), arms["code_only"]["tries"].get(variant, 0)
    return "같은 조건 비교(3 대 3)" if n_ai >= 3 and n_code >= 3 else f"예비 비교(AI 미호출 {n_code}번 대 AI 호출 {n_ai}번)"


def tested_section(res: dict) -> list[str]:
    """분석 계획 v2 5-4: '시험 문제 결함 중 몇 개를 시험했나'와 뺀 이유(봉인 밖에는 수와 분류만)."""
    ms = res.get("merge")
    if not ms:
        return []
    offered = sum(r.get("offered", 0) for r in ms)
    accepted = sum(r.get("accepted", 0) for r in ms)
    reasons: dict[str, int] = {}
    for r in ms:
        for k, n in (r.get("dropped") or {}).items():
            reasons[k] = reasons.get(k, 0) + n
    L = ["## 0. 시험한 결함(사본을 합칠 때)", "",
         f"- 시험 문제 결함 {offered}개 중 **{accepted}개를 사본에 넣어 시험**했습니다. 나머지 {offered - accepted}개는 넣지 못해 분모에서 빠졌습니다.",
         "- 뺀 이유: " + (", ".join(f"{k} {n}개" for k, n in sorted(reasons.items())) or "없음"),
         f"- 앞 사본에 못 넣어(같은 모양·가림 등) 다음 사본으로 옮긴 결함: {sum(r.get('moved', 0) for r in ms)}개. 넣는 순서와 이유는 봉인 폴더의 merge_order_*.json", "",
         "| 사본 | 종류 | 넣은 결함 |", "|---|---|---|"]
    for r in ms:
        for c in r.get("copies") or []:
            L.append(f"| {c['name']} | {r.get('kind', '-')} | {c['accepted']} |")
    return L + [""]


def by_board_section(res: dict, den: list) -> list[str]:
    """사본별 표(D-62 ⑩: 보통·어려운 결함 사본을 섞지 않고 나눠 봄)."""
    arms = res["arms"]
    boards = sorted({k[0] for k in den})
    if not boards:
        return []
    xs = list(arms)
    L = ["## 사본별로 찾은 결함(주 결과)", "", "| 사본 | 시험한 결함 | " + " | ".join(ARM.get(x, x) for x in xs) + " | 비교 |",
         "|---|---|" + "---|" * len(xs) + "---|"]
    for b in boards:
        ks = [k for k in den if k[0] == b]
        cells = []
        for x in xs:
            if b not in arms[x]["ran"]:
                cells.append("안 돌림")
                continue
            got = sum(1 for k in ks if arms[x]["defects"].get(k, {}).get("found_by"))
            n = arms[x]["tries"].get(b, 0)
            cells.append(f"{got}/{len(ks)}" + (f" ({n}번 다수결)" if n > 1 else ""))
        kind = compare_kind(arms, b) if "ai_team" in arms and "code_only" in arms else "-"
        L.append(f"| {b} | {len(ks)} | " + " | ".join(cells) + f" | {kind} |")
    return L + [""]


def tc_not_done(v: str, r: dict) -> list[dict]:
    """고정 TC 기준선에서 끝나지 않은 것. ① 시험 명령 실패 = 그 판 전체 '실패'(분석 계획 v2 5-12)
    ② 결함 하나 되돌린 판에서 시험 명령 실패 = 그 결함만 '못 가림'(2026-12-05 전체 점검: 기준선 계산은 멈추지 않고,
    고정 TC가 덜 찾은 것처럼 보일 수 있어 결과표에 적음)."""
    if r.get("failed"):
        return [{"job": f"TC-{v}", "arm": "baseline_tc", "target": v, "seed": None, "status": "실패", "why": r["failed"][:120]}]
    errs = r.get("minus_errors") or []
    if not errs:
        return []
    ids = sorted({x["defect_id"] for x in errs})
    return [{"job": f"TC-{v}-되돌린 판", "arm": "baseline_tc", "target": v, "seed": None, "status": "일부 못 가림",
             "why": f"결함 하나 되돌린 판에서 시험 명령 실패 {len(errs)}짝(결함 {', '.join(ids)}) — 이 결함을 고정 TC가 잡았는지 못 가림"[:200]}]


def run_state(why: str, status: str = "실패") -> str:
    """실행 상태 이름(D-100 보완 4, docs/v2/합격기준_해석표_초안.md 4절): 유효 / 인프라 실패 / AI 실패 / 예산 중단.
    아직 안 돈 일('대기'·'도는 중')은 실패가 아니라 '안 돎'(2026-12-05 연습 잇기에서 '대기'가 '인프라 실패'로 보이던 것)."""
    if status == "대기" or str(status).startswith("도는 중"):
        return "안 돎"
    w = why or ""
    if "AI 호출 실패" in w or "한도" in w or "로그인" in w:
        return "AI 실패"
    if "예산" in w or "사용량" in w:
        return "예산 중단"
    return "인프라 실패"


def not_done_section(res: dict) -> list[str]:
    nd = res.get("not_done") or []
    if not nd:
        return []
    L = ["## 끝나지 않은 일(실패·안 돎 — 결과에서 빼지 않고 적음, 분석 계획 v2 4절)", "",
         "- 실행 상태: 유효(결과에 넣음) / 인프라 실패 / AI 실패 / 예산 중단(넣지 않고 여기 적음) / 안 돎(아직 돌리지 않은 일). 실패를 '0건 찾음'으로 세지 않습니다.", "",
         "| 일 | 방식 | 판 | 씨앗 | 상태 | 실행 상태 | 이유 |", "|---|---|---|---|---|---|---|"]
    for j in nd:
        board = j["target"].split("/")[-2] if "/" in j["target"] else j["target"]
        L.append(f"| {j['job']} | {ARM.get(j['arm'], j['arm'])} | {board} | {'-' if j['seed'] is None else j['seed']} | {j['status']} | {run_state(j['why'], j['status'])} | {j['why'].replace('|', '/')} |")
    return L + [""]


def extra_sections(res: dict, den: list) -> list[str]:
    """지표 4개와 자동 등록 규칙(D-46: 본 평가 전에 정의를 정함). 사람 판정 파일이 없으면 '사람 판정 전'으로 적습니다."""
    arms, allk = res["arms"], res["defects_all"]
    an = lambda x: ARM.get(x, x)
    human, missed = _yaml(HUMAN), _yaml(MISSED)
    judged = lambda r: (human.get(r["run"]) or {}).get(r["issue"]) or {}
    explore = [x for x in arms if x != "baseline_tc"]
    ok = lambda rs: sum(1 for r in rs if r["status"] in ("찾음", "중복"))
    L = ["", "## 7. 정확도·커버리지·AI 사용량", "",
         "- 신고 정확도 = 심은 결함과 맞은 신고 ÷ 전체 신고(알려진 결함 다시 찾음은 뺌). '사람 판정 뒤'는 안 맞은 신고 중 사람이 '진짜 결함'으로 본 것을 맞은 것으로 셈.",
         "- 커버리지 = 조건 조합 표에서 해 본 칸 ÷ 갈 수 있는 칸(실행마다 낸 값의 평균).",
         "- 결함 하나에 든 AI 사용량 = AI 사용량(API 환산, 실제 청구 아님) ÷ 찾은 결함 수.",
         "- 실무 참고 기준(결과를 보기 전에 적음, 2026-11-29): 구글의 정적 분석 플랫폼은 개발자가 '쓸모없다'고 표시한 비율을 10% 아래로 지킴"
         "(Sadowski 외 ICSE 2015, 2차 출처로 확인), 페이스북 Sapienz는 자동으로 올린 충돌의 약 75%가 고쳐짐. 그래서 **자동 확정 신고는 잘못된 신고 10% 미만**을 실무에 쓸 수 있는 선으로 봄. 셈 규칙은 바꾸지 않음.", "",
         "| 방식 | 신고 정확도(사람 판정 전) | 신고 정확도(사람 판정 뒤) | 규칙 밖 의심 정확도(사람 판정 전) | 커버리지 | 결함 하나에 든 AI 사용량 |",
         "|---|---|---|---|---|---|"]
    for x in explore:
        a = arms[x]
        rows = [r for r in a["rows"] if not r["status"].startswith("알려진")]
        rep = [r for r in rows if r.get("kind") != "outside"]
        out = [r for r in rows if r.get("kind") == "outside"]
        true_extra = sum(1 for r in rep if r.get("defect") is None and judged(r).get("판정") == "진짜 결함")
        pending = any(r.get("defect") is None and not judged(r) for r in rep)
        after = "사람 판정 전" if pending else frac(ok(rep) + true_extra, len(rep))
        got = [k for k in den if k[0] in a["ran"] and a["defects"].get(k, {}).get("found_by")]
        cov = f"{100 * sum(a['coverage']) / len(a['coverage']):.0f}%" if a["coverage"] else "-"
        per = "$0" if not a["cost"] else (f"${a['cost'] / len(got):.2f}" if got else "찾은 결함 없음")
        L.append(f"| {an(x)} | {frac(ok(rep), len(rep))} | {after} | {frac(ok(out), len(out))} | {cov} | {per} |")
    if "ai_team" in arms and "code_only" in arms:
        both = [k for k in den if k[0] in arms["ai_team"]["ran"] and k[0] in arms["code_only"]["ran"]]
        share = [k for k in both if arms["ai_team"]["defects"].get(k, {}).get("found_by")
                 and not arms["code_only"]["defects"].get(k, {}).get("found_by")]
        L += ["", "- 탐색 중 AI 호출일 때만 찾은 결함 하나에 든 AI 사용량: " +
              (f"${arms['ai_team']['cost'] / len(share):.2f}(AI 사용량 전체 ÷ {len(share)}개)" if share else "해당 없음(AI만 찾은 결함 0개)")]
    ops = res.get("ops") or {}
    lost = {k: v for k, v in (ops.get("lost_cost") or {}).items() if v}
    if lost or ops.get("retried") or ops.get("waited"):
        L += ["", "- 운영 기록(2026-12-06 보완): " +
              (f"실패·다시 돈 시도에 쓴 AI 사용량(위 합계 밖, API 환산) {', '.join(f'{an(k)} ${v:.2f}' for k, v in lost.items())}. " if lost else "") +
              (f"다시 돈 일 {', '.join(ops['retried'])}. " if ops.get("retried") else "") +
              (f"구독 한도로 기다린 실행 {', '.join(ops['waited'])} — 이 실행들의 걸린 시간에는 기다린 시간이 들어 있음." if ops.get("waited") else "")]
    L += ["", "## 8. 놓친 결함과 원인", "",
          "- 원인 4가지: " + " / ".join(MISS_NAME.values()) + ".",
          "- 다른 연구와 맞대 보기: GUITestScape(arXiv 2605.29532)의 세 칸으로는 '못 감' = 도달·유발 실패, '못 알아봄' = 감지 실패입니다. '확인에서 빠짐'·'묻힘'은 우리가 더한 단계(새 창 재현 2번, 알려진 결함 거르기) 때문에 생기는 칸입니다.",
          "- 프로그램이 정할 수 있는 것은 먼저 정합니다(규칙 질문으로 자리만 짚음 → 못 알아봄, 2번 중 1번만 일어난 후보가 그 자리 → 확인에서 빠짐). "
          "나머지는 사람이 `evaluation/results/놓친원인.yaml`에 적습니다(예: `EV-01/EV-01-a/ai_team: 못 감`).", "",
          "| 방식 | 판 | 결함 | 묶음 | 원인 |", "|---|---|---|---|---|"]
    n_miss = 0
    for x in explore:
        a = arms[x]
        for k in sorted(den):
            d = a["defects"].get(k, {})
            if k[0] not in a["ran"] or d.get("found_by"):
                continue
            n_miss += 1
            key = f"{k[0]}/{k[1]}/{x}"
            if key in missed:
                cause = MISS_NAME.get(str(missed[key]), str(missed[key])) + "(사람)"
            elif k[0] in a.get("invalid", set()):
                cause = MISS_NAME["실행 무효"] + " · 같은 판의 다른 실행이 실패로 끝남"
            elif d.get("pointed_by_question"):
                cause = MISS_NAME["못 알아봄"] + f" · 규칙 질문 {d['pointed_by_question']}이 자리를 짚음"
            elif d.get("near_miss"):
                cause = MISS_NAME["확인에서 빠짐"] + f" · 후보 {d['near_miss']}가 2번 중 1번만 일어남"
            else:
                cause = "사람이 정함"
            L.append(f"| {an(x)} | {k[0]} | {k[1]} | {gname(allk[k].get('group'))} | {cause} |")
    if not n_miss:
        L.append("| - | - | - | - | 놓친 결함 없음 |")
    L += contribution_section(arms, den)
    L += ["", "## 9. 자동 등록해도 되는 묶음", "",
          f"- 규칙(본 평가 전에 정함, D-46): 결함 묶음마다 심은 결함과 맞은 신고가 {AUTO_MIN}건 이상이고 잘못된 신고가 0건이면 '자동 등록 후보', "
          "그 밖은 '사람 확인 필요'. 신고는 모두 다시 해 보기 2번 중 2번 일어난 것이라 따로 보지 않습니다.",
          "- 잘못된 신고의 묶음은 사람이 `evaluation/results/사람_판정.yaml`에 적은 것을 씁니다. 사람 판정 전이면 '잠정'으로 적습니다.", "",
          "| 방식 | 묶음 | 맞은 신고 | 잘못된 신고(사람 판정) | 결론 |", "|---|---|---|---|---|"]
    groups = sorted({allk[k].get("group") for k in den})
    v2_tiers = any(allk[k].get("area") for k in den)
    if v2_tiers:
        L.insert(len(L) - 3, "- v2: 잘못된 신고 0건이어도 판정 건수(맞은 신고 + 잘못된 신고)가 10건 이상일 때만 '자동 확정 후보', 5~9건은 "
                 "'표본이 더 필요', 5건 미만은 '판단 보류'(v2 합격 기준 3절). 무인 운영을 승인한다는 뜻이 아님.")
    for x in explore:
        a = arms[x]
        runs = {r["run"] for r in a["rows"]} | {c["run"] for c in a["clean_fa"]}
        pending = (any(r.get("defect") is None and r.get("kind") != "outside" and not r["status"].startswith("알려진") and not judged(r)
                       for r in a["rows"]) or
                   any(not (human.get(c["run"]) or {}).get(i) for c in a["clean_fa"]
                       for i in c.get("ids", []) + [s["id"] for s in c.get("outside2", [])]))
        for g in groups:
            hit = sum(1 for r in a["rows"] if r.get("kind") != "outside" and r["status"] in ("찾음", "중복") and r.get("defect")
                      and allk.get((r["variant"], r["defect"]), {}).get("group") == g)
            fa = sum(1 for run in runs for v in (human.get(run) or {}).values()
                     if isinstance(v, dict) and v.get("판정") == "잘못된 신고" and v.get("묶음") in (g, gname(g)))
            if v2_tiers:   # v2 합격 기준 3절·분석 계획 v2판 5-10(2026-12-06 보완: 예전엔 v1의 '맞은 신고 3건'을 그대로 썼음)
                n = hit + fa   # 판정 건수
                verdict = ("사람 확인 필요" if fa else "자동 확정 후보" if n >= 10 else "표본이 더 필요(5~9건)" if n >= 5
                           else "판단 보류(5건 미만)")
            else:
                verdict = "자동 등록 후보" if hit >= AUTO_MIN and fa == 0 else "사람 확인 필요"
            note = "(잠정: 사람 판정 전)" if pending and verdict in ("자동 등록 후보", "자동 확정 후보") else ""
            L.append(f"| {an(x)} | {gname(g)} | {hit} | {fa} | {verdict}{note} |")
    L += ["", "## 10. 사람에게 넘어간 것(실무 부담)", "",
          "- 실무에 쓸 수 있는지 보려고 셉니다(D-50). '사람에게 넘어간 것' = 새 신고 + 안내 애매 + 규칙 밖 의심 + 규칙 질문 + 두 번 중 한 번만 일어난 후보.",
          "- '자동으로 걸러짐' = 사람이 이미 결함으로 정한 것(알려진 결함)을 다시 찾아 묻지 않고 따로 센 것.",
          "- 같은 질문이 여러 건으로 나올 수 있습니다(예: 2026-11-28 고친 판 확인 탐색 11건 = 서로 다른 질문 6개). 서로 다른 질문 수는 사람이 판정할 때 함께 셉니다.",
          "- 본 평가 중에는 사람이 답하지 않으므로, 이 숫자는 '기준을 한 번 세운 뒤 새 판 하나마다 사람에게 넘어가는 양'입니다.", "",
          "| 방식 | 실행 수 | 사람에게 넘어간 것(실행당 평균) | 새 신고 | 안내 애매 | 규칙 밖 의심 | 규칙 질문 | 두 번 중 한 번만 | 자동으로 걸러짐(합) |",
          "|---|---|---|---|---|---|---|---|---|"]
    for x in explore:
        ld = arms[x]["load"]
        if not ld:
            continue
        tot = {k: sum(r[k] for r in ld) for k in LOAD_TO_HUMAN + ("알려진 결함 다시 찾음",)}
        per = sum(tot[k] for k in LOAD_TO_HUMAN) / len(ld)
        L.append(f"| {an(x)} | {len(ld)} | {per:.1f} | " + " | ".join(str(tot[k]) for k in LOAD_TO_HUMAN) +
                 f" | {tot['알려진 결함 다시 찾음']} |")
    L += ["", "| 방식 | 실행 | 판 | 사람에게 넘어간 것 | 자동으로 걸러짐 |", "|---|---|---|---|---|"]
    for x in explore:
        for r in arms[x]["load"]:
            board = r["target"].split("/")[-2] if "/" in r["target"] else r["target"]
            L.append(f"| {an(x)} | {r['run']} | {board} | {sum(r[k] for k in LOAD_TO_HUMAN)} | {r['알려진 결함 다시 찾음']} |")
    hard = [k for k in den if allk[k].get("hard")]
    if hard:
        L += ["", "## 11. 어려운 결함(사람이 찾기 어려운 엣지케이스, D-51)", "",
              "- 어려운 결함 = 지금 방식(조건 2개 조합 체계적 탐색)으로는 고친 판과 차이가 안 보이고, 출제자의 관측 절차로는 보이는 결함(출제 때 코드가 걸러 받음).",
              "- 괄호 안은 그 결함을 맞춘 신고·의심의 재현에 필요한 동작 수입니다(클수록 사람이 손으로 찾기 어려움).", "",
              "| 방식 | 찾은 어려운 결함 | " + " | ".join(sorted({str(allk[k]['hard']) for k in hard})) + " |",
              "|---|---|" + "---|" * len({str(allk[k]['hard']) for k in hard})]
        kinds = sorted({str(allk[k]["hard"]) for k in hard})
        for x in arms:
            mine = [k for k in hard if k[0] in arms[x]["ran"]]
            got = [k for k in mine if arms[x]["defects"].get(k, {}).get("found_by")]
            cells = [frac(sum(1 for k in got if str(allk[k]["hard"]) == h), sum(1 for k in mine if str(allk[k]["hard"]) == h)) for h in kinds]
            L.append(f"| {an(x)} | {frac(len(got), len(mine))} | " + " | ".join(cells) + " |")
        L += ["", "| 판 | 결함 | 갈래 | " + " | ".join(an(x) for x in explore) + " |", "|---|---|---|" + "---|" * len(explore)]
        for k in sorted(hard):
            cells = []
            for x in explore:
                if k[0] not in arms[x]["ran"]:
                    cells.append("안 돌림")
                    continue
                fb = arms[x]["defects"].get(k, {}).get("found_by")
                n = next((r.get("steps_n") for r in arms[x]["rows"] if r.get("defect") == k[1] and r["variant"] == k[0] and r.get("steps_n")), None)
                cells.append(("찾음" + (f"({n}동작)" if n else "")) if fb else "놓침")
            L.append(f"| {k[0]} | {k[1]} | {allk[k]['hard']} | " + " | ".join(cells) + " |")
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("more", nargs="*", help="나눠 돌린 계획 조각(같은 결과표로 합침)")
    ap.add_argument("--with-tc", action="store_true", help="기존 회귀 TC 비교군도 돌림(변형판마다 한 번)")
    a = ap.parse_args(argv)
    res = build(ROOT / a.plan, a.with_tc, [ROOT / x for x in a.more])
    out = ROOT / "evaluation" / "results"
    out.mkdir(parents=True, exist_ok=True)
    name = Path(a.plan).stem
    (out / f"{name}.md").write_text(render(res), encoding="utf-8")
    print(f"결과표 → evaluation/results/{name}.md")
    print(render(res)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
