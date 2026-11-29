"""엔진 자체 시험 2: Claude Code 호출기의 안전장치(AI 호출 없음)."""
import json
from pathlib import Path

import pytest

from hunter import claude_runner

ROOT = Path(__file__).resolve().parents[1]


def test_자식_환경에서_API_키를_지움(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "가짜-값")
    env = claude_runner._child_env()
    assert "ANTHROPIC_API_KEY" not in env
    assert env["DISABLE_AUTOUPDATER"] == "1"


def test_격리_옵션과_금지_옵션():
    schema = json.loads((ROOT / "docs/계약/schemas/rule_card.schema.json").read_text(encoding="utf-8"))
    args = claude_runner.build_args("지침", schema, "claude-opus-5-5", 2)
    for must in ("--tools", "--setting-sources", "--strict-mcp-config", "--disable-slash-commands",
                 "--no-session-persistence", "--system-prompt", "--model"):
        assert must in args
    assert args[args.index("--tools") + 1] == ""
    assert "--bare" not in args
    cli_schema = json.loads(args[args.index("--json-schema") + 1])
    assert "$schema" not in cli_schema  # CLI가 2020-12 판 표시를 받지 않음(2026-11-27 확인)


def test_금지_옵션이_섞이면_막음(monkeypatch):
    monkeypatch.setattr(claude_runner, "FORBIDDEN_ARGS", {"--model"})
    with pytest.raises(claude_runner.ClaudeCallError):
        claude_runner.build_args("지침", {}, "claude-opus-5-5", 2)
