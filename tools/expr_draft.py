"""식 초안(v3 2단계, D-172): 규칙 카드를 '카드 글·요구사항·사람의 답·낱말 사전·본보기'만 보는 AI에게 식으로 옮기게 합니다.

- 옛 검사 코드는 넣지 않습니다(새 제품에서도 같은 길이 되게). 결과는 rules/v2/식_초안.yaml(사람 미확인)로 따로 둡니다.
- 돌아온 식은 계산기 문법 검사와 '사전에 없는 이름' 검사를 거치고, 걸린 것은 초안 파일에 '문제' 칸으로 남깁니다.
실행: python tools/expr_draft.py --dry   (호출 수·입력 크기만)
      python tools/expr_draft.py [--per 20]  (AI 부름 — 사용량 승인 뒤)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import claude_runner, engine, oracle, rule_expr  # noqa: E402

KEYS = {"when": "언제", "targets": "대상", "expect": "기대", "value": "값", "cannot": "못씀"}
PROMPT = ROOT / "agents" / "expr_drafter.md"
SCHEMA = ROOT / "docs" / "계약" / "schemas" / "expr_draft.schema.json"
HAND = ROOT / "rules" / "v2" / "식.yaml"
OUT = ROOT / "rules" / "v2" / "식_초안.yaml"
DOCS = [("요구사항 문서 v1", "docs/원천/01_PRODUCT_SRS.md"), ("요구사항 문서 v2(v1에 더하고 바꾼 것)", "docs/v2/02_PRODUCT_SRS_v2.md"),
        ("사람의 답 v1", "rules/답변.yaml"), ("사람의 답 v2", "rules/v2/답변.yaml")]


def todo(hand: dict) -> list[dict]:
    cards = oracle.load_rules() + engine.rules_v2()
    return [c for c in cards if c.get("check") == "code" and c["id"] not in hand]


def base_input(hand: dict) -> str:
    parts = [f"## {t}\n\n" + (ROOT / p).read_text(encoding="utf-8") for t, p in DOCS]
    from hunter import loop
    parts.append("## 동작 목록(`동작`·`인자`에 들어오는 이름과 인자, 제품 어댑터의 일부)\n\n" + loop.action_doc(True))
    parts.append("## 낱말 사전(이름: 설명)\n\n" + "\n".join(f"- `{k}`: {v}" for k, v in ad.DESCRIBE.items()))
    parts.append("## 공통 식(이름으로 그대로 쓸 수 있음)과 본보기 식\n\n```yaml\n" + HAND.read_text(encoding="utf-8") + "\n```")
    return "\n\n".join(parts)


def check(item: dict, shared: set) -> str | None:
    """문법·이름 문제를 글로(없으면 None)."""
    if item.get("못씀"):
        return None
    if not item.get("기대"):
        return "기대 칸 없음"
    known = set(ad.VIEWS) | shared
    try:
        names = set()
        for k in ("언제", "대상", "기대", "값"):
            if item.get(k):
                names |= rule_expr.compile_expr(item[k])[1]
    except (SyntaxError, ValueError) as e:
        return f"문법: {str(e)[:100]}"
    bad = sorted(names - known)
    return f"사전에 없는 이름 {bad}" if bad else None


def main(argv) -> int:
    per = int(argv[argv.index("--per") + 1]) if "--per" in argv else 20
    hand = yaml.safe_load(HAND.read_text(encoding="utf-8"))
    shared = set((hand.get("공통") or {}).keys())
    cards = todo(hand)
    if "--redo" in argv:   # 다시 쓸 카드만(rule_id 목록 파일: 쉼표나 빈칸·줄바꿈으로 나눔). 나머지 초안은 그대로 둠
        redo = set((ROOT / argv[argv.index("--redo") + 1]).read_text(encoding="utf-8").replace(",", " ").split())
        cards = [c for c in cards if c["id"] in redo]
    if "--limit" in argv:   # 진단용: 앞 몇 장만
        cards = cards[:int(argv[argv.index("--limit") + 1])]
    base = base_input(hand)
    parts = [cards[i:i + per] for i in range(0, len(cards), per)]
    print(f"옮길 카드 {len(cards)}장 → 호출 {len(parts)}번 · 한 번 입력 약 {len(base) // 1000 + 8}천 자")
    if "--dry" in argv:
        return 0
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    claude_runner.CALL_LOG = ROOT / "tools" / "out" / "식초안_calls.jsonl"   # 실패 까닭(형식 오류·시간 초과 등)을 남김
    out, cost, fails = {}, 0.0, 0
    for n, part in enumerate(parts, 1):
        cin = base + "\n\n## 옮길 카드\n\n```json\n" + json.dumps(part, ensure_ascii=False, indent=1) + "\n```\n"
        res, clog = claude_runner.call("식 초안관", PROMPT, cin, schema, max_turns=2, timeout_s=1200)
        cost += sum(c.get("total_cost_usd") or 0 for c in clog["calls"])
        # 응답 칸 이름은 영문(API가 한글 칸 이름을 거절함, 12-19) → 식 칸 이름으로 바꿈
        got = {x["rule_id"]: {KEYS[k]: v for k, v in x.items() if k in KEYS} for x in (res or {}).get("exprs", [])
               if x.get("rule_id") in {c["id"] for c in part}}
        for c in part:
            x = got.get(c["id"])
            if x is None:
                fails += 1
                out[c["id"]] = {"문제": "답 없음"}
                continue
            item = {k: x[k] for k in ("언제", "대상", "기대", "값", "못씀") if x.get(k)}
            why = check(item, shared)
            out[c["id"]] = {**item, **({"문제": why} if why else {})}
        print(f"  {n}/{len(parts)} · 받은 식 {len(got)}/{len(part)} · 누적 ${cost:.2f}")
    if "--redo" in argv and OUT.exists():   # 다시 쓴 것만 바꿔 넣음
        old = yaml.safe_load(OUT.read_text(encoding="utf-8").split("\n", 1)[1]) or {}
        out = {**old, **out}
    head = "# AI 식 초안(tools/expr_draft.py, 사람 미확인). 옛 검사 코드는 보지 않고 카드 글·요구사항·답·낱말 사전·본보기만 봄(D-172)\n"
    OUT.write_text(head + yaml.safe_dump(out, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    nn = sum(1 for v in out.values() if v.get("못씀"))
    np_ = sum(1 for v in out.values() if v.get("문제"))
    print(f"끝: 식 {len(out) - nn - np_}장 · 못씀 {nn} · 문제 {np_} · 답 없음 {fails} · ${cost:.2f}(API 환산 추정, 실제 청구 아님) → {OUT.name}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
