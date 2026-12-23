"""AI를 켠 탐색이 심은 결함을 어디서 놓쳤는지 셉니다(2026-12-24). AI를 부르지 않고, 결함 내용은 찍지 않고 수만 냅니다.

탐색 때 누른 것을 그대로 '결함 하나짜리 판'과 '결함 없는 판'에서 2번씩 다시 누르고, 2번 모두 같게 나온 차이만 결함의 흔적으로 봅니다.
실행: P3_CLEAN=v3_base python tools/놓친까닭.py one <봉인> <묶음> <결함 차례> <탐색 기록 폴더> <낼 json>
      P3_CLEAN=v3_base python tools/놓친까닭.py sum <탐색 기록 폴더> <낸 json들이 든 폴더>
"""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import resume, screen_map  # noqa: E402
from hunter.replay_check import records  # noqa: E402

v3 = importlib.import_module("tools.v3_결함판")
WHY = ("1 드러나는 상황을 못 만듦", "1 상황은 만들었지만 화면에는 안 보임(속만 다름)", "2 화면에 보였지만 AI 자료에는 그 차이가 안 적힘",
       "2 AI 자료에 적힐 차이였지만 예시로 안 뽑힘", "3 AI가 예시로 봤지만 의심 안 함", "4 의심했지만 결함으로 확인 안 됨")


def plan_of(run: Path) -> list[dict]:
    out, cur = [], object()
    for r in resume._lines(run / "steps.jsonl"):
        if r.get("charter_id") != cur or "before" in r:
            cur = r.get("charter_id")
            out.append({"charter_id": f"T-{len(out):05d}", "steps": []})
        out[-1]["steps"].append(r["action"])
    return out


def views(run: Path) -> list[tuple]:
    """단계마다 (AI 자료에 적히는 글, 화면 전체 글, 속까지 전부). 처리 시간 숫자는 흔들려서 뺌."""
    out = []
    for r in records(run):
        if not r.get("ok") or not r.get("before") or not r.get("state"):
            out.append((None, None, None))
            continue
        ai = "\n".join(screen_map.step_diff(r)[1][:screen_map.EX_LINES])
        out.append(tuple(re.sub(r'"durationMs": ?\d+', '"durationMs": N', x) for x in (ai, screen_map.text_after(r), v3._canon(r))))
    return out


def shown(run: Path) -> tuple[set, int]:
    """(AI가 예시로 본 단계 번호, 묶음 수). 탐색 때와 같은 차례로 지도를 다시 만듦(hunter/free_hunt.py review)."""
    led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    recs = list(records(run))
    n = led["counts"]["actions"] - (led["counts"].get("common_rule_actions") or 0)
    at, stops = n, [len(recs)]
    for r in reversed(led["rounds"]):
        at -= r["actions"]
        if r["source"] == "규칙 밖 탐색관":
            stops.append(at)
    keys, ids = set(), set()
    for stop in sorted(stops):
        groups, ks = screen_map.build(recs[:stop], keys, max_chars=10**9, ordered=True)
        keys |= set(ks)
        ids |= {g["예시"][0]["id"] for g in groups}
    return {i for i, r in enumerate(recs) if r["id"] in ids}, len(keys)


def classify(c1, c2, d1, d2, orig, seen: set, suspected: set) -> tuple[str, list[int]]:
    """단계별 글(결함 없는 판 2번, 결함 판 2번, 탐색 때 기록) → (까닭, [속·화면·AI 자료에서 다른 단계 수, 그중 AI가 본 수])."""
    if len({len(x) for x in (c1, c2, d1, d2, orig)}) != 1:
        return "가를 수 없음(누른 수가 다름)", []
    diff = [[i for i in range(len(c1)) if c1[i][k] == c2[i][k] != d1[i][k] == d2[i][k]] for k in range(3)]
    ai, scr, all_ = diff
    looked = [i for i in ai if i in seen and orig[i][0] != c1[i][0]]
    num = [len(all_), len(scr), len(ai), len(looked)]
    if looked:
        return WHY[5 if suspected & set(looked) else 4], num
    return WHY[3 if ai else 2 if scr else 1 if all_ else 0], num


def one(sealed: Path, board: str, k: int, run: Path, out: Path) -> int:
    a = [x for x in v3.answers(sealed) if x["묶음"] == board][k]
    bad = sealed / "하나씩" / a["결함"] / "virtual-controller.html"
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        (tmp / "plan.json").write_text(json.dumps(plan_of(run), ensure_ascii=False), encoding="utf-8")
        def press(x):
            return subprocess.run([sys.executable, str(ROOT / "tools/run_charters.py"), str(x[1]), str(tmp / "plan.json"), str(tmp / x[0])],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        with ThreadPoolExecutor(int(os.environ.get("P3_WORKERS", "1"))) as pool:
            if any(list(pool.map(press, (("c1", v3.CLEAN), ("c2", v3.CLEAN), ("d1", bad), ("d2", bad))))):
                raise SystemExit("다시 누르기가 실패함")
        v = [views(tmp / n) for n in ("c1", "c2", "d1", "d2")]
    seen, n_groups = shown(run)
    led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    ids = {r["id"]: i for i, r in enumerate(records(run))}
    sus = {ids[e] for s in (led.get("outside") or {}).get("suspects") or [] for e in s.get("evidence_ids") or [] if e in ids}
    why, num = classify(*v, views(run), seen, sus)
    noise = sum(x != y for x, y in zip(v[0], v[1]))
    out.write_text(json.dumps({"결함": a["결함"], "묶음": a["카드"], "까닭": why, "수": num, "지도 묶음": n_groups, "흔들린 단계": noise}, ensure_ascii=False), encoding="utf-8")
    return 0


def total(run: Path, folder: Path) -> int:
    from evaluation.match import passes
    fit = json.loads(next(folder.rglob("맞춤.json")).read_text(encoding="utf-8"))
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.rglob("why-*.json"))]
    led = json.loads((run / "ledger.json").read_text(encoding="utf-8"))
    logged = (led.get("outside") or {}).get("free", {}).get("map_groups")
    print(f"결함 {len(rows)}개 · AI 지도 묶음: 다시 만든 것 {sorted({r['지도 묶음'] for r in rows})}, 실행 기록 {logged} · 흔들린 단계 {[r['흔들린 단계'] for r in rows]}")
    for title, want in (("찾은 결함", True), ("놓친 결함", False)):
        part = [r for r in rows if bool(fit["AI"].get(r["결함"])) == want]
        print(f"[{title}] {len(part)}개")
        for (kind, why), n in sorted(Counter((r["묶음"], r["까닭"]) for r in part).items()):
            print(f"  {kind[-1]} · {why}: {n}개 · 다른 단계 수[속, 화면, AI 자료, AI가 본 것] {[r['수'] for r in part if (r['묶음'], r['까닭']) == (kind, why)]}")
    sus = [s for s in (led.get("outside") or {}).get("suspects") or [] if (s.get("repro") or {}).get("reproduced", 0) >= 2 and s["repro"].get("script")]
    hit = {i for w in ("AI", "AI(느슨)") for v in fit[w].values() for i in v}
    res = Counter("심은 결함에 맞음" if s["id"] in hit else {False: "결함 없는 화면에서도 똑같이 나옴", True: "결함 없는 화면에서는 안 나옴(짝 없음)", None: "확인 못 함"}[
        passes(run / "candidates" / Path(s["repro"]["script"]).parent.name / "repro.py", v3.CLEAN)] for s in sus)
    print(f"[AI 의심] {len(sus)}건: {dict(res)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    raise SystemExit(one(Path(a[1]), a[2], int(a[3]), Path(a[4]), Path(a[5])) if a[0] == "one" else total(Path(a[1]), Path(a[2])))
