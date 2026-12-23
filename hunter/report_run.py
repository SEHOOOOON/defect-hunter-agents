"""실행마다 HTML 보고서 한 장(PLAN 10-5): 찾은 수(1층·2층·기준 밖), 새 결함·이미 아는 결함, 이슈 링크, 조건 조합 표, 사용량.

실행 끝에 hunter.run이 부릅니다. 따로: python -m hunter.report_run runs/R013
"""
from __future__ import annotations

import base64
import html
import json
import re
import sys
from pathlib import Path

from hunter import issues

CSS = """body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:24px;max-width:1100px;color:#1f2937;background:#fff}
h1{font-size:22px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #e5e7eb;padding-bottom:4px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #e5e7eb;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f3f4f6}.k{display:inline-block;padding:2px 8px;border-radius:10px;background:#eef2ff;margin-right:6px}
.note{color:#6b7280;font-size:12px}
.guide{background:#f0f9ff;border:1px solid #bae6fd;border-radius:10px;padding:10px 16px;font-size:14px;line-height:1.7}
.toc{font-size:14px;line-height:1.9;padding-left:26px}.toc a{color:#1d4ed8;text-decoration:none}
.card{border:1px solid #d1d5db;border-radius:12px;padding:18px 20px;margin:22px 0;font-size:14px;line-height:1.65;box-shadow:0 1px 3px #0001}
.card h3{font-size:17px;margin:0 0 12px;line-height:1.45}.card h4{font-size:13px;margin:16px 0 4px;color:#4b5563}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:700px){.two{grid-template-columns:1fr}}
.two div{border-radius:8px;padding:10px 12px}.two b{display:block;font-size:12px;margin-bottom:4px}
.saw{background:#fef2f2}.saw b{color:#b91c1c}.want{background:#f0fdf4}.want b{color:#15803d}
.card ol,.card ul{margin:4px 0;padding-left:24px}.card img{width:100%;border:1px solid #d1d5db;border-radius:8px;margin-top:6px}
.gone{background:#fef9c3;border-radius:8px;padding:8px 12px;margin:0 0 10px}.last{font-weight:700}summary{cursor:pointer;color:#1d4ed8}.foot{color:#6b7280;font-size:12px;margin-top:14px}"""


ARM = {"code_only": "AI 없이", "ai_team": "AI 함께"}
LAYER = {"1층": "P1 기준", "2층": "추가 기준"}


def esc(x) -> str:
    return html.escape(str(x))


def link(issue: str, run_id: str) -> str:
    """보고서(runs/R###/보고서.html) 기준 상대 링크."""
    pre = f"runs/{run_id}/"
    return issue[len(pre):] if issue.startswith(pre) else "../../" + issue


SRS = Path(__file__).resolve().parents[1] / "docs/v2/02_PRODUCT_SRS_v2.md"


def requirements() -> dict[str, str]:
    """요구사항 번호 → 문장과 확인 기준(요구사항 문서의 표에서 처음 나오는 줄). 판정이 갈리는 말은 확인 기준 칸에 있는 때가 많음."""
    out: dict[str, str] = {}
    for k, v, how in re.findall(r"^\| (REQ-[A-Z]+-\d{3}) \| ([^|\n]+) \|(?: ([^|\n]+) \|)?", SRS.read_text(encoding="utf-8") if SRS.exists() else "", re.M):
        out.setdefault(k, (v.strip() + (f" ▸ 확인 기준: {how.strip()}" if how.strip() else "")).replace("**", ""))
    return out


def plain(text: str, steps: dict, reqs: dict, used: list) -> str:
    """AI가 쓴 글의 내부 번호를 읽을 수 있는 말로: 기록 번호 → 그때 누른 동작, 요구사항·규칙 번호 → '요구사항 n번'(글은 아래에 붙임)."""
    text = re.sub(r"REQ-([A-Z]+)-(\d{3})((?:·\d{3})+)", lambda m: "·".join(f"REQ-{m[1]}-{n}" for n in [m[2], *m[3][1:].split("·")]), str(text or ""))

    def req(m):
        k = f"REQ-{m[1]}-{m[2]}"
        if k not in reqs:
            return m[0]
        if k not in used:
            used.append(k)
        # 번호를 읽던 조사(001는/001가)를 '번'에 맞춤
        return f"요구사항 {used.index(k) + 1}번" + {"는": "은", "가": "이", "를": "을", "와": "과", "로": "으로"}.get(m[3], m[3])
    text = re.sub(r"\b(?:REQ|R)-([A-Z]+)-(\d{3})(?:-[A-Z0-9]+)*((?:는|가|를|와|로)(?![가-힣])|(?:와|로)(?=도|만|는)|)", req, text)
    text = re.sub(r"E-[\w-]+?-(\d{5})", lambda m: f"전체 기록의 {int(m[1])}번째 동작" + (f"({steps[m[0]]})" if m[0] in steps else ""), text)
    text = re.sub(r"\((?:R\d+-)?M\d{3}\)", "", text)
    return re.sub(r"(?:R\d+-)?M\d{3}(?:·(?:R\d+-)?M\d{3})*", lambda m: f"다른 기록 {m[0].count('·') + 1}곳", text)


def saw(s: dict) -> str:
    """화면에서 실제로 본 것 한 줄. 없으면 빈 글."""
    q = str(s.get("quote") or "")
    if m := re.fullmatch(r'"(run|stop|err|error|total|locked)": "?(\d+)"?', q):
        return f"맨 위 요약의 {dict(run='운전', stop='정지', err='에러', error='에러', total='전체', locked='잠김')[m[1]]} 칸: {m[2]}대"
    if q:
        return f"“{q}”" + (f" ({s['element']})" if s.get("element") else "")
    if s.get("symptom") == "no_change":
        return f"마지막 동작 뒤에도 ‘{s.get('element') or '화면'}’이 바뀌지 않음"
    if s.get("안내"):
        return "안내: " + " / ".join(s["안내"])
    flags = [x for x in s.get("flagged") or [] if x != "안내: 없음"]
    return " / ".join([x for x in flags if x.startswith("안내: ")] or flags)


def seen_value(x) -> str:
    """검사식이 본 값(파이썬 값 그대로)에서 읽는 데 필요 없는 괄호·따옴표만 뺌."""
    x = re.sub(r": None$", "", str(x))
    return (re.sub(r"[()\[\]']", "", x) if x[:1] in ("(", "[") else x).strip(" ,") or "(비어 있음)"


SHOW = 6   # 처음부터 펼쳐 보일 마지막 동작 수


def steps_html(texts: list[str], mark: bool = True) -> str:
    li = [f"<li>{esc(t)}</li>" for t in texts]
    if li and mark:
        li[-1] = f'<li class="last">{esc(texts[-1])} ← 이때 보입니다</li>'
    if len(li) <= SHOW + 2:
        return f"<ol>{''.join(li)}</ol>"
    cut = len(li) - SHOW
    return (f"<details><summary>앞 준비 동작 {cut}개 펼치기</summary><ol>{''.join(li[:cut])}</ol></details>"
            f"<ol start=\"{cut + 1}\">{''.join(li[cut:])}</ol>")


def picture(f: Path) -> str:
    """사진을 보고서 안에 넣음(파일 한 장만 옮겨도 보이게)."""
    if not f.is_file():
        return ""
    return f'<img alt="의심한 순간의 화면" src="data:image/jpeg;base64,{base64.b64encode(f.read_bytes()).decode()}">'


def suspect_card(n: int, s: dict, v: dict, reqs: dict, run_dir: Path) -> str:
    used: list[str] = []
    say = lambda k: esc(plain(s.get(k), v.get("단계") or {}, reqs, used))  # noqa: E731
    want, why, seen, do = say("expectation"), say("reason"), saw({**s, "안내": v.get("안내")}), ""
    pair, gone = v.get("견줄 동작들"), v.get("다시 나옴") is False
    do = steps_html(issues.compress(v["동작들"]), not (pair or gone))
    if pair:
        do = f"<b>이렇게 하면</b>{do}<b>아래처럼 한 것과 결과가 다름</b>{steps_html(issues.compress(pair), False)}"
    note = ("꼭 필요한 동작만 남겼습니다." if v["줄임"] else ("덜 줄인" if len(v["동작들"]) < v.get("처음 동작 수", 0) else "줄이지 못한")
            + " 절차라 상관없는 동작이 섞여 있을 수 있습니다.")
    cap = "마지막 동작이 끝난 뒤의 화면입니다." + (" 위 절차 가운데 앞의 것입니다." if pair else "")
    if s.get("quote") and v.get("표시함") is False:
        cap += " 짚은 글은 이 사진에 없습니다" + ("." if gone else "(먼저 지나간 안내이거나 가려진 곳의 글일 수 있음).")
    again = (s.get("repro") or {}).get("reproduced", "-")
    now = {True: " · 보고서를 만들 때도 나옴", False: ""}.get(v.get("다시 나옴"), " · 보고서를 만들 때 또 나오는지는 확인하지 못함")
    return "".join([
        f"<div class=\"card\" id=\"{esc(s['id'])}\"><h3>{n}. {esc(s.get('question_key') or s.get('expectation'))}</h3>",
        '<p class="gone">지금 새 창에서 같은 순서로 다시 해 보니 이 글이 나오지 않았습니다. 도구가 화면을 잘못 읽었거나, 그 뒤 고쳐졌거나, 우연히 나온 것일 수 있습니다.</p>' if gone else "",
        f"<div class=\"two\"><div class=\"saw\"><b>화면에 나온 것{'(기록에서)' if gone else ''}</b>{esc(seen) or '아래 까닭과 사진을 보세요'}</div>",
        f"<div class=\"want\"><b>AI가 기대한 것</b>{want}</div></div>",
        f"{picture(run_dir / v['그림'])}<div class=\"note\">{cap}</div>" if v.get("그림") else "",
        f"<h4>AI가 이상하다고 본 까닭</h4>{why}" if why else "",
        "<h4>관련 요구사항</h4><ul>" + "".join(f"<li>{i}번: {esc(reqs[k])} <small>({k})</small></li>" for i, k in enumerate(used, 1)) + "</ul>" if used else "",
        f"<h4>따라 해 보기</h4>{do}<span class=\"note\">{note}</span>" if v["동작들"] else "",
        "<h4>그때 상황 (이것으로 설명되면 버그가 아닙니다)</h4><ul>" + "".join(f"<li>{esc(x)}</li>" for x in v["사실"]) + "</ul>" if v["사실"] else "",
        f"<div class=\"foot\">탐색할 때 새 창에서 2번 다시 해 {esc(again)}번 똑같이 나옴{now} · 찾아볼 번호 {esc(s['id'])}</div></div>"])


def led_failed(run_dir: Path) -> list[str]:
    """실행 끝 덧붙임(검사식·의심 정리·새 버튼) 가운데 실패한 것."""
    f = run_dir / "덧붙임_실패.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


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
    side = run_dir / "의심.json"
    view = {v["id"]: v for v in json.loads(side.read_text(encoding="utf-8"))} if side.exists() else {}
    blank = {"사실": [], "동작들": [], "줄임": False}   # 정리에서 빠진 의심도 꼭 나옴
    pairs = sorted(((s, view.get(s["id"]) or blank) for s in outside), key=lambda x: (x[1].get("다시 나옴") is False, len(x[1]["동작들"]) or 999))   # 따라 하기 쉬운 것부터, 지금 안 나오는 것은 맨 뒤
    reqs = requirements() if pairs else {}
    cards = "".join(suspect_card(n, s, v, reqs, run_dir) for n, (s, v) in enumerate(pairs, 1))
    toc = "".join(f"<li><a href=\"#{esc(s['id'])}\">{esc(s.get('question_key') or s.get('expectation'))}</a> <span class=\"note\">동작 {len(v['동작들'])}개{' · 지금 다시 하면 안 나옴' if v.get('다시 나옴') is False else ''}</span></li>" for s, v in pairs)
    failed = "".join(f"<p><b>{esc(x)}</b> (이 부분은 결과가 없습니다. '문제 없음'이 아닙니다)</p>" for x in led_failed(run_dir))
    b = run_dir / "버튼.json"
    btn = json.loads(b.read_text(encoding="utf-8")) if b.exists() else None
    buttons = "" if btn is None else (
        f"<h2>새로 생긴 버튼 {len(btn['새로 생김'])}개 · 없어진 버튼 {len(btn['없어짐'])}개</h2><p class=\"note\">새 버튼은 등록하기 전에는 코드도 AI도 누르지 못합니다. 사람이 먼저 확인하세요. 처음 화면과 위쪽 탭의 팝업만 봅니다(카드를 골라야 나오는 버튼은 못 봄).</p>"
        f"<p>새로 생김: {esc(', '.join(btn['새로 생김']) or '없음')}<br>없어짐: {esc(', '.join(btn['없어짐']) or '없음')}</p>")
    q = run_dir / "검사식.json"
    ex = json.loads(q.read_text(encoding="utf-8")) if q.exists() else None
    xrows = "".join(
        f"<div class=\"card\"><h3>{n}. {esc(x['요구사항'])}</h3><div class=\"two\"><div class=\"saw\"><b>실제로 본 값</b>{esc(seen_value(x.get('본 값')))}</div>"
        f"<div class=\"want\"><b>이래야 함</b>{esc(x.get('이래야 함'))}</div></div><h4>따라 해 보기</h4>{steps_html(x['절차'])}"
        f"<span class=\"note\">{'꼭 필요한 동작만 남겼습니다.' if not x.get('덜 줄임') else '줄이지 못했거나 덜 줄인 절차입니다.'}</span>"
        f"<div class=\"foot\">새 창에서 다시 해 보기 {esc(x['다시 해 보기'])} · 기록에서 {x['횟수']}번(처음 {esc(x['단계'])}) · 찾아볼 번호 {esc(x['규칙'])}</div></div>"
        for n, x in enumerate((ex or {}).get("어긋난 규칙", []), 1))
    exprs = "" if ex is None else (
        f"<h2>검사식이 본 어긋남</h2><p class=\"note\">요구사항을 옮긴 검사식 {ex['검사식 수']}장을 기록 전체에 대어 본 결과입니다(AI 없음). "
        "위 신고와 같은 버그가 겹쳐 나올 수 있고, 절차가 같은 줄은 한 버그일 수 있습니다. 여기도 사람이 확정하기 전입니다.</p>"
        f"{xrows or '<p>없음</p>'}")
    held = ", ".join(f"{k} {v}번" for k, v in (c.get("held") or {}).items()) or "없음"
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>탐색 {esc(led['run_id'])} 보고서</title><style>{CSS}</style></head><body>
<h1>탐색 {esc(led['run_id'])} · {esc(ARM.get(led['arm'], led['arm']))} · {esc(led['target']['name'])}</h1>
<p><span class="k">누르기 {c['actions']}번</span><span class="k">신고 {len(found)}건 (새로: P1 기준 {lay('1층')} · 추가 기준 {lay('2층')})</span>
{'' if ex is None else f'<span class="k">검사식이 본 어긋남 {len(ex["어긋난 규칙"])}가지</span>'}
<span class="k">이미 확정한 결함 다시 찾음 {sum(1 for f in found if f.get('known_issue'))}</span><span class="k">AI가 이상하다고 본 것 {len(outside)}</span>
<span class="k">AI 호출 {len(led['calls'])}회 · API 환산 ${cost:.3f}(실제 청구 아님)</span></p>
<p class="note">신고는 사람이 확정하기 전입니다. 'AI가 이상하다고 본 것'은 규칙 카드에 어긋난 것은 아니어서, 결함인지와 규칙을 더할지를 사람이 정합니다. 용어는 docs/용어풀이.md.</p>
{failed}
<h2>신고</h2><table><tr><th>ID</th><th>기준</th><th>어긋난 규칙</th><th>새 신고 / 이미 확정한 결함</th><th>새 창에서 다시 해 보기</th><th>신고서 초안</th></tr>{rows or '<tr><td colspan=6>없음</td></tr>'}</table>
<h2>AI가 이상하다고 본 것 {len(outside)}건</h2>
<div class="guide"><b>읽는 법</b><br>AI가 화면을 눌러 보다가 '이건 이상하다'고 본 일입니다. 카드마다 <b>빨간 칸</b>(화면에 나온 것)과 <b>초록 칸</b>(AI가 기대한 것) 중 어느 쪽이 맞는지만 고르시면 됩니다.<br>
· 초록이 맞음 → <b>버그</b> &nbsp; · 빨강이 맞음 → <b>정상</b>, 넘김 &nbsp; · 요구사항으로는 못 정함 → <b>규칙을 새로 정할지</b> 고름<br>
예전 실행에서는 절반쯤이 AI가 잘못 짚은 것이었습니다. 따라 하기 쉬운(동작이 적은) 것부터 놓았습니다. 사진의 <b style="color:#7c3aed">보라색 테두리</b>가 AI가 짚은 곳입니다(빨간 테두리는 제품이 고른 카드에 치는 것).</div>
{f'<ol class="toc">{toc}</ol>{cards}' if pairs else '<p>없음</p>'}
{buttons}
{exprs}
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
