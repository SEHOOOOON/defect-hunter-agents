"""의미 후보 묶기 · 의미 판정관 입력 만들기 · 인용 검사기 (PLAN 5절, 6-4).

- 의미 후보는 감지기가 값으로 판정하지 않는 것(안내 문구·화면 라벨의 뜻)입니다.
- 같은 문구 틀(숫자를 N으로 바꾼 글)과 같은 상황(대상 수·바뀐 장비·권한·게이트웨이·잠금·오류)끼리 묶어, 묶음 하나를 후보 하나로 판정합니다.
- 인용 검사기: 판정이 인용한 규칙 ID가 그 후보의 의미 규칙에 있고, 증거 ID가 그 후보의 관찰에 있어야 통과합니다.
"""
from __future__ import annotations

import re

APPLY_RULES = ["R-NOTIFY-001-2", "R-BATCH-001-2", "R-NOTIFY-001-3"]
LABEL_RULES = ["R-STATE-001-2", "R-POWER-001-2"]
TEXT_RULES = ["R-GEN-002"]
V2_NOTICE_RULES = ["R-CMD-002-4", "R-CMD-003-4", "R-SCH-009-2", "R-LOCAL-003-2"]   # v2 안내의 뜻(2026-12-02)
MODE_WORD = r"(냉방|난방|송풍|제습|자동)"


def template(text: str) -> str:
    return re.sub(r"\d+", "N", text or "")


def situation(o: dict) -> dict:
    return {"대상 수": len(o["targets"]), "복수": len(o["targets"]) > 1, "바뀐 장비 수": len(o["changed"]),
            "안 바뀐 장비 수": len(o["unchanged"]), "요청 일부만 반영된 장비 수": len(o.get("partial", [])),
            "요청이 전혀 반영 안 된 장비 수": len(o.get("none_applied", [])), "권한": o["role"],
            "게이트웨이": "연결" if o["gateway_online"] else "끊김", "잠긴 대상 수": len(o["locked"]), "오류 대상 수": len(o["error"])}


def group_apply(observations: list[dict], per_group: int = 3) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for o in observations:
        if o.get("type") != "apply_notice":
            continue
        text = o["toasts"][-1] if o["toasts"] else "(안내 없음)"
        sit = situation(o)
        # 묶는 기준은 '있음/없음'(수는 묶음 안 관찰 예에 그대로 남김): 같은 뜻의 상황을 한 후보로 판정해 호출을 줄임
        key = (template(text), tuple(sorted((k, bool(v) if isinstance(v, int) and not isinstance(v, bool) else v)
                                            for k, v in sit.items() if k != "대상 수")))
        g = groups.setdefault(key, {"kind": "apply_notice", "template": template(text), "situation": sit, "items": [], "count": 0})
        g["count"] += 1
        if len(g["items"]) < per_group:
            g["items"].append({"evidence_id": o["step"], "안내": text, "대상": o["targets"], "바뀐 장비": o["changed"],
                               "안 바뀐 장비": o["unchanged"], "요청한 필드(장비별)": o.get("requested", {}),
                               "일부만 반영된 장비": o.get("partial", []), "전혀 반영 안 된 장비": o.get("none_applied", []),
                               "잠긴 대상": o["locked"], "오류 대상": o["error"],
                               "송풍·제습이라 온도를 적용하지 않는 장비(규칙대로)": o.get("temp_not_applicable", [])})
    return list(groups.values())


def group_v2(observations: list[dict], per_group: int = 3) -> list[dict]:
    """v2 안내 관찰을 문구 틀(숫자를 N으로)과 동작으로 묶음."""
    groups: dict[tuple, dict] = {}
    for o in observations:
        if o.get("type") != "v2_notice":
            continue
        # 예약 이름·장비 목록 길이는 뜻과 상관없어 하나로 봄(묶음 수·판정관 입력을 줄임). 묶음 안 관찰 예에는 원래 글이 그대로 남음
        tpl = re.sub(r"IDU-N(, IDU-N)+", "IDU-N…", re.sub(r"'[^']*'", "'이름'", template(o["notice"])))
        key = (tpl, o["action"])
        g = groups.setdefault(key, {"kind": "v2_notice", "template": tpl, "items": [], "count": 0})
        g["count"] += 1
        if len(g["items"]) < per_group:
            g["items"].append({"evidence_id": o["step"], "안내": o["notice"], "같은 단계의 다른 안내": [t for t in o["toasts"] if t != o["notice"]],
                               "상황": o["context"]})
    return list(groups.values())


def label_observations(step_records: list[dict]) -> list[dict]:
    """카드 라벨과 내부 코드의 짝(풍량·운전 상태)을 처음 본 단계와 함께 모읍니다."""
    seen: dict[tuple, str] = {}
    for r in step_records:
        st = r.get("state")
        if not r.get("ok") or not st:
            continue
        cards, cls = st["screen"]["cards"], st["screen"]["card_cls"]
        for d in st["internal"]["devices"]:
            text = cards.get(str(d["id"])) or ""
            m = re.search(MODE_WORD + r"\s+(?:[A-Za-z]\s+)?([가-힣]+)", text)  # 풍량 '자동'은 앞에 'A' 글자가 붙어 나옴
            if m:
                seen.setdefault(("fanSpeed", d["fanSpeed"], m.group(2)), r["id"])
            sc = next((c for c in (cls.get(str(d["id"])) or "").split() if c.startswith("state-")), "(없음)")
            seen.setdefault(("status", d["status"], sc), r["id"])
    return [{"field": f, "code": c, "screen": s, "evidence_id": e} for (f, c, s), e in seen.items()]


def text_observations(step_records: list[dict]) -> list[dict]:
    """화면에 나온 안내 글과 한글 낱말을 처음 본 단계와 함께 모읍니다(오탈자 확인용)."""
    toasts: dict[str, str] = {}
    words: dict[str, str] = {}
    for r in step_records:
        for t in r.get("toasts") or []:
            toasts.setdefault(t["text"], r["id"])
        st = r.get("state")
        if st:
            for w in re.findall(r"[가-힣]{2,}", st["screen"].get("area_text") or ""):
                words.setdefault(w, r["id"])
    return [{"kind": "toast", "text": k, "evidence_id": v} for k, v in toasts.items()] + \
           [{"kind": "word", "text": k, "evidence_id": v} for k, v in sorted(words.items())]


def candidates(observations: list[dict], step_records: list[dict], run_id: str) -> list[dict]:
    out = []
    for g in group_apply(observations):
        out.append({"candidate_id": f"S-{run_id}-{len(out) + 1:03d}", "rules": APPLY_RULES, **g,
                    "evidence_ids": [x["evidence_id"] for x in g["items"]]})
    for g in group_v2(observations):
        out.append({"candidate_id": f"S-{run_id}-{len(out) + 1:03d}", "rules": V2_NOTICE_RULES, **g,
                    "evidence_ids": [x["evidence_id"] for x in g["items"]]})
    labels = label_observations(step_records)
    if labels:
        out.append({"candidate_id": f"S-{run_id}-{len(out) + 1:03d}", "rules": LABEL_RULES, "kind": "labels",
                    "items": labels, "evidence_ids": [x["evidence_id"] for x in labels]})
    texts = text_observations(step_records)
    if texts:
        out.append({"candidate_id": f"S-{run_id}-{len(out) + 1:03d}", "rules": TEXT_RULES, "kind": "texts",
                    "items": texts, "evidence_ids": sorted({x["evidence_id"] for x in texts})})
    return out


def judge_input(cands: list[dict], rule_by_id: dict, answers: list[dict], known: list[dict] | None = None) -> str:
    import json
    used = sorted({r for c in cands for r in c["rules"]})
    L = ["## 의미 규칙(사람이 승인함)", ""]
    for rid in used:
        r = rule_by_id.get(rid)
        if r:
            q = (r["params"].get("question") or r["params"].get("rule") or r["params"].get("condition")
                 or r["params"].get("meaning"))   # v2 의미 카드는 '뜻' 칸(2026-12-03 전체 검수 A3: 'None'이 나갔음)
            L.append(f"- {rid} ({r['source']}, {r['layer']}): {q}")
    L += ["", "## 사용자가 정한 해석", ""]
    for a in answers:
        v2_notice = str(a["q"]).startswith("v2-") and re.search(r"안내|알림|뜻|문구|셈", f"{a.get('about', '')} {a.get('answer', '')}")
        if a["q"] in ("Q3", "Q6", "Q7", "Q9", "Q10", "Q17", "Q18", "Q19", "Q20", "Q24", "Q25") or v2_notice:  # 안내 문구에 관한 해석(v2는 안내·알림 관련만)
            L.append(f"- {a['q']} {a['about']}: {a['answer']}")
    if known:
        L += ["", "## 이미 결함으로 정한 것(알려진 결함, 고친 판에 남겨 둠)", ""] + [f"- {k['id']}: {k['what']}" for k in known]
    L += ["", "## 후보", ""]
    for c in cands:
        body = {k: c[k] for k in ("kind", "template", "situation", "count", "items") if k in c}
        L += [f"### {c['candidate_id']} (인용할 수 있는 규칙: {', '.join(c['rules'])})", "",
              "```json", json.dumps(body, ensure_ascii=False, indent=1), "```", ""]
    return "\n".join(L)


def check_citations(judgments: list[dict], cands: list[dict], known_ids: set | None = None) -> tuple[list[dict], list[dict]]:
    """(통과한 판정, 버린 판정). 버린 판정에는 사유를 붙입니다."""
    by_id = {c["candidate_id"]: c for c in cands}
    ok, bad, seen = [], [], set()
    for j in judgments:
        c = by_id.get(j["candidate_id"])
        why = None
        if c is None:
            why = "없는 후보 ID"
        elif j["candidate_id"] in seen:
            why = "같은 후보에 판정이 두 번"
        elif not set(j["rule_ids"]) <= set(c["rules"]):
            why = f"후보의 규칙이 아닌 ID 인용 {sorted(set(j['rule_ids']) - set(c['rules']))}"
        elif not set(j["evidence_ids"]) <= set(c["evidence_ids"]):
            why = f"후보에 없는 증거 ID 인용 {sorted(set(j['evidence_ids']) - set(c['evidence_ids']))[:3]}"
        elif j.get("known_id") and j["known_id"] not in (known_ids or set()):
            why = f"없는 알려진 결함 ID {j['known_id']}"
        seen.add(j["candidate_id"])
        if not why and j.get("quote"):   # 2026-12-02: 뜻이 틀린 조각은 관찰한 안내에 글자 그대로 있어야 씀
            texts = " / ".join(str(x.get("안내") or x.get("text") or "") for x in (c.get("items") or []))
            if j["quote"] not in texts and texts:
                j = {**j, "quote_dropped": j["quote"]}
                j.pop("quote")
        (bad if why else ok).append({**j, **({"dropped": why} if why else {})})
    missing = [cid for cid in by_id if cid not in seen]
    bad += [{"candidate_id": cid, "dropped": "판정 없음"} for cid in missing]
    return ok, bad
