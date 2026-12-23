"""v2 페이지(target/v2_base/virtual-controller.html) 조작과 상태 읽기 — v1 Vccs를 이어 받아 v2 동작만 더함(2026-12-01, D-103 뒤).

- 사용자 동작은 화면 버튼을 누릅니다(그룹·예약·현황판·거르기·이력). API 동작은 페이지 안 API로 보냅니다(다른 프로그램이 부르는 것과 같은 길).
- 현실을 흉내 내는 시험 도구(현장 리모컨·실내 온도·재부팅·응답 없음·시계)는 준비 동작(kind setup)이며 도구 자체는 판정하지 않습니다(D-96).
  장비 수 바꾸기·성능 측정·초기화는 동작 목록에 넣지 않습니다(D-96).
- 판정 시점(REQ-UI-001): 동작 뒤 '처리 중'이 모두 끝나고 화면 갱신 표시가 꺼질 때까지 기다린 뒤 읽습니다(최대 2.5초).
  적용·일괄·API 제어처럼 명령을 보내는 동작은 보낸 직후 상태(mid)도 따로 읽습니다(지연 반영 REQ-CMD-001 판정용).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from hunter.vccs import EVENT_RECORDER, ACTIONS, FANS, MODES, READ_V1, ActionError, Vccs

SETTLE_MS = 2500
SEND_ACTIONS = {"apply", "apply_nowait", "quick_power", "building_off", "api"}   # 보낸 직후 상태도 읽는 동작
NO_SETTLE = {"apply_nowait"}   # 처리 중에 다음 동작을 하려고 기다리지 않는 동작(REQ-CMD-002·005·006 시험용)

READ_V2 = r"""() => {
  const V = window.__v2; if (!V) return null;
  const tc = (sel) => [...document.querySelectorAll(sel)].map(e => e.textContent.replace(/\s+/g, ' ').trim());
  const op = {};
  const head = [...document.querySelectorAll('#v2-op thead th')].slice(1).map(t => t.textContent.trim());
  [...document.querySelectorAll('#v2-op tbody tr')].forEach(tr => {
    const cells = [...tr.children]; const label = (cells[0] || {}).textContent?.trim();
    if (!label || label === '일괄') return;
    op[label] = Object.fromEntries(cells.slice(1).map((c, i) => [head[i], Number(c.textContent.trim())]));
  });
  const vis = [...document.querySelectorAll('[id^=device-card-]')].filter(c => c.style.display !== 'none').map(c => Number(c.id.split('-').pop()));
  return {
    internal: {
      processing: [...V.processing].sort((a, b) => a - b), no_response: [...V.noResp].sort((a, b) => a - b),
      rebooting: [...V.rebooting].sort((a, b) => a - b), groups: JSON.parse(JSON.stringify(V.groups)),
      schedules: JSON.parse(JSON.stringify(V.schedules)), history_len: V.history.length,
      history_tail: V.history.slice(-40), clock: { day: V.day, minute: V.clock }, state_filter: V.stateFilter || '',
      render_pending: !!V.renderPending,
      fail_set: [...(V.failIds || [])].sort((a, b) => a - b),   // 시험 도구로 '응답 없음'을 걸어 둔 장비(칸 세기용, 2026-12-03)
      edited_n: typeof editedFields !== 'undefined' ? editedFields.size : null,   // 패널 버튼을 눌러 둔 항목 수(편집 중 해석이 애매한 경우를 가림, 2026-12-03)
      edited: typeof editedFields !== 'undefined' ? [...editedFields].sort() : null,   // 눌러 둔 항목 이름(편집 중 = v1 적용 판단과 같게 셈, 2026-12-05 U-14)
    },
    // 명령 기록과 읽은 시각: 판정이 '읽는 순간'에 흔들리지 않게 씀(2026-12-01). 매번 달라지므로 internal 밖에 둠(무반응 단서 비교에서 빠짐)
    timing: { now: performance.now(),
      jobs: (V.jobLog || []).slice(-60).map(j => ({ id: j.id, seq: j.seq, sent: j.sentAt, done: j.doneAt == null ? null : j.doneAt, result: j.result,
        set: j.keys && j.after ? Object.fromEntries(j.keys.map(k => [k, j.after[k]])) : null })),   // 요청값(바꿀 항목만): 기다리지 않은 적용이 뒤 단계에서 끝날 때 맞는 값으로 바뀌었나 보려고(12-22)
      reboots: (V.rebootLog || []).slice(-30).map(r => ({ id: r.id, start: r.start, end: r.end })),
      gw: (V.gwLog || []).slice(-20), render_max: V.renderMax || 0 },
    screen: {
      op_table: op, op_columns: head, filter_note: (document.getElementById('v2-filter-note') || {}).hidden === false ? document.getElementById('v2-filter-note').textContent.trim() : '',
      panel_note: (document.getElementById('v2-panel-note') || {}).textContent || '', visible_cards: vis,
      // 예약 목록은 켬·끔 체크도 읽음(2026-12-08 리허설: 예약을 껐는데 AI가 '목록 그대로'로 오해)
      today_list: tc('#v2-today li'), schedule_list: [...document.querySelectorAll('#v2-sch-list tr')].map(e => { const c = e.querySelector('input[type=checkbox]'); return e.textContent.replace(/\s+/g, ' ').trim() + (c ? (c.checked ? ' [켬]' : ' [꺼 둠]') : ''); }), group_list: tc('#v2-group-list tr'),
      selinfo: (document.getElementById('v2-selinfo') || {}).textContent || '',
      group_tags: Object.fromEntries([...document.querySelectorAll('[id^=device-card-]')].map(c => [Number(c.id.split('-').pop()), (c.querySelector('.v2-grp') || {}).textContent || null])),
      badges: Object.fromEntries([...document.querySelectorAll('[id^=device-card-]')].map(c => [Number(c.id.split('-').pop()), [...c.querySelectorAll('.v2-badge')].map(b => b.textContent.trim())])),
    },
  };
}"""


# 창 다시 쓰기(2026-12-03, 전체 검수 B1): 시험마다 새 창을 열면 실행 시간의 절반이 창 열기였음(640초 중 330초).
# 창을 남겨 두고, 다음 시험 때 '새 문서 시작 순간 저장소를 비우라'는 표시를 붙여 다시 불러옴 → 새 창과 같은 처음 상태
# (페이지는 닫힐 때 저장하므로, 지우는 일은 새 문서가 시작될 때 함). 두 방식·재현·채점 모두 똑같이 씀
_POOL: dict = {}
RESET_JS = ("if (window.name === '__p3_reset__') { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} "
            "window.name = ''; }")


class VccsV2(Vccs):
    """v2 판. 동작 목록 ACTIONS_V2."""

    last_api: dict | None = None
    _pooled: bool = False

    def open(self) -> "VccsV2":
        key = (id(self.browser), str(Path(self.target_html).resolve()))
        slot = _POOL.get(key)
        busy = slot is not None and slot["owner"] is not None and slot["owner"].page is not None
        if slot is not None and not busy:
            try:
                if slot["page"].is_closed():
                    raise RuntimeError("창이 닫힘")
                slot["owner"] = self
                pg = slot["page"]
                pg.evaluate("() => { window.name = '__p3_reset__'; }")
                pg.reload(wait_until="domcontentloaded")
                pg.wait_for_selector("#device-card-1", timeout=8000)
                if pg.evaluate("() => localStorage.length") != 0:
                    raise RuntimeError("저장소가 비지 않음")
                self._ctx, self.page, self._pooled, self._last = slot["ctx"], pg, True, None
                return self
            except Exception:  # noqa: BLE001 — 다시 쓰기에 실패하면 버리고 새 창
                try:
                    slot["ctx"].close()
                except Exception:  # noqa: BLE001
                    pass
                _POOL.pop(key, None)
                slot = None
        if busy:   # 같은 판을 동시에 연 경우(드묾): 다시 쓰지 않는 새 창
            self._pooled = False
            return super().open()
        self.close()
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        slot = {"ctx": ctx, "page": None, "owner": self}
        try:
            pg = ctx.new_page()
            if self.block_external:
                pg.route("**/*", lambda r: slot["owner"]._route(r))
            pg.add_init_script(RESET_JS)
            pg.add_init_script(EVENT_RECORDER)
            pg.on("pageerror", lambda e: slot["owner"].page_errors.append(str(e)[:300]))
            pg.goto(Path(self.target_html).resolve().as_uri(), wait_until="domcontentloaded")
            pg.wait_for_selector("#device-card-1")
        except Exception:
            ctx.close()
            raise
        slot["page"] = pg
        _POOL[key] = slot
        self._ctx, self.page, self._pooled, self._last = ctx, pg, True, None
        return self

    def close(self) -> None:
        if self._pooled:   # 창은 남겨 두고(다음 시험이 다시 씀) 이 조작기만 놓음
            for sl in _POOL.values():
                if sl["owner"] is self:
                    sl["owner"] = None
            self.page, self._ctx, self._pooled = None, None, False
            return
        super().close()

    # ── 판정 시점 ──
    def refresh(self) -> None:
        """새로고침. 누르기 바로 전의 처리 중 장비와 그 값을 남김(R-PERSIST-001-V2-CMD: 처리 중 새로고침이면 그 명령은 취소, 2026-12-03)."""
        try:
            self.last_refresh = self._p().evaluate(
                "() => window.__v2 ? { busy: [...__v2.processing], vals: Object.fromEntries([...__v2.processing].map(id => { "
                "const d = devices.find(x => x.id === id); return [id, d ? [d.status, d.mode, d.setTemp, d.fanSpeed, !!d.locked] : null]; })) } : null")
        except PlaywrightError:
            self.last_refresh = None
        super().refresh()

    def settle(self, max_ms: int = SETTLE_MS) -> bool:
        """처리 중 장비가 없고 화면 갱신 표시가 꺼질 때까지 기다림. 다 기다리면 True."""
        p, t = self._p(), time.time()
        while (time.time() - t) * 1000 < max_ms:
            busy = p.evaluate("() => !!window.__v2 && (__v2.processing.size > 0 || !!__v2.renderPending)")
            if not busy:
                return True
            p.wait_for_timeout(50)
        return False

    def read_state(self) -> dict:
        # v1·v2 상태를 한 번의 evaluate 안에서 읽음(페이지 스크립트는 한 줄로 돌아 그 사이에 명령 타이머가 끼지 못함).
        # 2026-12-05 결함 없는 판 씨앗 3: 두 번에 나눠 읽을 때 그 사이에 명령이 끝나, 장비 값(앞 읽기)은 '정지'인데 현황판(뒤 읽기)은
        # '운전 1'로 서로 다른 순간의 값이 되어 잘못된 신고(재현 0/2)가 났음
        both = self._p().evaluate("() => { const a = (" + READ_V1 + ")(); const b = (" + READ_V2 + ")(); return {a, b}; }")
        s, v2 = both["a"], both["b"]
        if v2:
            s["internal"]["v2"] = v2["internal"]
            s["screen"]["v2"] = v2["screen"]
            s["timing"] = v2["timing"]
        return s

    def _modal(self, tab: str) -> None:
        self._require_drawer_closed()
        self._click(f"#{tab}")

    def _close_modals(self) -> None:
        self._p().keyboard.press("Escape")

    # ── 그룹(사용자 동작) ──
    def group_create(self, name: str, dev_ids: list[int]) -> None:
        self._modal("v2-tab-group")
        try:
            p = self._p()
            p.evaluate("() => v2CheckGroupDevs([])")
            for i in dev_ids:
                self._click(f"#v2-group-devs input[value='{int(i)}']")
            p.fill("#v2-group-name", str(name))
            self._click("#v2-group-save")
        finally:
            self._close_modals()

    def group_delete(self, name: str) -> None:
        self._modal("v2-tab-group")
        try:
            row = self._p().locator("#v2-group-list tr", has_text=str(name)).first
            try:
                row.locator("button", has_text="삭제").click(timeout=3000)
            except PlaywrightError as e:
                raise ActionError(f"못 누름: 그룹 {name} 삭제 ({str(e).splitlines()[0][:80]})") from None
        finally:
            self._close_modals()

    # ── 현황판(사용자 동작) ──
    def pick_state(self, key: str, state: str) -> None:
        self._modal("v2-tab-status")
        try:
            self._click(f"#v2-op [data-cell='{key}:{state}']")
        finally:
            self._close_modals()

    def quick_power(self, key: str, on: bool) -> None:
        if key == "ALL" and not on:
            raise ActionError("건물 전체 끄기는 building_off 동작으로")
        self._modal("v2-tab-status")
        try:
            self._click(f"#v2-op [data-quick='{key}:{'on' if on else 'off'}']")
        finally:
            self._close_modals()

    def building_off(self) -> None:
        self._modal("v2-tab-status")
        try:
            self._click("#v2-op [data-quick='ALL:off']")
            self._click("#v2-op [data-quick='ALL:off']")   # 3초 안에 두 번
        finally:
            self._close_modals()

    def state_filter(self, value: str) -> None:
        self._require_drawer_closed()
        try:
            self._p().select_option("#v2-state-filter", value, timeout=3000)
        except PlaywrightError as e:
            raise ActionError(f"못 고름: 상태 거르기 {value} ({str(e).splitlines()[0][:80]})") from None

    # ── 예약(사용자 동작) ──
    def schedule_create(self, name: str, days: list[int], time_: str, target: str, set_: dict, dev_ids: list[int] | None = None) -> None:
        """target: ALL · G:이름 · DEV(dev_ids). set_: 전원·모드·설정 온도·풍량·잠금 중 고른 것(화면 단위로 입력)."""
        self._modal("v2-tab-schedule")
        try:
            p = self._p()
            p.fill("#v2-sch-name", str(name))
            for d in range(7):
                p.set_checked(f"#v2-sch-days input[value='{d}']", d in days)
            p.fill("#v2-sch-time", time_)
            p.select_option("#v2-sch-target", target if target != "DEV" else "DEV")
            if target == "DEV":
                # 앞 예약에서 체크한 칸이 남아 있으므로 먼저 모두 풂(사람도 지금 체크를 보고 고름). 2026-12-01 결함 없는 판 대어 보기가 찾음
                p.evaluate("() => document.querySelectorAll('#v2-sch-devs input:checked').forEach(x => { x.checked = false; })")
                for i in dev_ids or []:
                    self._click(f"#v2-sch-devs input[value='{int(i)}']")
            p.select_option("#v2-sch-power", set_.get("status", ""))
            p.select_option("#v2-sch-mode", set_.get("mode", ""))
            p.fill("#v2-sch-temp", "" if "setTemp" not in set_ else str(set_["setTemp"]))
            p.select_option("#v2-sch-fan", set_.get("fanSpeed", ""))
            p.select_option("#v2-sch-lock", "" if "locked" not in set_ else ("true" if set_["locked"] else "false"))
            self._click("#v2-sch-add")
        except PlaywrightError as e:
            raise ActionError(f"예약 입력 못 함 ({str(e).splitlines()[0][:100]})") from None
        finally:
            self._close_modals()

    def _sch_row(self, no: int):
        return self._p().locator("#v2-sch-list tr", has=self._p().locator(f"td:first-child:text-is('{int(no)}')")).first

    def schedule_toggle(self, no: int) -> None:
        self._modal("v2-tab-schedule")
        try:
            self._sch_row(no).locator("input[type=checkbox]").click(timeout=3000)
        except PlaywrightError as e:
            raise ActionError(f"못 누름: 예약 {no} 켜기/끄기 ({str(e).splitlines()[0][:80]})") from None
        finally:
            self._close_modals()

    def schedule_delete(self, no: int) -> None:
        self._modal("v2-tab-schedule")
        try:
            self._sch_row(no).locator("button", has_text="삭제").click(timeout=3000)
        except PlaywrightError as e:
            raise ActionError(f"못 누름: 예약 {no} 삭제 ({str(e).splitlines()[0][:80]})") from None
        finally:
            self._close_modals()

    # ── API(다른 프로그램이 부르는 길) ──
    def api(self, method: str, path: str, body: dict | None = None, role: str | None = None) -> None:
        r = self._p().evaluate("([m, p, b, r]) => v2Api(m, p, b === null ? undefined : b, r || undefined)",
                               [method, path, body, role])
        self.last_api = {"method": method, "path": path, "body": body, "role": role, "status": r.get("status"), "response": r.get("body")}

    # ── 현실 흉내 시험 도구(준비 동작) ──
    def local_temp(self, dev_id: int, delta: int) -> None:
        self._p().evaluate("([i, d]) => v2LocalTemp(d, i)", [int(dev_id), int(delta)])

    def local_power(self, dev_id: int, on: bool) -> None:
        self._p().evaluate("([i, o]) => v2LocalPower(o, i)", [int(dev_id), bool(on)])

    def room_temp(self, dev_id: int, delta: int) -> None:
        self._p().evaluate("([i, d]) => v2RoomTemp(d, i)", [int(dev_id), int(delta)])

    def reboot(self, dev_id: int) -> None:
        self._p().evaluate("(i) => v2Reboot(i)", int(dev_id))

    def set_fail(self, dev_id: int, on: bool) -> None:
        self._p().evaluate("([i, o]) => v2SetFail(o, i)", [int(dev_id), bool(on)])

    def clock_advance(self, minutes: int) -> None:
        self._p().evaluate("(m) => v2Advance(m)", int(minutes))

    def clock_set(self, day: int, time_: str) -> None:
        self._p().evaluate("([d, t]) => { document.getElementById('v2-set-day').value = String(d); document.getElementById('v2-set-time').value = t; v2SetClock(); }",
                           [int(day), time_])

    def hist_filter(self, type_: str, device: str) -> None:
        """이력 팝업에서 종류·장비로 거름(읽기만, 사용자 동작)."""
        self._modal("v2-tab-history")
        try:
            p = self._p()
            p.select_option("#v2-hist-filter", type_)
            p.select_option("#v2-hist-dev", device)
            self.last_hist = p.evaluate("() => [...document.querySelectorAll('#v2-hist-list tr')].map(r => [...r.children].map(c => c.textContent.trim()))")
        except PlaywrightError as e:
            raise ActionError(f"못 고름: 이력 거르기 ({str(e).splitlines()[0][:80]})") from None
        finally:
            self._close_modals()

    def wait(self, ms: int) -> None:
        """시간 흐름(재부팅 2초 등)을 기다림. 준비 동작."""
        self._p().wait_for_timeout(min(int(ms), 3000))


def _run_v2(self: VccsV2, action: dict, step_id: str = "E-TEST-0000") -> dict:
    """v1 run과 같되, 명령을 보내는 동작은 '보낸 직후' 상태(mid)를 읽고, 처리 중이 끝날 때까지 기다린 다음 최종 상태를 읽음."""
    self.last_api = None
    name = action["name"]
    spec = ACTIONS_V2.get(name)
    if spec is None:
        return {"id": step_id, "action": action, "kind": None, "ok": False, "error": f"동작 목록에 없음: {name}", "state": None}
    n_events = len(self.events())
    n_errors = len(self.page_errors)
    before = self._last if self._last is not None else self.read_state()
    t0 = time.time()
    mid = None
    try:
        getattr(self, spec["method"])(**action.get("args", {}))
        ok, err = True, None
        if name in SEND_ACTIONS:
            mid = self.read_state()
    except ActionError as e:
        ok, err = False, str(e)
    except PlaywrightError as e:
        ok, err = True, None
        self.page_errors.append(("(준비 동작 중) " if spec["kind"] == "setup" else "(사용자 동작 중 화면 오류) ") + str(e).splitlines()[0][:280])
    settled = True if name in NO_SETTLE else self.settle()
    if self.last_api and self.last_api.get("status") == 202 and isinstance(self.last_api.get("response"), dict) and self.last_api["response"].get("commandId"):
        try:
            self.last_api["command_after"] = self._p().evaluate("(id) => v2Api('GET', '/api/commands/' + id).then(r => r.body)", self.last_api["response"]["commandId"])
        except PlaywrightError:
            pass
    broken = False
    try:
        after = self.read_state()
    except PlaywrightError as e:
        self.page_errors.append("(화면 상태를 읽을 수 없음) " + str(e).splitlines()[0][:240])
        after, broken = before, True
    self._last = after
    rec = {"id": step_id, "action": action, "kind": spec["kind"], "ok": ok, "error": err, "t": round(t0, 3),
           "before": before, "state": after, "toasts": self._events_safe(n_events), "page_errors": self.page_errors[n_errors:],
           "settled": settled}
    if mid is not None:
        rec["mid"] = mid
    if self.last_api is not None:
        rec["api"] = self.last_api
    if name == "hist_filter":
        rec["hist_rows"] = getattr(self, "last_hist", None)
    if name == "refresh":
        rec["refresh_busy"] = getattr(self, "last_refresh", None)
    if broken:
        rec["broken"] = True
    return rec


VccsV2.run = _run_v2

# 동작 목록 v2 = v1 동작 + v2 동작. 장비 번호 1~16, 그룹 이름은 탐색기가 정함.
ACTIONS_V2: dict[str, dict] = dict(ACTIONS)
ACTIONS_V2.update({
    "apply_nowait":    {"method": "apply",           "kind": "user",  "args": {}},
    "group_create":    {"method": "group_create",    "kind": "user",  "args": {"name": "글자 1~12", "dev_ids": "1~16 목록"}},
    "group_delete":    {"method": "group_delete",    "kind": "user",  "args": {"name": "그룹 이름"}},
    "pick_state":      {"method": "pick_state",      "kind": "user",  "args": {"key": "ALL|G:이름|NG", "state": "run|stop|off|err"}},
    "quick_power":     {"method": "quick_power",     "kind": "user",  "args": {"key": "G:이름|NG|ALL(켜기만)", "on": "true|false"}},
    "building_off":    {"method": "building_off",    "kind": "user",  "args": {}},
    "state_filter":    {"method": "state_filter",    "kind": "user",  "args": {"value": "''|run|stop|err|off|locked|busy|noresp"}},
    "schedule_create": {"method": "schedule_create", "kind": "user",  "args": {"name": "글자", "days": "0~6 목록", "time_": "HH:MM", "target": "ALL|G:이름|DEV", "set_": "제어 항목", "dev_ids": "DEV일 때"}},
    "schedule_toggle": {"method": "schedule_toggle", "kind": "user",  "args": {"no": "예약 번호"}},
    "schedule_delete": {"method": "schedule_delete", "kind": "user",  "args": {"no": "예약 번호"}},
    "api":             {"method": "api",             "kind": "user",  "args": {"method": "GET|POST|PATCH|PUT|DELETE", "path": "/api/…", "body": "JSON", "role": "ADMIN|VIEWER"}},
    "local_temp":      {"method": "local_temp",      "kind": "setup", "args": {"dev_id": "1~16", "delta": "-2~2"}},
    "local_power":     {"method": "local_power",     "kind": "setup", "args": {"dev_id": "1~16", "on": "true|false"}},
    "room_temp":       {"method": "room_temp",       "kind": "setup", "args": {"dev_id": "1~16", "delta": "-1|1"}},
    "reboot":          {"method": "reboot",          "kind": "setup", "args": {"dev_id": "1~16"}},
    "set_fail":        {"method": "set_fail",        "kind": "setup", "args": {"dev_id": "1~16", "on": "true|false"}},
    "clock_advance":   {"method": "clock_advance",   "kind": "setup", "args": {"minutes": "1~1500"}},
    "clock_set":       {"method": "clock_set",       "kind": "setup", "args": {"day": "0~6", "time_": "HH:MM"}},
    "hist_filter":     {"method": "hist_filter",     "kind": "user",  "args": {"type_": "''|제어|예약|알람|현장|통신|접속", "device": "''|IDU-00~"}},
    "wait":            {"method": "wait",            "kind": "setup", "args": {"ms": "~3000"}},
})
