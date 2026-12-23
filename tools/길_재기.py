"""저장한 길(rules/v2/닿는_길.json)을 넣으면 같은 누른 수에서 나아지는지 잽니다: 옛 기록의 마지막 N동작을 빼고 길 N동작을 넣어 견줌.

기준은 docs/점검/v3_탐색비교_계획_20261222.md('AI가 간 길을 정해진 시험으로 옮기기')에 재기 전에 적은 셋입니다. AI는 쓰지 않습니다.
실행: python tools/길_재기.py <AI 없는 기록> …     (먼저 옛 판에서 길을 눌러 runs/ROUTES-v2에 남김, 브라우저 하나)
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import engine, probes  # noqa: E402
from hunter.replay_check import records  # noqa: E402
from tools.expr_compare import load_specs  # noqa: E402
from tools.reach import Reach  # noqa: E402

BOARD, RUN = ROOT / "target/v2_base/virtual-controller.html", ROOT / "runs/ROUTES-v2"


def done() -> bool:
    """지금 길 파일의 동작을 순서대로 끝까지 누른 기록이 있나(끊긴 기록이나 옛 길의 기록을 쓰지 않게)."""
    from hunter.patrol import route_charters
    f = RUN / "steps.jsonl"
    return f.exists() and [json.loads(l)["action"] for l in f.read_text(encoding="utf-8").splitlines()] == [s for c in route_charters(1) for s in c["steps"]]


def press() -> None:
    from playwright.sync_api import sync_playwright

    from hunter.patrol import route_charters
    RUN.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p, open(RUN / "steps.jsonl", "w", encoding="utf-8", newline="\n") as f:
        browser, n = p.chromium.launch(), 0
        for ch in route_charters(1):
            v = engine.open_vccs(browser, BOARD)
            for s in ch["steps"]:
                n += 1
                f.write(json.dumps({**v.run(s), "id": f"E-ROUTES-{n:05d}", "charter_id": ch["charter_id"]}, ensure_ascii=False) + "\n")
            v.close()
        browser.close()


def look(a) -> tuple[dict, set, int]:
    """기록의 앞 keep단계만 → (카드마다 닿은 수, 서로 다른 (상태 요약, 동작), 단계 수)."""
    run, drop = a
    rs = list(records(Path(run)))
    rs = rs[:len(rs) - drop]
    reach, kinds = Reach(load_specs()), set()
    for r in rs:
        if r.get("ok") and r.get("before") and r.get("state"):
            reach.see(ad.observe_step(r))
            kinds.add((probes.state_sig(r["before"]), r["action"]["name"]))
    return {c.id: reach.fired[c.id] for c in reach.cards}, kinds, len(rs)


def main(argv) -> int:
    if not argv:
        raise SystemExit("견줄 기록을 하나 이상 적으세요")
    if not done():
        press()
    made = json.loads((ROOT / "rules/v2/닿는_길.json").read_text(encoding="utf-8"))["어디서"]
    for r in argv:
        if r in sum(made.values(), []):
            print(f"주의: {r}은 길을 고를 때 쓴 기록이라 ①이 좋게 나올 수밖에 없음")
    ai = {c["id"] for c in yaml.safe_load((ROOT / "rules/v2/rule_cards.yaml").read_text(encoding="utf-8")) if "AI가" in f"{c.get('note')}{c.get('origin')}"}
    add, add_kinds, n = look((str(RUN), 0))
    print(f"길 {n}동작 · AI가 찾은 버그를 옮긴 카드 {len(ai)}장은 뺌")
    with ProcessPoolExecutor(2) as ex:
        got = list(ex.map(look, [(r, d) for r in argv for d in (0, n)]))
    ok = []
    for run, (old, k0, s0), (cut, k1, s1) in zip(argv, got[::2], got[1::2]):
        ids = [c for c in old if c not in ai]
        zero = sum(old[c] == 0 for c in ids), sum(cut[c] + add[c] == 0 for c in ids)
        thin = sum(old[c] < 10 for c in ids), sum(cut[c] + add[c] < 10 for c in ids)
        kinds = len(k0), len(k1 | add_kinds)
        ok.append((zero[1] < zero[0] / 2, thin[1] <= thin[0], kinds[1] >= 0.98 * kinds[0]))
        print(f"{run} {s0}동작 | 한 번도 못 간 카드 {zero[0]} → {zero[1]} | 10번 미만 {thin[0]} → {thin[1]} | 서로 다른 상황 {kinds[0]} → {kinds[1]} ({kinds[1] / kinds[0] - 1:+.1%})")
    print("조건 ①②③", [all(x[i] for x in ok) for i in range(3)], "→", "넣음" if all(map(all, ok)) else "넣지 않음")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
