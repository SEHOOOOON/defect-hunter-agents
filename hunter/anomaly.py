"""기준 밖 의심(D-41): 관계 가설 비교와 행동 지도.

- 관계 가설: 탐색 설계관이 "A 절차와 B 절차의 결과는 같아야(또는 달라야) 한다"를 내면, 코드가 새 창 두 개에서 돌려 비교합니다.
  정답 값을 몰라도 됩니다(메타모픽 관계). 판정은 코드가 합니다.
- 행동 지도: 실행 기록의 단계마다 '어떤 조작을, 어떤 조건에서 했더니, 무엇이 어떻게 바뀌었나(변화 모양)'를 만들고,
  같은 조작·같은 조건 묶음별로 변화 모양을 셉니다. 같은 묶음 안에서 변화 모양이 갈리거나, 묶음끼리 어긋나면
  (예: + 는 1°씩, − 는 2°씩) 의미 판정관이 설명되는지 판단합니다.
- 규칙 카드를 쓰지 않습니다. 규칙에 없는 이상을 보기 위한 것입니다.
"""
from __future__ import annotations

import math
import json
import re
from collections import Counter, defaultdict


def _num(x) -> bool:
    """유한한 숫자인가(NaN·None·참거짓은 아님). 2026-11-29: 설정 온도가 NaN인 판에서 멈추지 않게."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

FIELDS = ("status", "mode", "setTemp", "fanSpeed", "locked")
DEV_FIELDS = FIELDS + ("currentTemp", "errorCode")
PARTS = ("devices", "settings", "pending", "selected", "cards", "panel", "overview", "toast")
# settings = 장비마다 모드·설정 온도·풍량·잠금(운전 상태 빼고). 게이트웨이 왕복처럼 운전 상태가 요구사항대로 바뀌는 비교에 씀(D-51)
SETTING_FIELDS = ("mode", "setTemp", "fanSpeed", "locked")
TEMP_MODES = {"COOL", "HEAT", "AUTO"}


def _r(x):
    return round(x, 2) if isinstance(x, float) else x


# ── 관계 가설 ──
def project(state: dict, toasts: list[str], parts: list[str]) -> dict:
    """비교할 부분만 뽑습니다(화면 시계·사라지는 안내 글은 뺌)."""
    i, s = state["internal"], state["screen"]
    out = {}
    if "devices" in parts:
        out["devices"] = [{k: _r(d.get(k)) for k in ("id",) + DEV_FIELDS} for d in i["devices"]]
    if "settings" in parts:
        out["settings"] = [{k: _r(d.get(k)) for k in ("id",) + SETTING_FIELDS} for d in i["devices"]]
    if "pending" in parts:
        out["pending"] = {k: _r(i["pending"].get(k)) for k in ("id",) + FIELDS}
    if "selected" in parts:
        out["selected"] = {"ids": sorted(i["selected"], key=lambda x: (not isinstance(x, int), str(x))), "multi": i["multi"]}
    if "cards" in parts:  # 선택 강조('selected')는 빼고 비교함(선택 여부는 'selected' 칸에서 따로 봄)
        out["cards"] = {"text": s["cards"], "cls": {k: " ".join(x for x in (v or "").split() if x != "selected")
                                                    for k, v in s["card_cls"].items()}}
    if "panel" in parts:
        out["panel"] = {"temp": s["panel_temp"], **{k: s["panel"][k] for k in ("active", "mode", "fan", "lock", "power",
                                                                            "temp_up_disabled", "temp_down_disabled")}}
    if "overview" in parts:
        out["overview"] = s["overview"]
    if "toast" in parts:
        out["toast"] = re.sub(r"\d+", "N", toasts[-1]) if toasts else None
    return out


def compare(a: dict, b: dict) -> list[str]:
    """다른 부분 이름과 짧은 설명."""
    diffs = []
    for part in a:
        if a[part] == b.get(part):
            continue
        if part in ("devices", "settings"):
            keys = DEV_FIELDS if part == "devices" else SETTING_FIELDS
            for x, y in zip(a[part], b[part]):
                ch = [f"{k}: {x[k]} ↔ {y[k]}" for k in keys if x[k] != y[k]]
                if ch:
                    diffs.append(f"장비 {x['id']}번 " + ", ".join(ch))
        elif part == "cards":
            ks = [k for k in a[part]["text"] if a[part]["text"].get(k) != b[part]["text"].get(k)
                  or a[part]["cls"].get(k) != b[part]["cls"].get(k)]
            diffs.append(f"카드 {', '.join(ks[:6])}번이 다름")
        else:
            diffs.append(f"{part}: {str(a[part])[:120]} ↔ {str(b[part])[:120]}")
    return diffs[:12]


# ── 행동 지도 ──
def _flags(devs: dict, ids) -> list[str]:
    f = []
    if any(devs[k]["locked"] for k in ids if k in devs):
        f.append("잠김")
    if any(devs[k].get("errorCode") for k in ids if k in devs):
        f.append("오류")
    return f


def context(rec: dict) -> tuple:
    """같은 조작·같은 조건을 묶는 열쇠. 장비 번호 자체는 넣지 않습니다(장비마다 같아야 하므로)."""
    b = rec["before"]["internal"]
    devs = {d["id"]: d for d in b["devices"]}
    name, args = rec["action"]["name"], dict(rec["action"].get("args", {}))
    dev = args.pop("dev_id", None)
    cond = [b["role"], "연결" if b["gateway_online"] else "끊김", "복수" if b["multi"] else "단일", b["unit"]]
    pm = b["pending"].get("mode")
    cond.append("대기:온도모드" if pm in TEMP_MODES else ("대기:송풍·제습" if pm else "대기:없음"))
    if dev is not None:
        cond += ["누른 장비:" + "·".join(_flags(devs, [dev]) or ["보통"]), "이미 선택됨" if dev in b["selected"] else "새로 선택"]
    if name != "select_card":
        n = len(b["selected"])
        cond += [f"선택 {'0' if n == 0 else '1' if n == 1 else '여럿'}", "대상:" + "·".join(_flags(devs, b["selected"]) or ["보통"])]
    # v2 동작 인자(장비 목록·요일·바꿀 값)는 목록·사전이라 글로 바꿔 묶음(2026-12-03 AI 확인용 시험에서 멈췄음)
    items = tuple(sorted((k, json.dumps(v, ensure_ascii=False, sort_keys=True) if isinstance(v, (list, dict)) else v) for k, v in args.items()))
    return (name, items, tuple(cond))


def change_sig(rec: dict) -> tuple:
    """같은 조작의 결과 모양(행동 지도용). 제품 상태가 이상해 계산이 멈추면 '이상한 상태'로 둠(2026-11-29: 멈추지 않게)."""
    try:
        return _change_sig(rec)
    except Exception as e:  # noqa: BLE001
        return (f"이상한 상태({type(e).__name__})",)


def _change_sig(rec: dict) -> tuple:
    """무엇이 어떻게 바뀌었는지(변화 모양). 값 자체보다 '요청과의 관계'로 적어 장비가 달라도 같은 모양이 되게 합니다."""
    b, a = rec["before"], rec["state"]
    bi, ai = b["internal"], a["internal"]
    name, args = rec["action"]["name"], rec["action"].get("args", {})
    bdev = {d["id"]: d for d in bi["devices"]}
    adev = {d["id"]: d for d in ai["devices"]}
    out = []
    targets = set(bi["selected"]) if name == "apply" else ({args.get("dev_id")} if "dev_id" in args else set())
    pend = bi["pending"]
    if name == "apply":
        res = Counter()
        # 요청한 값 = 패널 값이 기준 장비(패널이 보여 주던 장비)와 다른 것, 또는 실제로 어떤 대상이 그 값으로 바뀐 것.
        # 2026-12-10 리허설 다시 확인: 예전엔 패널의 모든 값을 요청으로 세어, 누르지 않은 값(기준 장비 값)이 다른 장비와 다르기만 해도
        # '반영 안 됨'으로 적었고(송풍·제습 장비의 온도도), 기준 밖 검토 AI가 '일부만 됐는데 적용 완료'라는 헛의심을 냈음
        refb = bdev.get(pend.get("id")) or {}
        asked = {f for f in FIELDS if (refb and pend.get(f) != refb.get(f))
                 or any(k in adev and adev[k].get(f) == pend.get(f) != bdev[k].get(f) for k in bi["selected"] if k in bdev)}
        for k in bi["selected"]:
            mode_after = pend.get("mode") if "mode" in asked else bdev[k].get("mode")
            req = [f for f in FIELDS if f in asked and pend.get(f) != bdev[k].get(f)
                   and not (f == "setTemp" and mode_after in ("FAN", "DRY"))]   # 송풍·제습은 규칙대로 온도를 안 씀
            got = [f for f in req if adev[k].get(f) == pend.get(f)]
            res["요청 없음" if not req else "모두 반영" if len(got) == len(req) else "일부 반영" if got else "반영 안 됨"] += 1
            extra = [f for f in DEV_FIELDS if f not in req and adev[k].get(f) != bdev[k].get(f)]
            for f in extra:
                out.append(f"대상의 요청 안 한 {f} 바뀜")
        # 대수는 조건(선택 1·여럿)에 이미 있으므로 결과 종류만 적음(대수 차이로 묶음이 갈리지 않게)
        out += [("대상 전부 " if len(res) == 1 else "대상 일부 ") + k for k in sorted(res)]
    for k, d in bdev.items():
        if name == "apply" and k in targets:
            continue
        for f in DEV_FIELDS:
            if adev[k].get(f) != d.get(f):
                who = "누른 장비" if k in targets else "그 밖 장비"
                delta = f" {adev[k][f] - d[f]:+.2f}" if _num(d.get(f)) and _num(adev[k].get(f)) else ""
                out.append(f"{who} {f} 바뀜{delta}")
    ap = ai["pending"]
    resync = name in ("select_card", "apply", "refresh") or name.startswith("setup_")  # 대기값을 장비 상태로 다시 맞추는 동작
    for f in ([] if resync else FIELDS):
        if f == "setTemp" and bi["unit"] == "F" and _num(ap.get(f)) and _num(pend.get(f)):
            df = round(ap[f] * 1.8 + 32) - round(pend[f] * 1.8 + 32)
            if df:
                out.append(f"대기 setTemp(화면 °F) {df:+d}")
            continue
        if ap.get(f) != pend.get(f):
            if isinstance(pend.get(f), (int, float)) and not isinstance(pend.get(f), bool) and isinstance(ap.get(f), (int, float)):
                out.append(f"대기 {f} {ap[f] - pend[f]:+.2f}")
            else:
                want = {"set_mode": args.get("mode"), "set_fan": args.get("fan"), "set_lock": args.get("on"),
                        "set_power": ("OPERATION" if args.get("on") else "STOP") if "on" in args else None}.get(name)
                out.append(f"대기 {f} → {'누른 값' if ap.get(f) == want else '다른 값'}")
    if name == "select_card" and ai["pending"]:
        d = adev.get(args.get("dev_id"))
        same = d and all(ai["pending"].get(f) == d.get(f) for f in FIELDS)
        ref = adev.get(ai["pending"].get("id"))  # 패널이 실제로 기준으로 삼은 장비
        twin = ref is not None and d is not None and ref is not d and all(ref.get(f) == d.get(f) for f in FIELDS)
        # 2026-11-29 임시 결정 2: 누른 장비와 기준 장비의 상태가 같으면 '누른 장비 상태와 같다'는 구별이 안 됨(K-11 잘못 보기)
        out.append("대기 = 누른 장비 상태(기준 장비와 상태가 같아 구별 불가)" if (same and twin) else
                   "대기 = 누른 장비 상태" if same else "대기 ≠ 누른 장비 상태")
        if ai["multi"] and ai["pending"].get("id") is not None:
            out.append("패널 기준 = 누른 장비" if ai["pending"].get("id") == args.get("dev_id") else "패널 기준 = 다른 장비")
    bs, as_ = bi["selected"], ai["selected"]
    if bs != as_:
        if name == "toggle_multi" and bi["multi"] and not ai["multi"] and len(bs) > 1:
            keep = as_[0] if len(as_) == 1 else None
            pos = "마지막 선택" if keep == bs[-1] else "처음 선택" if keep == bs[0] else "그 밖" if keep else f"{len(as_)}대"
            out.append(f"복수 해제 뒤 남은 장비 = {pos}")
        else:
            add, rem = set(as_) - set(bs), set(bs) - set(as_)
            out.append(f"선택 +{len(add)} −{len(rem)}" + (" (누른 장비)" if add == targets or rem == targets else ""))
    for f in ("multi", "gateway_online", "role", "unit"):
        if ai[f] != bi[f]:
            out.append(f"{f} 바뀜")
    bs_, as2 = b["screen"], a["screen"]
    if bs_["panel_temp"] != as2["panel_temp"]:
        out.append("패널 온도 글자 바뀜")
    if bs_["panel"]["active"] != as2["panel"]["active"]:
        out.append("패널 활성 바뀜")
    nosel = lambda c: " ".join(x for x in (c or "").split() if x != "selected")  # 선택 강조만 바뀐 것은 뺌
    changed_cards = {k for k in as2["cards"] if as2["cards"].get(k) != bs_["cards"].get(k)
                     or nosel(as2["card_cls"].get(k)) != nosel(bs_["card_cls"].get(k))}
    changed_dev = {str(k) for k in adev if any(adev[k].get(f) != bdev[k].get(f) for f in DEV_FIELDS)}
    if changed_cards - changed_dev and name not in ("switch_unit", "select_card", "toggle_multi"):
        out.append(f"내부 값은 그대로인데 카드 {len(changed_cards - changed_dev)}장 바뀜")
    if bs_["overview"] != as2["overview"] and not changed_dev:
        out.append("내부 값은 그대로인데 요약 수 바뀜")
    # 그 단계의 안내를 모두(차례대로, 같은 글 되풀이는 한 번) 보여 줌. 2026-12-05 점검: 마지막 안내만 보여 줘서,
    # 같은 단계 앞쪽의 '일부만 적용'·'그룹 삭제' 안내를 기준 밖 검토 AI가 못 보고 '안내가 없다'는 헛의심을 냈음
    toasts = [re.sub(r"\d+", "N", t["text"]) for t in rec.get("toasts") or []]
    toasts = [t for k, t in enumerate(toasts) if k == 0 or t != toasts[k - 1]]
    out.append("안내: " + (" / ".join(toasts) if toasts else "없음"))
    if rec.get("page_errors"):
        out.append("페이지 오류")
    return tuple(out) or ("변화 없음",)


def behavior_map(records) -> dict:
    """{열쇠: {변화 모양: [횟수, 예시 단계 ID들]}}"""
    groups: dict = defaultdict(dict)
    for r in records:
        if not r.get("ok") or not r.get("before") or not r.get("state"):
            continue
        key, sig = context(r), change_sig(r)
        g = groups[key].setdefault(sig, [0, []])
        g[0] += 1
        if len(g[1]) < 3:
            g[1].append(r["id"])
    return groups


def summarize(groups: dict, max_split: int = 60) -> list[dict]:
    """판정관에게 줄 요약. **모든 묶음을 빠짐없이** 넣습니다(드물게 나온 동작이 오히려 수상할 수 있음, 2026-11-28 리허설에서
    한두 번 나온 '복수 해제 뒤 남은 장비 = 처음 선택'이 잘렸던 문제를 고침).
    - 갈리는 묶음(같은 조작·조건인데 변화 모양이 2개 이상)은 자세히(최대 max_split)
    - 갈리지 않는 묶음은 '같은 조작 + 같은 변화 모양'끼리 합쳐 조건만 모아 한 줄로(크기를 줄이고, 조건별로 같은지 한눈에 보이게)"""
    split, single = [], {}
    for key, sigs in groups.items():
        name, args, cond = key
        variants = sorted(sigs.items(), key=lambda kv: -kv[1][0])
        act = name + (f" {dict(args)}" if args else "")
        if len(variants) > 1:
            split.append({"action": act, "조건": list(cond),
                          "변화 모양": [{"모양": list(sg), "횟수": c, "증거": ex} for sg, (c, ex) in variants],
                          "_n": sum(c for c, _ in sigs.values())})
        else:
            sg, (c, ex) = variants[0]
            g = single.setdefault((act, sg), {"action": act, "모양": " / ".join(sg), "조건들": [], "횟수": 0, "증거": []})
            g["조건들"].append(" ".join(cond))
            g["횟수"] += c
            if len(g["증거"]) < 2:
                g["증거"].append(ex[0])
    split.sort(key=lambda x: -x["_n"])
    rest = sorted(single.values(), key=lambda x: x["횟수"])  # 드문 것부터
    out = []
    for n, it in enumerate(split[:max_split] + rest, 1):
        out.append({"group_id": f"G{n:03d}", **{k: v for k, v in it.items() if not k.startswith("_")}})
    return out
