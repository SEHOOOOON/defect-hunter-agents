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
import re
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
# 2026-12-12 사용자 결정(D-137, 사용량 줄이기): 탐색 중에 부르는 역할의 생각 수준(CLI --effort).
# 규칙 밖 탐색관은 심지 않은 진짜 결함을 찾은 역할이라 CLI 기본값 그대로, 나머지 세 역할만 medium(사용자 '규칙 밖 탐색관만 기본값, 나머지는 미디움').
# 표에 없는 역할(본 평가 전에 한 번 쓰는 기준 정리관, 꺼 둔 원인 분석관)은 기본값
EFFORT_BY_ROLE = {"탐색 설계관": "medium", "의미 판정관": "medium", "의미 판정관(기준 밖 검토)": "medium"}
FORBIDDEN_ARGS = {"--bare", "--dangerously-skip-permissions"}


class ClaudeCallError(Exception):
    pass


# ── 구독 한도(2026-12-06 사용자 결정 D-126) ─────────────────────────────────────────────
# 한도 오류가 나면 초기화 시각 + 5분까지 기다렸다가 같은 호출을 다시 함(탐색은 그 자리에서 이어 감).
# 깨어난 뒤 남은 일(REMAINING_EST_S, 반복 코드가 라운드마다 어림해 넣음)까지 마감(환경 변수 DH_AI_STEP_END, 유닉스 초 —
# 클라우드 일 시간 한도) 안에 끝나지 않으면
# 이 실행의 AI를 멈춤(STOPPED): 뒤 호출은 부르지 않고 실패로 남기며, 반복은 다음 라운드에서 끝냄 → 실행은 '실패'가 되고
# 클라우드 '다시 돌리기'가 초기화 뒤 그 일만 처음부터 다시 돌림. 예전에는 한도 뒤에도 라운드마다 실패 호출을 되풀이했음
# (12-06 리허설 두 번째 시도: 8~24라운드 동안 누르기 0번·실패 18번).
LIMIT_RE = re.compile(r"hit your [^.\n]{0,30}limit|usage limit|limit reached", re.I)
RESET_RE = re.compile(r"resets\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:\(([^)]+)\))?", re.I)
RESET_MARGIN_S = 300           # 초기화 뒤 5분 더
# 2026-12-12 사용자 결정(D-140, '못 읽으면 멈추고 알림'): 다시 열리는 시각이 없거나, 날짜가 붙었거나(주간 한도 등), 5시간 창보다 멀면
# 30분씩 기다리며 다시 돌리기 횟수를 헛되이 쓰지 않고 이 실행의 AI를 멈춤. 클라우드 다시 돌리기도 이 표시가 있으면 다시 돌리지 않음(사람이 시작)
UNREADABLE = -1
UNREADABLE_MARK = "다시 열리는 시각을 못 읽음"
DATE_RE = re.compile(r"resets\s+(?:at\s+|on\s+)?(?:mon|tue|wed|thu|fri|sat|sun|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
                     r"|\d{1,2}/\d{1,2}|\d{4}-\d{2}|\d{1,2}\s*(?:월|일))", re.I)
# 2026-12-12 사용자 결정(D-140, 'AI 일시 실패면 기다렸다 이어서 다시 부름'): 한도가 아닌 실패(JSON 아님·형식 오류·오류 응답·시간 초과)는
# 실행을 끝내지 않고 이만큼 기다린 뒤 같은 호출을 다시 부름(탐색은 그 자리에서 이어 감). 다 실패해야 그 호출이 실패
RETRY_WAITS_S = (60, 300, 300)
MAX_WAITS_PER_CALL = 3         # 한 호출에서 기다리기는 3번까지(그래도 한도면 멈춤)
STOPPED: str | None = None     # 한도로 AI를 멈춘 이유(한도 문구 그대로)
STOPPED_AT: str | None = None  # 멈춘 시각(UTC, 2026-12-06 부작용 점검: 다시 돌리기가 일이 끝난 시각 대신 이 시각으로 초기화를 셈)
REMAINING_EST_S = 120 * 60     # 깨어난 뒤 남은 일에 드는 시간 어림(초). 반복 코드가 남은 동작 수로 고쳐 넣음(2026-12-06 보완)
WAKE_MARGIN_S = 10 * 60        # 어림이 틀릴 때를 위한 여유
WAITS: list[dict] = []         # 기다린 기록(원장 counts.ai_waits)
TAPE = None                    # 끊긴 실행 이어 하기(hunter/resume.py): 있으면 답을 바로 저장하고, 저장된 답이 있으면 부르지 않고 씀
CALL_LOG: Path | None = None   # 호출 기록을 한 줄씩 바로 붙일 파일(runs/<번호>/calls.jsonl). 원장은 끝에 한 번 쓰므로, 중간에 끊겨도
                               # 사용량 기록이 남게 함(2026-12-06 보완, AGENTS 3절)


def limit_wait_s(text: str, now: float | None = None) -> int | None:
    """한도 오류 문구면 다시 부르기까지 기다릴 초, 아니면 None. 예: "You've hit your 5-hour limit · resets 7:50pm (UTC)"."""
    from datetime import datetime, timedelta, timezone
    if not text or not LIMIT_RE.search(text):
        return None
    m = RESET_RE.search(text)
    if not m or DATE_RE.search(text):
        return UNREADABLE
    now = time.time() if now is None else now
    tzname = (m.group(4) or "").strip()
    tz = None
    if tzname.upper() in ("UTC", "GMT"):
        tz = timezone.utc
    elif tzname:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(tzname)
        except Exception:  # noqa: BLE001 — 시간대 자료가 없으면 이 컴퓨터 시간대로 봄
            tz = None
    cur = datetime.fromtimestamp(now, tz) if tz else datetime.fromtimestamp(now).astimezone()
    h, mm, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap:
        h = h % 12 + (12 if ap == "pm" else 0)
    if h > 23 or mm > 59:
        return UNREADABLE
    target = cur.replace(hour=h, minute=mm, second=0, microsecond=0)
    if target <= cur:
        target += timedelta(days=1)
    wait = int((target - cur).total_seconds()) + RESET_MARGIN_S
    return wait if wait <= 5 * 3600 + 2 * RESET_MARGIN_S else UNREADABLE   # 5시간 창보다 길면 잘못 읽었거나 주간 한도


def _may_wait(wait_s: int) -> bool:
    """깨어나서 남은 일까지 마감 안에 끝낼 수 있으면 기다림. 처음엔 남은 일을 늘 120분으로 잡아, 기다릴 수 있는데도 멈추고
    처음부터 다시 돌려 이미 쓴 사용량을 버릴 수 있었음(2026-12-06 보완: 남은 동작 수로 어림)."""
    end = os.environ.get("DH_AI_STEP_END")
    if not end:
        return True     # 이 컴퓨터: 마감 없음
    try:
        return time.time() + wait_s + REMAINING_EST_S + WAKE_MARGIN_S <= float(end)
    except ValueError:
        return False


def set_remaining(actions_left: int, sec_per_action: float, final_reserve_s: int = 30 * 60) -> None:
    """반복 코드가 라운드마다 부름: 남은 동작 × 동작당 걸린 초(AI 기다림 포함) + 마지막 판정·재현 몫."""
    global REMAINING_EST_S
    REMAINING_EST_S = int(max(0, actions_left) * max(0.0, sec_per_action)) + final_reserve_s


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


def build_args(system_prompt: str, schema: dict, model: str, max_turns: int, effort: str | None = None) -> list[str]:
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
    ] + (["--effort", effort] if effort else [])
    bad = FORBIDDEN_ARGS.intersection(args)
    if bad:
        raise ClaudeCallError(f"금지된 옵션: {sorted(bad)}")
    return args


def call(role: str, system_prompt_path: Path, user_input: str, schema: dict,
         model: str = DEFAULT_MODEL, max_turns: int = 2, timeout_s: int = 600) -> tuple[dict | None, dict]:
    """에이전트를 한 번 부릅니다(아래 _call). 호출 기록은 CALL_LOG가 있으면 바로 한 줄씩 붙입니다."""
    real = lambda: _call(role, system_prompt_path, user_input, schema, model, max_turns, timeout_s)  # noqa: E731
    so, log = TAPE.call(role, user_input, real) if TAPE is not None else real()
    if CALL_LOG is not None:
        try:
            with open(CALL_LOG, "a", encoding="utf-8") as f:
                for r in log["calls"]:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        except OSError:
            pass   # 기록 파일을 못 써도 호출 결과는 그대로(원장에 다시 남음)
    return so, log


def _call(role: str, system_prompt_path: Path, user_input: str, schema: dict,
          model: str = DEFAULT_MODEL, max_turns: int = 2, timeout_s: int = 600) -> tuple[dict | None, dict]:
    """에이전트를 한 번 부릅니다. (structured_output, 호출 기록)을 돌려줍니다.

    한도가 아닌 실패면 RETRY_WAITS_S만큼 기다렸다가 같은 호출을 다시 부르고(D-140), 그래도 안 되면 None과 함께 오류 기록을 돌려줍니다.
    """
    prompt_text = Path(system_prompt_path).read_text(encoding="utf-8")
    records = []
    if STOPPED:
        records.append({"role": role, "prompt_version": _sha12(prompt_text), "model": model, "attempt": 1, "seconds": 0,
                        "input_tokens": 0, "output_tokens": 0, "cache_creation_tokens": 0, "cache_read_tokens": 0,
                        "total_cost_usd": None, "num_turns": None, "result": "구독 한도로 AI 멈춤(부르지 않음)", "stderr": ""})
        return None, {"calls": records}
    attempt, waits, retry = 0, 0, False
    while attempt < 1 + len(RETRY_WAITS_S):
        if retry:   # 한도가 아닌 실패 뒤: 조금 기다렸다가 같은 호출을 다시(실행은 그 자리에서 이어 감, D-140)
            print(f"  AI 호출 실패({role}, {attempt}번째) → {RETRY_WAITS_S[attempt - 1] // 60}분 기다렸다가 다시 부름", flush=True)
            time.sleep(RETRY_WAITS_S[attempt - 1])
            retry = False
        attempt += 1
        with tempfile.TemporaryDirectory(prefix="dh_call_") as work:
            args = build_args(prompt_text, schema, model, max_turns, EFFORT_BY_ROLE.get(role))
            t0 = time.time()
            try:
                proc = subprocess.run(args, input=user_input, capture_output=True, text=True, encoding="utf-8",
                                      cwd=work, env=_child_env(), timeout=timeout_s)
            except subprocess.TimeoutExpired:  # 2026-11-29(검수): 시간 초과가 실행 전체를 멈추게 했음 → 실패 기록 후 한 번 더
                records.append({"role": role, "prompt_version": _sha12(prompt_text), "model": model, "attempt": attempt,
                                "seconds": timeout_s, "input_tokens": 0, "output_tokens": 0, "cache_creation_tokens": 0,
                                "cache_read_tokens": 0, "total_cost_usd": None, "num_turns": None,
                                "result": f"시간 초과({timeout_s}초)", "stderr": ""})
                retry = True
                continue
            seconds = round(time.time() - t0, 1)
        rec = {"role": role, "prompt_version": _sha12(prompt_text), "model": model, "effort": EFFORT_BY_ROLE.get(role) or "기본", "attempt": attempt,
               "seconds": seconds, "input_tokens": 0, "output_tokens": 0, "cache_creation_tokens": 0,
               "cache_read_tokens": 0, "total_cost_usd": None, "num_turns": None, "result": "error",
               "stderr": proc.stderr.strip()[:300]}
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            rec["result"] = f"JSON 아님(종료 코드 {proc.returncode})"
            rec["stdout_head"] = proc.stdout.strip()[:300]
            records.append(rec)
            hit = _on_limit(role, proc.stdout + "\n" + proc.stderr, waits)
            if hit == "wait":
                records.pop()   # 한도로 못 한 시도는 호출로 세지 않음(기다린 기록은 WAITS → 원장 counts.ai_waits)
                attempt, waits = attempt - 1, waits + 1
                continue
            if hit == "stop":
                break
            # 2026-12-12 검수: 한도가 아닌 'JSON 아님'(CLI가 중간에 끊김 등)도 다시 부름. 예전엔 바로 끝내,
            # 규칙 밖 탐색관 한 번의 일시 오류로 'AI 호출' 실행 전체가 실패해 처음부터 다시 돌았음(D-139·D-140)
            retry = True
            continue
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
            if out.get("is_error"):
                hit = _on_limit(role, f"{out.get('result')}\n{proc.stderr}", waits)
                if hit == "wait":
                    records.pop()   # 위와 같음
                    attempt, waits = attempt - 1, waits + 1   # 기다린 뒤 같은 시도를 다시(시도 수에 안 셈)
                    continue
                if hit == "stop":
                    break
            retry = True
            continue
        rec["result"] = "성공"
        records.append(rec)
        return so, {"calls": records}
    return None, {"calls": records}


def _on_limit(role: str, text: str, waits: int) -> str | None:
    """한도 오류면 기다리거나('wait') 이 실행의 AI를 멈춤('stop'). 한도가 아니면 None."""
    global STOPPED, STOPPED_AT
    wait_s = limit_wait_s(text)
    if wait_s is None:
        return None
    msg = next((ln.strip() for ln in text.splitlines() if LIMIT_RE.search(ln)), text.strip()[:200])[:200]
    if wait_s == UNREADABLE:   # D-140: 기다리지 않고 멈춤 → 사람이 한도가 풀린 뒤 다시 시작
        STOPPED = f"{msg} ({UNREADABLE_MARK} — 멈춤, 사람이 다시 시작)"
        STOPPED_AT = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        print(f"  구독 한도({msg}) → {UNREADABLE_MARK}(주간 한도일 수 있음). 이 실행의 AI를 멈추고 자동으로 다시 돌리지 않음({role})", flush=True)
        return "stop"
    if waits < MAX_WAITS_PER_CALL and _may_wait(wait_s):
        WAITS.append({"role": role, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seconds": wait_s, "message": msg})
        print(f"  구독 한도({msg}) → {wait_s // 60}분 기다렸다가 같은 호출을 다시 함({role})", flush=True)
        time.sleep(wait_s)
        return "wait"
    STOPPED = msg
    STOPPED_AT = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(f"  구독 한도({msg}) → 마감 안에 초기화되지 않아 이 실행의 AI를 멈춤({role}). 클라우드는 초기화 뒤 이 일을 다시 돌림", flush=True)
    return "stop"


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
