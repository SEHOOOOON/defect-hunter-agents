"""AI 판단 성적표(evaluation/judge_score.py)의 셈: 다수결로 재현율·특이도·정밀도·같은 답."""
from evaluation.judge_score import tally


def test_tally_majority():
    labels = [{"정답": "진짜"}, {"정답": "진짜"}, {"정답": "아님"}, {"정답": "아님"}]
    runs = [{"flags": {0: True, 1: False, 2: True, 3: False}},
            {"flags": {0: True, 1: True, 2: False, 3: False}},
            {"flags": {0: True, 1: False, 2: False, 3: False}}]
    t = tally(labels, runs)
    assert (t["잡은 진짜"], t["헛짚은 아님"]) == (1, 0)          # 1번 항목은 3번 중 1번만 잡아 다수결로 놓침
    assert (t["재현율"], t["특이도"], t["정밀도(참고)"]) == (0.5, 1.0, 1.0)
    assert t["같은 답(모든 번)"] == 0.5 and t["번마다 잡은 진짜"] == [1, 2, 1]
    assert t["한 번이라도 잡힌 문제"] == 3 and t["그 안에서 같은 답"] == round(1 / 3, 3)   # 0번만 세 번 모두 잡힘


def test_tally_visible_split():
    labels = [{"정답": "진짜", "예시로_보임": True}, {"정답": "진짜", "예시로_보임": False}, {"정답": "아님"}]
    runs = [{"flags": {0: True, 1: False, 2: False}}] * 3
    t = tally(labels, runs)
    assert (t["예시로 보이는 진짜"], t["그중 잡은 진짜"], t["재현율(예시로 보이는 진짜)"]) == (1, 1, 1.0)
    assert "예시로 보이는 진짜" not in tally([{"정답": "진짜"}], [{"flags": {0: True}}])   # 표시가 없으면 칸도 없음
