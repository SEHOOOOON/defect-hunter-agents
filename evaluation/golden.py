"""골든셋(PLAN 8-5): 사람이 라벨을 붙일 의미 후보 20~30개를 모으고, 의미 판정관의 판정과 맞춰 봅니다.

- 개발용 변형판·정상판·원본의 실행 기록에서만 모읍니다(평가용 결함은 섞지 않음).
- 사람 라벨은 사람이 씁니다. 이 코드는 라벨을 만들지 않습니다(D-34: 사람만 할 일은 지어내지 않음).
- 판정관 채점은 같은 골든셋을 두 번, **후보 순서를 바꿔** 돌려 일치율을 봅니다(LLM 판정의 위치 편향·흔들림 확인).

실행:
  python -m evaluation.golden collect runs/R010 runs/R011 ...   → evaluation/golden/candidates.json, 라벨표.md
  python -m evaluation.golden score                              → 판정관 2번(순서 바꿈), evaluation/golden/scores.json
  python -m evaluation.golden agree                              → 사람 라벨(labels.json)과의 일치율·κ(AI 호출 없음)
- 판정관 입력은 실제 탐색과 같게 만듭니다(해석 답변, 알려진 결함 목록 포함, D-45).
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import claude_runner, loop, oracle, semantic  # noqa: E402
from hunter.replay_check import records  # noqa: E402

OUT = ROOT / "evaluation" / "golden"


def collect(run_dirs: list[Path], limit: int = 30) -> list[dict]:
    seen, out = set(), []
    for d in run_dirs:
        ledger = json.loads((d / "ledger.json").read_text(encoding="utf-8"))
        recs = list(records(d))
        # 관찰은 기록에서 다시 계산합니다(관찰 항목이 늘어난 뒤에도 옛 실행을 쓸 수 있게)
        obs = [o for r in recs if r.get("ok") and r.get("before") for o in oracle.semantic_observations(r)]
        for c in semantic.candidates(obs, recs, ledger["run_id"]):
            if c["kind"] != "apply_notice":
                continue
            key = (c["template"], json.dumps(c["situation"], sort_keys=True, ensure_ascii=False))
            if key in seen:
                continue
            seen.add(key)
            name = ledger["target"]["name"]
            short = next((x for x in Path(name).parts if x.startswith("DV-")), name)
            out.append({**c, "candidate_id": f"G-{len(out) + 1:03d}", "from": f"{ledger['run_id']}({short})"})
    # 상황이 다양하도록: 부분 처리(바뀐 장비와 안 바뀐 장비가 같이 있음)·차단·전부 처리를 고르게
    def kind(c):
        s = c["situation"]
        return "부분" if s["바뀐 장비 수"] and s["안 바뀐 장비 수"] else ("차단·변화 없음" if not s["바뀐 장비 수"] else "전부")
    random.Random(0).shuffle(out)
    out.sort(key=kind)
    picked, per = [], {}
    for c in out:
        k = kind(c)
        if per.get(k, 0) < limit // 3 + 1 and len(picked) < limit:
            picked.append(c)
            per[k] = per.get(k, 0) + 1
    for i, c in enumerate(picked, 1):
        c["candidate_id"] = f"G-{i:03d}"
    return picked


def sheet(cands: list[dict]) -> str:
    L = ["# 골든셋 라벨표 (사람이 채움)", "",
         "- 각 줄의 '상황'과 '안내'를 보고, 안내의 뜻이 실제 결과와 맞는지 고릅니다: **결함**(모순) / **의도**(맞음) / **애매**",
         "- 기준: 규칙 R-NOTIFY-001-2·R-BATCH-001-2·R-NOTIFY-001-3, 사용자 답 Q3(부분 처리는 '일부만 처리됨'의 뜻이 있으면 됨)",
         "- AI 판정은 이 표에 적지 않습니다(라벨이 AI 판정에 끌려가지 않게). 채운 뒤 `라벨` 칸만 고치면 됩니다.", "",
         "| ID | 나온 곳 | 상황 | 안내(마지막으로 보인 글) | 관찰 수 | 라벨 |", "|---|---|---|---|---|---|"]
    for c in cands:
        s = c["situation"]
        sit = (f"대상 {s['대상 수']}대, 바뀜 {s['바뀐 장비 수']}·안 바뀜 {s['안 바뀐 장비 수']}, "
               f"요청 일부만 반영 {s.get('요청 일부만 반영된 장비 수', 0)}·전혀 안 반영 {s.get('요청이 전혀 반영 안 된 장비 수', 0)}, "
               f"{s['권한']}, 게이트웨이 {s['게이트웨이']}, 잠김 {s['잠긴 대상 수']}·오류 {s['오류 대상 수']}")
        L.append(f"| {c['candidate_id']} | {c['from']} | {sit} | {c['items'][0]['안내']} | {c['count']} | |")
    return "\n".join(L) + "\n"


def score(times: int = 2) -> dict:
    cands = json.loads((OUT / "candidates.json").read_text(encoding="utf-8"))
    rules = {r["id"]: r for r in oracle.load_rules()}
    answers = yaml.safe_load((ROOT / "rules/답변.yaml").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "docs/계약/schemas/semantic_judgment.schema.json").read_text(encoding="utf-8"))
    known = loop.load_known()  # 실제 탐색과 같은 입력(D-45)
    runs, calls = [], []
    for t in range(times):
        order = list(cands)
        random.Random(t).shuffle(order)  # 두 번째는 순서를 바꿔 위치 편향을 봄
        res, log = claude_runner.call("의미 판정관", ROOT / "agents/semantic_judge.md",
                                      semantic.judge_input(order, rules, answers, known), schema, max_turns=2)
        calls += log["calls"]
        ok, bad = semantic.check_citations(res["judgments"] if res else [], order, {k["id"] for k in known})
        runs.append({j["candidate_id"]: j["verdict"] for j in ok})
    ids = [c["candidate_id"] for c in cands]
    agree = sum(1 for i in ids if all(i in r for r in runs) and len({r[i] for r in runs}) == 1)
    result = {"candidates": len(ids), "runs": runs, "self_agreement": f"{agree}/{len(ids)}", "calls": calls,
              "inputs": "해석 답변 + 알려진 결함 목록(D-45)", "human_labels": "labels.json(agree로 비교)"}
    (OUT / "scores.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return result


def agree(threshold: float | None = None) -> dict:
    """사람 라벨과 판정관(두 번)의 일치. AI 호출 없음. 사람이 '애매'라 한 문항은 일치율에서 빼고 따로 셉니다."""
    labels = json.loads((OUT / "labels.json").read_text(encoding="utf-8"))
    to_v = labels["map"]
    human = {k: to_v[v] for k, v in labels["labels"].items()}
    sc = json.loads((OUT / "scores.json").read_text(encoding="utf-8"))
    out = {"scored_with": sc.get("inputs", "옛 입력(해석 답변 일부만)"), "runs": []}
    cats = ["defect", "intended", "ambiguous"]
    for r in sc["runs"]:
        sure = [k for k, v in human.items() if v != "ambiguous"]
        same = sum(1 for k in sure if r.get(k) == human[k])
        missed = [k for k in sure if human[k] == "defect" and r.get(k) == "intended"]  # 사람은 결함, AI는 맞음
        extra = [k for k in sure if human[k] == "intended" and r.get(k) == "defect"]   # 사람은 맞음, AI는 결함
        n = len(human)
        po = sum(1 for k in human if r.get(k) == human[k]) / n
        pe = sum((sum(1 for k in human if human[k] == c) / n) * (sum(1 for k in human if r.get(k) == c) / n) for c in cats)
        kappa = (po - pe) / (1 - pe) if pe < 1 else 1.0
        out["runs"].append({"sure_items": len(sure), "same": same, "rate": round(same / len(sure), 3) if sure else None,
                            "kappa_all": round(kappa, 3), "human_defect_ai_intended": missed, "human_intended_ai_defect": extra,
                            "human_ambiguous_ai": {k: r.get(k) for k, v in human.items() if v == "ambiguous"}})
    (OUT / "agreement.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["collect", "score", "agree"])
    ap.add_argument("runs", nargs="*")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.cmd == "collect":
        cands = collect([Path(r) for r in a.runs])
        (OUT / "candidates.json").write_text(json.dumps(cands, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (OUT / "라벨표.md").write_text(sheet(cands), encoding="utf-8")
        print(f"골든셋 후보 {len(cands)}개 → evaluation/golden/라벨표.md")
    elif a.cmd == "agree":
        r = agree()
        for i, x in enumerate(r["runs"], 1):
            print(f"{i}번째 판정: 사람이 단정한 {x['sure_items']}개 중 같음 {x['same']}개 · κ {x['kappa_all']} · "
                  f"사람은 결함인데 AI는 맞음 {len(x['human_defect_ai_intended'])}개 · 사람은 맞음인데 AI는 결함 {len(x['human_intended_ai_defect'])}개")
    else:
        r = score()
        cost = sum(c.get("total_cost_usd") or 0 for c in r["calls"])
        print(f"판정관 2번 일치 {r['self_agreement']} · 호출 {len(r['calls'])}회(API 환산 약 ${cost:.3f}, 실제 청구 아님)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
