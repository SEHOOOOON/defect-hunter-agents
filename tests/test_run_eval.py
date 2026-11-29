"""본 평가 실행기: 계획 모양(분석 계획 v1)과 여러 실행기가 일을 나눠 가져가는 방식. 브라우저·AI 없음."""
import json
from collections import Counter

from evaluation import run_eval


def test_계획은_AI_없이_판마다_3번_AI_함께_1번_고친_판만_2번():
    jobs = run_eval.main_plan()
    boards = {j["target"] for j in jobs}
    per = Counter((j["arm"], j["target"]) for j in jobs)
    for t in boards:
        assert per[("code_only", t)] == 3
        assert per[("ai_team", t)] == (2 if t == "clean" else 1)
    assert len({j["job"] for j in jobs}) == len(jobs)
    # 모든 판을 두 방식으로 한 번씩 돈 뒤에 AI 없이 2·3번째가 옴
    first_seed2 = next(n for n, j in enumerate(jobs) if j["arm"] == "code_only" and j["seed"] == 2)
    assert all(j["seed"] == 1 or j["target"] == "clean" for j in jobs[:first_seed2])


def test_실행기는_대기_일을_하나씩_가져가고_AI_상한을_지킴(tmp_path):
    plan = tmp_path / "p.json"
    jobs = [{"job": "A1", "arm": "ai_team", "status": "끝남", "summary": {"cost_usd": 5.0}},
            {"job": "A2", "arm": "ai_team", "status": "대기"},
            {"job": "K1", "arm": "code_only", "status": "대기"},
            {"job": "K2", "arm": "code_only", "status": "대기"}]
    plan.write_text(json.dumps({"ai_cap_usd": 7.0, "jobs": jobs}), encoding="utf-8")
    a = run_eval.claim(plan, None, "1")
    assert a["job"] == "K1"  # A2는 5 + 3(어림) > 7이라 건너뜀
    b = run_eval.claim(plan, None, "2")
    assert b["job"] == "K2"
    assert run_eval.claim(plan, None, "3") is None
    run_eval.finish(plan, "K1", status="끝남", run_id="R900")
    p = json.loads(plan.read_text(encoding="utf-8"))
    st = {j["job"]: j["status"] for j in p["jobs"]}
    assert st == {"A1": "끝남", "A2": "대기", "K1": "끝남", "K2": "도는 중(2)"}
    assert not plan.with_suffix(".lock").exists()
