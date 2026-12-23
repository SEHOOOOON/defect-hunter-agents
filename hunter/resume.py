"""끊긴 실행 이어 하기(2026-12-24 사용자 요청).

탐색의 판단은 '단계 기록 + 씨앗 + AI 답'으로만 정해짐. 그래서 저장된 둘(steps.jsonl, ai_answers.jsonl)을 처음부터 순서대로
되감으면 메모리에만 있던 것(의심 목록, 해 본 조합 등)이 그대로 살아나고, 기록이 떨어진 자리부터 진짜로 누르고 부름.
되감는 동안에는 화면을 누르지도 AI를 부르지도 않음.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

ANSWERS = "ai_answers.jsonl"


class ResumeError(RuntimeError):
    """되감은 것이 저장된 기록과 다름: 잘못 이어 붙이지 않게 멈춤(옛 기록은 .끊김 폴더에 그대로 있음)."""


def _lines(path: Path) -> list[dict]:
    gz = path.with_name(path.name + ".gz")
    if not path.exists() and not gz.exists():
        return []
    raw = path.read_bytes() if path.exists() else gzip.decompress(gz.read_bytes())
    out = []
    for ln in raw.split(b"\n"):
        if not ln.strip():
            continue
        try:
            out.append(json.loads(ln.decode("utf-8")))
        except ValueError:   # 쓰다가 끊긴 줄: 여기까지만 씀
            break
    return out


class Tape:
    """old가 없으면 AI 답을 남기기만 하고, 있으면 그 기록을 먼저 되감음."""

    def __init__(self, out: Path, old: Path | None = None):
        self.out, self.n, self.differs = out, 0, 0
        self.steps = _lines(old / "steps.jsonl") if old else []
        self.answers = _lines(old / ANSWERS) if old else []
        self.loose = bool(old) and not self.answers   # 이 기능이 생기기 전 기록이거나 첫 AI 답 전에 끊긴 것
        for i, a in enumerate(self.answers):
            if a["so"] is None:   # 실패한 호출(한도 등)부터는 다시 부름. 그 뒤 기록은 버림
                self.answers, self.steps = self.answers[:i], self.steps[:a["steps"]]
                break
        self.kept = {"steps": len(self.steps), "answers": len(self.answers)}
        self.at = 0   # 되감은 단계 수

    def left(self) -> int:
        return len(self.steps) - self.at

    def step(self, action: dict, step_id: str, prev: dict | None) -> dict | None:
        """다음 단계의 기록. 다 되감았으면 None."""
        self.n += 1
        if not self.left():
            return None
        rec = self.steps[self.at]
        if rec["id"] != step_id or rec["action"] != action:
            raise ResumeError(f"이어 할 수 없음: {step_id}에서 기록은 {rec['id']} {rec['action']}, 이번에는 {action}")
        self.at += 1
        return rec if "before" in rec else {**rec, "before": prev}

    def rest(self) -> list[dict]:
        """AI 답이 없는 기록에서 아직 안 되감은 단계를 탐색 계획으로 바꿈(AI가 냈던 계획을 그대로 씀)."""
        out, cur = [], object()
        for r in self.steps[self.at:] if self.loose else []:
            if r.get("charter_id") != cur or "before" in r:
                cur = r.get("charter_id")
                out.append({"charter_id": f"CH-OLD{len(out) + 1:04d}", "goal": "끊기기 전 탐색 계획", "steps": []})
            out[-1]["steps"].append(r["action"])
        return out

    def call(self, role: str, user_input: str, real) -> tuple[dict | None, dict]:
        """저장된 답이 있으면 그것을, 없으면 real()을 돌려주고 답을 바로 저장함."""
        sha = hashlib.sha256(user_input.encode("utf-8")).hexdigest()[:12]
        if self.answers:
            a = self.answers.pop(0)
            if a["role"] != role or a["steps"] != self.n:
                raise ResumeError(f"이어 할 수 없음: {self.n}동작 뒤 '{role}' 차례인데 기록은 {a['steps']}동작 뒤 '{a['role']}'")
            self.differs += a["input"] != sha   # 지시나 입력이 달라졌으면 원장에 수를 남김
            so, log = a["so"], a["log"]
        else:
            so, log = real()
        with open(self.out / ANSWERS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"role": role, "steps": self.n, "input": sha, "so": so, "log": log}, ensure_ascii=False) + "\n")
        return so, log


class Window:
    """조작기 대신 쓰는 창. 기록이 있으면 기록을 주고, 차터 가운데서 떨어지면 새 창에서 그 차터를 다시 눌러 따라잡은 뒤 이어 누름."""

    def __init__(self, tape: Tape, open_):
        self.tape, self.open, self.v, self.done, self.last = tape, open_, None, [], None
        if not tape.left():
            self.v = open_()

    @property
    def page(self):
        self.v = self.v or self.open()
        return self.v.page

    def run(self, action: dict, step_id: str) -> dict:
        rec = self.tape.step(action, step_id, self.last)
        if rec is None:
            self.v = self.v or self.open()
            for a in self.done:
                self.v.run(a)
            self.done = []
            rec = self.v.run(action, step_id=step_id)
        else:
            self.done.append(action)
        self.last = rec["state"]
        return rec

    def close(self) -> None:
        if self.v is not None:
            self.v.close()
