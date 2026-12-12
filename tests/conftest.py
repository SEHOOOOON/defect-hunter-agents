import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def pw_browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch):
    """AI 일시 실패 뒤 기다림(D-140: 1분·5분·5분)을 시험에서는 0으로. 다시 부르는 횟수는 그대로 봄."""
    from hunter import claude_runner
    monkeypatch.setattr(claude_runner, "RETRY_WAITS_S", (0, 0, 0))
