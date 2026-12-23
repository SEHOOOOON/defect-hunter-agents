"""v3 2단계 다시 재기: 새 결함 판을 GitHub에서 돌리고 채점합니다(D-179, 계획 문서 순서 5·7, 12-20 '바꿈' 절).

정답(어느 결함이 어느 카드인지)은 봉인 저장소에만 있고, 이 코드는 GitHub 채점 단계에서만 그것을 읽습니다.
엔진 세션은 `카드별.json`(카드 번호·식 종류·판정)만 받습니다. `결함별.json`은 결함 심기 세션만 봅니다.

  python tools/v3_결함판.py lock write|check          식·도구 지문(줄 끝을 LF로 맞춰 셈) 쓰기/대조
  python tools/v3_결함판.py matrix <봉인> [판 …]       GitHub 실행 목록(조각 번호·묶음 판). 판을 적으면 그것만(예: clean B01)
  python tools/v3_결함판.py charters <봉인> <k> <n>    k번째 조각의 결함마다 동작 목록을 결함 판·결함 없는 판에 돌림
  python tools/v3_결함판.py grade <봉인> <출력 폴더> [기록 폴더]   기록으로 채점(기록 폴더 기본 runs/. 연습 채점은 결함 심기 세션이
                                                    봉인 쪽 기록 폴더를 넘겨 돌림 — 결함 동작 기록이 엔진 저장소에 들어오지 않게, D-182)

판정(결과를 보기 전에 고정, 계획 순서 5):
  식이 잡나  기록이 결함 없는 판과 하나도 다르지 않음 → 판정 불가(증상 없음)
            결함 없는 판에서도 목표 카드 위반 → 판정 불가(결함 없는 판에서도 위반)
            결함 판에서 목표 카드 위반 → 잡음 / 아니면 못 잡음(다른 카드로만 잡았으면 따로 적음)
  탐색에서   묶음 판 AI 없는 탐색에서 목표 카드 위반이 있고, 같은 씨앗 결함 없는 판 탐색에는 없음 → 잡음
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.freeze import ENGINE  # noqa: E402

BASE = os.environ.get("P3_CLEAN", "v2_base")   # 결함 없는 판: 연습 = v2_base, 공식 시험 = v3_base(D-183)
CLEAN = ROOT / "target" / BASE / "virtual-controller.html"
LOCK = ROOT / "evaluation/v3_2단계_다시재기_지문.json"
LOCKED = ["rules/v2/식.yaml", "rules/v2/식_고침.yaml", "rules/v2/식_초안.yaml", "hunter/rule_expr.py",
          "adapters/vccs_v2/observe.py", "tools/expr_compare.py", "tools/run_charters.py", "tools/v3_결함판.py",
          *sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "hunter").glob("*.py") if p.name != "rule_expr.py"),
          "tools/reach.py", "rules/v2/닿는_길.json", "target/v2_base/virtual-controller.html", "target/v3_base/virtual-controller.html"]   # 연습·공식 어느 쪽으로 불러도 같은 목록
# 규칙 카드와 AI에게 주는 글(지시문·요구사항·사람의 답·출력 틀)은 옛 잠금 도구의 목록에서 가져옴(12-23, AI를 켠 탐색도 재려고)
LOCKED += sorted({p.relative_to(ROOT).as_posix() for pat in ENGINE if not pat.startswith(("target/", "hunter/")) for p in ROOT.glob(pat)})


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


def matrix(sealed: Path, only: list[str], shards: int = 7) -> int:
    boards = ["clean", *sorted({a["묶음"] for a in answers(sealed) if a["묶음"]})]
    if bad := set(only) - set(boards):
        raise SystemExit(f"없는 판: {sorted(bad)}")
    print("shards=" + json.dumps(list(range(shards))))
    print("boards=" + json.dumps([b for b in boards if b in only or not only], ensure_ascii=False))
    return 0


def built_from(board: Path) -> str:
    """이 판이 어느 결함 없는 판에서 만들어졌나: 없는 줄이 더 적은 쪽."""
    lines = lambda p: set(p.read_text(encoding="utf-8").splitlines())  # noqa: E731
    mine = lines(board)
    return min(("v2_base", "v3_base"), key=lambda b: len(mine ^ lines(ROOT / "target" / b / "virtual-controller.html")))


def charters(sealed: Path, k: int, n: int) -> int:
    mine = answers(sealed)[k::n]
    for a in mine:
        d, plan = a["결함"], sealed / "동작목록" / f"{a['결함']}.json"
        if (b := built_from(sealed / "하나씩" / d / "virtual-controller.html")) != BASE:
            raise SystemExit(f"결함 판은 {b}에서 만들었는데 견줄 결함 없는 판은 {BASE}입니다. 환경 변수 P3_CLEAN={b}로 다시 돌리세요")
        for tag, board in (("결함", sealed / "하나씩" / d / "virtual-controller.html"), ("깨끗", CLEAN)):
            subprocess.run([sys.executable, str(ROOT / "tools/run_charters.py"), str(board), str(plan),
                            str(ROOT / "runs" / f"T-{tag}-{d}")], check=False)
    print(f"조각 {k}: 결함 {len(mine)}개")
    return 0


def _speed(ms) -> str:
    """처리 시간은 실행마다 흔들려 값 대신 REQ-CMD-001의 '0.3~1.5초(+여유 0.2초)' 칸으로만 견줌."""
    return "빠름" if ms < 300 else "한도 넘음" if ms > 1700 else "정상"


def _no_ms(x):
    if isinstance(x, dict):
        return {k: (_speed(v) if k == "durationMs" and isinstance(v, (int, float)) else _no_ms(v)) for k, v in x.items()}
    return [_no_ms(v) for v in x] if isinstance(x, list) else x


def _canon(r: dict) -> str:
    """증상 비교용 한 단계: 안내 문구의 시각(t)은 빼고, 처리 시간은 한도 칸으로만 봄(12-20 D-182 바꿈: 예전에는
    API 응답 칸을 빠뜨리고 시간 칸을 통째로 빼서, 증상이 API 응답·처리 시간에만 있는 결함을 '증상 없음'으로 뺐음)."""
    st = {k: v for k, v in (r.get("state") or {}).items() if k != "timing"}
    tm = (r.get("state") or {}).get("timing") or {}
    jobs = sorted((j.get("id"), j.get("seq"), j.get("result"), _speed(j["done"] - j["sent"]))
                  for j in tm.get("jobs") or [] if j.get("done") is not None and j.get("sent") is not None)
    ts = [{k: v for k, v in t.items() if k != "t"} if isinstance(t, dict) else t for t in (r.get("toasts") or [])]
    return json.dumps({"a": r.get("action"), "ok": r.get("ok"), "e": r.get("error"), "t": ts,
                       "p": r.get("page_errors"), "s": st, "api": _no_ms(r.get("api")), "jobs": jobs},
                      sort_keys=True, ensure_ascii=False, default=str)


def scan(run_dir: Path, cards) -> tuple[Counter, list[str], Counter, Counter]:
    """기록 하나 → (카드별 새 검사기 위반 단계 수, 단계별 비교 문자열, 카드별 검사가 돈 단계 수, 카드별 계산 오류 수).
    기록이 없으면 빈 것."""
    from adapters.vccs_v2 import observe as ad
    from hunter import rule_expr
    from hunter.replay_check import records
    from tools.expr_compare import MODES
    hits, obs, errs = Counter(), [], Counter()
    for c in cards:
        c.fired = 0
    if not any((run_dir / n).exists() for n in ("steps.jsonl", "steps.jsonl.gz")):
        return hits, obs, Counter(), errs
    for r in records(run_dir):
        obs.append(_canon(r))
        if r.get("ok") and r.get("before") and r.get("state"):
            v, _, e = rule_expr.evaluate(cards, ad.observe_step(r), ad.VIEWS, MODES["내부"])
            hits.update({x[0] for x in v})
            errs.update({x[0] for x in e})
    return hits, obs, Counter({c.id: c.fired for c in cards if c.fired}), errs


def judge_charter(card: str, has_expr: bool, d: tuple, c: tuple) -> str:
    (dh, do, *_), (ch, co, *_) = d, c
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


def grade(sealed: Path, out: Path, runs: Path | None = None) -> int:
    import yaml
    from hunter import rule_expr
    from tools.expr_compare import load_specs
    specs = load_specs()
    cards = rule_expr.load(specs)[0]
    hand = set(yaml.safe_load((ROOT / "rules/v2/식.yaml").read_text(encoding="utf-8"))) - {"공통"}
    fixed = set(yaml.safe_load((ROOT / "rules/v2/식_고침.yaml").read_text(encoding="utf-8")) or {})
    kind = lambda c: "손" if c in hand else "사람이 고친 초안" if c in fixed else "AI 초안"
    runs = runs or ROOT / "runs"
    explore = {p.name[len("T-explore-"):]: scan(p, cards)[0] for p in runs.glob("T-explore-*")}   # 탐색 실행 이름은 영문만(hunter.run, 12-20 첫 실행에서 거절됨)
    short, none = [], []   # 끊긴 탐색을 '안 나옴'으로 세면 점수가 틀림 → 판정은 그대로 두고 크게 알림(그 판만 다시 돌려 채점)
    for g in ["clean", *sorted({a["묶음"] for a in answers(sealed) if a["묶음"]})]:
        d = runs / f"T-explore-{g}"
        if not d.exists():
            none.append(g)
            continue
        code = (d / "exit_code").read_text().strip() if (d / "exit_code").exists() else "없음"
        if code != "0" or not (d / "ledger.json").exists():
            short.append(f"{g}(끝 코드 {code})")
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
                         "결함 판에만 나온 카드": sorted(set(dc[0]) - set(cc[0])),
                         "목표 카드 검사 돈 단계(결함 판/결함 없는 판)": [dc[2][card], cc[2][card]],
                         "목표 카드 계산 오류(결함 판/결함 없는 판)": [dc[3][card], cc[3][card]]}
        per_card.setdefault(card, {"식 종류": kind(card), "식이 잡나": [], "탐색에서": [], "검사 돈 단계(결함 판)": [],
                                   "계산 오류(결함 판)": []})
        per_card[card]["검사 돈 단계(결함 판)"].append(dc[2][card])   # 카드 단위 진단(결함 내용은 없음, D-182)
        per_card[card]["계산 오류(결함 판)"].append(dc[3][card])
        per_card[card]["식이 잡나"].append(v1)
        per_card[card]["탐색에서"].append(v2)
    out.mkdir(parents=True, exist_ok=True)
    (out / "결함별.json").write_text(json.dumps(per_defect, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "카드별.json").write_text(json.dumps(per_card, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    sums = {k: dict(Counter(x for v in per_card.values() for x in v[k])) for k in ("식이 잡나", "탐색에서")}
    print(json.dumps(sums, ensure_ascii=False))
    if none:
        print(f"기록이 없는 탐색 {len(none)}개(고르지 않았거나 실패): {', '.join(none)}")
    if short:
        print(f"주의: 덜 끝난 탐색 {len(short)}개가 있어 '탐색에서' 점수를 쓰면 안 됨: {', '.join(short)}")
    return 0


def main(argv) -> int:
    cmd = argv[0]
    if cmd == "lock":
        return lock(argv[1])
    sealed = Path(argv[1]).resolve()
    if cmd == "matrix":
        return matrix(sealed, argv[2:])
    if cmd == "charters":
        return charters(sealed, int(argv[2]), int(argv[3]))
    if cmd == "grade":
        return grade(sealed, Path(argv[2]), Path(argv[3]).resolve() if len(argv) > 3 else None)
    raise SystemExit(f"모르는 명령: {cmd}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
