"""재현 스크립트 (자동 생성, 손으로 고치지 않음)

- 규칙: R-TEMP-001-1 (REQ-TEMP-001) — setTemp 16~30
- 결함이 있으면 이 시험은 실패합니다(=재현). 정상판에서는 통과해야 합니다.
- 다시 만들기: 탐색 기록에서 hunter.repro가 만듭니다.
"""
import os
import sys
from pathlib import Path


def _root():
    for p in Path(__file__).resolve().parents:
        if (p / "hunter" / "vccs.py").exists():
            return p
    raise RuntimeError("저장소 위치를 찾지 못함")


ROOT = _root()
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright  # noqa: E402
from hunter.vccs import Vccs  # noqa: E402

TARGET = Path(os.environ.get("VCCS_TARGET_HTML") or ROOT / 'target/original/virtual-controller.html')
SETUP_STEPS = []
USER_STEPS = [{'name': 'select_card', 'args': {'dev_id': 1}}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'temp_down'}, {'name': 'apply'}]


def test_repro_r_temp_001_1():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        v = Vccs(browser, TARGET).open()
        try:
            for s in SETUP_STEPS + USER_STEPS:
                step = v.run(s)
                assert step["ok"], f"실행 오류: {step['error']}"
            d = next(x for x in v.read_state()["internal"]["devices"] if x["id"] == 1)
            assert 16 <= d['setTemp'] <= 30, f"R-TEMP-001-1 위반: 장비 1의 setTemp = {d['setTemp']} (기대 16~30)"
        finally:
            v.close()
            browser.close()
