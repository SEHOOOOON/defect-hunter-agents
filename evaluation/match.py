"""매칭(PLAN 8-4): 실행에서 나온 이슈를 변형판의 심은 결함과 맞춥니다. 평가 틀 전용(정상판을 씀).

규칙(평가 전에 확정, 2026-11-28):
1. 이슈의 재현 스크립트를 **결함 X 하나만 되돌린 판**(X의 바꿈만 빼고 나머지 결함은 그대로)에서 돌립니다.
   거기서 통과하면(=증상이 사라지면) 그 이슈는 결함 X에 맞춥니다. 원인으로 맞추므로 사람의 해석이 필요 없습니다.
2. 어느 하나를 되돌려도 계속 실패하면 정상판에서 돌립니다.
   - 정상판에서도 실패: 심은 결함이 아님 → '추가 발견 또는 헛경보'(사람이 판단, PLAN 8-4)
   - 정상판에서는 통과: 결함 둘 이상이 함께 만든 증상 → '조합'(사람이 확인)
3. 같은 결함에 이슈가 여럿 맞으면 첫 번째만 '찾음'으로 세고 나머지는 '중복'으로 셉니다(재현율에는 한 번만).
4. 재현율 분모는 관측 증명을 통과한 결함만입니다(proof.json의 observable).

실행: python -m evaluation.match runs/R008 evaluation/dev_bank/DV-01
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.bank import CLEAN, apply_patches  # noqa: E402
from hunter import repro  # noqa: E402


def minus_variants(folder: Path, spec: dict) -> dict[str, Path]:
    clean = CLEAN.read_text(encoding="utf-8")
    out = {}
    mdir = folder / "minus"
    mdir.mkdir(exist_ok=True)
    for d in spec["defects"]:
        others = [x for x in spec["defects"] if x["defect_id"] != d["defect_id"]]
        p = mdir / f"{d['defect_id']}.html"
        p.write_text(apply_patches(clean, others), encoding="utf-8")
        out[d["defect_id"]] = p
    return out


# 정상판에도 있는 알려진 결함(docs/01_알려진결함_초안.md). 정상판에서도 실패하는 이슈만 이 목록과 맞춥니다.
KNOWN = [{"id": "K-03", "kind": "semantic", "rule_ids": {"R-BATCH-001-2", "R-NOTIFY-001-2"},
          "template": "N대 실내기 제어 관제점 명령이 게이트웨이로 전송되어 성공적으로 적용되었습니다."}]


def known_match(f: dict) -> str | None:
    for k in KNOWN:
        if f.get("kind") == k["kind"] and f.get("rule_id") in k["rule_ids"] and k["template"] in (f.get("signature") or ""):
            return k["id"]
    return None


def passes(script: Path, target: Path) -> bool | None:
    r = repro.run_script(script, times=1, env_target=target)[0]
    # '전제 안 맞음'(pre)은 증상이 있는지 확인 자체를 못 한 것 → 모름(2026-12-13 본 평가 전 검증, D-145). 예전엔 '증상 그대로'로 읽어 진짜 원인을 뺐음
    return None if r in (None, "pre") else (r is False)


UNSCORABLE = "짝 불명: 재현 스크립트 실행 오류(사람 확인 — 심은 결함인지 못 가림, 분석 계획 v2판 5-1)"
HALVING_FROM = 7  # 결함이 이만큼 이상인 사본(합친 사본, D-61)은 반씩 되돌려 찾음


def one_by_one(script: Path, minus: dict[str, Path], why: dict | None = None) -> list[str]:
    res = {did: passes(script, p) for did, p in minus.items()}
    if why is not None and any(r is None for r in res.values()):   # 실행 오류로 판단 못 한 판(2026-12-05 전체 점검 C2)
        why["exec_error"] = [d for d, r in res.items() if r is None]
    return [did for did, r in res.items() if r]


def causes(script: Path, minus: dict[str, Path], folder: Path, spec: dict, why: dict | None = None) -> list[str]:
    """이 재현 스크립트의 증상이 '결함 X 하나만 되돌린 사본'에서 사라지는 X들(판정 규칙 1은 그대로).
    결함이 적으면 모두 하나씩 돌려 봄. 많으면(합친 사본) 반씩 되돌려 원인을 좁힌 뒤, 마지막에 그 하나만 되돌린 사본으로 확인함
    (돌리는 횟수 n → 약 log2(n)+1).
    2026-11-29(검수) 고침 두 가지 — why에 이유를 적음:
    ① 반씩 되돌린 판에서 재현 스크립트가 실행 오류면(증상 있음·없음을 모름) 그 신고만 하나씩 방식으로 다시 셈('하나씩으로 셈').
    ② 결함 둘이 '둘 다 있어야' 생기는 증상은 반씩 방식이 하나만 짚음 → 짚은 결함 **하나만 넣은 판**에서 다시 해 봐서 증상이 안 나면
       원인 하나로 세지 않고 빈 목록을 돌려줌('여러 결함 조합', 짚은 결함은 why['pointed']). 하나씩 방식은 둘 다 짚으므로 그대로."""
    why = why if why is not None else {}
    ids = [d["defect_id"] for d in spec["defects"]]
    if len(ids) < HALVING_FROM:
        return one_by_one(script, minus, why)
    clean = CLEAN.read_text(encoding="utf-8")
    hdir = folder / "half"
    hdir.mkdir(exist_ok=True)
    cache: dict[frozenset, bool | None] = {}

    def passes_without(drop: list[str]) -> bool | None:
        key = frozenset(drop)
        if key not in cache:
            keep = [d for d in spec["defects"] if d["defect_id"] not in key]
            p = hdir / f"h{abs(hash(key)) % 10**8}.html"
            p.write_text(apply_patches(clean, keep), encoding="utf-8")
            cache[key] = passes(script, p)
        return cache[key]

    cands = list(ids)
    while len(cands) > 1:
        half = cands[:len(cands) // 2]
        r = passes_without(half)
        if r is None:  # ① 실행 오류: 반씩 방식으로는 판단 못 함
            why["how"] = "하나씩으로 셈(반씩 되돌린 판에서 실행 오류)"
            return one_by_one(script, minus, why)
        cands = half if r else cands[len(cands) // 2:]
    x = cands[0]
    rx = passes(script, minus[x])
    if rx is None:
        why["exec_error"] = [x]
        return []
    if not rx:
        return []
    only = hdir / f"only_{x}.html"  # ② 짚은 결함 하나만 넣은 판(고친 판 + X)
    only.write_text(apply_patches(clean, [d for d in spec["defects"] if d["defect_id"] == x]), encoding="utf-8")
    alone = passes(script, only)
    if alone is None:
        why["how"] = "하나씩으로 셈(하나만 넣은 판에서 실행 오류)"
        return one_by_one(script, minus, why)
    if alone:  # 그 결함 하나만으로는 증상이 안 남 → 다른 결함과 함께 만든 증상
        why["how"], why["pointed"] = "여러 결함 조합", x
        return []
    why["how"] = "반씩 되돌림 + 하나만 넣은 판 확인"
    return [x]


def match(run_dir: Path, folder: Path) -> dict:
    ledger = json.loads((run_dir / "ledger.json").read_text(encoding="utf-8"))
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    proof = json.loads((folder / "proof.json").read_text(encoding="utf-8"))
    observable = {p["defect_id"] for p in proof["proofs"] if p["observable"]}
    minus = minus_variants(folder, spec)
    rows, hit = [], {}
    outside = [{**x, "rule_id": "기준 밖", "layer": "기준 밖"} for x in ((ledger.get("outside") or {}).get("suspects") or [])]
    for f in ledger.get("found", []) + outside:  # 결함 후보(1·2층)와 기준 밖 의심(D-41)을 함께 맞추되 종류를 남김
        if not f.get("repro") or f["repro"].get("reproduced", 0) < 2 or "script" not in f["repro"]:
            continue
        script = ROOT / f["repro"]["script"]
        why: dict = {}
        matched = causes(script, minus, folder, spec, why)
        if len(matched) == 1:
            did = matched[0]
            status = "찾음" if did not in hit else "중복"
            hit.setdefault(did, f["id"])
        elif not matched and why.get("how") == "여러 결함 조합":
            did, status = None, f"조합(사람 확인): 짚은 결함 {why['pointed']} 하나만으로는 증상이 안 남"
        elif not matched and (why.get("exec_error") or (on_clean := passes(script, CLEAN)) is None):
            # 2026-12-05 전체 점검 C2: 재현 스크립트가 실행 오류라 원인을 못 가림 — 예전엔 '심은 결함 아님(헛경보 후보)'으로 떨어졌음
            did, status = None, UNSCORABLE
        elif not matched:
            k = known_match(f)
            did, status = None, ("조합(사람 확인)" if on_clean else
                                 f"알려진 결함 {k}(정상판에도 있음, 셈에서 뺌)" if k else "심은 결함 아님: 추가 발견 또는 헛경보(사람 판단)")
        else:
            did, status = ",".join(matched), "여러 결함에 걸림(사람 확인)"
        evs = [e for e in (f.get("evidence") or f.get("evidence_ids") or []) if str(e).startswith("E-")]
        first_step = int(evs[-1].rsplit("-", 1)[1]) if evs else None
        rows.append({"issue": f["id"], "rule_id": f.get("rule_id"), "layer": f.get("layer"), "kind": f.get("kind"),
                     "defect": did, "status": status, "first_action": first_step, "how": why.get("how", "하나씩"),
                     # 재현에 필요한 동작 수(D-51): 값 결함은 줄인 절차, 규칙 밖 의심은 두 절차 중 긴 쪽
                     "steps_n": len(f.get("steps") or []) or max(len(f.get("seq_a") or []), len(f.get("seq_b") or [])) or None})
    # 규칙 질문(사람 결정 2026-11-28, 결정표 2의 15번): AI가 '규칙이 비었다'고 물은 자리가 심은 결함이면 따로 적습니다.
    # 찾은 비율(재현율)에는 넣지 않습니다.
    pointed = {}
    for q in ((ledger.get("outside") or {}).get("rule_questions") or []):
        rp = q.get("repro") or {}
        if rp.get("reproduced", 0) < 2 or "script" not in rp:
            continue
        got = causes(ROOT / rp["script"], minus, folder, spec)
        if len(got) == 1:
            pointed.setdefault(got[0], q["id"])
    # 놓친 원인 '다'(판정했지만 확인에서 빠짐) 자동 분류: 2번 중 1번만 일어난 후보가 결함 하나만 되돌린 판에서 사라지면 그 결함 자리
    near = {}
    for x in ledger.get("suspects") or []:
        rp = x.get("repro") or {}
        if rp.get("reproduced") == 1 and "script" in rp:
            got = causes(ROOT / rp["script"], minus, folder, spec)
            if len(got) == 1:
                near.setdefault(got[0], x["id"])
    defects = [{"defect_id": d["defect_id"], "group": d["group"], "layer": d["layer"], "type": d["type"],
                "observable": d["defect_id"] in observable, "found_by": hit.get(d["defect_id"]),
                "pointed_by_question": pointed.get(d["defect_id"]),
                "near_miss": near.get(d["defect_id"]),
                "hard": d.get("hard"),  # 어려운 결함의 갈래(D-51: 조건 3개·누적·규모·두 길 등), 쉬운 결함은 없음
                "area": d.get("area"),  # v1 기능 / v2 기능(D-107, 봉인 때 코드가 정함)
                "first_action": min((r["first_action"] for r in rows if r["defect"] == d["defect_id"] and r["first_action"]),
                                    default=None)} for d in spec["defects"]]
    den = [d for d in defects if d["observable"]]
    result = {"run_id": ledger["run_id"], "arm": ledger["arm"], "variant": spec["variant_id"],
              "recall": f"{sum(1 for d in den if d['found_by'])}/{len(den)}",
              "issues": len(rows), "matched": sum(1 for r in rows if r["status"] in ("찾음", "중복")),
              "duplicates": sum(1 for r in rows if r["status"] == "중복"),
              "unmatched": sum(1 for r in rows if r["defect"] is None and not r["status"].startswith("알려진")),
              "known": sum(1 for r in rows if r["status"].startswith("알려진")),
              "unscorable": sum(1 for r in rows if r["status"] == UNSCORABLE),
              "pointed_by_question": len(pointed), "defects": defects, "rows": rows}
    (run_dir / f"match_{spec['variant_id']}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("variant_folder")
    a = ap.parse_args(argv)
    r = match(Path(a.run).resolve(), Path(a.variant_folder).resolve())
    print(f"{r['run_id']} × {r['variant']}: 재현율 {r['recall']} · 이슈 {r['issues']}건(맞음 {r['matched']}, 중복 {r['duplicates']}, "
          f"안 맞음 {r['unmatched']})")
    for d in r["defects"]:
        q = f" · 규칙 질문 {d['pointed_by_question']}이 자리를 짚음(찾은 비율에는 안 넣음)" if d.get("pointed_by_question") else ""
        print(f"  {d['defect_id']} ({d['group']}·{d['layer']}): {'찾음 ' + d['found_by'] if d['found_by'] else '놓침'}{q}"
              f"{' · 처음 나온 동작 ' + str(d['first_action']) + '번째' if d['first_action'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
