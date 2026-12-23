"""탐색이 카드가 말하는 상황까지 갔는지 잽니다(v3 4단계 '균형 순찰'의 자, D-184). AI·브라우저를 안 쓰고 기록만 읽습니다.

  python tools/reach.py runs/A-clean-1 runs/K-clean-1 --out evaluation/v3_도달.json [--groups 앞서_잰.json]

카드 묶음(셋의 합 = 식이 있는 카드 수):
  재는 카드    도달 = '언제'가 참이고 '대상'이 비지 않은 단계가 1번 이상(rule_expr.Card.fired와 같은 셈)
  늘 켜짐      95% 넘는 단계에서 켜짐 — 탐색이 아무 데도 안 가도 도달로 나와 도달률에 안 넣음
  잴 수 없음   늘 켜지는데 조건이 '기대' 안에 숨어 있어, 켜짐으로는 그 상황에 갔는지 알 수 없음
묶음은 처음 잴 때 정하고, 다음부터 --groups로 같은 묶음을 씁니다.
"""
from __future__ import annotations

import ast
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import rule_expr  # noqa: E402

ALWAYS = 0.95
FORMAL = ROOT / "evaluation/v3_공식시험_카드48.json"


def split_when(src: str | None) -> tuple[list[str], bool]:
    """'언제'를 '그리고' 조각으로 나눔 → (조각 글, 나눌 수 있었나). 맨 바깥이 '또는'이면 억지로 나누지 않음."""
    if src in (None, ""):
        return [], True
    e = ast.parse(str(src), mode="eval").body

    def flat(n):
        return [x for v in n.values for x in flat(v)] if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.And) else [n]
    return [ast.unparse(n) for n in flat(e)], not (isinstance(e, ast.BoolOp) and isinstance(e.op, ast.Or))


def hidden_condition(expect: str) -> bool:
    """'기대' 안에 조건이 숨었나: '…거나'로 빠져나감, 조건이 아니면 그냥 참, 거른 뒤 남은 것만 모두 봄(남은 것이 없으면 통과)."""
    e = ast.parse(str(expect), mode="eval").body
    if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.Or):
        return True
    for n in ast.walk(e):
        if isinstance(n, ast.IfExp) and any(isinstance(b, ast.Constant) and b.value is True for b in (n.body, n.orelse)):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "all" and n.args \
                and isinstance(n.args[0], (ast.GeneratorExp, ast.ListComp)) and any(g.ifs for g in n.args[0].generators):
            return True
    return False


def path_of(action: str, user: bool) -> str:
    return "API" if action == "api" else "화면" if user else "현장·사건"


def _devices(targets: list, env: dict, before) -> set[int]:
    """이 검사가 보는 장비. 대상이 장비가 아니면 동작의 인자, 그것도 없으면 골라 둔 장비."""
    known = set(env.get("장비") or {})
    pick = lambda x: x.get("id") if isinstance(x, dict) else x[0] if isinstance(x, tuple) and x else x
    ids = {d for d in map(pick, targets) if type(d) is int and d in known}
    a = env.get("인자") or {}
    args = [a.get("dev_id")] + (a.get("ids") if isinstance(a.get("ids"), list) else [])
    return ids or {d for d in args if type(d) is int and d in known} or set(getattr(before, "선택", None) or ())


def mixed_states(devs: set[int], before) -> list[str]:
    """동작 전에 그 장비가 어떤 상태와 섞여 있었나."""
    dev = getattr(before, "장비", None) or {}
    busy = (getattr(before, "처리중", None) or set()) | (getattr(before, "재부팅중", None) or set())
    out = ["처리 중"] if devs & busy else []
    out += ["잠김"] if any((dev.get(d) or {}).get("locked") for d in devs) else []
    off = getattr(before, "게이트웨이", True) is False or any((dev.get(d) or {}).get("status") == "OFFLINE" for d in devs)
    return out + (["통신 끊김"] if off else []) or ["보통"]


def edges(limits: list[tuple[int, int]]) -> set[int]:
    """한계값 바로 아래·같음·바로 위."""
    return {x + k for lo_hi in limits for x in lo_hi for k in (-1, 0, 1)}


def temp_limits() -> list[tuple[int, int]]:
    """설정 온도(°C) 한계는 승인된 규칙 카드에서 읽음."""
    out = set()
    for p in ("rules/rule_cards.yaml", "rules/v2/rule_cards.yaml"):
        d = yaml.safe_load((ROOT / p).read_text(encoding="utf-8"))
        for c in d if isinstance(d, list) else d.get("cards") or []:
            q = c.get("params") or {}
            if c.get("approval") == "승인" and c["id"].startswith("R-TEMP-001") and "min" in q and "max" in q \
                    and "F" not in str(q.get("unit", "")) and "화씨" not in str(q):
                out.add((q["min"], q["max"]))
    return sorted(out)


def asked_temps(env: dict) -> set[int]:
    """이번 동작이 요청한 설정 온도(API 본문, 예약, 패널에서 적용)."""
    api, a = env.get("API") or {}, env.get("인자") or {}
    found = []
    for box in ((api.get("본문") or {}), a):
        if isinstance(box, dict):
            found += [box.get("setTemp"), (box.get("set") or {}).get("setTemp") if isinstance(box.get("set"), dict) else None]
    if str(env.get("동작", "")).startswith("apply"):
        found.append((getattr(env.get("전"), "대기값", None) or {}).get("setTemp"))
    return {t for t in found if type(t) in (int, float)}


class Reach:
    def __init__(self, specs: dict, limits: list[tuple[int, int]] = ()):
        self.cards, self.bad = rule_expr.load(specs)
        self.edge = edges(limits)
        self.pieces, self.whole = {}, {}
        for c in self.cards:
            src, ok = split_when(c.spec.get("언제"))
            self.pieces[c.id] = [(s, rule_expr.compile_expr(s)[0]) for s in src]
            self.whole[c.id] = ok
        self.steps = 0
        self.fired = Counter()
        self.first, self.best = {}, {}
        self.paths, self.mixes, self.edges_hit = {}, {}, {}

    def see(self, env: dict, step_id: str = "") -> list[str]:
        """한 단계의 낱말(어댑터가 만든 것)을 보고 센 뒤, 이번에 도달한 카드 번호를 돌려줌."""
        self.steps += 1
        env = {**env}
        if isinstance(env.get("전"), dict):
            env["전"] = SimpleNamespace(**env["전"])
        if self.cards:
            env = self.cards[0].shared.fill(env, [])
        full, memo, now = {"__builtins__": {}, **rule_expr.FUNCS, **env}, {}, []

        def val(src, code):
            if src not in memo:
                try:
                    memo[src] = bool(eval(code, full))  # noqa: S307 — compile_expr가 허용한 모양만
                except Exception:  # noqa: BLE001 — 앞 조각이 거짓이라 뒤 조각을 셀 수 없는 때가 많음
                    memo[src] = None
            return memo[src]
        for c in self.cards:
            got = [val(s, code) for s, code in self.pieces[c.id]]
            targets = None
            if all(got) and "대상" in c.code:
                try:
                    targets = list(eval(c.code["대상"][0], full))  # noqa: S307
                except Exception:  # noqa: BLE001
                    targets = []
            hit = all(got) and (targets is None or bool(targets))
            if not hit and not self.fired[c.id]:
                n = sum(x is True for x in got)
                if c.id not in self.best or n > self.best[c.id]["참 수"]:
                    self.best[c.id] = {"참 수": n, "단계": step_id, "동작": env.get("동작"),
                                       "조각": got, "대상 비었음": all(got)}
            if hit:
                self.fired[c.id] += 1
                self.first.setdefault(c.id, step_id)
                now.append(c.id)
                devs = _devices(targets or [], env, env.get("전"))
                self.paths.setdefault(c.id, Counter())[path_of(str(env.get("동작")), bool(env.get("사람동작")))] += 1
                self.mixes.setdefault(c.id, Counter()).update(mixed_states(devs, env.get("전")))
                self.edges_hit.setdefault(c.id, Counter()).update(asked_temps(env) & self.edge)
        return now

    def nearest(self, cid: str) -> dict | None:
        """아직 못 간 카드가 가장 가까웠던 순간: 참인 조각, 거짓인 조각, 셀 수 없던 조각."""
        b = self.best.get(cid)
        if b is None or self.fired[cid]:
            return None
        src = [s for s, _ in self.pieces[cid]]
        pick = lambda want: [s for s, v in zip(src, b["조각"]) if v is want]
        return {"단계": b["단계"], "동작": b["동작"], "참": pick(True), "거짓": pick(False), "못 셈": pick(None),
                **({"대상 비었음": True} if b["대상 비었음"] else {}), **({} if self.whole[cid] else {"나눌 수 없음": True})}

    def result(self) -> dict:
        return {"단계 수": self.steps, "켜짐": dict(self.fired), "첫 단계": self.first,
                "가까웠던 순간": {c.id: self.nearest(c.id) for c in self.cards if not self.fired[c.id]},
                "길": {k: dict(v) for k, v in self.paths.items()}, "섞인 상태": {k: dict(v) for k, v in self.mixes.items()},
                "경계값": {k: {str(t): n for t, n in v.items()} for k, v in self.edges_hit.items() if v}}


def group(cards: list, fired: dict, steps: int) -> dict[str, str]:
    """카드 → 묶음. 셋 중 하나에만 들어감."""
    return {c.id: "재는 카드" if fired.get(c.id, 0) <= ALWAYS * steps
            else "잴 수 없음" if hidden_condition(c.spec["기대"]) else "늘 켜짐" for c in cards}


def merge(parts: list[dict]) -> dict:
    """기록 여러 개를 합침. 가까웠던 순간은 참 조각이 많은 쪽."""
    out = {"단계 수": sum(p["단계 수"] for p in parts), "켜짐": Counter(), "첫 단계": {}, "가까웠던 순간": {},
           "길": {}, "섞인 상태": {}, "경계값": {}}
    for p in parts:
        out["켜짐"].update(p["켜짐"])
        for k, v in p["첫 단계"].items():
            out["첫 단계"].setdefault(k, v)
        for box in ("길", "섞인 상태", "경계값"):
            for k, v in p[box].items():
                out[box].setdefault(k, Counter()).update(v)
    for p in parts:
        for k, v in p["가까웠던 순간"].items():
            if v and not out["켜짐"].get(k) and len(v["참"]) > len((out["가까웠던 순간"].get(k) or {"참": []})["참"]) - (k not in out["가까웠던 순간"]):
                out["가까웠던 순간"][k] = v
    return out


def score(part: dict, groups: dict[str, str], hidden: set[str], formal: set[str]) -> dict:
    """숫자 요약. 다양성은 재는 카드만, 카드마다 서로 다른 것의 수를 더함."""
    meas = [c for c, g in groups.items() if g == "재는 카드"]
    hit = [c for c in meas if part["켜짐"].get(c)]
    zero = sorted(set(meas) - set(hit))
    kinds = lambda box: Counter(k for c in hit for k in part[box].get(c, {}))
    return {"단계 수": part["단계 수"], "묶음별 카드 수": dict(Counter(groups.values())),
            "도달": f"{len(hit)}/{len(meas)}", "도달률(%)": round(100 * len(hit) / len(meas), 1) if meas else None,
            "도달했지만 기대 안에 조건이 더 있는 카드": len([c for c in hit if c in hidden]),
            "10번 미만으로 닿은 카드": len([c for c in hit if part["켜짐"][c] < 10]),
            "길별 카드 수": dict(kinds("길")), "섞인 상태별 카드 수": dict(kinds("섞인 상태")),
            "카드×길 수": sum(len(part["길"].get(c, {})) for c in hit), "카드×섞인 상태 수": sum(len(part["섞인 상태"].get(c, {})) for c in hit),
            "카드×경계값 수": sum(len(part["경계값"].get(c, {})) for c in hit),
            "못 간 카드(공식 48장 밖)": [c for c in zero if c not in formal], "못 간 카드 중 공식 48장": len([c for c in zero if c in formal])}


def scan(run: str) -> dict:
    from adapters.vccs_v2 import observe as ad
    from hunter.replay_check import records
    from tools.expr_compare import load_specs
    r = Reach(load_specs(), temp_limits())
    for rec in records(Path(run)):
        if rec.get("ok") and rec.get("before") and rec.get("state"):
            r.see(ad.observe_step(rec), rec["id"])
    return r.result()


def main(argv) -> int:
    from tools.expr_compare import load_specs
    opts = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
    runs = [a for a in argv if a.startswith("runs")]
    if not runs or "--out" not in opts:
        sys.exit(__doc__)
    cards, bad = rule_expr.load(load_specs())
    with ProcessPoolExecutor(max_workers=3) as ex:
        parts = dict(zip(runs, ex.map(scan, runs)))
    total = merge(list(parts.values()))
    formal = set(json.loads(FORMAL.read_text(encoding="utf-8"))["카드"])
    old = json.loads(Path(opts["--groups"]).read_text(encoding="utf-8")) if "--groups" in opts else None
    groups = group(cards, total["켜짐"], total["단계 수"])
    groups |= {c: g for c, g in (old or {}).get("묶음", {}).items() if c in groups}   # 뒤에 생긴 카드만 새로 정함
    if set(groups) != {c.id for c in cards}:
        sys.exit(f"묶음과 지금 식의 카드가 다릅니다: {sorted(set(groups) ^ {c.id for c in cards})[:5]}")
    hidden = {c.id for c in cards if hidden_condition(c.spec["기대"])}
    sha = lambda p: hashlib.sha256(Path(p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]
    src = ["rules/v2/식.yaml", "rules/v2/식_고침.yaml", "rules/v2/식_초안.yaml", "hunter/rule_expr.py", "adapters/vccs_v2/observe.py", "tools/reach.py"]
    res = {"지문": {**{s: sha(ROOT / s) for s in src}, **{f"{r}/steps.jsonl": sha(Path(r) / "steps.jsonl") for r in runs}},
           "묶음 출처": opts.get("--groups") or "이 기록들로 정함(늘 켜짐 = 95% 넘는 단계)", "식 있는 카드": len(cards), "식 읽기 실패": bad,
           "나눌 수 없는 '언제'": sum(not split_when(c.spec.get("언제"))[1] for c in cards),
           "합": score(total, groups, hidden, formal), "기록별": {r: score(p, groups, hidden, formal) for r, p in parts.items()},
           "묶음": groups, "잴 수 없음 목록": sorted(c for c, g in groups.items() if g == "잴 수 없음"),
           "카드": {c: {"켜짐": total["켜짐"].get(c, 0), "길": dict(total["길"].get(c, {})), "섞인 상태": dict(total["섞인 상태"].get(c, {})),
                       "경계값": dict(total["경계값"].get(c, {})), "가까웠던 순간": total["가까웠던 순간"].get(c)}
                  for c in groups if c not in formal}}   # 공식 48장은 수만 셈: 카드별 값은 안 남김
    Path(opts["--out"]).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    show = lambda s: {k: (len(v) if isinstance(v, list) else v) for k, v in s.items()}
    print(json.dumps({"합": show(res["합"]), **{r: show(s) for r, s in res["기록별"].items()}}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
