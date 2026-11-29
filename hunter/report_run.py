"""실행마다 HTML 보고서 한 장(PLAN 10-5): 찾은 수(1층·2층·기준 밖), 새 결함·이미 아는 결함, 이슈 링크, 조건 조합 표, 사용량.

실행 끝에 hunter.run이 부릅니다. 따로: python -m hunter.report_run runs/R013
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

CSS = """body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:24px;max-width:1100px;color:#1f2937;background:#fff}
h1{font-size:22px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #e5e7eb;padding-bottom:4px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #e5e7eb;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f3f4f6}.k{display:inline-block;padding:2px 8px;border-radius:10px;background:#eef2ff;margin-right:6px}
.note{color:#6b7280;font-size:12px}"""


ARM = {"code_only": "AI 없이", "ai_team": "AI 함께"}
LAYER = {"1층": "P1 기준", "2층": "추가 기준"}


def esc(x) -> str:
    return html.escape(str(x))


def link(issue: str, run_id: str) -> str:
    """보고서(runs/R###/보고서.html) 기준 상대 링크."""
    pre = f"runs/{run_id}/"
    return issue[len(pre):] if issue.startswith(pre) else "../../" + issue


def render(run_dir: Path) -> str:
    led = json.loads((run_dir / "ledger.json").read_text(encoding="utf-8"))
    c = led["counts"]
    found = led.get("found", [])
    outside = (led.get("outside") or {}).get("suspects") or []
    cost = sum(x.get("total_cost_usd") or 0 for x in led["calls"])
    cov = led["coverage"]
    lay = lambda ly: sum(1 for f in found if f.get("layer") == ly and not f.get("known_issue"))
    rows = "".join(
        f"<tr><td>{esc(f['id'])}</td><td>{esc(LAYER.get(f.get('layer'), f.get('layer')))}</td><td>{esc(f.get('rule_id'))}</td>"
        f"<td>{esc(('이미 확정: ' + f['known_issue']) if f.get('known_issue') else '새 신고')}</td>"
        # 2026-11-29: AI 쪽 신고 중 '알려진 결함 다시 찾음'·'의미 결함 후보'는 재현 스크립트가 없음 → 보고서가 멈췄음(AI 짧은 연습 R058이 찾음)
        f"<td>{esc((f.get('repro') or {}).get('reproduced', '-'))}/2</td>"
        f"<td><a href=\"{esc(link(f.get('issue', ''), led['run_id']))}\">"
        f"{esc(f.get('issue', ''))}</a></td></tr>" for f in found)
    orows = "".join(
        f"<tr><td>{esc(s['id'])}</td><td>{esc(s.get('heuristic'))}</td><td>{esc(s.get('expectation'))}</td>"
        f"<td>{esc((s.get('repro') or {}).get('reproduced', '-'))}/2</td><td>{esc(s.get('status'))}</td></tr>" for s in outside)
    held = ", ".join(f"{k} {v}번" for k, v in (c.get("held") or {}).items()) or "없음"
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>탐색 {esc(led['run_id'])} 보고서</title><style>{CSS}</style></head><body>
<h1>탐색 {esc(led['run_id'])} · {esc(ARM.get(led['arm'], led['arm']))} · {esc(led['target']['name'])}</h1>
<p><span class="k">누르기 {c['actions']}번</span><span class="k">신고 {len(found)}건 (새로: P1 기준 {lay('1층')} · 추가 기준 {lay('2층')})</span>
<span class="k">이미 확정한 결함 다시 찾음 {sum(1 for f in found if f.get('known_issue'))}</span><span class="k">규칙 밖 의심 {len(outside)}</span>
<span class="k">AI 호출 {len(led['calls'])}회 · API 환산 ${cost:.3f}(실제 청구 아님)</span></p>
<p class="note">신고는 사람이 확정하기 전입니다. 규칙 밖 의심은 규칙 카드에 어긋난 것이 아니라 AI가 '이상하다'고 본 것으로, 결함인지와 규칙을 더할지를 사람이 정합니다. 용어는 docs/용어풀이.md.</p>
<h2>신고</h2><table><tr><th>ID</th><th>기준</th><th>어긋난 규칙</th><th>새 신고 / 이미 확정한 결함</th><th>새 창에서 다시 해 보기</th><th>신고서 초안</th></tr>{rows or '<tr><td colspan=6>없음</td></tr>'}</table>
<h2>규칙 밖 의심</h2><table><tr><th>ID</th><th>무엇과 어긋났나</th><th>이래야 자연스럽다</th><th>다시 해 보기</th><th>상태</th></tr>{orows or '<tr><td colspan=5>없음</td></tr>'}</table>
<h2>얼마나 해 봤나</h2><p>해 본 조합 {cov['cells_filled']}/{cov['cells_total']}칸(화면으로 할 수 있는 칸 {cov.get('reachable_filled', '-')}/{cov.get('reachable_total', '-')}) ·
눌러지지 않은 동작 {c['exec_errors']}번 · 판단 보류 목록에 걸려 세지 않은 것 {esc(held)} · 멈춘 이유 {esc(led['stopped'])}</p>
<p class="note">만든 때 {esc(led.get('when'))} · 원장 runs/{esc(led['run_id'])}/ledger.json에서 코드로 만든 보고서</p>
</body></html>"""


def write(run_dir: Path) -> Path:
    out = Path(run_dir) / "보고서.html"
    out.write_text(render(Path(run_dir)), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(write(Path(sys.argv[1])))
