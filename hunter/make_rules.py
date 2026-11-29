"""기준 정리관을 불러 규칙 카드 초안을 만듭니다(1단계 5번).

실행: python -m hunter.make_rules
- 입력: SRS 사본(docs/원천/01_PRODUCT_SRS.md)만 넣습니다. 제품 소스는 넣지 않습니다.
- 출력: rules/rule_cards.draft.yaml(사람 승인 전 초안), rules/questions.draft.yaml, rules/생성기록.json(호출·사용량)
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import jsonschema
import yaml

from hunter import claude_runner

ROOT = Path(__file__).resolve().parents[1]
SRS = ROOT / "docs" / "원천" / "01_PRODUCT_SRS.md"
PROMPT = ROOT / "agents" / "rule_writer.md"
SCHEMA = ROOT / "docs" / "계약" / "schemas" / "rule_card.schema.json"
OUT = ROOT / "rules"


def main() -> int:
    srs = SRS.read_text(encoding="utf-8")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    user_input = ("아래는 가상 중앙제어의 요구사항 명세서(SRS) 전문입니다. 지침에 따라 규칙 카드와 질문을 만드세요.\n\n"
                  "<SRS>\n" + srs + "\n</SRS>\n")
    out, log = claude_runner.call("기준 정리관", PROMPT, user_input, schema, max_turns=2, timeout_s=900)
    log.update({
        "when": datetime.now().isoformat(timespec="seconds"),
        "cli_version": claude_runner.cli_version(),
        "inputs": {"srs_sha256": hashlib.sha256(SRS.read_bytes()).hexdigest().upper(),
                   "prompt_sha256": hashlib.sha256(PROMPT.read_bytes()).hexdigest().upper(),
                   "schema_sha256": hashlib.sha256(SCHEMA.read_bytes()).hexdigest().upper()},
        "note": "total_cost_usd는 API로 했다면 얼마였을지의 환산 추정치이며 실제 청구액이 아닙니다(구독 실행).",
    })
    OUT.mkdir(exist_ok=True)
    (OUT / "생성기록.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out is None:
        print("실패: 구조화된 출력을 받지 못함. rules/생성기록.json을 보세요.")
        return 1
    jsonschema.validate(out, schema)
    header = "# 규칙 카드 초안(기준 정리관 AI, 사람 승인 전). 승인 전에는 탐색에 쓰지 않습니다.\n"
    (OUT / "rule_cards.draft.yaml").write_text(
        header + yaml.safe_dump(out["rules"], allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    (OUT / "questions.draft.yaml").write_text(
        "# 기준 정리관이 남긴 질문. 사람이 답하면 규칙 카드에 반영합니다.\n"
        + yaml.safe_dump(out["questions"], allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    calls = log["calls"]
    print(f"규칙 {len(out['rules'])}개, 질문 {len(out['questions'])}개, 호출 {len(calls)}회")
    for c in calls:
        print(f"  - {c['result']}: 입력 {c['input_tokens']}+캐시생성 {c['cache_creation_tokens']}+캐시읽기 {c['cache_read_tokens']}, "
              f"출력 {c['output_tokens']}, {c['seconds']}초, API 환산 {c['total_cost_usd']}, 모델 {c.get('models_used')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
