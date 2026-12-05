"""판에 맞는 조작·판정 고르기(2026-12-01): v1 판이면 지금까지와 똑같이(hunter.vccs·hunter.oracle), v2 판이면 v2 조작·판정(hunter.vccs_v2·hunter.oracle_v2).

v2 판은 페이지 안에 v2 확장 코드('window.__v2 = V2')가 있는 판(결함을 심은 v2 사본 포함). 탐색기·재현기·재현 스크립트가 이 모듈만 거치게 해서
v1 결과(태그 p3-v1-final)를 바꾸지 않고 v2를 더함.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from hunter import oracle

ROOT = Path(__file__).resolve().parents[1]
V2_MARK = "window.__v2 = V2"


@lru_cache(maxsize=64)
def is_v2(target) -> bool:
    try:
        return V2_MARK in Path(target).read_text(encoding="utf-8")
    except OSError:
        return False


def open_vccs(browser, target):
    if is_v2(str(target)):
        from hunter.vccs_v2 import VccsV2
        return VccsV2(browser, target).open()
    from hunter.vccs import Vccs
    return Vccs(browser, target).open()


def new_ctx(target):
    if is_v2(str(target)):
        from hunter.oracle_v2 import CtxV2
        return CtxV2()
    return oracle.Ctx()


@lru_cache(maxsize=1)
def rules_v2() -> list:
    return yaml.safe_load(open(ROOT / "rules/v2/rule_cards.yaml", encoding="utf-8"))


def evaluate(rules, step, ctx, holds=None):
    """ctx 종류로 판정을 고름(CtxV2면 v1 카드 + v2 카드)."""
    from hunter.oracle_v2 import CtxV2
    if isinstance(ctx, CtxV2):
        from hunter import oracle_v2
        return oracle_v2.evaluate(rules, rules_v2(), step, ctx, holds)
    return oracle.evaluate(rules, step, ctx, holds)


def actions(target) -> dict:
    if is_v2(str(target)):
        from hunter.vccs_v2 import ACTIONS_V2
        return ACTIONS_V2
    from hunter.vccs import ACTIONS
    return ACTIONS
