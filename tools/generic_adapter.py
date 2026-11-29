"""실무 숙제 5(docs/점검/다음_판_할일.md) 시제품: AI 동작 목록 초안의 '요소 이름표'만으로 누르는 일반 조작기.

- 사람이 쓴 조작기(hunter/vccs.py)는 동작마다 선택자를 사람이 적었습니다. 일반 조작기는 AI 초안(tools/out/동작목록_초안.json)의
  이름표 목록에서, **인자 값이 이름표 글자에 들어 있는 것**을 고르는 규칙 하나로 누릅니다(예: 모드 COOL → 'cool'이 든 이름표).
  켜기/끄기는 on/off, 장비 번호는 이름표의 N을 그 번호로 바꿈. 이름표 '#구역 태그:글자'는 그 구역 안에서 그 글자를 가진 태그를 누름.
- 확인: 같은 동작 절차를 사람이 쓴 조작기와 일반 조작기로 각각 새 창에서 돌려, 끝 상태(장비 값·대기값·선택·단위)가 같은지 셈.
- 시험 도구(오류 넣기 등)와 판 상태 읽기는 사람이 쓴 것을 그대로 씀(이번 실험은 '사용자 동작 누르기'만 일반화).

실행: python tools/generic_adapter.py [절차 수(기본 30)]  → tools/out/일반_조작기_비교.md
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter.vccs import ActionError, Vccs  # noqa: E402

DRAFT = ROOT / "tools" / "out" / "동작목록_초안.json"
TARGET = ROOT / "target" / "clean_v2" / "virtual-controller.html"
OUT = ROOT / "tools" / "out"

# 우리 동작 이름 → 초안의 어떤 동작인지 찾는 단서(초안 이름이 아니라 초안이 가리키는 요소로 찾음: action_draft.TRUTH와 같은 생각)
WHICH = {"select_card": r"device-card", "toggle_multi": r"multi-select", "set_power": r"power", "set_mode": r"det-mode",
         "temp_up": r"temp-up", "temp_down": r"temp-down", "set_fan": r"det-fan", "set_lock": r"lock-(on|off)",
         "apply": r"적용", "switch_unit": r"unit-[cf]"}


def _labels(draft: dict) -> list[str]:
    return [e for a in draft["actions"] if a["kind"] == "사용자 동작" for e in a["elements"]]


def pick(labels: list[str], name: str, args: dict) -> str | None:
    """이름표 목록에서 이 동작·인자에 맞는 이름표 하나(규칙: 동작 단서가 들어 있고, 인자 값 글자가 들어 있는 것)."""
    cands = [lb for lb in labels if re.search(WHICH[name], lb)]
    if not cands:
        return None
    if name == "select_card":
        n = int(args["dev_id"])
        exact = [lb for lb in cands if re.search(rf"#device-card-{n}\b", lb)]
        if exact:
            return exact[0]
        pattern = next((lb for lb in cands if "-N" in lb or "N=" in lb or re.search(r"device-card-\d", lb)), cands[0])
        return re.sub(r"device-card-(N|\d+)", f"device-card-{n}", pattern, count=1)
    token = None
    for k, v in args.items():
        token = ("on" if v else "off") if isinstance(v, bool) else str(v).lower()
    if token is None:
        return cands[0]
    hit = [lb for lb in cands if re.search(rf"[-_#]{re.escape(token)}(\b|-|$)", lb.lower())]
    return hit[0] if hit else None


class GenericVccs(Vccs):
    """사용자 동작만 이름표로 누름. 나머지(시험 도구·상태 읽기·새로고침)는 사람이 쓴 조작기 그대로."""

    def __init__(self, browser, target, labels: list[str]):
        super().__init__(browser, target)
        self.labels = labels

    def _press(self, name: str, **args) -> None:
        lb = pick(self.labels, name, args)
        if lb is None:
            raise ActionError(f"초안에 맞는 요소 없음: {name} {args}")
        m = re.match(r"^(#[\w-]+)(?:\s+(\w+):(.*))?$", lb.split(" (")[0].strip())
        if not m:
            raise ActionError(f"이름표를 못 읽음: {lb}")
        area, tag, text = m.group(1), m.group(2), (m.group(3) or "").strip()
        p = self._p()
        if not tag:
            loc = p.locator(area)
        else:
            # 화면 요소 목록을 만들 때와 같은 '누를 수 있는 요소' 기준으로 그 구역 안에서 찾음(첫 div를 누르면 카드가 안 골라졌음)
            loc = p.locator(area).locator(f"{tag}[onclick], {tag}[role=button], {tag}:is(button, input, select, textarea, a[href])")
            if tag and text and name != "select_card":  # 카드 글자는 상태에 따라 바뀌어 글자로 찾지 않음
                loc = loc.filter(has_text=text.split()[0])
        try:
            loc.first.click(timeout=3000)
        except Exception as e:  # noqa: BLE001
            raise ActionError(f"못 누름: {lb} ({str(e).splitlines()[0][:80]})")

    def select_card(self, dev_id): self._press("select_card", dev_id=dev_id)  # noqa: E704
    def toggle_multi(self): self._press("toggle_multi")  # noqa: E704
    def set_power(self, on): self._press("set_power", on=on)  # noqa: E704
    def set_mode(self, mode): self._press("set_mode", mode=mode)  # noqa: E704
    def temp_up(self): self._press("temp_up")  # noqa: E704
    def temp_down(self): self._press("temp_down")  # noqa: E704
    def set_fan(self, fan): self._press("set_fan", fan=fan)  # noqa: E704
    def set_lock(self, on): self._press("set_lock", on=on)  # noqa: E704
    def apply(self): self._press("apply")  # noqa: E704
    def switch_unit(self, unit): self._press("switch_unit", unit=unit)  # noqa: E704


def sequences(n: int, seed: int = 7) -> list[list[dict]]:
    rnd = random.Random(seed)
    S = lambda nm, **a: {"name": nm, **({"args": a} if a else {})}  # noqa: E731
    pool = [lambda: S("select_card", dev_id=rnd.randint(1, 16)), lambda: S("toggle_multi"), lambda: S("set_power", on=rnd.random() < .5),
            lambda: S("set_mode", mode=rnd.choice(["COOL", "HEAT", "FAN", "DRY", "AUTO"])), lambda: S("temp_up"), lambda: S("temp_down"),
            lambda: S("set_fan", fan=rnd.choice(["LOW", "MED", "HIGH", "AUTO"])), lambda: S("set_lock", on=rnd.random() < .5),
            lambda: S("apply"), lambda: S("switch_unit", unit=rnd.choice(["C", "F"]))]
    out = []
    for _ in range(n):
        seq = [S("select_card", dev_id=rnd.randint(1, 16))] + [rnd.choice(pool)() for _ in range(rnd.randint(4, 10))] + [S("apply")]
        out.append(seq)
    return out


def _end(v: Vccs, seq: list[dict]) -> tuple[dict, int]:
    errs = 0
    for s in seq:
        errs += not v.run(s)["ok"]
    i = v.read_state()["internal"]
    keep = ("id", "status", "mode", "setTemp", "fanSpeed", "locked")
    return {"devices": [{k: d.get(k) for k in keep} for d in i["devices"]], "pending": {k: i["pending"].get(k) for k in keep},
            "selected": i["selected"], "unit": i["unit"], "multi": i["multi"]}, errs


def main(argv=None) -> int:
    from playwright.sync_api import sync_playwright
    n = int((argv or sys.argv[1:] or ["30"])[0])
    labels = _labels(json.loads(DRAFT.read_text(encoding="utf-8"))["draft"])
    seqs = sequences(n)
    same, rows = 0, []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for k, seq in enumerate(seqs, 1):
            h = Vccs(b, TARGET).open()
            g = GenericVccs(b, TARGET, labels).open()
            try:
                eh, xh = _end(h, seq)
                eg, xg = _end(g, seq)
            finally:
                h.close()
                g.close()
            ok = eh == eg
            same += ok
            rows.append({"n": k, "steps": len(seq), "same": ok, "exec_errors_hand": xh, "exec_errors_generic": xg})
        b.close()
    picked = {nm: pick(labels, nm, a) for nm, a in [("select_card", {"dev_id": 7}), ("set_mode", {"mode": "DRY"}), ("set_power", {"on": True}),
                                                    ("set_fan", {"fan": "MED"}), ("set_lock", {"on": False}), ("apply", {}),
                                                    ("switch_unit", {"unit": "F"}), ("temp_up", {}), ("toggle_multi", {})]}
    L = ["# 일반 조작기 비교(실무 숙제 5 시제품)", "",
         f"- 같은 동작 절차 {n}개(각 6~12동작, 씨앗 7)를 사람이 쓴 조작기와 **AI 초안 이름표만 쓰는 일반 조작기**로 각각 새 창에서 돌림",
         f"- **끝 상태(장비 값·대기값·선택·단위·복수 선택)가 같은 절차 {same}/{n}개**", "",
         "## 일반 조작기가 고른 요소(예)", ""] + [f"- {k}: `{v}`" for k, v in picked.items()] + [
         "", "## 절차별", "", "| # | 동작 수 | 끝 상태 같음 | 실행 오류(사람) | 실행 오류(일반) |", "|---|---|---|---|---|"]
    L += [f"| {r['n']} | {r['steps']} | {'예' if r['same'] else '아니오'} | {r['exec_errors_hand']} | {r['exec_errors_generic']} |" for r in rows]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "일반_조작기_비교.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"끝 상태 같은 절차 {same}/{n} → tools/out/일반_조작기_비교.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
