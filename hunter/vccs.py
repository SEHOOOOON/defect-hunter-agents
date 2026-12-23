"""가상 중앙제어(virtual-controller.html) 조작과 상태 읽기.

- 사용자 동작은 화면 버튼을 누릅니다. 준비 동작(오류 장비, 게이트웨이, 권한)은 시험 도구 함수를 부릅니다.
- 외부 요청(구글 글꼴 등)은 빈 응답으로 대체합니다(D-21). 실제 시간으로 실행합니다(D-25).
- 눌리지 않거나 전제 조건이 맞지 않으면 ActionError(실행 오류)를 냅니다. 실행 오류는 결함 후보가 아닙니다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Browser, Error as PlaywrightError, Page

CLICK_TIMEOUT_MS = 3000  # 2026-11-28: 1.5초는 컴퓨터가 바쁠 때 정상 클릭도 넘겨 실행 오류가 났음

# 안내가 뜰 때마다 기록하는 화면 변화 기록기. 안내 창은 3초 뒤 사라지므로 놓치지 않게 합니다.
EVENT_RECORDER = r"""
window.__dh_events = [];
document.addEventListener('DOMContentLoaded', () => {
  const t = document.getElementById('global-toast');
  if (!t) return;
  // showToast는 글자를 매번 새로 넣습니다(childList 변화). 같은 글이 다시 떠도 기록합니다(2026-11-28 고침:
  // 전에는 '글자가 바뀔 때만' 기록해서, 같은 안내가 연달아 뜨면 놓쳤음).
  // 한 번의 처리에서 안내가 여러 번 바뀌면 사용자에게 남는 마지막 글자 하나만 기록됩니다.
  new MutationObserver((records) => {
    if (!records.some(r => r.type === 'childList')) return;
    const text = (t.innerText || '').trim();
    if (text) window.__dh_events.push({type: 'toast', text, warn: t.classList.contains('toast-warn'), t: Date.now()});
  }).observe(t, {subtree: true, childList: true, characterData: true});
});
"""

MODES = ("COOL", "HEAT", "FAN", "DRY", "AUTO")
FANS = ("LOW", "MED", "HIGH", "AUTO")


# 상태 읽기 스크립트(화면 + 내부 상태). v2 조작기는 이것과 v2 읽기를 한 번의 evaluate 안에서 이어 돌림(2026-12-05: 나눠 읽으면
# 그 사이에 명령이 끝나 장비 값과 현황판이 서로 다른 순간의 것이 됨)
READ_V1 = """() => {
          const v = window.__vccs;
          const txt = (id) => { const e = document.getElementById(id); return e ? e.innerText.trim() : null; };
          const cards = {}, card_cls = {};
          // 거르기로 숨긴 카드(display:none)의 innerText는 CSS로 가린 글('🔒 잠금'·'통신불가')까지 돌려줌 → 가린 요소를 빼고
          // 카드가 보였다면 보였을 글만 모음(2026-12-20 사용자 결정: 이 착시로 사람이 '진짜'로 판정한 의심이 나왔음)
          const shownText = (c) => {
            if (c.style.display !== 'none') return c.innerText;
            const out = [];
            const walk = (n) => { for (const x of n.childNodes) { if (x.nodeType === 3) out.push(x.textContent); else if (x.nodeType === 1 && getComputedStyle(x).display !== 'none') walk(x); } };
            walk(c); return out.join('');
          };
          for (const d of v.devices) {
            const c = document.getElementById('device-card-' + d.id);
            cards[d.id] = c ? shownText(c).replace(/\\s+/g, ' ').trim() : null;
            card_cls[d.id] = c ? c.className : null;
          }
          const el = (id) => document.getElementById(id);
          const active = (sel) => [...document.querySelectorAll(sel)].filter(b => b.classList.contains('active')).map(b => b.id);
          const sec = el('det-control-section');
          const panel = {
            active: !!sec && sec.style.pointerEvents !== 'none',
            info: txt('det-unit-info'),
            temp_up_disabled: !!el('det-temp-up-btn')?.disabled,
            temp_down_disabled: !!el('det-temp-down-btn')?.disabled,
            limit: txt('det-temp-limit-text'),
            mode: active('[id^=det-mode-]'), fan: active('[id^=det-fan-]'),
            lock: active('#det-lock-on-btn,#det-lock-off-btn'), power: active('#det-power-on-btn,#det-power-off-btn'),
          };
          // 제어 영역(카드·패널·요약·안내)의 보이는 글자: 일반 규칙(영어 문구·깨진 글자) 검사용
          const area = [...document.querySelectorAll('.ac-device-card, #det-control-section, #det-unit-name, #det-unit-info, [id^=overview-], #global-toast')]
            .filter(e => e.offsetParent).map(e => e.innerText).join(' \\n ');
          return {
            internal: {
              devices: v.devices.map(d => ({...d})),
              pending: {...v.pendingState},
              selected: [...v.selectedUnitIds],
              multi: document.getElementById('chk-multi-select')?.checked === true,
              gateway_online: v.isGatewayOnline,
              role: currentUserRole,
              unit: currentTempUnit,
            },
            screen: {
              cards, card_cls, panel, area_text: area,
              panel_unit: txt('det-unit-name'),
              panel_temp: txt('det-temp-display'),
              overview: {run: txt('overview-run-cnt'), stop: txt('overview-stop-cnt'), error: txt('overview-error-cnt')},
              toast_now: txt('global-toast'),
            },
          };
        }"""


class ActionError(Exception):
    """실행 오류: 못 누름, 가려짐, 전제 조건 안 맞음. 결함 후보로 만들지 않습니다."""


@dataclass
class Vccs:
    browser: Browser
    target_html: Path
    block_external: bool = True
    page: Page | None = None
    blocked_requests: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    _last: dict | None = None  # 바로 앞 동작 뒤의 상태(다음 동작의 '이전 상태'로 다시 씀)

    # ── 열기·닫기 ──
    def open(self) -> "Vccs":
        """새 브라우저 창(저장소 비움)에서 판을 엽니다."""
        self.close()
        self._ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        try:
            page = self._ctx.new_page()
            if self.block_external:
                page.route("**/*", self._route)
            page.add_init_script(EVENT_RECORDER)
            page.on("pageerror", lambda e: self.page_errors.append(str(e)[:300]))
            page.goto(Path(self.target_html).resolve().as_uri(), wait_until="domcontentloaded")
            page.wait_for_selector("#device-card-1")
        except Exception:
            self.close()  # 2026-11-29(검수): 열다 만 창을 닫지 않아 실패가 되풀이되면 창이 쌓였음
            raise
        self.page = page
        self._last = None
        return self

    def close(self) -> None:
        ctx = getattr(self, "_ctx", None)
        if ctx is not None:
            ctx.close()
            self._ctx = None
        self.page = None

    def _route(self, route) -> None:
        url = route.request.url
        if url.startswith("file:"):
            route.continue_()
            return
        self.blocked_requests.append(url[:120])
        ctype = "text/css" if "css" in url else "application/octet-stream"
        route.fulfill(status=200, body="", content_type=ctype)

    # ── 전제 조건 ──
    def _p(self) -> Page:
        if self.page is None:
            raise ActionError("판이 열려 있지 않음")
        return self.page

    def _require_drawer_closed(self) -> None:
        if self._p().evaluate("() => document.getElementById('qa-drawer-panel')?.classList.contains('open') === true"):
            raise ActionError("전제 조건 안 맞음: QA Drawer가 열려 있어 제어 버튼이 가려짐")

    def _require_panel_active(self) -> None:
        active = self._p().evaluate(
            "() => { const s = document.getElementById('det-control-section'); return !!s && s.style.pointerEvents !== 'none'; }")
        if not active:
            raise ActionError("전제 조건 안 맞음: 선택된 장비가 없어 제어 패널이 비활성")

    def _click(self, selector: str) -> None:
        try:
            self._p().click(selector, timeout=CLICK_TIMEOUT_MS)
        except PlaywrightError as e:
            raise ActionError(f"못 누름: {selector} ({str(e).splitlines()[0][:120]})") from None

    def _panel_click(self, selector: str) -> None:
        self._require_drawer_closed()
        self._require_panel_active()
        self._click(selector)

    # ── 사용자 동작 (화면) ──
    def select_card(self, dev_id: int) -> None:
        self._require_drawer_closed()
        self._click(f"#device-card-{int(dev_id)} .card-body-split")

    def toggle_multi(self) -> None:
        self._require_drawer_closed()
        self._click("#btn-multi-select-trigger")

    def set_power(self, on: bool) -> None:
        self._panel_click("#det-power-on-btn" if on else "#det-power-off-btn")

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ActionError(f"동작 목록 밖의 모드: {mode}")
        self._panel_click(f"#det-mode-{mode.lower()}")

    def temp_up(self) -> None:
        self._panel_click("#det-temp-up-btn")

    def temp_down(self) -> None:
        self._panel_click("#det-temp-down-btn")

    def set_fan(self, fan: str) -> None:
        if fan not in FANS:
            raise ActionError(f"동작 목록 밖의 풍량: {fan}")
        self._panel_click(f"#det-fan-{fan.lower()}")

    def set_lock(self, on: bool) -> None:
        self._panel_click("#det-lock-on-btn" if on else "#det-lock-off-btn")

    def apply(self) -> None:
        self._panel_click(".btn-apply-cmd")

    def switch_unit(self, unit: str) -> None:
        if unit not in ("C", "F"):
            raise ActionError(f"동작 목록 밖의 단위: {unit}")
        self._require_drawer_closed()
        self._click(f"#unit-{unit.lower()}-btn")

    def refresh(self) -> None:
        p = self._p()
        p.reload(wait_until="domcontentloaded")
        p.wait_for_selector("#device-card-1", timeout=8000)  # 정상이면 1초 안에 뜸. 깨진 판에서 30초씩 버리지 않게(2026-11-29)

    # ── 준비 동작 (시험 도구) ──
    def _require_single_select(self) -> None:
        """오류 주입·해제는 안에서 장비를 선택하므로, 복수 선택 중에는 선택 목록을 바꿔 버립니다."""
        if self._p().evaluate("() => document.getElementById('chk-multi-select')?.checked === true"):
            raise ActionError("전제 조건 안 맞음: 오류 준비 동작은 단일 선택 상태에서만 씀")

    def setup_error(self, dev_id: int, code: str) -> None:
        """그 장비를 선택한 뒤 오류를 넣습니다. 끝나면 그 장비가 선택된 상태입니다."""
        if code not in ("CH05", "CH21"):
            raise ActionError(f"동작 목록 밖의 오류 코드: {code}")
        self._require_single_select()
        self._p().evaluate("([id, code]) => { selectUnit(id); injectSelectedError(code); }", [int(dev_id), code])

    def setup_clear_error(self, dev_id: int) -> None:
        self._require_single_select()
        self._p().evaluate("(id) => { selectUnit(id); clearSelectedError(); }", int(dev_id))

    def setup_gateway(self, online: bool) -> None:
        self._p().evaluate("(on) => setGatewayState(on)", bool(online))

    def setup_role(self, role: str) -> None:
        """화면에 역할 버튼이 없어, 함수 호출 → 오류 무시 → __vccs 역할 값 맞추기로 만듭니다(PLAN 3절)."""
        if role not in ("ADMIN", "VIEWER"):
            raise ActionError(f"동작 목록 밖의 권한: {role}")
        got = self._p().evaluate("""(role) => {
            try { switchUserRole(role); } catch (e) { /* 없는 버튼 때문에 나는 오류는 무시 */ }
            if (window.__vccs) window.__vccs.currentUserRole = currentUserRole;
            return currentUserRole;
        }""", role)
        if got != role:
            raise ActionError(f"권한 준비 실패: {got}")

    # ── 읽기 ──
    def read_state(self) -> dict:
        """동작 직후 화면과 내부 상태를 읽습니다. 화면 시계(#live-clock)는 읽지 않습니다(소음)."""
        return self._p().evaluate(READ_V1)

    def events(self, since: int = 0) -> list[dict]:
        return self._p().evaluate("(n) => window.__dh_events.slice(n)", since)

    # ── 동작 목록으로 실행 ──
    def run(self, action: dict, step_id: str = "E-TEST-0000") -> dict:
        """동작 하나를 실행하고 단계 기록을 돌려줍니다. 실행 오류도 기록으로 남깁니다.

        step_id는 실행기가 'E-R001-0042'처럼 붙입니다(docs/계약/03).
        """
        name, args = action["name"], action.get("args", {})
        spec = ACTIONS.get(name)
        if spec is None:
            return {"id": step_id, "action": action, "kind": None, "ok": False,
                    "error": f"동작 목록에 없음: {name}", "state": None}
        n_events = len(self.events())
        n_errors = len(self.page_errors)
        # 이전 상태 = 바로 앞 동작 뒤의 상태. 가만히 있을 때 바뀌는 것은 화면 시계(읽지 않음)와 3초 뒤 사라지는 안내뿐이라
        # 다시 읽지 않습니다(0단계·1단계 관찰). 판을 막 연 뒤에는 새로 읽습니다.
        before = self._last if self._last is not None else self.read_state()
        t0 = time.time()
        try:
            getattr(self, spec["method"])(**args)
            ok, err = True, None
        except ActionError as e:
            ok, err = False, str(e)
        except PlaywrightError as e:
            ok, err = True, None
            if spec["kind"] != "setup":
                # 사용자 동작 중 화면 쪽 오류(2026-11-29: 새로고침 뒤 첫 화면이 아예 안 떠 기다리기가 시간 초과로 멈췄음).
                # 버튼을 못 찾는 경우는 ActionError(실행 오류)로 따로 오므로, 여기는 제품 화면의 문제로 보고 페이지 오류로 남김
                # → 감지기가 결함 후보로 잡고, 탐색기 자신의 일시적 문제였다면 새 창 재현 2번에서 걸러짐
                self.page_errors.append("(사용자 동작 중 화면 오류) " + str(e).splitlines()[0][:280])
            else:
                # 시험 도구 함수를 부르는 중에 제품 스크립트가 예외를 냄. 동작은 일부만 되었을 수 있습니다.
                # 사용자 동작이 아니므로 결함 후보가 아니라 단서로 남깁니다(AGENTS 4-1). 기록은 계속합니다.
                self.page_errors.append("(준비 동작 중) " + str(e).splitlines()[0][:280])
        broken = False
        try:
            after = self.read_state()
        except PlaywrightError as e:
            # 화면 스크립트가 깨져 상태를 읽을 수 없음(2026-11-29: NaN이 저장된 뒤 새로고침하면 초기화 코드가 멈춰 상태 객체가 없어졌음).
            # 탐색기가 멈추지 않게 앞 상태를 그대로 두고 페이지 오류로 남김 → 사용자 동작이면 감지기가 결함 후보(PAGE-ERROR)로 잡음.
            self.page_errors.append("(화면 상태를 읽을 수 없음) " + str(e).splitlines()[0][:240])
            after, broken = before, True
        self._last = after
        rec = {
            "id": step_id, "action": action, "kind": spec["kind"], "ok": ok, "error": err, "t": round(t0, 3),
            "before": before, "state": after, "toasts": self._events_safe(n_events),
            "page_errors": self.page_errors[n_errors:],
        }
        if broken:
            rec["broken"] = True  # 탐색기는 이 창의 차터를 끝냄(깨진 창에서 더 누르는 것은 뜻이 없음)
        return rec

    def _events_safe(self, since: int) -> list[dict]:
        try:
            return self.events(since)
        except PlaywrightError:
            return []


# 동작 목록 (docs/계약/01_동작목록.md). 탐색 설계관의 차터는 이 이름과 인자만 쓸 수 있습니다.
ACTIONS: dict[str, dict] = {
    "select_card":  {"method": "select_card",  "kind": "user",  "args": {"dev_id": "1~16"}},
    "toggle_multi": {"method": "toggle_multi", "kind": "user",  "args": {}},
    "set_power":    {"method": "set_power",    "kind": "user",  "args": {"on": "true|false"}},
    "set_mode":     {"method": "set_mode",     "kind": "user",  "args": {"mode": "|".join(MODES)}},
    "temp_up":      {"method": "temp_up",      "kind": "user",  "args": {}},
    "temp_down":    {"method": "temp_down",    "kind": "user",  "args": {}},
    "set_fan":      {"method": "set_fan",      "kind": "user",  "args": {"fan": "|".join(FANS)}},
    "set_lock":     {"method": "set_lock",     "kind": "user",  "args": {"on": "true|false"}},
    "apply":        {"method": "apply",        "kind": "user",  "args": {}},
    "switch_unit":  {"method": "switch_unit",  "kind": "user",  "args": {"unit": "C|F"}},
    "refresh":      {"method": "refresh",      "kind": "user",  "args": {}},
    "setup_error":       {"method": "setup_error",       "kind": "setup", "args": {"dev_id": "1~16", "code": "CH05|CH21"}},
    "setup_clear_error": {"method": "setup_clear_error", "kind": "setup", "args": {"dev_id": "1~16"}},
    "setup_gateway":     {"method": "setup_gateway",     "kind": "setup", "args": {"online": "true|false"}},
    "setup_role":        {"method": "setup_role",        "kind": "setup", "args": {"role": "ADMIN|VIEWER"}},
}
