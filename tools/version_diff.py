"""두 버전 비교(실무용, PLAN 14-1의 2번 '바뀐 동작만 보기'): 같은 씨앗으로 돌린 두 실행 기록에서 **같은 절차**를 단계별로 견주어,
새 버전에서 달라진 동작만 모읍니다. 변경 영향 분석·재검증 범위 정하기에 씁니다(AI 없음, 브라우저 없음).

- 같은 씨앗이면 공통 앞부분(조건 2개·3개 조합, 섞인 상태, 시험 축 조합, 비교 틀)의 절차가 같습니다. 무작위 걷기·AI 라운드처럼
  절차가 달라진 차터는 견주지 않습니다(차터 ID와 동작 목록이 모두 같은 것만).
- 단계마다 '무엇이 바뀌었나'(장비 값의 변화, 안내 문구, 선택·단위·권한·연결, 카드 글자의 변화)를 만들어 두 버전이 다르면 적습니다.
  실내 온도처럼 시간에 따라 저절로 바뀌는 값은 뺍니다.
- 같은 모양의 차이는 묶어서 '몇 번, 어떤 차터에서'로 보여 줍니다. 결함이라고 판정하지 않습니다(판정은 규칙·사람).

실행: python tools/version_diff.py runs/R024 runs/R028  → runs/R024_R028_비교.md (+ .json)
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import screen_map  # noqa: E402

FIELDS = ("status", "mode", "setTemp", "fanSpeed", "locked", "errorCode")


def load(run: Path) -> dict[str, list[dict]]:
    """차터 ID → 그 차터의 단계 기록(순서대로)."""
    out = defaultdict(list)
    with open(run / "steps.jsonl", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            out[str(r.get("charter_id"))].append(r)
    return out


def _r(x):
    return round(x, 2) if isinstance(x, float) else x


def effect(prev: dict | None, rec: dict) -> dict:
    """한 단계의 효과: 앞 상태 → 뒤 상태에서 바뀐 것."""
    if not rec.get("ok"):
        return {"실행": "못 함"}
    after = rec.get("state") or {}
    before = rec.get("before") or prev or {}
    ai, bi = after.get("internal") or {}, before.get("internal") or {}
    bdev = {d["id"]: d for d in bi.get("devices", [])}
    dev = {}
    for d in ai.get("devices", []):
        b = bdev.get(d["id"], {})
        ch = {f: [_r(b.get(f)), _r(d.get(f))] for f in FIELDS if b and b.get(f) != d.get(f)}
        if ch:
            dev[str(d["id"])] = ch
    acards, bcards = (after.get("screen") or {}).get("cards") or {}, (before.get("screen") or {}).get("cards") or {}
    cards = {str(k): v for k, v in acards.items() if bcards and bcards.get(k) != v}
    # v2 화면(12-23): 새 이력(시각은 뺌), API 응답, 카드·이력 창 밖 화면 요소(요약·현황표·예약·그룹 목록 등)의 바뀐 글
    n0 = {h.get("n") for h in (bi.get("v2") or {}).get("history_tail") or []}
    hist = [" · ".join(str(h.get(k)) for k in ("type", "device", "detail")) for h in (ai.get("v2") or {}).get("history_tail") or [] if h.get("n") not in n0]
    was, now = (screen_map.lines(x.get("screen") or {}) for x in (before, after))
    other = {f"화면의 {k}": v for k, v in now.items() if not k.startswith("카드") and k != "이력" and was and was.get(k) != v}
    api = rec.get("api") or {}
    return {**other, "새 이력": hist, "API 응답": [api.get("status"), api.get("response")] if api else None, "장비 값": dev, "안내": [t.get("text") for t in rec.get("toasts") or []],
            "선택": ai.get("selected"), "단위": ai.get("unit"), "권한": ai.get("role"), "연결": ai.get("gateway_online"),
            "카드 글자": cards}


def compare(a_run: Path, b_run: Path) -> dict:
    A, B = load(a_run), load(b_run)
    same_charters = [c for c in A if c in B and [s["action"] for s in A[c]] == [s["action"] for s in B[c]]]
    groups = defaultdict(list)
    steps = diff_steps = 0
    for c in same_charters:
        pa = pb = None
        for k, (ra, rb) in enumerate(zip(A[c], B[c])):
            ea, eb = effect(pa, ra), effect(pb, rb)
            pa, pb = ra.get("state") or pa, rb.get("state") or pb
            steps += 1
            parts = [p for p in {**ea, **eb} if ea.get(p) != eb.get(p)]
            if not parts:
                continue
            diff_steps += 1
            name = ra["action"]["name"]
            for p in parts:
                groups[(name, p)].append({"charter": c, "step": k + 1, "A": ea.get(p), "B": eb.get(p),
                                          "steps_so_far": [s["action"] for s in A[c][:k + 1]]})
    return {"A": a_run.name, "B": b_run.name, "charters_compared": len(same_charters),
            "charters_skipped": len(set(A) | set(B)) - len(same_charters), "steps_compared": steps, "steps_differ": diff_steps,
            "groups": [{"action": k[0], "part": k[1], "count": len(v), "examples": v[:3]} for k, v in
                       sorted(groups.items(), key=lambda kv: -len(kv[1]))]}


def _short(x) -> str:
    s = json.dumps(x, ensure_ascii=False)
    return s if len(s) <= 160 else s[:157] + "…"


def _steps_text(steps: list[dict]) -> str:
    return " → ".join(s["name"] + ("(" + ",".join(f"{v}" for v in (s.get("args") or {}).values()) + ")" if s.get("args") else "") for s in steps)


def render(r: dict, a_label: str, b_label: str) -> str:
    L = [f"# 두 버전 비교 — {r['A']}({a_label}) → {r['B']}({b_label})", "",
         "- 같은 씨앗으로 돌린 두 실행에서 **절차가 똑같은 차터**만 단계별로 견줬습니다. 판정이 아니라 '달라진 동작' 목록입니다.",
         f"- 견준 차터 {r['charters_compared']}개(절차가 달라 뺀 차터 {r['charters_skipped']}개), 견준 단계 {r['steps_compared']}개 중 "
         f"**달라진 단계 {r['steps_differ']}개**, 달라진 모양 {len(r['groups'])}가지", "",
         "| # | 동작 | 달라진 것 | 횟수 | 예(차터·몇 번째 단계) |", "|---|---|---|---|---|"]
    for n, g in enumerate(r["groups"], 1):
        ex = g["examples"][0]
        L.append(f"| {n} | {g['action']} | {g['part']} | {g['count']} | {ex['charter']} {ex['step']}번째 |")
    L += ["", "## 모양별 예", ""]
    for n, g in enumerate(r["groups"][:30], 1):
        ex = g["examples"][0]
        L += [f"### {n}. `{g['action']}` 뒤 {g['part']} ({g['count']}번)", "",
              f"- 절차: {_steps_text(ex['steps_so_far'])}",
              f"- {a_label}: {_short(ex['A'])}", f"- {b_label}: {_short(ex['B'])}", ""]
    return "\n".join(L) + "\n"


PIN_PARTS = ("새 이력", "장비 값", "안내", "선택", "단위", "권한", "연결")  # 카드 글자는 실내 온도 같은 숫자가 섞여 흔들릴 수 있어 뺌
PIN = '''"""새 버전 동작 고정 시험(자동 생성: tools/version_diff.py pin). 사람이 '의도된 변경'으로 확인한 동작을 다음 버전부터 지킵니다.

- 비교: {a} → {b}, 모양 {n}번 `{action}` 뒤 {part}
- 판: 환경 변수 VCCS_TARGET(없으면 결함 없는 새 판 v3)
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[{depth}]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from playwright.sync_api import sync_playwright  # noqa: E402

from hunter import engine  # noqa: E402
from version_diff import effect  # noqa: E402

STEPS = json.loads({steps!r})
WANT = json.loads({want!r})
PART = {part!r}


def test_pin_{slug}():
    target = Path(os.environ.get("VCCS_TARGET") or ROOT / "target" / "v3_base" / "virtual-controller.html")
    with sync_playwright() as p:
        b = p.chromium.launch()
        v = engine.open_vccs(b, target)
        try:
            prev = {{"internal": v.read_state()["internal"], "screen": v.read_state()["screen"]}}
            got = None
            for s in STEPS:
                rec = v.run(s)
                rec["before"] = prev
                got = effect(prev, rec)
                prev = rec.get("state") or prev
        finally:
            v.close()
            b.close()
    assert got.get(PART) == WANT, f"{{PART}}: 기대 {{WANT}} / 실제 {{got.get(PART)}}"
'''


def pin(diff_json: Path, numbers: list[int], out_dir: Path) -> list[Path]:
    """비교 결과(.json)에서 고른 모양 번호마다 동작 고정 시험 파일을 만듦(사람이 '의도된 변경'으로 확인한 것만)."""
    r = json.loads(diff_json.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for n in numbers:
        g = r["groups"][n - 1]
        if g["part"] not in PIN_PARTS:
            print(f"{n}번({g['part']})은 고정 시험으로 만들지 않음(흔들리는 숫자가 섞임)")
            continue
        ex = g["examples"][0]
        f = out_dir / f"test_pin_{r['B']}_{n:02d}.py"
        depth = len(f.resolve().relative_to(ROOT).parts) - 1
        f.write_text(PIN.format(a=r["A"], b=r["B"], n=n, action=g["action"], part=g["part"], depth=depth,
                                steps=json.dumps(ex["steps_so_far"], ensure_ascii=False), want=json.dumps(ex["B"], ensure_ascii=False),
                                slug=f"{r['B'].lower()}_{n:02d}"), encoding="utf-8")
        made.append(f)
        print(f"{n}번 `{g['action']}` 뒤 {g['part']} → {f.relative_to(ROOT)}")
    return made


def main(argv=None) -> int:
    args = argv or sys.argv[1:]
    if args and args[0] == "pin":  # python tools/version_diff.py pin runs/R024_R028_비교.json 2 5 6
        pin(ROOT / args[1], [int(x) for x in args[2:]], ROOT / "tools" / "pinned")
        return 0
    a, b = ROOT / args[0], ROOT / args[1]
    a_label = args[2] if len(args) > 2 else "앞 버전"
    b_label = args[3] if len(args) > 3 else "새 버전"
    r = compare(a, b)
    out = ROOT / "runs" / f"{a.name}_{b.name}_비교.md"
    out.write_text(render(r, a_label, b_label), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(r, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"견준 차터 {r['charters_compared']}개 · 단계 {r['steps_compared']}개 중 달라진 단계 {r['steps_differ']}개 · 모양 {len(r['groups'])}가지 → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
