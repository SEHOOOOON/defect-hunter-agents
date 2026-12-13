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


def test_결함없는판_규칙밖_의심은_사람이_가린_것만_2에_셈(monkeypatch, tmp_path):
    """2026-12-06 D-124 → 2026-12-12 사용자 결정(D-138, '사람이 가린 것만'): 결함 없는 판에서 2번 다 재현된 규칙 밖 의심은
    사람이 '잘못된 신고'로 판정한 것만 ②에 셈. 판정 전이면 '판정 대기'(② 보류), '진짜 결함'이면 추가 발견, 같은 단계를 짚은 의심은 한 번."""
    import yaml
    allk = {("M1", "a"): {"layer": "1층", "area": "v2"}}
    ai = _arm([("M1", "a")], ["M1"], seed_found={1: {("M1", "a")}}, seed_ran={("M1", 1)})
    ai["rows"] = [{"run": "R1", "issue": "I-1", "status": "찾음", "kind": None}]
    sus = [{"id": "F-RC-001", "ev": ["E-5"]}, {"id": "X-RC-001", "ev": ["E-5", "E-9"]}, {"id": "F-RC-002", "ev": ["E-7"]}]
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 0, "outside": 4, "outside_repro2": 3, "ids": [], "outside2": sus}]
    code = _arm([], ["M1"], seed_ran={("M1", 1)})
    code["clean_fa"] = [{"run": "RK", "false_alarms": 0, "outside": 0, "outside_repro2": 0, "ids": [], "outside2": []}]
    arms = {"code_only": code, "ai_team": ai}
    monkeypatch.setattr(final_report.report, "build", lambda *a, **k: {"arms": arms, "defects_all": allk})
    monkeypatch.setattr(final_report, "TIME_FILE", Path("없는 파일"))
    hp = tmp_path / "사람_판정.yaml"
    monkeypatch.setattr(final_report.report, "HUMAN", hp)
    row2 = lambda c: [x for x in final_report.criteria_lines(c) if x.startswith("| ②")][0]  # noqa: E731
    # 사람 판정 전: 셈 0, 대기 3 → ② 판정 보류
    c = final_report.criteria(Path("p"), [])
    assert (c["헛경보"]["고친 판 잘못된 신고"], c["헛경보"]["규칙 밖 의심 판정 대기"]) == (0, 3)
    assert "3건 사람 판정 대기" in row2(c) and "판정 전" in row2(c)
    # 같은 단계(E-5)를 짚은 두 의심을 사람이 '잘못된 신고'로, 나머지는 '진짜 결함'으로 → 잘못된 신고 1건, 추가 발견 1건 → ② ❌
    hp.write_text(yaml.safe_dump({"RC": {"F-RC-001": {"판정": "잘못된 신고"}, "X-RC-001": {"판정": "잘못된 신고"},
                                         "F-RC-002": {"판정": "진짜 결함"}}}, allow_unicode=True), encoding="utf-8")
    c = final_report.criteria(Path("p"), [])
    h = c["헛경보"]
    assert (h["고친 판 잘못된 신고"], h["그중 규칙 밖 의심"], h["규칙 밖 의심 판정 대기"], h["결함 없는 판 진짜 문제"]) == (1, 1, 0, 1)
    assert h["정확도"] == 1.0                     # 심은 판 정확도에는 안 들어감
    assert "1건(그중 규칙 밖 의심 1건)" in row2(c) and "❌" in row2(c)
    # 모두 진짜 문제로 보면 ②의 잘못된 신고는 0
    hp.write_text(yaml.safe_dump({"RC": {k["id"]: {"판정": "진짜 결함"} for k in sus}}, allow_unicode=True), encoding="utf-8")
    assert final_report.criteria(Path("p"), [])["헛경보"]["고친 판 잘못된 신고"] == 0
    # 옛 결과(의심 ID 없음)는 재현 수만큼 판정 대기
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 0, "outside": 2, "outside_repro2": 2, "ids": []}]
    assert final_report.criteria(Path("p"), [])["헛경보"]["규칙 밖 의심 판정 대기"] == 2


def test_결함없는판_규칙카드_신고도_사람이_진짜로_보면_2에서_뺌(monkeypatch, tmp_path):
    """2026-12-12 사용자 결정(D-140, U-42 '둘 다 진짜면 ②에서 뺌'): 결함 없는 판의 규칙 카드 신고도 사람이 '잘못된 신고'로 본 것만 ②에 셈.
    '진짜 결함'이면 빼고 추가 발견으로(결함 없는 판이 완전히 깨끗하지 않았다고 적음), 판정 전이면 대기(② 보류)."""
    import yaml
    allk = {("M1", "a"): {"layer": "1층", "area": "v2"}}
    ai = _arm([("M1", "a")], ["M1"], seed_found={1: {("M1", "a")}}, seed_ran={("M1", 1)})
    ai["rows"] = [{"run": "R1", "issue": "I-1", "status": "찾음", "kind": None}]
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 2, "outside": 0, "outside_repro2": 0, "ids": ["C-1", "C-2"], "outside2": []}]
    code = _arm([], ["M1"], seed_ran={("M1", 1)})
    code["clean_fa"] = [{"run": "RK", "false_alarms": 1, "outside": 0, "outside_repro2": 0, "ids": ["C-9"], "outside2": []}]
    arms = {"code_only": code, "ai_team": ai}
    monkeypatch.setattr(final_report.report, "build", lambda *a, **k: {"arms": arms, "defects_all": allk})
    monkeypatch.setattr(final_report, "TIME_FILE", Path("없는 파일"))
    hp = tmp_path / "사람_판정.yaml"
    monkeypatch.setattr(final_report.report, "HUMAN", hp)
    row2 = lambda c: [x for x in final_report.criteria_lines(c) if x.startswith("| ②")][0]  # noqa: E731
    c = final_report.criteria(Path("p"), [])               # 판정 전: 신고 3건 대기 → 판정 전
    assert (c["헛경보"]["고친 판 잘못된 신고"], c["헛경보"]["신고 판정 대기"]) == (0, 3) and "판정 전" in row2(c)
    hp.write_text(yaml.safe_dump({"RC": {"C-1": {"판정": "진짜 결함"}, "C-2": {"판정": "진짜 결함"}},
                                  "RK": {"C-9": {"판정": "진짜 결함"}}}, allow_unicode=True), encoding="utf-8")
    c = final_report.criteria(Path("p"), [])               # 모두 진짜 버그 → ②에서 빠짐, 따로 적음
    h = c["헛경보"]
    assert (h["고친 판 잘못된 신고"], h["신고 판정 대기"], h["결함 없는 판 진짜 신고"]) == (0, 0, 3)
    assert "완전히 깨끗하지 않았음" in row2(c) and "❌" not in row2(c)
    hp.write_text(yaml.safe_dump({"RC": {"C-1": {"판정": "잘못된 신고"}, "C-2": {"판정": "진짜 결함"}},
                                  "RK": {"C-9": {"판정": "진짜 결함"}}}, allow_unicode=True), encoding="utf-8")
    assert final_report.criteria(Path("p"), [])["헛경보"]["고친 판 잘못된 신고"] == 1
    # 신고 ID가 없는 옛 결과는 대기
    ai["clean_fa"] = [{"run": "RC", "false_alarms": 2, "outside": 0, "outside_repro2": 0, "ids": []}]
    assert final_report.criteria(Path("p"), [])["헛경보"]["신고 판정 대기"] == 2 + 0


def test_3_확인_시간은_질문_기준으로_합격_항목당도_같이(monkeypatch, tmp_path):
    """2026-12-12 사용자 결정(D-140, U-41): 사람이 실제로 판정한 단위(질문)로 나눠 합격을 보고, 항목당 값도 같이 적음."""
    import yaml
    allk = {("M1", "a"): {"layer": "1층", "area": "v2"}}
    ai = _arm([("M1", "a")], ["M1"], seed_found={1: {("M1", "a")}}, seed_ran={("M1", 1)})
    code = _arm([], ["M1"], seed_ran={("M1", 1)})
    monkeypatch.setattr(final_report.report, "build", lambda *a, **k: {"arms": {"code_only": code, "ai_team": ai}, "defects_all": allk})
    hp, tf = tmp_path / "사람_판정.yaml", tmp_path / "시간.yaml"
    monkeypatch.setattr(final_report.report, "HUMAN", hp)
    monkeypatch.setattr(final_report, "TIME_FILE", tf)
    # 질문 2개(항목 8개)를 10분에 봄 → 질문당 5분(❌), 항목당 1.25분
    hp.write_text(yaml.safe_dump({"R1": {f"I-{i}": {"판정": "잘못된 신고", "질문": 1 + (i % 2)} for i in range(8)}},
                                 allow_unicode=True), encoding="utf-8")
    tf.write_text("시작: 10:00\n끝: 10:10\n", encoding="utf-8")   # 따옴표 없이 적어도 됨(YAML은 600·610으로 읽음, 2026-12-13)
    c = final_report.criteria(Path("p"), [])
    p = c["사람 부담"]
    assert (p["한 건 평균(분)"], p["질문 수"], p["항목당(분)"], p["이슈 수"]) == (5.0, 2, 1.25, 8)
    row3 = [x for x in final_report.criteria_lines(c) if x.startswith("| ③")][0]
    assert "질문당 5.0분(질문 2개)" in row3 and "항목당 1.25분(8건)" in row3 and "❌" in row3
    tf.write_text("시작: 10:00:00\n끝: '10:10:30'\n", encoding="utf-8")   # 초까지 적어도(따옴표 없으면 YAML이 초 단위 정수로 읽음) 같은 값, D-145
    assert final_report.criteria(Path("p"), [])["사람 부담"]["한 건 평균(분)"] == 5.0

