"""규칙 밖 탐색관(AI) — 규칙 카드 없이 요구사항과 화면만 보고 찾는 둘째 AI(2026-12-03 사용자 요청, D-117).

사용자 말: "판정 자체가 틀릴 수 있잖아? 판정이 통과라고 하면 그대로 지나가는 거고? 규칙 밖 검토 AI를 더 강화하자, 적어도 5:5".

- 'AI 호출'의 AI 몫(공통 앞부분 뒤 남은 예산)을 **탐색 설계관(규칙 기반)과 반씩** 나눠 씁니다. 라운드마다 지금까지 덜 누른 쪽을 부름.
- 이 AI에게는 규칙 카드도 판정 결과도 주지 않습니다. 요구사항 문서(SRS v2)·동작 목록·**화면 변화 지도**(`hunter/screen_map.py`)만.
- 화면 변화 지도는 공통 앞부분을 포함한 **모든 단계**를 묶음으로 한 번씩 보여 줍니다(이미 본 묶음은 다시 안 보냄).
  그래서 판정 코드가 통과로 넘긴 단계도 화면이 이상하면 이 AI가 볼 수 있습니다.
- 의심은 인용 검사(그 단계 화면에 그 글이 정말 있었나 / 그 요소가 정말 안 바뀌었나) → 새 창에서 2번 재현 → '기준 밖 의심'(사람 판단).
  1·2층 결함 후보와 섞지 않고, 이슈로 자동 등록하지 않음(AGENTS 4-1, D-41과 같음). 짝짓기에서는 기준 밖 의심과 같이 셈.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from hunter import claude_runner, screen_map

ROOT = Path(__file__).resolve().parents[1]
PROMPT = ROOT / "agents" / "free_hunter.md"
SCHEMA_PATH = ROOT / "docs" / "계약" / "schemas" / "free_hunter.schema.json"
SRS = ROOT / "docs" / "v2" / "02_PRODUCT_SRS_v2.md"
ANSWERS = [("사람의 답 v1", "rules/답변.yaml"), ("사람의 답 v2", "rules/v2/답변.yaml")]
CHUNK = 80000      # 한 번에 보내는 지도 크기(글자). 7,000동작 지도(약 34만 자)는 4~5번에 나눠 보냄
MAX_REPRO = None   # 재현해 볼 의심 수 상한 없음(2026-12-13 사용자 '제한을 푸는 게 어때', D-146. 10은 리허설에서 이미 꽉 찼음). 재현은 AI를 부르지 않음
REPRO_MARGIN_S = 15 * 60   # 대신 일 끝(DH_AI_STEP_END)까지 이만큼 안 남으면 남은 재현을 건너뜀 — 원장 쓰기·올리기 몫. 일 시간 상한을 넘기면 실행 전체를 잃음


def _split(groups: list[dict], size: int) -> list[list[dict]]:
    out, cur, n = [], [], 0
    for g in groups:
        k = len(json.dumps(g, ensure_ascii=False))
        if cur and n + k > size:
            out.append(cur)
            cur, n = [], 0
        cur.append(g)
        n += k
    return out + ([cur] if cur else [])


def _bad_fields(it: dict, req: dict) -> bool:
    """AI 응답 항목에서 꼭 있어야 할 칸이 비었거나 형식이 다른지. 목록 칸은 빈 목록·글이 아닌 원소도 잘못으로 봄."""
    for k, t in req.items():
        v = it.get(k)
        if not isinstance(v, t) or not v or (t is str and not v.strip()):
            return True
        if t is list and not all(isinstance(x, str) and x for x in v):
            return True
    return False



def by_times(kept: list[dict], work: list[dict]) -> tuple[list[dict], dict]:
    """2026-12-12 사용자 결정(D-140, '여러 번 나온 것 먼저'): 재현 상한(MAX_REPRO) 안에 들 의심을 들어온 순서가 아니라
    같은 질문·같은 증상(같은 글·같은 요소)을 여러 번 짚은 것부터 고름(같으면 들어온 순서). 뒤 라운드 의심이 순서만으로 잘리지 않게.
    (정렬한 목록, id(의심) → 나온 횟수)를 돌려줌."""
    from collections import Counter
    sym = lambda it: (it.get("symptom"), it.get("quote") or it.get("element"))  # noqa: E731
    n_q = Counter(it["question_key"] for it in kept)
    n_s = Counter(sym(it) for it in kept)
    times = {id(it): max(n_q[it["question_key"]], n_s[sym(it)]) for it in work}
    return sorted(work, key=lambda it: -times[id(it)]), times


class FreeHunter:
    def __init__(self, ex, log):
        self.ex, self.log = ex, log
        self.shown: set = set()
        self.calls: list = []
        self.taken = 0                  # 탐색 라운드 쪽이 이미 실행 원장에 옮긴 호출 수(두 번 세지 않게)
        self.kept: list[dict] = []      # 인용 검사를 통과한 의심
        self.dropped: list[dict] = []
        self.actions = 0                # 이 AI가 낸 탐색 계획으로 누른 수
        self.exhausted = False          # 누를 만한 계획을 더 내지 않음 → 다시 부르지 않음
        self.last_failed = False        # 이번 라운드에 끝내 답을 못 받은 호출이 있었음(그때는 '할 일 없음'으로 보지 않음)
        self.reviewed_steps = 0
        self.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        from hunter import loop
        # 사람의 답(요구사항 해석, v1·v2)도 줌(2026-12-19 D-177): 성적표에서 헛짚은 정상 12개 중 8개가 패널 조작이었고, 패널의
        # '정상'(+1 뒤 −1이면 처음 값, 적용 전에는 장비가 안 바뀜 등)은 요구사항 문서가 아니라 사람의 답에 정해져 있음. 식 초안관은 이미 받음
        self.base = ("## 요구사항 문서(SRS v2)\n\n" + SRS.read_text(encoding="utf-8") +
                     "".join(f"\n\n## {t}(요구사항이 애매한 곳에 사람이 정한 해석)\n\n" + (ROOT / f).read_text(encoding="utf-8") for t, f in ANSWERS) +
                     "\n\n## 동작 목록\n\n" + loop.action_doc(True) + "\n")

    def _records(self) -> dict:
        from hunter.replay_check import records
        return {r["id"]: r for r in records(self.ex.out_dir)}

    def _input(self, chunk: list[dict], part: str, charter_req: str, past_on: bool = True) -> str:
        # past_on=False: 성적표처럼 호출끼리 독립이어야 할 때(앞 호출 의심이 뒤 호출의 비슷한 진짜를 덜 잡게 만듦, 2026-12-19 D-177)
        past = list(dict.fromkeys(x["question_key"] for x in self.kept))[-30:] if past_on else []   # 들어온 순서로 마지막 30개(예전엔 글자순, 2026-12-05 A9)
        return (self.base + "\n## 지난 라운드에 낸 의심(되풀이하지 말 것)\n\n" + ("\n".join(f"- {q}" for q in past) or "- 없음") +
                f"\n\n## 이번 요청\n\n- 지도 부분: {part}\n- 탐색 계획: {charter_req}\n\n## 화면 변화 지도\n\n```json\n" +
                json.dumps(chunk, ensure_ascii=False, separators=(",", ":")) + "\n```\n")

    def _check(self, items: list, groups: list[dict], recs: dict) -> None:
        ev = screen_map.evidence_of(groups)
        for it in items or []:
            if not isinstance(it, dict):
                continue
            e, m = it.get("evidence_id"), it.get("map_id")
            rec = recs.get(e) if isinstance(e, str) else None
            why = None
            if _bad_fields(it, {"evidence_id": str, "map_id": str, "question_key": str, "expectation": str, "reason": str}):
                why = "필수 칸이 비었거나 형식이 다름"   # 형식이 어긋난 항목 하나로 실행 전체가 멈추지 않게(2026-12-05 전체 점검)
            elif m not in ev or e not in ev[m] or rec is None:
                why = "없는 묶음·단계 ID"
            elif it.get("symptom") == "wrong_text":
                q = (it.get("quote") or "").strip().rstrip("…")   # '…'는 지도가 긴 글을 줄이며 붙인 것
                it = {**it, "quote": q}   # 재현 스크립트도 같은 글을 찾게
                if len(q) < 3 or q not in screen_map.text_after(rec):
                    why = "인용한 글이 그 단계 화면·안내에 없음"
            elif it.get("symptom") == "no_change":
                el = it.get("element") or ""
                a, b = screen_map.lines(rec["before"]["screen"]), screen_map.lines(rec["state"]["screen"])
                if el not in b or a.get(el) != b.get(el):
                    why = "그 요소가 없거나 그 단계에서 실제로 바뀌었음"
            else:
                why = "증상 종류가 없음"
            (self.dropped if why else self.kept).append({**it, **({"dropped": why} if why else {})})

    def review(self, round_no: int, charter_req: str | None) -> list[dict]:
        """아직 안 본 화면 변화 묶음을 보여 주고 의심을 받음. charter_req가 있으면 마지막 부분에서 탐색 계획도 받음."""
        recs = self._records()
        groups, keys = screen_map.build(recs.values(), self.shown, max_chars=10**9, ordered=True)
        key_of = {id(g): k for g, k in zip(groups, keys)}
        for g in groups:
            g["map_id"] = f"R{round_no}-{g['map_id']}"
            g["예시"] = g["예시"][:1]     # 묶음마다 예시 하나(크기·비용). 드문 묶음부터 옴
        # '본 것'은 호출에 성공한 묶음만(2026-12-05 전체 점검 A4: 예전엔 부르기 전에 모두 적어, 호출이 실패한 묶음은 다시 안 봤음)
        self.reviewed_steps = len(recs)
        self.last_failed = False
        chunks = _split(groups, CHUNK) or ([[]] if charter_req else [])
        charters = []
        for i, chunk in enumerate(chunks, 1):
            last = i == len(chunks)
            req = charter_req if (last and charter_req) else "요청 안 함(charters는 빈 목록)"
            res, clog = claude_runner.call("규칙 밖 탐색관", PROMPT, self._input(chunk, f"{i}/{len(chunks)}", req), self.schema, max_turns=2)
            self.calls += clog["calls"]
            if not isinstance(res, dict):
                self.last_failed = True
                continue
            self.shown.update(key_of[id(g)] for g in chunk)
            self._check(res.get("suspicions"), chunk, recs)
            if last and charter_req:
                charters = [c for c in (res.get("charters") or []) if isinstance(c, dict) and isinstance(c.get("steps"), list)]
        return charters

    def finish(self, out_dir: Path, target: Path, run_id: str) -> tuple[list, dict]:
        """마지막: 아직 안 본 묶음 검토 → 같은 질문 합치기 → 재현 2번 → 기준 밖 의심 목록."""
        from hunter import issues, repro
        from hunter.loop import _charter_prefixes, _rel
        self.review(99, None)
        recs = self._records()
        prefixes = _charter_prefixes(list(recs.values()))
        seen, work = set(), []
        for it in self.kept:
            k = (it["question_key"], it.get("quote") or it.get("element"))
            if k in seen or it["question_key"] in {w["question_key"] for w in work}:
                continue
            seen.add(k)
            work.append(it)
        work, times = by_times(self.kept, work)
        suspects = []
        end = float(os.environ.get("DH_AI_STEP_END") or 0)
        for n, it in enumerate(work if MAX_REPRO is None else work[:MAX_REPRO], 1):
            if end and time.time() + REPRO_MARGIN_S > end:
                self.log(f"  일 끝 시각이 가까워 남은 의심 {len(work) - n + 1}개는 재현하지 않음")
                break
            sid = f"F-{run_id}-{n:03d}"
            steps = prefixes.get(it["evidence_id"]) or []
            script = out_dir / "candidates" / sid / "repro.py"
            ev = recs.get(it["evidence_id"]) or {}
            pre = screen_map.pre_facts((ev.get("before") or {}).get("internal")) if ev.get("before") else None
            sha_ = repro.write_screen_script(script, it, steps, target, pre)
            resr = repro.run_script(script, times=2)
            rep = {"runs": 2, "reproduced": sum(x is True for x in resr), "exec_errors": sum(x is None for x in resr),
                   "precondition_failed": sum(x == "pre" for x in resr), "script": _rel(script), "sha256": sha_}
            # 0번이어도 조건이 달라 확인 못 한 경우는 버리지 않고 사람에게(2026-12-08 사용자 결정 ①: 재부팅 2초 같은 시간 조건)
            status = ("기준 밖 의심(사람 판단)" if rep["reproduced"] == 2 else "경합 의심(사람 검토)" if rep["reproduced"] == 1
                      else "전제 안 맞음(사람 검토)" if rep["precondition_failed"] else "재현 안 됨(버림)")
            sym = f"잘못 나온 글 '{it.get('quote')}'" if it["symptom"] == "wrong_text" else f"안 바뀐 화면 요소 '{it.get('element')}'"
            s = {"id": sid, "kind": "outside", "source": "규칙 밖 탐색관", "verdict": "suspicious", "heuristic": "요구사항·화면 일관성(규칙 카드 없이)",
                 "refs": [it["map_id"]], "evidence_ids": [it["evidence_id"]], **{k: it.get(k) for k in
                 ("symptom", "quote", "element", "expectation", "reason", "question_key")}, "seq_a": steps, "repro": rep, "status": status,
                 "seen_times": times[id(it)]}
            md = [f"# {sid} 기준 밖 의심(규칙 밖 탐색관): {it['expectation']}", "",
                  f"- **상태**: {status} — 규칙 카드 위반이 아님. 결함인지와 규칙을 더할지는 사람이 정함",
                  f"- **증상**: {sym}", f"- **요구사항대로라면**: {it['expectation']}", f"- **AI 이유**: {it['reason']}",
                  f"- **근거 단계**: {it['evidence_id']} (화면 변화 묶음 {it['map_id']})", f"- **재현**: 새 창에서 2번 중 {rep['reproduced']}번" + (f" · 전제 안 맞음 {rep['precondition_failed']}번(마지막 동작 앞 조건이 원래와 달라 확인 못 함)" if rep["precondition_failed"] else ""),
                  f"- **재현 스크립트**: `{rep['script']}`", "", "## 절차", ""] + [f"{i}. {t}" for i, t in enumerate(issues.compress(steps), 1)]
            (script.parent / "suspect.md").write_text("\n".join(md) + "\n", encoding="utf-8")
            suspects.append(s)
            self.log(f"  {sid}: 규칙 밖 탐색관 의심 {it['expectation'][:40]} → 다시 해 보기 {rep['reproduced']}/2번 일어남")
        out = {"calls": len(self.calls), "actions": self.actions, "reviewed_steps": self.reviewed_steps, "map_groups": len(self.shown),
               "kept": len(self.kept), "dropped_by_citation": len(self.dropped), "tried": len(suspects),
               "skipped_over_cap": len(work) - len(suspects), "suspects": suspects}
        (out_dir / "free_hunt.json").write_text(json.dumps({**out, "kept_items": self.kept, "dropped_items": self.dropped}, ensure_ascii=False, indent=1) + "\n",
                                                encoding="utf-8")
        self.log(f"  규칙 밖 탐색관(AI): 화면 변화 묶음 {len(self.shown)}개(단계 {self.reviewed_steps}개 전부) 검토 · 누르기 {self.actions}번 · "
                 f"의심 {len(self.kept)}(근거가 틀려 버림 {len(self.dropped)}) → 재현해 봄 {out['tried']} · 2번 다 재현 "
                 f"{sum(s['repro']['reproduced'] == 2 for s in suspects)}")
        return self.calls[self.taken:], out
