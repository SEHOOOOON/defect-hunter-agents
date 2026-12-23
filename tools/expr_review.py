"""식 대조(D-182 점검표): 카드 글과 지금 식을 AI가 견줘 '빠진 것'과 고친 식을 제안. 바로 넣지 않고 tools/out/식_대조.json에만 남김 — 사람이 결함 없는 판 기록에 대어 본 뒤 식_고침.yaml로 옮김.

결함·정답·옛 검사 코드는 넣지 않음(입력은 expr_draft와 같은 요구사항·답·동작 목록·사전·공통 식 + 카드 + 지금 식).
실행: python tools/expr_review.py <카드 번호 목록 파일> --dry   (호출 수만)
      python tools/expr_review.py <카드 번호 목록 파일> [--per 16]   (AI 부름 — 사용량 승인 뒤)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import claude_runner, engine, oracle  # noqa: E402
from tools.expr_compare import load_specs  # noqa: E402
from tools.expr_draft import HAND, base_input, check  # noqa: E402

PROMPT = ROOT / "agents" / "expr_reviewer.md"
SCHEMA = ROOT / "docs" / "계약" / "schemas" / "expr_review.schema.json"
OUT = ROOT / "tools" / "out" / "식_대조.json"   # --out 이름으로 바꿀 수 있음(12-21 조각 대조는 식_대조2.json)
KEYS = {"when": "언제", "targets": "대상", "expect": "기대", "value": "값"}


def main(argv) -> int:
    ids = set((ROOT / argv[0]).read_text(encoding="utf-8").replace(",", " ").split())
    per = int(argv[argv.index("--per") + 1]) if "--per" in argv else 16
    out_p = ROOT / "tools" / "out" / argv[argv.index("--out") + 1] if "--out" in argv else OUT
    hand = yaml.safe_load(HAND.read_text(encoding="utf-8"))
    shared = set((hand.get("공통") or {}).keys())
    specs = load_specs()
    # 호출마다 바로 저장하고, 다시 돌리면 이미 답 받은 카드는 건너뜀(12-21: 4번 중 2번 성공 뒤 프로그램이 꺼져 답을 다 잃음)
    out = json.loads(out_p.read_text(encoding="utf-8")) if out_p.exists() and "--new" not in argv else {}
    cards = [{"card": c, "지금 식": {k: v for k, v in specs[c["id"]].items() if k != "고친 까닭"}}
             for c in oracle.load_rules() + engine.rules_v2() if c["id"] in ids and c["id"] in specs and c["id"] not in out]
    parts = [cards[i:i + per] for i in range(0, len(cards), per)]
    base = base_input(hand)
    print(f"견줄 카드 {len(cards)}장 → 호출 {len(parts)}번 · 한 번 입력 약 {len(base) // 1000 + 10}천 자")
    if "--dry" in argv:
        return 0
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    claude_runner.CALL_LOG = ROOT / "tools" / "out" / "식대조_calls.jsonl"
    cost = 0.0
    for n, part in enumerate(parts, 1):
        cin = base + "\n\n## 견줄 카드와 지금 식\n\n```json\n" + json.dumps(part, ensure_ascii=False, indent=1) + "\n```\n"
        res, clog = claude_runner.call("식 대조관", PROMPT, cin, schema, max_turns=2, timeout_s=1200)
        cost += sum(c.get("total_cost_usd") or 0 for c in clog["calls"])
        for x in (res or {}).get("reviews", []):
            if x.get("rule_id") not in {p["card"]["id"] for p in part}:
                continue
            fix = {KEYS[k]: v for k, v in x.items() if k in KEYS and v}
            out[x["rule_id"]] = {"ok": x["ok"], "빠진 것": x["missing"], "조각": x.get("clauses", []), **({"고친 식": fix, "문제": check(fix, shared)} if fix else {})}
        out_p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {n}/{len(parts)} · 받은 답 {sum(1 for p in part if p['card']['id'] in out)}/{len(part)} · 누적 ${cost:.2f}", flush=True)
    nf = sum(1 for v in out.values() if not v["ok"])
    print(f"끝: 답 모두 {len(out)}장(이번 {len(cards)}장) · 빠진 것 있음 {nf} · ${cost:.2f}(API 환산 추정, 실제 청구 아님) → {out_p.name}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
