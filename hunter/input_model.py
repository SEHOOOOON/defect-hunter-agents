"""시험 축(입력 모델, D-54): AI가 요구사항·동작 목록에서 축과 값을 뽑고, 코드가 축 여러 개가 겹치는 조합을 빠짐없이 만듭니다.

- 어디를 시험할지(탐색 범위)는 기준이 아니므로 사람 승인 없이 씁니다(사람은 시트 1에서 보기만). 무엇이 맞는지는 규칙 카드와 사람이 정합니다.
- 지금 축(막힘 조건 6개, 섞인 상태)은 그대로 두고 이것을 더합니다(줄어들지 않게).
- 조합은 탐욕 방식의 덮기(covering array)로 만듭니다: v1 판은 축 3개씩, v2 판은 2개씩(D-119, AI 몫을 늘리려고 줄임). 같은 씨앗이면 같은 조합이 나옵니다.

실행: python -m hunter.input_model make   (AI 1회 → rules/시험축.yaml)
      python -m hunter.input_model show   (AI 없음: 축·조합 수·동작 수)
"""
from __future__ import annotations

import itertools
import json
import random
import sys
from datetime import datetime
from pathlib import Path

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROMPT = ROOT / "agents" / "model_maker.md"
SCHEMA = ROOT / "docs" / "계약" / "schemas" / "input_model.schema.json"
OUT = ROOT / "rules" / "시험축.yaml"
PHASES = ("준비", "선택", "요청", "끼우기", "적용 뒤")
START = "처음 상태: 16대 모두 정지·냉방·24°C·약풍·잠금 해제, 권한 ADMIN, 게이트웨이 연결됨, 단일 선택 모드, 4번 장비가 선택된 상태, 섭씨."


def load(path: Path | None = None) -> dict | None:
    p = path or OUT
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


def clean_model(model: dict) -> dict:
    """목록 밖 동작이 든 값은 버리고, 값이 2개 미만이 된 축은 뺍니다. '선택' 단계 축은 첫 번째 것만 둡니다."""
    from hunter.explore import validate_charter
    out, dropped, seen_select = [], [], False
    for f in model.get("factors", []):
        if f.get("phase") == "선택":
            if seen_select:
                dropped.append(f"{f['factor_id']}: '선택' 단계 축이 둘 이상(뒤의 것을 뺌)")
                continue
            seen_select = True
        lv = []
        for l in f.get("levels", []):
            steps, bad = validate_charter({"steps": l.get("steps", [])})
            if bad:
                dropped.append(f"{l['level_id']}: {bad[0]}")
                continue
            if f.get("phase") == "요청":
                steps = [s for s in steps if s["name"] != "apply"]
            lv.append({**l, "steps": steps})
        if len(lv) >= 2:
            out.append({**f, "levels": lv})
        else:
            dropped.append(f"{f['factor_id']}: 남은 값이 2개 미만(축을 뺌)")
    return {"factors": out, "constraints": model.get("constraints", []), "dropped": dropped}


def covering(model: dict, seed: int = 0, t: int = 3, max_rows: int = 400) -> list[dict]:
    """축 t개씩의 모든 값 조합을 적어도 한 번씩 덮는 줄 목록({축: 값}). 제약에 걸리는 짝은 만들지 않습니다."""
    fs = model["factors"]
    if not fs:
        return []
    t = min(t, len(fs))
    bad = {frozenset((c["a"], c["b"])) for c in model.get("constraints", [])}
    ok = lambda levels: not any(frozenset(p) in bad for p in itertools.combinations(levels, 2))  # noqa: E731
    want = set()
    for combo in itertools.combinations(range(len(fs)), t):
        for vals in itertools.product(*[[l["level_id"] for l in fs[i]["levels"]] for i in combo]):
            if ok(vals):
                want.add(tuple(zip(combo, vals)))
    rnd = random.Random(40_000 + seed)
    rows = []

    def covered(row):
        return {tuple((i, row[i]) for i in combo) for combo in itertools.combinations(range(len(fs)), t)} & want

    while want and len(rows) < max_rows:
        best, best_n = None, -1
        for k in range(60):
            row = [rnd.choice(f["levels"])["level_id"] for f in fs]
            if k % 2 == 0:  # 절반은 아직 안 덮인 묶음 하나를 먼저 넣고 나머지를 채움
                for i, v in rnd.choice(sorted(want)):
                    row[i] = v
            for _ in range(10):
                if ok(row):
                    break
                j = rnd.randrange(len(fs))
                row[j] = rnd.choice(fs[j]["levels"])["level_id"]
            if not ok(row):
                continue
            n = len(covered(row))
            if n > best_n:
                best, best_n = row, n
        if best is None or best_n <= 0:
            break
        want -= covered(best)
        rows.append(dict(zip([f["factor_id"] for f in fs], best)))
    return rows


def charters(model: dict | None = None, seed: int = 0, max_actions: int = 2600, t: int = 3) -> list[dict]:
    """조합 줄마다 차터 하나: 준비 → 선택 → 요청 → 끼우기 → 적용 → 적용 뒤 순서로 이어 붙임.
    t = 축 몇 개씩 빠짐없이 덮나(v1 3, v2 2 — 2026-12-05 사용자 결정 D-119: AI가 방향을 고르는 몫을 50% 넘게)."""
    model = clean_model(model or load() or {"factors": []})
    if not model["factors"]:
        return []
    level = {l["level_id"]: (f, l) for f in model["factors"] for l in f["levels"]}
    rnd = random.Random(50_000 + seed)
    out, used = [], 0
    for n, row in enumerate(covering(model, seed, t=t), 1):
        parts = {ph: [] for ph in PHASES}
        names = []
        for lid in row.values():
            f, l = level[lid]
            parts[f["phase"]] += l["steps"]
            names.append(l["name"])
        if not parts["선택"]:
            parts["선택"] = [{"name": "select_card", "args": {"dev_id": rnd.randint(1, 16)}}]
        steps = parts["준비"] + parts["선택"] + parts["요청"] + parts["끼우기"] + [{"name": "apply"}] + parts["적용 뒤"]
        if used + len(steps) > max_actions:
            break
        used += len(steps)
        out.append({"charter_id": f"CH-IM{n:04d}", "goal": "시험 축 조합: " + " / ".join(names), "cells": [], "steps": steps})
    return out


def make() -> int:
    from hunter import claude_runner, loop
    srs = (ROOT / "docs/원천/01_PRODUCT_SRS.md").read_text(encoding="utf-8")
    user_input = ("## SRS\n\n" + srs + "\n\n## 동작 목록\n\n" + loop.action_doc() + "\n## 처음 상태\n\n" + START +
                  "\n\n## 지금 이미 쓰는 축(겹치지 않게)\n\n- 막힘 조건 6개(잠금·오류·VIEWER·끊김·복수·화씨)를 1·2·3개씩 겹친 적용 × 요청 6종(전원·모드·온도·풍량·잠금·변경 없음)\n"
                  "- 상태가 섞인 복수 선택: 모드·전원·온도·풍량 중 하나를 장비마다 다르게 해 두고 다른 한 가지만 바꿔 적용\n")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    out, log = claude_runner.call("기준 정리관(시험 축)", PROMPT, user_input, schema, max_turns=2, timeout_s=900)
    if not out:
        print("시험 축을 받지 못함(형식 오류)")
        return 1
    jsonschema.validate(out, schema)
    m = clean_model(out)
    cost = sum(c.get("total_cost_usd") or 0 for c in log["calls"])
    doc = {"made": datetime.now().isoformat(timespec="seconds"),
           "note": "AI(기준 정리관)가 SRS·동작 목록에서 뽑은 시험 축(D-54). 어디를 시험할지만 정함(기준 아님). 사람은 시트 1에서 봄",
           "calls": log["calls"], "factors": out["factors"], "constraints": out["constraints"], "dropped_by_code": m["dropped"]}
    OUT.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"시험 축 {len(m['factors'])}개(버린 것 {len(m['dropped'])}) → {OUT.relative_to(ROOT)} · AI 1회(API 환산 약 ${cost:.3f}, 실제 청구 아님)")
    return show()


def show() -> int:
    model = load()
    if not model:
        print("시험 축 파일 없음")
        return 1
    m = clean_model(model)
    for f in m["factors"]:
        print(f"  {f['factor_id']} [{f['phase']}] {f['name']}: " + " / ".join(l["name"] for l in f["levels"]))
    for d in m["dropped"]:
        print(f"  (버림) {d}")
    for t, board in ((3, "v1 판"), (2, "v2 판(D-119)")):
        rows = covering(m, t=t)
        chs = charters(model, t=t)
        print(f"{t}개씩 덮는 조합 {len(rows)}줄 → 차터 {len(chs)}개, 동작 {sum(len(c['steps']) for c in chs)}개 ({board})")
    return 0


if __name__ == "__main__":
    sys.exit(make() if (sys.argv[1:] or ["show"])[0] == "make" else show())
