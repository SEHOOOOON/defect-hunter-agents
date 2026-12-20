"""범용 틀(v3 2단계) 끝 기준을 재는 셈: 코드 파일마다 '이 페이지 말'이 든 코드 줄 수.

- 셈: 주석·빈 줄·독스트링 한 줄을 뺀 코드 줄 가운데 PAGE 낱말이 든 줄. adapters/ 아래는 '어댑터'로 따로 셈.
- 12-18 셈(전용·섞임·범용 나눔)은 낱말 목록을 남기지 않아, 2단계 기준선은 이 도구로 다시 셉니다(12-19).
실행: python tools/page_words.py [--files]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = re.compile(r"실내기|장비|예약|재부팅|그룹|잠금|풍량|냉방|난방|송풍|제습|설정 온도|현황판|게이트웨이|빠른 전원|통신 불가|처리 중"
                  r"|setTemp|fanSpeed|locked|OPERATION|\bCOOL\b|\bHEAT\b|\bDRY\b|\bHIGH\b|\bMED\b|\bLOW\b"
                  r"|processing|no_response|rebooting|schedules?\b|history_(?:len|tail)|card_cls|vccs|devices?\b|°[CF]")
DIRS = ("hunter", "evaluation", "tools")
SELF = Path(__file__).resolve()


def count(path: Path) -> tuple[int, int]:
    code = hit = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or re.fullmatch(r'[rbuf]*("""|\'\'\').*\1|"""|\'\'\'', s):
            continue
        code += 1
        hit += bool(PAGE.search(s))
    return code, hit


def main(argv) -> int:
    rows = []
    for d in DIRS + ("adapters",):
        for p in sorted((ROOT / d).rglob("*.py")) if (ROOT / d).exists() else []:
            if "__pycache__" in p.parts or p.resolve() == SELF:
                continue
            c, h = count(p)
            rows.append((p.relative_to(ROOT).as_posix(), c, h))
    out = [r for r in rows if not r[0].startswith("adapters/")]
    ad = [r for r in rows if r[0].startswith("adapters/")]
    if "--files" in argv:
        for f, c, h in sorted(out, key=lambda r: -r[2]):
            if h:
                print(f"{h:5d} / {c:5d}  {f}")
    print(f"어댑터 밖: 코드 {sum(r[1] for r in out):,}줄 중 페이지 말 든 줄 {sum(r[2] for r in out):,}줄 (파일 {sum(1 for r in out if r[2])}개)")
    print(f"어댑터 안: 코드 {sum(r[1] for r in ad):,}줄 중 {sum(r[2] for r in ad):,}줄")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
