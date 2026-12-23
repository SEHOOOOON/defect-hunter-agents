"""이미 있는 실행 기록을 '규칙 밖 탐색관'(AI)에게 그대로 보여 주고 의심만 받습니다. 새로 누르지 않으므로 차이는 오로지 'AI의 눈'입니다.

실행: python tools/ai_눈.py runs/K-clean-1 runs/EYE-K --docs 92c5353 --max-usd 5.5
  --docs    요구사항·사람의 답을 그 커밋의 글로 줌(뒤에 정한 답이 힌트가 되지 않게). 없으면 지금 글
  --max-usd 쓴 돈(API 환산 추정)이 넘으면 다음 부분을 부르지 않고 멈춤
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import claude_runner, free_hunt  # noqa: E402

opt = lambda k, d=None: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d  # noqa: E731
src, out, cap = (ROOT / sys.argv[1]).resolve(), (ROOT / sys.argv[2]).resolve(), float(opt("--max-usd", 1))
out.mkdir(parents=True)          # 이미 있으면 멈춤(덮어쓰지 않음)
if opt("--docs"):
    tmp = Path(tempfile.mkdtemp())

    def old(path: str) -> Path:
        p = tmp / path.replace("/", "_")
        p.write_bytes(subprocess.run(["git", "show", f"{opt('--docs')}:{path}"], cwd=ROOT, capture_output=True, check=True).stdout)
        return p
    free_hunt.SRS = old("docs/v2/02_PRODUCT_SRS_v2.md")
    free_hunt.ANSWERS = [(t, old(f)) for t, f in free_hunt.ANSWERS]
claude_runner.CALL_LOG = out / "calls.jsonl"
hunter = free_hunt.FreeHunter(type("기록", (), {"out_dir": src}), print)
spent = lambda: sum(c.get("total_cost_usd") or 0 for c in hunter.calls)  # noqa: E731
real = claude_runner.call


def call(*a, **k):
    if spent() >= cap:
        print("한도에 닿아 부르지 않음", flush=True)
        return None, {"calls": []}
    res = real(*a, **k)
    print(f"호출 {len(hunter.calls) + 1} · 환산 ${sum(c.get('total_cost_usd') or 0 for c in res[1]['calls']):.2f}", flush=True)
    return res


claude_runner.call = call
hunter.review(1, None)
(out / "의심.json").write_text(json.dumps({"기록": src.name, "문서": opt("--docs", "지금"), "본 묶음": len(hunter.shown), "환산 $": round(spent(), 3),
                                         "의심": hunter.kept, "근거가 틀려 버림": hunter.dropped}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
print(f"본 묶음 {len(hunter.shown)} · 의심 {len(hunter.kept)} · 버림 {len(hunter.dropped)} · 환산 ${spent():.2f}")
