"""AI 판단 성적표(v3 1단계, D-164·D-170): 정답을 아는 단계에서 AI 판정관을 다시 불러 맞힘·놓침·헛짚음을 셉니다.

- 정답 파일(출제 세션이 만듦, 엔진 쪽은 열지 않음): ../p3-sealed/v3_성적표/정답.json
  [{"실행", "단계"(규칙밖) 또는 "후보"(의미), "판정관": "규칙밖"|"의미", "정답": "진짜"|"아님", "결함"(선택)}]
- 규칙 밖 탐색관: 그 실행의 기록으로 본 평가와 같은 '화면 변화 지도'를 만들고, 정답 단계가 든 묶음의 예시를 그 단계로 바꿔
  진짜·아님을 섞어 같은 지침·모델로 한 호출에 PER_CALL개씩 보냅니다. 인용 검사(본 평가와 같은 코드)를 통과한 의심이 그 묶음을 가리키면 '잡음'.
- 의미 판정관: 그 실행의 안내 문구 후보를 같은 지침으로 보내고, 인용 검사를 통과한 판정이 '결함'이면 '잡음'.
- 같은 입력을 3번(--repeat) 보냅니다. 화면에는 합계만 찍고, 항목별 결과는 봉인 폴더 안에만 씁니다.

실행: python -m evaluation.judge_score --dry        (호출 수만 셈, AI 없음)
      python -m evaluation.judge_score [--repeat 3]  (AI 부름 — 사용량 승인 뒤)
"""
from __future__ import annotations

import argparse
import json
import time
import random
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import claude_runner, engine, free_hunt, loop, oracle, screen_map, semantic  # noqa: E402
from hunter.replay_check import records  # noqa: E402

LABELS = ROOT.parent / "p3-sealed" / "v3_성적표" / "정답.json"
# 2026-12-19 검증(발견 1): 규칙 밖 탐색관 응답은 의심을 12개까지만 받음(free_hunter.schema.json maxItems 12). 93개를 한 번에 보내면
# AI가 완벽해도 재현율 상한이 약 25% → 한 호출에 넣는 문제를 상한보다 적게(진짜·아님이 섞여 진짜는 평균 절반)
PER_CALL = 8
V2_TARGET = ROOT / "target" / "v2_base" / "virtual-controller.html"   # 판 v2 해석(답변)을 고르는 데만 씀
OUT = ROOT / "evaluation" / "results" / "성적표.json"


def _example(r: dict) -> dict:
    _, raw = screen_map.step_diff(r)   # screen_map.build의 예시와 같은 모양
    return {"id": r["id"], "동작": r["action"]["name"] + " " + json.dumps(r["action"].get("args") or {}, ensure_ascii=False),
            "조건": screen_map._cond(r),
            "차이": raw[:screen_map.EX_LINES] + ([f"(그 밖 {len(raw) - screen_map.EX_LINES}줄)"] if len(raw) > screen_map.EX_LINES else [])}


def outside_items(labels: list[dict]) -> list[dict]:
    """정답 단계마다 본 평가와 같은 묶음(횟수 포함)을 만들고 예시를 그 단계 하나로."""
    by_run: dict = {}
    for lab in labels:
        by_run.setdefault(lab["실행"], []).append(lab)
    items, skipped = [], []
    for run, labs in by_run.items():
        recs = {r["id"]: r for r in records(ROOT / "runs" / run)}
        groups, keys = screen_map.build(recs.values(), max_chars=10**9, ordered=True)
        at = {k: g for k, g in zip(keys, groups)}
        for lab in labs:
            r = recs.get(lab["단계"])
            if r is None or screen_map.shape(r) not in at:   # 지도는 실패 단계를 빼므로 그런 정답은 셀 수 없음(따로 셈)
                skipped.append(lab)
                continue
            g = dict(at[screen_map.shape(r)])
            g["예시"] = [_example(r)]
            items.append({"lab": lab, "group": g, "rec": r})
    if skipped:
        print(f"지도에 없는 정답 단계 {len(skipped)}개는 뺌(실패 단계 등)")
    return items


def run_outside(items: list[dict], rng: random.Random) -> dict:
    """한 번 돌림: 섞어서 PER_CALL개씩 보내고 {항목 번호: 잡음 여부}."""
    order = list(range(len(items)))
    rng.shuffle(order)
    groups = []
    for n in order:
        g = dict(items[n]["group"], map_id=f"T{n:03d}")
        groups.append(g)
    fh = free_hunt.FreeHunter(SimpleNamespace(out_dir=None), print)
    recs = {it["rec"]["id"]: it["rec"] for it in items}
    chunks = [groups[i:i + PER_CALL] for i in range(0, len(groups), PER_CALL)]
    for i, chunk in enumerate(chunks, 1):
        res, clog = claude_runner.call("규칙 밖 탐색관", free_hunt.PROMPT, fh._input(chunk, f"{i}/{len(chunks)}", "요청 안 함(charters는 빈 목록)", past_on=False),
                                       fh.schema, max_turns=2)
        fh.calls += clog["calls"]
        if isinstance(res, dict):
            fh._check(res.get("suspicions"), chunk, recs)
    hit = {k["map_id"] for k in fh.kept}
    raw = hit | {k.get("map_id") for k in fh.dropped}   # 인용 검사 전(버린 의심 포함): 'AI가 못 알아봄'과 '거르기에서 버려짐'을 가름
    # AI가 왜 의심했는지(원인 나누기용, 12-19 출제 세션 지적: 잡음 여부만 남아 헛짚은 까닭을 못 봄). 정답과 함께 봉인 폴더에만 씀
    why = {n: [{"버림": k.get("dropped"), **{f: k.get(f) for f in ("expectation", "reason", "symptom", "quote", "element", "question_key")}}
               for k in fh.kept + fh.dropped if k.get("map_id") == f"T{n:03d}"] for n in range(len(items))}
    return {"flags": {n: f"T{n:03d}" in hit for n in range(len(items))}, "raw": {n: f"T{n:03d}" in raw for n in range(len(items))}, "why": why,
            "dropped": len(fh.dropped), "calls": fh.calls, "n_calls": len(chunks)}


def run_semantic(labels: list[dict], rng: random.Random, per_call: int = 40) -> dict:
    cands = []
    for lab in labels:
        cs = {c["candidate_id"]: c for c in json.loads((ROOT / "runs" / lab["실행"] / "semantic_candidates.json").read_text(encoding="utf-8"))}
        cands.append(cs[lab["후보"]])
    order = list(range(len(cands)))
    rng.shuffle(order)
    rule_by_id = {r["id"]: r for r in oracle.load_rules()} | {r["id"]: r for r in engine.rules_v2()}
    answers = loop.answers_for(V2_TARGET)
    schema = json.loads((ROOT / "docs/계약/schemas/semantic_judgment.schema.json").read_text(encoding="utf-8"))
    flags, calls = {n: False for n in order}, []
    parts = [order[i:i + per_call] for i in range(0, len(order), per_call)]
    for part in parts:
        pc = [cands[n] for n in part]
        res, clog = claude_runner.call("의미 판정관", loop.JUDGE_PROMPT, semantic.judge_input(pc, rule_by_id, answers, []), schema, max_turns=2)
        calls += clog["calls"]
        if not res:
            continue
        ok, _ = semantic.check_citations(res.get("judgments") or [], pc, set())
        bad = {j["candidate_id"] for j in ok if j["verdict"] == "defect"}
        for n in part:
            flags[n] = cands[n]["candidate_id"] in bad
    return {"flags": flags, "calls": calls, "n_calls": len(parts)}


def tally(labels: list[dict], runs: list[dict]) -> dict:
    """정답과 여러 번 돌린 결과로 재현율·특이도·정밀도·일치(다수결 기준)."""
    n = len(labels)
    maj = {i: sum(r["flags"][i] for r in runs) * 2 > len(runs) for i in range(n)}
    real = [i for i in range(n) if labels[i]["정답"] == "진짜"]
    no = [i for i in range(n) if labels[i]["정답"] == "아님"]
    tp, fp = sum(maj[i] for i in real), sum(maj[i] for i in no)
    same = sum(len({r["flags"][i] for r in runs}) == 1 for i in range(n))
    ever = [i for i in range(n) if any(r["flags"][i] for r in runs)]   # 아무것도 안 잡으면 늘 같은 답이라 일치가 부풂(발견 1)
    pct = lambda a, b: round(a / b, 3) if b else None
    return {"진짜": len(real), "아님": len(no), "잡은 진짜": tp, "헛짚은 아님": fp,
            "재현율": pct(tp, len(real)), "특이도": pct(len(no) - fp, len(no)), "정밀도(참고)": pct(tp, tp + fp),
            "같은 답(모든 번)": pct(same, n), "번마다 잡은 진짜": [sum(r["flags"][i] for i in real) for r in runs],
            "한 번이라도 잡힌 문제": len(ever), "그 안에서 같은 답": pct(sum(all(r["flags"][i] for r in runs) for i in ever), len(ever)),
            # 출제 세션이 '보여 준 예시만으로 사람이 알아볼 수 있나'를 표시한 진짜만(D-177, 표시가 없으면 빼고 셈)
            **({"예시로 보이는 진짜": len(vis), "그중 잡은 진짜": sum(maj[i] for i in vis), "재현율(예시로 보이는 진짜)": pct(sum(maj[i] for i in vis), len(vis))}
               if (vis := [i for i in real if labels[i].get("예시로_보임") is True]) or any("예시로_보임" in x for x in labels) else {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", type=Path, default=LABELS)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--dry", action="store_true", help="AI를 부르지 않고 호출 수만 셈")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--visible", action="store_true", help="예시로 안 보이는 진짜 문제는 빼고 잼(D-177)")
    a = ap.parse_args(argv)
    if not a.labels.exists():
        print(f"정답 파일 없음: {a.labels} (출제 세션이 만듦)")
        return 1
    labels = json.loads(a.labels.read_text(encoding="utf-8"))
    out_l = [x for x in labels if x["판정관"] == "규칙밖"]
    if a.visible:   # 사용량을 줄이려고: 예시로 안 보이는 진짜는 빼고 잼(아님은 모두 남김)
        out_l = [x for x in out_l if not (x["정답"] == "진짜" and x.get("예시로_보임") is False)]
    sem_l = [x for x in labels if x["판정관"] == "의미"]
    items = outside_items(out_l)
    if a.dry:
        per = -(-len(out_l) // PER_CALL) + -(-len(sem_l) // 40)
        print(f"규칙밖 {len(out_l)}개 · 의미 {len(sem_l)}개 → 한 번에 AI 호출 {per}번 × {a.repeat}번 = {per * a.repeat}번(AI 없음)")
        return 0
    res, detail = {}, {}
    for name, labs, fn in (("규칙밖", out_l, lambda rng: run_outside(items, rng)), ("의미", sem_l, lambda rng: run_semantic(sem_l, rng))):
        if not labs:
            continue
        runs = [fn(random.Random(a.seed + k)) for k in range(a.repeat)]
        extra = {}
        if all("raw" in r for r in runs):
            t0 = tally(labs, [{"flags": r["raw"]} for r in runs])
            extra = {"인용 검사 전": {k: t0[k] for k in ("잡은 진짜", "헛짚은 아님", "재현율", "특이도")},
                     "인용 검사가 버린 의심": [r["dropped"] for r in runs]}
        res[name] = tally(labs, runs) | extra | {"AI 호출": sum(r["n_calls"] for r in runs),
                                         "비용(API 환산 추정, 실제 청구 아님)": round(sum(c.get("total_cost_usd") or 0 for r in runs for c in r["calls"]), 2)}
        detail[name] = [{**labs[i], "잡음": [r["flags"][i] for r in runs], **({"의심 글": [r["why"][i] for r in runs]} if all("why" in r for r in runs) else {})}
                        for i in range(len(labs))]
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    body = json.dumps(detail, ensure_ascii=False, indent=1) + "\n"
    for name in ("결과_항목별.json", time.strftime("결과_항목별_%m%d_%H%M.json")):   # 시각 붙은 사본: 실행끼리 항목별로 견주려고(12-19 출제 세션 지적)
        (a.labels.parent / name).write_text(body, encoding="utf-8")
    for name, r in res.items():
        print(f"{name}: 재현율 {r['재현율']} · 특이도 {r['특이도']} · 정밀도(참고) {r['정밀도(참고)']} · 같은 답 {r['같은 답(모든 번)']}"
              f" · 호출 {r['AI 호출']}번 · ${r['비용(API 환산 추정, 실제 청구 아님)']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
