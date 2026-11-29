"""결함 바꿈 명세를 옛 고친 판에서 고친 판 v2로 옮기기(D-56): 3방향 합치기(git merge-file과 같은 원리).

- 바탕 = 옛 고친 판, 우리 쪽 = v2, 그쪽 = 옛 고친 판 + 결함. 겹치지 않으면 v2 + 결함이 나오고, 그 차이로 새 바꿈 명세(찾을 글·바꿀 글)를 만듭니다.
- 결함이 v2에서 고친 곳과 같은 줄을 건드려 겹치면 옮기지 않습니다(None). 이때는 반려하고 수만 셉니다.
- 봉인 결함에 쓸 때도 내용을 화면에 찍지 않습니다.
"""
from __future__ import annotations

import difflib
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_CLEAN = ROOT / "target" / "clean" / "virtual-controller.html"


def apply_one(text: str, d: dict) -> str | None:
    for p in d["patches"]:
        if text.count(p["search"]) != 1:
            return None
        text = text.replace(p["search"], p["replace"], 1)
    return text


def merge3(base: str, ours: str, theirs: str) -> str | None:
    """겹침 없이 합쳐지면 합친 글, 겹치면 None."""
    with tempfile.TemporaryDirectory(prefix="dh_merge_") as tmp:
        t = Path(tmp)
        for name, txt in (("ours", ours), ("base", base), ("theirs", theirs)):
            (t / name).write_text(txt, encoding="utf-8", newline="\n")
        r = subprocess.run(["git", "merge-file", "-p", "ours", "base", "theirs"], cwd=tmp, capture_output=True)
        if r.returncode != 0:
            return None
        return r.stdout.decode("utf-8")


def patches_from(new_base: str, merged: str) -> list[dict] | None:
    """new_base → merged 차이를 찾을 글·바꿀 글 묶음으로. 찾을 글은 new_base에서 정확히 한 번 나올 때까지 앞뒤 줄을 넓힘."""
    a, b = new_base.split("\n"), merged.split("\n")
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        for c in range(0, 8):
            lo, hi = max(0, i1 - c), min(len(a), i2 + c)
            search = "\n".join(a[lo:hi])
            if search and new_base.count(search) == 1:
                replace = "\n".join(a[lo:i1] + b[j1:j2] + a[i2:hi])
                out.append({"search": search, "replace": replace})
                break
        else:
            return None
    # 바꿈끼리 찾을 글이 겹치면(가까운 두 곳) 순서대로 덧입혀도 같은지 끝에서 확인
    test = new_base
    for p in out:
        if test.count(p["search"]) != 1:
            return None
        test = test.replace(p["search"], p["replace"], 1)
    return out if test == merged else None


def rebase_defect(d: dict, new_base: str, old_base: str | None = None) -> dict | None:
    """d의 바꿈 명세가 new_base에 그대로 들어가면 d, 아니면 3방향 합치기로 옮긴 사본, 겹치면 None."""
    if apply_one(new_base, d) is not None:
        return d
    old = old_base if old_base is not None else OLD_CLEAN.read_text(encoding="utf-8")
    theirs = apply_one(old, d)
    if theirs is None:
        return None
    merged = merge3(old, new_base, theirs)
    if merged is None or merged == new_base:
        return None
    ps = patches_from(new_base, merged)
    if not ps:
        return None
    return {**d, "patches": ps, "rebased": "옛 고친 판 → v2(3방향 합치기, D-56)"}
