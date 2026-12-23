"""새 버전에 새로 생기거나 없어진 버튼·입력칸을 알려 줍니다(v2 계열 화면, AI 없음).

탐색은 등록된 동작만 누릅니다. 새 버튼은 코드도 AI도 못 누르므로, 사람이 알아채고 동작을 등록해야 합니다.
아는 목록 고치기: python -m hunter.buttons target/v3_base/virtual-controller.html     (rules/v2/아는_버튼.json을 다시 씀)
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from hunter import engine

ROOT = Path(__file__).resolve().parents[1]
KNOWN = ROOT / "rules" / "v2" / "아는_버튼.json"
# 이름표 = 자기 id, 없으면 가장 가까운 상위 id + 태그 + 글자. 숫자는 N으로(장비 16대의 카드가 한 이름이 되게). 개수도 셈(+10분 옆에 +30분이 생기면 이름은 같아도 개수가 늚)
JS = r"""() => {
  const name = (s) => (s || '').trim().replace(/\s+/g, ' ').slice(0, 24).replace(/[0-9]+/g, 'N'), out = {};
  for (const e of document.querySelectorAll('button, input, select, textarea, a[href], [onclick], [role=button]')) {
    if (!e.getClientRects().length) continue;
    const up = e.id ? null : e.parentElement && e.parentElement.closest('[id]');
    const n = e.id ? '#' + name(e.id) : (up ? '#' + name(up.id) + ' ' : '') + e.tagName.toLowerCase() + ':' + name(e.innerText || e.getAttribute('aria-label') || e.title || e.type);
    out[n] = (out[n] || 0) + 1;
  }
  return out;
}"""


def look(browser, target: Path) -> dict[str, int]:
    """처음 화면과, 위쪽 탭으로 여는 팝업마다 보이는 조작 요소의 {이름: 가장 많이 보인 개수}."""
    v = engine.open_vccs(browser, target)
    try:
        # 그룹·예약이 하나는 있어야 목록 안의 버튼(삭제·켜기)도 보임
        for s in ({"name": "group_create", "args": {"name": "가", "dev_ids": [1]}},
                  {"name": "schedule_create", "args": {"name": "나", "days": [1], "time_": "09:00", "target": "ALL", "set_": {"setTemp": 24}, "dev_ids": []}}):
            if not (r := v.run(s))["ok"]:
                raise RuntimeError(f"{s['name']}을 못 누름: {r.get('error')}")
        seen = Counter(v.page.evaluate(JS))
        for tab in v.page.evaluate("() => [...document.querySelectorAll('[id^=v2-tab-]')].map((e) => e.id)"):
            v._modal(tab)
            seen |= Counter(v.page.evaluate(JS))   # 이름마다 큰 쪽
            v._close_modals()
        return dict(sorted(seen.items()))
    finally:
        v.close()


def changed(browser, target: Path) -> dict:
    now, known = Counter(look(browser, target)), Counter(json.loads(KNOWN.read_text(encoding="utf-8"))["버튼"])
    return {"새로 생김": sorted(now - known), "없어짐": sorted(known - now)}


def write(run_dir: Path, target: Path, log=print) -> dict:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        res = changed(browser, target)
        browser.close()
    (Path(run_dir) / "버튼.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log(f"  화면의 버튼: 새로 생김 {len(res['새로 생김'])}개 · 없어짐 {len(res['없어짐'])}개"
        + (f" → 새 버튼은 아직 아무도 못 누름, 동작 등록 필요: {', '.join(res['새로 생김'][:5])}" if res["새로 생김"] else ""))
    return res


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p_:
        b_ = p_.chromium.launch()
        names = look(b_, Path(sys.argv[1]).resolve())
        b_.close()
    KNOWN.write_text(json.dumps({"본 화면": sys.argv[1].replace("\\", "/"), "버튼": names}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"아는 버튼 {len(names)}개를 {KNOWN.name}에 씀")
