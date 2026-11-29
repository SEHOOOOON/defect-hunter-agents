"""시험 문제 중복 후보 비교표(2026-11-29 사용자: '중복되는 느낌이 몇 개 있다').

- 봉인 정답표(answer_key.json)의 결함을 둘씩 짝지어 비슷한 짝을 찾고, 짝마다 나란히 놓은 비교표를 **봉인 폴더 안에만** 씁니다
  (`p3-sealed/중복_후보.html`). 사람이 '같은 결함(어느 쪽 빼기) / 다른 결함'을 고르면 맨 아래에 결함 ID와 답만 담긴 글이 만들어집니다.
- 비슷함의 근거(자동): ① 바꾼 코드 자리가 가까움(고친 판 v2에서 같은 줄 근처) ② 유형·묶음이 같음 ③ 요약·화면 차이 설명이 비슷함
  ④ 확인 절차가 비슷함. 근거는 표에만 쓰고, 화면에는 짝 수와 근거 종류별 수만 찍음(작업자는 내용을 보지 않음).
- 실무 도구라 두 잠금 밖입니다.

실행: python tools/duplicate_check.py
"""
from __future__ import annotations

import html
import itertools
import json
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import issues  # noqa: E402

SEALED = ROOT.parent / "p3-sealed"
OUT = SEALED / "중복_후보.html"
CLEAN = (ROOT / "target/clean_v2/virtual-controller.html").read_text(encoding="utf-8")
NEAR_LINES = 12


def lines_of(d: dict) -> list[int]:
    out = []
    for p in d.get("patches", []):
        i = CLEAN.find(p["search"])
        if i >= 0:
            a = CLEAN.count("\n", 0, i)
            out.append((a, a + p["search"].count("\n")))
    return out


def near(a: list, b: list) -> bool:
    return any(x0 - NEAR_LINES <= y1 and y0 - NEAR_LINES <= x1 for x0, x1 in a for y0, y1 in b)


def sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a or "", b or "").ratio()


def steps_text(d: dict) -> str:
    return " / ".join(issues.compress((d.get("observe") or {}).get("steps", [])))


def main() -> int:
    ans = json.loads((SEALED / "answer_key.json").read_text(encoding="utf-8"))
    pos = {d["defect_id"]: lines_of(d) for d in ans}
    pairs, kinds = [], Counter()
    for a, b in itertools.combinations(ans, 2):
        why = []
        if near(pos[a["defect_id"]], pos[b["defect_id"]]):
            why.append(f"바꾼 코드 자리가 가까움({NEAR_LINES}줄 안)")
        if a.get("type") == b.get("type") and a.get("group") == b.get("group"):
            why.append("유형·묶음이 같음")
        s_sum = sim(a.get("summary"), b.get("summary"))
        s_diff = sim((a.get("observe") or {}).get("what_differs"), (b.get("observe") or {}).get("what_differs"))
        s_steps = sim(steps_text(a), steps_text(b))
        if max(s_sum, s_diff) >= 0.55:
            why.append(f"설명이 비슷함({100 * max(s_sum, s_diff):.0f}%)")
        if s_steps >= 0.8:
            why.append(f"확인 절차가 비슷함({100 * s_steps:.0f}%)")
        strong = any(w.startswith(("바꾼 코드", "설명이")) for w in why)
        if strong or len(why) >= 2:
            score = len(why) + max(s_sum, s_diff) + (1 if why and why[0].startswith("바꾼 코드") else 0)
            pairs.append((score, a, b, why))
            kinds.update(w.split("(")[0] for w in why)
    pairs.sort(key=lambda x: -x[0])
    e = html.escape

    def card(d):
        steps = "".join(f"<li>{e(s)}</li>" for s in issues.compress((d.get("observe") or {}).get("steps", [])))
        code = "".join(f"<pre class='old'>{e(p['search'])}</pre><p class='arrow'>↓</p><pre class='new'>{e(p['replace'])}</pre>"
                       for p in d.get("patches", []))
        return (f"<div class='card'><h4>{e(d['defect_id'])}</h4><p><b>{e(d.get('summary', ''))}</b></p>"
                f"<p class='k'>유형 {e(str(d.get('type')))} · 묶음 {e(str(d.get('group')))} · 층 {e(str(d.get('layer')))} · 심각도 {e(str(d.get('severity')))}</p>"
                f"<p class='k'>화면 차이</p><p>{e((d.get('observe') or {}).get('what_differs', '-'))}</p>"
                f"<p class='k'>확인 절차</p><ol>{steps}</ol><details><summary>바꾼 코드</summary>{code}</details></div>")
    rows = []
    for n, (_, a, b, why) in enumerate(pairs, 1):
        pid = f"P{n:02d}"
        opts = "".join(f"<label><input type='radio' name='{pid}' value='{v}' data-a='{a['defect_id']}' data-b='{b['defect_id']}'>{t}</label>"
                       for v, t in (("다름", "다른 결함"), ("A빼기", f"같은 결함 → {a['defect_id']} 빼기"),
                                    ("B빼기", f"같은 결함 → {b['defect_id']} 빼기")))
        rows.append(f"<section data-p='{pid}'><h3>짝 {pid}: {e(a['defect_id'])} ↔ {e(b['defect_id'])}</h3>"
                    f"<p class='why'>비슷한 점: {e(' · '.join(why))}</p><div class='pick'>{opts}</div>"
                    f"<div class='two'>{card(a)}{card(b)}</div></section>")
    css = ("body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:1200px;margin:0 auto;padding:16px;line-height:1.55;background:#fff;color:#1a1a1a}"
           "section{border:1px solid #ddd;border-radius:10px;padding:12px 16px;margin:14px 0}section.done{border-color:#7bbf84}"
           ".two{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:800px){.two{grid-template-columns:1fr}}"
           ".card{border:1px solid #e3e3e3;border-radius:8px;padding:8px 12px}.card h4{margin:2px 0}.why{color:#a05a00;font-weight:600}"
           ".pick{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0;padding:8px;border-radius:8px;background:#f6f7fb}"
           ".pick label{display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border:1px solid #ccd;border-radius:999px;cursor:pointer;background:#fff}"
           ".pick input{width:18px;height:18px;margin:0}pre{white-space:pre-wrap;word-break:break-all;padding:6px;border-radius:6px;font-size:12px}"
           ".old{background:#fff3f3}.new{background:#f1fbf1}.k{color:#555;margin:6px 0 2px}.arrow{margin:0;color:#555}"
           "#bar{position:sticky;bottom:0;background:#fff;border-top:2px solid #ccd;padding:10px 0;margin-top:20px}#out{width:100%;min-height:60px;box-sizing:border-box;font-size:14px}"
           "#bar button{font-size:15px;padding:8px 14px;margin:6px 6px 0 0;border-radius:8px;border:1px solid #889;cursor:pointer}"
           "@media (prefers-color-scheme: dark){body{background:#161616;color:#e8e8e8}section,.card{border-color:#333}.pick{background:#222}"
           ".pick label{background:#1b1b1b;border-color:#444}.old{background:#3a2222}.new{background:#1f3322}.k,.arrow{color:#aaa}#bar{background:#161616}#out{background:#1b1b1b;color:#e8e8e8}}")
    js = """<script>(function(){var K='p3_dup_pick_v1',st={};try{st=JSON.parse(localStorage.getItem(K)||'{}')}catch(e){}
function sv(){try{localStorage.setItem(K,JSON.stringify(st))}catch(e){}}
var secs=[].slice.call(document.querySelectorAll('section[data-p]'));
function rf(){var drop=[],n=0;secs.forEach(function(s){var p=s.getAttribute('data-p'),v=st[p];s.classList.toggle('done',!!v);if(v)n++;
var r=v&&s.querySelector('input[value="'+v+'"]');if(r&&v==='A빼기')drop.push(r.getAttribute('data-a')+'(짝 '+p+')');
if(r&&v==='B빼기')drop.push(r.getAttribute('data-b')+'(짝 '+p+')');});
document.getElementById('prog').textContent='고른 짝 '+n+'/'+secs.length;
document.getElementById('out').value='중복 검토: '+(drop.length?'같은 결함이라 빼기 '+drop.join(', '):'중복 없음')+' / 나머지 다른 결함 ('+n+'/'+secs.length+'짝 고름)';}
secs.forEach(function(s){var p=s.getAttribute('data-p');[].slice.call(s.querySelectorAll('input')).forEach(function(r){if(st[p]===r.value)r.checked=true;
r.addEventListener('change',function(){st[p]=r.value;sv();rf();});});});
document.getElementById('copy').addEventListener('click',function(){var o=document.getElementById('out');o.select();try{navigator.clipboard.writeText(o.value)}catch(e){document.execCommand('copy')}this.textContent='복사했습니다';});
document.getElementById('allno').addEventListener('click',function(){secs.forEach(function(s){var p=s.getAttribute('data-p');if(!st[p]){st[p]='다름';var r=s.querySelector('input[value="다름"]');if(r)r.checked=true;}});sv();rf();});
rf();})();</script>"""
    body = (f"<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>시험 문제 중복 후보</title><style>{css}</style></head><body><h1>시험 문제 중복 후보 — 짝 {len(pairs)}개</h1>"
            "<p>자동으로 찾은 '비슷한 짝'입니다. 비슷하다고 같은 결함은 아닙니다. <b>같은 버그를 두 번 낸 것</b>(같은 원인·같은 증상)이면 하나를 빼고, "
            "같은 곳이라도 원인이나 증상이 다르면 '다른 결함'을 고르세요. 맨 아래 글을 복사해 채팅에 붙이면 됩니다(결함 ID와 답만 담김).</p>"
            + "".join(rows) +
            "<div id='bar'><div id='prog'></div><textarea id='out' readonly></textarea><br>"
            "<button id='copy'>복사</button><button id='allno'>안 고른 짝은 모두 '다른 결함'</button></div>" + js + "</body></html>\n")
    OUT.write_text(body, encoding="utf-8")
    print(f"중복 후보 짝 {len(pairs)}개(결함 {len(ans)}개 중) · 근거별 {dict(kinds)} → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
