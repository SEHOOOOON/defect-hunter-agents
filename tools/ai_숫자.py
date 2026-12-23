"""근거 문서(docs/점검/v3_AI_근거.md)에 쓰는 숫자를 기록 파일에서 뽑습니다. 문서의 숫자는 손으로 옮기지 않고 이것과 맞춥니다.

실행: python tools/ai_숫자.py
"""
import json
import statistics
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
read = lambda p: (ROOT / p).read_text(encoding="utf-8")  # noqa: E731

for run in ("A-clean-1", "R1212-A-clean-1", "K-clean-1"):
    d = json.loads(read(f"runs/{run}/ledger.json"))
    print(run, "동작", d["counts"]["actions"], "신고", d["counts"]["issues"], "AI 호출", len(d["calls"]),
          "환산 $", round(sum(c.get("total_cost_usd") or 0 for c in d["calls"]), 2))
rows = [(k, v) for r in yaml.safe_load(read("evaluation/v3_AI_의심39_가림.yaml")).values() for k, v in r.items()]
left = list(yaml.safe_load(read("evaluation/v3_AI_남은의심10_가림.yaml")).items())
for name, rs in (("그때 시험한 39건", rows), ("나중에 시험한 10건", left), ("합쳐서 49건", rows + left)):
    c = Counter(v["가림"] for _, v in rs)
    sensor = sum("관찰기" in v.get("까닭", "") for _, v in rs)
    print(name, dict(c), "| 정확도", f"{c['진짜']}/{c['진짜'] + c['아님']} = {c['진짜'] / (c['진짜'] + c['아님']):.0%}",
          "| 관찰기 고장 뺀", f"{c['진짜']}/{c['진짜'] + c['아님'] - sensor} = {c['진짜'] / (c['진짜'] + c['아님'] - sensor):.0%}")
bugs = {v["버그"] for _, v in rows + left if "버그" in v}
by = [{v["버그"] for v in yaml.safe_load(read("evaluation/v3_AI_의심39_가림.yaml"))[r].values() if "버그" in v} for r in ("A-clean-1", "R1212-A-clean-1")]
by[1] |= {v["버그"] for _, v in left if "버그" in v}
print("실행별 버그 가짓수", [len(x) for x in by], "둘 다 찾은 것", len(by[0] & by[1]))
print("사람 판정과 다른 것", sum("사람 판정과 다름" in v for _, v in rows))
ev = json.loads(read("evaluation/v3_AI_엣지케이스.json"))
few = sorted(v["꼭 필요한 동작 수"] for v in ev.values() if "꼭 필요한 동작 수" in v)
first = sorted(v["처음 동작 수"] for v in ev.values() if "처음 동작 수" in v)
eye = yaml.safe_load(read("evaluation/v3_AI_눈시험_가림.yaml"))
bugs |= {v["버그"] for v in eye.values() if "버그" in v}   # AI 끈 기록을 보여 주고 찾은 것(U66)까지
assert bugs == set(ev), bugs ^ set(ev)
caught = [k for k, v in ev.items() if v.get("되먹인 뒤 잡는 검사식") or v["잡는 검사식"]]
print("되먹인 뒤 검사식이 잡는 것", len(caught), "못 잡는 것", sorted(set(ev) - set(caught)))
print("서로 다른 버그", len(bugs), "| 버그 판 2/2·고친 판 0/2", sum(all(v["그 버그만 있는 판"]) and not any(v["다 고친 판"]) for v in ev.values()),
      "| 검사식이 잡은 것", [k for k, v in ev.items() if v["잡는 검사식"]])
print("동작 수 가운뎃값", statistics.median(first), "→", statistics.median(few), "| 4동작 이상", sum(n >= 4 for n in few), "/", len(few), few)

print("\n== 같은 기록을 AI에게 보여 준 시험(runs/EYE-K)")
raw = json.loads(read("runs/EYE-K/의심.json"))
assert set(eye) == {s["evidence_id"][-5:] for s in raw["의심"]} and len(eye) == len(raw["의심"])
c = Counter(v["가림"] for v in eye.values())
print("의심", len(eye), dict(c), "| 진짜 가짓수", sorted({v["버그"] for v in eye.values() if "버그" in v}), "| 본 묶음", raw["본 묶음"], "| 환산 $", raw["환산 $"])

print("\n== 버그를 고친 새 화면에서 AI 켠 실행")
cost = 0
for run in ("V3AI-41", "V3AI-42", "V3AI-43"):   # 42는 앱이 꺼져 원장이 없음(마지막 검토만 이어서 함) → 단계·호출 기록에서 셈
    lines = lambda f: [json.loads(x) for x in read(f"runs/{run}/{f}").splitlines() if x.strip()]  # noqa: B023, E731
    usd = sum(c.get("total_cost_usd") or 0 for c in lines("calls.jsonl"))
    cost += usd
    print(run, "단계", len(lines("steps.jsonl")), "AI 호출", len(lines("calls.jsonl")), "환산 $", round(usd, 2))
new = [v["가림"] for r in yaml.safe_load(read("evaluation/v3_AI_새화면_가림.yaml")).values() for v in r.values() if "가림" in v]
print("의심", len(new), dict(Counter(new)))
print("합계 환산 $", round(cost, 2))

print("\n== 검사식")
import sys  # noqa: E402
sys.path.insert(0, str(ROOT))
from hunter import rule_expr  # noqa: E402
from tools.expr_compare import load_specs  # noqa: E402
print("검사식", len(rule_expr.load(load_specs())[0]), "장")

print("\n== 검사할 상황이 한 번도 안 온 카드(결함 없는 옛 화면, 약 7,000동작)")
reach = json.loads(read("evaluation/v3_도달_AI켬끔_20261223.json"))   # tools/reach.py로 잼
ai_cards = {c["id"] for c in yaml.safe_load(read("rules/v2/rule_cards.yaml")) if "AI가" in f"{c.get('note')}{c.get('origin')}"}
print("AI가 찾은 버그를 옮긴 카드는 AI에게 유리해 뺌:", len(ai_cards), "장 → 남은", len(set(reach["묶음"]) - ai_cards), "장")
for run, r in reach["기록별"].items():
    print(run, "단계", r["단계 수"], "안 닿은 카드", len(set(r["못 간 카드(공식 48장 밖)"]) - ai_cards) + r["못 간 카드 중 공식 48장"])
