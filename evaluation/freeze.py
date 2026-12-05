"""고정(PLAN 8-5): 판·규칙 카드·지침·스키마·엔진 코드의 해시를 기록하고, 나중에 바뀌지 않았는지 확인합니다.

실행:
  python -m evaluation.freeze write docs/고정/엔진_20261128.json --part engine   → 탐색팀 쪽 해시(3단계 끝)
  python -m evaluation.freeze write docs/고정/평가틀_YYYYMMDD.json --part harness → 평가 틀 해시(4단계 끝)
  python -m evaluation.freeze check docs/고정/엔진_20261128.json                  → 본 평가 시작 때 확인(다르면 멈춤 조건, PLAN 6-6)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import claude_runner  # noqa: E402

# 탐색팀이 쓰는 것(3단계 끝에 고정, 본 평가 동안 바꾸지 않음)
ENGINE = [
    "target/original/virtual-controller.html", "target/stripped/virtual-controller.html", "target/clean/virtual-controller.html", "target/clean_v2/virtual-controller.html",
    "rules/rule_cards.yaml", "rules/답변.yaml", "rules/보류_목록.yaml",
    "rules/상식_규칙.yaml", "rules/알려진_결함.yaml", "rules/시험축.yaml", "issues/I-*/meta.json",  # 탐색 결과를 바꾸는 파일(2026-11-28 빠진 것 더함)
    "agents/*.md", "docs/계약/schemas/*.json", "docs/계약/01_동작목록.md", "docs/계약/조작요소_기준.json",
    "hunter/*.py",
    # v2(2026-12-03, 전체 검수 A2): v2 판·v2 규칙 카드·v2 답변·v2 동작 목록
    "target/v2_base/virtual-controller.html", "rules/v2/rule_cards.yaml", "rules/v2/답변.yaml", "docs/계약/01_동작목록_v2.md",
    # 2026-12-05: 규칙 밖 탐색관(D-117)이 탐색 중에 읽는 AI 입력이라 탐색 쪽에도 넣음(전에는 평가 틀 쪽에만 있었음)
    "docs/v2/02_PRODUCT_SRS_v2.md",
]
# 평가 틀(4단계에서 출제·매칭 규칙을 확정하며 바뀔 수 있음 → 4단계 끝에 따로 고정)
# 2026-11-29(검수): 분석 계획도 지문에 넣음(결과 전에 고정한 셈 규칙이 본 평가 중 바뀌지 않았음을 보이려고)
HARNESS = ["evaluation/*.py", "evaluation/prompts/*", "docs/고정/분석계획_v2.md", "baseline_tests/tests/*.py",
           # v2(2026-12-03): 합격 기준 확정본과 합격 판정 코드(도구 폴더지만 결과를 정하므로 잠금 안에), v2 요구사항(출제 입력)
           "docs/고정/v2_합격기준.md", "tools/final_report.py", "docs/v2/02_PRODUCT_SRS_v2.md", "docs/고정/분석계획_v2판*.md"]
PATTERNS = ENGINE + HARNESS


TEXT = {".py", ".md", ".yaml", ".yml", ".json"}


def digest(p: Path) -> str:
    """텍스트 파일은 줄바꿈을 LF로 맞춘 뒤 해시합니다(git 체크아웃 설정에 따라 CRLF가 되어도 같은 값).
    판(HTML)은 .gitattributes(-text)로 바이트 그대로 두므로 그대로 해시합니다."""
    data = p.read_bytes()
    if p.suffix in TEXT:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest().upper()


def hashes(patterns: list[str] = PATTERNS) -> dict[str, str]:
    out = {}
    for pat in patterns:
        for p in sorted(ROOT.glob(pat)):
            out[str(p.relative_to(ROOT)).replace("\\", "/")] = digest(p)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["write", "check"])
    ap.add_argument("path")
    ap.add_argument("--part", choices=["engine", "harness", "all"], default="all")
    a = ap.parse_args(argv)
    path = ROOT / a.path
    pats = {"engine": ENGINE, "harness": HARNESS, "all": PATTERNS}[a.part]
    if a.cmd == "write":
        data = {"when": datetime.now().isoformat(timespec="seconds"), "part": a.part, "model": claude_runner.DEFAULT_MODEL,
                "claude_code": claude_runner.cli_version(), "files": hashes(pats),
                "note": "보류 목록(rules/보류_목록.yaml)은 사용자 판단에 따라 바뀔 수 있음. 바뀌면 새 고정 기록을 만들고 이유를 DECISIONS에 적음"}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"고정 기록: 파일 {len(data['files'])}개, 모델 {data['model']}, Claude Code {data['claude_code']}")
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    now = hashes({"engine": ENGINE, "harness": HARNESS, "all": PATTERNS}[data.get("part", "all")])
    changed = [f for f in data["files"] if now.get(f) != data["files"][f]]
    added = [f for f in now if f not in data["files"]]
    ver = claude_runner.cli_version()
    ok = not changed and not added and ver == data["claude_code"]
    print(f"고정 확인: {'같음' if ok else '다름'} · 바뀐 파일 {changed} · 새 파일 {added} · Claude Code {ver}"
          f"{'' if ver == data['claude_code'] else ' (고정값 ' + data['claude_code'] + ')'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
