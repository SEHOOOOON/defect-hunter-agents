"""Claude Code 구독 헤드리스 호출기 (PLAN 9-1).

- 자식 환경에서 ANTHROPIC_API_KEY를 지웁니다(키가 있으면 -p 실행은 API로 청구됨).
- --bare는 쓰지 않습니다(구독 로그인을 읽지 않음). 인자에 들어오면 막습니다.
- 모든 호출은 도구 없이(--tools ""), 사용자 설정·MCP·슬래시 명령 없이, 입력만 든 임시 폴더에서 실행합니다.
- 호출마다 사용량과 total_cost_usd(API 환산 추정, 실제 청구 아님)를 기록합니다.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

def _find_cli() -> Path:
    """Claude Code 위치: 환경 변수 CLAUDE_EXE → 이 PC의 설치 위치(Windows) → PATH의 claude(클라우드 리눅스, 2026-11-29)."""
    import shutil
    if os.environ.get("CLAUDE_EXE"):
        return Path(os.environ["CLAUDE_EXE"])
    win = Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe"
    if win.exists():
        return win
    found = shutil.which("claude")
    return Path(found) if found else win


CLAUDE_EXE = _find_cli()
DEFAULT_MODEL = "claude-opus-5-5"
FORBIDDEN_ARGS = {"--bare", "--dangerously-skip-permissions"}


class ClaudeCallError(Exception):
    pass


def _sha12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def cli_version() -> str:
    out = subprocess.run([str(CLAUDE_EXE), "--version"], capture_output=True, text=True, encoding="utf-8",
                         env=_child_env(), timeout=60)
    return out.stdout.strip()


BILLING_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
               "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "AWS_BEARER_TOKEN_BEDROCK")


def preflight() -> str | None:
    """'AI 호출' 실행 시작 전 확인(사용량을 쓰지 않음): AI 실행 파일이 있고 버전을 답하는지. 문제면 이유 글, 괜찮으면 None.
    2026-12-05(전체 점검 A7): 예전엔 공통 앞부분 약 3,000동작을 다 돈 뒤 첫 AI 호출에서야 알았음."""
    try:
        v = cli_version()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"AI 실행 파일을 부르지 못함({type(e).__name__}: {str(e)[:120]})"
    return None if v else "AI 실행 파일이 버전을 답하지 않음"


def _child_env() -> dict:
    env = dict(os.environ)
    # 구독(로그인) 말고 다른 곳으로 청구될 수 있는 변수는 모두 지움(2026-12-05 전체 점검 A6: 예전엔 API 키 하나만)
    for k in BILLING_ENV:
        env.pop(k, None)
    env["DISABLE_AUTOUPDATER"] = "1"
    return env


def build_args(system_prompt: str, schema: dict, model: str, max_turns: int) -> list[str]:
    # --system-prompt-file은 이 CLI(2.1.332) 도움말에 없어서 지침 내용을 직접 넘깁니다.
    # --max-turns는 도움말에는 없지만 0단계 시험 호출에서 동작을 확인했습니다.
    # CLI는 '$schema'(2020-12 판 표시)를 받아들이지 않아서, 넘길 때만 뺍니다(2026-11-27 확인).
    cli_schema = {k: v for k, v in schema.items() if k != "$schema"}
    args = [
        str(CLAUDE_EXE), "-p",
        "--output-format", "json",
        "--json-schema", json.dumps(cli_schema, ensure_ascii=False),
        "--model", model,
        "--max-turns", str(max_turns),
        "--no-session-persistence",
        "--tools", "",
        "--setting-sources", "project,local",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--system-prompt", system_prompt,
    ]
    bad = FORBIDDEN_ARGS.intersection(args)
    if bad:
        raise ClaudeCallError(f"금지된 옵션: {sorted(bad)}")
    return args


def call(role: str, system_prompt_path: Path, user_input: str, schema: dict,
         model: str = DEFAULT_MODEL, max_turns: int = 2, timeout_s: int = 600) -> tuple[dict | None, dict]:
    """에이전트를 한 번 부릅니다. (structured_output, 호출 기록)을 돌려줍니다.

    structured_output이 없으면 1번만 다시 부르고, 그래도 없으면 None과 함께 오류 기록을 돌려줍니다.
    """
    prompt_text = Path(system_prompt_path).read_text(encoding="utf-8")
    records = []
    for attempt in (1, 2):
        with tempfile.TemporaryDirectory(prefix="dh_call_") as work:
            args = build_args(prompt_text, schema, model, max_turns)
            t0 = time.time()
            try:
                proc = subprocess.run(args, input=user_input, capture_output=True, text=True, encoding="utf-8",
                                      cwd=work, env=_child_env(), timeout=timeout_s)
            except subprocess.TimeoutExpired:  # 2026-11-29(검수): 시간 초과가 실행 전체를 멈추게 했음 → 실패 기록 후 한 번 더
                records.append({"role": role, "prompt_version": _sha12(prompt_text), "model": model, "attempt": attempt,
                                "seconds": timeout_s, "input_tokens": 0, "output_tokens": 0, "cache_creation_tokens": 0,
                                "cache_read_tokens": 0, "total_cost_usd": None, "num_turns": None,
                                "result": f"시간 초과({timeout_s}초)", "stderr": ""})
                continue
            seconds = round(time.time() - t0, 1)
        rec = {"role": role, "prompt_version": _sha12(prompt_text), "model": model, "attempt": attempt,
               "seconds": seconds, "input_tokens": 0, "output_tokens": 0, "cache_creation_tokens": 0,
               "cache_read_tokens": 0, "total_cost_usd": None, "num_turns": None, "result": "error",
               "stderr": proc.stderr.strip()[:300]}
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            rec["result"] = f"JSON 아님(종료 코드 {proc.returncode})"
            rec["stdout_head"] = proc.stdout.strip()[:300]
            records.append(rec)
            break
        u = out.get("usage") or {}
        rec.update(input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
                   cache_creation_tokens=u.get("cache_creation_input_tokens", 0),
                   cache_read_tokens=u.get("cache_read_input_tokens", 0),
                   total_cost_usd=out.get("total_cost_usd"), num_turns=out.get("num_turns"),
                   models_used=sorted((out.get("modelUsage") or {}).keys()))
        so = out.get("structured_output")
        if out.get("is_error") or so is None:
            rec["result"] = "형식 오류" if not out.get("is_error") else f"오류: {str(out.get('result'))[:200]}"
            records.append(rec)
            continue
        rec["result"] = "성공"
        records.append(rec)
        return so, {"calls": records}
    return None, {"calls": records}


def failed_calls(records: list[dict]) -> dict[str, int]:
    """역할별로 '끝내 답을 못 받은 호출' 수. 한 호출은 시도 1(과 다시 부른 시도 2)로 이루어지고, 마지막 시도가 성공이 아니면 실패.
    분석 계획 v2 4절: 탐색에 쓰이는 호출(탐색 설계관·의미 판정관·기준 밖 검토)이 실패하면 그 실행은 '실패'."""
    out: dict[str, int] = {}
    last: dict | None = None
    for r in list(records) + [None]:
        if last is not None and (r is None or r.get("attempt", 1) == 1):
            if last.get("result") != "성공":
                out[last["role"]] = out.get(last["role"], 0) + 1
        last = r
    return out
