"""실무 숙제 1(PLAN 14-1의 4번) 실험: AI가 **화면만 읽고** 동작 목록 초안을 만들 수 있나.

- 화면 요소 목록: 보이는 누를 수 있는 요소마다 이름표(id, 없으면 가장 가까운 상위 id + 태그 + 글자), 태그, 보이는 글자, 꺼짐 여부,
  속한 구역(가장 가까운 상위 id). **제품 소스와 클릭 처리 코드(onclick 등)는 넣지 않음**(공정성: AI는 화면과 기록만 봄).
- AI(동작 목록 초안관, 도구 없음)가 요구사항과 요소 목록으로 동작 목록 초안을 냄: 사용자 동작 / 시험 도구가 필요한 준비 / 시험 범위 밖.
- 채점(코드): 사람이 쓴 동작 목록(docs/계약/01_동작목록.md, hunter/vccs.py)의 사용자 동작 10개가 초안의 '사용자 동작'에 같은 요소로
  들어 있는지(찾은 비율), 초안의 사용자 동작 중 사람 목록에 없는 요소를 누르는 것의 수(사람이 볼 것).

실행: python tools/action_draft.py inventory        → tools/out/화면요소.json (브라우저만, AI 없음)
      python tools/action_draft.py draft            → AI 1회 → tools/out/동작목록_초안.json
      python tools/action_draft.py score            → tools/out/동작목록_초안_채점.md
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "tools" / "out"
TARGET = ROOT / "target" / "clean_v2" / "virtual-controller.html"
PROMPT = ROOT / "tools" / "prompts" / "action_drafter.md"

INVENTORY_JS = r"""() => {
  const sel = 'button, input, select, textarea, a[href], [onclick], [role=button]';
  const seen = new Set(), out = [];
  for (const e of document.querySelectorAll(sel)) {
    if (!e.getClientRects().length) continue;
    const up = e.parentElement && e.parentElement.closest('[id]');
    const text = (e.innerText || e.value || e.getAttribute('aria-label') || e.title || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    const d = e.id ? '#' + e.id : (up ? '#' + up.id + ' ' : '') + e.tagName.toLowerCase() + ':' + text.slice(0, 24);
    if (seen.has(d)) continue;
    seen.add(d);
    const area = e.closest('[id]') && e.closest('[id]') !== e ? e.closest('[id]').id : (up ? up.id : '');
    out.push({el: d, tag: e.tagName.toLowerCase(), type: e.type || '', text, disabled: !!e.disabled, area});
  }
  return out;
}"""

# 사람이 쓴 사용자 동작 → 그 동작이 누르는 요소(hunter/vccs.py의 선택자를 이름표 꼴로)
TRUTH = {
    "select_card": r"#device-card-\d+",
    "toggle_multi": r"#btn-multi-select-trigger|#chk-multi-select",
    "set_power": r"#det-power-(on|off)-btn",
    "set_mode": r"#det-mode-(cool|heat|fan|dry|auto)",
    "temp_up": r"#det-temp-up-btn",
    "temp_down": r"#det-temp-down-btn",
    "set_fan": r"#det-fan-(low|med|high|auto)",
    "set_lock": r"#det-lock-(on|off)-btn",
    "apply": r"btn-apply-cmd|button:.*적용",
    "switch_unit": r"#unit-[cf]-btn",
}


def inventory() -> list[dict]:
    from playwright.sync_api import sync_playwright

    from hunter.vccs import Vccs
    with sync_playwright() as p:
        b = p.chromium.launch()
        v = Vccs(b, TARGET).open()
        try:
            inv = v.page.evaluate(INVENTORY_JS)
            # 적용 버튼은 장비를 골라야 보이므로 카드 하나를 누른 뒤 한 번 더 모음
            v.run({"name": "select_card", "args": {"dev_id": 1}})
            more = v.page.evaluate(INVENTORY_JS)
        finally:
            v.close()
            b.close()
    seen = {x["el"] for x in inv}
    inv += [x for x in more if x["el"] not in seen]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "화면요소.json").write_text(json.dumps(inv, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"화면 요소 {len(inv)}개 → {(OUT / '화면요소.json').relative_to(ROOT)}")
    return inv


SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["actions"],
    "properties": {"actions": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["name", "kind", "elements", "args", "precondition", "effect", "srs"],
        "properties": {
            "name": {"type": "string"},
            "kind": {"enum": ["사용자 동작", "시험 도구 필요", "시험 범위 밖"]},
            "elements": {"type": "array", "items": {"type": "string"}},
            "args": {"type": "string"},
            "precondition": {"type": "string"},
            "effect": {"type": "string"},
            "srs": {"type": "string"}}}}}}


def draft() -> dict:
    from hunter import claude_runner
    inv = json.loads((OUT / "화면요소.json").read_text(encoding="utf-8"))
    srs = (ROOT / "docs" / "원천" / "01_PRODUCT_SRS.md").read_text(encoding="utf-8")
    text = ("## 화면 요소 목록(보이는 누를 수 있는 요소. el = 이름표)\n\n" +
            "\n".join(json.dumps(x, ensure_ascii=False) for x in inv) + "\n\n## 요구사항(SRS)\n\n" + srs)
    out, log = claude_runner.call("동작 목록 초안관", PROMPT, text, SCHEMA, max_turns=2, timeout_s=900)
    cost = sum(c.get("total_cost_usd") or 0 for c in log["calls"])
    (OUT / "동작목록_초안.json").write_text(json.dumps({"draft": out, "calls": log["calls"]}, ensure_ascii=False, indent=1) + "\n",
                                       encoding="utf-8")
    print(f"초안 {len((out or {}).get('actions', []))}개 · AI 호출 {len(log['calls'])}회(API 환산 약 ${cost:.3f}, 실제 청구 아님)")
    return out or {}


def score() -> dict:
    d = json.loads((OUT / "동작목록_초안.json").read_text(encoding="utf-8"))["draft"] or {"actions": []}
    inv = json.loads((OUT / "화면요소.json").read_text(encoding="utf-8"))
    user = [a for a in d["actions"] if a["kind"] == "사용자 동작"]
    found = {}
    for name, rx in TRUTH.items():
        hit = [a["name"] for a in user if any(re.search(rx, e) for e in a["elements"])]
        found[name] = hit
    truth_rx = re.compile("|".join(f"(?:{r})" for r in TRUTH.values()))
    extra = [(a["name"], [e for e in a["elements"] if not truth_rx.search(e)]) for a in user]
    extra = [(n, es) for n, es in extra if es]
    n_hit = sum(1 for v in found.values() if v)
    L = ["# 동작 목록 초안 채점(실무 숙제 1 실험)", "",
         f"- 화면 요소 {len(inv)}개, AI 초안 동작 {len(d['actions'])}개(사용자 동작 {len(user)} · 시험 도구 필요 "
         f"{sum(1 for a in d['actions'] if a['kind'] == '시험 도구 필요')} · 시험 범위 밖 {sum(1 for a in d['actions'] if a['kind'] == '시험 범위 밖')})",
         f"- **사람이 쓴 사용자 동작 10개 중 초안에 같은 요소로 들어 있는 것 {n_hit}개**", "",
         "| 사람 목록의 동작 | 초안에서 맞는 동작 |", "|---|---|"]
    L += [f"| {k} | {', '.join(v) or '없음'} |" for k, v in found.items()]
    L += ["", "## 초안의 사용자 동작 중 사람 목록에 없는 요소를 누르는 것(사람이 볼 것)", ""]
    L += [f"- {n}: {', '.join(es[:6])}" for n, es in extra] or ["- 없음"]
    L += ["", "## 초안의 '시험 도구 필요'(사람 목록의 준비 동작 4개: 오류 넣기·풀기, 게이트웨이, 권한과 견줌)", ""]
    L += [f"- {a['name']}: {a['precondition'][:80]} / {a['effect'][:80]}" for a in d["actions"] if a["kind"] == "시험 도구 필요"] or ["- 없음"]
    (OUT / "동작목록_초안_채점.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"사람 목록 사용자 동작 10개 중 {n_hit}개 맞음 · 사람 목록에 없는 요소를 누르는 초안 동작 {len(extra)}개 → tools/out/동작목록_초안_채점.md")
    return {"hit": n_hit, "found": found, "extra": extra}


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["inventory"])[0]
    {"inventory": inventory, "draft": draft, "score": score}[cmd]()
