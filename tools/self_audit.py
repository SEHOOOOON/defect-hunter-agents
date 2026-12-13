"""탐색 실행 자체 점검(2026-11-29, D-78): 실행 기록만 보고 '예산·시간·AI 호출이 헛되이 쓰인 곳'을 찾습니다.

왜: 본 평가 전날 사람이 기록을 손으로 뜯어보다가 두 가지를 찾았음 —
  ① 'AI 미호출'의 무작위 누르기가 장비를 고르지 않은 채 제어 버튼을 골라 그 구간의 약 22%를 '실행 오류'로 버림(D-76)
  ② 'AI 호출'이 남은 예산 2~22동작에도 탐색 설계관을 다시 불러 AI 호출을 거의 헛되이 씀(D-77)
같은 종류의 문제를 사람이 우연히 찾지 않도록, 실행이 끝날 때마다 이 점검을 돌려 '살펴볼 것'을 띄웁니다.

보는 것(정답·판 내용은 보지 않고 수만 셈):
  - 구간별(공통 앞부분 / 두 길 비교 / 무작위 누르기 / AI 설계) 동작 수, 설정 동작 비율, 실행 오류 비율과 이유
  - 아무것도 안 바뀐 동작 비율, 2초 넘게 걸린 동작, 새 창 여는 데 쓴 시간
  - 같은 절차를 다시 돈 계획 수
  - AI 라운드마다 쓴 동작 수(적게 쓴 라운드 = 헛호출 의심), 두 길 비교 결과(실행 오류로 판정 못 한 비율)
  - 예산 대비 실제 누른 수(넘음·남김), AI 호출 실패, 원장의 멈춘 이유

실행: python tools/self_audit.py runs/R047 runs/R028 ...   (폴더마다 ledger.json·steps.jsonl(.gz)·relations.json)
      python tools/self_audit.py runs/R047 --md 자체점검.md     (마크다운으로도 저장)
종료 코드: 늘 0(알림용 도구, 실행을 막지 않음). 이 도구는 탐색·채점에 쓰이지 않아 잠금 밖입니다.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import re
import sys
from pathlib import Path

# 살펴볼 것을 띄우는 기준(처음 정한 값, 2026-11-29 실행 기록으로 정함)
LIMITS = {
    "phase_error_rate": 0.15,     # 구간의 실행 오류가 15% 넘음(앞부분의 '끊긴 동안 제어 시도'는 일부러 넣은 떠보기라 약 9%)
    "noop_rate": 0.10,            # 아무것도 안 바뀐 동작이 10% 넘음
    "small_round": 50,            # AI 라운드가 50동작 미만만 씀(설계관 호출 대비 헛호출 의심)
    "relation_error_rate": 0.10,  # 두 길 비교 중 실행 오류로 판정 못 한 것이 10% 넘음
    "overrun_rate": 0.01,         # 예산보다 1% 넘게 더 누름
    "underrun_rate": 0.02,        # 예산보다 2% 넘게 덜 누름
    "dup_rate": 0.05,             # 같은 절차를 다시 돈 계획이 5% 넘음
    "slow_share": 0.10,           # 2초 넘게 걸린 동작에 쓴 시간이 전체의 10% 넘음
    "free_share_gap": 0.20,       # 규칙 밖 탐색관 몫이 AI 몫의 30% 미만(반씩이 목표, D-117) — 0.5 − 0.2
    "free_drop_rate": 0.50,       # 규칙 밖 탐색관 의심 중 인용 검사로 버린 것이 절반 넘음(화면을 잘못 읽음)
    "stall_s": 60.0,              # 한 동작 사이가 60초 넘게 빔 — 느린 동작이 아니라 컴퓨터 절전·멈춤 의심(2026-12-05, 35분 빈 구간이 절전이었음)
}


def phase(cid: str | None) -> str:
    cid = cid or ""
    if cid.startswith("CH-W"):
        return "무작위 누르기"
    if cid.startswith("CH-F"):
        return "AI 규칙 밖"
    if re.match(r"^(FA\d+-)?CH-A\d", cid) or cid.startswith("FA"):
        return "AI 설계"
    if cid.endswith(":A") or cid.endswith(":B"):
        return "두 길 비교"
    return "공통 앞부분"


def _open(p: Path):
    return gzip.open(p, "rt", encoding="utf-8") if p.suffix == ".gz" else open(p, encoding="utf-8")


def audit(run_dir: Path) -> tuple[dict, list[str]]:
    led = json.loads((run_dir / "ledger.json").read_text(encoding="utf-8"))
    steps_f = run_dir / "steps.jsonl" if (run_dir / "steps.jsonl").exists() else run_dir / "steps.jsonl.gz"
    tot, setup, err, noop, slow_n, slow_t = (collections.Counter() for _ in range(6))
    why = collections.defaultdict(collections.Counter)
    seqs: dict[str, list] = collections.defaultdict(list)
    open_t, t_first, t_last, prev_t, prev_cid = 0.0, None, None, None, None
    stalls: list[tuple[str, float]] = []   # (계획 이름, 빈 초) — 절전·멈춤 의심, 느린 동작·새 창 시간에서 뺌
    if steps_f.exists():
        with _open(steps_f) as f:
            for line in f:
                s = json.loads(line)
                cid = s.get("charter_id")
                p = phase(cid)
                tot[p] += 1
                if s.get("kind") == "setup":
                    setup[p] += 1
                seqs[cid].append((s["action"]["name"], json.dumps(s["action"].get("args"), sort_keys=True)))
                t = s.get("t")
                if t is not None:
                    t_first = t if t_first is None else t_first
                    t_last = t
                    if prev_t is not None:
                        dt = t - prev_t
                        if dt > LIMITS["stall_s"]:
                            stalls.append((cid or "", dt))
                        elif cid != prev_cid:
                            open_t += dt
                        elif dt > 2.0:
                            slow_n[p] += 1
                            slow_t[p] += dt
                    prev_t, prev_cid = t, cid
                if not s.get("ok"):
                    err[p] += 1
                    why[p][re.sub(r"#[\w-]+|\d+", "…", (s.get("error") or "")[:40])] += 1
                    continue
                b, a = s.get("before") or {}, s.get("state") or {}
                if b and a and b.get("internal") == a.get("internal") and \
                        (b.get("screen") or {}).get("panel") == (a.get("screen") or {}).get("panel") and \
                        (b.get("screen") or {}).get("cards") == (a.get("screen") or {}).get("cards") and not s.get("toasts"):
                    noop[p] += 1
    rels = json.loads((run_dir / "relations.json").read_text(encoding="utf-8")) if (run_dir / "relations.json").exists() else []
    rel_res = collections.Counter(r.get("result") for r in rels)
    fixed = [tuple(v) for k, v in seqs.items() if k and not k.startswith("CH-W")]
    dup = sum(n - 1 for n in collections.Counter(fixed).values() if n > 1)
    c = led.get("counts") or {}
    budget = (led.get("budget") or {}).get("actions") or 0
    acted = c.get("actions") or 0
    span = (t_last - t_first) if (t_first is not None and t_last is not None) else 0.0
    stall_t = sum(d for _, d in stalls)
    span -= stall_t   # 절전·멈춤으로 빈 시간은 실제로 돈 시간에서 뺌
    calls = led.get("calls") or []
    roles = collections.Counter(x.get("role") for x in calls)
    cost = sum(x.get("total_cost_usd") or 0 for x in calls)
    small = [r for r in (led.get("rounds") or []) if r.get("source") == "탐색 설계관" and (r.get("actions") or 0) < LIMITS["small_round"]]

    flags = []
    for p in tot:
        if tot[p] >= 100 and err[p] / tot[p] > LIMITS["phase_error_rate"]:
            top = ", ".join(f"{k}({n})" for k, n in why[p].most_common(2))
            flags.append(f"'{p}' 구간의 실행 오류 {err[p]}/{tot[p]}({err[p] / tot[p]:.0%}) — 예산이 눌리지 않은 동작에 쓰임. 주된 이유: {top}")
        if tot[p] >= 100 and noop[p] / tot[p] > LIMITS["noop_rate"]:
            flags.append(f"'{p}' 구간에서 아무것도 안 바뀐 동작 {noop[p]}/{tot[p]}({noop[p] / tot[p]:.0%})")
    if small:
        flags.append(f"탐색 설계관 라운드 {len(small)}번이 {LIMITS['small_round']}동작 미만만 씀"
                     f"({', '.join(str(r.get('actions')) for r in small)}동작) — AI 호출이 거의 헛됨")
    n_rel = sum(rel_res.values())
    if n_rel and rel_res.get("실행 오류(판정 안 함)", 0) / n_rel > LIMITS["relation_error_rate"]:
        flags.append(f"두 길 비교 {n_rel}개 중 {rel_res['실행 오류(판정 안 함)']}개가 실행 오류로 판정 못 함")
    common = c.get("common_rule_actions") or 0  # 'AI 호출'만 끝에 하는 상식 규칙 확인(D-43, 정해진 설계라 넘음으로 세지 않음)
    if budget and acted - common > budget * (1 + LIMITS["overrun_rate"]):
        flags.append(f"예산 {budget}보다 {acted - common - budget}동작 더 누름({(acted - common - budget) / budget:.1%}, 상식 규칙 확인 {common}동작은 뺌) — 방식끼리 비교할 때 실제 누른 수를 나란히")
    if budget and acted < budget * (1 - LIMITS["underrun_rate"]) and not led.get("counts", {}).get("explore_stopped"):
        flags.append(f"예산 {budget}보다 {budget - acted}동작 덜 누름({(budget - acted) / budget:.1%}), 멈춘 이유: {led.get('stopped')}")
    if fixed and dup / len(fixed) > LIMITS["dup_rate"]:
        flags.append(f"같은 절차를 다시 돈 계획 {dup}/{len(fixed)}")
    if span and sum(slow_t.values()) / span > LIMITS["slow_share"]:
        flags.append(f"2초 넘게 걸린 동작에 {sum(slow_t.values()):.0f}초(전체 {span:.0f}초의 {sum(slow_t.values()) / span:.0%})")
    if stalls:
        flags.append(f"동작 사이가 {LIMITS['stall_s']:.0f}초 넘게 빈 곳 {len(stalls)}번, 모두 {stall_t / 60:.0f}분 — 컴퓨터 절전·멈춤 의심"
                     f"(가장 긴 것 {max(d for _, d in stalls) / 60:.0f}분, 계획 {max(stalls, key=lambda x: x[1])[0]}). 걸린 시간을 말할 때 이 시간은 뺄 것")
    failed = {k: v for k, v in (c.get("ai_failed") or {}).items() if v}
    if failed:
        flags.append(f"AI 호출이 끝내 실패: {failed}")
    if c.get("explore_stopped"):
        flags.append(f"탐색이 중간에 멈춤: {c['explore_stopped']}")
    # 2026-12-06 보완(조용한 실패 점검): 판정 코드 예외·마무리 단계 예외·구독 한도 대기를 숫자로 띄움(예전엔 단서 목록에만 묻혔음)
    if c.get("detector_errors"):
        flags.append(f"판정 코드가 예외로 일부 검사를 못 한 단계 {c['detector_errors']}번 — 그 단계의 위반을 놓쳤을 수 있음(단서 목록 '감지기 오류')")
    if c.get("late_errors"):
        flags.append(f"마무리 단계 오류: {'; '.join(c['late_errors'])[:200]}")
    if c.get("ai_waits"):
        flags.append(f"구독 한도로 기다림 {len(c['ai_waits'])}번(모두 {sum(w.get('seconds', 0) for w in c['ai_waits']) / 60:.0f}분) — 걸린 시간 비교에서 뺄 것")
    if c.get("ai_stopped"):
        flags.append(f"구독 한도로 AI 멈춤: {str(c['ai_stopped'])[:100]}")
    fr = (led.get("outside") or {}).get("free")   # 규칙 밖 탐색관(D-117)
    if fr is not None:
        ai_n = tot["AI 설계"] + tot["AI 규칙 밖"]
        if ai_n >= 100 and tot["AI 규칙 밖"] / ai_n < 0.5 - LIMITS["free_share_gap"]:
            flags.append(f"규칙 밖 탐색관이 AI 몫의 {tot['AI 규칙 밖'] / ai_n:.0%}만 누름({tot['AI 규칙 밖']}/{ai_n}) — 반씩이 목표. 탐색 계획을 거의 안 냈는지 라운드 기록을 볼 것")
        n_s = (fr.get("kept") or 0) + (fr.get("dropped_by_citation") or 0)
        if n_s >= 4 and (fr.get("dropped_by_citation") or 0) / n_s > LIMITS["free_drop_rate"]:
            flags.append(f"규칙 밖 탐색관 의심 {n_s}개 중 {fr['dropped_by_citation']}개가 인용 검사로 버려짐 — 화면 변화 지도를 잘못 읽는지 볼 것(free_hunt.json)")
        if fr.get("skipped_over_cap"):
            flags.append(f"규칙 밖 탐색관 의심 중 상한이나 일 끝 시각 때문에 재현 안 한 것 {fr['skipped_over_cap']}개")
        if acted and (fr.get("reviewed_steps") or 0) < acted * 0.95:
            flags.append(f"규칙 밖 탐색관이 본 단계 {fr.get('reviewed_steps')}개 < 누른 수 {acted} — 지도가 모든 단계를 덮지 못함")

    info = {"run_id": led.get("run_id"), "arm": led.get("arm"), "budget": budget, "acted": acted, "seconds": c.get("seconds"),
            "phases": {p: {"actions": tot[p], "setup": setup[p], "errors": err[p], "noop": noop[p], "slow": slow_n[p],
                           "slow_s": round(slow_t[p]), "top_errors": why[p].most_common(3)} for p in tot},
            "window_open_s": round(open_t), "windows": len(seqs), "stall_n": len(stalls), "stall_s": round(stall_t), "dup": dup, "relations": dict(rel_res),
            "calls": dict(roles), "cost_api_equiv": round(cost, 3), "stopped": led.get("stopped"),
            "free": (led.get("outside") or {}).get("free")}
    return info, flags


def render(info: dict, flags: list[str]) -> str:
    arm = {"code_only": "AI 미호출", "ai_team": "AI 호출"}.get(info["arm"], info["arm"])
    L = [f"## {info['run_id']} ({arm}) — 예산 {info['budget']} · 누름 {info['acted']} · {info['seconds']}초", "",
         "| 구간 | 동작 | 설정 동작 | 실행 오류 | 아무것도 안 바뀜 | 2초 넘음 |", "|---|---:|---:|---:|---:|---:|"]
    for p, x in info["phases"].items():
        a = max(1, x["actions"])
        L.append(f"| {p} | {x['actions']} | {x['setup']} ({x['setup'] / a:.0%}) | {x['errors']} ({x['errors'] / a:.0%}) | "
                 f"{x['noop']} ({x['noop'] / a:.0%}) | {x['slow']}번 {x['slow_s']}초 |")
    L += ["", f"- 계획(새 창) {info['windows']}개, 계획 사이 시간 약 {info['window_open_s']}초(새 창 열기와 그사이 AI 호출 포함) · 같은 절차 다시 돈 계획 {info['dup']}개 · "
              f"두 길 비교 {info['relations'] or '없음'}",
          f"- 절전·멈춤 의심(동작 사이 {LIMITS['stall_s']:.0f}초 넘게 빔) {info.get('stall_n', 0)}번 {info.get('stall_s', 0)}초 — 위 시간 계산에서 뺌",
          f"- AI 호출 {info['calls'] or '없음'}(API 환산 약 ${info['cost_api_equiv']}, 실제 청구 아님) · 멈춘 이유: {info['stopped']}", ""]
    L += ["**살펴볼 것**", ""] + ([f"- {f}" for f in flags] or ["- 없음"]) + [""]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="탐색 실행 자체 점검(낭비·이상 신호)")
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--md", help="마크다운으로 저장할 파일")
    a = ap.parse_args(argv)
    out = ["# 탐색 실행 자체 점검", "", "> `tools/self_audit.py`가 실행 기록의 수만 세어 만듦(정답·판 내용은 안 봄). 기준은 파일 맨 위 LIMITS.", ""]
    total_flags = 0
    for r in a.runs:
        d = Path(r)
        if not (d / "ledger.json").exists():
            out.append(f"## {d.name} — 결과 기록 파일(ledger.json) 없음: 중간에 끊긴 실행\n")
            total_flags += 1
            continue
        info, flags = audit(d)
        total_flags += len(flags)
        out.append(render(info, flags))
    out.append(f"살펴볼 것 모두 {total_flags}개")
    text = "\n".join(out)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    if a.md:
        Path(a.md).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
