"""AI 대조가 낸 고친 식을 결함 없는 판 기록에 대어 지금 식과 견줌(켜짐·위반·계산 오류, 12-21). 쓰기: python tools/식_대어보기.py tools/out/식_대조2.json runs/A-clean-1 runs/K-clean-1 runs/R1212-A-clean-1"""
import json, sys
from collections import Counter, defaultdict
from pathlib import Path
ROOT = Path.cwd(); sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad
from hunter import rule_expr
from hunter.replay_check import records
from tools.expr_compare import MODES, load_specs
d = json.load(open(sys.argv[1], encoding="utf-8"))
props = {k: v["고친 식"] for k, v in d.items() if v.get("고친 식") and not v.get("문제")}
specs = load_specs()
old, _ = rule_expr.load({"공통": specs["공통"], **{k: specs[k] for k in props if k in specs}})
new, bad = rule_expr.load({"공통": specs["공통"], **props})
cnt = defaultdict(Counter); ex = defaultdict(list)
for run in sys.argv[2:]:
    for c in old + new: c.fired = 0
    for r in records(Path(run)):
        if not (r.get("ok") and r.get("before") and r.get("state")): continue
        o = ad.observe_step(r)
        for tag, cs in (("지금", old), ("제안", new)):
            v, _, errs = rule_expr.evaluate(cs, o, ad.VIEWS, MODES["내부"])
            for x in v:
                cnt[x[0]]["위반_" + tag] += 1
                if tag == "제안" and len(ex[x[0]]) < 3: ex[x[0]].append({"동작": o.get("동작"), "인자": o.get("인자"), "값": str(x[-1])[:250]})
            for e in errs:
                k = e[0] if isinstance(e, (list, tuple)) else "공통"
                cnt[k]["오류_" + tag] += 1
                if tag == "제안" and len(ex[k]) < 3: ex[k].append(str(e)[:200])
    for c in old: cnt[c.id]["켜짐_지금"] += c.fired
    for c in new: cnt[c.id]["켜짐_제안"] += c.fired
rows = {}
for k in props:
    c = cnt[k]
    ok = k not in bad and c["위반_제안"] <= c["위반_지금"] and c["오류_제안"] == 0 and c["켜짐_제안"] >= c["켜짐_지금"] and c["켜짐_제안"] > 0
    rows[k] = {**{x: c[x] for x in ("켜짐_지금", "켜짐_제안", "위반_지금", "위반_제안", "오류_제안")}, "읽기 실패": bad.get(k), "통과": ok, "예": ex.get(k, [])}
    print(("통과 " if ok else "걸림 ") + k, rows[k]["켜짐_지금"], "→", rows[k]["켜짐_제안"], "| 위반", rows[k]["위반_지금"], "→", rows[k]["위반_제안"], "| 오류", rows[k]["오류_제안"], "| 읽기", bad.get(k))
out = Path(sys.argv[1]).with_name(Path(sys.argv[1]).stem + "_대어보기.json")
out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print("통과", sum(v["통과"] for v in rows.values()), "/", len(rows), "→", out.name)
