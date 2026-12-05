"""평가 틀: 변형판 만들기 · 힌트 검사 · 관측 증명 (PLAN 4-4, D-22, D-24).

개발용 결함 은행(evaluation/dev_bank/, 보이는 곳)과 평가용 결함 은행(../p3-sealed/, 봉인)이 같은 틀을 씁니다.
정상판은 이 평가 틀만 씁니다(탐색팀은 보지 않음).

변형 명세(spec.json) 형식 — 4단계의 블라인드 출제자도 이 형식으로 냅니다:
{
  "variant_id": "DV-01",
  "defects": [{
    "defect_id": "DV-01-a", "type": 19, "group": "다", "layer": "1층", "severity": "Major",
    "summary": "무엇이 잘못되는지(사람이 읽는 글)",
    "patches": [{"search": "정상판에 정확히 한 번 나오는 글", "replace": "바꿀 글"}],
    "observe": {"steps": [동작 목록 형식], "expect": {"kind": "value", "rule_id": "R-...", "field": "..."}}
               또는 {"kind": "toast", "contains": "변형판에서만 나오는 안내 글"}
  }]
}

실행: python -m evaluation.bank build evaluation/dev_bank/DV-01
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import engine, oracle  # noqa: E402
from hunter.explore import validate_charter  # noqa: E402

# 평가 틀의 정상판(2026-12-02, D-105): v2 본 평가는 v2 바탕 페이지. v1 본 평가의 고친 판은 CLEAN_V1(태그 p3-v1-final에서 그대로 재현).
# 조작·판정은 hunter.engine이 판을 보고 고름(v2 표시가 있으면 v2 조작·v1+v2 판정, 없으면 v1과 똑같이)
CLEAN_V1 = ROOT / "target/clean_v2/virtual-controller.html"  # 고친 판 v2(D-56) — 이름의 'v2'는 v1 본 평가 때의 두 번째 고친 판이라는 뜻
CLEAN = ROOT / "target/v2_base/virtual-controller.html"
HINT_WORDS = re.compile(r"bug|inject|defect|mutant|mutation|fault|seeded|planted|결함|버그|주입|변형|오류\s*심|심은", re.I)
COMMENT = re.compile(r"//|/\*|\*/|<!--")
TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[가-힣]+")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest().upper()


def apply_patches(text: str, defects: list[dict]) -> str:
    for d in defects:
        for p in d["patches"]:
            n = text.count(p["search"])
            if n != 1:
                raise ValueError(f"{d['defect_id']}: 찾을 글이 정상판에 {n}번 나옴(정확히 1번이어야 함): {p['search'][:60]!r}")
            text = text.replace(p["search"], p["replace"], 1)
    return text


def hint_check(clean: str, variant: str) -> list[str]:
    """정상판과의 차이에서 주석·힌트가 되는 이름을 찾습니다(D-24). 찾으면 반려 사유 목록을 돌려줍니다."""
    problems = []
    known = set(TOKEN.findall(clean))  # 정상판에 이미 있는 이름(예: injectSelectedError)은 힌트로 치지 않음
    for line in difflib.unified_diff(clean.split("\n"), variant.split("\n"), lineterm="", n=0):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        body = line[1:]
        if COMMENT.search(body):
            problems.append(f"주석이 들어감: {body.strip()[:80]}")
        new_hints = [t for t in TOKEN.findall(body) if t not in known and HINT_WORDS.search(t)]
        if new_hints:
            problems.append(f"힌트가 되는 이름·낱말 {new_hints}: {body.strip()[:80]}")
    return problems


def observe(browser, target: Path, steps: list[dict], expect: dict) -> dict:
    """steps를 새 창에서 실행하고, 기대한 증상이 보이는지 봅니다."""
    rules = oracle.load_rules()
    v = engine.open_vccs(browser, target)
    ctx = engine.new_ctx(target)
    toasts, hit, errors = [], None, []
    try:
        for i, s in enumerate(steps):
            rec = v.run(s)
            if not rec["ok"]:
                errors.append(f"{i}: {rec['error']}")
                continue
            toasts += [t["text"] for t in rec["toasts"]]
            if expect["kind"] == "value" and hit is None:
                viol, _, _ = engine.evaluate(rules, rec, ctx)
                m = [x for x in viol if x["rule_id"] == expect["rule_id"] and x["field"] == expect["field"]]
                if m:
                    hit = {"step": i, "device": m[0]["device"], "expected": str(m[0]["expected"]), "actual": str(m[0]["actual"])[:120]}
    finally:
        v.close()
    seen = hit is not None if expect["kind"] == "value" else any(expect["contains"] in t for t in toasts)
    return {"seen": seen, "hit": hit, "toasts": toasts[-5:], "exec_errors": errors}


def build(folder: Path, clean_path: Path = CLEAN) -> dict:
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    clean_b = clean_path.read_bytes()
    clean = clean_b.decode("utf-8")
    variant = apply_patches(clean, spec["defects"])
    problems = hint_check(clean, variant)
    out = folder / "virtual-controller.html"
    out.write_bytes(variant.encode("utf-8"))
    proofs = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for d in spec["defects"]:
            steps, dropped = validate_charter({"steps": d["observe"]["steps"]})
            if dropped:
                problems.append(f"{d['defect_id']}: 관측 절차에 목록 밖 동작 {dropped}")
            if d["observe"]["expect"]["kind"] == "diff":
                from evaluation.seal import differs  # 규칙과 무관한 관측(정상판과의 차이, D-39와 같은 방식)
                on_v = {"seen": differs(browser, out, clean_path, steps)}
                on_c = {"seen": differs(browser, clean_path, clean_path, steps)}  # 정상판끼리는 같아야 함
            else:
                on_v = observe(browser, out, steps, d["observe"]["expect"])
                on_c = observe(browser, clean_path, steps, d["observe"]["expect"])
            ok = on_v["seen"] and not on_c["seen"]
            if not ok:
                problems.append(f"{d['defect_id']}: 관측 증명 실패(변형판에서 보임 {on_v['seen']}, 정상판에서 보임 {on_c['seen']})")
            proofs.append({"defect_id": d["defect_id"], "observable": ok, "variant": on_v, "clean": on_c})
        browser.close()
    result = {"variant_id": spec["variant_id"], "clean_sha256": sha(clean_b), "variant_sha256": sha(variant.encode("utf-8")),
              "diff_lines": sum(1 for l in difflib.unified_diff(clean.split("\n"), variant.split("\n"), lineterm="", n=0)
                                if l[:1] in "+-" and l[:3] not in ("+++", "---")),
              "hint_problems": [x for x in problems if "주석" in x or "힌트" in x],
              "problems": problems, "accepted": not problems, "proofs": proofs}
    (folder / "proof.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="변형판 만들기·힌트 검사·관측 증명")
    ap.add_argument("cmd", choices=["build"])
    ap.add_argument("folders", nargs="+")
    a = ap.parse_args(argv)
    bad = 0
    for f in a.folders:
        r = build(Path(f).resolve())
        print(f"{r['variant_id']}: {'통과' if r['accepted'] else '반려'} · 바뀐 줄 {r['diff_lines']} · "
              f"관측 {sum(p['observable'] for p in r['proofs'])}/{len(r['proofs'])}" + "".join(f"\n  - {x}" for x in r["problems"]))
        bad += not r["accepted"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
