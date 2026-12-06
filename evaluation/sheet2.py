"""시트 2(D-54, PLAN 6-4): 본 평가가 끝난 뒤 사람이 볼 것만 한 장으로 모읍니다(AI 없음).

1. 사람에게 물을 것
   - 시험 문제판에서 심은 결함과 안 맞은 신고(새로 찾은 진짜 결함인지, 잘못된 신고인지) — 같은 규칙·같은 제목끼리 묶음
   - 고친 판 v2의 신고(v2에는 결함이 없어야 하므로 모두 확인 대상)
   - 규칙 밖 의심(두 번 재현)과 규칙 질문 — 같은 질문끼리 묶음
2. 자동으로 정한 것 점검: 심은 결함과 '찾음'으로 맞춘 신고 중 무작위 5개(씨앗 고정). 맞춤이 옳은지 사람이 봄.

결과를 사람이 적는 곳: `evaluation/results/사람_판정.yaml`(1번), `evaluation/results/표본_점검.yaml`(2번).
실행: python -m evaluation.sheet2 evaluation/plans/본평가.json  → docs/점검/시트2_본평가.md
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation import report  # noqa: E402

SAMPLE_N, SAMPLE_SEED = 5, 0


def _title(run_id: str, cid: str) -> str:
    f = ROOT / "runs" / run_id / "candidates" / cid / "issue.md"
    if f.exists():
        t = f.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ").strip()
        return re.sub(r"^I-\S+\s+", "", t)  # 눈가림: 이슈 번호에 실행 번호(방식)가 들어 있어 뺌
    return ""


# 이슈 파일에서 '한 일·기대·실제·재현'을 뽑아 쉬운 말로(2026-12-02, 보완: 합격 기준 ③을 확인표만 보고 혼자 판정한 시간으로 재기 위해)
WORDS = {"fanSpeed": "풍량", "setTemp": "설정 온도", "`status`": "전원", "`mode`": "모드", "`setTemp`": "설정 온도", "`fanSpeed`": "풍량", "`locked`": "잠금",
         "OPERATION": "켜짐", "STOP": "꺼짐", "HIGH": "강풍", "MED": "중풍", "LOW": "약풍", "COOL": "냉방", "HEAT": "난방",
         "FAN": "송풍", "DRY": "제습", "True": "잠김", "False": "잠금 해제"}


def _plain(t: str) -> str:
    for k, v in WORDS.items():
        t = re.sub(rf"(?<![A-Za-z_]){re.escape(k)}(?![A-Za-z_])", v, t)
    for a, b in (("전원가 ", "전원이 "), ("풍량가 ", "풍량이 "), ("잠금가 ", "잠금이 ")):   # 받침 있는 말 뒤 조사
        t = t.replace(a, b)
    return t.replace("**", "")


def explain(run_id: str, cid: str, max_steps: int = 12) -> dict:
    """{한 일: [...], 기대, 실제, 재현} — 이슈 파일이 없으면(규칙 밖 의심 등) 빈 사전."""
    f = ROOT / "runs" / run_id / "candidates" / cid / "issue.md"
    if not f.exists():
        return {}
    text = f.read_text(encoding="utf-8")
    steps = []
    for part in ("**준비 단계**", "**사용자 단계**"):
        if part in text:
            block = text.split(part, 1)[1].split("**", 1)[0]
            steps += [re.sub(r"^(\d+\.|-)\s*", "", ln).strip() for ln in block.split("\n") if re.match(r"^(\d+\.|-)\s", ln.strip())]
    steps = [s for s in steps if not s.startswith("없음")]
    pick = lambda key: next((_plain(ln.split(":", 1)[1].strip()) for ln in text.split("\n") if ln.startswith(f"- {key}:")), "")  # noqa: E731
    more = len(steps) - max_steps
    return {"한 일": steps[:max_steps] + ([f"… (그 밖 {more}단계)"] if more > 0 else []),
            "기대": pick("기대"), "실제": pick("실제"), "재현": pick("재현"), "설명": pick("감지기 설명") or pick("판정 이유")}


def collect(plan_path: Path, more: list[Path] | None = None) -> dict:
    res = report.build(plan_path, False, more)
    ask, matched = defaultdict(list), []
    for arm, a in res["arms"].items():
        for r in a["rows"]:
            if r["status"].startswith("알려진"):
                continue
            item = {"arm": report.ARM.get(arm, arm), "run": r["run"], "variant": r["variant"], "issue": r["issue"],
                    "rule": r.get("rule_id"), "kind": r.get("kind") or "신고", "title": _title(r["run"], r["issue"])}
            if r.get("defect") is None:
                ask[(item["kind"], item["rule"], item["title"][:60])].append(item)
            elif r["status"] == "찾음":
                matched.append({**item, "defect": r["defect"]})
        for c in a["clean_fa"]:
            for cid in c["ids"]:
                t = _title(c["run"], cid)
                ask[("고친 판 v2 신고", None, t[:60])].append({"arm": report.ARM.get(arm, arm), "run": c["run"], "variant": "고친 판 v2",
                                                          "issue": cid, "rule": None, "kind": "고친 판 v2 신고", "title": t})
    # 규칙 밖 의심·규칙 질문(실행 원장)
    for job in _jobs(plan_path, more):
        led_f = ROOT / "runs" / job["run_id"] / "ledger.json"
        led = json.loads(led_f.read_text(encoding="utf-8"))
        out = led.get("outside") or {}
        for kind, items in (("규칙 밖 의심", out.get("suspects") or []), ("규칙 질문", out.get("rule_questions") or [])):
            for x in items:
                if kind == "규칙 밖 의심" and (x.get("repro") or {}).get("reproduced", 0) < 2:
                    continue
                key = x.get("question_key") or x.get("expectation", "")[:60]
                ask[(kind, None, key)].append({"arm": report.ARM.get(job["arm"], job["arm"]), "run": job["run_id"],
                                               "variant": job["target"].split("/")[-2] if "/" in job["target"] else job["target"],
                                               "issue": x["id"], "rule": None, "kind": kind,
                                               # 규칙 밖 탐색관 의심(D-117)은 증상(잘못 나온 글·안 바뀐 요소)을 같이 보여 판단을 빠르게
                                               "title": x.get("expectation", "") + (f" — 화면에 나온 글: '{x['quote']}'" if x.get("quote") else
                                                                                    f" — 안 바뀐 화면 요소: {x['element']}" if x.get("element") else "")})
    rnd = random.Random(SAMPLE_SEED)
    sample = rnd.sample(matched, min(SAMPLE_N, len(matched))) if matched else []
    return {"ask": [{"kind": k[0], "rule": k[1], "key": k[2], "items": v} for k, v in ask.items()],
            "matched_total": len(matched), "sample": sample}


def _jobs(plan_path: Path, more: list[Path] | None):
    jobs = json.loads(plan_path.read_text(encoding="utf-8"))["jobs"]
    for m in more or []:
        jobs += json.loads(m.read_text(encoding="utf-8"))["jobs"]
    return [j for j in jobs if j["status"] == "끝남" and j.get("run_id")]


def ordered(c: dict) -> list[dict]:
    """1부 질문 순서(화면과 대응표가 같은 순서를 쓰게 한 곳에서 정함)."""
    return sorted(c["ask"], key=lambda g: (-len(g["items"]), g["kind"], g["key"] or ""))


def render(c: dict, plan_name: str) -> str:
    """눈가림(2026-11-29 QA 검증, D-72): 신고를 낸 방식(AI 호출/미호출)·실행 번호·이슈 번호를 보이지 않고 질문 번호로만 판정.
    방식을 알면 판정이 한쪽으로 기울 수 있어서. 누가 냈는지는 판정을 다 적은 뒤 대응표로 풂(셈 규칙은 그대로)."""
    groups = ordered(c)
    n_items = sum(len(g["items"]) for g in groups)
    L = [f"# 시트 2 — 본 평가 뒤 사람이 볼 것({plan_name})", "",
         "- 본 평가가 끝난 뒤 **한 번만** 봅니다(계획서 6-4, 약 15분 목표). 숫자는 실행 기록에서 프로그램이 뽑았습니다.",
         "- **눈가림**: 어느 방식(탐색 중 AI 호출/미호출)이 낸 신고인지 가렸습니다. 판정을 다 적은 뒤에 대응표로 풉니다(대응표 파일은 그 전에 열지 마세요).",
         f"- 1부 사람에게 물을 것: 서로 다른 질문 **{len(groups)}개**(묶기 전 {n_items}건)",
         f"- 2부 자동으로 정한 것 점검: '찾음'으로 맞춘 신고 {c['matched_total']}건 중 무작위 {len(c['sample'])}개(씨앗 {SAMPLE_SEED})",
         "- 답 적는 곳: 1부 → `evaluation/results/사람_판정_눈가림.yaml`(`질문번호: {판정: 진짜 결함|잘못된 신고, 묶음: 표시 등}`), "
         "2부 → `evaluation/results/표본_점검_눈가림.yaml`(`표본번호: 맞음|틀림`). 다 적으면 `python -m evaluation.sheet2 풀기 <계획 파일>`.", "",
         "## 1부. 사람에게 물을 것(같은 질문끼리 묶음)", ""]
    if not groups:
        L.append("- 없음")
    for n, g in enumerate(groups, 1):
        first = g["items"][0]
        boards = ", ".join(sorted({i["variant"] for i in g["items"]}))
        L.append(f"{n}. **[{g['kind']}{' · ' + g['rule'] if g['rule'] else ''}] {_plain(first['title'] or g['key'] or '')}** — {len(g['items'])}건 (판: {boards})")
        ex = explain(first["run"], first["issue"])
        if ex:
            L.append(f"   - 한 일: {' → '.join(ex['한 일']) or '(없음)'}")
            L.append(f"   - 기대: {ex['기대'] or '(이슈 파일 참고)'}" + (f" — {ex['설명']}" if ex.get("설명") else ""))
            L.append(f"   - 실제: {ex['실제'] or '(이슈 파일 참고)'} · 다시 해 보기: {ex['재현'] or '-'}")
        # 이슈 파일 경로는 넣지 않음: 경로의 실행 번호에 방식(A·K)이 드러나 눈가림(D-72)이 깨짐(2026-12-02 시험이 잡음). 파일은 판정 뒤 대응표로
        if not ex:
            L.append("   - (재현 절차 없음: 실행 기록의 규칙 밖 의심·규칙 질문 — 위 제목의 기대를 보고 판정)")
    L += ["", "## 2부. 자동으로 정한 것 무작위 점검", "",
          "| # | 판 | 맞춘 심은 결함 | 신고 제목 |", "|---|---|---|---|"]
    L += [f"| {n} | {s['variant']} | {s['defect']} | {s['title']} |" for n, s in enumerate(c["sample"], 1)] or ["| - | - | - | 없음 |"]
    return "\n".join(L) + "\n"


def unblind(plan: Path) -> int:
    """눈가림 답(질문·표본 번호)을 대응표로 풀어 결과표가 읽는 꼴(실행ID → 신고ID)로 씀."""
    import yaml
    key = json.loads((ROOT / "docs" / "점검" / f"시트2_{plan.stem}_대응표.json").read_text(encoding="utf-8"))
    res_dir = ROOT / "evaluation" / "results"
    ans = yaml.safe_load((res_dir / "사람_판정_눈가림.yaml").read_text(encoding="utf-8")) if (res_dir / "사람_판정_눈가림.yaml").exists() else {}
    smp = yaml.safe_load((res_dir / "표본_점검_눈가림.yaml").read_text(encoding="utf-8")) if (res_dir / "표본_점검_눈가림.yaml").exists() else {}
    human, n = {}, 0
    for q, g in enumerate(key["ask"], 1):
        a = (ans or {}).get(q) or (ans or {}).get(str(q))
        if not a:
            continue
        for i in g["items"]:
            # 질문 번호를 같이 남김: 같은 버그가 여러 실행에서 나와도 결과 보고서가 한 번만 셈(2026-12-06, D-131)
            human.setdefault(i["run"], {})[i["issue"]] = {**a, "질문": q} if isinstance(a, dict) else a
            n += 1
    sample = {f"{s['run']}/{s['issue']}": (smp or {}).get(k) or (smp or {}).get(str(k))
              for k, s in enumerate(key["sample"], 1) if (smp or {}).get(k) or (smp or {}).get(str(k))}
    (res_dir / "사람_판정.yaml").write_text(yaml.safe_dump(human, allow_unicode=True, sort_keys=True), encoding="utf-8")
    (res_dir / "표본_점검.yaml").write_text(yaml.safe_dump(sample, allow_unicode=True, sort_keys=True), encoding="utf-8")
    print(f"눈가림 풂: 판정 {n}건(질문 {len(ans or {})}개) · 표본 {len(sample)}개 → evaluation/results/사람_판정.yaml·표본_점검.yaml")
    return 0


def main(argv=None) -> int:
    args = argv or sys.argv[1:]
    if args and args[0] == "풀기":
        return unblind(ROOT / args[1])
    plan, more = ROOT / args[0], [ROOT / x for x in args[1:]]
    c = collect(plan, more)
    out = ROOT / "docs" / "점검" / f"시트2_{plan.stem}.md"
    out.write_text(render(c, plan.name), encoding="utf-8")
    # 대응표(누가 냈는지 포함) — 판정을 다 적은 뒤에만 엶. 화면(.md)에는 방식이 없음
    c_key = {**c, "ask": ordered(c)}
    (out.parent / f"시트2_{plan.stem}_대응표.json").write_text(json.dumps(c_key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"시트 2: 물을 것 {len(c['ask'])}개 · 표본 {len(c['sample'])}개 → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
