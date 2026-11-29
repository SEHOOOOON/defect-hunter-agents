"""본 평가 진행 한 줄 보기(실무용, AI·브라우저 없음).

실행: python tools/eval_status.py evaluation/plans/본평가.json [evaluation/plans/변이.json ...]
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def status(plan_path: Path) -> str:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    jobs = plan["jobs"]
    st = Counter("도는 중" if j["status"].startswith("도는 중") else j["status"] for j in jobs)
    done = [j for j in jobs if j["status"] == "끝남"]
    cost = sum((j.get("summary") or {}).get("cost_usd") or 0 for j in done)
    found = sum((j.get("summary") or {}).get("confirmed") or 0 for j in done)
    mins = []
    for j in done:
        if j.get("started") and j.get("ended"):
            mins.append((datetime.fromisoformat(j["ended"]) - datetime.fromisoformat(j["started"])).total_seconds() / 60)
    avg = sum(mins) / len(mins) if mins else None
    left = st.get("대기", 0) + st.get("도는 중", 0)
    eta = f" · 남은 시간 어림 {left * avg / max(1, st.get('도는 중', 1)) / 60:.1f}시간(실행기 {st.get('도는 중', 0)}개 기준)" if avg else ""
    running = ", ".join(f"{j['job']}({j['status'][5:-1]})" for j in jobs if j["status"].startswith("도는 중"))
    return (f"{plan_path.name}: 끝남 {st.get('끝남', 0)}/{len(jobs)} · 도는 중 {st.get('도는 중', 0)} [{running}] · 대기 {st.get('대기', 0)}"
            f" · 실패 {sum(v for k, v in st.items() if k.startswith('실패'))} · 확정 신고 합 {found} · AI 사용 API 환산 ${cost:.2f}(실제 청구 아님)"
            + (f" · 한 일 평균 {avg:.0f}분" if avg else "") + eta)


if __name__ == "__main__":
    for a in sys.argv[1:] or ["evaluation/plans/본평가.json"]:
        print(status(ROOT / a))
