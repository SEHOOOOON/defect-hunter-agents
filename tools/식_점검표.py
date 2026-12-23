"""승인된 자동 검사 카드 전체를 점검표(D-182)로 코드가 먼저 걸러 냄. 결함·정답은 보지 않음 — 카드 글, 식, 결함 없는 판 기록만 씀.

쓰는 법: python tools/식_점검표.py runs/A-clean-1 runs/K-clean-1 runs/R1212-A-clean-1
결과: tools/out/식_점검표.json (카드마다 식 출처·켜진 단계 수·걸린 약점)
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.vccs_v2 import observe as ad  # noqa: E402
from hunter import rule_expr  # noqa: E402
from hunter.replay_check import records  # noqa: E402
from tools.expr_compare import MODES, load_specs  # noqa: E402


def approved_cards() -> dict:
    out = {}
    for p in ("rules/rule_cards.yaml", "rules/v2/rule_cards.yaml"):   # v2가 뒤라 같은 번호면 v2 글
        d = yaml.safe_load((ROOT / p).read_text(encoding="utf-8"))
        for c in d if isinstance(d, list) else d.get("cards") or []:
            if c.get("approval") == "승인" and c.get("check") == "code":
                out[c["id"]] = c
    return out


def origin(cid: str) -> str:
    def ids(p):
        return set(yaml.safe_load((ROOT / p).read_text(encoding="utf-8")) or {})
    if cid in ids("rules/v2/식.yaml"):
        return "손"
    if cid in ids("rules/v2/식_고침.yaml"):
        return "사람이 고친 초안"
    d = (yaml.safe_load((ROOT / "rules/v2/식_초안.yaml").read_text(encoding="utf-8")) or {}).get(cid)
    return "식 없음" if d is None or d.get("못씀") or d.get("문제") else "AI 초안"


def weaknesses(card: dict, spec: dict | None, fired: int) -> list[str]:
    """점검표 약점 중 코드로 가릴 수 있는 것. 걸림 = 사람이 볼 후보이지 틀렸다는 뜻이 아님."""
    if not spec:
        return ["⑦ 식 없음"]
    txt = json.dumps(card.get("params") or {}, ensure_ascii=False) + (card.get("note") or "")
    expr = " ".join(str(spec.get(k, "")) for k in ("언제", "대상", "기대"))
    when = str(spec.get("언제", ""))
    out = []
    if fired == 0:
        out.append("켜짐 0 — 결함 없는 판 기록에서 검사가 한 번도 안 돎(조건이 좁거나 탐색이 그 상황에 안 감)")
    elif fired < 10:
        out.append(f"켜짐 {fired} — 거의 안 돎")
    if "API" in when and "동작" not in when and "/api" not in txt.lower() and "api" not in (card.get("template") or ""):
        out.append("③ 길 하나 — 카드 글에 API가 없는데 식은 API로 부를 때만 봄")
    if "응답없음" in expr and "시험고장" not in expr:
        out.append("④ 제품 말을 믿음 — 제품의 '응답 없음' 표시로만 장비를 찾음")
    if any(w in txt for w in ("min_ms", "max_ms", "처리 중", "지연", "뒤에", "끝나")) and not any(
            w in expr for w in ("명령", "막성공명령", "재부팅기록", "지금시각", "처리중")):
        out.append("⑤ 바로 다음 순간만 — 카드는 시간이 걸리는 일인데 식은 명령·시간을 안 봄")
    seen = {"화면": "화면_" in expr, "안내": "안내" in expr, "이력": "새이력" in expr or "이력끝" in expr}
    asks = {"화면": any(w in txt for w in ("screen", "화면", "카드", "패널", "현황판", "목록")),
            "안내": any(w in txt for w in ("toast", "안내", "notice_required")),
            "이력": any(w in txt for w in ("history", "이력"))}
    miss = [k for k in asks if asks[k] and not seen[k]]
    if miss:
        out.append("② 일부만 봄 — 카드가 말한 " + "·".join(miss) + "을(를) 식이 안 봄")
    if "in [(" in str(spec.get("기대", "")):
        out.append("⑥ 나열 — 기대가 허용 답 목록이라 목록 밖 틀림을 못 볼 수 있음")
    return out


def main(argv) -> int:
    runs = [Path(a) for a in argv if a.startswith("runs")]
    if not runs:
        sys.exit("결함 없는 판 기록 폴더(runs/…)를 주세요")
    cards_txt = approved_cards()
    specs = load_specs()
    exprs, bad = rule_expr.load({k: v for k, v in specs.items() if k == "공통" or k in cards_txt})
    fired, viol = Counter(), Counter()
    for run in runs:
        for c in exprs:
            c.fired = 0
        for r in records(run):
            if not (r.get("ok") and r.get("before") and r.get("state")):
                continue
            for v in rule_expr.evaluate(exprs, ad.observe_step(r), ad.VIEWS, MODES["내부"])[0]:
                viol[v[0]] += 1
        for c in exprs:
            fired[c.id] += c.fired
    rows = {}
    for cid, card in sorted(cards_txt.items()):
        o = origin(cid)
        spec = specs.get(cid) if o != "식 없음" else None
        rows[cid] = {"식 출처": o, "켜진 단계": fired.get(cid, 0), "결함 없는 판 위반": viol.get(cid, 0),
                     "약점 후보": weaknesses(card, spec, fired.get(cid, 0)), "읽기 실패": bad.get(cid)}
    tally = Counter(w.split(" —")[0] for v in rows.values() for w in v["약점 후보"])
    res = {"기록": [str(r) for r in runs], "카드 수": len(rows), "걸린 카드 수": sum(1 for v in rows.values() if v["약점 후보"]),
           "약점별 카드 수": dict(tally), "식 출처": dict(Counter(v["식 출처"] for v in rows.values())), "카드": rows}
    out = ROOT / "tools/out/식_점검표.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "카드"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
