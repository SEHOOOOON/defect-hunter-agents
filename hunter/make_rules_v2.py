"""기준 정리관을 불러 규칙 카드 v2 초안을 만듭니다(v2, 2026-11-30 D-97 뒤).

실행: python -m hunter.make_rules_v2
- 입력: 승인된 SRS v2(docs/v2/02_PRODUCT_SRS_v2.md)의 범위·개요·8~14-1절·부록, 승인된 v1 규칙 카드 요약(중복을 피하려고). 제품 소스는 넣지 않습니다.
- 출력: rules/v2/rule_cards.draft.yaml(사람 승인 전), rules/v2/questions.draft.yaml, rules/v2/생성기록.json(호출·사용량)
- v1 카드(rules/rule_cards.yaml)는 그대로 이어 씀(이 스크립트는 v2에서 새로 생긴·넓어진 부분만 만듦).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import jsonschema
import yaml

from hunter import claude_runner

ROOT = Path(__file__).resolve().parents[1]
SRS = ROOT / "docs" / "v2" / "02_PRODUCT_SRS_v2.md"
V1 = ROOT / "rules" / "rule_cards.yaml"
PROMPT = ROOT / "agents" / "rule_writer_v2.md"
SCHEMA = ROOT / "docs" / "계약" / "schemas" / "rule_card_v2.schema.json"
OUT = ROOT / "rules" / "v2"


def srs_parts(text: str) -> str:
    """1절(범위)·2절(개요)·8~14-1절·부록만. v1 요구사항 3~7절은 v1 카드가 있으므로 뺌(부록이 바뀐 점을 알려 줌)."""
    parts = re.split(r"(?m)^(?=## )", text)
    keep = [p for p in parts if re.match(r"## (1|2|8|9|10|11|12|13|14|14-1|15|16)\. |## 부록", p)]
    return "\n".join(keep)


def v1_summary() -> str:
    cards = yaml.safe_load(V1.read_text(encoding="utf-8"))
    return "\n".join(f"- {c['id']} [{c['template']}·{c.get('layer', '')}] {c.get('note', '')}" for c in cards if c.get("approval") == "승인")


def main() -> int:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    user_input = ("아래는 승인된 SRS v2의 해당 절과, 이미 승인된 v1 규칙 카드 요약입니다. 지침에 따라 v2 규칙 카드와 질문을 만드세요.\n\n"
                  "<SRS_v2>\n" + srs_parts(SRS.read_text(encoding="utf-8")) + "\n</SRS_v2>\n\n"
                  "<v1_승인_규칙_요약>\n" + v1_summary() + "\n</v1_승인_규칙_요약>\n")
    out, log = claude_runner.call("기준 정리관", PROMPT, user_input, schema, max_turns=2, timeout_s=1200)
    log.update({
        "when": datetime.now().isoformat(timespec="seconds"),
        "cli_version": claude_runner.cli_version(),
        "inputs": {name: hashlib.sha256(p.read_bytes()).hexdigest().upper() for name, p in
                   (("srs_v2", SRS), ("v1_cards", V1), ("prompt", PROMPT), ("schema", SCHEMA))},
        "input_chars": len(user_input),
        "note": "total_cost_usd는 API로 했다면 얼마였을지의 환산 추정치이며 실제 청구액이 아닙니다(구독 실행).",
    })
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "생성기록.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out is None:
        print("실패: 구조화된 출력을 받지 못함. rules/v2/생성기록.json을 보세요.")
        return 1
    jsonschema.validate(out, schema)
    (OUT / "rule_cards.draft.yaml").write_text(
        "# 규칙 카드 v2 초안(기준 정리관 AI, 사람 승인 전). v2에서 새로 생긴·넓어진 부분만. v1 카드는 rules/rule_cards.yaml 그대로.\n"
        + yaml.safe_dump(out["rules"], allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    (OUT / "questions.draft.yaml").write_text(
        "# 기준 정리관이 남긴 질문(v2). 사람이 답하면 규칙 카드에 반영합니다.\n"
        + yaml.safe_dump(out["questions"], allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    calls = log["calls"]
    print(f"규칙 {len(out['rules'])}개, 질문 {len(out['questions'])}개, 호출 {len(calls)}회, "
          f"API 환산 ${sum(c.get('total_cost_usd') or 0 for c in calls):.3f}(실제 청구 아님)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
