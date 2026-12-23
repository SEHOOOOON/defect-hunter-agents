"""AI가 찾은 버그의 증상이 어떤 실행의 화면에 몇 번 보였는지 셉니다(AI·브라우저 안 씀).

'AI를 끈 쪽은 거기까지 못 간 것인가, 보고도 못 알아챈 것인가'를 가르는 데 씁니다. 화면·안내·이력 팝업·API 응답에 나온 글만 봅니다.
AI를 켠 실행에도 똑같이 대어, 셈하는 방법이 그 버그를 알아보는지 먼저 확인합니다.

실행: python tools/ai_보였나.py runs/K-clean-1 runs/A-clean-1 runs/R1212-A-clean-1
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter.replay_check import records  # noqa: E402
from hunter.screen_map import text_after, toasts  # noqa: E402

WORDS = {"Q144": r"관리자으로", "Q146": r"알람 \| - \|", "Q154": r"A 자동", "B05": r"처리 중… 일부만 적용되었습니다",
         "Q151": r"예약 \| - \|.*통신", "Q141": r"(제습|송풍)[^\n]* -- "}   # 글만 보면 아는 것
VALUES = ("status", "mode", "setTemp", "fanSpeed")


def seen(r: dict, past: dict) -> set[str]:
    """이 단계 화면에 보인 버그 번호. past는 같은 창에서 앞서 한 일."""
    text, name, args = text_after(r), r["action"]["name"], r["action"].get("args") or {}
    a, b = r["state"]["internal"], r["before"]["internal"]
    av, bv = a.get("v2") or {}, b.get("v2") or {}
    out = {k for k, p in WORDS.items() if re.search(p, text)}
    dev, old = ({d["id"]: d for d in x["devices"]} for x in (a, b))
    if not a["gateway_online"] and re.search(r'"stop": "[1-9]', text):
        out.add("Q152")
    if a["unit"] == "C" and a["pending"].get("id") and a["pending"].get("setTemp") != int(a["pending"].get("setTemp") or 0):
        out.add("B02")
    t, i = re.search(r"IDU-(\d+) 외 \d+대", text), re.search(r"표시 기준: IDU-(\d+)", text)
    if t and i and t[1] != i[1]:
        out.add("B03")
    if name in ("schedule_toggle", "schedule_delete") and not any(toasts(r)):
        out.add("B07")
    if name == "api" and (args.get("body") or {}).get("emergency") and (r.get("api") or {}).get("status") in (200, 202):
        past["전체 끔"] = True
    if past.get("전체 끔") and "(API) 정지 ·" in text and "건물 전체 끄기" not in text:
        out.add("B01")
    # 새로고침으로 '응답 없음' 고장이 풀린 뒤, 화면은 아직 '응답 없음'인데 명령이 먹음
    if name == "refresh":
        past.setdefault("풀림", set()).update(set(bv.get("fail_set") or []) - set(av.get("fail_set") or []))
    if name == "set_fail":
        past.get("풀림", set()).discard(args.get("dev_id"))
    if name != "setup_gateway" and not name.startswith("local") and any(j in (bv.get("no_response") or []) and any(dev[j][k] != old[j][k] for k in VALUES) for j in past.get("풀림", ()) if j in old):
        out.add("Q131")
    if name == "group_delete":
        g = args.get("name")
        if "쓰이는 그룹이라 삭제" in " ".join(map(str, toasts(r))):
            if g in past.get("다시 만듦", ()):
                out.add("Q149")
        else:
            past.setdefault("지움", set()).add(g)
    if name == "group_create" and args.get("name") in past.get("지움", ()):
        past.setdefault("다시 만듦", set()).add(args["name"])
    if name == "schedule_create":
        past.get("다시 만듦", set()).discard(str(args.get("target"))[2:])
    if name in ("clock_advance", "clock_set", "wait"):   # 잠금만 풀렸는데 이력은 다른 값까지 했다고 함
        for s in bv.get("schedules") or []:
            st = s.get("set") or {}
            if st.get("locked") is False:
                past.setdefault("해제", set()).update(d["name"] for j, d in dev.items() if j in old and old[j]["locked"] and not d["locked"]
                                                    and any(k in st and d[k] != st[k] for k in VALUES))
    if any(re.search(rf"예약 \| {n} \| 예약 \d+번 실행[^\n]*: [^\n]+ · 잠금 해제", text) for n in past.get("해제", ())):
        out.add("Q145")
    if name == "api" and str(args.get("path", "")).startswith("/api/schedules/") and args.get("method") in ("PATCH", "DELETE"):
        on = {str(s.get("target"))[2:] for s in av.get("schedules") or [] if s.get("enabled")}
        if any("예약에 쓰임" in ln and not any(g["name"] in on for g in av.get("groups") or [] if g["name"] in ln) for ln in text.splitlines()):
            out.add("U62")
    return out


def main(runs) -> int:
    for run in runs:
        n, first, past, charter = Counter(), {}, {}, None
        for r in records(Path(run)):
            if not (r.get("ok") and r.get("before") and r.get("state")):
                continue
            if r.get("charter_id") != charter:
                charter, past = r.get("charter_id"), {}
            for k in seen(r, past):
                n[k] += 1
                first.setdefault(k, r["id"])
        print(run, f"보인 버그 {len(n)}가지", {k: (n[k], first[k]) for k in sorted(n)}, flush=True)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
