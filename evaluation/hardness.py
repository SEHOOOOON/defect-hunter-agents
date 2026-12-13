"""'어려운 결함' 검사(D-51, 평가 틀 전용): 지금 방식(조건 2개 조합 체계적 탐색)으로 보이는 결함인지 봅니다.

정의(결과를 보기 전에 고정): 그 결함만 넣은 판에 체계적 차터(조건 2개 조합, 2바퀴)를 하나씩 새 창에서 돌려,
끝 상태(내부·화면·안내)가 고친 판과 **하나도 다르지 않으면** '어려움'. 하나라도 다르면 '쉬움(지금 방식으로 보임)'.

- 고친 판 결과는 한 번 계산해 저장해 둡니다(고친 판 해시·씨앗·바퀴 수가 같을 때만 다시 씀).
- 봉인 결함에 쓸 때는 결함 내용을 찍지 않고 결과(어려움/쉬움, 다른 차터 수)만 돌려줍니다.

실행: python -m evaluation.hardness evaluation/dev_bank/DV-07 ...   (폴더의 virtual-controller.html을 검사)
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.bank import CLEAN  # noqa: E402
from evaluation.seal import snapshot  # noqa: E402
from hunter import charters as charter_lib  # noqa: E402
from hunter import charters_v2, engine  # noqa: E402
from hunter.explore import validate_charter  # noqa: E402

# v2(2026-12-02, D-106): '쉬움' 기준 = v1 조건 2개 조합 1바퀴 + v2 기능 × 조건 1바퀴(공통 앞부분의 첫 두 묶음). v2는 동작이 약 5배 느려 v1 부분을 1바퀴로
V2 = engine.is_v2(str(CLEAN))
SEED, ROUNDS = 0, (1 if V2 else 2)
CACHE = ROOT / "evaluation" / "hardness_clean_cache.json"


def charters() -> list[dict]:
    out = []
    # v2 기능×조건을 앞에(2026-12-13 D-150): 어려운 결함은 모두 v2 기능에 내므로 차이가 대개 여기서 먼저 남 → 첫 차이에서 더 일찍 멈춤.
    # '하나라도 다르면 쉬움'은 순서와 상관없어 판정은 같음. 고친 판 저장값은 차터 ID로 찾으므로 그대로 씀
    for ch in (charters_v2.systematic(SEED) if V2 else []) + charter_lib.systematic(SEED, rounds=ROUNDS):
        steps, dropped = validate_charter(ch)
        if steps and not dropped:
            out.append({"charter_id": ch["charter_id"], "steps": steps})
    return out


def clean_snapshots(browser, chs: list[dict]) -> dict:
    # snap: 정상판과 견주는 내용의 판(2026-12-03 v2 단계 기록·명령 시간을 더함 → 옛 저장값은 다시 계산)
    key = {"clean_sha256": hashlib.sha256(CLEAN.read_bytes()).hexdigest().upper(), "seed": SEED, "rounds": ROUNDS, "n": len(chs), "snap": 2}
    if CACHE.exists():
        c = json.loads(CACHE.read_text(encoding="utf-8"))
        if c.get("key") == key:
            return c["snaps"]
    snaps = {ch["charter_id"]: snapshot(browser, CLEAN, ch["steps"]) for ch in chs}
    CACHE.write_text(json.dumps({"key": key, "snaps": snaps}, ensure_ascii=False) + "\n", encoding="utf-8")
    return snaps


def check(board: Path, browser=None) -> dict:
    """{'hard': bool, 'differing_charters': n, 'charters': N}. 다른 차터 ID는 개발용에서만 씀(봉인에는 수만).
    첫 차이에서 멈춤(2026-12-13 D-150): 하나라도 다르면 '쉬움'으로 정해지므로 나머지는 결과를 바꾸지 않음. 그래서 n은 0 또는 1.
    예전엔 288개를 끝까지 돌려 결함 10개 판정에 2시간 35분(대부분 반려될 결함)이 걸렸음. 통과할 결함은 그대로 전부 돌림."""
    own = browser is None
    p = sync_playwright().start() if own else None
    browser = browser or p.chromium.launch()
    try:
        chs = charters()
        base = clean_snapshots(browser, chs)
        diff = next(([ch["charter_id"]] for ch in chs if snapshot(browser, board, ch["steps"]) != base[ch["charter_id"]]), [])
    finally:
        if own:
            browser.close()
            p.stop()
    return {"hard": not diff, "differing_charters": len(diff), "charters": len(chs), "first_differing": diff[:5]}


def main(argv=None) -> int:
    folders = [Path(x) for x in (argv or sys.argv[1:])]
    with sync_playwright() as p:
        b = p.chromium.launch()
        for f in folders:
            r = check(f / "virtual-controller.html", b)
            print(f"{f.name}: {'어려움(지금 방식으로 안 보임)' if r['hard'] else '쉬움(지금 방식으로 보임)'} · 차터 {r['charters']}개 중 "
                  f"처음 다른 것 {r['first_differing'] or '없음'}(첫 차이에서 멈춤, D-150)")
        b.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
