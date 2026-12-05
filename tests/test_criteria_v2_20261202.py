"""v2 합격 판정(2026-12-02, D-107): ①을 v1 기능(TC 비교)·v2 기능(TC 비교 없음)으로 나누고, ④는 씨앗 1끼리 짝 비교. 가짜 결과로만 봄."""
from pathlib import Path

from tools import final_report


def _arm(found, ran, tries=1, seed_found=None, seed_ran=None):
    return {"defects": {k: {"found_by": "X"} for k in found}, "ran": set(ran), "tries": {v: tries for v in ran},
            "seed_found": seed_found or {}, "seed_ran": seed_ran or set(), "rows": [], "clean_fa": []}


def test_v2_합격_판정(monkeypatch):
    allk = {("M1", "a"): {"layer": "1층", "area": "v1"}, ("M1", "b"): {"layer": "1층", "area": "v1"},
            ("M1", "c"): {"layer": "1층", "area": "v2"}, ("M1", "d"): {"layer": "1층", "area": "v2"}, ("M1", "e"): {"layer": "2층", "area": "v2"}}
    arms = {"baseline_tc": _arm([("M1", "a")], ["M1"]),
            "code_only": _arm([("M1", "b"), ("M1", "c")], ["M1"], tries=3, seed_found={1: {("M1", "b")}}, seed_ran={("M1", 1)}),
            "ai_team": _arm([("M1", "b"), ("M1", "c"), ("M1", "d")], ["M1"], tries=1,
                            seed_found={1: {("M1", "b"), ("M1", "c"), ("M1", "d")}}, seed_ran={("M1", 1)})}
    monkeypatch.setattr(final_report.report, "build", lambda *a, **k: {"arms": arms, "defects_all": allk})
    monkeypatch.setattr(final_report.report, "HUMAN", Path("없는 파일"))
    monkeypatch.setattr(final_report, "TIME_FILE", Path("없는 파일"))
    c = final_report.criteria(Path("p"), [])
    assert c["찾기"]["값"] == "1/1"            # v1 기능 1층 중 TC가 놓친 것(b)만 분모, AI 호출이 찾음
    assert c["찾기 v2"]["값"] == "2/2"         # v2 기능 1층(c·d): v2는 AI 호출이 찾은 것으로 셈(D-109)
    assert c["AI 가치 짝"]["AI 호출"] == 3 and c["AI 가치 짝"]["AI 미호출"] == 1
    text = "\n".join(final_report.criteria_lines(c))
    assert "①-가" in text and "①-나" in text and "씨앗 1끼리 짝 비교" in text


def test_기준밖_정확도_따로(monkeypatch):
    """2026-12-05 점검 문제점 2: 기준 밖 의심은 ② 정확도에 안 들어가므로 따로 셈(참고 줄, 합격 판정은 그대로)."""
    allk = {("M1", "a"): {"layer": "1층", "area": "v2"}}
    ai = _arm([("M1", "a")], ["M1"], seed_found={1: {("M1", "a")}}, seed_ran={("M1", 1)})
    ai["rows"] = [{"run": "R1", "issue": "I-1", "status": "찾음", "kind": None},
                  {"run": "R1", "issue": "F-R1-001", "status": "찾음", "kind": "outside"},
                  {"run": "R1", "issue": "F-R1-002", "status": "심은 결함 아님: 추가 발견 또는 헛경보(사람 판단)", "kind": "outside"},
                  {"run": "R1", "issue": "X-R1-001", "status": "심은 결함 아님: 추가 발견 또는 헛경보(사람 판단)", "kind": "outside"}]
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 0, "outside": 3, "outside_repro2": 1, "ids": []}]
    code = _arm([], ["M1"], seed_ran={("M1", 1)})
    arms = {"code_only": code, "ai_team": ai}
    monkeypatch.setattr(final_report.report, "build", lambda *a, **k: {"arms": arms, "defects_all": allk})
    monkeypatch.setattr(final_report.report, "HUMAN", Path("없는 파일"))
    monkeypatch.setattr(final_report, "TIME_FILE", Path("없는 파일"))
    c = final_report.criteria(Path("p"), [])
    assert c["헛경보"]["정확도"] == 1.0                     # ② 정확도는 그대로(기준 밖 의심 빠짐)
    o = c["기준 밖 정확도"]
    assert (o["맞음"], o["전체"], o["결함 없는 판 의심"]) == (1, 3, 1)
    text = "\n".join(final_report.criteria_lines(c))
    assert "(참고) 기준 밖 의심 정확도 — 합격 판정에 안 씀 | - | 1/3(33%" in text


def test_결함없는판_규칙밖_의심은_2에_셈(monkeypatch):
    """2026-12-06 사용자 결정(D-124): 결함 없는 판에서 2번 중 2번 재현된 규칙 밖 의심도 ②의 잘못된 신고로 셈."""
    allk = {("M1", "a"): {"layer": "1층", "area": "v2"}}
    ai = _arm([("M1", "a")], ["M1"], seed_found={1: {("M1", "a")}}, seed_ran={("M1", 1)})
    ai["rows"] = [{"run": "R1", "issue": "I-1", "status": "찾음", "kind": None}]
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 0, "outside": 3, "outside_repro2": 1, "ids": []}]
    code = _arm([], ["M1"], seed_ran={("M1", 1)})
    code["clean_fa"] = [{"run": "RK", "false_alarms": 0, "outside": 0, "outside_repro2": 0, "ids": []}]
    arms = {"code_only": code, "ai_team": ai}
    monkeypatch.setattr(final_report.report, "build", lambda *a, **k: {"arms": arms, "defects_all": allk})
    monkeypatch.setattr(final_report.report, "HUMAN", Path("없는 파일"))
    monkeypatch.setattr(final_report, "TIME_FILE", Path("없는 파일"))
    c = final_report.criteria(Path("p"), [])
    assert c["헛경보"]["고친 판 잘못된 신고"] == 1 and c["헛경보"]["그중 규칙 밖 의심"] == 1
    assert c["헛경보"]["정확도"] == 1.0                     # 심은 판 정확도에는 안 들어감
    text = "\n".join(final_report.criteria_lines(c))
    assert "1건(그중 규칙 밖 의심 1건)" in text and "❌" in [x for x in text.splitlines() if x.startswith("| ②")][0]
    # 재현 안 된 의심(2/2 아님)만 있으면 ②는 그대로 0
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 0, "outside": 2, "outside_repro2": 0, "ids": []}]
    assert final_report.criteria(Path("p"), [])["헛경보"]["고친 판 잘못된 신고"] == 0
