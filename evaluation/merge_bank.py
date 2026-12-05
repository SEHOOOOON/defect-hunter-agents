"""시험 문제 결함을 사본 몇 장으로 합치기(D-61, D-62): 보통 결함(EV-*) → MN-01·MN-02…, 어려운 결함(HV-*) → MH-01….

- 왜: 결함 36개를 사본 19개에 나눠 두면 본 평가가 85번(약 하루)이 됨. 한 사본에 여럿을 넣으면 실행 한 번에 여러 결함을 시험함
  (프로그램 하나에 결함을 많이 심는 LAVA-M·Magma와 같은 방식).
- 어떻게: 결함을 정해진 순서(봉인 폴더의 판 이름 순, 판 안에서는 명세 순)로 **하나씩** 넣어 보고, 첫 사본부터 차례로 시도:
  ① 같은 코드 줄을 이미 다른 결함이 바꿨으면 그 사본에는 못 넣음, ② 넣은 사본과 넣기 전 사본이 그 결함의 관측 절차로 다르지 않으면(가려짐)
  못 넣음, ③ 넣었더니 앞서 넣은 결함이 가려지면(그 결함만 뺀 사본과 차이가 없어지면) 못 넣음,
  ④ **같은 모양**(2026-11-29 검수 8번, 사용자 '사본 늘리기'): 관측 절차를 판정 코드에 대어 나온 위반의 모양(규칙·값 이름·장비/화면·
  동작 이름 — 탐색이 후보를 하나로 묶는 열쇠와 같음)이나 적용 안내 문구 틀이 이미 그 사본에 넣은 결함과 겹치면 못 넣음
  (탐색은 같은 모양의 둘째 결함을 신고하지 않으므로).
  못 넣으면 다음 사본으로, 모든 사본이 안 되면 새 사본(상한까지). 결함 하나만 넣은 판에서도 차이가 안 보이면 뺌.
- 출제 때 받은 판정(관측 증명, 어려움 여부)은 결함 하나 기준이었음. '어려움' 꼬리표는 출제 때 정한 것을 그대로 씀
  (합친 뒤에는 다시 재지 않음 → 결과 보고서의 한계, D-62 ④).
- 봉인: 결과는 ../p3-sealed/<사본>/(정답)과 ../p3-sealed/targets/<사본>/(탐색할 판만), 사본 목록은 targets/사본_목록.json(이름·종류만).
  화면에는 수와 사유 분류만 찍음.

실행: python -m evaluation.merge_bank [--count-only]   (--count-only: 사본은 만들지 않고 같은 모양 겹침 수만 셈)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.bank import CLEAN  # noqa: E402
from evaluation.seal import SEALED, apply_one, differs  # noqa: E402
from hunter import oracle  # noqa: E402
from hunter.claude_runner import DEFAULT_MODEL  # noqa: E402
from hunter.explore import validate_charter  # noqa: E402
from hunter.semantic import template  # noqa: E402
from hunter import engine  # noqa: E402

# (종류, 봉인 폴더 접두사, 사본 이름 접두사, 사본 상한). 상한: 사용자가 받아들인 사본 수(3~4장)를 넘지 않게
GROUPS = [("보통", "EV", "MN", 3), ("어려움", "HV", "MH", 2)]


def load(prefix: str, src: Path = SEALED) -> list[dict]:
    out = []
    for f in sorted(src.glob(f"{prefix}-*/spec.json")):
        spec = json.loads(f.read_text(encoding="utf-8"))
        for d in spec["defects"]:
            out.append({**d, "from_variant": spec["variant_id"], "author_model": spec.get("author_model") or DEFAULT_MODEL})
    return out


def _w(path: Path, text: str) -> Path:
    path.write_bytes(text.encode("utf-8"))  # 바이트 그대로(LF)
    return path


def _keys(browser, board: Path, steps: list[dict], rules: list[dict]) -> list[set]:
    """관측 절차의 단계마다 (위반 모양들 ∪ 안내 문구 틀들)."""
    v = engine.open_vccs(browser, board)
    ctx, out = engine.new_ctx(board), []
    try:
        for s in steps:
            rec = v.run(s)
            ks = set()
            if rec["ok"]:
                viol, _, _ = engine.evaluate(rules, rec, ctx, [])
                ks |= {("위반", x["rule_id"], x["field"], x["device"] is None, s["name"]) for x in viol}
                ks |= {("문구", template(t["text"])) for t in rec.get("toasts") or []}
            out.append(ks)
    finally:
        v.close()
    return out


def shape_keys(browser, board: Path, clean_board: Path, steps: list[dict], rules: list[dict]) -> set:
    """결함 하나만 넣은 판에서만 나오는 모양(같은 단계의 고친 판 모양은 뺌)."""
    a, b = _keys(browser, board, steps, rules), _keys(browser, clean_board, steps, rules)
    return set().union(*[x - y for x, y in zip(a, b)]) if a else set()


def try_add(browser, copy: dict, d: dict, steps: list[dict], keys: set, clean: str, work: Path) -> str | None:
    """사본에 결함을 넣어 봄. 넣으면 None, 못 넣으면 이유."""
    nxt = apply_one(copy["text"], d)
    if nxt is None:
        return "다른 결함과 같은 곳을 바꿈"
    used = set().union(*[k for _, _, k in copy["acc"]]) if copy["acc"] else set()
    if keys & used:
        return "같은 모양"
    if not differs(browser, _w(work / "full.html", nxt), _w(work / "prev.html", copy["text"]), steps):
        return "가려짐"
    for a, a_steps, _ in copy["acc"]:
        minus = clean
        for o, _, _ in copy["acc"]:
            if o is not a:
                minus = apply_one(minus, o)
        minus = apply_one(minus, d)
        if minus is None or not differs(browser, work / "full.html", _w(work / "minus.html", minus), a_steps):
            return "앞 결함을 가림"
    copy["acc"].append((d, steps, keys))
    copy["text"] = nxt
    return None


def build_group(browser, kind: str, pre: str, cap: int, defects: list[dict], clean: str, rules: list[dict],
                count_only: bool = False, dst: Path = SEALED) -> dict:
    work = dst / f"_merge_work_{pre}"
    work.mkdir(parents=True, exist_ok=True)
    clean_p = _w(work / "clean.html", clean)
    copies: list[dict] = []
    verdicts, shapes = [], []
    for order, d in enumerate(defects, 1):
        steps, dropped = validate_charter({"steps": (d.get("observe") or {}).get("steps", [])})
        v = {"order": order, "defect_id": d["defect_id"], "from_variant": d["from_variant"], "group": d.get("group"), "layer": d.get("layer")}
        alone = apply_one(clean, d)
        if dropped or not steps:
            v["status"] = "뺌: 관측 절차에 목록 밖 동작"
        elif alone is None:
            v["status"] = "뺌: 고친 판에 안 들어감"
        else:
            keys = shape_keys(browser, _w(work / "alone.html", alone), clean_p, steps, rules)
            shapes.append((d["defect_id"], keys))
            if count_only:
                v["status"] = "셈만"
            else:
                tried = []
                for c in copies:
                    why = try_add(browser, c, d, steps, keys, clean, work)
                    if why is None:
                        v["status"], v["copy"] = "받음", c["name"]
                        break
                    tried.append(why)
                else:
                    if len(copies) < cap:
                        c = {"name": f"{pre}-{len(copies) + 1:02d}", "text": clean, "acc": []}
                        why = try_add(browser, c, d, steps, keys, clean, work)
                        if why is None:
                            copies.append(c)
                            v["status"], v["copy"] = "받음", c["name"]
                        else:
                            v["status"] = "뺌: 결함 하나만 넣어도 차이가 안 보임" if why == "가려짐" else f"뺌: {why}"
                    else:
                        v["status"] = "뺌: 사본 상한에 닿음(" + "·".join(sorted(set(tried))) + ")"
                if v["status"] == "받음" and tried:
                    v["moved_because"] = tried  # 앞 사본에 못 넣은 이유(같은 모양 등)
        verdicts.append(v)
        print(f"  {kind}: {order}번째 결함 → {v['status']}{(' ' + v.get('copy', '')) if v.get('copy') else ''}", flush=True)
    overlap = sum(1 for i in range(len(shapes)) for j in range(i + 1, len(shapes)) if shapes[i][1] & shapes[j][1])
    no_shape = sum(1 for _, k in shapes if not k)
    res = {"kind": kind, "offered": len(defects), "same_shape_pairs": overlap, "no_shape": no_shape}
    if count_only:
        return res
    for c in copies:
        folder = dst / c["name"]
        folder.mkdir(parents=True, exist_ok=True)
        _w(folder / "virtual-controller.html", c["text"])
        spec = {"variant_id": c["name"], "kind": kind, "merged_from": sorted({d["from_variant"] for d, _, _ in c["acc"]}),
                "author_model": "섞임(결함마다 적음)", "defects": [d for d, _, _ in c["acc"]]}
        (folder / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        proof = {"variant_id": c["name"], "variant_sha256": hashlib.sha256(c["text"].encode("utf-8")).hexdigest().upper(),
                 "proofs": [{"defect_id": d["defect_id"], "observable": True} for d, _, _ in c["acc"]],
                 "verdicts": [x for x in verdicts if x.get("copy") == c["name"]]}
        (folder / "proof.json").write_text(json.dumps(proof, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tdir = dst / "targets" / c["name"]
        tdir.mkdir(parents=True, exist_ok=True)
        _w(tdir / "virtual-controller.html", c["text"])
    (dst / f"merge_order_{pre}.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    dropped = Counter(x["status"].split("(")[0].removeprefix("뺌: ") for x in verdicts if x["status"].startswith("뺌"))
    res.update(accepted=sum(len(c["acc"]) for c in copies), dropped=dict(dropped),
               moved=sum(1 for x in verdicts if x.get("moved_because")),
               copies=[{"name": c["name"], "accepted": len(c["acc"]),
                        "by_group": dict(Counter(d.get("group") for d, _, _ in c["acc"])),
                        "hard": sum(1 for d, _, _ in c["acc"] if d.get("hard")),
                        "by_author": dict(Counter(d.get("author_model") for d, _, _ in c["acc"]))} for c in copies])
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count-only", action="store_true", help="사본은 만들지 않고 같은 모양 겹침 수만 셈")
    ap.add_argument("--practice", metavar="OUT",
                    help="봉인 밖 연습: 연습 문제판(evaluation/dev_bank/DV-*)을 OUT 폴더에 합침(본 평가 전 미리 잇기·반씩 되돌리기 검증용)")
    a = ap.parse_args(argv)
    src, dst, groups = SEALED, SEALED, GROUPS
    if a.practice:
        src, dst = ROOT / "evaluation" / "dev_bank", ROOT / a.practice
        dst.mkdir(parents=True, exist_ok=True)
        groups = [("연습", "DV", "MP", 3)]
    clean = CLEAN.read_text(encoding="utf-8")
    rules = oracle.load_rules()
    out = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for kind, prefix, pre, cap in groups:
            out.append(build_group(b, kind, pre, cap, load(prefix, src), clean, rules, a.count_only, dst))
        b.close()
    if not a.count_only:
        man_f = dst / "targets" / "MANIFEST.json"
        man = json.loads(man_f.read_text(encoding="utf-8")) if man_f.exists() else {}
        listing = []
        for r in out:
            for c in r["copies"]:
                f = dst / "targets" / c["name"] / "virtual-controller.html"
                man[f"targets/{c['name']}/virtual-controller.html"] = hashlib.sha256(f.read_bytes()).hexdigest().upper()
                listing.append({"name": c["name"], "kind": r["kind"]})
        man_f.write_text(json.dumps(man, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (dst / "targets" / "사본_목록.json").write_text(json.dumps(listing, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (dst / "summary_merge.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for r in out:  # 수와 사유 분류만(내용은 봉인)
        print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
