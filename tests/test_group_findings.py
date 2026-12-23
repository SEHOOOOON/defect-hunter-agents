"""tools/group_findings.py — 묶기만 하고 하나도 버리지 않아야 함."""
import json

from tools import group_findings as g


def test_groups_same_card_and_keeps_every_item(tmp_path):
    found = [{"id": "C-1", "rule_id": "R-A"}, {"id": "C-2", "rule_id": "R-B"}, {"id": "C-3", "rule_id": "R-A"}]
    sus = [{"id": "F-1", "question_key": "이게 맞나?"}, {"id": "F-2", "question_key": "이게 맞나?"}]
    (tmp_path / "ledger.json").write_text(json.dumps({"found": found, "outside": {"suspects": sus}}), encoding="utf-8")
    groups = g.group(g.items_of(tmp_path))
    assert [[x["id"] for x in v] for v in groups] == [["C-1", "C-3"], ["C-2"], ["F-1"], ["F-2"]]   # AI 의심은 묶지 않음
    text = g.render(tmp_path)
    assert all(f"`{i}`" in text for i in ("C-1", "C-2", "C-3", "F-1", "F-2")) and "신고 5건을 4묶음" in text


def test_empty_run(tmp_path):
    (tmp_path / "ledger.json").write_text("{}", encoding="utf-8")
    assert "신고 0건을 0묶음" in g.render(tmp_path)
