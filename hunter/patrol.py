"""균형 순찰(v3 4단계, D-184): 넓은 순찰은 그대로 두고 더하는 것들. 모두 기본값 꺼짐이고 스위치가 셋입니다.

  넓게(--wide)      코드만: 경계값, 길게 이어 누르기, 얇게 닿은 상황에 가서 더 해 보기. AI를 켠 방식과 안 켠 방식에 똑같이 넣음
  피드백(--feedback) 탐색 설계관에게 '계획이 실제로 어떻게 됐나'와 '카드 상황에 어디까지 왔나'를 알려 줌
  목적지(--goal)     한 번도 못 간 카드 상황에만 AI를 부름(카드마다 많아야 2번, 그래도 안 되면 '못 만듦')

AI에게 결함·정답·제품 소스는 주지 않고, 공식 시험에 쓰는 카드라는 표시도 하지 않습니다.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOAL_PROMPT = ROOT / "agents" / "goal_planner.md"
ROUTES = ROOT / "rules" / "v2" / "닿는_길.json"   # 잘 안 닿는 카드 상황까지 가는 짧은 순서(결함 없는 판 기록에서 모음)
GOAL_SCHEMA = ROOT / "docs" / "계약" / "schemas" / "goal_plan.schema.json"

# 전체 예산에서 차지하는 몫(어림값, D-184). 목적지·자유는 '많아야'이고, 남으면 탐색 설계관이 씀
SHARE = {"목적지": 0.25, "자유": 0.15, "이어 누르기": 0.10, "가서 더 해 보기": 0.20}
GOAL_BATCH, GOAL_TRIES, GOAL_STEPS = 8, 2, 40   # 한 호출에 카드 8장까지, 카드마다 2번까지, 한 순서 40동작까지
THIN = 10            # 이보다 적게 닿은 카드는 '얇게 닿음'
ROUTE_MAX = 25       # 이보다 긴 순서는 변형할 뼈대로 안 씀
GO_ON = 15           # 닿은 뒤 같은 창에서 더 누를 수

S = lambda _act, **a: {"name": _act, **({"args": a} if a else {})}  # noqa: E731


def watcher():
    """탐색 단계마다 부를 것: 카드 상황에 닿았는지 셈(tools/reach.py와 같은 코드)."""
    from adapters.vccs_v2 import observe as ad
    from tools.expr_compare import load_specs
    from tools.reach import Reach, temp_limits
    r = Reach(load_specs(), temp_limits())
    r.routes = {}

    def on_step(rec: dict, steps: list[dict]) -> None:
        for cid in r.see(ad.observe_step(rec), rec.get("id") or ""):
            old = r.routes.get(cid)
            if len(steps) <= ROUTE_MAX and (old is None or len(steps) < len(old)):   # 가장 짧은 순서를 뼈대로
                r.routes[cid] = list(steps)
    r.on_step = on_step
    return r


# ── 넓게: 경계값 ──
def edge_charters(limits: list[tuple[int, int]], seed: int = 0) -> list[dict]:
    """설정 온도 한계의 바로 아래·같음·바로 위를 API 두 길과 예약으로(값마다 다른 장비, 한 창에 모음), 화면에서는 끝까지 누르고 한 번 더.
    한계값은 규칙 카드에서 읽은 것."""
    from tools.reach import edges
    rnd, temps = random.Random(43_000 + seed), sorted(edges(limits))
    ids = lambda: rnd.sample([x for x in range(1, 17) if x != 4], 15)  # noqa: E731
    read = S("api", method="GET", path="/api/devices", body=None, role=None)
    a, b, c = ids(), ids(), ids()
    plans = []
    for k in range(0, len(temps), 7):   # 한 창에 값 7개까지(명령은 값마다 두 대라 14대)
        part = list(enumerate(temps[k:k + 7]))
        plans += [("API로 장비마다", [S("api", method="PATCH", path=f"/api/devices/{a[i]}", body={"setTemp": t}, role=None) for i, t in part] + [read]),
                  ("API 명령으로 두 대씩", [S("api", method="POST", path="/api/commands", body={"deviceIds": b[2 * i:2 * i + 2], "set": {"setTemp": t}},
                                       role=None) for i, t in part] + [read]),
                  ("예약으로", [S("clock_set", day=1, time_="07:55")]
                   + [S("schedule_create", name=f"경계{t}", days=[1], time_="08:00", target="DEV", set_={"setTemp": t}, dev_ids=[c[i]]) for i, t in part]
                   + [S("clock_advance", minutes=10), read])]
    for lo, hi in limits:
        for name, n in (("temp_down", 24 - lo + 1), ("temp_up", hi - 24 + 1)):   # 처음 온도는 24°C
            plans.append((f"화면에서 {'아래' if name == 'temp_down' else '위'} 끝까지 누르고 한 번 더",
                          [S("select_card", dev_id=ids()[0])] + [S(name)] * n + [S("apply")]))
    return [{"charter_id": f"CH-E{i + 1:03d}", "goal": f"경계값: {g}", "cells": [], "steps": st} for i, (g, st) in enumerate(plans)]


# ── 넓게: 닿은 순서를 변형 ──
def _renumber(x, to: dict):
    """장비 번호만 한꺼번에 바꿈(동작 인자와 API 주소·본문)."""
    if isinstance(x, list):
        return [_renumber(v, to) for v in x]
    if not isinstance(x, dict):
        return x
    out = {}
    for k, v in x.items():
        if k == "dev_id" and v in to:
            v = to[v]
        elif k in ("dev_ids", "deviceIds") and isinstance(v, list):
            v = [to.get(i, i) if isinstance(i, int) else i for i in v]
        elif k == "path" and isinstance(v, str):
            v = re.sub(r"(/api/devices/)(\d+)", lambda m: m[1] + str(to.get(int(m[2]), int(m[2]))), v)
        elif k == "device" and isinstance(v, str) and (m := re.fullmatch(r"IDU-(\d\d)", v)):
            v = f"IDU-{to.get(int(m[1]) + 1, int(m[1]) + 1) - 1:02d}"
        else:
            v = _renumber(v, to)
        out[k] = v
    return out


def _mixers(d: int) -> list[tuple[str, list[dict]]]:
    """마지막 동작 바로 앞에 끼울 것: 그 장비를 다른 상태와 섞음."""
    return [("처리 중", [S("api", method="PATCH", path=f"/api/devices/{d}", body={"fanSpeed": "HIGH"}, role=None)]),
            ("잠김", [S("api", method="PATCH", path=f"/api/devices/{d}", body={"locked": True}, role=None), S("wait", ms=1800)]),
            ("재부팅 중", [S("reboot", dev_id=d)]), ("현장 조작", [S("local_temp", dev_id=d, delta=1)]),
            ("통신 끊김", [S("setup_gateway", online=False)]), ("새로고침", [S("refresh")])]


def vary(steps: list[dict], rnd: random.Random) -> tuple[str, list[dict]]:
    """닿은 순서의 뼈대는 두고 장비 번호를 섞고, 마지막 동작 앞에 다른 일을 하나 끼움 → (무엇을 바꿨나, 새 순서)."""
    ids = list(range(1, 17))
    new = _renumber(steps, dict(zip(ids, rnd.sample(ids, 16))))
    used = [i for i in re.findall(r'"dev_id": (\d+)|/api/devices/(\d+)', json.dumps(new)) for i in i if i]
    more = [i for m in re.findall(r'"(?:dev_ids|deviceIds)": \[([\d, ]+)\]', json.dumps(new)) for i in m.split(", ")]
    real = [i for i in used + more if 1 <= int(i) <= 16]   # 없는 장비(99번) 거절을 보는 길도 있음
    name, mix = rnd.choice(_mixers(int(rnd.choice(real or ["1"]))))
    return name, new[:-1] + mix + new[-1:]


def route_charters(seed: int = 0) -> list[dict]:
    """저장해 둔 길(rules/v2/닿는_길.json, tools/길_모으기.py)을 그대로 한 번, 바꿔서 두 번. hunter.run --routes로 켬(기본 꺼짐)."""
    if not ROUTES.exists():
        return []
    rnd, out = random.Random(45_000 + seed), []
    for r in json.loads(ROUTES.read_text(encoding="utf-8"))["길"]:
        for what, steps in [("그대로", r["동작들"]), *(vary(r["동작들"], rnd) for _ in range(2))]:
            out.append({"charter_id": f"CH-R{len(out) + 1:03d}", "goal": f"저장한 길({', '.join(r['카드'])}): {what}", "cells": [], "steps": steps})
    return out


def go_on(ex, reach, rnd: random.Random, stop: int) -> None:
    """얇게 닿은 상황까지 바꾼 순서로 간 뒤 같은 창에서 더 해 봄(D-184). 그때그때 닿은 횟수 + 이미 고른 횟수가 가장 적은 카드부터."""
    picked = Counter()
    while reach.routes and not ex.stopped:
        cid = min(reach.routes, key=lambda c: (picked[c], reach.fired[c], c))
        picked[cid] += 1
        what, steps = vary(reach.routes[cid], rnd)
        if ex.n_actions + len(steps) + 1 > stop:
            break
        ex.run_on({"charter_id": f"CH-X{sum(picked.values()):04d}", "goal": f"가서 더 해 보기({cid}): 장비 바꿈, {what} 끼움"}, steps, rnd,
                  min(GO_ON, stop - ex.n_actions - len(steps)))


def wide(ex, reach, seed: int, log, walks: bool = True) -> dict:
    """넓게(코드만). AI 없는 방식은 어차피 남은 예산을 모두 이어 누르기에 쓰므로 walks=False. → {항목: 누른 수}"""
    from tools.reach import temp_limits
    used, rnd = {}, random.Random(44_000 + seed)
    end = lambda k: min(ex.budget, ex.n_actions + int(SHARE[k] * ex.budget))  # noqa: E731

    def run(name, fn):
        n0 = ex.n_actions
        fn()
        used[name] = ex.n_actions - n0
    run("경계값", lambda: ex.run_charters(edge_charters(temp_limits(), seed)))
    run("가서 더 해 보기", lambda: go_on(ex, reach, rnd, end("가서 더 해 보기")))
    if walks:
        run("이어 누르기", lambda: ex.run_walks(rnd, until=end("이어 누르기")))
    log("  넓게(코드): " + " · ".join(f"{k} {v}번" for k, v in used.items()))
    return used


# ── 피드백 ──
def _step(s: dict) -> str:
    return s["name"] + (" " + json.dumps(s["args"], ensure_ascii=False) if s.get("args") else "")


def what_happened(trace: list[dict]) -> list[dict]:
    """계획이 실제로 어떻게 됐나. 계획대로 다 된 것은 한 줄로 줄임."""
    out = []
    for t in trace:
        if not t["버림"] and not t["못 누름"] and len(t["실행"]) == len(t["계획"]):
            out.append({"계획": t["차터"], "결과": f"계획한 {len(t['계획'])}동작을 모두 실행함"})
        else:
            out.append({"계획": t["차터"], "계획한 순서": [_step(s) for s in t["계획"]], "실제로 실행된 순서": [_step(s) for s in t["실행"]],
                        "못 한 동작과 까닭": t["버림"] + [f"{_step(x['동작'])}: {x['까닭']}" for x in t["못 누름"]]
                        + (["예산이 끝났거나 화면이 깨져 뒤 동작은 안 함"] if len(t["실행"]) + len(t["못 누름"]) < len(t["계획"]) else [])})
    return out


def _card_text() -> dict[str, str]:
    from hunter import engine, loop, oracle
    out = {}
    for line in (loop.rule_summary(oracle.load_rules()) + "\n" + loop.rule_summary(engine.rules_v2())).split("\n"):
        if m := re.match(r"- (\S+) ", line):
            out[m[1]] = line[2:]
    return out


def _words(exprs: list[str]) -> dict[str, str]:
    """식 조각에 나온 낱말의 뜻만."""
    from adapters.vccs_v2.observe import DESCRIBE
    names = set(re.findall(r"[가-힣A-Za-z_]+", " ".join(exprs)))
    return {k: v for k, v in DESCRIBE.items() if k in names}


def not_reached(reach, only: list[str] | None = None) -> list[dict]:
    """only가 없으면 설계관용: 카드 글은 설계관 입력의 규칙 요약에 이미 있어 번호만."""
    text, out = _card_text() if only is not None else {}, []
    for c in reach.cards:
        near = reach.nearest(c.id)
        if near is None or (only is not None and c.id not in only):
            continue
        out.append({"카드": text.get(c.id, c.id), "이미 맞춘 조건": near["참"], "아직 안 맞은 조건": near["거짓"] + near["못 셈"],
                    **({"또": "조건은 맞았지만 검사할 대상이 하나도 없었음: " + str(c.spec.get("대상"))} if near.get("대상 비었음") else {}),
                    "가장 가까웠던 동작": near["동작"]})
    return out


def feedback(reach, trace: list[dict]) -> dict:
    """탐색 설계관 입력에 더할 칸."""
    far = not_reached(reach)
    thin = [{"카드": c.id, "닿은 횟수": reach.fired[c.id], "닿은 길": sorted(reach.paths[c.id]), "섞인 상태": sorted(reach.mixes[c.id])}
            for c in reach.cards if 0 < reach.fired[c.id] < THIN]
    exprs = [x for f in far for x in f["이미 맞춘 조건"] + f["아직 안 맞은 조건"]]
    return {"지난 계획이 실제로 어떻게 됐나": what_happened(trace),
            "아직 한 번도 못 만든 상황(카드별 어디까지 왔나)": far,
            f"얇게 닿은 상황({THIN}번 미만, 다른 길·다른 상태로 더 해 볼 만함)": thin,
            "조건에 나온 낱말의 뜻(동작 뒤 값, '전.'이 붙으면 동작 전 값)": _words(exprs)}


# ── 목적지 ──
def goal_input(reach, ids: list[str], tried: dict[str, list[dict]], left: int) -> str:
    from hunter import loop
    goals = []
    for f, cid in zip(not_reached(reach, ids), [c.id for c in reach.cards if c.id in ids]):
        goals.append({"rule_id": cid, **f, **({"지난 시도": what_happened(tried[cid])} if tried.get(cid) else {})})
    exprs = [x for g in goals for x in g["이미 맞춘 조건"] + g["아직 안 맞은 조건"] + [g.get("또", "")]]
    body = {"남은 예산(동작 수)": left, "한 순서의 길이": f"{GOAL_STEPS}동작까지", "목적지": goals,
            "낱말의 뜻(동작 뒤 값, '전.'이 붙으면 동작 전 값)": _words(exprs)}
    return "## 동작 목록\n\n" + loop.action_doc(True) + "\n## 이번 목적지\n\n```json\n" + json.dumps(body, ensure_ascii=False, indent=1) + "\n```\n"


def goals(ex, reach, cap: int, log) -> tuple[list, dict]:
    """한 번도 못 간 카드 상황만 AI에게 순서를 받아 가 봄 → (호출 기록, 결과). cap = 이 단계가 쓸 수 있는 동작 수."""
    from hunter import claude_runner
    schema = json.loads(GOAL_SCHEMA.read_text(encoding="utf-8"))
    todo = [c.id for c in reach.cards if not reach.fired[c.id]]
    start, end, first = ex.n_actions, min(ex.budget, ex.n_actions + cap), list(todo)
    calls, tried, gave_up, failed = [], {}, {}, False
    for _ in range(GOAL_TRIES):
        todo = [c for c in todo if not reach.fired[c] and c not in gave_up]
        for i in range(0, len(todo), GOAL_BATCH):
            ids = [c for c in todo[i:i + GOAL_BATCH] if not reach.fired[c]]   # 앞 묶음에서 덤으로 닿은 카드는 뺌
            if not ids or ex.stopped or ex.n_actions >= end:
                continue
            out, clog = claude_runner.call("목적지 계획관", GOAL_PROMPT, goal_input(reach, ids, tried, end - ex.n_actions), schema, max_turns=2)
            calls += clog["calls"]
            if not isinstance(out, dict):
                failed = True
                break
            for p in out.get("plans") or []:
                cid, steps = (p.get("rule_id"), p.get("steps")) if isinstance(p, dict) else (None, None)
                if cid not in ids:
                    continue
                if p.get("impossible"):
                    gave_up[cid] = str(p["impossible"])[:200]
                    continue
                if not isinstance(steps, list) or not steps or ex.n_actions + len(steps[:GOAL_STEPS]) > end:
                    continue
                t0 = len(ex.trace)
                ex.run_charters([{"charter_id": f"CH-G-{cid}-{len(tried.get(cid, [])) + 1}", "goal": f"목적지: {cid}",
                                  "steps": [s for s in steps[:GOAL_STEPS] if isinstance(s, dict)]}])
                tried.setdefault(cid, []).extend(ex.trace[t0:])
        if failed:
            break
    got = [c for c in first if reach.fired[c]]
    res = {"목적지": len(first), "닿음": len(got), "못 만듦": sorted(set(first) - set(got)), "AI가 못 만든다고 한 것": gave_up,
           "누르기": ex.n_actions - start, "호출": len(calls), "failed": failed}
    log(f"  목적지 탐색(AI): 못 가 본 상황 {len(first)}개 중 {len(got)}개에 닿음 · 누르기 {res['누르기']}번 · 호출 {len(calls)}번")
    return calls, res
