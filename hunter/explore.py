"""실행기: 차터를 동작 목록으로 검사해 실행하고, 감지기·조건 조합 표·단서를 갱신합니다 (PLAN 5절 엔진 기능, 6-2).

- 차터마다 새 창(저장소 비움)에서 시작합니다. 그래서 차터끼리 서로 영향을 주지 않고, 재현도 차터 안에서 끝납니다.
- 실행 오류(못 누름·전제 조건 안 맞음·목록 밖 동작)는 기록만 하고 후보로 만들지 않습니다.
- 결함 후보는 감지기의 규칙 위반과 사용자 동작 중 페이지 오류에서만 나옵니다. 보류 목록에 걸린 위반은 세기만 합니다.
- 앞 단계에서 이미 있던 같은 위반(값이 그대로 남은 것)은 새 후보로 치지 않습니다.
"""
from __future__ import annotations

import itertools
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Browser

from hunter import oracle
from hunter.vccs import ACTIONS, Vccs

BASELINE = Path(__file__).resolve().parents[1] / "docs" / "계약" / "조작요소_기준.json"
REQ_NAME = {"status": "전원", "mode": "모드", "setTemp": "온도", "fanSpeed": "풍량", "locked": "잠금"}
SINGLE = ("잠금", "오류", "VIEWER", "끊김", "복수", "화씨")
CONDS = ("기본",) + SINGLE + tuple("+".join(c) for c in itertools.combinations(SINGLE, 2))  # 조건 1개·2개 조합
OTHER_CELLS = ("단위 전환", "새로고침", "오류 해제", "게이트웨이 복구", "FAN·DRY→온도 모드", "화씨 ±1", "온도 범위 끝", "복수 선택 해제")
ALL_CELLS = [f"{r}×{c}" for r in list(REQ_NAME.values()) + ["변경 없음"] for c in CONDS] + list(OTHER_CELLS)
# 게이트웨이가 끊긴 동안은 제어 패널이 비활성이라(SRS의 차단 방식) 화면으로 적용할 수 없습니다. 이 칸들은 '도달 불가'로 따로 셉니다.
OPEN_FAIL_STOP = 3  # 판 열기가 이만큼 연달아 실패하면 탐색을 멈춤(2026-11-29 검수)
UNREACHABLE = [c for c in ALL_CELLS if "×" in c and "끊김" in c.split("×")[1]]

# 동작 목록이 다루는 화면 요소(docs/계약/01_동작목록.md). 그 밖의 보이는 조작 요소는 '목록 밖 요소'로 셉니다.
INVENTORY_JS = r"""() => {
  const sel = 'button, input, select, textarea, a[href], [onclick], [role=button]';
  const covered = (e) => !!e.closest('.ac-device-card') || e.matches('.btn-apply-cmd') ||
    /^(det-(power|mode|temp|fan|lock)-|unit-[cf]-btn$|btn-multi-select-trigger$)/.test(e.id || '');
  const seen = new Set(), out = [];
  for (const e of document.querySelectorAll(sel)) {
    if (!e.getClientRects().length) continue;
    // 이름표: 자기 id, 없으면 가장 가까운 상위 요소의 id + 태그 + 글자 앞부분(같은 글자의 카드 16장도 따로 셈)
    const up = e.id ? null : e.parentElement && e.parentElement.closest('[id]');
    const d = e.id ? '#' + e.id : (up ? '#' + up.id + ' ' : '') + e.tagName.toLowerCase() + ':' + (e.innerText || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 24);
    if (seen.has(d)) continue;
    seen.add(d);
    out.push({d, covered: covered(e)});
  }
  return out;
}"""


def validate_charter(ch: dict) -> tuple[list[dict], list[str]]:
    """동작 목록 밖의 동작·인자를 버립니다. (남은 단계, 버린 이유)"""
    keep, dropped = [], []
    for s in ch.get("steps", []):
        spec = ACTIONS.get(s.get("name"))
        if spec is None:
            dropped.append(f"목록 밖 동작: {s.get('name')}")
            continue
        args = s.get("args", {}) or {}
        if set(args) != set(spec["args"]):
            dropped.append(f"인자 이름이 맞지 않음: {s.get('name')} {sorted(args)}")
            continue
        bad = False
        for k, rng in spec["args"].items():
            v = args[k]
            if "~" in rng:
                lo, hi = (int(x) for x in rng.split("~"))
                bad |= not (isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi)
            elif rng == "true|false":
                bad |= not isinstance(v, bool)
            else:
                bad |= v not in rng.split("|")
        if bad:
            dropped.append(f"인자 값이 목록 밖: {s.get('name')} {args}")
            continue
        keep.append({"name": s["name"], **({"args": args} if args else {})})
    return keep, dropped


def cells_of(rec: dict) -> list[str]:
    """이 단계가 채운 조건 조합 칸."""
    if not rec.get("ok") or not rec.get("before"):
        return []
    b, a = rec["before"]["internal"], rec["state"]["internal"]
    name = rec["action"]["name"]
    args = rec["action"].get("args", {})
    out = []
    if name == "apply" and b["selected"]:
        devs = {d["id"]: d for d in b["devices"]}
        tg = [devs[k] for k in b["selected"] if k in devs]
        pend = b["pending"]
        reqs = sorted({REQ_NAME[f] for f in REQ_NAME for d in tg if pend.get(f) != d.get(f)}) or ["변경 없음"]
        conds = [c for c, on in (("잠금", any(d["locked"] for d in tg)), ("오류", any(d.get("errorCode") for d in tg)),
                                 ("VIEWER", b["role"] == "VIEWER"), ("끊김", not b["gateway_online"]),
                                 ("복수", len(tg) > 1), ("화씨", b["unit"] == "F")) if on]
        combos = (conds + ["+".join(x) for x in itertools.combinations(conds, 2)]) if conds else ["기본"]
        out += [f"{r}×{c}" for r in reqs for c in combos]
    elif name == "switch_unit" and args.get("unit") != b["unit"]:
        out.append("단위 전환")
    elif name == "refresh":
        out.append("새로고침")
    elif name == "setup_clear_error":
        out.append("오류 해제")
    elif name == "setup_gateway" and args.get("online") and not b["gateway_online"]:
        out.append("게이트웨이 복구")
    elif name == "set_mode" and b["pending"].get("mode") in ("FAN", "DRY") and args.get("mode") in oracle.TEMP_MODES:
        out.append("FAN·DRY→온도 모드")
    elif name in ("temp_up", "temp_down"):
        if b["unit"] == "F":
            out.append("화씨 ±1")
        t = b["pending"].get("setTemp")
        if isinstance(t, (int, float)) and (t <= 16.2 or t >= 29.8):
            out.append("온도 범위 끝")
    elif name == "select_card" and b["multi"] and args.get("dev_id") in b["selected"]:
        out.append("복수 선택 해제")
    return out


def hint_of(rec: dict) -> str | None:
    """단서(후보 아님): 사용자 동작이 눌렸는데 화면도 내부도 바뀌지 않음(무반응)."""
    if not rec.get("ok") or rec.get("kind") != "user" or rec["action"]["name"] in ("refresh", "apply"):
        return None
    b, a = rec["before"], rec["state"]
    if expected_noop(rec):
        return None
    if b["internal"] == a["internal"] and b["screen"]["panel"] == a["screen"]["panel"] and b["screen"]["cards"] == a["screen"]["cards"]:
        return f"무반응: {rec['action']}"
    return None


def expected_noop(rec: dict) -> bool:
    """원래 아무것도 바뀌지 않아야 하는 동작(이미 그 값인 버튼, 이미 하나만 선택된 카드 다시 누르기, 범위 끝에서 더 누르기)."""
    b = rec["before"]["internal"]
    name, args, pend = rec["action"]["name"], rec["action"].get("args", {}), b["pending"]
    if name == "select_card":
        return not b["multi"] and b["selected"] == [args.get("dev_id")]
    want = {"set_power": ("status", "OPERATION" if args.get("on") else "STOP"), "set_mode": ("mode", args.get("mode")),
            "set_fan": ("fanSpeed", args.get("fan")), "set_lock": ("locked", args.get("on"))}.get(name)
    if want:
        return pend.get(want[0]) == want[1]
    if name in ("temp_up", "temp_down"):
        t = pend.get("setTemp")
        if pend.get("mode") in ("FAN", "DRY") or not isinstance(t, (int, float)):
            return pend.get("mode") in ("FAN", "DRY")
        if b["unit"] == "F":
            f = oracle.jsround(oracle.f_of(t))
            return f >= 86 if name == "temp_up" else f <= 61
        return t >= 29.9 if name == "temp_up" else t <= 16.1
    if name == "switch_unit":
        return b["unit"] == args.get("unit")
    return False


@dataclass
class Explorer:
    browser: Browser
    target: Path
    rules: list[dict]
    run_id: str
    out_dir: Path
    budget: int
    holds: list[dict] = field(default_factory=list)
    n_actions: int = 0
    exec_errors: list[dict] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    cells: Counter = field(default_factory=Counter)
    hints: Counter = field(default_factory=Counter)
    held: Counter = field(default_factory=Counter)
    candidates: dict = field(default_factory=dict)
    occurrences: Counter = field(default_factory=Counter)
    observations: list[dict] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    inventory: list[dict] = field(default_factory=list)
    charters_done: list[dict] = field(default_factory=list)
    relations: list[dict] = field(default_factory=list)  # 관계 가설 결과(기준 밖 의심, D-41)
    walk_seen: Counter = field(default_factory=Counter)  # 무작위 길게 누르기에서 해 본 (상태 요약, 동작) 수(D-51)
    open_fail_streak: int = 0  # 판 열기 연속 실패 수(2026-11-29 검수)
    stopped: str | None = None  # 탐색을 더 할 수 없어 멈춘 이유(원장에 남김, 분석 계획 v2 4절 '실패')

    def run_charters(self, charters: list[dict]) -> None:
        with open(self.out_dir / "steps.jsonl", "a", encoding="utf-8") as f:
            for ch in charters:
                if self.n_actions >= self.budget:
                    break
                steps, dropped = validate_charter(ch)
                self.dropped += [f"{ch.get('charter_id')}: {d}" for d in dropped]
                self._one(ch, steps, f)

    def run_walks(self, rnd, walk_len: int = 40) -> int:
        """남은 예산을 '상태를 보며 무작위로 길게 누르기'에 씁니다(D-51, 'AI 없이'의 나머지 예산). 걷기 수를 돌려줌."""
        from hunter import probes
        n = 0
        with open(self.out_dir / "steps.jsonl", "a", encoding="utf-8") as f:
            while self.n_actions < self.budget and not self.stopped:
                n += 1

                def chooser(state):
                    s = probes.walk_step(state, rnd, self.walk_seen, probes.state_sig)
                    self.walk_seen[(probes.state_sig(state), s["name"])] += 1
                    return s
                self._one({"charter_id": f"CH-W{n:04d}", "goal": "상태를 보며 무작위로 길게 누르기"}, [], f, chooser=chooser,
                          max_steps=walk_len)
        return n

    def _one(self, ch: dict, steps: list[dict], f, chooser=None, max_steps: int = 0) -> dict:
        """차터 하나를 새 창에서 실행합니다. 끝 상태·안내·단계 ID·실행 오류 여부를 돌려줍니다(관계 가설 비교용).
        chooser가 있으면 steps 대신 매 단계 지금 상태를 보고 다음 동작을 고릅니다(무작위 길게 누르기, max_steps까지)."""
        if self.stopped:
            return {"state": None, "toasts": [], "ids": [], "steps": [], "complete": False}
        try:
            v = Vccs(self.browser, self.target).open()
        except Exception as e:  # noqa: BLE001 — 첫 화면부터 안 뜨는 판(2026-11-29): 멈추지 않고 단서로 남김
            self.hints[f"판을 열 수 없음: {type(e).__name__}: {str(e).splitlines()[0][:100]}"] += 1
            self.exec_errors.append({"step": None, "action": {"name": "(창 열기)"}, "error": str(e)[:200]})
            # 2026-11-29(검수): 열기 실패는 누른 수가 늘지 않아 무작위 누르기가 끝없이 돌았음 → 연달아 실패하면 탐색을 멈추고
            # 원장에 남김(분석 계획 v2 4절: 이 실행은 '실패')
            self.open_fail_streak += 1
            if self.open_fail_streak >= OPEN_FAIL_STOP:
                self.stopped = f"판을 {OPEN_FAIL_STOP}번 연달아 열지 못함"
            return {"state": None, "toasts": [], "ids": [], "steps": [], "complete": False}
        self.open_fail_streak = 0
        last, toasts, had_error = None, [], False
        if not self.inventory:
            self.inventory = v.page.evaluate(INVENTORY_JS)
        ctx = oracle.Ctx()
        done, ids, prev = [], [], set()
        new_cells = 0
        seq = iter(steps)
        try:
            while True:
                if self.n_actions >= self.budget:
                    break
                if chooser is None:
                    s = next(seq, None)
                else:
                    s = chooser(last) if len(done) < max_steps else None
                if s is None:
                    break
                self.n_actions += 1
                sid = f"E-{self.run_id}-{self.n_actions:05d}"
                rec = v.run(s, step_id=sid)
                done.append(s)
                ids.append(sid)
                rec_out = dict(rec)
                if len(done) > 1:
                    rec_out.pop("before", None)  # 바로 앞 단계의 state와 같아 기록 크기를 줄임
                rec_out["charter_id"] = ch.get("charter_id")
                f.write(json.dumps(rec_out, ensure_ascii=False) + "\n")
                last = rec["state"]
                toasts += [t["text"] for t in rec.get("toasts") or []]
                if not rec["ok"]:
                    had_error = True
                    self.exec_errors.append({"step": sid, "action": s, "error": rec["error"]})
                    continue
                for c in cells_of(rec):
                    new_cells += self.cells[c] == 0
                    self.cells[c] += 1
                h = hint_of(rec)
                if h:
                    self.hints[h] += 1
                if rec.get("page_errors") and rec.get("kind") == "setup":
                    self.hints[f"준비 동작 중 페이지 오류: {s['name']} → {rec['page_errors'][0][:120]}"] += 1
                try:
                    viol, self.unsupported, obs = oracle.evaluate(self.rules, rec, ctx, self.holds)
                except Exception as e:  # 검사 코드가 예상 못 한 상태를 만나도 탐색을 멈추지 않음(단서로 남김, 2026-11-29)
                    self.hints[f"감지기 오류(단서): {type(e).__name__}: {str(e)[:80]}"] += 1
                    viol, obs = [], []
                for err in ctx.errors:  # 검사 묶음 하나가 이상한 상태에서 멈춘 것(나머지 위반은 잡힘)
                    self.hints[f"감지기 일부 멈춤(단서): {err[:100]}"] += 1
                ctx.errors.clear()
                for o in obs:
                    self.observations.append({**o, "charter_id": ch.get("charter_id"), "steps": list(done), "step_ids": list(ids)})
                now = set()
                for x in viol:
                    k = (x["rule_id"], x["device"], x["field"], str(x["actual"]))
                    now.add(k)
                    if k in prev:
                        continue  # 앞 단계에서 이어진 같은 위반
                    if x.get("held"):
                        self.held[x["held"]] += 1
                        continue
                    key = (x["rule_id"], x["field"], x["device"] is None, s["name"])
                    self.occurrences[key] += 1
                    if key not in self.candidates:
                        self.candidates[key] = {"violation": x, "steps": list(done), "step_ids": list(ids),
                                                "charter_id": ch.get("charter_id")}
                prev = now
                if rec.get("broken"):  # 화면 스크립트가 깨진 창: 위반(페이지 오류)은 위에서 남겼고, 이 차터는 끝냄(2026-11-29)
                    had_error = True
                    self.hints[f"화면이 깨져 차터를 끝냄: {s['name']} 뒤"] += 1
                    break
        finally:
            v.close()
        self.charters_done.append({"charter_id": ch.get("charter_id"), "actions": len(done), "new_cells": new_cells,
                                   "goal": ch.get("goal", "")})
        return {"state": last, "toasts": toasts, "ids": ids, "steps": done,
                "complete": len(done) == len(steps) and not had_error}

    def run_relations(self, rels: list[dict]) -> None:
        """관계 가설: A·B 절차를 각각 새 창에서 돌려 고른 부분을 비교합니다. 실행 오류가 나거나 예산이 모자라면 판정하지 않습니다."""
        from hunter import anomaly
        with open(self.out_dir / "steps.jsonl", "a", encoding="utf-8") as f:
            for rel in rels:
                rid = str(rel.get("relation_id") or f"MR-{len(self.relations) + 1}")
                a_steps, da = validate_charter({"steps": rel.get("seq_a", [])})
                b_steps, db = validate_charter({"steps": rel.get("seq_b", [])})
                parts = [x for x in rel.get("compare", []) if x in anomaly.PARTS]
                base = {"relation_id": rid, "hypothesis": rel.get("hypothesis", ""), "heuristic": rel.get("heuristic", ""),
                        "expect": rel.get("expect", "same"), "compare": parts, "seq_a": a_steps, "seq_b": b_steps,
                        **({"probe": rel["probe"]} if rel.get("probe") else {})}
                if da or db or not a_steps or not b_steps or not parts:
                    self.relations.append({**base, "result": "버림(목록 밖 동작이거나 비교할 부분 없음)"})
                    continue
                if self.n_actions + len(a_steps) + len(b_steps) > self.budget:
                    self.relations.append({**base, "result": "예산 부족으로 안 함"})
                    continue
                ra = self._one({"charter_id": f"{rid}:A", "goal": base["hypothesis"]}, a_steps, f)
                rb = self._one({"charter_id": f"{rid}:B", "goal": base["hypothesis"]}, b_steps, f)
                if not (ra["complete"] and rb["complete"]):
                    self.relations.append({**base, "result": "실행 오류(판정 안 함)"})
                    continue
                diffs = anomaly.compare(anomaly.project(ra["state"], ra["toasts"], parts),
                                        anomaly.project(rb["state"], rb["toasts"], parts))
                broken = bool(diffs) if base["expect"] == "same" else not diffs
                self.relations.append({**base, "result": "어긋남" if broken else "맞음", "diffs": diffs,
                                       "evidence": [ra["ids"][-1], rb["ids"][-1]]})

    def coverage(self) -> dict:
        filled = [c for c in ALL_CELLS if self.cells[c]]
        unlisted = [x["d"] for x in self.inventory if not x["covered"]]
        known = set(json.loads(BASELINE.read_text(encoding="utf-8"))["known_unlisted"]) if BASELINE.exists() else set()
        reach = [c for c in ALL_CELLS if c not in UNREACHABLE]
        return {"cells_total": len(ALL_CELLS), "cells_filled": len(filled),
                "reachable_total": len(reach), "reachable_filled": sum(1 for c in reach if self.cells[c]),
                "unreachable_note": "끊김 조건 칸 36개는 게이트웨이가 끊긴 동안 패널이 비활성이라 화면으로 적용할 수 없음(SRS 차단 방식)",
                "empty_cells": [c for c in ALL_CELLS if not self.cells[c]],
                "cell_counts": {c: self.cells[c] for c in filled},
                "visible_controls": len(self.inventory), "covered_controls": len(self.inventory) - len(unlisted),
                "unlisted_controls": unlisted, "unlisted_new": [u for u in unlisted if u not in known]}

    def summary(self) -> dict:
        """탐색 설계관(3단계)에게 줄 라운드 요약의 재료."""
        cov = self.coverage()
        return {"actions_used": self.n_actions, "budget": self.budget, "empty_cells": cov["empty_cells"],
                "cells_filled": f"{cov['cells_filled']}/{cov['cells_total']}",
                "hints": dict(self.hints.most_common(10)),
                "candidates": [{"rule_id": k[0], "field": k[1], "action": k[3]} for k in self.candidates],
                "charters": self.charters_done[-10:], "exec_errors": len(self.exec_errors)}
