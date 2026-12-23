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

from hunter import engine, issues, screen_map
from hunter.expr_report import shrink

ROOT = Path(__file__).resolve().parents[1]
MAX_SECONDS = 600   # 절차 줄이기에 쓰는 시간 상한. 넘으면 남은 의심은 줄이지 않은 채로 둠
PHOTO_SECONDS = 300 # 화면 사진에 더 쓰는 시간 상한. 넘으면 남은 의심은 사진 없이 둠
PHOTOS = "의심_그림"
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
    return " · ".join([st, issues.MODES.get(x["mode"], str(x["mode"])), f"{x['setTemp']}°C", issues.FANS.get(x["fanSpeed"], str(x["fanSpeed"])),
                       *(["잠김"] if x["locked"] else []), *([f"오류 {x['errorCode']}"] if x["errorCode"] else []), *x["flags"]])


def _diff(a: str, b: str) -> str:
    """바뀐 칸만: '정지 · 냉방' → '운전 · 냉방'이면 '정지 → 운전'."""
    x, y = a.split(" · "), b.split(" · ")
    n = 4 if min(len(x), len(y)) >= 4 else 1   # 장비는 앞 네 칸(전원·모드·온도·풍량)을 자리끼리 견줌('자동'은 모드에도 풍량에도 있음)
    return " · ".join([f"{p} → {q}" for p, q in zip(x[:n], y[:n]) if p != q]
                      + [f"‘{v}’ 생김" for v in y[n:] if v not in x[n:]] + [f"‘{v}’ 사라짐" for v in x[n:] if v not in y[n:]])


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
        out.append(f"화면 시계 {DAYS[clock['day']]}요일 {clock['minute'] // 60:02d}:{clock['minute'] % 60:02d} · 통신 {'연결됨' if now['gateway_online'] else '끊김'}"
                   f" · 권한 {'관리자' if now['role'] == 'ADMIN' else '보기 전용'}")
    special = [f"{k} {'·'.join(f'IDU-{n - 1:02d}' for n in ns)}" for k, ns in screen_map.pre_facts(now).items() if isinstance(ns, list) and ns]
    special += [f"예약 '{b['name']}' {w}" for b in v2.get("schedules") or [] for w, hit in
                (("꺼짐", not b["enabled"]), (f"오늘 아님({'·'.join(DAYS[d] for d in b['days'])})", b["enabled"] and clock and clock["day"] not in b["days"])) if hit]
    if special:
        out.append("이미 이런 상태였음: " + " · ".join(special[:8]) + (" …" if len(special) > 8 else ""))
    names = {x["name"] for r in window for x in (r["state"]["internal"].get("v2") or {}).get("schedules") or []}
    looks = [(f"예약 '{n}'", lambda i, n=n: _book(i, n), _book_text) for n in sorted(names) if re.search(rf"['‘\"]{re.escape(n)}['’\"]", text)]   # 이름이 '예약'처럼 흔한 말일 수 있어 따옴표 안만
    nos = {int(n) + 1 for n in re.findall(r"IDU-(\d\d)", text)} | {int(n) for n in re.findall(r"(?:장비|카드) ?(\d{1,2})(?!\d|대)", text)}
    looks += [(f"IDU-{n - 1:02d}(장비 {n}번)", lambda i, n=n: _dev(i, n), _dev_text) for n in sorted(nos) if 1 <= n <= 16]
    for label, get, show in looks:
        moved = [f"「{issues.describe(r['action'])}」에서 {_diff(show(get(r['before']['internal'])), show(get(r['state']['internal'])))}"
                 for r in window[:-1] if get(r["before"]["internal"]) != get(r["state"]["internal"])]
        out.append(f"{label} 마지막 동작 직전: {show(get(now))}" + (". 그 전에 바뀐 일: " + " / ".join(moved[-LAST:]) if moved else ". 그 전에는 바뀐 적 없음"))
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


# 그 글이 들어 있는 가장 안쪽 칸을 보라색(제품에 없는 색, 제품은 고른 카드가 빨강)으로 두르고 화면 가운데로 옮김. 못 찾으면 그냥 화면만 찍음
MARK = """q => { const n = s => (s || '').replace(/[\\s|]+/g, ' ').trim(); let hit = null;
  for (const e of document.body.querySelectorAll('*')) if (e.offsetParent !== null && n(e.innerText).includes(n(q))) hit = e;
  if (hit) { hit.style.setProperty('transition', 'none', 'important'); hit.style.setProperty('outline', '5px solid #7c3aed', 'important');
             hit.style.setProperty('outline-offset', '-3px', 'important'); hit.scrollIntoView({block: 'center'}); } return !!hit; }"""


def _photo(browser, target: Path, quote: str, steps: list[dict], out: Path) -> bool:
    """마지막 동작이 끝난 뒤의 화면을 찍음. 짚은 글에 테두리를 쳤으면 참. 못 누른 동작이 있으면 다른 상태라 찍지 않음(예외)."""
    v = engine.open_vccs(browser, target)
    try:
        for x in steps:
            if not v.run(x)["ok"]:
                raise RuntimeError("못 누른 동작이 있음")
        hit = bool(quote) and v.page.evaluate(MARK, quote)
        if quote and not hit and steps[-1]["name"] == "hist_filter":   # 이력은 팝업 안에 있어 다시 열고 찍음
            a = steps[-1]["args"]
            v._modal("v2-tab-history")
            v.page.select_option("#v2-hist-filter", a.get("type_", ""))
            v.page.select_option("#v2-hist-dev", a.get("device", ""))
            hit = v.page.evaluate(MARK, quote)
        out.parent.mkdir(exist_ok=True)
        v.page.screenshot(path=str(out), type="jpeg", quality=60)
        return hit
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
            row["다시 나옴"] = None   # 지금 새 창에서 또 나오나. 없음 = 시간이 모자랐거나 글로 확인할 수 없는 의심
            row["안내"] = screen_map.toasts(window[-1]) if window else []
            # 보고서가 'E-…-03471' 대신 그때 누른 동작을 보여 줄 수 있게
            row["단계"] = {i: issues.describe(recs[where[i]]["action"]) for i in set(re.findall(r"E-[\w-]+?-\d{5}", text)) if i in where}
            try:   # 한 건이 멈춰도 나머지는 정리하고, 멈춘 건은 보고서에 까닭이 보이게 함
                row["사실"] = facts(window, text) if window else []
                if s.get("symptom") == "wrong_text" and s.get("quote") and window:   # '안 바뀜'은 아무 동작이나 하나만 남아도 맞아 버려 줄이지 않음
                    was = screen_map.pre_facts(window[-1]["before"]["internal"])
                    ok = lambda x: time.time() - t0 < MAX_SECONDS and _again(browser, target, s["quote"], x, was)  # noqa: B023, E731
                    if time.time() - t0 < MAX_SECONDS:
                        row["다시 나옴"] = _again(browser, target, s["quote"], first, was)
                    if row["다시 나옴"]:
                        steps = shrink(ok, first)
                        cut = time.time() - t0 < MAX_SECONDS
                        if len(steps) == 1 < len(first):   # 아무 때나 화면에 있는 글이면 하나만 남음 → 절차로 못 씀
                            steps, cut = first, False
            except Exception as e:  # noqa: BLE001
                row["사실"].append(f"정리 실패: {type(e).__name__}: {str(e)[:120]}")
            rows.append({**row, "동작들": steps, "줄임": cut})
        quotes, t1 = {s["id"]: s.get("quote") or "" for s in suspects}, time.time()   # 사진은 줄이기 시간을 먹지 않게 따로 한 바퀴
        for r in rows:
            if r["동작들"] and time.time() - t1 < PHOTO_SECONDS:
                name = f"{PHOTOS}/{r['id']}.jpg"
                try:
                    r["표시함"] = _photo(browser, target, quotes[r["id"]], r["동작들"], Path(run_dir) / name)
                    r["그림"] = name
                except Exception as e:  # noqa: BLE001
                    log(f"  {r['id']} 화면 사진을 못 찍음: {type(e).__name__}: {str(e)[:80]}")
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
