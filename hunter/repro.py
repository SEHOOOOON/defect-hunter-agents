"""재현기: 단계 줄이기 → 재현 스크립트 만들기 → 새 창에서 2번 돌리기 (PLAN 6-3).

- 줄이기는 델타 디버깅을 단순화한 방식입니다: 덩어리를 빼 보고, 빼도 같은 위반이 나오면 뺍니다.
- '같은 위반'은 같은 규칙·장비·필드입니다(장비가 없는 화면 위반은 실제 값까지 같아야 함). oracle.same 참고.
- 재현 스크립트는 코드가 만든 Playwright 시험 파일입니다. 결함이 있으면 실패(=재현)하고, 정상판에서는 통과해야 합니다.
"""
from __future__ import annotations

import hashlib
import math
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import Browser

from hunter import engine, oracle

ROOT = Path(__file__).resolve().parents[1]
EXEC_ERROR_RC = 3  # 재현 스크립트가 실행 오류로 멈춘 경우(재현도 비재현도 아님)
PRE_RC = 4  # 증상은 안 나왔는데 마지막 동작 앞 조건이 원래 실행과 달랐던 경우(전제 안 맞음, 2026-12-08)


def first_hit(browser: Browser, target: Path, steps: list[dict], rules: list[dict], want: dict,
              with_violation: bool = False):
    """새 창에서 steps를 실행하며 같은 위반이 처음 나온 단계 번호(0부터)를 돌려줍니다. 실행 오류가 나면 None.
    with_violation이면 (번호, 그때의 위반)을 돌려줍니다."""
    v = engine.open_vccs(browser, target)
    ctx = engine.new_ctx(target)
    try:
        for i, s in enumerate(steps):
            rec = v.run(s)
            if not rec["ok"]:
                return (None, None) if with_violation else None
            viol, _, _ = engine.evaluate(rules, rec, ctx)
            hit = next((x for x in viol if oracle.same(x, want)), None)
            if hit:
                return (i, hit) if with_violation else i
        return (None, None) if with_violation else None
    finally:
        v.close()


def observed(browser: Browser, target: Path, steps: list[dict], rules: list[dict], want: dict) -> dict:
    """줄인 절차로 다시 돌렸을 때의 위반(기대·실제)을 돌려줍니다. 이슈와 원인 분석 입력은 이 값을 씁니다
    (줄이기 전 기록의 값을 쓰면 절차와 기대값이 어긋남, 2026-11-28 시범 R014에서 발견)."""
    _, hit = first_hit(browser, target, steps, rules, want, with_violation=True)
    return hit or want


def minimize(browser: Browser, target: Path, steps: list[dict], rules: list[dict], want: dict) -> tuple[list[dict], int]:
    """(줄인 단계, 다시 실행한 횟수). 결함이 나타나는 데 필요 없는 단계를 뺍니다."""
    tries = 0
    hit = first_hit(browser, target, steps, rules, want)
    tries += 1
    if hit is None:
        return list(steps), tries
    cur = list(steps[: hit + 1])
    # 1) 큰 덩어리(절반·4분의 1)를 한 번씩 빼 봅니다. 앞쪽의 관계없는 차터 부분이 한꺼번에 빠집니다.
    for parts in (2, 4):
        size = math.ceil(len(cur) / parts)
        if size < 2:
            break
        i = 0
        while i < len(cur):
            trial = cur[:i] + cur[i + size:]
            if trial:
                tries += 1
                hit = first_hit(browser, target, trial, rules, want)
                if hit is not None:
                    cur = trial[: hit + 1]
                    continue
            i += size
    # 2) 한 단계씩 뒤에서부터 빼 봅니다(남은 단계는 하나만 빼도 결함이 사라지는 것들).
    i = len(cur) - 1
    while i >= 0 and len(cur) > 1:
        trial = cur[:i] + cur[i + 1:]
        tries += 1
        hit = first_hit(browser, target, trial, rules, want)
        if hit is not None:
            cur = trial[: hit + 1]
            i = min(i, len(cur)) - 1
        else:
            i -= 1
    return cur, tries


SCRIPT = '''"""재현 스크립트 (자동 생성, 손으로 고치지 않음)

- 규칙: {rule_id} ({source}, {layer})
- 기대: {expected}
- 관찰(만든 때): {actual}
- 결함이 있으면 이 시험은 실패합니다(=재현). 정상판에서는 통과해야 합니다.
- 실행 오류(버튼을 못 누름 등)면 종료 코드 {rc}로 멈춥니다(재현도 비재현도 아님).
"""
import os
import sys
from pathlib import Path

import pytest


def _root():
    for p in Path(__file__).resolve().parents:
        if (p / "hunter" / "vccs.py").exists():
            return p
    raise RuntimeError("저장소 위치를 찾지 못함")


ROOT = _root()
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright  # noqa: E402
from hunter import oracle  # noqa: E402
from hunter import engine  # noqa: E402

TARGET = Path(os.environ.get("VCCS_TARGET_HTML") or ROOT / {target_rel!r})
SETUP_STEPS = {setup!r}
USER_STEPS = {user!r}
WANT = {want!r}


def test_repro_{slug}():
    rules = oracle.load_rules()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v = engine.open_vccs(browser, TARGET)
        ctx = engine.new_ctx(TARGET)
        try:
            for n, s in enumerate(SETUP_STEPS + USER_STEPS, 1):
                step = v.run(s)
                if not step["ok"]:
                    pytest.exit(f"실행 오류({{n}}번째 단계): {{step['error']}}", returncode={rc})
                viol, _, _ = engine.evaluate(rules, step, ctx)
                hit = [x for x in viol if oracle.same(x, WANT)]
                assert not hit, f"{{WANT['rule_id']}} 위반({{n}}번째 단계 뒤): 기대 {{hit[0]['expected']}}, 실제 {{hit[0]['actual']}}"
        finally:
            v.close()
            browser.close()
'''


def split_steps(steps: list[dict]) -> tuple[list[dict], list[dict]]:
    """앞쪽에 몰린 준비 동작만 '준비 단계'로 나눕니다. 중간에 준비 동작이 있으면 순서를 지키려고 한 목록으로 둡니다."""
    k = 0
    while k < len(steps) and steps[k]["name"].startswith("setup_"):
        k += 1
    if any(s["name"].startswith("setup_") for s in steps[k:]):
        return [], list(steps)
    return list(steps[:k]), list(steps[k:])


def _literal_safe(x):
    """스크립트에 파이썬 글자로 박을 수 있게: 숫자가 아닌 실수(NaN·무한)는 글자로(2026-11-29: `nan`이 박혀 스크립트가 이름 오류로
    시작도 못 할 자리였음). 장비 위반은 실제 값을 견주지 않고, 화면 위반은 글자로 견주므로(oracle.same) 뜻이 같음."""
    if isinstance(x, float) and not math.isfinite(x):
        return str(x)
    if isinstance(x, dict):
        return {k: _literal_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return type(x)(_literal_safe(v) for v in x)
    return x


def write_script(path: Path, rule: dict, violation: dict, steps: list[dict], target: Path) -> str:
    setup, user = split_steps(steps)
    want = {k: _literal_safe(violation[k]) for k in ("rule_id", "device", "field", "actual")}
    try:
        rel = str(Path(target).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(Path(target).resolve())
    text = SCRIPT.format(rule_id=rule["id"], source=rule["source"], layer=rule["layer"],
                         expected=str(violation["expected"]).replace('"""', "'''"),
                         actual=str(violation["actual"]).replace('"""', "'''")[:200],
                         rc=EXEC_ERROR_RC, target_rel=rel, setup=setup, user=user, want=want,
                         slug=rule["id"].replace("-", "_").lower())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return hashlib.sha256(text.encode("utf-8")).hexdigest().upper()


def classify(returncode: int, stdout: str) -> bool | str | None:
    """pytest 결과 → True(재현: 확인문이 실패) / False(통과) / None(실행 오류).
    2026-12-05(전체 점검 A2): 예전에는 '시험 실패 = 재현'이라 창 열기 시간 초과 같은 파이썬 오류도 재현으로 셌음(컴퓨터가 느릴 때
    거짓 재현). 재현 스크립트 틀은 모두 결과를 assert로만 내므로, 짧은 요약(-rf)의 실패 줄이 확인문 실패일 때만 재현으로 셈."""
    if returncode == 0:
        return False
    if returncode == PRE_RC:
        return "pre"
    if returncode == 1:
        fails = [ln for ln in (stdout or "").splitlines() if ln.startswith("FAILED ")]
        if fails and all(re.search(r" - (AssertionError|assert )", ln) for ln in fails):
            return True
    return None


def run_script(path: Path, times: int = 2, env_target: Path | None = None, retries_on_exec_error: int = 2) -> list[bool | None]:
    """재현 스크립트를 따로 된 프로세스(새 창)에서 times번 돌립니다.

    결과 목록: True = 재현(시험 실패), False = 재현 안 됨(통과), None = 실행 오류, "pre" = 전제 안 맞음(조건이 달라 확인 못 함).
    전제 안 맞음도 실행 오류처럼 다시 돌려 봄(시간 조건은 다시 하면 맞을 수 있음). 끝내 안 맞으면 "pre"로 남김.
    """
    import os
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["COLUMNS"] = "4000"  # 짧은 요약 줄이 화면 폭에 잘리면 확인문 실패인지 못 읽음(classify)
    if env_target:
        env["VCCS_TARGET_HTML"] = str(env_target)
    out = []
    for _ in range(times):
        res = None
        for _attempt in range(1 + retries_on_exec_error):
            try:
                r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rf", "-p", "no:cacheprovider", str(path)],
                                   capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), env=env, timeout=300)
            except subprocess.TimeoutExpired:  # 브라우저가 멈춤 → 실행 오류(실행 전체를 죽이지 않음, 2026-12-05 전체 점검 A3)
                res = None
                continue
            res = classify(r.returncode, r.stdout)
            if res is not None and res != "pre":
                break  # 실행 오류(버튼을 못 누름 등)·전제 안 맞음일 때만 다시 돌림. 통과·실패는 그대로 씀
        out.append(res)
    return out


TOAST_SCRIPT = '''"""재현 스크립트 — 의미 후보 (자동 생성, 손으로 고치지 않음)

- 규칙: {rule_ids} (의미 판정관이 '결함'으로 판정, 사람 확인 전)
- 판정 이유: {reason}
- 마지막 단계 뒤 안내가 아래 글이면(뜻이 틀린 조각 QUOTE가 있으면 그 조각이 들어 있으면) 이 시험은 실패합니다(=재현). 아니면 통과합니다.
- 실행 오류면 종료 코드 {rc}로 멈춥니다.
"""
import os
import sys
from pathlib import Path

import pytest


def _root():
    for p in Path(__file__).resolve().parents:
        if (p / "hunter" / "vccs.py").exists():
            return p
    raise RuntimeError("저장소 위치를 찾지 못함")


ROOT = _root()
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright  # noqa: E402
from hunter import engine  # noqa: E402

TARGET = Path(os.environ.get("VCCS_TARGET_HTML") or ROOT / {target_rel!r})
STEPS = {steps!r}
OBSERVED = {text!r}
QUOTE = {quote!r}   # 의미 판정관이 짚은 '뜻이 틀린 부분'(없으면 안내 전체를 비교, 2026-12-02)


def test_repro_notice():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v = engine.open_vccs(browser, TARGET)
        try:
            last = []
            for n, s in enumerate(STEPS, 1):
                step = v.run(s)
                if not step["ok"]:
                    pytest.exit(f"실행 오류({{n}}번째 단계): {{step['error']}}", returncode={rc})
                if step["toasts"]:
                    last = [t["text"] for t in step["toasts"]]   # 마지막으로 안내가 나온 단계의 안내 전부
            if QUOTE:
                assert not any(QUOTE in t for t in last), f"뜻이 틀린 부분이 다시 나옴: {{last}}"
            else:
                assert OBSERVED not in last, f"같은 안내가 다시 나옴: {{last}}"
        finally:
            v.close()
            browser.close()
'''


def write_toast_script(path: Path, rule_ids: list[str], reason: str, steps: list[dict], text: str, target: Path,
                       quote: str | None = None) -> str:
    try:
        rel = str(Path(target).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(Path(target).resolve())
    body = TOAST_SCRIPT.format(rule_ids=", ".join(rule_ids), reason=reason.replace('"""', "'''")[:300], rc=EXEC_ERROR_RC,
                               target_rel=rel, steps=steps, text=text, quote=(quote if quote and quote in text else None))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return hashlib.sha256(body.encode("utf-8")).hexdigest().upper()


OUTSIDE_SCRIPT = '''"""재현 스크립트 — 기준 밖 의심 (자동 생성, 손으로 고치지 않음, D-41)

- 종류: {kind} · 근거 관점: {heuristic}
- 기대: {expectation}
- 판정관 이유: {reason}
- 의심한 일이 다시 일어나면 이 시험은 실패합니다(=재현). 일어나지 않으면 통과합니다. 실행 오류면 종료 코드 {rc}.
- 이것은 규칙 카드 위반이 아니라 '기준 밖 의심'입니다. 결함인지는 사람이 정합니다.
"""
import os
import sys
from pathlib import Path

import pytest


def _root():
    for p in Path(__file__).resolve().parents:
        if (p / "hunter" / "vccs.py").exists():
            return p
    raise RuntimeError("저장소 위치를 찾지 못함")


ROOT = _root()
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright  # noqa: E402
from hunter import anomaly  # noqa: E402
from hunter import engine  # noqa: E402

TARGET = Path(os.environ.get("VCCS_TARGET_HTML") or ROOT / {target_rel!r})
KIND = {kind!r}
SEQ_A = {seq_a!r}
SEQ_B = {seq_b!r}
PARTS = {parts!r}
EXPECT = {expect!r}
FLAGGED = {flagged!r}


def _play(browser, steps):
    v = engine.open_vccs(browser, TARGET)
    toasts, last = [], None
    try:
        for n, s in enumerate(steps, 1):
            rec = v.run(s)
            if not rec["ok"]:
                pytest.exit(f"실행 오류({{n}}번째 단계): {{rec['error']}}", returncode={rc})
            toasts += [t["text"] for t in rec["toasts"]]
            last = rec
    finally:
        v.close()
    return last, toasts


def test_outside_suspect():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            if KIND == "relation":
                ra, ta = _play(browser, SEQ_A)
                rb, tb = _play(browser, SEQ_B)
                diffs = anomaly.compare(anomaly.project(ra["state"], ta, PARTS), anomaly.project(rb["state"], tb, PARTS))
                broken = bool(diffs) if EXPECT == "same" else not diffs
                assert not broken, f"관계가 다시 어긋남: {{diffs[:3]}}"
            else:
                last, _ = _play(browser, SEQ_A)
                sig = list(anomaly.change_sig(last))
                assert sig != FLAGGED, f"의심한 변화 모양이 다시 나옴: {{sig}}"
        finally:
            browser.close()
'''


def write_outside_script(path: Path, kind: str, item: dict, seq_a: list, seq_b: list, parts: list, expect: str,
                         flagged: list, target: Path) -> str:
    try:
        rel = str(Path(target).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(Path(target).resolve())
    clean = lambda t: str(t).replace('"""', "'''")[:300]
    body = OUTSIDE_SCRIPT.format(kind=kind, heuristic=clean(item.get("heuristic", "")), expectation=clean(item.get("expectation", "")),
                                 reason=clean(item.get("reason", "")), rc=EXEC_ERROR_RC, target_rel=rel, seq_a=seq_a, seq_b=seq_b,
                                 parts=parts, expect=expect, flagged=flagged)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return hashlib.sha256(body.encode("utf-8")).hexdigest().upper()


SCREEN_SCRIPT = '''"""재현 스크립트 — 기준 밖 의심(규칙 밖 탐색관) (자동 생성, 손으로 고치지 않음, D-117)

- 증상: {symptom_txt}
- 요구사항대로라면: {expectation}
- AI 이유: {reason}
- 의심한 화면이 다시 나오면 이 시험은 실패합니다(=재현). 안 나오면 통과합니다. 실행 오류면 종료 코드 {rc}.
- 규칙 카드 위반이 아니라 '기준 밖 의심'입니다. 결함인지는 사람이 정합니다.
"""
import os
import sys
from pathlib import Path

import pytest


def _root():
    for p in Path(__file__).resolve().parents:
        if (p / "hunter" / "vccs.py").exists():
            return p
    raise RuntimeError("저장소 위치를 찾지 못함")


ROOT = _root()
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright  # noqa: E402
from hunter import engine, screen_map  # noqa: E402

TARGET = Path(os.environ.get("VCCS_TARGET_HTML") or ROOT / {target_rel!r})
STEPS = {steps!r}
SYMPTOM = {symptom!r}
QUOTE = {quote!r}
ELEMENT = {element!r}
PRE = {pre!r}   # 원래 실행에서 마지막 동작 바로 앞의 조건. 증상이 안 나왔는데 이번 조건이 다르면 '전제 안 맞음'(종료 코드 {pre_rc})


def test_screen_suspect():
    if not STEPS:
        pytest.exit("재현할 절차가 없음", returncode={rc})
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v = engine.open_vccs(browser, TARGET)
        try:
            for n, s in enumerate(STEPS[:-1], 1):
                rec = v.run(s)
                if not rec["ok"]:
                    pytest.exit(f"실행 오류({{n}}번째 단계): {{rec['error']}}", returncode={rc})
            st0 = v.read_state()
            before = screen_map.lines(st0["screen"])
            pre_now = screen_map.pre_facts(st0.get("internal"))
            last = v.run(STEPS[-1])
            if not last["ok"]:
                pytest.exit(f"실행 오류(마지막 단계): {{last['error']}}", returncode={rc})
        finally:
            v.close()
            browser.close()
    if SYMPTOM == "wrong_text":
        hit = QUOTE in screen_map.text_after(last)
    else:
        after = screen_map.lines(last["state"]["screen"])
        hit = not (ELEMENT in after and before.get(ELEMENT) != after.get(ELEMENT))
    if not hit and PRE and pre_now != PRE:
        pytest.exit(f"전제 안 맞음: 원래 {{PRE}} / 이번 {{pre_now}}", returncode={pre_rc})
    if SYMPTOM == "wrong_text":
        assert not hit, f"의심한 글이 다시 나옴: {{QUOTE}}"
    else:
        assert not hit, f"의심한 요소가 이번에도 안 바뀜: {{ELEMENT}}"
'''


def write_screen_script(path: Path, item: dict, steps: list, target: Path, pre: dict | None = None) -> str:
    """규칙 밖 탐색관 의심의 재현 스크립트(D-117): 절차를 새 창에서 다시 누르고, 잘못 나온 글이 다시 나오거나 그 요소가 또 안 바뀌면 실패."""
    try:
        rel = str(Path(target).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(Path(target).resolve())
    clean = lambda t: str(t or "").replace('"""', "'''")[:300]
    sym = (f"잘못 나온 글 '{item.get('quote')}'" if item.get("symptom") == "wrong_text" else f"안 바뀐 화면 요소 '{item.get('element')}'")
    body = SCREEN_SCRIPT.format(symptom_txt=clean(sym), expectation=clean(item.get("expectation")), reason=clean(item.get("reason")),
                                rc=EXEC_ERROR_RC, target_rel=rel, steps=steps, symptom=item.get("symptom"),
                                quote=item.get("quote") or "", element=item.get("element") or "", pre=pre, pre_rc=PRE_RC)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return hashlib.sha256(body.encode("utf-8")).hexdigest().upper()
