"""재현 스크립트 (자동 생성, 손으로 고치지 않음)

- 규칙: R-SELECT-001-1 (REQ-SELECT-001, 3절 상태 정합성, 1층)
- 기대: [2, 5, 7]
- 관찰(만든 때): [7]
- 결함이 있으면 이 시험은 실패합니다(=재현). 정상판에서는 통과해야 합니다.
- 실행 오류(버튼을 못 누름 등)면 종료 코드 3로 멈춥니다(재현도 비재현도 아님).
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
from hunter.vccs import Vccs  # noqa: E402

TARGET = Path(os.environ.get("VCCS_TARGET_HTML") or ROOT / 'target/original/virtual-controller.html')
SETUP_STEPS = []
USER_STEPS = [{'name': 'toggle_multi'}, {'name': 'select_card', 'args': {'dev_id': 7}}, {'name': 'switch_unit', 'args': {'unit': 'C'}}]
WANT = {'rule_id': 'R-SELECT-001-1', 'device': None, 'field': 'selected', 'actual': [7]}


def test_repro_r_select_001_1():
    rules = oracle.load_rules()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v = Vccs(browser, TARGET).open()
        ctx = oracle.Ctx()
        try:
            for n, s in enumerate(SETUP_STEPS + USER_STEPS, 1):
                step = v.run(s)
                if not step["ok"]:
                    pytest.exit(f"실행 오류({n}번째 단계): {step['error']}", returncode=3)
                viol, _, _ = oracle.evaluate(rules, step, ctx)
                hit = [x for x in viol if oracle.same(x, WANT)]
                assert not hit, f"{WANT['rule_id']} 위반({n}번째 단계 뒤): 기대 {hit[0]['expected']}, 실제 {hit[0]['actual']}"
        finally:
            v.close()
            browser.close()
