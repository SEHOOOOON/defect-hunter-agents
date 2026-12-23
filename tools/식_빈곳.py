"""식 전체로 보아 '아무도 안 보는 곳'이 어디인지 셈(12-22, AI·브라우저 안 씀, 결함·정답 안 봄).

결함 없는 판 기록에서 동작이 일으킨 변화를 하나씩 안 일어난 것처럼 되돌리거나(앞 값으로) 엉뚱한 장비를 바꿔 놓고,
식 전체 중 한 장이라도 새로 위반을 내는지 봅니다. 못 알아챈 비율이 높은 (망가뜨린 것 × 동작)이 눈의 빈 곳입니다.
진짜 결함은 이보다 다양하므로 '찾는 비율'이 아니라 어디를 볼지 고르는 데만 씁니다.

  python tools/식_빈곳.py runs/A-clean-1 runs/K-clean-1 [--per 40] [--out tools/out/식_빈곳.json]
"""
from __future__ import annotations

import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import rule_expr  # noqa: E402
from hunter.replay_check import records  # noqa: E402
from tools.expr_compare import MODES, load_specs  # noqa: E402

HIST, TOAST = ("새이력", "이력길이", "이력끝"), ("안내", "화면_지금안내")
SKIP = {"전", "동작", "인자", "지금시각", "화면갱신_최대", "화면갱신대기", "화면_옛값장비", "요청때_바쁨", "사람동작", "사용자이름", "시험고장"}
CONTROL = ("status", "mode", "setTemp", "fanSpeed", "locked")


def broken(o: dict, rng: random.Random):
    """(망가뜨린 것, 망가뜨린 관찰). 동작 전 값과 동작은 그대로 둠."""
    b = o["전"]
    changed = [k for k, v in o.items() if k in b and k not in SKIP and b[k] != v]
    screens = {k: b[k] for k in changed if k.startswith("화면_") and k not in TOAST}
    dev, old = o.get("장비") or {}, b.get("장비") or {}
    if "장비" in changed:
        yield "장비 효과가 통째로 안 일어남(화면도 옛 값)", {**o, "장비": old, **screens}
        for f in CONTROL:
            js = [j for j in dev if j in old and dev[j].get(f) != old[j].get(f)]
            if js:
                j = rng.choice(js)
                yield f"장비 하나의 {f}만 안 바뀜", {**o, "장비": {**dev, j: {**dev[j], f: old[j].get(f)}}}
    for k in changed:
        if k != "장비" and k not in HIST + TOAST:
            yield f"{k}만 옛 값", {**o, k: b[k]}
    if o.get("새이력"):
        yield "이력이 안 남음", {**o, "새이력": [], "이력길이": b.get("이력길이"), "이력끝": b.get("이력끝")}
    if o.get("안내"):
        yield "안내가 안 뜸", {**o, "안내": [], "화면_지금안내": None}
    same = [j for j in dev if j in old and dev[j] == old[j] and dev[j].get("status") in ("OPERATION", "STOP")]
    if same:   # 이번에 안 바뀐 장비 하나가 덩달아 바뀜(카드 글도 맞춰 바꿔 화면·속 불일치로는 안 드러나게)
        j = rng.choice(same)
        fan = "HIGH" if dev[j].get("fanSpeed") != "HIGH" else "LOW"
        name = {"LOW": "약풍", "MED": "중풍", "HIGH": "강풍", "AUTO": "자동"}
        text = dict(o.get("화면_카드글") or {})
        if isinstance(text.get(j), str) and name.get(dev[j].get("fanSpeed"), "?") in text[j]:
            text[j] = text[j].replace(name[dev[j]["fanSpeed"]], name[fan])
            yield "엉뚱한 장비의 풍량이 바뀜", {**o, "장비": {**dev, j: {**dev[j], "fanSpeed": fan}}, "화면_카드글": text}


def scan(a) -> dict:
    run, per = a
    cards, rng = rule_expr.load(load_specs())[0], random.Random(20261222)
    by = defaultdict(list)
    for r in records(Path(run)):
        if r.get("ok") and r.get("before") and r.get("state"):
            by[r["action"]["name"]].append(r)
    out: dict = {}

    def hit(o):
        return {v[0] for v in rule_expr.evaluate(cards, o, ad.VIEWS, MODES["내부"])[0]}
    for name, rs in by.items():
        for r in rng.sample(rs, min(per, len(rs))):
            o = ad.observe_step(r)
            base = hit(o)
            for what, m in broken(o, rng):
                got = hit(m) - base
                x = out.setdefault(f"{what} | {name}", {"해 봄": 0, "알아챔": 0, "카드": Counter(), "못 알아챈 단계": []})
                x["해 봄"] += 1
                x["알아챔"] += bool(got)
                x["카드"].update(got)
                if not got and len(x["못 알아챈 단계"]) < 3:
                    x["못 알아챈 단계"].append(r["id"])
    return out


def main(argv: list[str]) -> int:
    opt = lambda k, d: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
    per, runs = int(opt("--per", 40)), [a for a in argv if a.startswith("runs")]
    tot: dict = {}
    with ProcessPoolExecutor(2) as ex:
        for part in ex.map(scan, [(r, per) for r in runs]):
            for k, v in part.items():
                t = tot.setdefault(k, {"해 봄": 0, "알아챔": 0, "카드": Counter(), "못 알아챈 단계": []})
                t["해 봄"] += v["해 봄"]
                t["알아챔"] += v["알아챔"]
                t["카드"].update(v["카드"])
                t["못 알아챈 단계"] = (t["못 알아챈 단계"] + v["못 알아챈 단계"])[:3]
    Path(ROOT / opt("--out", "tools/out/식_빈곳.json")).write_text(json.dumps(tot, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds: dict = defaultdict(lambda: [0, 0])
    for k, v in tot.items():
        kinds[k.split(" | ")[0]][0] += v["해 봄"]
        kinds[k.split(" | ")[0]][1] += v["알아챔"]
    print("전체", sum(v[1] for v in kinds.values()), "/", sum(v[0] for v in kinds.values()))
    for k, (n, c) in sorted(kinds.items(), key=lambda x: x[1][1] / x[1][0]):
        miss = sorted(((v["해 봄"] - v["알아챔"], x.split(" | ")[1]) for x, v in tot.items() if x.startswith(k + " | ")), reverse=True)[:5]
        print(f"{c:5}/{n:<5} {100 * c // n:3}%  {k}  · 많이 놓친 동작 {[(b, a) for a, b in miss if a]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
