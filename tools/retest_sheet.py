"""v2 이슈 확인표 다시 판정(D-161, v3 1단계): 같은 판정자가 1주 뒤 AI 설명을 가리고 다시 봅니다.

- make: 첫 판정한 질문(중복 질문 1은 뺌)을 순서를 섞어 다시 냅니다. AI가 쓴 제목·'기대' 줄·근거 번호를 가리고,
  '한 일'과 '실제'(코드가 만든 사실)만 남깁니다. 결함 없는 판에서 문제 삼지 않은 단계의 안내 글 5개를 같은 모양으로 함정에 섞습니다.
  첫 답은 보여 주지 않습니다. 새 번호 → 옛 질문 대응은 evaluation/results/다시_판정_대응.json에만 둡니다(판정자는 열지 않음).
- score: 다시 판정(evaluation/results/다시_판정.yaml)을 첫 판정과 견줍니다(같은 답 비율, 바뀐 수, 카파, 함정 걸러 냄).
  첫 판정이 거의 모두 '진짜'라 카파는 뜻이 약할 수 있어(한쪽이 한 가지 답뿐이면 계산이 안 됨) 같은 답 비율도 함께 냅니다.

실행: python tools/retest_sheet.py make  /  python tools/retest_sheet.py score
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # 함정 고르기가 hunter·adapters를 씀
SHEET = ROOT / "docs" / "점검" / "시트2_클라우드.md"
FIRST = ROOT / "evaluation" / "results" / "사람_판정_눈가림.yaml"
TRAP_RUN = ROOT / "runs" / "A-clean-1"
OUT_MD = ROOT / "docs" / "점검" / "다시_판정.md"
OUT_YAML = ROOT / "evaluation" / "results" / "다시_판정.yaml"
MAP = ROOT / "evaluation" / "results" / "다시_판정_대응.json"
SEED, TRAPS, SKIP = 20261220, 5, {1}   # 질문 1은 다른 질문과 100% 겹친 중복(U-51)
BASIS = re.compile(r"REQ-[A-Z0-9-]+|\bQ\d+\b|\bD-\d+|\bU-\d+|\bR-[A-Z0-9-]+", re.I)


def blocks() -> dict[int, str]:
    txt = SHEET.read_text(encoding="utf-8")
    return {int(m.group(1)): m.group(0) for m in re.finditer(r"(?ms)^(\d+)\. \*\*.*?(?=^\d+\. \*\*|\Z)", txt)}


def facts(block: str) -> tuple[str, str]:
    """'한 일'과 '실제' 줄만 꺼내고, AI 기대 괄호와 근거 번호를 가림."""
    got = {}
    for line in block.split("\n")[1:]:
        m = re.match(r"\s+- (한 일|실제): (.*)", line)
        if m:
            got[m.group(1)] = m.group(2)
    did = re.sub(r"\s*\(기대: [^)]*\)", "", got.get("한 일", ""))
    did = re.sub(r"^\(두 절차 비교\) [^\[]*? — (?=\[)", "(두 절차 비교) ", did)   # AI가 쓴 가설 글은 가리고 절차만 남김
    real = re.sub(r" · 다시 해 보기: .*$", "", got.get("실제", ""))                # 함정과 구별되지 않게 모두 뺌
    real = real.replace("잘못 나온 글 '", "화면에 나온 글 '")   # '잘못'은 사실이 아니라 AI 판단(2026-12-19 검증 발견 3)
    return BASIS.sub("(번호 가림)", did), BASIS.sub("(번호 가림)", real)


# 2026-12-19 검증(발견 2): 처음 함정은 '두 절차 결과가 같음'이라 한눈에 보였음 → 진짜 질문과 같은 모양으로,
# 결함 없는 판에서 코드도 AI도 문제 삼지 않은 단계의 안내 글을 '화면에 나온 글'로 냄. 알려진 버그가 걸릴 만한 상태
# (°F·여러 대 선택·통신 끊김·응답 없음·재부팅·처리 중·예약·시계·오류 장비·송풍·제습·자동 풍량·보기 권한·거르기)는 앞 단계까지 모두 뺌
QUIET = {"clock_advance", "clock_set", "schedule_create", "schedule_toggle", "schedule_delete", "reboot", "set_fail",
         "setup_gateway", "setup_error", "setup_clear_error", "setup_role", "switch_unit", "toggle_multi", "local_temp",
         "local_power", "room_temp"}   # 상태로 안 남는 알려진 버그 길(나머지 상태는 _plain_state가 봄)


def _plain_state(s: dict) -> bool:
    from adapters.vccs_v2.observe import observe
    o = observe(s["state"])
    devs = (s["state"].get("internal") or {}).get("devices") or []
    return (o["단위"] == "C" and not o["여러대"] and not o["응답없음"] and not o["재부팅중"] and not o["처리중"]
            and not o["예약"] and o["게이트웨이"] and o["역할"] == "ADMIN" and o["거르기"] in (None, "", "all")
            and all(d.get("errorCode") is None and d.get("mode") not in ("FAN", "DRY") and d.get("fanSpeed") != "AUTO" for d in devs))


def traps(n: int, rng: random.Random) -> list[tuple[str, str]]:
    from hunter.issues import describe
    steps = [json.loads(ln) for ln in (TRAP_RUN / "steps.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    cited = "".join(f.read_text(encoding="utf-8") for f in (TRAP_RUN / "candidates").rglob("*.md"))
    cited += (TRAP_RUN / "free_hunt.json").read_text(encoding="utf-8") if (TRAP_RUN / "free_hunt.json").exists() else ""
    pool: dict[str, list] = {}
    start = {}
    for i, s in enumerate(steps):
        start.setdefault(s["charter_id"], i)
        # 진짜 질문의 '한 일'처럼 절차 처음부터 보여 줌(앞 일부만 보이면 '잠금 없이 차단됨'처럼 맥락이 빠져 함정이 억울해짐)
        win = steps[start[s["charter_id"]]:i + 1]
        text = next((x.get("text") for x in reversed(s.get("toasts") or []) if x.get("text")), "")   # 마지막 안내(두 번 누름이면 결과 쪽)
        if (not text or s["kind"] != "user" or not s["ok"] or s.get("page_errors") or s["id"] in cited or not 3 <= len(win) <= 12
                or any(w["action"]["name"] in QUIET or not _plain_state(w) for w in win)):
            continue
        kind = re.sub(r"'[^']*'|\d+", "…", text)   # 같은 안내가 여러 번 뽑히지 않게 이름·수를 지운 모양으로 묶음
        pool.setdefault(kind, []).append((" → ".join(describe(w["action"]) for w in win), f"화면에 나온 글 '{text}'"))
    kinds = rng.sample(sorted(pool), min(n, len(pool)))   # 안내 모양이 겹치지 않게
    return [rng.choice(pool[k]) for k in kinds]


def make() -> int:
    if OUT_YAML.exists() and any((v or {}).get("판정") for v in (yaml.safe_load(OUT_YAML.read_text(encoding="utf-8")) or {}).values()):
        print(f"멈춤: {OUT_YAML.name}에 이미 적은 답이 있습니다(덮어쓰지 않음)")
        return 1
    rng = random.Random(SEED)
    first = yaml.safe_load(FIRST.read_text(encoding="utf-8"))
    bl = blocks()
    items = [("질문", q, *facts(bl[q])) for q in sorted(int(k) for k in first) if q not in SKIP]
    items += [("함정", None, did, real) for did, real in traps(TRAPS, rng)]
    rng.shuffle(items)
    md = ["# 이슈 확인표 다시 판정(v2, 1주 뒤)", "",
          "> 첫 판정과 AI 설명은 보지 않고 판정합니다. 요구사항 문서 `docs/v2/02_PRODUCT_SRS_v2.md`를 직접 찾아 근거 번호를 적어 주세요.",
          "> 답은 `evaluation/results/다시_판정.yaml`에 적습니다. 판정: 진짜 결함 / 정상 / 모르겠음. `다시_판정_대응.json`은 열지 마세요.", ""]
    for i, (_, _, did, real) in enumerate(items, 1):
        md += [f"### 질문 {i}", f"- 한 일: {did}", f"- 실제: {real}", ""]
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    OUT_YAML.write_text("# 판정: 진짜 결함 / 정상 / 모르겠음 · 근거: 요구사항 번호(직접 찾은 것)\n" +
                        "".join(f"{i}: {{판정: '', 근거: ''}}\n" for i in range(1, len(items) + 1)), encoding="utf-8")
    MAP.write_text(json.dumps({str(i): {"종류": k, "옛 질문": q} for i, (k, q, _, _) in enumerate(items, 1)},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"다시 판정 {len(items)}개(질문 {len(items) - TRAPS} + 함정 {TRAPS}) → {OUT_MD.relative_to(ROOT)}, 답 칸 {OUT_YAML.relative_to(ROOT)}")
    return 0


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    n = len(pairs)
    cats = {c for p in pairs for c in p}
    po = sum(a == b for a, b in pairs) / n
    pe = sum((sum(a == c for a, _ in pairs) / n) * (sum(b == c for _, b in pairs) / n) for c in cats)
    return None if pe >= 1 else (po - pe) / (1 - pe)


def norm(v: str) -> str:
    v = (v or "").strip()
    # 오타('진자 결함')가 말없이 '정상'으로 세지지 않게 모르는 답은 '?'(2026-12-19 검증 발견 12)
    return "진짜" if v.startswith("진짜") else "모름" if v.startswith("모르") or not v else "아님" if v.startswith(("정상", "아님")) else "?"


def score() -> int:
    first = {int(k): v for k, v in yaml.safe_load(FIRST.read_text(encoding="utf-8")).items()}
    again = {int(k): v or {} for k, v in (yaml.safe_load(OUT_YAML.read_text(encoding="utf-8")) or {}).items()}
    m = {int(k): v for k, v in json.loads(MAP.read_text(encoding="utf-8")).items()}
    if not all((again.get(i) or {}).get("판정") for i in m):
        print(f"아직 안 적은 질문: {[i for i in m if not (again.get(i) or {}).get('판정')]}")
        return 1
    odd = [i for i in m if norm(again[i]["판정"]) == "?"]
    if odd:
        print(f"알아볼 수 없는 답(진짜 결함/정상/모르겠음 중 하나로): {odd}")
        return 1
    pairs = [(norm(first[v["옛 질문"]]["판정"]), norm(again[i]["판정"])) for i, v in m.items() if v["종류"] == "질문"]
    trap = [norm(again[i]["판정"]) for i, v in m.items() if v["종류"] == "함정"]
    same = sum(a == b for a, b in pairs)
    k = kappa(pairs)
    print(f"같은 답 {same}/{len(pairs)} ({same / len(pairs):.0%}) · 바뀐 것 {len(pairs) - same}개"
          f" (진짜→아님 {sum(a == '진짜' and b == '아님' for a, b in pairs)}, 진짜→모름 {sum(a == '진짜' and b == '모름' for a, b in pairs)})")
    print(f"카파: {'계산 안 됨(두 판정 모두 한 가지 답뿐)' if k is None else f'{k:.2f}'}"
          f" · 함정 걸러 냄 {sum(t != '진짜' for t in trap)}/{len(trap)}")
    return 0


if __name__ == "__main__":
    sys.exit({"make": make, "score": score}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__) or 2)())
