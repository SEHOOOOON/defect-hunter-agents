"""엔진 자체 시험 9: 5단계 틀(연속 실행 계획, 결과표의 판 찾기). 봉인 폴더의 내용은 읽지 않습니다."""
from pathlib import Path

import pytest

from evaluation import report, run_eval

ROOT = Path(__file__).resolve().parents[1]


def test_본평가_계획은_분석_계획_v1대로():
    # 분석 계획 v1(2026-11-29): AI 없이 판마다 씨앗 1·2·3, AI 함께 판마다 씨앗 1, 고친 판 v2만 AI 함께 씨앗 2도
    # (옛 계획, v2로 대체됨) 봉인 폴더의 결함 하나씩 판이 있어야 함 → 봉인 폴더가 없는 공개 저장소·클라우드에서는 건너뜀
    if not any(run_eval.SEALED_TARGETS.glob("EV-*")):
        pytest.skip("봉인 폴더 없음(공개 저장소·클라우드)")
    jobs = run_eval.main_plan()
    boards = {j["target"] for j in jobs}
    n_c = len({j["target"] for j in jobs if j["group"] == "C"})
    assert {j["arm"] for j in jobs} == {"code_only", "ai_team"}
    assert len(jobs) == len(boards) * 3 + len(boards) + 1
    assert n_c >= 13 and [j["group"] for j in jobs if j["arm"] == "ai_team"].count("A") == 2
    # 같은 판은 두 비교군의 씨앗 1이 같음(공통 앞부분이 같음, D-35)
    a = {j["target"]: j["seed"] for j in jobs if j["arm"] == "ai_team" and j["group"] == "C"}
    assert all(any(j["target"] == t and j["seed"] == s and j["arm"] == "code_only" for j in jobs) for t, s in a.items())
    assert all("targets/EV-" in j["target"] for j in jobs if j["group"] == "C")  # 정답이 없는 폴더의 판만 탐색


def test_결과표는_봉인_대상판을_정답_폴더로_바꿔_찾음():
    f = report.variant_folder("p3-sealed/targets/EV-01/virtual-controller.html")
    assert f is None or f.name == "EV-01" and f.parent.name == "p3-sealed"
    assert report.variant_folder("evaluation/dev_bank/DV-05/virtual-controller.html").name == "DV-05"
    assert report.variant_folder("clean") is None


def test_합친_사본은_반씩_되돌려_원인_결함을_찾음(tmp_path, monkeypatch):
    """D-61: 결함이 많은 사본은 반씩 되돌려 좁힌 뒤 '그 하나만 되돌린 사본'으로 확인. 브라우저 대신 흉내."""
    from evaluation import match
    ids = [f"D{i:02d}" for i in range(12)]
    spec = {"defects": [{"defect_id": i, "patches": []} for i in ids]}
    minus = {i: tmp_path / f"{i}.html" for i in ids}
    calls = []

    def fake_passes(script, target):  # 원인 D07이 빠진 사본이면 통과
        calls.append(target)
        txt = Path(target).name
        if txt in {f"{i}.html" for i in ids}:
            return txt == "D07.html"
        return "D07" not in fake_passes.keep[target]
    fake_passes.keep = {}
    real_apply = match.apply_patches

    def fake_apply(clean, keep):
        return "|".join(d["defect_id"] for d in keep)
    monkeypatch.setattr(match, "apply_patches", fake_apply)
    monkeypatch.setattr(match, "CLEAN", type("C", (), {"read_text": staticmethod(lambda encoding=None: "")})())
    orig_write = Path.write_text

    def spy_write(self, data, encoding=None):
        fake_passes.keep[self] = data
        return orig_write(self, data, encoding=encoding)
    monkeypatch.setattr(Path, "write_text", spy_write)
    monkeypatch.setattr(match, "passes", fake_passes)
    assert match.causes(Path("s.py"), minus, tmp_path, spec) == ["D07"]
    assert len(calls) <= 6  # 12개를 하나씩 돌리면 12번, 반씩이면 약 5번
    # 원인이 없는(어느 것을 빼도 그대로인) 증상은 빈 목록
    fake_passes.keep.clear()
    monkeypatch.setattr(match, "passes", lambda s, t: False)
    assert match.causes(Path("s.py"), minus, tmp_path, spec) == []
    assert real_apply


def _fake_board(monkeypatch, tmp_path, ids, symptom):
    """브라우저 대신 흉내: 판 파일 내용 = 남은 결함 이름을 |로 이은 것. symptom(남은 결함 집합) → 증상 있음(True)/없음/None(실행 오류)."""
    from evaluation import match
    written = {}
    monkeypatch.setattr(match, "apply_patches", lambda clean, keep: "|".join(d["defect_id"] for d in keep))
    monkeypatch.setattr(match, "CLEAN", type("C", (), {"read_text": staticmethod(lambda encoding=None: "")})())
    orig_write = Path.write_text

    def spy_write(self, data, encoding=None):
        written[str(self)] = data
        return orig_write(self, data, encoding=encoding)
    monkeypatch.setattr(Path, "write_text", spy_write)
    minus = {}
    for i in ids:
        p = tmp_path / f"{i}.html"
        spy_write(p, "|".join(x for x in ids if x != i))
        minus[i] = p

    def fake_passes(script, target):
        s = symptom(set(filter(None, written[str(target)].split("|"))))
        return None if s is None else (not s)
    monkeypatch.setattr(match, "passes", fake_passes)
    return minus


def test_반씩_되돌리기는_두_결함이_함께_만든_증상을_원인_하나로_세지_않음(tmp_path, monkeypatch):
    """2026-11-29(검수 6번): D03·D07이 둘 다 있어야 나는 증상. 반씩 방식은 D03만 짚지만, D03 하나만 넣은 판에서 증상이 안 나므로 '여러 결함 조합'."""
    from evaluation import match
    ids = [f"D{i:02d}" for i in range(12)]
    spec = {"defects": [{"defect_id": i, "patches": []} for i in ids]}
    minus = _fake_board(monkeypatch, tmp_path, ids, lambda keep: {"D03", "D07"} <= keep)
    why = {}
    assert match.causes(Path("s.py"), minus, tmp_path, spec, why) == []
    assert why["how"] == "여러 결함 조합" and why["pointed"] in ("D03", "D07")
    # 결함 하나로 나는 증상은 그대로 원인 하나
    minus = _fake_board(monkeypatch, tmp_path, ids, lambda keep: "D07" in keep)
    why = {}
    assert match.causes(Path("s.py"), minus, tmp_path, spec, why) == ["D07"]
    assert why["how"].startswith("반씩")


def test_반씩_되돌린_판에서_실행_오류면_하나씩으로_셈(tmp_path, monkeypatch):
    """2026-11-29(검수 5번): 실행 오류(None)를 '증상 그대로'로 보면 엉뚱한 반으로 감 → 그 신고만 하나씩 방식으로."""
    from evaluation import match
    ids = [f"D{i:02d}" for i in range(12)]
    spec = {"defects": [{"defect_id": i, "patches": []} for i in ids]}
    # 결함이 10개 이상 남은 판(반씩 되돌린 판)에서는 실행 오류, 하나만 뺀 판(11개)에서는 정상
    minus = _fake_board(monkeypatch, tmp_path, ids, lambda keep: None if len(keep) < 11 else "D02" in keep)
    why = {}
    assert match.causes(Path("s.py"), minus, tmp_path, spec, why) == ["D02"]
    assert why["how"].startswith("하나씩으로 셈")
