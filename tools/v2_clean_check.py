"""결함 없는 v2 바탕에 판정(v1 카드 70 + v2 카드 145)을 대어 보기(2026-12-01, v2 계획 D-103 다음 단계).
결함 없는 판이므로 나오는 위반은 '검사 코드나 카드가 틀림'의 단서. 무작위 동작(씨앗 고정)으로 누르고 규칙별 위반 수와 예를 찍음.
실행: python tools/v2_clean_check.py [동작 수=400] [씨앗=1]"""
from __future__ import annotations

import collections
import random
import sys
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import oracle, oracle_v2  # noqa: E402
from hunter.vccs_v2 import VccsV2  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 400
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rnd = random.Random(SEED)
R1 = oracle.load_rules()
R2 = yaml.safe_load(open(ROOT / "rules/v2/rule_cards.yaml", encoding="utf-8"))
GNAMES = ["회의실", "사무실", "로비", " 회의실 ", "아주긴그룹이름열세자넘음", ""]


def pick(state) -> dict:
    v = state["internal"].get("v2") or {}
    groups = [g["name"] for g in v.get("groups", [])]
    schs = [s["no"] for s in v.get("schedules", [])]
    dev = lambda: rnd.randint(1, 16)
    keys = ["ALL", "NG"] + ["G:" + g for g in groups]
    setx = lambda: dict(rnd.sample([("status", rnd.choice(["OPERATION", "STOP"])), ("mode", rnd.choice(["COOL", "HEAT", "FAN", "DRY", "AUTO"])),
                                    ("setTemp", rnd.choice([16, 22, 27, 30, 35] if state["internal"]["unit"] == "C" else [61, 72, 80, 86, 95])),
                                    ("fanSpeed", rnd.choice(["LOW", "MED", "HIGH", "AUTO"])), ("locked", rnd.choice([True, False]))], rnd.randint(1, 3)))
    choices = [
        ("select_card", lambda: {"dev_id": dev()}), ("toggle_multi", dict), ("set_power", lambda: {"on": rnd.random() < .5}),
        ("set_mode", lambda: {"mode": rnd.choice(["COOL", "HEAT", "FAN", "DRY", "AUTO"])}), ("temp_up", dict), ("temp_down", dict),
        ("set_fan", lambda: {"fan": rnd.choice(["LOW", "MED", "HIGH", "AUTO"])}), ("set_lock", lambda: {"on": rnd.random() < .3}),
        ("apply", dict), ("apply", dict), ("apply_nowait", dict), ("switch_unit", lambda: {"unit": rnd.choice("CF")}), ("refresh", dict),
        ("setup_error", lambda: {"dev_id": dev(), "code": "CH05"}), ("setup_clear_error", lambda: {"dev_id": dev()}),
        ("setup_gateway", lambda: {"online": rnd.random() < .7}), ("setup_role", lambda: {"role": rnd.choice(["ADMIN", "ADMIN", "VIEWER"])}),
        ("group_create", lambda: {"name": rnd.choice(GNAMES), "dev_ids": rnd.sample(range(1, 17), rnd.randint(0, 3))}),
        ("group_delete", lambda: {"name": rnd.choice(groups or ["없음"])}), ("pick_state", lambda: {"key": rnd.choice(keys), "state": rnd.choice(["run", "stop", "off", "err"])}),
        ("quick_power", lambda: {"key": rnd.choice(keys), "on": rnd.random() < .5}), ("building_off", dict),
        ("state_filter", lambda: {"value": rnd.choice(["", "", "run", "stop", "err", "off", "locked", "busy", "noresp"])}),
        ("schedule_create", lambda: {"name": rnd.choice(["아침", "점심", "", "아주긴예약이름열세자넘음"]), "days": rnd.sample(range(7), rnd.randint(0, 2)) or [],
                                     "time_": f"{rnd.randint(7, 10):02d}:{rnd.choice([0, 5, 30]):02d}", "target": rnd.choice(["ALL", "DEV"] + ["G:" + g for g in groups]),
                                     "set_": setx(), "dev_ids": rnd.sample(range(1, 17), rnd.randint(0, 2))}),
        ("schedule_toggle", lambda: {"no": rnd.choice(schs or [99])}), ("schedule_delete", lambda: {"no": rnd.choice(schs or [99])}),
        ("api", lambda: rnd.choice([{"method": "PATCH", "path": f"/api/devices/{dev()}", "body": setx(), "role": rnd.choice(["ADMIN", "ADMIN", "VIEWER"])},
                                    {"method": "GET", "path": rnd.choice(["/api/devices", "/api/devices?unit=F", "/api/devices?unit=K", "/api/status", "/api/groups",
                                                                          "/api/schedules", "/api/devices?group=-"] + [f"/api/devices?group={g}" for g in groups]), "body": None, "role": None},
                                    {"method": "POST", "path": "/api/groups", "body": {"name": rnd.choice(GNAMES), "deviceIds": rnd.sample(range(1, 17), rnd.randint(0, 2))}, "role": rnd.choice(["ADMIN", "VIEWER"])},
                                    {"method": "DELETE", "path": "/api/groups/" + rnd.choice(groups or ["없음"]), "body": None, "role": rnd.choice(["ADMIN", "ADMIN", "VIEWER"])},
                                    {"method": "POST", "path": "/api/schedules", "body": {"name": rnd.choice(["예약", "", "아주긴예약이름열세자넘음"]), "days": [rnd.randint(0, 6)],
                                     "time": rnd.choice(["08:05", "25:00"]), "set": setx(), "target": "ALL"}, "role": rnd.choice(["ADMIN", "ADMIN", "VIEWER"])},
                                    {"method": "POST", "path": "/api/commands", "body": {"deviceIds": rnd.sample(range(1, 17), rnd.randint(1, 4)), "set": setx()}, "role": "ADMIN"},
                                    {"method": "POST", "path": "/api/commands", "body": {"target": rnd.choice(["ALL", "G:없음"]), "set": {"status": "STOP"}, "emergency": True}, "role": rnd.choice(["ADMIN", "VIEWER"])}])),
        ("hist_filter", lambda: {"type_": rnd.choice(["", "제어", "예약", "현장", "통신"]), "device": rnd.choice(["", "IDU-00", "IDU-03"])}),
        ("local_temp", lambda: {"dev_id": dev(), "delta": rnd.choice([-2, -1, 1, 2])}), ("local_power", lambda: {"dev_id": dev(), "on": rnd.random() < .5}),
        ("room_temp", lambda: {"dev_id": dev(), "delta": rnd.choice([-1, 1])}), ("reboot", lambda: {"dev_id": dev()}),
        ("set_fail", lambda: {"dev_id": dev(), "on": rnd.random() < .4}), ("clock_advance", lambda: {"minutes": rnd.choice([1, 5, 30, 120, 1500])}),
        ("clock_set", lambda: {"day": rnd.randint(0, 6), "time_": f"{rnd.randint(7, 10):02d}:{rnd.choice([0, 5, 30]):02d}"}), ("wait", lambda: {"ms": 2200}),
    ]
    n, f = rnd.choice(choices)
    return {"name": n, "args": f()}


viol, ex, errs, acts, fails = collections.Counter(), {}, collections.Counter(), collections.Counter(), collections.Counter()
with sync_playwright() as p:
    b = p.chromium.launch()
    v = VccsV2(b, ROOT / "target/v2_base/virtual-controller.html").open()
    ctx = oracle_v2.CtxV2()
    state = v.read_state()
    for i in range(N):
        act = pick(state)
        acts[act["name"]] += 1
        rec = v.run(act, f"E-C-{i:04d}")
        if not rec["ok"]:
            fails[act["name"]] += 1
        if rec.get("state"):
            state = rec["state"]
            vs, _, _ = oracle_v2.evaluate(R1, R2, rec, ctx)
            for x in vs:
                viol[x["rule_id"]] += 1
                ex.setdefault(x["rule_id"], []).append(f"#{i} {act['name']} {str(act['args'])[:70]} | {x['field']}: 기대 {str(x['expected'])[:70]} / 실제 {str(x['actual'])[:90]} | {x['detail'][:50]}")
        if rec.get("broken"):
            v.open(); state = v.read_state()
    for e in ctx.errors:
        errs[e[:90]] += 1
    v.close(); b.close()
print(f"동작 {N} · 실행 오류 {sum(fails.values())} {dict(fails.most_common(5))}")
print(f"위반 {sum(viol.values())}번 ({len(viol)}규칙)")
for r, c in viol.most_common():
    print(f"  {r} {c}번"); [print("     ", e) for e in ex[r][:2]]
print("검사 멈춤:", dict(errs.most_common(5)) or "없음")
