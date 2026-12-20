"""정해진 탐색 계획(동작 목록)만 판 하나에 돌려 기록을 남깁니다(v3 2단계 다시 재기 순서 5 '식이 잡나', D-179).

결함을 심은 세션이 결함마다 '그 결함이 드러나는 동작 목록'을 탐색 계획 형식으로 냅니다:
  [{"charter_id": "T-01", "steps": [{"name": "select_card", "args": {...}}, ...]}, ...]
동작 이름·인자는 탐색기와 같은 목록만 받습니다(`hunter.explore.validate_charter`, 목록 밖은 버리고 '버림'에 적음).
계획마다 새 창에서 시작합니다(탐색기와 같음).

실행: python tools/run_charters.py <판 html> <계획 json> <기록 폴더>
→ <기록 폴더>/steps.jsonl (+ 버림·실행 오류 요약 run_charters.json). 기록은 tools/expr_compare.py·expr_found.py에 그대로 댈 수 있음.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import oracle  # noqa: E402
from hunter.explore import Explorer  # noqa: E402


def main(argv) -> int:
    target, plan, out = Path(argv[0]).resolve(), Path(argv[1]), Path(argv[2])
    charters = json.loads(plan.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=False)   # 기록 폴더는 실행마다 새로(덮어쓰지 않음)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ex = Explorer(b, target, oracle.load_rules(), out.name, out, 1_000_000, oracle.load_holds())
        ex.run_charters(charters)
        b.close()
    summary = {"판": str(target), "계획 수": len(charters), "누르기": ex.n_actions,
               "버림": ex.dropped, "실행 오류": len(ex.exec_errors)}
    (out / "run_charters.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
