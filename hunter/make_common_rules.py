"""상식 규칙 후보 만들기(D-43): SRS에는 없지만 이런 제품이면 당연한 것을 기준 정리관(AI)이 '관계' 모양으로 제안합니다.

- 입력: SRS, 승인된 규칙 카드 요약, 동작 목록, 처음 상태. 제품 소스·연습 문제판·시험 문제판은 넣지 않습니다.
- 받은 후보는 고친 판에서 미리 돌려 봅니다(AI 없음). 고친 판에서도 어긋나면 '고친 판에서 어긋남'으로 표시합니다
  (규칙이 틀렸거나, 고친 판에 진짜 결함이 있거나 — 사람이 판단).
- 사람이 결정표에서 승인한 것만 `rules/상식_규칙.yaml`로 옮겨 탐색 때마다 확인합니다.

실행: python -m hunter.make_common_rules
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import jsonschema
import yaml
from playwright.sync_api import sync_playwright

from hunter import claude_runner, loop, oracle
from hunter.explore import Explorer

ROOT = Path(__file__).resolve().parents[1]
PROMPT = ROOT / "agents" / "rule_writer_common.md"
SCHEMA = ROOT / "docs" / "계약" / "schemas" / "common_rule.schema.json"
OUT = ROOT / "rules" / "상식_규칙.draft.yaml"
START = "처음 상태: 16대 모두 정지·냉방·24°C·약풍·잠금 해제, 권한 ADMIN, 게이트웨이 연결됨, 단일 선택 모드, 4번 장비가 선택된 상태, 섭씨."


def recheck() -> int:
    """이미 받은 후보를 AI 없이 고친 판에서 다시 확인합니다(비교 방법을 고친 뒤 등)."""
    doc = yaml.safe_load(OUT.read_text(encoding="utf-8"))
    check_on_clean(doc["rules"], oracle.load_rules())
    OUT.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    for c in doc["rules"]:
        print(f"  {c['cand_id']} {c['statement']} → {c['clean_check']}")
    return 0


def check_on_clean(cands: list[dict], rules: list[dict]) -> None:
    work = ROOT / "runs" / "상식규칙_사전확인"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    rels = [{"relation_id": c["cand_id"], "hypothesis": c["statement"], "heuristic": c["kind"], "seq_a": c["seq_a"],
             "seq_b": c["seq_b"], "compare": c["compare"], "expect": c["expect"]} for c in cands]
    with sync_playwright() as p:
        b = p.chromium.launch()
        ex = Explorer(b, ROOT / "target/clean_v2/virtual-controller.html", rules, "CR", work, 5000, oracle.load_holds())
        ex.run_relations(rels)
        b.close()
    res = {r["relation_id"]: r for r in ex.relations}
    for c in cands:
        r = res.get(c["cand_id"], {})
        c["clean_check"] = {"맞음": "고친 판에서 맞음", "어긋남": "고친 판에서 어긋남(사람 판단)"}.get(r.get("result"), r.get("result", "확인 안 됨"))
        c.pop("clean_diffs", None)
        if r.get("diffs"):
            c["clean_diffs"] = r["diffs"][:5]
        c.setdefault("approval", "대기")


def main() -> int:
    if "--recheck" in sys.argv:
        return recheck()
    rules = oracle.load_rules()
    srs = (ROOT / "docs/원천/01_PRODUCT_SRS.md").read_text(encoding="utf-8")
    user_input = ("## SRS\n\n" + srs + "\n\n## 이미 승인된 규칙 카드 요약\n\n" + loop.rule_summary(rules) +
                  "\n\n## 동작 목록\n\n" + loop.action_doc() + "\n## 처음 상태\n\n" + START + "\n")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    out, log = claude_runner.call("기준 정리관(상식 규칙)", PROMPT, user_input, schema, max_turns=2, timeout_s=900)
    if not out:
        print("후보를 받지 못함(형식 오류)")
        return 1
    jsonschema.validate(out, schema)
    cands = out["rules"]
    check_on_clean(cands, rules)  # 고친 판에서 미리 돌려 보기(AI 없음)
    doc = {"made": datetime.now().isoformat(timespec="seconds"), "note": "사람 승인 전 후보. 승인한 것만 rules/상식_규칙.yaml로 옮김(D-43)",
           "calls": log["calls"], "rules": cands}
    OUT.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cost = sum(c.get("total_cost_usd") or 0 for c in log["calls"])
    print(f"상식 규칙 후보 {len(cands)}개 → {OUT.relative_to(ROOT)} · 고친 판에서 맞음 "
          f"{sum(c['clean_check'] == '고친 판에서 맞음' for c in cands)}개 · AI 호출 {len(log['calls'])}회(API 환산 약 ${cost:.3f}, 실제 청구 아님)")
    for c in cands:
        print(f"  {c['cand_id']} [{c['kind']}] {c['statement']} → {c['clean_check']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
