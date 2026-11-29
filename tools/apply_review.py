"""사람의 시험 문제 검토를 봉인 출제물에 반영합니다(2026-11-29, 결정 6: 본 평가 전 검토).

- 뺄 결함: 봉인 폴더의 출제물(EV-*·HV-*의 spec.json)과 정답표(answer_key.json)에서 지움 → 사본을 다시 만들면 들어가지 않음
- 층 바꾸기: 같은 곳의 layer 칸을 바꿈(P1 기준 = 1층, 추가 기준 = 2층, 규칙 밖 = 기준 밖)
- 잘 모르겠음: 남기고 human_review = '보류' 표시(결과 보고서가 넣은 점수·뺀 점수를 함께 보여 줌)
- 기록: `p3-sealed/사람_검토_<날짜>.json`(결함 ID와 답만)
- 작업자는 내용을 보지 않습니다: 화면에는 바꾼 수만 찍습니다. 실무 도구라 두 잠금 밖입니다(평가 틀 코드는 그대로, 바뀌는 것은 봉인 자료).

실행 예: python tools/apply_review.py --drop EV-04-a --hold EV-01-b --layer EV-12-c=추가 기준 --layer EV-13-a=규칙 밖
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEALED = ROOT.parent / "p3-sealed"
LAYER = {"P1 기준": "1층", "추가 기준": "2층", "규칙 밖": "기준 밖"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drop", action="append", default=[], help="뺄 결함 ID(여러 번)")
    ap.add_argument("--hold", action="append", default=[], help="잘 모르겠음 → 남기고 보류 표시")
    ap.add_argument("--layer", action="append", default=[], help="ID=P1 기준|추가 기준|규칙 밖")
    ap.add_argument("--note", default="", help="기록에 남길 한 줄(예: 중복이라 뺌)")
    a = ap.parse_args(argv)
    layers = {}
    for x in a.layer:
        did, name = x.split("=", 1)
        if name.strip() not in LAYER:
            sys.exit(f"층 이름은 {list(LAYER)} 중 하나: {x}")
        layers[did.strip()] = LAYER[name.strip()]
    drop, hold = set(a.drop), set(a.hold)
    seen, n_drop, n_lay, n_hold = set(), 0, 0, 0

    def fix(defects: list[dict]) -> list[dict]:
        nonlocal n_drop, n_lay, n_hold
        out = []
        for d in defects:
            did = d.get("defect_id")
            seen.add(did)
            if did in drop:
                n_drop += 1
                continue
            if did in layers and d.get("layer") != layers[did]:
                d["layer"] = layers[did]
                n_lay += 1
            if did in hold and d.get("human_review") != "보류":
                d["human_review"] = "보류"
                n_hold += 1
            out.append(d)
        return out

    files = sorted(SEALED.glob("EV-*/spec.json")) + sorted(SEALED.glob("HV-*/spec.json"))
    for f in files:
        spec = json.loads(f.read_text(encoding="utf-8"))
        spec["defects"] = fix(spec["defects"])
        f.write_text(json.dumps(spec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    ak = SEALED / "answer_key.json"
    key = json.loads(ak.read_text(encoding="utf-8"))
    before = len(key)
    key = fix(key)
    ak.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    missing = sorted((drop | hold | set(layers)) - seen)
    log = {"when": datetime.now().isoformat(timespec="seconds"), "drop": sorted(drop), "hold": sorted(hold),
           "layer": {k: v for k, v in layers.items()}, "note": a.note, "answer_key_before": before, "answer_key_after": len(key)}
    (SEALED / f"사람_검토_{datetime.now():%Y%m%d}.json").write_text(json.dumps(log, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"반영: 출제물 파일 {len(files)}개 · 뺀 결함 {len(drop)}개(지운 곳 {n_drop}) · 층 바꿈 {len(layers)}개(바꾼 곳 {n_lay}) · "
          f"보류 표시 {len(hold)}개(표시한 곳 {n_hold}) · 정답표 {before} → {len(key)}개" + (f" · 못 찾은 ID {missing}" if missing else ""))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
