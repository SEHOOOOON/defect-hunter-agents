"""v3 2단계 다시 재기: 새 결함 판을 GitHub에서 돌리고 채점합니다(D-179, 계획 문서 순서 5·7, 12-20 '바꿈' 절).

정답(어느 결함이 어느 카드인지)은 봉인 저장소에만 있고, 이 코드는 GitHub 채점 단계에서만 그것을 읽습니다.
엔진 세션은 `카드별.json`(카드 번호·식 종류·판정)만 받습니다. `결함별.json`은 결함 심기 세션만 봅니다.

  python tools/v3_결함판.py lock write|check          식·도구 지문(줄 끝을 LF로 맞춰 셈) 쓰기/대조
  python tools/v3_결함판.py matrix <봉인>              GitHub 실행 목록(조각 번호·묶음 판)
  python tools/v3_결함판.py charters <봉인> <k> <n>    k번째 조각의 결함마다 동작 목록을 결함 판·결함 없는 판에 돌림
  python tools/v3_결함판.py grade <봉인> <출력 폴더>   runs/ 기록으로 채점

판정(결과를 보기 전에 고정, 계획 순서 5):
  식이 잡나  기록이 결함 없는 판과 하나도 다르지 않음 → 판정 불가(증상 없음)
            결함 없는 판에서도 목표 카드 위반 → 판정 불가(결함 없는 판에서도 위반)
            결함 판에서 목표 카드 위반 → 잡음 / 아니면 못 잡음(다른 카드로만 잡았으면 따로 적음)
  탐색에서   묶음 판 AI 없는 탐색에서 목표 카드 위반이 있고, 같은 씨앗 결함 없는 판 탐색에는 없음 → 잡음
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CLEAN = ROOT / "target/v2_base/virtual-controller.html"
LOCK = ROOT / "evaluation/v3_2단계_다시재기_지문.json"
LOCKED = ["rules/v2/식.yaml", "rules/v2/식_고침.yaml", "rules/v2/식_초안.yaml", "hunter/rule_expr.py",
          "adapters/vccs_v2/observe.py", "tools/expr_compare.py", "tools/run_charters.py", "tools/v3_결함판.py",
          "hunter/explore.py", "hunter/charters_v2.py", "target/v2_base/virtual-controller.html"]


def answers(sealed: Path) -> list[dict]:
    """정답.json → [{결함, 카드, 묶음}] ('이번 몫'만). 칸 이름은 결함 심기 세션이 알려 준 대로(12-20)."""
    rows = json.loads((sealed / "정답.json").read_text(encoding="utf-8"))["결함"]
    return [{"결함": r["결함 번호"], "카드": r["목표 카드"], "묶음": r.get("묶음 판 번호")}
            for r in rows if r.get("몫") == "이번"]


def _hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def lock(mode: str) -> int:
    now = {f: _hash(ROOT / f) for f in LOCKED}
    if mode == "write":
        LOCK.write_text(json.dumps(now, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return 0
    want = json.loads(LOCK.read_text(encoding="utf-8"))
    bad = [f for f in LOCKED if want.get(f) != now[f]]
    print("지문 같음" if not bad else f"지문 다름: {bad}")
    return 1 if bad else 0


def matrix(sealed: Path, shards: int = 7) -> int:
    groups = sorted({a["묶음"] for a in answers(sealed) if a["묶음"]})
    print("shards=" + json.dumps(list(range(shards))))
    print("boards=" + json.dumps(["clean"] + groups, ensure_ascii=False))
    return 0


def charters(sealed: Path, k: int, n: int) -> int:
    mine = answers(sealed)[k::n]
    for a in mine:
        d, plan = a["결함"], sealed / "동작목록" / f"{a['결함']}.json"
        for tag, board in (("결함", sealed / "하나씩" / d / "virtual-controller.html"), ("깨끗", CLEAN)):
            subprocess.run([sys.executable, str(ROOT / "tools/run_charters.py"), str(board), str(plan),
                            str(ROOT / "runs" / f"T-{tag}-{d}")], check=False)
    print(f"조각 {k}: 결함 {len(mine)}개")
    return 0


def _canon(r: dict) -> str:
    """증상 비교용 한 단계: 안내 문구의 시각(t)과 시간 칸은 뺌(결함 없는 판 두 실행이 2,981단계 모두 같아짐, 12-20 확인)."""
    st = {k: v for k, v in (r.get("state") or {}).items() if k != "timing"}
    ts = [{k: v for k, v in t.items() if k != "t"} if isinstance(t, dict) else t for t in (r.get("toasts") or [])]
    return json.dumps({"a": r.get("action"), "ok": r.get("ok"), "e": r.get("error"), "t": ts,
                       "p": r.get("page_errors"), "s": st}, sort_keys=True, ensure_ascii=False)


def scan(run_dir: Path, cards) -> tuple[Counter, list[str]]:
    """기록 하나 → (카드별 새 검사기 위반 단계 수, 단계별 비교 문자열). 기록이 없으면 빈 것."""
    from adapters.vccs_v2 import observe as ad
    from hunter import rule_expr
    from hunter.replay_check import records
    from tools.expr_compare import MODES
    hits, obs = Counter(), []
    if not (run_dir / "steps.jsonl").exists():
        return hits, obs
    for r in records(run_dir):
        obs.append(_canon(r))
        if r.get("ok") and r.get("before") and r.get("state"):
            hits.update({v[0] for v in rule_expr.evaluate(cards, ad.observe_step(r), ad.VIEWS, MODES["내부"])[0]})
    return hits, obs


def judge_charter(card: str, has_expr: bool, d: tuple, c: tuple) -> str:
    (dh, do), (ch, co) = d, c
    if not do or not co:
        return "판정 불가(기록 없음)"
    if do == co:
        return "판정 불가(증상 없음)"
    if ch[card]:
        return "판정 불가(결함 없는 판에서도 위반)"
    if not has_expr:
        return "못 잡음(식 없음)"
    if dh[card]:
        return "잡음"
    return "못 잡음(다른 카드로만 잡음)" if set(dh) - set(ch) else "못 잡음"


def judge_explore(card: str, g: Counter | None, c: Counter | None) -> str:
    if g is None or c is None:
        return "판정 불가(기록 없음)"
    if c[card]:
        return "판정 불가(결함 없는 판에서도 위반)"
    return "잡음" if g[card] else "탐색에서 안 나옴"


def grade(sealed: Path, out: Path) -> int:
    import yaml
    from hunter import rule_expr
    from tools.expr_compare import load_specs
    specs = load_specs()
    cards = rule_expr.load(specs)[0]
    hand = set(yaml.safe_load((ROOT / "rules/v2/식.yaml").read_text(encoding="utf-8"))) - {"공통"}
    fixed = set(yaml.safe_load((ROOT / "rules/v2/식_고침.yaml").read_text(encoding="utf-8")) or {})
    kind = lambda c: "손" if c in hand else "사람이 고친 초안" if c in fixed else "AI 초안"
    runs = ROOT / "runs"
    explore = {p.name[len("T-explore-"):]: scan(p, cards)[0] for p in runs.glob("T-explore-*")}   # 탐색 실행 이름은 영문만(hunter.run, 12-20 첫 실행에서 거절됨)
    per_defect, per_card = {}, {}
    for a in answers(sealed):
        d, card = a["결함"], a["카드"]
        dc = scan(runs / f"T-결함-{d}", cards)
        cc = scan(runs / f"T-깨끗-{d}", cards)
        v1 = judge_charter(card, card in specs, dc, cc)
        v2 = judge_explore(card, explore.get(a["묶음"]), explore.get("clean")) if a["묶음"] else "묶음 판 없음"
        per_defect[d] = {"카드": card, "식이 잡나": v1, "탐색에서": v2,
                         "목표 카드 위반(결함 판/결함 없는 판)": [dc[0][card], cc[0][card]],
                         "다른 단계 수": sum(x != y for x, y in zip(dc[1], cc[1])) + abs(len(dc[1]) - len(cc[1])),
                         "결함 판에만 나온 카드": sorted(set(dc[0]) - set(cc[0]))}
        per_card.setdefault(card, {"식 종류": kind(card), "식이 잡나": [], "탐색에서": []})
        per_card[card]["식이 잡나"].append(v1)
        per_card[card]["탐색에서"].append(v2)
    out.mkdir(parents=True, exist_ok=True)
    (out / "결함별.json").write_text(json.dumps(per_defect, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "카드별.json").write_text(json.dumps(per_card, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    sums = {k: dict(Counter(x for v in per_card.values() for x in v[k])) for k in ("식이 잡나", "탐색에서")}
    print(json.dumps(sums, ensure_ascii=False))
    return 0


def main(argv) -> int:
    cmd = argv[0]
    if cmd == "lock":
        return lock(argv[1])
    sealed = Path(argv[1]).resolve()
    if cmd == "matrix":
        return matrix(sealed)
    if cmd == "charters":
        return charters(sealed, int(argv[2]), int(argv[3]))
    if cmd == "grade":
        return grade(sealed, Path(argv[2]))
    raise SystemExit(f"모르는 명령: {cmd}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
