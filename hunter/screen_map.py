"""화면 변화 지도 — 규칙 밖 탐색관(AI)에게 줄 자료(2026-12-03 사용자 요청 '판정이 틀려 통과로 지나가면?', D-117).

판정 코드(규칙 카드·내부 값 비교)를 거치지 않고 **사람이 보는 화면 글만**으로 단계 전후 차이를 뽑습니다.
판정이 틀려서(또는 규칙이 비어서) 통과로 지나간 동작도, 화면이 이상하면 AI가 따로 볼 수 있게 하려는 것입니다.

- 단계마다: 바뀐 화면 요소(카드·패널·요약·v2 목록·배지 등)와 안내 글.
- 묶기: '동작 이름 + 주요 인자 + 바뀐 요소 종류 + 안내 글(숫자는 N)'이 같으면 한 묶음. 7,000동작이 약 300묶음.
- 각 묶음은 횟수와 실제 예시 2개(전→후 글 그대로)를 씁니다. 드문 묶음부터.
- 한계: 같은 묶음 안에서 값만 다른 경우는 예시 2개만 봅니다(값 비교는 판정 코드 몫). 보고서 한계에 적음.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

ID_ARGS = {"dev_id", "dev_ids", "name", "time_", "days", "set_", "delta", "minutes", "seconds", "id", "temp"}
LINE_MAX = 120
EX_LINES = 8


def lines(scr: dict) -> dict:
    """화면 글을 '요소 이름 → 글' 사전으로. 요소 이름은 사람이 알아볼 말로."""
    out = {}
    for k, v in (scr.get("cards") or {}).items():
        out[f"카드{k}"] = v
    for k, v in (scr.get("card_cls") or {}).items():
        cls = " ".join(x for x in (v or "").split() if x not in ("device-card", "selected"))
        if cls:
            out[f"카드표시{k}"] = cls
    p = scr.get("panel") or {}
    if p:
        out["패널 정보"] = str(p.get("info"))
        out["패널 온도"] = f"{scr.get('panel_temp')} {scr.get('panel_unit') or ''}".strip()
        out["패널 범위"] = str(p.get("limit"))
        out["패널 버튼"] = (f"모드 {p.get('mode')} 풍량 {p.get('fan')} 잠금 {p.get('lock')} 전원 {p.get('power')}"
                        f" | +막힘 {p.get('temp_up_disabled')} −막힘 {p.get('temp_down_disabled')} | 활성 {p.get('active')}")
    if scr.get("overview") is not None:
        out["요약"] = json.dumps(scr.get("overview"), ensure_ascii=False)
    v2 = scr.get("v2") or {}
    for k, nm in (("op_table", "운전 현황표"), ("filter_note", "거르기 안내"), ("panel_note", "패널 안내"), ("visible_cards", "보이는 카드"),
                  ("today_list", "오늘 예약"), ("schedule_list", "예약 목록"), ("group_list", "그룹 목록"), ("selinfo", "선택 수"),
                  ("history", "이력"), ("hist_list", "이력")):
        if k in v2 and nm not in out:
            out[nm] = json.dumps(v2[k], ensure_ascii=False)
    for k, v in (v2.get("badges") or {}).items():
        if v:
            out[f"배지{k}"] = json.dumps(v, ensure_ascii=False)
    for k, v in (v2.get("group_tags") or {}).items():
        if v:
            out[f"그룹표{k}"] = str(v)
    return out


def toasts(rec: dict) -> list[str]:
    return [t["text"] for t in rec.get("toasts") or []]


HIST_SHOW = 6   # 지도 예시에 보여 줄 이력 줄 수(위에서부터)


def hist_lines(rec: dict) -> list[str]:
    """이력 팝업 표(이력 거르기를 누른 단계에만 있음, `rec["hist_rows"]`). 이력은 팝업 안에 있어 다른 단계에서는 화면에 안 보임
    (2026-12-05 점검 문제점 5: 지도가 이 표를 안 읽어 규칙 밖 탐색관이 이력 화면을 못 봤음)."""
    rows = rec.get("hist_rows")
    if not isinstance(rows, list):
        return []
    return [" | ".join(str(c) for c in r) for r in rows if isinstance(r, list)]


def api_lines(rec: dict, cut=lambda s: s) -> list[str]:
    """화면에는 없지만 AI에게 보여 주는 것: 페이지 안 API 응답과 첫 페이지 오류. 지도(줄여서)와 인용 검사(전체)가 같이 씀(U-49)."""
    api, out = rec.get("api"), []
    if api:
        out.append(f"API 응답: {api.get('status')} {cut(json.dumps(api.get('response'), ensure_ascii=False))}")
        if api.get("command_after") is not None:
            out.append(f"API 명령 조회(처리 뒤): {cut(json.dumps(api.get('command_after'), ensure_ascii=False))}")
    return out + [f"페이지 오류: {cut(str(e))}" for e in (rec.get("page_errors") or [])[:1]]


def text_after(rec: dict) -> str:
    """그 단계 뒤 화면 글 전부 + 그 단계의 안내 + (있으면) 이력 팝업 표 + API 응답·페이지 오류(인용 검사·재현에 씀)."""
    return "\n".join(list(lines(rec["state"]["screen"]).values()) + toasts(rec) + hist_lines(rec) + api_lines(rec))


def _norm(s: str) -> str:
    return re.sub(r"\d+(\.\d+)?", "N", re.sub(r"IDU-\d+", "IDU-#", s))


def _cut(s):
    return s if s is None or len(s) <= LINE_MAX else s[:LINE_MAX] + "…"


def step_diff(rec: dict) -> tuple[list[str], list[str]]:
    """(바뀐 요소 이름들, 사람이 읽을 차이 줄들). 카드처럼 번호만 다른 요소가 똑같이 바뀌면 한 줄로 합침(예: '카드 3장(1·4·9)')."""
    a, b = lines(rec["before"]["screen"]), lines(rec["state"]["screen"])
    ch = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    # 카드 글이 바뀐 카드는 표시(색·모양 이름) 줄을 뺌(같은 변화를 두 번 적지 않게). 글은 그대로인데 표시만 바뀐 것은 남김
    ch = [k for k in ch if not (k.startswith("카드표시") and "카드" + k[4:] in ch)]
    same: dict = defaultdict(list)   # (요소 종류, 정규화한 전→후) → 번호들
    raw = []
    for k in ch:
        m = re.match(r"^(\D+?)(\d+)$", k)
        if m:
            same[(m.group(1), _norm(f"{a.get(k)} → {b.get(k)}"))].append((m.group(2), k))
        else:
            raw.append(f"{k}: {_cut(a.get(k))} → {_cut(b.get(k))}")
    for (kind, _), ks in same.items():
        n0, k0 = ks[0]
        head = f"{kind}{n0}" if len(ks) == 1 else f"{kind} {len(ks)}개({'·'.join(n for n, _ in ks)}), 예 {kind}{n0}"
        raw.append(f"{head}: {_cut(a.get(k0))} → {_cut(b.get(k0))}")
    extra = api_lines(rec, _cut)   # 페이지 안 API 응답은 화면에 없으므로 응답 그대로(줄여서) 보여 줌
    raw += [x for x in extra if x.startswith("API")]
    raw += [f"안내: {t}" for t in toasts(rec)]
    hl = hist_lines(rec)
    if rec.get("hist_rows") is not None:
        raw.append(f"이력 화면(거른 결과): {len(hl)}줄" + (" — 위에서부터 " + " / ".join(_cut(x) for x in hl[:HIST_SHOW]) if hl else ""))
    raw += [x for x in extra if not x.startswith("API")]
    return ch, raw


def _act(rec: dict) -> str:
    """묶음 열쇠용 동작 이름. 장비 번호·이름·시각 같은 값은 빼고, API는 '방법 + 경로(번호는 N) + 본문 열쇠 + 권한'으로."""
    a = rec["action"]
    args = dict(a.get("args") or {})
    if a["name"] == "api":
        body = args.get("body")
        keys = sorted(body) if isinstance(body, dict) else ([] if body is None else ["(사전 아님)"])
        if isinstance(body, dict) and isinstance(body.get("set"), dict):
            keys = [k for k in keys if k != "set"] + ["set." + x for x in sorted(body["set"])]
        path = re.sub(r"/\d+", "/N", str(args.get("path")))
        return f"api {args.get('method')} {path} 본문{keys} 권한 {args.get('role') or '화면 권한'}"
    args = {k: v for k, v in args.items() if k not in ID_ARGS}
    return a["name"] + (json.dumps(args, ensure_ascii=False, sort_keys=True) if args else "")


def shape(rec: dict) -> tuple:
    ch, _ = step_diff(rec)
    kinds = tuple(sorted({re.sub(r"\d+$", "", k) for k in ch} | ({"이력 화면" + ("(비었음)" if not hist_lines(rec) else "")}
                                                               if rec.get("hist_rows") is not None else set())))
    api = rec.get("api") or {}
    return (_act(rec), kinds, tuple(_norm(t) for t in toasts(rec)), bool(rec.get("page_errors")),
            api.get("status"))


def _cond(rec: dict) -> str:
    """그 단계 앞 조건(사실만): 권한·통신·복수·단위·선택·처리 중 장비. 판정은 하지 않음."""
    b = rec["before"]["internal"]
    v2 = b.get("v2") or {}
    busy = v2.get("processing") or []
    return (f"권한 {b.get('role')} · 통신 {'연결' if b.get('gateway_online') else '끊김'} · {'복수' if b.get('multi') else '단일'} 선택 · "
            f"단위 {b.get('unit')} · 고른 장비 {b.get('selected')}" + (f" · 처리 중 장비 {busy}" if busy else "") + _dev_cond(rec, b, v2))


def _dev_cond(rec: dict, b: dict, v2: dict) -> str:
    """고른 장비와 동작이 가리키는 장비 중 잠김·오류·재부팅 중·응답 없음인 것(2026-12-08 리허설: 이 사실이 없어
    AI가 '오류 장비 현장 켜기 무시'·'재부팅 중 재부팅 무시'를 잘못으로 의심함)."""
    a = rec.get("action") or {}
    args = a.get("args") or {}
    sel = b.get("selected") or []
    ids = [x for x in (sel if isinstance(sel, list) else [sel]) if isinstance(x, int)]
    ids += [x for x in ([args.get("dev_id")] + list(args.get("dev_ids") or [])) if isinstance(x, int)]
    devs = {d.get("id"): d for d in b.get("devices") or [] if isinstance(d, dict)}
    reb, nr = set(v2.get("rebooting") or []), set(v2.get("no_response") or [])
    out = []
    for i in dict.fromkeys(ids):
        d = devs.get(i) or {}
        f = (["잠김"] if d.get("locked") else []) + ([f"오류 {d.get('errorCode')}"] if d.get("errorCode") else []) +             (["재부팅 중"] if i in reb else []) + (["응답 없음 표시"] if i in nr else [])
        if f:
            out.append(f"{i}번 {'·'.join(f)}")
    return f" · 장비 상태 {', '.join(out)}" if out else ""


def pre_facts(internal: dict) -> dict:
    """다시 해 보기의 전제 비교용: 마지막 동작 바로 앞의 통신·권한·재부팅 중·처리 중·잠김·오류(2026-12-08 사용자 결정 ①).
    재부팅은 2초면 끝나서, 다시 해 볼 때 그 순간 장비가 재부팅 중이 아니었다면 '재현 안 됨'이 아니라 '전제 안 맞음'임."""
    v2 = (internal or {}).get("v2") or {}
    devs = [d for d in (internal or {}).get("devices") or [] if isinstance(d, dict)]
    return {"통신": bool((internal or {}).get("gateway_online")), "권한": (internal or {}).get("role"),
            "재부팅 중": sorted(v2.get("rebooting") or []), "처리 중": sorted(v2.get("processing") or []),
            "잠김": sorted(d.get("id") for d in devs if d.get("locked")), "오류": sorted(d.get("id") for d in devs if d.get("errorCode"))}


def build(records, shown: set | None = None, max_chars: int = 80000, ordered: bool = False) -> tuple[list[dict], set | list]:
    """(지도 묶음 목록, 이번에 넣은 묶음 열쇠). shown에 든 묶음(이미 AI가 본 것)은 뺍니다.
    크기가 max_chars를 넘으면 흔한 묶음부터 예시를 하나로 줄이고, 그래도 넘으면 흔한 묶음을 횟수만 남깁니다."""
    shown = shown or set()
    groups: dict = defaultdict(lambda: {"n": 0, "ex": []})
    for r in records:
        if not r.get("ok") or not r.get("before") or not r.get("state"):
            continue
        try:
            key = shape(r)
        except Exception:  # noqa: BLE001 — 화면 글 모양이 이상해도 지도 만들기를 멈추지 않음
            continue
        if key in shown:
            continue
        g = groups[key]
        g["n"] += 1
        if len(g["ex"]) < 2:
            _, raw = step_diff(r)
            g["ex"].append({"id": r["id"], "동작": r["action"]["name"] + " " + json.dumps(r["action"].get("args") or {}, ensure_ascii=False),
                            "조건": _cond(r),
                            "차이": raw[:EX_LINES] + ([f"(그 밖 {len(raw) - EX_LINES}줄)"] if len(raw) > EX_LINES else [])})
    items = sorted(groups.items(), key=lambda kv: kv[1]["n"])  # 드문 것부터
    out = []
    for i, (key, g) in enumerate(items, 1):
        act, kinds, ts, perr, st = key
        out.append({"map_id": f"M{i:03d}", "동작": act, "바뀐 요소": list(kinds) or ["(화면 변화 없음)"],
                    "안내 모양": list(ts) or ["(안내 없음)"], **({"API 응답 코드": st} if st is not None else {}),
                    **({"페이지 오류": True} if perr else {}), "횟수": g["n"], "예시": g["ex"]})
    size = lambda: len(json.dumps(out, ensure_ascii=False))
    for m in reversed(out):   # 흔한 것부터 예시 하나로
        if size() <= max_chars:
            break
        m["예시"] = m["예시"][:1]
    for m in reversed(out):   # 그래도 넘으면 흔한 것은 횟수만
        if size() <= max_chars:
            break
        m["예시"] = []
    # ordered=True면 열쇠를 묶음과 같은 순서의 목록으로(규칙 밖 탐색관이 호출에 성공한 묶음만 '본 것'으로 적으려고, 2026-12-05)
    return out, ([k for k, _ in items] if ordered else {k for k, _ in items})


def evidence_of(groups: list[dict]) -> dict:
    """{map_id: {예시 단계 ID}} — 인용 검사용."""
    return {g["map_id"]: {e["id"] for e in g["예시"]} for g in groups}
