"""고친 식이 옛 식보다 느슨해졌는지 '망가뜨려 보기'로 셈(12-21, AI 안 씀, 결함·정답 안 봄).
결함 없는 판 기록에서 옛 식이 돈 단계의 '지금' 관찰 값을 하나씩 망가뜨리고(낱말을 비우거나 장비 값 하나를 바꿈)
옛 식만 위반 → 새 식이 놓침(느슨), 새 식만 위반 → 새 식이 더 봄. 쓰기:
  python tools/식_망가뜨려보기.py tools/out/식_대조2.json runs/A-clean-1 [--per 30]"""
import copy, json, random, sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad
from hunter import rule_expr
from hunter.replay_check import records
from tools.expr_compare import MODES, load_specs

FIELDS = {"status": ("RUN", "STOP"), "mode": ("COOL", "HEAT"), "fanSpeed": ("LOW", "HIGH")}


def mutations(o: dict):
    """(이름, 망가뜨린 관찰). '전'·동작·인자는 그대로(사실이 바뀌면 다른 상황이 됨)."""
    for k, v in o.items():
        if k in ("전", "동작", "인자") or v is None:
            continue
        e = type(v)() if isinstance(v, (dict, list, str)) else (not v) if isinstance(v, bool) else v + 1 if isinstance(v, (int, float)) else None
        if e is not None and e != v:
            yield f"{k} 비움/바꿈", {**o, k: e}
    for j, dv in (o.get("장비") or {}).items():
        for f, (a, b) in FIELDS.items():
            if f in dv:
                yield f"장비 {f}", {**o, "장비": {**o["장비"], j: {**dv, f: b if dv[f] == a else a}}}
        for f in ("setTemp", "locked"):
            if f in dv and dv[f] is not None:
                yield f"장비 {f}", {**o, "장비": {**o["장비"], j: {**dv, f: (not dv[f]) if f == "locked" else dv[f] + 1}}}
    if isinstance(o.get("API"), dict):
        yield "API 상태 500", {**o, "API": {**o["API"], "상태": 500, "오류코드": "X"}}
    for k in ("화면_카드글", "화면_배지"):
        if isinstance(o.get(k), dict) and o[k]:
            j = next(iter(o[k]))
            yield f"{k} 한 칸 바꿈", {**o, k: {**o[k], j: "엉뚱함" if isinstance(o[k][j], str) else []}}


def prep(o: dict, shared):
    seen = lambda k: ad.VIEWS.get(k) in MODES["내부"] or ad.VIEWS.get(k) == "동작"
    before = o.get("전") or {}
    env = {k: v for k, v in o.items() if seen(k)}
    env["전"] = SimpleNamespace(**{k: v for k, v in before.items() if seen(k)})
    return shared.fill(env, [])


def bad(c, env):
    try:
        return bool(c.check(env)), False
    except Exception:  # noqa: BLE001
        return False, True


def main(argv):
    per = int(argv[argv.index("--per") + 1]) if "--per" in argv else 30
    src = Path(argv[0]); runs = [a for a in argv[1:] if a.startswith("runs")]
    d = json.loads(src.read_text(encoding="utf-8"))
    r = json.loads(src.with_name(src.stem + "_대어보기.json").read_text(encoding="utf-8"))
    s = load_specs()
    ks = [k for k in r if r[k]["통과"] and k in s]   # 새로 생긴 식은 견줄 옛 식이 없음
    old, _ = rule_expr.load({"공통": s["공통"], **{k: s[k] for k in ks}})
    new, _ = rule_expr.load({"공통": s["공통"], **{k: d[k]["고친 식"] for k in ks}})
    O = {c.id: c for c in old}; N = {c.id: c for c in new}
    steps = {k: [] for k in ks}
    for run in runs:
        for rec in records(Path(run)):
            if not (rec.get("ok") and rec.get("before") and rec.get("state")):
                continue
            o = ad.observe_step(rec); env = prep(o, old[0].shared)
            for k in ks:
                c = O[k]; f0 = getattr(c, "fired", 0)
                bad(c, env)
                if getattr(c, "fired", 0) > f0:   # 옛 식이 실제로 돈 단계만
                    steps[k].append(o)
    rng = random.Random(20261221); res = {}
    for k in ks:
        pick = rng.sample(steps[k], min(per, len(steps[k])))
        n = Counter()
        for o in pick:
            for name, m in mutations(o):
                env = prep(m, old[0].shared)
                (bo, eo), (bn, en) = bad(O[k], env), bad(N[k], env)
                n["망가뜨림"] += 1
                if bo and not bn: n["옛 것만 잡음(느슨)"] += 1
                if bn and not bo: n["새 것만 잡음(더 봄)"] += 1
                if bo and bn: n["둘 다 잡음"] += 1
                if en and not eo: n["새 것만 계산 오류"] += 1
        res[k] = {"고른 단계": len(pick), **n}
    out = src.with_name(src.stem + "_망가뜨림.json")
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    loose = {k: v for k, v in res.items() if v.get("옛 것만 잡음(느슨)")}
    print(f"카드 {len(res)}장 · 느슨해진 흔적 있는 카드 {len(loose)}장 → {out.name}")
    for k, v in sorted(loose.items(), key=lambda x: -x[1]["옛 것만 잡음(느슨)"]):
        print(" ", k, v)
    print("새 것만 잡음 합계", sum(v.get("새 것만 잡음(더 봄)", 0) for v in res.values()), "· 둘 다", sum(v.get("둘 다 잡음", 0) for v in res.values()))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
