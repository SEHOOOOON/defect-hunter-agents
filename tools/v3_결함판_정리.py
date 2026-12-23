"""GitHub '결함판 채점'의 카드별 결과(result-cards/카드별.json)를 식 종류별 표로 정리합니다(D-179, 계획 순서 7 '끝난 뒤 관문').

엔진 세션이 받는 것은 카드 번호·식 종류·판정뿐이라 이 도구도 그것만 읽습니다.
'판정 불가'는 분모에서 빼고 따로 적습니다. 'AI 초안'은 표본을 뽑을 때의 식 종류로 세며, 식이 없는 카드도 '못 잡음(식 없음)'으로 분모에 넣습니다.

실행: python tools/v3_결함판_정리.py <카드별.json>
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict


def table(cards: dict, key: str) -> list[str]:
    by = defaultdict(Counter)
    for v in cards.values():
        for verdict in v[key]:
            by[v["식 종류"]][verdict] += 1
            by["전체"][verdict] += 1
    out = [f"| 식 종류 | 잡음 | 못 잡음 | 잡은 비율(판정 불가 뺌) | 판정 불가 |", "|---|---|---|---|---|"]
    for kind in ("손", "사람이 고친 초안", "AI 초안", "전체"):
        c = by.get(kind, Counter())
        hit = c.get("잡음", 0)
        miss = sum(n for k, n in c.items() if k.startswith("못 잡음") or k == "탐색에서 안 나옴")
        na = sum(n for k, n in c.items() if k.startswith("판정 불가") or k == "묶음 판 없음")
        rate = f"{hit}/{hit + miss} = {hit / (hit + miss):.0%}" if hit + miss else "-"
        out.append(f"| {kind} | {hit} | {miss} | {rate} | {na} |")
    detail = Counter(x for v in cards.values() for x in v[key])
    out.append("")
    out.append("판정별 수: " + ", ".join(f"{k} {n}" for k, n in sorted(detail.items())))
    return out


def main(argv) -> int:
    cards = json.loads(open(argv[0], encoding="utf-8").read())
    lines = [f"카드 {len(cards)}장, 결함 {sum(len(v['식이 잡나']) for v in cards.values())}개", "",
             "### 식이 잡나(결함 하나 판, 동작 목록만)", *table(cards, "식이 잡나"), "",
             "### 탐색에서 잡나(묶음 판, AI 없이 7,000동작)", *table(cards, "탐색에서"), "",
             "'못 잡음'이 나온 카드(결함 심기 세션의 다시 보기 대상): "
             + (", ".join(sorted(c for c, v in cards.items() if any(x.startswith("못 잡음") for x in v["식이 잡나"]))) or "없음")]
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
