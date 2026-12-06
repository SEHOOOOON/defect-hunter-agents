"""클라우드 잇기(evaluation/cloud.py, D-63)의 자체 시험. 브라우저·네트워크 없이 흉내 기록으로 봅니다."""
import json

from evaluation import cloud


def _jobs():
    return [{"job": "K-MN-01-1", "group": "MN-01", "arm": "code_only", "target": "boards/MN-01/virtual-controller.html", "budget": 7000,
             "seed": 1, "run_id": None, "status": "대기"},
            {"job": "A-MN-01-1", "group": "MN-01", "arm": "ai_team", "target": "boards/MN-01/virtual-controller.html", "budget": 7000,
             "seed": 1, "run_id": None, "status": "대기"},
            {"job": "K-clean-1", "group": "clean", "arm": "code_only", "target": "clean", "budget": 7000, "seed": 1, "run_id": None,
             "status": "대기"}]


def _ledger(d, **counts):
    d.mkdir(parents=True, exist_ok=True)
    (d / "ledger.json").write_text(json.dumps({"counts": {"actions": 7000, "confirmed": 1, **counts}, "calls": []}), encoding="utf-8")


def test_실행_목록은_GitHub_출력_형식(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cloud, "jobs_for", lambda kind: _jobs())
    monkeypatch.setattr(cloud, "PLAN", tmp_path / "클라우드.json")
    cloud.cmd_matrix("merged")
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.strip().splitlines())
    assert json.loads(out["matrix"])["include"][0]["job"] == "K-MN-01-1"
    assert [x["job"] for x in json.loads(out["ai_matrix"])["include"]] == ["A-MN-01-1"]
    assert '{"include":[]}' == cloud._compact({"include": []})  # 설정 파일의 'AI 일 없음' 비교 글자와 같아야 함


def test_모으기는_끝남_실패를_적고_판_경로를_봉인_경로로(monkeypatch, tmp_path):
    root = tmp_path / "repo"
    (root / "evaluation" / "plans").mkdir(parents=True)
    monkeypatch.setattr(cloud, "ROOT", root)
    monkeypatch.setattr(cloud, "PLAN", root / "evaluation" / "plans" / "클라우드.json")
    monkeypatch.setattr(cloud, "jobs_for", lambda kind: _jobs())
    dl = tmp_path / "dl"
    _ledger(dl / "run-K-MN-01-1")
    (dl / "run-K-MN-01-1" / "exit_code").write_text("0")
    _ledger(dl / "run-A-MN-01-1", ai_failed={"탐색 설계관": 1})  # 탐색 AI 호출 실패 → 실패
    (dl / "run-A-MN-01-1" / "exit_code").write_text("0")
    (dl / "run-K-clean-1").mkdir()
    (dl / "run-K-clean-1" / "exit_code").write_text("124")  # 시간 상한, 결과 기록 파일 없음
    cloud.cmd_collect(str(dl), "merged")
    plan = json.loads((root / "evaluation" / "plans" / "클라우드.json").read_text(encoding="utf-8"))
    st = {j["job"]: (j["status"], j.get("fail_reason")) for j in plan["jobs"]}
    assert st["K-MN-01-1"] == ("끝남", None)
    assert st["A-MN-01-1"][0] == "실패" and "탐색 설계관" in st["A-MN-01-1"][1]
    assert st["K-clean-1"] == ("실패", "시간 상한 넘음(결과 기록 파일 없음)")
    assert plan["jobs"][0]["target"] == "p3-sealed/targets/MN-01/virtual-controller.html"
    assert (root / "runs" / "K-MN-01-1" / "ledger.json").exists()


def test_일_하나_판단(tmp_path):
    d = tmp_path / "K-x"
    _ledger(d, explore_stopped="판을 3번 연달아 열지 못함")
    (d / "exit_code").write_text("0")
    assert cloud.cmd_check(str(d)) == 1
    _ledger(d)
    assert cloud.cmd_check(str(d)) == 0


def test_원장_형식은_클라우드_실행_번호를_받음():
    """2026-11-29 클라우드 빠른 확인이 찾음: 원장 형식의 실행 번호 조건이 'R + 숫자 3자리'뿐이라 'K-clean-1'에서 저장이 멈췄음."""
    import re
    from pathlib import Path
    schema = json.loads((Path(cloud.ROOT) / "docs/계약/schemas/ledger.schema.json").read_text(encoding="utf-8"))
    pat = schema["properties"]["run_id"]["pattern"]
    for rid in ("R047", "K-clean-1", "A-MN-01-3", "K-MH-01-2"):
        assert re.fullmatch(pat, rid)


def test_모으기는_계획_폴더가_없어도_됨(monkeypatch, tmp_path):
    """공개 저장소에는 evaluation/plans 폴더가 없음 → 모으기가 만들어야 함."""
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(cloud, "ROOT", root)
    monkeypatch.setattr(cloud, "PLAN", root / "evaluation" / "plans" / "클라우드.json")
    monkeypatch.setattr(cloud, "jobs_for", lambda kind: _jobs()[2:])
    (tmp_path / "dl").mkdir()
    cloud.cmd_collect(str(tmp_path / "dl"), "quick")
    assert (root / "evaluation" / "plans" / "클라우드.json").exists()


def test_미리_본_평가는_본_평가와_같은_길을_작게(monkeypatch):
    """미리 본 평가(smoke): 사본마다·v2에 'AI 미호출' 씨앗 1, 'AI 호출'은 3번 돌리는 두 사본(첫째 보통·어려움)에만, 예산은 작게."""
    from evaluation import run_eval
    copies = [{"name": "MN-01", "kind": "보통"}, {"name": "MN-02", "kind": "보통"}, {"name": "MH-01", "kind": "어려움"}]
    real = run_eval.merged_plan
    monkeypatch.setattr(run_eval, "merged_plan", lambda targets="boards", budget=7000: real(copies, targets, budget))
    jobs = cloud.jobs_for("smoke")
    assert sorted(j["job"] for j in jobs if j["arm"] == "ai_team") == ["A-MH-01-1", "A-MN-01-1"]
    assert sorted(j["job"] for j in jobs if j["arm"] == "code_only") == ["K-MH-01-1", "K-MN-01-1", "K-MN-02-1", "K-clean-1"]
    assert all(j["seed"] == 1 for j in jobs) and {j["budget"] for j in jobs if j["arm"] == "ai_team"} == {7000}
