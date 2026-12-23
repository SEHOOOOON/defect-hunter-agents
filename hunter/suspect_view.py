"""사람이 볼 AI 의심을 읽기 쉽게: 의심마다 꼭 필요한 동작만 남기고, 거기 나온 장비·예약에 앞서 무슨 일이 있었는지 기록에서 찾아 붙입니다.

AI를 쓰지 않고, 의심을 지우지 않습니다. 기준과 시험 결과는 docs/점검/v3_의심_줄이기_20261223.md.
실행: python -m hunter.suspect_view runs/<번호>     (hunter.run이 끝에 스스로 부름. 결과 runs/<번호>/의심.json)
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from hunter import engine, screen_map
from hunter.expr_report import shrink

ROOT = Path(__file__).resolve().parents[1]
MAX_SECONDS = 600   # 절차 줄이기에 쓰는 시간 상한. 넘으면 남은 의심은 줄이지 않은 채로 둠
DAYS = "일월화수목금토"
LAST = 2            # 장비·예약마다 마지막으로 바뀐 단계를 몇 개까지 보일지


def _dev(i: dict, no: int) -> dict:
    """장비 하나의 상태(바뀌었는지 견줄 때 쓰는 것만)."""
    v = i.get("v2") or {}
    d = next((x for x in i["devices"] if x["id"] == no), {})
    flags = [n for n, k in (("재부팅 중", "rebooting"), ("처리 중", "processing"), ("응답 없음", "no_response")) if no in (v.get(k) or [])]
    return {**{k: d.get(k) for k in ("status", "mode", "setTemp", "fanSpeed", "locked", "errorCode")}, "flags": flags}


def _dev_text(x: dict) -> str:
    st = {"OPERATION": "운전", "STOP": "정지", "OFFLINE": "통신 끊김"}.get(x["status"], str(x["status"]))
    return " · ".join([st, str(x["mode"]), f"{x['setTemp']}°C", str(x["fanSpeed"]), *(["잠김"] if x["locked"] else []),
                       *([f"오류 {x['errorCode']}"] if x["errorCode"] else []), *x["flags"]])


def _book(i: dict, name: str) -> dict | None:
    return next((x for x in (i.get("v2") or {}).get("schedules") or [] if x["name"] == name), None)


def _book_text(x: dict | None) -> str:
    if x is None:
        return "없음"
    return f"{'켜짐' if x['enabled'] else '꺼짐'}, {'·'.join(DAYS[d] for d in x['days'])} {x['minute'] // 60:02d}:{x['minute'] % 60:02d}"


def facts(window: list[dict], text: str) -> list[str]:
    """사실 줄들. 맞다 틀리다는 말하지 않음. window = 같은 창에서 처음부터 의심한 단계까지의 기록."""
    now = window[-1]["before"]["internal"]
    v2, out = now.get("v2") or {}, []
    clock = v2.get("clock") or {}
    if clock:
        out.append(f"그때 시계 {DAYS[clock['day']]} {clock['minute'] // 60:02d}:{clock['minute'] % 60:02d} · 통신 {'됨' if now['gateway_online'] else '끊김'} · 권한 {now['role']}")
    special = [f"{k} {'·'.join(f'IDU-{n - 1:02d}' for n in ns)}" for k, ns in screen_map.pre_facts(now).items() if isinstance(ns, list) and ns]
    special += [f"예약 '{b['name']}' {w}" for b in v2.get("schedules") or [] for w, hit in
                (("꺼짐", not b["enabled"]), (f"오늘 아님({'·'.join(DAYS[d] for d in b['days'])})", b["enabled"] and clock and clock["day"] not in b["days"])) if hit]
    if special:
        out.append("그때 특별했던 것: " + " · ".join(special[:8]) + (" …" if len(special) > 8 else ""))
    names = {x["name"] for r in window for x in (r["state"]["internal"].get("v2") or {}).get("schedules") or []}
    looks = [(f"예약 '{n}'", lambda i, n=n: _book(i, n), _book_text) for n in sorted(names) if re.search(rf"['‘\"]{re.escape(n)}['’\"]", text)]   # 이름이 '예약'처럼 흔한 말일 수 있어 따옴표 안만
    nos = {int(n) + 1 for n in re.findall(r"IDU-(\d\d)", text)} | {int(n) for n in re.findall(r"(?:장비|카드) ?(\d{1,2})(?!\d|대)", text)}
    looks += [(f"IDU-{n - 1:02d}(장비 {n}번)", lambda i, n=n: _dev(i, n), _dev_text) for n in sorted(nos) if 1 <= n <= 16]
    for label, get, show in looks:
        moved = [f"{r['id'][-5:]} {r['action']['name']}: {show(get(r['before']['internal']))} → {show(get(r['state']['internal']))}"
                 for r in window[:-1] if get(r["before"]["internal"]) != get(r["state"]["internal"])]
        out.append(f"{label} 의심한 동작 바로 앞: {show(get(now))}" + (" | 앞서 바뀐 때: " + " / ".join(moved[-LAST:]) if moved else " | 이 창에서 바뀐 적 없음"))
    return out


def _again(browser, target: Path, quote: str, steps: list[dict], was: dict) -> bool:
    """새 창에서 다시 눌러 그 글이 또 보이고, 마지막 동작 앞의 통신·권한·잠김·오류 같은 상황(was)도 처음과 같나.
    상황을 안 보면 '통신을 끊었는데 카드가 정지'에서 통신 끊기까지 지워 버림(12-23 검토)."""
    v = engine.open_vccs(browser, target)
    try:
        rec = None
        for x in steps:
            rec = v.run(x)
            if not rec["ok"]:
                return False
        return bool(rec) and quote in screen_map.text_after(rec) and screen_map.pre_facts(rec["before"]["internal"]) == was
    finally:
        v.close()


def write(run_dir: Path, target: Path, suspects: list[dict], log=print) -> list[dict]:
    from playwright.sync_api import sync_playwright

    from hunter.replay_check import records
    recs, where = list(records(run_dir)), {}
    for n, r in enumerate(recs):
        where[r["id"]] = n
    rows, t0 = [], time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for s in sorted(suspects, key=lambda x: len(x.get("seq_a") or [])):   # 짧은 것부터: 시간 상한 안에 더 많이 줄임
            n = where.get((s.get("evidence_ids") or [None])[0])
            text = " ".join(str(s.get(k) or "") for k in ("quote", "element", "expectation", "reason", "question_key"))
            window = [] if n is None else [r for r in recs[:n + 1] if r["charter_id"] == recs[n]["charter_id"] and r.get("before") and r.get("state")]
            first = s.get("seq_a") or []
            steps, cut, row = first, False, {"id": s["id"], "사실": [], "처음 동작 수": len(first)}
            if s.get("seq_b"):   # 두 절차의 결과가 다르다는 의심은 둘 다 보여 줌
                row["견줄 동작들"] = s["seq_b"]
            try:   # 한 건이 멈춰도 나머지는 정리하고, 멈춘 건은 보고서에 까닭이 보이게 함
                row["사실"] = facts(window, text) if window else []
                if s.get("symptom") == "wrong_text" and s.get("quote") and window:   # '안 바뀜'은 아무 동작이나 하나만 남아도 맞아 버려 줄이지 않음
                    was = screen_map.pre_facts(window[-1]["before"]["internal"])
                    ok = lambda x: time.time() - t0 < MAX_SECONDS and _again(browser, target, s["quote"], x, was)  # noqa: B023, E731
                    if ok(first):
                        steps = shrink(ok, first)
                        cut = time.time() - t0 < MAX_SECONDS
                        if len(steps) == 1 < len(first):   # 아무 때나 화면에 있는 글이면 하나만 남음 → 절차로 못 씀
                            steps, cut = first, False
            except Exception as e:  # noqa: BLE001
                row["사실"].append(f"정리 실패: {type(e).__name__}: {str(e)[:120]}")
            rows.append({**row, "동작들": steps, "줄임": cut})
        browser.close()
    (Path(run_dir) / "의심.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log(f"  AI 의심 {len(rows)}건 정리(AI 없음): 꼭 필요한 동작만 남긴 것 {sum(r['줄임'] for r in rows)}건")
    return rows


if __name__ == "__main__":
    run = Path(sys.argv[1])
    led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    write(run, ROOT / led["target"]["path"], (led.get("outside") or {}).get("suspects") or [])
    from hunter import report_run
    print(report_run.write(run))
