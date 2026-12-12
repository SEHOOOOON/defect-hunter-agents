"""감지기 v2: 승인된 규칙 카드를 단계 기록(동작 전후 상태)에 대어 결함 후보를 찾습니다.

- 규칙마다 '언제(어떤 동작 뒤에) 무엇을 비교하는지'를 코드로 옮겼습니다. 규칙 ID가 곧 근거입니다.
- 1층(P1 기준)은 값만 봅니다. 안내 유무·문구는 2층입니다(D-30).
- 의미 규칙은 판정하지 않고 '의미 관찰'로 모아 3단계 의미 판정관에게 넘깁니다.
- 코드로 옮기지 않은 규칙은 '미지원'으로 돌려주어 몰래 건너뛰지 않습니다.
- 정상판과 비교하지 않습니다(D-22). 기대값은 규칙 카드와 사용자 답(답변.yaml)에서만 옵니다.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMP_MODES = {"COOL", "HEAT", "AUTO"}
FIELDS = ("status", "mode", "setTemp", "fanSpeed", "locked")
ALL_FIELDS = FIELDS + ("currentTemp", "errorCode")
MODE_LABEL = {"COOL": "냉방", "HEAT": "난방", "FAN": "송풍", "DRY": "제습", "AUTO": "자동"}
PANEL_ACTIONS = {"set_power", "set_mode", "temp_up", "temp_down", "set_fan", "set_lock"}
FIELD_RULE = {"status": "R-POWER-001-1", "mode": "R-MODE-001-1", "fanSpeed": "R-FAN-001-1",
              "setTemp": "R-TEMP-001-2", "locked": "R-CONTROL-001-4"}
# R-GEN-001 허용 목록(D-31): 장비명, 단위, 내부 코드값, 오류 코드
GEN001_ALLOW = {"IDU", "C", "F", "COOL", "HEAT", "FAN", "DRY", "AUTO", "LOW", "MED", "HIGH",
                "OPERATION", "STOP", "ERROR", "OFFLINE", "CH",
                "A"}  # 풍량 자동 아이콘 글자(사람 결정 2026-11-28, 결정표 2의 2번)
SEMANTIC = {"R-BATCH-001-2", "R-NOTIFY-001-2", "R-NOTIFY-001-3", "R-POWER-001-2", "R-STATE-001-2", "R-GEN-002"}
# 카드의 운전 상태는 글자 없이 색 구분 클래스로만 보입니다(정상판 관찰). OFFLINE은 R-GATEWAY-001-1에서 봅니다.
STATUS_CLASS = {"OPERATION": "state-run", "STOP": "state-stop", "ERROR": "state-error", "OFFLINE": "state-offline"}


def load_rules(path: Path | None = None, layers: tuple[str, ...] = ("1층", "2층")) -> list[dict]:
    rules = yaml.safe_load((path or ROOT / "rules" / "rule_cards.yaml").read_text(encoding="utf-8"))
    return [r for r in rules if r["approval"] == "승인" and r["layer"] in layers]


def f_of(c: float) -> float:
    return c * 9 / 5 + 32


def jsround(x: float) -> int:
    """JS의 Math.round와 같은 반올림. 숫자가 아닌 값(NaN·무한·None)은 그대로 돌려줌(2026-11-29: 시험 문제판에서 설정 온도가 NaN이
    되자 여기서 탐색이 멈췄음. 그대로 돌려주면 비교에서 '다름'이 되어 위반으로 잡힘 — 범위 검사도 NaN을 범위 밖으로 잡음)."""
    if not is_num(x):
        return x
    return math.floor(x + 0.5)


def is_num(x) -> bool:
    """유한한 숫자인가(참거짓 값은 숫자로 치지 않음)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _dev(state: dict, i: int) -> dict:
    return next(d for d in state["internal"]["devices"] if d["id"] == i)


def _card(state: dict, i: int) -> tuple[str, str]:
    s = state["screen"]
    return (s["cards"].get(str(i)) or s["cards"].get(i) or ""), (s["card_cls"].get(str(i)) or s["card_cls"].get(i) or "")


def _int(x) -> int | None:
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        return None


@dataclass
class Ctx:
    """한 판을 연 뒤 이어지는 단계들 사이의 기억(탐색 기억이 아니라 판정용)."""
    first: bool = True
    pre_offline: list[dict] | None = None
    pressed: set | None = None  # 마지막으로 장비를 고른 뒤 사용자가 누른 패널 값(예시 결정 4)
    errors: list = field(default_factory=list)  # 검사 묶음이 이상한 상태에서 멈춘 기록(단서용, 2026-11-29)


# ── 상태 규칙(동작 뒤 화면·내부만 봄) ──
def _sid(ids) -> list:
    """선택 목록 정렬(장비가 아닌 값이 섞여도 멈추지 않게, 2026-11-29)."""
    return sorted(ids, key=lambda x: (not isinstance(x, int), x if isinstance(x, int) else 0, str(x)))


def state_checks(a: dict) -> list[tuple]:
    out = []
    i, s = a["internal"], a["screen"]
    devs = i["devices"]
    if len(devs) != 16:
        out.append(("R-ENV-001-1", None, "devices", 16, len(devs), "장비 수"))
    if {d["name"] for d in devs} != {f"IDU-{k:02d}" for k in range(16)}:
        out.append(("R-ENV-001-1", None, "name", "IDU-00~IDU-15", sorted(d["name"] for d in devs), "장비 이름 목록"))
    # 2026-11-29: 원본에서 선택 목록에 장비가 아닌 값(null)이 들어가는 경우가 있어(게이트웨이 전환 때 선택이 비어 있으면) 정렬이 멈췄음
    # 2026-11-29 넓힘: 정수인지만 보던 것을 '실제 있는 장비 번호인지'로(정수 0이 들어간 판에서 적용 검사가 멈췄음)
    dev_ids = {d.get("id") for d in devs}
    bad_ids = [x for x in i["selected"] if not (isinstance(x, int) and not isinstance(x, bool) and x in dev_ids)]
    if bad_ids:
        out.append(("R-SELECT-001-1", None, "selected", "선택 목록은 장비 번호만", [str(x) for x in i["selected"]], "선택 목록에 장비가 아닌 값이 들어감"))
    sel = {x for x in i["selected"] if isinstance(x, int) and x in dev_ids}
    shown = {int(k) for k, c in s["card_cls"].items() if c and " selected" in f" {c} "}
    if sel != shown and not bad_ids:
        out.append(("R-SELECT-001-1", None, "selected", sorted(sel), sorted(shown), "카드 강조와 내부 선택 목록"))
    # 해석 Q31(사용자 2026-11-29): 여러 대 중 하나를 빼도 패널은 남은(선택된) 장비를 보여 줘야 함 — 패널 기준 장비는 선택 목록 안
    pid = (i.get("pending") or {}).get("id")
    if sel and pid is not None and pid not in sel:
        out.append(("R-SELECT-001-1", None, "pending", f"패널 기준 장비는 선택 목록 안 {sorted(sel)}", pid, "선택에서 뺀 장비를 패널이 보여 줌(Q31)"))
    if not i["multi"] and len(sel) > 1:
        out.append(("R-SELECT-001-2", None, "selected", "단일 선택이면 1대 이하", sorted(sel), ""))
    if not sel and s["panel"]["active"]:
        out.append(("R-SELECT-001-4", None, "panel", "선택이 없으면 패널 비활성", "활성", ""))
    if i["gateway_online"]:
        ov = {k: _int(v) for k, v in s["overview"].items()}
        if None not in ov.values():
            if sum(ov.values()) != 16:
                out.append(("R-OVERVIEW-001-1", None, "overview", 16, sum(ov.values()), f"요약 {ov}"))
            want = {"run": sum(d["status"] == "OPERATION" for d in devs), "stop": sum(d["status"] == "STOP" for d in devs),
                    "error": sum(d["status"] == "ERROR" for d in devs)}
            if ov != want:
                out.append(("R-OVERVIEW-001-2", None, "overview", want, ov, "요약 수와 내부 status 개수"))
    unit = i["unit"]
    for d in devs:
        card, cls = _card(a, d["id"])
        if d["name"] not in card:
            out.append(("R-ENV-001-1", d["id"], "name", d["name"], card, "카드에 장비 이름이 없음"))
        if f"mode-{d['mode'].lower()}" not in cls or MODE_LABEL[d["mode"]] not in card:
            out.append(("R-MODE-001-2", d["id"], "mode", f"{d['mode']}({MODE_LABEL[d['mode']]})", card, "카드 모드 표시"))
        if (" locked" in f" {cls} ") != bool(d["locked"]):
            out.append(("R-STATE-001-1", d["id"], "locked", d["locked"], cls, "카드 잠금 표시"))
        if d["fanSpeed"] in ("MED", "HIGH"):
            label = {"MED": "중풍", "HIGH": "강풍"}[d["fanSpeed"]]
            if label not in card:
                out.append(("R-FAN-001-2", d["id"], "fanSpeed", label, card, "카드 풍량 라벨"))
        want_cls = STATUS_CLASS.get(d["status"])
        if want_cls and want_cls not in cls and d["status"] != "OFFLINE":
            out.append(("R-STATE-001-1", d["id"], "status", f"{d['status']}({want_cls})", cls, "카드 상태 표시(색 구분 클래스)"))
        if d.get("errorCode"):
            if d["status"] != "ERROR" and i["gateway_online"]:
                out.append(("R-ERROR-001-1", d["id"], "status", "ERROR", d["status"], "오류 코드가 있는데 ERROR가 아님"))
            if d["errorCode"] not in card:
                out.append(("R-ERROR-001-1", d["id"], "errorCode", f"카드에 {d['errorCode']} 표시", card, "카드에 오류 코드가 보이지 않음"))
        if not i["gateway_online"]:
            if d["status"] != "OFFLINE" or "state-offline" not in cls:
                out.append(("R-GATEWAY-001-1", d["id"], "status", "OFFLINE", f"{d['status']} / {cls}", ""))
        if unit == "C":
            temps = [float(x) for x in re.findall(r"(\d+\.\d)°C", card)]
            if not temps or abs(temps[0] - float(d["currentTemp"])) > 0.05:
                out.append(("R-MONITOR-001-1", d["id"], "currentTemp", f"{d['currentTemp']:.1f}°C", card, "카드 현재 온도"))
            if d["mode"] in TEMP_MODES:
                if len(temps) < 2 or abs(temps[1] - float(d["setTemp"])) > 0.05:
                    out.append(("R-MONITOR-001-2", d["id"], "setTemp", f"{float(d['setTemp']):.1f}°C", card, "카드 설정 온도"))
            elif "--" not in card:
                out.append(("R-MONITOR-001-2", d["id"], "setTemp", "비활성 표시(--)", card, "FAN·DRY의 설정 온도"))
        else:
            temps = [int(x) for x in re.findall(r"(\d+)°F", card)]
            if not temps or temps[0] != jsround(f_of(d["currentTemp"])):
                out.append(("R-TEMP-002-2", d["id"], "currentTemp", f"{jsround(f_of(d['currentTemp']))}°F", card, "화씨 현재 온도(Q1 반올림)"))
            if d["mode"] in TEMP_MODES and (len(temps) < 2 or temps[1] != jsround(f_of(d["setTemp"]))):
                out.append(("R-TEMP-002-2", d["id"], "setTemp", f"{jsround(f_of(d['setTemp']))}°F", card, "화씨 설정 온도(Q1 반올림)"))
    p = s["panel"]
    if p["active"] and i["pending"]:
        pm = i["pending"].get("mode")
        if pm and p["mode"] != [f"det-mode-{pm.lower()}"]:
            out.append(("R-MODE-001-2", i["pending"].get("id"), "panel_mode", f"det-mode-{pm.lower()}", p["mode"], "패널의 활성 모드 버튼 = 대기값 모드"))
        pt = i["pending"].get("setTemp")
        if pm in TEMP_MODES and isinstance(pt, (int, float)):
            want = f"{pt:.1f}°C" if unit == "C" else f"{jsround(f_of(pt))}°F"
            if (s["panel_temp"] or "").replace(" ", "") != want:
                rid = "R-STATE-001-1" if unit == "C" else "R-TEMP-002-2"
                out.append((rid, i["pending"].get("id"), "panel_temp", want, s["panel_temp"], "패널 설정 온도 = 대기값"))
        if pm in ("FAN", "DRY"):
            if (s["panel_temp"] or "").strip() != "---" or not (p["temp_up_disabled"] and p["temp_down_disabled"]):
                out.append(("R-MODE-002-1", i["pending"].get("id"), "panel_temp", "--- 와 온도 버튼 비활성",
                            f"{s['panel_temp']} / 버튼 비활성 {p['temp_up_disabled']},{p['temp_down_disabled']}", ""))
        elif pm in TEMP_MODES:
            if (s["panel_temp"] or "").strip() == "---" or p["temp_up_disabled"] or p["temp_down_disabled"]:
                out.append(("R-MODE-002-2", i["pending"].get("id"), "panel_temp", "온도 표시와 버튼 활성", f"{s['panel_temp']}", ""))
            if unit == "F":
                m = re.search(r"(\d+)\s*°F", s["panel_temp"] or "")
                if m and not (61 <= int(m.group(1)) <= 86):
                    out.append(("R-TEMP-002-3", i["pending"].get("id"), "panel_temp", "61~86°F", s["panel_temp"], ""))
    text = s.get("area_text") or ""
    # 사용자가 지은 이름(그룹·예약)은 화면 문구가 아님 → 영어 검사에서 뺌(2026-12-06 GitHub 리허설: AI가 그룹을 'B동'·'API그룹'으로
    # 지었더니 'B'·'API'를 화면의 영어 문구로 신고함). 지금 있는 그룹·예약 이름 + 최근 이력에 따옴표로 남은 이름(지운 그룹의 안내 등)
    v2 = i.get("v2") or {}
    names = {str(x.get("name") or "") for x in list(v2.get("groups") or []) + list(v2.get("schedules") or []) if isinstance(x, dict)}
    names |= {m for h in (v2.get("history_tail") or []) if isinstance(h, dict) for m in re.findall(r"'([^']{1,40})'", str(h.get("detail") or ""))}
    for nm in sorted((n for n in names if n), key=len, reverse=True):
        text = text.replace(nm, " ")
    words = {w for w in re.findall(r"[A-Za-z]+", text) if w not in GEN001_ALLOW}
    for w in sorted(words):
        out.append(("R-GEN-001", None, "text", "한글 화면(허용 목록 밖 영어 없음)", w, "제어 영역의 영어 문구"))
    if "�" in text:
        out.append(("R-GEN-003", None, "text", "깨진 글자 없음", "�", ""))
    return out


def range_checks(rules: list[dict], a: dict) -> list[tuple]:
    out = []
    for r in rules:
        p = r["params"]
        if r["template"] != "range" or p.get("field") not in {"id", "setTemp", "currentTemp"} or "min" not in p:
            continue
        m = re.search(r"mode in \[([A-Z,\s]+)\]", p.get("when") or "")
        modes = {x.strip() for x in m.group(1).split(",")} if m else None
        for d in a["internal"]["devices"]:
            if modes is not None and d.get("mode") not in modes:
                continue
            v = d.get(p["field"])
            # 숫자가 아닌 값(NaN·빈 값·글자)도 범위 밖으로 셈(2026-11-29: 규칙의 뜻은 '범위 안의 숫자'. 전에는 빈 값을 건너뜀)
            if not is_num(v) or not (p["min"] <= v <= p["max"]):
                out.append((r["id"], d["id"], p["field"], f"{p['min']}~{p['max']}", v, "숫자가 아님" if not is_num(v) else ""))
    return out


# ── 전이 규칙(동작 전후를 비교) ──
def transition_checks(step: dict, ctx: Ctx) -> list[tuple]:
    out = []
    if not step.get("ok"):
        return out
    b, a = step["before"], step["state"]
    bi, ai = b["internal"], a["internal"]
    name, args = step["action"]["name"], step["action"].get("args", {})
    bdev = {d["id"]: d for d in bi["devices"]}
    adev = {d["id"]: d for d in ai["devices"]}

    if name in PANEL_ACTIONS:
        for k, d in bdev.items():
            for f in ALL_FIELDS:
                if adev[k].get(f) != d.get(f):
                    out.append(("R-CONTROL-001-1", k, f, d.get(f), adev[k].get(f), f"적용 전 '{name}'만으로 장비 값이 바뀜"))
    if name == "set_mode":
        if ai["pending"].get("setTemp") != bi["pending"].get("setTemp"):
            out.append(("R-MODE-002-2", ai["pending"].get("id"), "setTemp", bi["pending"].get("setTemp"),
                        ai["pending"].get("setTemp"), "모드를 바꿔도 설정 온도는 유지(Q14, P1 M-4)"))
    if name in ("temp_up", "temp_down") and bi["unit"] == "F" and bi["pending"].get("mode") in TEMP_MODES:
        # Q2: 화면의 화씨 값(정수)이 1°F 바뀌고, 내부는 그 화씨 값을 섭씨로 환산해 저장(예 74°F → 23.33…°C)
        delta = 1 if name == "temp_up" else -1
        fb, fa = f_of(bi["pending"]["setTemp"]), f_of(ai["pending"]["setTemp"])
        shown = jsround(fb) + delta
        want = float(shown) if 61 <= shown <= 86 else fb
        refd = bdev.get(bi["pending"].get("id"))
        back = refd is not None and isinstance(refd.get("setTemp"), (int, float)) and jsround(f_of(refd["setTemp"])) == shown
        if back:  # 사람 해석 Q23: +1 뒤 −1처럼 처음 값의 화씨로 돌아오면 내부 값도 처음 값
            if abs(ai["pending"]["setTemp"] - refd["setTemp"]) > 1e-6:
                out.append(("R-TEMP-002-4", refd["id"], "setTemp", refd["setTemp"], ai["pending"]["setTemp"], "화씨 +1 뒤 −1이면 처음 값(Q23)"))
        elif abs(fa - want) > 0.05:
            out.append(("R-TEMP-002-4", ai["pending"].get("id"), "setTemp", f"{want:.1f}°F", f"{fa:.1f}°F", "화씨 ±1은 1°F씩(Q2)"))
    if name == "select_card":
        x = int(args["dev_id"])
        if not bi["multi"]:
            if ai["selected"] != [x]:
                out.append(("R-SELECT-001-2", x, "selected", [x], ai["selected"], "단일 선택은 마지막 장비만"))
            pend = ai["pending"]
            for f in FIELDS:
                if pend.get(f) != adev[x].get(f):
                    out.append(("R-CONTROL-001-2", x, f, adev[x].get(f), pend.get(f), "선택 직후 대기값 = 장비 현재 상태"))
        else:
            want = set(bi["selected"]) ^ {x}
            if set(ai["selected"]) != want:
                out.append(("R-SELECT-001-3", x, "selected", _sid(want), _sid(ai["selected"]), "복수 선택은 누를 때마다 추가·제거"))
            # 해석 Q21(사용자 결정 2026-11-29, D-62 ③ — Q31보다 엄격): 여러 대 중 하나를 빼면 패널 기준은 남은 장비 중 마지막으로 고른 것.
            # 고른 순서는 앞 상태의 선택 목록 순서(제품은 고를 때 뒤에 붙이고 뺄 때 그 자리만 지움). 선택 목록 자체가 틀렸으면(위 검사)
            # 이 검사는 건너뛰고, 패널 기준이 선택 목록 밖이면 상태 검사(Q31)가 잡으므로 여기서는 목록 안인데 다른 장비일 때만 셈
            rest = [k for k in bi["selected"] if k != x and k in bdev]
            pid = (ai.get("pending") or {}).get("id")
            if x in bi["selected"] and rest and set(ai["selected"]) == set(rest) and pid in rest and pid != rest[-1]:
                out.append(("R-SELECT-001-1", None, "pending", f"남은 장비 중 마지막으로 고른 것 {rest[-1]}", pid,
                            "여러 대 중 하나를 뺀 뒤 패널 기준(Q21)"))
    if name == "switch_unit":
        for k, d in bdev.items():
            for f in ("setTemp", "currentTemp"):
                if adev[k][f] != d[f]:
                    out.append(("R-TEMP-002-1", k, f, d[f], adev[k][f], "단위 전환은 내부값을 바꾸지 않음"))
    if name == "toggle_multi" and bi["multi"] and not ai["multi"] and bi["selected"]:
        # 사람 해석 Q16(2026-11-28): 복수 선택을 끄는 순간에도 '마지막으로 고른 장비만 남음'을 적용
        want = [bi["selected"][-1]]
        if ai["selected"] != want:
            out.append(("R-SELECT-001-2", want[0], "selected", want, ai["selected"], "복수 선택을 끄면 마지막으로 고른 장비만(Q16)"))
    if name == "refresh":
        for k, d in bdev.items():
            for f in ALL_FIELDS:
                if adev[k].get(f) != d.get(f):
                    out.append(("R-PERSIST-001-1", k, f, d.get(f), adev[k].get(f), "새로고침 뒤 장비 값"))
        for f in ("gateway_online", "multi", "unit", "role"):  # 단위는 Q12(2026-11-28), 권한은 예시 결정 5
            if ai[f] != bi[f]:
                out.append(("R-PERSIST-001-1", None, f, bi[f], ai[f], "새로고침 뒤 유지"))
        if _sid(ai["selected"]) != _sid(bi["selected"]):
            out.append(("R-PERSIST-001-1", None, "selected", bi["selected"], ai["selected"], "새로고침 뒤 선택 목록"))
    if name == "setup_clear_error" and bi["gateway_online"]:  # 끊긴 동안의 시험 도구 해제는 판정 안 함(예시 결정 3)
        x = int(args["dev_id"])
        if bdev[x].get("errorCode") and (adev[x].get("errorCode") is not None or adev[x]["status"] != "STOP"):
            out.append(("R-ERROR-002-1", x, "status", "STOP, 오류 코드 없음", f"{adev[x]['status']}, {adev[x].get('errorCode')}", ""))
    if name == "setup_gateway" and _sid(ai["selected"]) != _sid(bi["selected"]):
        out.append(("R-GATEWAY-002-1", None, "selected", _sid(bi["selected"]), _sid(ai["selected"]), "게이트웨이 끊김·복구 뒤 선택 목록 유지(Q22)"))
    if name == "setup_gateway":
        if not args["online"] and bi["gateway_online"]:
            ctx.pre_offline = [dict(d) for d in bi["devices"]]
        if args["online"] and not bi["gateway_online"]:
            for k, d in adev.items():
                want = "ERROR" if d.get("errorCode") else "STOP"
                if d["status"] != want:
                    out.append(("R-GATEWAY-002-1", k, "status", want, d["status"], "게이트웨이 복구 직후"))
                if ctx.pre_offline:
                    pre = next(x for x in ctx.pre_offline if x["id"] == k)
                    for f in ("mode", "setTemp", "fanSpeed", "locked"):
                        if d[f] != pre[f]:
                            out.append(("R-GEN-004", k, f, pre[f], d[f], "복구 뒤 끊기기 전 값 유지(Q11)"))
    if name == "apply":
        out += _apply_checks(step, bi, ai, bdev, adev, ctx.pressed)
    return out


def _quick_power_applied(step: dict, sel_a: list) -> bool:
    """v2 바로 켜기가 '적용'까지 갔는지(페이지 v2QuickPower: 그룹을 고른 뒤 applyPanelCommands를 부르고, 적용은 모든 길에서
    패널 대기값을 장비 상태로 다시 맞춤). 그룹이 비었거나 고른 장비가 모두 처리 중·재부팅 중이면 적용 전에 멈춰 편집이 남음."""
    texts = " ".join(t.get("text", "") for t in (step.get("toasts") or []) if isinstance(t, dict))
    if not sel_a or "그룹에 장비가 없습니다" in texts or "그룹을 고르세요" in texts:
        return False
    v2 = ((step.get("before") or {}).get("internal") or {}).get("v2") or {}
    busy = set(v2.get("processing") or []) | set(v2.get("rebooting") or [])
    return any(i not in busy for i in sel_a)


def _all_busy(step: dict) -> bool:
    if "all_busy" in step:
        return step["all_busy"]
    b = (step.get("before") or {}).get("internal") or {}
    v2 = b.get("v2") or {}
    sel = b.get("selected") or []
    busy = set(v2.get("processing") or []) | set(v2.get("rebooting") or [])
    return bool(sel) and all(i in busy for i in sel)


def update_pressed(step: dict, ctx: Ctx) -> None:
    """누른 값 기억: 패널 단추는 더하고, 대기값을 장비 상태로 다시 맞추는 동작은 지움.
    2026-11-29(검수): 전이 검사 안에 있으면 검사가 이상한 상태에서 멈출 때 기억이 갱신되지 않아 다음 적용 판정이 어긋남 → 따로 늘 함."""
    if not step.get("ok"):
        return
    name = step["action"]["name"]
    press = {"set_power": "status", "set_mode": "mode", "set_fan": "fanSpeed", "set_lock": "locked",
             "temp_up": "setTemp", "temp_down": "setTemp"}.get(name)
    if press:
        ctx.pressed = (ctx.pressed or set()) | {press}
    elif name in RESYNC_ACTIONS or name == "v2:apply_nowait":
        if name in ("apply", "v2:apply_nowait") and _all_busy(step):
            return   # 고른 장비가 모두 처리 중·재부팅 중이면 페이지가 적용 전에 멈춰 편집이 남음
        ctx.pressed = set()
    elif name in RESYNC_IF_SELECTION_CHANGED or name in RESYNC_IF_SHOWN_CHANGED:
        b, a = (step.get("before") or {}).get("internal") or {}, (step.get("state") or {}).get("internal") or {}
        sel_b, sel_a = b.get("selected") or [], a.get("selected") or []
        if name in RESYNC_IF_SELECTION_CHANGED and sel_b != sel_a:
            ctx.pressed = set()   # v2 현황판 고르기·바로 켜기: 카드를 다시 고르는 것과 같아 패널 대기값을 다시 맞춤
        elif name == "v2:quick_power" and _quick_power_applied(step, sel_a):
            ctx.pressed = set()   # 2026-12-06: 바로 켜기는 선택이 같아도 '적용'을 거쳐 패널 대기값을 다시 맞춤(GitHub 리허설 잘못된 신고)
        elif name in RESYNC_IF_SHOWN_CHANGED:
            bd = {d["id"]: d for d in b.get("devices") or []}
            ad = {d["id"]: d for d in a.get("devices") or []}
            if any(i in bd and i in ad and any(bd[i].get(f) != ad[i].get(f) for f in FIELDS) for i in sel_b):
                ctx.pressed = set()   # 현장 조작·예약이 패널에 보이는 장비 값을 바꾸면 패널을 다시 불러옴(R-LOCAL-003·R-SCH-011)


# 패널 대기값을 장비 상태로 다시 맞추는 동작(누른 값 기억을 지움, 예시 결정 4). 2026-11-29 고침: 처음에는 시험 도구 준비 동작을
# 모두 넣었는데, 권한 바꾸기는 누른 값을 그대로 두어(제품 소스 확인) v2 확인 탐색에서 잘못된 신고 2건이 나왔음.
# 복수 선택 켜고 끄기·단위 바꾸기도 누른 값을 그대로 둠. 오류 넣기·풀기는 그 장비를 다시 고르므로 지움
RESYNC_ACTIONS = ("select_card", "apply", "refresh", "setup_error", "setup_clear_error", "setup_gateway")
# 2026-12-05(결함 없는 판 7,000동작이 찾은 잘못된 신고 2건): v2 동작 중 패널 대기값을 다시 맞추는 것.
# 현황판 고르기·바로 켜기는 선택이 실제로 바뀔 때만(같은 선택이면 카드를 다시 누르지 않아 편집이 남음),
# 현장 리모컨·예약 시계는 패널에 보이는 장비의 제어 값이 바뀔 때만(요구사항 REQ-LOCAL-003, 12-05 사용자 결정 U-16)
# (v2 동작은 v1 판정에 넘길 때 이름 앞에 'v2:'가 붙음 — oracle_v2._patched_for_v1)
RESYNC_IF_SELECTION_CHANGED = ("v2:quick_power", "v2:pick_state")
RESYNC_IF_SHOWN_CHANGED = ("v2:local_temp", "v2:local_power", "v2:clock_advance", "v2:clock_set")


def requested_fields(pend: dict, bdev: dict, targets: list, pressed: set | None) -> set:
    """적용할 때 '사용자가 요청한 값'(사람 해석 Q27, 예시 결정 4 = 해석 Q30).
    - 누른 값 중 **실제로 바뀌는 장비가 하나라도 있는 값**. 이미 그 값인 장비뿐이면 요청이 아님(Q17: 바꾼 값이 없으면 '변경 없음').
      2026-11-29 다듬음: 처음에는 누르기만 하면 요청으로 셌는데, 풀린 오류 장비에 '잠금 해제'를 누르고 적용하면 v2가 '오류로 차단'이라고
      안내해 Q17과 어긋났음('AI 함께' v2 확인 탐색이 찾음).
    - 온도는 기준 장비(패널이 보여 주는 장비) 값으로 돌아오면 요청이 아님(+1 뒤 −1).
    - 앞 단계를 모르면(pressed가 None) 기준 장비와 달라진 값으로 셈."""
    pid = pend.get("id")
    refb = bdev.get(pid) if isinstance(pid, (int, str)) else None
    if pressed is None:
        return {f for f in FIELDS if refb is None or pend.get(f) != refb.get(f)}
    out = set()
    for f in pressed:
        if f == "setTemp":
            if refb is None or pend.get("setTemp") != refb.get("setTemp"):
                out.add(f)
        elif any(bdev[k].get(f) != pend.get(f) for k in targets if k in bdev):
            out.add(f)
    return out


def _apply_checks(step, bi, ai, bdev, adev, pressed: set | None = None) -> list[tuple]:
    out = []
    targets = [k for k in bi["selected"] if k in bdev and k in adev]  # 장비가 아닌 번호는 빼고 봄(선택 목록 검사가 따로 잡음)
    pend = bi["pending"]
    if not targets:
        for k, d in bdev.items():
            if any(adev[k].get(f) != d.get(f) for f in ALL_FIELDS):
                out.append(("R-SELECT-001-4", k, "device", "선택 없음 → 바뀌지 않음", adev[k], ""))
        return out
    refb = bdev.get(pend.get("id"))
    req = requested_fields(pend, bdev, targets, pressed)
    for k in targets:
        d, n = bdev[k], adev[k]
        if bi["role"] == "VIEWER" or not bi["gateway_online"] or d["status"] == "ERROR" or d.get("errorCode"):
            rid = "R-AUTH-001-1" if bi["role"] == "VIEWER" else ("R-GATEWAY-001-2" if not bi["gateway_online"] else "R-ERROR-001-2")
            for f in ALL_FIELDS:
                if n.get(f) != d.get(f):
                    r = "R-ERROR-001-3" if (rid == "R-ERROR-001-2" and f == "locked") else rid
                    out.append((r, k, f, d.get(f), n.get(f), "차단 대상은 그대로(값 유지)"))
        elif d["locked"]:
            if "locked" in req and pend.get("locked") is False and n["locked"] is not False:
                out.append(("R-LOCK-001-2", k, "locked", False, n["locked"], "잠긴 장비에도 잠금 해제는 반영"))
            if "locked" not in req and n["locked"] is not True:
                out.append(("R-LOCK-001-1", k, "locked", True, n["locked"], "요청하지 않은 잠금 해제(Q26)"))
            if pend.get("locked") is True and n["locked"] is not True:
                out.append(("R-LOCK-001-1", k, "locked", True, n["locked"], ""))
            for f in ("status", "mode", "setTemp", "fanSpeed"):
                if n[f] != d[f]:
                    out.append(("R-LOCK-001-1", k, f, d[f], n[f], "잠긴 장비는 잠금 해제만 반영(Q9)"))
        else:
            for f in ("status", "mode", "fanSpeed", "locked"):
                if f in req and n[f] != pend.get(f):
                    out.append((FIELD_RULE[f], k, f, pend.get(f), n[f], "허용 장비는 요청한 값 반영"
                                + (" (복수 적용)" if len(targets) > 1 else "")))
                if f not in req and n[f] != d[f]:
                    out.append((FIELD_RULE[f], k, f, d[f], n[f], "요청하지 않은 값은 그대로(Q27)"))
            mode_after = pend.get("mode") if "mode" in req else d["mode"]  # 그 장비의 결과 모드
            want_temp = "setTemp" in req
            ok_temp = want_temp and mode_after in TEMP_MODES and isinstance(pend.get("setTemp"), (int, float)) and 16 <= pend["setTemp"] <= 30
            if ok_temp and n["setTemp"] != pend["setTemp"]:
                out.append(("R-TEMP-001-2", k, "setTemp", pend["setTemp"], n["setTemp"], "범위 안 요청은 반영"))
            if not ok_temp and n["setTemp"] != d["setTemp"]:
                rid = ("R-MODE-002-3" if mode_after in ("FAN", "DRY") else "R-TEMP-001-3") if want_temp else "R-TEMP-001-2"
                out.append((rid, k, "setTemp", d["setTemp"], n["setTemp"],
                            "적용하지 않아야 할 온도가 바뀜" if want_temp else "요청하지 않은 온도는 그대로(Q27)"))
    for k, d in bdev.items():
        if k in targets:
            continue
        for f in ALL_FIELDS:
            if adev[k].get(f) != d.get(f):
                out.append(("R-BATCH-002-1", k, f, d.get(f), adev[k].get(f), "선택 안 한 장비가 바뀜"))
    shown = ai["pending"]
    ref = bi.get("panel_ref") if bi.get("panel_ref") in adev else targets[-1]   # v2: 적용 대상에서 뺀 장비가 패널 기준일 수 있음(v1 기록에는 이 값이 없어 그대로)
    rid = "R-CONTROL-001-5" if len(targets) > 1 or bi["multi"] else "R-CONTROL-001-3"
    if shown and shown.get("id") in adev:
        ref = shown.get("id") if rid == "R-CONTROL-001-3" else ref
    for f in FIELDS:
        if shown and shown.get(f) != adev[ref].get(f):
            out.append((rid, ref, f, adev[ref].get(f), shown.get(f), "적용 뒤 패널 = 표시 기준 장비의 실제 상태"))
    if not step.get("toasts"):
        out.append(("R-NOTIFY-001-1", None, "toast", "적용 결과 안내가 있음", "안내 없음", ""))
    return out


IMPLEMENTED = {
    "R-ENV-001-1", "R-ENV-001-2", "R-ENV-001-3", "R-SELECT-001-1", "R-SELECT-001-2", "R-SELECT-001-3", "R-SELECT-001-4",
    "R-OVERVIEW-001-1", "R-OVERVIEW-001-2", "R-MONITOR-001-1", "R-MONITOR-001-2", "R-CONTROL-001-1", "R-CONTROL-001-2",
    "R-CONTROL-001-3", "R-CONTROL-001-4", "R-CONTROL-001-5", "R-POWER-001-1", "R-AUTH-001-1", "R-BATCH-001-1",
    "R-BATCH-002-1", "R-BATCH-002-2", "R-MODE-001-1", "R-MODE-001-2", "R-MODE-002-1", "R-MODE-002-2", "R-MODE-002-3",
    "R-TEMP-001-1", "R-TEMP-001-2", "R-TEMP-001-3", "R-TEMP-002-1", "R-TEMP-002-2", "R-TEMP-002-3", "R-TEMP-002-4",
    "R-FAN-001-1", "R-FAN-001-2", "R-LOCK-001-1", "R-LOCK-001-2", "R-ERROR-001-1", "R-ERROR-001-2", "R-ERROR-001-3",
    "R-ERROR-002-1", "R-GATEWAY-001-1", "R-GATEWAY-001-2", "R-GATEWAY-002-1", "R-STATE-001-1", "R-PERSIST-001-1",
    "R-NOTIFY-001-1", "R-GEN-001", "R-GEN-003", "R-GEN-004",
}
# 복수 적용·잠금이 섞인 위반은 필드 규칙으로 잡히고, 같은 근거의 묶음 규칙(R-BATCH-001-1, R-BATCH-002-2)은 관련 규칙으로 봅니다.
COVERED_BY = {"R-BATCH-001-1": "필드 규칙(R-POWER·MODE·FAN·TEMP·CONTROL)이 복수 적용에서도 장비마다 확인",
              "R-BATCH-002-2": "R-LOCK-001-1·R-ERROR-001-2가 복수 적용에서도 장비마다 확인",
              "R-ENV-001-3": "판을 처음 연 직후(첫 단계의 이전 상태)에서 확인"}


def initial_checks(b: dict) -> list[tuple]:
    out = []
    i = b["internal"]
    for d in i["devices"]:
        want = {"status": "STOP", "mode": "COOL", "setTemp": 24, "fanSpeed": "LOW", "locked": False}
        for f, v in want.items():
            if d[f] != v:
                out.append(("R-ENV-001-3", d["id"], f, v, d[f], "최초 로드 기본값"))
    if i["role"] != "ADMIN" or not i["gateway_online"]:
        out.append(("R-ENV-001-3", None, "role/gateway", "ADMIN/온라인", f"{i['role']}/{i['gateway_online']}", ""))
    return out


def load_holds(path: Path | None = None) -> list[dict]:
    """보류 목록: 정상판에서 나온 위반 중 사용자 확인을 기다리는 것(rules/보류_목록.yaml)."""
    p = path or ROOT / "rules" / "보류_목록.yaml"
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or []) if p.exists() else []


def held_by(v: dict, holds: list[dict], action: str | None = None) -> str | None:
    """rule_id가 같고, 항목에 적힌 field·actual·when_action(이 동작 뒤에 나온 것만)이 모두 맞으면 그 보류 항목 ID."""
    for h in holds:
        if h["rule_id"] != v["rule_id"]:
            continue
        if all(str(v.get(k)) == str(h[k]) for k in ("field", "actual") if k in h) and h.get("when_action", action) == action:
            return h["id"]
    return None


def evaluate(rules: list[dict], step: dict, ctx: Ctx | None = None,
             holds: list[dict] | None = None) -> tuple[list[dict], list[str], list[dict]]:
    """(위반 목록, 평가하지 못한 규칙 ID, 의미 관찰 목록). 보류 목록에 걸린 위반에는 'held'가 붙습니다."""
    ctx = ctx or Ctx()
    holds = holds or []
    by_id = {r["id"]: r for r in rules}
    # 검사 묶음마다 따로 오류를 막음(2026-11-29): 제품 상태가 이상해 한 묶음이 멈춰도 나머지 위반은 잡고, 멈춘 사실은 ctx.errors에 남김
    raw = []

    def guard(group, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"{group}: {type(e).__name__}: {str(e)[:80]}")
            return []
    raw += guard("범위", lambda: range_checks(rules, step["state"]))
    if ctx.first and step.get("before"):
        raw += guard("처음 상태", lambda: initial_checks(step["before"]))
    ctx.first = False
    pressed_before = set(ctx.pressed) if ctx.pressed is not None else None  # 적용 단계에서 지워지기 전의 '누른 값'(의미 관찰용)
    raw += guard("전이", lambda: transition_checks(step, ctx))
    update_pressed(step, ctx)
    raw += guard("상태", lambda: state_checks(step["state"]))
    if step.get("page_errors") and step.get("kind") == "user":
        raw.append(("PAGE-ERROR", None, "page", "사용자 동작 중 페이지 오류 없음", step["page_errors"][0], ""))
    viol, seen = [], set()
    for rid, dev, fld, exp, act, detail in raw:
        layer = by_id[rid]["layer"] if rid in by_id else ("2층" if rid == "PAGE-ERROR" else None)
        if layer is None:
            continue  # 승인되지 않았거나 이번 층에 없는 규칙
        key = (str(dev), fld) if dev is not None else (rid, fld, str(act))  # 글자로 견줌(장비 번호가 이상한 값이어도 멈추지 않게)
        if key in seen:
            continue  # 한 단계에서 같은 장비·필드는 첫 규칙 하나만(같은 뿌리)
        seen.add(key)
        v = {"rule_id": rid, "layer": layer, "kind": "value", "device": dev, "field": fld,
             "expected": exp, "actual": act, "detail": detail}
        h = held_by(v, holds, step["action"]["name"])
        if h:
            v["held"] = h
        viol.append(v)
    unsupported = [r["id"] for r in rules if r["template"] != "exclusion" and r["id"] not in IMPLEMENTED
                   and r["id"] not in SEMANTIC]
    obs = guard("안내 관찰", lambda: semantic_observations(step, pressed_before))
    return viol, unsupported, obs


def semantic_observations(step: dict, pressed: set | None = None) -> list[dict]:
    """의미 판정관에게 넘길 관찰: 적용 결과와 그때 나온 안내 문구."""
    if step["action"]["name"] != "apply" or not step.get("ok"):
        return []
    b, a = step["before"]["internal"], step["state"]["internal"]
    adev = {d["id"]: d for d in a["devices"]}
    bdev = {d["id"]: d for d in b["devices"]}
    sel = [k for k in b["selected"] if k in bdev and k in adev]  # 장비가 아닌 번호는 뺌(선택 목록 검사가 따로 잡음)
    changed = [k for k in sel if any(adev[k].get(f) != bdev[k].get(f) for f in FIELDS)]
    # 장비마다 '요청한 필드' 중 반영된 것과 안 된 것. 요청 = 검사 코드와 같은 정의(requested_fields, Q27·Q30) 중
    # 그 장비 값과 다른 것(이미 그 값이면 그 장비에는 바꿀 것이 없음). 2026-11-29 고침: 처음에는 '대기값이 장비값과 다른 것'을
    # 모두 요청으로 넘겨, 누르지 않은 모드를 '요청했는데 반영 안 됨'으로 보고 판정관이 잘못된 신고·애매를 냈음
    pend = b["pending"]
    reqset = requested_fields(pend, bdev, sel, pressed)
    req = {k: [f for f in FIELDS if f in reqset and pend.get(f) != bdev[k].get(f)] for k in sel}
    # 송풍·제습이 되는(또는 그대로인) 장비에는 온도를 적용하지 않는 것이 규칙(검사 코드 _apply_checks와 같음) → '온도 요청이 반영 안 됨'으로
    # 넘기지 않고 따로 알림(2026-12-06 GitHub 리허설: 송풍 장비가 섞인 온도 올리기에서 판정관이 '일부 성공인데 전체 성공처럼 안내'로 신고)
    temp_na = []
    for k in sel:
        mode_after = pend.get("mode") if "mode" in reqset else bdev[k].get("mode")
        if "setTemp" in req[k] and mode_after not in TEMP_MODES:
            req[k] = [f for f in req[k] if f != "setTemp"]
            temp_na.append(k)
    got = {k: [f for f in req[k] if adev[k].get(f) == pend.get(f)] for k in sel}
    partial = [k for k in sel if req[k] and 0 < len(got[k]) < len(req[k])]
    none_applied = [k for k in sel if req[k] and not got[k]]
    return [{"type": "apply_notice", "step": step["id"], "targets": sel, "changed": changed,
             "partial": partial, "none_applied": none_applied,
             "requested": {str(k): req[k] for k in sel if req[k]},
             "unchanged": [k for k in sel if k not in changed], "role": b["role"], "gateway_online": b["gateway_online"],
             "locked": [k for k in sel if bdev[k].get("locked")], "error": [k for k in sel if bdev[k].get("errorCode")],
             "temp_not_applicable": temp_na,
             "toasts": [t["text"] for t in step.get("toasts", [])]}]


def signature(v: dict, action_names: list[str]) -> str:
    """증상 서명: 규칙 ID + 필드 + 장비 조건 + 동작 종류(docs/계약/03)."""
    return f"{v['rule_id']}|{v['field']}|{'device' if v.get('device') else 'screen'}|{'+'.join(sorted(set(action_names)))}"


# 1단계 한 줄 흐름과 재현기가 쓰던 단일 규칙 검사(범위 규칙)
def check(rule: dict, state: dict) -> list[dict]:
    return [{"rule_id": rid, "layer": rule["layer"], "kind": "value", "device": dev, "field": f, "expected": e, "actual": a}
            for rid, dev, f, e, a, _ in range_checks([rule], state)]


def same(v: dict, want: dict) -> bool:
    """재현기용 일치: 같은 규칙·장비·필드(장비가 없는 화면 위반은 실제 값까지)."""
    return (v["rule_id"] == want["rule_id"] and v["device"] == want["device"] and v["field"] == want["field"]
            and (want["device"] is not None or str(v["actual"]) == str(want["actual"])))
