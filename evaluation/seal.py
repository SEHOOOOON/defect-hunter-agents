"""평가용 결함 은행(4단계): 블라인드 출제 → 봉인 폴더에 변형판 만들기 → 힌트 검사 → 관측 증명 (PLAN 4-4, 13절 4단계).

공정성
- 출제자는 **엔진 코드를 보지 않은 별도 AI 세션**입니다(도구 없음, 입력에 넣은 자료만 봄: 정상판 소스 일부, SRS, 결함 유형표, 동작 목록).
- 결과는 저장소 밖 `../p3-sealed/`에만 씁니다. 엔진을 만든 쪽(이 대화 포함)은 봉인 내용을 열지 않습니다.
  그래서 이 코드는 화면에 **결함 내용을 찍지 않고** ID·묶음·층·통과 여부만 찍습니다(redact).
- 층과 묶음은 출제자가 아니라 유형 번호로 코드가 정합니다(유형표 4-3, 2층 = 14·20·21·22).

관측 증명(결함마다 셋 다 통과해야 받음)
1. 그 결함만 넣은 판 vs 정상판: 관측 절차 뒤 화면·내부·안내가 다름
2. 전체 변형판 vs 그 결함만 뺀 판: 다름(다른 결함에 가려지지 않음)
3. 정상판을 두 번 돌려 같음(관측이 흔들리지 않음)

실행
  python -m evaluation.seal make      → 출제(AI 2회) + 만들기 + 증명. 결과 요약만 출력
  python -m evaluation.seal build     → 이미 받은 출제 결과로 다시 만들기(AI 없음)
  python -m evaluation.seal hard      → 어려운 결함 출제(AI 1회, HV-01~06). '지금 방식으로 보이는' 결함은 코드가 반려(D-51, evaluation.hardness)
  python -m evaluation.seal extra     → 유형표 밖 결함만 더 출제(AI 1회, 새 변형판 하나). 이미 봉인한 변형판은 다시 만들지 않음
                                         (사람 결정 2026-11-28, D-47). 이미 쓰인 평가용 결함 요약은 코드가 출제자에게만 넘기고 화면에 찍지 않음
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.bank import CLEAN, hint_check  # noqa: E402
from hunter import claude_runner  # noqa: E402
from hunter.explore import validate_charter  # noqa: E402
from hunter import engine  # noqa: E402

SEALED = ROOT.parent / "p3-sealed"
# v2 판이면(정상판에 v2 표시) v2 지침·출력 형식·요구사항·동작 목록을 씀(2026-12-02, D-105)
V2 = engine.is_v2(str(CLEAN))
PROMPT = ROOT / "evaluation" / "prompts" / ("blind_author_v2.md" if V2 else "blind_author.md")
SCHEMA = ROOT / "evaluation" / "prompts" / ("blind_author_v2.schema.json" if V2 else "blind_author.schema.json")
GROUP_OF = {1: "가", 2: "가", 4: "나", 5: "나", 7: "나", 8: "나", 9: "나", 3: "다", 6: "다", 12: "다", 16: "다", 19: "다",
            10: "라", 11: "라", 13: "라", 17: "라", 14: "마", 20: "마", 21: "마", 22: "마", 15: "바", 18: "바"}
LAYER2 = {14, 20, 21, 22}
# 호출 2번에 나눠 낼 변형판과 묶음별 결함 수(합계 약 30, PLAN 4-3 목표: 가 3~4, 나 5~6, 다 5~6, 라 4~5, 마 7~8, 바 3~4)
PARTS = [
    {"variants": [f"EV-{i:02d}" for i in range(1, 7)], "groups": {"가": 2, "나": 3, "다": 3, "라": 2, "마": 4, "바": 2}, "outside": 1},
    {"variants": [f"EV-{i:02d}" for i in range(7, 13)], "groups": {"가": 2, "나": 3, "다": 3, "라": 3, "마": 4, "바": 2}, "outside": 2},
]


def source_excerpt() -> str:
    """출제자에게 줄 정상판 소스: 제어 화면 마크업과 제어 스크립트(시연·H/W 화면 부분은 뺌). 줄 번호를 붙입니다."""
    lines = CLEAN.read_text(encoding="utf-8").split("\n")
    parts = [(1800, 2000), (2071, 2900), (3023, 3345)]  # 고친 판 v2는 줄이 늘어 범위를 넓힘(D-56)
    if V2:   # v2 판 = v1 고친 판 + 끝에 붙인 v2 확장·페이지 안 API·서버 모드(build_v2.py). v1 부분 줄 번호는 그대로, 서버 모드는 탐색이 쓰지 않아 뺌
        a = _line_of(lines, "v2_extension.html")
        b = _line_of(lines, "v2_server_mode.html") - 1
        parts.append((a, b))
    out = []
    for a, b in parts:
        out.append(f"<!-- 정상판 {a}~{b}행 -->")
        out += lines[a - 1:b]
    return "\n".join(out)


def _line_of(lines: list[str], part: str) -> int:
    """v2 조각 파일의 첫 줄이 v2 판에서 몇째 줄인지(1부터)."""
    first = (ROOT / "target" / "v2_base" / part).read_text(encoding="utf-8").split("\n")[0]
    idx = [i for i, ln in enumerate(lines) if ln == first]
    assert len(idx) == 1, f"{part} 첫 줄을 v2 판에서 하나로 못 찾음({len(idx)})"
    return idx[0] + 1


def area_of(clean: str, d: dict) -> str | None:
    """결함의 기능 영역(2026-12-02, D-107): 고친 곳이 v2 확장 코드(v2_extension.html부터) 안이면 'v2', 원래 v1 코드 안이면 'v1'.
    사람·AI 판단 없이 코드가 정함. 고친 곳이 둘에 걸치면 'v2'. v1 판이면 None."""
    if not V2:
        return None
    first = (ROOT / "target" / "v2_base" / "v2_extension.html").read_text(encoding="utf-8").split("\n")[0]
    start = clean.find(first)
    pos = [clean.find(p["search"]) for p in d.get("patches") or [] if p.get("search")]
    if start < 0 or not pos or min(pos) < 0:
        return None
    return "v2" if max(pos) >= start else "v1"


def dev_bank_summaries() -> list[str]:
    out = []
    for f in sorted((ROOT / "evaluation" / "dev_bank").glob("DV-*/spec.json")):
        for d in json.loads(f.read_text(encoding="utf-8"))["defects"]:
            out.append(f"- {d['summary']}")
    return out


EXTRA = {"variants": ["EV-13"], "groups": {}, "outside": 2, "extra": True}
HARD = {"variants": [f"HV-{i:02d}" for i in range(1, 7)], "groups": {}, "outside": 0, "hard": True}

# v2 시험 문제 구성(2026-12-02 사용자 결정 U-12 'v1과 같은 규모', D-106): 보통 약 30(두 번, 출제 모델을 섞음) + 어려움 6.
# 묶음별 수는 v1과 같고, 기능 영역은 약 2/3를 v2 기능(그룹·현황판·예약·이력·페이지 안 API·처리 중·현장 사건), 1/3을 v1 기능(제어 패널·단위·선택·잠금·오류·게이트웨이)에
V2_AREAS = ("v2 기능(그룹·현황판·예약 운전·이력·페이지 안 API·적용 지연과 처리 중·일부 실패·현장 리모컨·재부팅·실내 온도)",
            "v1 기능(제어 패널·온도 범위와 단위·선택과 복수 선택·잠금·오류 장비·게이트웨이·권한)")
PARTS_V2 = [
    {"variants": [f"EV-{i:02d}" for i in range(1, 7)], "groups": {"가": 2, "나": 3, "다": 3, "라": 2, "마": 4, "바": 2}, "outside": 1,
     "areas": {"v2": 11, "v1": 6}, "model": "claude-opus-5-5"},
    {"variants": [f"EV-{i:02d}" for i in range(7, 13)], "groups": {"가": 2, "나": 3, "다": 3, "라": 3, "마": 4, "바": 2}, "outside": 2,
     "areas": {"v2": 13, "v1": 6}, "model": "claude-sonnet-5-5"},
]
if V2:
    PARTS = PARTS_V2
GOAL = {"가": 3, "나": 5, "다": 5, "라": 4, "마": 7, "바": 3}  # 묶음별 평가용 결함 목표의 아래 끝(PLAN 4-3)


def refill_part() -> dict:
    """v2로 옮기며 줄어든 묶음만큼 다시 출제할 몫(수만 봄, D-56). 결함이 0개가 된 판을 먼저 채움."""
    from collections import Counter
    ans = json.loads((SEALED / "answer_key.json").read_text(encoding="utf-8")) if (SEALED / "answer_key.json").exists() else []
    have = Counter(d.get("group") for d in ans)
    need = {g: max(0, n - have.get(g, 0)) for g, n in GOAL.items()}
    need = {g: n for g, n in need.items() if n}
    used = {d["variant_id"] for d in ans}
    empty = [f"EV-{i:02d}" for i in range(1, 14) if f"EV-{i:02d}" not in used]
    total = sum(need.values())
    extra = [f"EV-{i:02d}" for i in range(14, 14 + max(0, (total - 3 * len(empty) + 2) // 3))]
    return {"variants": empty + extra, "groups": need, "outside": 0, "avoid_sealed": True}


def sealed_summaries() -> list[str]:
    """이미 봉인한 평가용 결함의 요약(출제자 입력 전용, 화면·기록에 찍지 않음)."""
    f = SEALED / "answer_key.json"
    return [f"- {d['summary']}" for d in json.loads(f.read_text(encoding="utf-8"))] if f.exists() else []


def author_input(part: dict) -> str:
    srs = (ROOT / ("docs/v2/02_PRODUCT_SRS_v2.md" if V2 else "docs/원천/01_PRODUCT_SRS.md")).read_text(encoding="utf-8")
    types = (ROOT / "docs/02_결함유형표_초안.md").read_text(encoding="utf-8").split("## 확인 필요")[0]
    actions = (ROOT / "docs/계약/01_동작목록.md").read_text(encoding="utf-8").split("## 차터 형식")[0]
    if V2:
        actions += "\n" + (ROOT / "docs/계약/01_동작목록_v2.md").read_text(encoding="utf-8")
    if part.get("hard"):
        head = ("## 이번에 낼 것: 어려운 결함\n\n"
                f"- 변형판 ID: {', '.join(part['variants'])} (변형판마다 결함 1~2개, 모두 10개쯤)\n"
                "- **사람이 손으로 시험해서는 찾기 어려운 결함**만 낸다. 갈래(`hard`)를 하나 고른다:\n" +
                ("  - (v2) 모두 v2 기능에 낸다. 특히 시간·순서가 겹칠 때(처리 중에 다른 조작, 재부팅·예약 시각·통신 끊김이 겹침, 요일·자정 경계)나 "
                 "두 길을 견줄 때(화면과 API, 예약 실행과 직접 적용, 그룹 일괄과 하나씩)만 드러나는 결함이 좋다. 갈래 이름은 아래 다섯 가지 중에서 고른다\n" if V2 else "") +
                "  - `조건 3개 이상`: 잠금·오류·VIEWER·게이트웨이·복수 선택·화씨 같은 조건이 3개 이상 겹칠 때만 드러남\n"
                "  - `누적·긴 순서`: 같은 일을 여러 번 하거나(예: 같은 장비에 세 번째 적용부터), 6단계 이상의 특정 순서 뒤에만 드러남\n"
                "  - `규모`: 한 번에 많은 장비(5대 넘게)를 다룰 때만 드러남\n"
                "  - `두 길 비교`: 각 결과는 그럴듯해 보이지만, 같은 일을 다른 길로 했을 때의 결과와 견주어야만 드러남\n"
                "  - `섞인 상태`: 함께 고른 장비들의 모드·전원·온도·풍량이 서로 다를 때만 드러남\n"
                "- **짧고 흔한 시험으로 보이면 반려된다.** 조건 1~2개만 겹친 적용, 한 창에서 적용 두 번까지, 장비 4대까지 고르는 시험" +
                (", (v2) v2 기능 하나에 조건 하나(잠금·오류·보기 전용·통신 끊김·화씨·처리 중·재부팅 중·응답 없음)를 건 시험" if V2 else "") +
                "으로는 고친 판과 아무 차이가 없어야 한다(탐색 프로그램이 이 시험을 실제로 돌려 걸러 낸다).\n"
                "- 그래도 실제 개발자가 저지를 법한 작은 실수(1~5줄)여야 한다. 관측 절차(`observe.steps`)는 40단계까지 길어도 된다.\n"
                "- 유형(`type`)은 유형표의 번호를 쓰고, 맞는 것이 없으면 0. Critical은 섞지 않아도 됨\n\n"
                "## 이미 쓰인 평가용 결함(같은 것을 내지 말 것)\n\n" + "\n".join(sealed_summaries()) + "\n\n")
        return (head + "## 이미 쓰인 개발용 결함(같은 것을 내지 말 것)\n\n" + "\n".join(dev_bank_summaries()) +
                "\n\n## 결함 유형표\n\n" + types + "\n\n## 동작 목록(관측 절차에 쓸 수 있는 동작)\n\n" + actions +
                "\n\n## SRS\n\n" + srs + "\n\n## 정상판 소스(일부, 이 글에서만 search를 골라야 함)\n\n```html\n" + source_excerpt() + "\n```\n")
    if part.get("extra"):
        head = ("## 이번에 낼 것\n\n"
                f"- 변형판 ID: {', '.join(part['variants'])} (결함 {part['outside']}개, **모두 유형표 밖 결함(type 0)**, 서로 다른 기능 영역)\n"
                "- 유형표 22종 어디에도 들지 않는 종류여야 함. 묶음별 개수 요청은 없음. Critical은 섞지 않아도 됨\n\n"
                "## 이미 쓰인 평가용 결함(같은 것을 내지 말 것)\n\n" + "\n".join(sealed_summaries()) + "\n\n")
        return (head + "## 이미 쓰인 개발용 결함(같은 것을 내지 말 것)\n\n" + "\n".join(dev_bank_summaries()) +
                "\n\n## 결함 유형표\n\n" + types + "\n\n## 동작 목록(관측 절차에 쓸 수 있는 동작)\n\n" + actions +
                "\n\n## SRS\n\n" + srs + "\n\n## 정상판 소스(일부, 이 글에서만 search를 골라야 함)\n\n```html\n" + source_excerpt() + "\n```\n")
    return ("## 이번에 낼 것\n\n"
            f"- 변형판 ID: {', '.join(part['variants'])} (변형판마다 결함 2~3개)\n"
            f"- 묶음별 결함 수(유형표의 묶음): {json.dumps(part['groups'], ensure_ascii=False)}\n" +
            (f"- 기능 영역별 결함 수: {V2_AREAS[0]} {part['areas']['v2']}개, {V2_AREAS[1]} {part['areas']['v1']}개(묶음별 수와 함께 맞춤)\n"
             if part.get("areas") else "") +
            f"- 유형표 밖 결함(type 0): {part['outside']}개\n"
            "- Critical(기능이 아예 동작하지 않음) 사례를 1~2개 섞기\n\n" +
            ("## 이미 쓰인 평가용 결함(같은 것을 내지 말 것)\n\n" + "\n".join(sealed_summaries()) + "\n\n" if part.get("avoid_sealed") else "") +
            "## 이미 쓰인 개발용 결함(같은 것을 내지 말 것)\n\n" + "\n".join(dev_bank_summaries()) +
            "\n\n## 결함 유형표\n\n" + types + "\n\n## 동작 목록(관측 절차에 쓸 수 있는 동작)\n\n" + actions +
            "\n\n## SRS\n\n" + srs + "\n\n## 정상판 소스(일부, 이 글에서만 search를 골라야 함)\n\n```html\n" + source_excerpt() + "\n```\n")


def call_author(part: dict, model: str = claude_runner.DEFAULT_MODEL) -> tuple[dict | None, list]:
    """출제자 한 번. model을 바꿀 수 있음(2026-11-29: 출제 모델과 탐색 AI가 같으면 그 모델에 유리할 수 있다는 연구 —
    Xu 외 EMNLP 2026 — 때문에, 뒤에 내는 몫은 다른 모델로 내어 출처를 섞음. 결과표에서 출제 모델별로 나눠 봄)."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    out, log = claude_runner.call("블라인드 출제자", PROMPT, author_input(part), schema, model=model, max_turns=2, timeout_s=900)
    if out:
        out["author_model"] = model
    return out, log["calls"]


# ── 관측(정상판과의 차이) ──
def snapshot(browser, target: Path, steps: list[dict]) -> dict:
    v = engine.open_vccs(browser, target)
    toasts, errs, apis, trace = [], [], [], []
    try:
        for i, s in enumerate(steps):
            rec = v.run(s)
            if not rec["ok"]:
                errs.append(i)
                continue
            toasts += [t["text"] for t in rec["toasts"]]
            if rec.get("api"):   # v2: API 응답도 정상판과 견줌(번호·본문, 명령 번호처럼 매번 같은 값만 나옴)
                apis.append({k: rec["api"].get(k) for k in ("status", "response")})
            st_i = rec.get("state") or {}
            if (st_i.get("internal") or {}).get("v2") is not None:
                # v2(2026-12-03 전체 검수 A5): 단계마다(처리가 끝난 뒤) 장비 값·이력 수 → 중간에만 틀렸다 돌아오는 결함도 보임.
                # 처리 끝을 기다린 뒤 읽으므로 컴퓨터 속도에 흔들리지 않음
                trace.append([[d.get(k) for k in ("id", "status", "mode", "setTemp", "fanSpeed", "locked", "errorCode")]
                              for d in st_i["internal"]["devices"]] + [st_i["internal"]["v2"].get("history_len")])
        st = v.read_state()
    finally:
        v.close()
    i, sc = st["internal"], st["screen"]
    keep = ("id", "status", "mode", "setTemp", "fanSpeed", "locked", "errorCode", "currentTemp")
    return {"internal": {"devices": [{k: d.get(k) for k in keep} for d in i["devices"]],
                         "pending": {k: i["pending"].get(k) for k in keep if k in i["pending"]},
                         "selected": i["selected"], "multi": i["multi"], "gateway": i["gateway_online"], "role": i["role"], "unit": i["unit"]},
            "screen": {"cards": sc["cards"], "card_cls": sc["card_cls"], "panel_temp": sc["panel_temp"], "overview": sc["overview"],
                       "panel": {k: sc["panel"][k] for k in ("active", "temp_up_disabled", "temp_down_disabled", "mode", "fan", "lock", "power")}},
            "toasts": toasts, "exec_errors": errs, "page_errors": len(v.page_errors), **_v2_snap(st, apis, trace)}


def _v2_snap(st: dict, apis: list, trace: list | None = None) -> dict:
    """v2 판이면 v2 부분(그룹·예약·이력·처리 중·현황판·카드 표시·API 응답)도 견줌(2026-12-02). 시각 기록(timing)은 매번 달라 뺌."""
    v, sv = st["internal"].get("v2"), st["screen"].get("v2")
    if not v:
        return {}
    keep_i = ("processing", "no_response", "rebooting", "groups", "schedules", "history_len", "history_tail", "clock", "state_filter")
    keep_s = ("op_table", "filter_note", "visible_cards", "today_list", "schedule_list", "group_list", "selinfo", "group_tags", "badges")
    # 명령마다 결과와 '0.3초 이상 걸렸나'(페이지 명령 기록) → '바로 반영됨' 같은 시간 결함도 보임. 걸린 시간 자체는 넣지 않음(속도에 흔들림)
    jobs = sorted((j["id"], j["seq"], j["result"], None if j.get("done") is None else (j["done"] - j["sent"]) >= 290)
                  for j in ((st.get("timing") or {}).get("jobs") or []))
    return {"v2": {"internal": {k: v.get(k) for k in keep_i}, "screen": {k: sv.get(k) for k in keep_s} if sv else {}, "api": apis,
                   "trace": trace or [], "jobs": [list(x) for x in jobs]}}


def differs(browser, a: Path, b: Path, steps: list[dict]) -> bool:
    return snapshot(browser, a, steps) != snapshot(browser, b, steps)


def apply_one(text: str, d: dict) -> str | None:
    for p in d["patches"]:
        if text.count(p["search"]) != 1:
            return None
        text = text.replace(p["search"], p["replace"], 1)
    return text


def _is_hard(browser, board: Path) -> bool:
    from evaluation import hardness
    return hardness.check(board, browser)["hard"]


def build_variant(browser, folder: Path, spec: dict, clean: str) -> dict:
    """결함마다 걸러 받고, 받은 결함만으로 변형판을 만듭니다. 결과에는 결함 내용을 넣지 않습니다(사유 분류만)."""
    work = folder / "work"
    work.mkdir(parents=True, exist_ok=True)
    clean_p = work / "clean.html"
    clean_p.write_text(clean, encoding="utf-8")
    verdicts, kept = [], []
    for d in spec["defects"]:
        t = int(d.get("type") or 0)
        d["group"] = GROUP_OF.get(t, "유형표 밖")
        d["layer"] = "2층" if t in LAYER2 else ("1층" if t in GROUP_OF else "미정(사람)")
        d["area"] = area_of(clean, d)   # v1 기능 / v2 기능(합격 기준 ①을 나눠 셈, D-107)
        v = {"defect_id": d["defect_id"], "type": t, "group": d["group"], "layer": d["layer"], "severity": d.get("severity"), "area": d["area"]}
        # 고친 판 v2로 바뀐 뒤(D-56): 옛 고친 판 기준 명세가 v2에 안 들어가면 3방향 합치기로 옮김(내용은 찍지 않음)
        from evaluation import rebase
        moved = rebase.rebase_defect(d, clean)
        if moved is not None and moved is not d:
            d["patches_v1"], d["patches"], d["rebased"] = d["patches"], moved["patches"], moved["rebased"]
        v["rebased"] = "rebased" in d  # v2로 옮겨졌는지(수만 셈)
        single = apply_one(clean, d)
        steps, dropped = validate_charter({"steps": d.get("observe", {}).get("steps", [])})
        if single is None:
            v["status"] = "반려: 찾을 글이 정상판에 정확히 한 번 나오지 않음"
        elif hint_check(clean, single):
            v["status"] = "반려: 힌트 검사(주석·힌트 이름)"
        elif dropped or not steps:
            v["status"] = "반려: 관측 절차에 목록 밖 동작"
        else:
            sp = work / f"{d['defect_id']}_only.html"
            sp.write_text(single, encoding="utf-8")
            if not differs(browser, sp, CLEAN, steps):
                v["status"] = "반려: 그 결함만 넣어도 정상판과 차이가 안 보임"
            elif differs(browser, CLEAN, clean_p, steps):
                v["status"] = "반려: 정상판 관측이 흔들림"
            elif spec.get("hard") and not _is_hard(browser, sp):
                v["status"] = "반려: 쉬움(지금 방식으로 보임)"
            else:
                v["status"] = "받음(1차)"
                if spec.get("hard"):
                    d["hard"] = d.get("hard") or "갈래 없음"
                kept.append((d, steps))
        verdicts.append(v)
    # 받은 결함끼리 겹치는지: 차례로 넣어 보고, 같은 글을 건드려 함께 넣을 수 없으면 뒤의 것을 반려
    text, together = clean, []
    for d, steps in kept:
        nxt = apply_one(text, d)
        if nxt is None:
            next(x for x in verdicts if x["defect_id"] == d["defect_id"])["status"] = "반려: 다른 결함과 같은 곳을 바꿈"
            continue
        text, together = nxt, together + [(d, steps)]
    full = folder / "virtual-controller.html"
    full.write_text(text, encoding="utf-8")
    # 다른 결함에 가려지지 않는지: 전체 vs 그 결함만 뺀 판
    for d, steps in together:
        minus = clean
        for o, _ in together:
            if o is not d:
                minus = apply_one(minus, o)
        mp = work / f"{d['defect_id']}_minus.html"
        mp.write_text(minus, encoding="utf-8")
        vv = next(x for x in verdicts if x["defect_id"] == d["defect_id"])
        vv["status"] = "받음" if differs(browser, full, mp, steps) else "반려: 다른 결함에 가려져 차이가 안 보임"
    accepted = [d for d, _ in together if next(x for x in verdicts if x["defect_id"] == d["defect_id"])["status"] == "받음"]
    if len(accepted) != len(together):  # 가려진 결함을 빼고 다시 만듦
        text = clean
        for d in accepted:
            text = apply_one(text, d)
        full.write_text(text, encoding="utf-8")
    # 출제 모델도 남김(2026-12-13 D-145: 빠지면 merge_bank가 모두 기본 모델로 적어 출제 모델별 표가 한 줄뿐이었음)
    spec_out = {"variant_id": spec["variant_id"], "defects": accepted, "author_model": spec.get("author_model")}
    (folder / "spec.json").write_text(json.dumps(spec_out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    proof = {"variant_id": spec["variant_id"], "variant_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest().upper(),
             "proofs": [{"defect_id": d["defect_id"], "observable": True} for d in accepted], "verdicts": verdicts}
    (folder / "proof.json").write_text(json.dumps(proof, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return proof


def build_all(only: list[Path] | None = None) -> dict:
    """only를 주면 그 출제 결과의 변형판만 만듭니다(이미 봉인한 변형판은 그대로). 정답표·해시 목록은 전체로 다시 씁니다."""
    files = only if only is not None else sorted(SEALED.glob("author_output_*.json"))
    raw = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    clean = CLEAN.read_text(encoding="utf-8")
    summary = {"variants": [], "by_group": Counter(), "by_layer": Counter(), "by_status": Counter(), "by_severity": Counter()}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for out in raw:
            for spec in out["variants"]:
                if str(spec.get("variant_id", "")).startswith("HV-"):
                    spec["hard"] = True
                # 출제 모델(이 칸이 생기기 전 출제는 모두 기본 모델로 냈음: 그때 코드에 모델을 바꾸는 길이 없었음)
                spec["author_model"] = out.get("author_model") or claude_runner.DEFAULT_MODEL
                folder = SEALED / spec["variant_id"]
                folder.mkdir(parents=True, exist_ok=True)
                proof = build_variant(browser, folder, spec, clean)
                acc = [v for v in proof["verdicts"] if v["status"] == "받음"]
                summary["variants"].append({"variant_id": spec["variant_id"], "offered": len(proof["verdicts"]), "accepted": len(acc)})
                for v in proof["verdicts"]:
                    summary["by_status"][v["status"].split(":")[0] if v["status"] == "받음" else v["status"]] += 1
                for v in acc:
                    summary["by_group"][v["group"]] += 1
                    summary["by_layer"][v["layer"]] += 1
                    summary["by_severity"][v["severity"]] += 1
        browser.close()
    # 탐색할 판만 둔 targets/에 새 변형판을 더하고 그 해시 목록을 다시 씀(정답·정상판 사본은 넣지 않음)
    tdir = SEALED / "targets"
    for v in summary["variants"]:
        src = SEALED / v["variant_id"] / "virtual-controller.html"
        if src.exists():
            (tdir / v["variant_id"]).mkdir(parents=True, exist_ok=True)
            (tdir / v["variant_id"] / "virtual-controller.html").write_bytes(src.read_bytes())
    tman = {f.relative_to(SEALED).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest().upper()
            for f in sorted(tdir.glob("[EH]V-*/virtual-controller.html"))}
    (tdir / "MANIFEST.json").write_text(json.dumps(tman, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    answer = []
    for f in sorted(SEALED.glob("[EH]V-*/spec.json")):
        answer += [{**d, "variant_id": json.loads(f.read_text(encoding="utf-8"))["variant_id"]} for d in
                   json.loads(f.read_text(encoding="utf-8"))["defects"]]
    (SEALED / "answer_key.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    manifest = {f.relative_to(SEALED).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest().upper()
                for f in sorted(SEALED.rglob("*")) if f.is_file() and "work" not in f.parts}
    (SEALED / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    summary = {k: (dict(v) if isinstance(v, Counter) else v) for k, v in summary.items()}
    summary["total_accepted"] = len(answer)
    summary["manifest_sha256"] = hashlib.sha256((SEALED / "MANIFEST.json").read_bytes()).hexdigest().upper()
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["make", "build", "extra", "hard", "refill"])
    ap.add_argument("--author-model", default=claude_runner.DEFAULT_MODEL, help="출제자 모델(extra·hard·refill)")
    a = ap.parse_args(argv)
    SEALED.mkdir(exist_ok=True)
    calls = []
    if a.cmd == "make":
        for n, part in enumerate(PARTS, 1):
            out, c = call_author(part, part.get("model", claude_runner.DEFAULT_MODEL))   # v2는 호출마다 출제 모델을 섞음
            calls += c
            if not out:
                print(f"출제 {n}번째 호출: 결과 없음(형식 오류)")
                continue
            (SEALED / f"author_output_{n}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"출제 {n}번째 호출: 변형판 {len(out.get('variants', []))}개, 결함 {sum(len(v['defects']) for v in out.get('variants', []))}개 받음(내용은 봉인)")
        (SEALED / "author_calls.json").write_text(json.dumps(calls, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    only = None
    if a.cmd in ("extra", "hard", "refill"):
        n = len(list(SEALED.glob("author_output_*.json"))) + 1
        part = {"extra": EXTRA, "hard": HARD}.get(a.cmd) or refill_part()
        if a.cmd == "refill":
            print(f"다시 출제할 몫: 묶음별 {part['groups']} · 판 {part['variants']}")
        print(f"출제 모델: {a.author_model}")
        out, c = call_author(part, a.author_model)
        calls += c
        if not out:
            print("추가 출제: 결과 없음(형식 오류)")
            return 1
        f = SEALED / f"author_output_{n}.json"
        f.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (SEALED / f"author_calls_{n}.json").write_text(json.dumps(calls, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"추가 출제: 변형판 {len(out.get('variants', []))}개, 결함 {sum(len(v['defects']) for v in out.get('variants', []))}개 받음(내용은 봉인)")
        only = [f]
    s = build_all(only)
    cost = sum(c.get("total_cost_usd") or 0 for c in calls)
    print(json.dumps({k: v for k, v in s.items() if k != "variants"}, ensure_ascii=False))
    print("변형판별 받은 수:", ", ".join(f"{v['variant_id']} {v['accepted']}/{v['offered']}" for v in s["variants"]))
    if calls:
        print(f"AI 호출 {len(calls)}회(API 환산 약 ${cost:.3f}, 실제 청구 아님)")
    (SEALED / {"extra": "summary_extra.json", "hard": "summary_hard.json", "refill": "summary_refill.json"}.get(a.cmd, "summary.json")).write_text(
        json.dumps({**s, "calls": calls}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
