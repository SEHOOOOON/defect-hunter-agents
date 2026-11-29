"""시험 문제 검토표에 고르는 칸을 붙입니다(2026-11-29 사용자 요청: '체크박스로 선택할 수 있게').

- 입력: 봉인 폴더의 `검토표.html`(evaluation/review_sheet.py가 만든 것). 출력: 같은 폴더의 `검토표_체크.html`.
- 결함마다 '그럴듯함 / 이상함(빼기) / 잘 모르겠음'을 고르고, 층이 '미정'인 결함은 'P1 기준 / 추가 기준 / 규칙 밖'을 고릅니다.
- 맨 아래 칸에 **결함 ID와 고른 답만** 담긴 글이 만들어지고, 복사 단추로 채팅에 붙입니다(결함 내용은 담지 않음).
- 고른 것은 이 브라우저에만 저장(새로 열어도 남음).
- 작업자(Claude)는 내용을 보지 않습니다: 이 스크립트는 화면에 개수만 찍습니다. 실무 도구라 두 잠금 밖입니다.

실행: python tools/review_sheet_check.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEALED = ROOT.parent / "p3-sealed"
SRC, OUT = SEALED / "검토표.html", SEALED / "검토표_체크.html"

SECTION = re.compile(r"<section><h3>(.*?) — ", re.S)

CSS = """
.pick{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 10px;padding:8px 10px;border-radius:8px;background:#f6f7fb}
.pick label{display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border:1px solid #ccd;border-radius:999px;cursor:pointer;background:#fff}
.pick input{width:18px;height:18px;margin:0}
.pick .t{font-weight:600;margin-right:4px;align-self:center}
.lay{background:#fff7e6}
section.done{border-color:#7bbf84}
section.bad{border-color:#e07a7a;border-width:2px}
#bar{position:sticky;bottom:0;background:#fff;border-top:2px solid #ccd;padding:10px 0;margin-top:20px}
#out{width:100%;min-height:70px;font-size:14px;box-sizing:border-box}
#bar button{font-size:15px;padding:8px 14px;margin:6px 6px 0 0;border-radius:8px;border:1px solid #889;cursor:pointer}
#prog{font-weight:600}
@media (prefers-color-scheme: dark){.pick{background:#222}.pick label{background:#1b1b1b;border-color:#444}.lay{background:#3a3020}
#bar{background:#161616;border-top-color:#444}#out{background:#1b1b1b;color:#e8e8e8}}
"""

JS = """
<script>
(function(){
  var KEY='p3_review_pick_v1';
  var st={};
  try{st=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){st={}}
  function save(){try{localStorage.setItem(KEY,JSON.stringify(st))}catch(e){}}
  var secs=[].slice.call(document.querySelectorAll('section[data-id]'));
  function refresh(){
    var bad=[],unsure=[],lay=[],n=0,needLay=0,gotLay=0;
    secs.forEach(function(s){
      var id=s.getAttribute('data-id'), v=st[id]||{};
      if(v.ok){n++}
      s.classList.toggle('done',!!v.ok); s.classList.toggle('bad',v.ok==='이상함');
      if(v.ok==='이상함')bad.push(id);
      if(v.ok==='모름')unsure.push(id);
      if(s.hasAttribute('data-undecided')){needLay++; if(v.layer){gotLay++; lay.push(id+'='+v.layer)}}
    });
    document.getElementById('prog').textContent='고른 결함 '+n+'/'+secs.length+' · 층 정함 '+gotLay+'/'+needLay;
    var t='시험 문제 검토: '+(bad.length?'이상함(빼기) '+bad.join(', '):'이상함 없음');
    if(unsure.length)t+=' / 잘 모르겠음 '+unsure.join(', ');
    if(lay.length)t+=' / 층 '+lay.join(', ');
    t+=' / 나머지 그럴듯함 ('+n+'/'+secs.length+'개 고름)';
    document.getElementById('out').value=t;
  }
  secs.forEach(function(s){
    var id=s.getAttribute('data-id');
    [].slice.call(s.querySelectorAll('input[type=radio]')).forEach(function(r){
      var v=st[id]||{};
      if(r.name==='ok-'+id&&v.ok===r.value)r.checked=true;
      if(r.name==='lay-'+id&&v.layer===r.value)r.checked=true;
      r.addEventListener('change',function(){
        st[id]=st[id]||{};
        if(r.name.indexOf('ok-')===0)st[id].ok=r.value; else st[id].layer=r.value;
        save(); refresh();
      });
    });
  });
  document.getElementById('copy').addEventListener('click',function(){
    var o=document.getElementById('out'); o.select();
    try{navigator.clipboard.writeText(o.value)}catch(e){document.execCommand('copy')}
    this.textContent='복사했습니다';
  });
  document.getElementById('allok').addEventListener('click',function(){
    secs.forEach(function(s){var id=s.getAttribute('data-id'); st[id]=st[id]||{}; if(!st[id].ok){st[id].ok='그럴듯함';
      var r=s.querySelector('input[name="ok-'+id+'"][value="그럴듯함"]'); if(r)r.checked=true;}});
    save(); refresh();
  });
  document.getElementById('reset').addEventListener('click',function(){
    if(!confirm('고른 것을 모두 지울까요?'))return; st={}; save();
    [].slice.call(document.querySelectorAll('input[type=radio]')).forEach(function(r){r.checked=false}); refresh();
  });
  refresh();
})();
</script>
"""


def picker(did: str, undecided: bool) -> str:
    ok = "".join(f"<label><input type='radio' name='ok-{did}' value='{v}'>{t}</label>"
                 for v, t in (("그럴듯함", "그럴듯함(맞는 결함)"), ("이상함", "이상함(빼기)"), ("모름", "잘 모르겠음")))
    out = f"<div class='pick'><span class='t'>판단</span>{ok}</div>"
    if undecided:
        lay = "".join(f"<label><input type='radio' name='lay-{did}' value='{v}'>{v}</label>" for v in ("P1 기준", "추가 기준", "규칙 밖"))
        out += f"<div class='pick lay'><span class='t'>층(미정 → 골라 주세요)</span>{lay}</div>"
    return out


def main() -> int:
    if not SRC.exists():
        sys.exit("검토표가 없음: 먼저 python -m evaluation.review_sheet")
    html = SRC.read_text(encoding="utf-8")
    parts = html.split("<section>")
    head, secs = parts[0], parts[1:]
    out, n, und = [head], 0, 0
    for s in secs:
        m = SECTION.match("<section>" + s)
        if not m:
            out.append("<section>" + s)
            continue
        did = re.sub(r"[^A-Za-z0-9_-]", "", m.group(1))
        undecided = "미정 — 정해 주세요" in s.split("</section>")[0]
        n += 1
        und += undecided
        h3_end = s.index("</h3>") + len("</h3>")
        attrs = f" data-id='{did}'" + (" data-undecided='1'" if undecided else "")
        out.append(f"<section{attrs}>" + s[:h3_end] + picker(did, undecided) + s[h3_end:])
    body = "".join(out)
    bar = ("<div id='bar'><div id='prog'></div>"
           "<p style='margin:4px 0'>아래 글을 복사해 채팅에 붙여 주세요(결함 ID와 고른 답만 담김).</p>"
           "<textarea id='out' readonly></textarea><br>"
           "<button id='copy'>복사</button><button id='allok'>안 고른 것은 모두 '그럴듯함'</button><button id='reset'>모두 지우기</button></div>")
    body = body.replace("</style>", CSS + "</style>", 1).replace("</body></html>", bar + JS + "</body></html>")
    OUT.write_text(body, encoding="utf-8")
    print(f"고르는 칸을 붙임: 결함 {n}개 · 층 고를 결함 {und}개 → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
