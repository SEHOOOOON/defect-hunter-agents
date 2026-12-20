"""다시 판정 도구(tools/retest_sheet.py)의 계산과 가림 확인."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import retest_sheet as r  # noqa: E402


def test_kappa_and_norm():
    assert r.kappa([("진짜", "진짜")] * 5) is None          # 두 판정 모두 한 가지 답뿐이면 계산 안 됨
    assert abs(r.kappa([("진짜", "진짜"), ("아님", "아님"), ("진짜", "아님"), ("아님", "아님")]) - 0.5) < 1e-9
    assert [r.norm(v) for v in ("진짜 결함", "정상", "", "모르겠음", "진자 결함")] == ["진짜", "아님", "모름", "모름", "?"]


def test_facts_hides_ai_text():
    b = ("2. **[규칙 밖 의심] AI 제목** — 2건\n"
         "   - 한 일: (두 절차 비교) AI 가설 글 — [예약_직접] 장비 16번: 예약 = 직접 (기대: same, 비교: devices)\n"
         "   - 기대: REQ-SCH-001 AI 설명\n"
         "   - 실제: 다른 부분: 장비 6번 · 다시 해 보기: 새 창에서 2번 중 2번\n")
    did, real = r.facts(b)
    assert did == "(두 절차 비교) [예약_직접] 장비 16번: 예약 = 직접"
    assert real == "다른 부분: 장비 6번"


def test_facts_hides_ai_judgement_word():
    b = "3. **제목**\n   - 한 일: 단위 '°F'를 누른다\n   - 실제: 잘못 나온 글 '77°F -- 61'\n"
    assert r.facts(b)[1] == "화면에 나온 글 '77°F -- 61'"   # '잘못'은 AI 판단이라 가림
