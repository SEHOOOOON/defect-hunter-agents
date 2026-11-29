"""자동 변이 생성기(D-54): 손으로 연습 문제를 더 만드는 대신, 고친 판 v2의 제어 코드에 흔한 실수 모양을 기계적으로 넣습니다.

- 대상: 요구사항 범위의 제어 함수만(적용·선택·복수 선택·패널 값·온도·단위·게이트웨이·오류·카드 그리기·저장·불러오기).
- 실수 모양: 비교 기호(=== ↔ !==, < ↔ <=, > ↔ >=), 논리(&& ↔ ||), 참·거짓 뒤집기, 하나 차이(length - 1 → length - 2, + 1 → + 2),
  한 줄 지우기(값 넣기·하나 더하기 줄). 줄 하나만 바꿉니다(1차 변이). 주석·문구만 바꾸는 것은 만들지 않습니다.
- 씨앗이 같으면 같은 표본이 나옵니다. 탐색팀은 이 판들의 소스를 보지 않습니다.
- '잡혔나'는 AI 없이 짧게(공통 앞부분 일부) 돌려, v2에서는 안 나오는 신고가 나오면 잡힌 것으로 셉니다(`run`).

실행: python -m evaluation.mutants make [표본 수]   → evaluation/mutants/MU-xxx/
      python -m evaluation.mutants run [예산]       → 각 변이를 AI 없이 돌려 잡힌 수(mutants/결과.json)
"""
from __future__ import annotations

import json
import random
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.bank import CLEAN  # noqa: E402

OUT = ROOT / "evaluation" / "mutants"
FUNCS = ("applyPanelCommands", "selectUnit", "toggleMultiSelectMode", "syncPanelFromSelectedDevice", "adjustPanelTemp",
         "setPanelPower", "setPanelMode", "setPanelFan", "setPanelLock", "switchTempUnit", "setGatewayState",
         "injectSelectedError", "clearSelectedError", "calculateOverview", "saveStateToLocalStorage")
OPS = [(" === ", " !== "), (" !== ", " === "), (" < ", " <= "), (" <= ", " < "), (" > ", " >= "), (" >= ", " > "),
       (" && ", " || "), (" || ", " && "), ("length - 1", "length - 2"), ("+ 1", "+ 2")]


def function_ranges(text: str) -> list[tuple[int, int]]:
    """FUNCS 함수 본문의 (시작 줄, 끝 줄). 중괄호를 세어 끝을 찾습니다."""
    lines = text.split("\n")
    out = []
    for name in FUNCS:
        for i, l in enumerate(lines):
            if re.search(rf"\bfunction {name}\(", l):
                depth, j, started = 0, i, False
                while j < len(lines):
                    depth += lines[j].count("{") - lines[j].count("}")
                    started |= "{" in lines[j]
                    if started and depth <= 0:
                        break
                    j += 1
                out.append((i + 1, j))
                break
    return out


def candidates(text: str) -> list[dict]:
    lines = text.split("\n")
    out = []
    for lo, hi in function_ranges(text):
        for k in range(lo, hi):
            l = lines[k]
            s = l.strip()
            if not s or s.startswith("//") or "showToast(" in s or "appendQALog(" in s or "innerText" in s or "`" in s:
                continue  # 문구·기록만 바꾸는 변이는 만들지 않음
            for a, b in OPS:
                if a in l:
                    out.append({"line": k, "op": f"{a.strip()} → {b.strip()}", "new": l.replace(a, b, 1)})
            for a, b in (("true", "false"), ("false", "true")):
                if re.search(rf"\b{a}\b", l):
                    out.append({"line": k, "op": f"{a} → {b}", "new": re.sub(rf"\b{a}\b", b, l, count=1)})
            if re.match(r"^\s*[\w.\[\]]+\s*(=|\+\+|\+=|-=)[^=]", l) and not re.match(r"^\s*(const|let|var|return)\b", l) and l.rstrip().endswith(";"):
                out.append({"line": k, "op": "줄 지우기", "new": None})
    return out


def unique_patch(lines: list[str], k: int, new: str | None) -> dict | None:
    """줄 k를 바꾸는 찾을 글·바꿀 글. 찾을 글이 한 번만 나오도록 앞뒤 줄을 넓힘."""
    text = "\n".join(lines)
    for c in range(0, 6):
        lo, hi = max(0, k - c), min(len(lines), k + c + 1)
        search = "\n".join(lines[lo:hi])
        if text.count(search) == 1:
            rep = lines[lo:k] + ([new] if new is not None else []) + lines[k + 1:hi]
            return {"search": search, "replace": "\n".join(rep)}
    return None


def make(n: int = 40, seed: int = 0) -> list[dict]:
    text = CLEAN.read_text(encoding="utf-8")
    lines = text.split("\n")
    cands = candidates(text)
    random.Random(60_000 + seed).shuffle(cands)
    OUT.mkdir(parents=True, exist_ok=True)
    made = []
    for c in cands:
        if len(made) >= n:
            break
        p = unique_patch(lines, c["line"], c["new"])
        if not p:
            continue
        mid = f"MU-{len(made) + 1:03d}"
        d = OUT / mid
        d.mkdir(exist_ok=True)
        variant = text.replace(p["search"], p["replace"], 1)
        (d / "virtual-controller.html").write_bytes(variant.encode("utf-8"))
        spec = {"variant_id": mid, "note": "자동 변이(1차, D-54). 연습용", "defects": [
            {"defect_id": f"{mid}-a", "type": 0, "group": "변이", "layer": "변이", "severity": "?",
             "summary": f"{c['op']} (제어 스크립트 {c['line'] + 1}행)", "patches": [p]}]}
        (d / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        made.append(spec)
    (OUT / "목록.json").write_text(json.dumps({"seed": seed, "candidates": len(cands), "made": [m["variant_id"] for m in made]},
                                            ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return made


def run(budget: int = 2500) -> dict:
    """변이마다 AI 없이 짧게 돌려, 신고가 하나라도 나오면 '잡힘'(v2에서는 신고 0이어야 하므로)."""
    res = {}
    for d in sorted(OUT.glob("MU-*/virtual-controller.html")):
        mid = d.parent.name
        r = subprocess.run([sys.executable, "-m", "hunter.run", "--target", str(d), "--charters", "deep", "--budget", str(budget),
                            "--no-ai", "--seed", "1"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        m = re.search(r"\[(R\d+)\]", r.stdout or "")
        run_id = m.group(1) if m else None
        found = 0
        if run_id and (ROOT / "runs" / run_id / "ledger.json").exists():
            led = json.loads((ROOT / "runs" / run_id / "ledger.json").read_text(encoding="utf-8"))
            found = sum(1 for f in led.get("found", []) if not f.get("known_issue"))
        res[mid] = {"run": run_id, "new_reports": found, "killed": found > 0}
        (OUT / "결과.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{mid}: {'잡힘' if found else '못 잡음'}(신고 {found}) · {run_id}", flush=True)
    k = sum(1 for v in res.values() if v["killed"])
    print(f"변이 {len(res)}개 중 잡힘 {k}개")
    return res


def tally(plan_path: Path) -> dict:
    """변이 계획(run_eval plan mutants)이 끝난 뒤: 변이마다 새 신고가 하나라도 나오면 '잡힘'(v2에서는 신고 0이어야 하므로)."""
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    res = {}
    for job in plan["jobs"]:
        if job["status"] != "끝남" or not job.get("run_id"):
            continue
        led = json.loads((ROOT / "runs" / job["run_id"] / "ledger.json").read_text(encoding="utf-8"))
        found = sum(1 for f in led.get("found", []) if not f.get("known_issue"))
        spec = json.loads((ROOT / Path(job["target"]).parent / "spec.json").read_text(encoding="utf-8"))
        res[Path(job["target"]).parent.name] = {"run": job["run_id"], "new_reports": found, "killed": found > 0,
                                                "op": spec["defects"][0]["summary"].split(" (")[0]}
    (OUT / "결과.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    k = sum(1 for v in res.values() if v["killed"])
    print(f"변이 {len(res)}개 중 잡힘 {k}개(연습용 넓이 확인, 본 평가 점수 아님)")
    return res


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["make"])[0]
    if cmd == "make":
        ms = make(int(sys.argv[2]) if len(sys.argv) > 2 else 40)
        print(f"자동 변이 {len(ms)}개 → {OUT.relative_to(ROOT)}")
    elif cmd == "tally":
        tally(Path(sys.argv[2]))
    else:
        run(int(sys.argv[2]) if len(sys.argv) > 2 else 2500)
