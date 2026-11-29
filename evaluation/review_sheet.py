"""시험 문제판 검토표(사람 전용, 4단계 넘어가는 조건): 봉인 정답표를 읽기 쉬운 HTML 한 장으로 바꿔 **봉인 폴더 안에만** 씁니다.

- 탐색 프로그램을 만드는 쪽(이 대화와 AI 에이전트)은 내용을 보지 않습니다. 화면에는 개수와 파일 위치만 찍습니다(AGENTS 2절).
- 검토 결과는 결함 ID와 고른 답만 채팅으로 알려 주면 됩니다(예: "EV-03-b 이상함, EV-13-a 추가 기준"). 결함 내용은 채팅에 옮기지 않습니다.

실행: python -m evaluation.review_sheet
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import issues  # noqa: E402

SEALED = ROOT.parent / "p3-sealed"
OUT = SEALED / "검토표.html"
GROUP_NAME = {"가": "범위·단위", "나": "차단", "다": "대상·적용", "라": "표시", "마": "안내·문구", "바": "유지·일치", "유형표 밖": "규칙 밖(유형표 밖)"}
LAYER_NAME = {"1층": "P1 기준", "2층": "추가 기준", "미정(사람)": "미정 — 정해 주세요(P1 기준 / 추가 기준 / 규칙 밖)"}


def type_names() -> dict[int, str]:
    out = {}
    for line in (ROOT / "docs" / "02_결함유형표_초안.md").read_text(encoding="utf-8").split("\n"):
        m = re.match(r"\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|", line)
        if m:
            out[int(m.group(1))] = m.group(2)
    return out


def build() -> dict:
    ans = json.loads((SEALED / "answer_key.json").read_text(encoding="utf-8"))
    names = type_names()
    e = html.escape
    body, undecided = [], 0
    by_variant: dict[str, list] = {}
    for d in ans:
        by_variant.setdefault(d["variant_id"], []).append(d)
    for v in sorted(by_variant):
        body.append(f"<h2>{e(v)} <small>(결함 {len(by_variant[v])}개)</small></h2>")
        for d in by_variant[v]:
            t = int(d.get("type") or 0)
            layer = d.get("layer", "")
            undecided += layer.startswith("미정")
            steps = issues.compress((d.get("observe") or {}).get("steps", []))
            code = "".join(f"<p class='k'>바꾼 곳 {i}</p><pre class='old'>{e(p['search'])}</pre><p class='arrow'>↓ 이렇게 바꿈</p>"
                           f"<pre class='new'>{e(p['replace'])}</pre>" for i, p in enumerate(d.get("patches", []), 1))
            body.append(
                f"<section><h3>{e(d['defect_id'])} — {e(d.get('summary', ''))}</h3><ul>"
                f"<li>유형: {t}번 {e(names.get(t, '유형표 밖'))}</li>"
                f"<li>묶음: {e(GROUP_NAME.get(d.get('group'), d.get('group') or '-'))}</li>"
                f"<li>층: <b>{e(LAYER_NAME.get(layer, layer))}</b></li>"
                f"<li>심각도(출제자가 정함): {e(d.get('severity') or '-')}</li>"
                f"<li>화면에서 보이는 차이: {e((d.get('observe') or {}).get('what_differs', '-'))}</li></ul>"
                f"<p class='k'>보이게 하는 절차(처음 상태에서)</p><ol>" + "".join(f"<li>{e(s)}</li>" for s in steps) + "</ol>"
                f"<details><summary>바꾼 코드 보기(정상판 → 결함 심은 판)</summary>{code}</details></section>")
    head = (
        "<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>시험 문제판 검토표</title><style>"
        "body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:900px;margin:0 auto;padding:16px;line-height:1.6;background:#fff;color:#1a1a1a}"
        "section{border:1px solid #ddd;border-radius:10px;padding:12px 16px;margin:12px 0}h3{margin:4px 0 8px;font-size:17px}"
        "pre{white-space:pre-wrap;word-break:break-all;padding:8px;border-radius:6px;font-size:13px}"
        ".old{background:#fff3f3}.new{background:#f1fbf1}.k{color:#555;margin:8px 0 2px}.arrow{color:#555;margin:2px 0}"
        ".guide{background:#f6f7fb;border-radius:10px;padding:12px 16px}small{color:#666;font-weight:400}"
        "@media (prefers-color-scheme: dark){body{background:#161616;color:#e8e8e8}section{border-color:#333}.guide{background:#222}"
        ".old{background:#3a2222}.new{background:#1f3322}.k,.arrow,small{color:#aaa}}</style></head><body>"
        f"<h1>시험 문제판 검토표</h1><div class='guide'><p>결함 {len(ans)}개, 판 {len(by_variant)}장. 층이 '미정'인 결함 {undecided}개.</p>"
        "<p>결함마다 보실 것: ① 실제 개발자가 저지를 법한가(그럴듯함 / 이상함) ② 심각도가 맞는가 ③ 층이 '미정'이면 P1 기준 / 추가 기준 / 규칙 밖 중 무엇인가.</p>"
        "<p>답은 채팅에 <b>결함 ID와 답만</b>적어 주세요(예: \"EV-03-b 이상함, EV-13-a 추가 기준, 나머지 그럴듯함\"). "
        "결함 내용은 채팅에 옮기지 마세요. 탐색 프로그램을 만드는 쪽이 시험 문제를 알게 되면 안 됩니다.</p></div>")
    OUT.write_text(head + "".join(body) + "</body></html>\n", encoding="utf-8")
    return {"defects": len(ans), "boards": len(by_variant), "undecided_layer": undecided}


def main() -> int:
    r = build()
    print(f"검토표: 결함 {r['defects']}개 · 판 {r['boards']}장 · 층 미정 {r['undecided_layer']}개 → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
