"""엔진 자체 시험 6: 의미 후보 묶기와 인용 검사기(브라우저·AI 없이)."""
from hunter import semantic


def obs(step, toast, targets, changed, locked=(), role="ADMIN"):
    return {"type": "apply_notice", "step": step, "targets": list(targets), "changed": list(changed),
            "unchanged": [t for t in targets if t not in changed], "role": role, "gateway_online": True,
            "locked": list(locked), "error": [], "toasts": [toast]}


def test_같은_문구_틀과_상황끼리_묶음():
    o = [obs("E-1", "3대 실내기 … 적용되었습니다.", [1, 2, 3], [1, 2, 3]),
         obs("E-2", "5대 실내기 … 적용되었습니다.", [1, 2, 3], [1, 2, 3]),   # 숫자만 다르고 상황이 같음 → 같은 묶음
         obs("E-3", "3대 실내기 … 적용되었습니다.", [1, 2, 3], [1, 3], locked=[2])]  # 잠긴 장비 1대 → 다른 묶음
    g = semantic.group_apply(o)
    assert len(g) == 2 and sorted(x["count"] for x in g) == [1, 2]


def test_인용_검사기():
    cands = [{"candidate_id": "S-1", "rules": ["R-NOTIFY-001-2", "R-BATCH-001-2"], "evidence_ids": ["E-1", "E-2"]},
             {"candidate_id": "S-2", "rules": ["R-GEN-002"], "evidence_ids": ["E-9"]}]
    js = [{"candidate_id": "S-1", "verdict": "defect", "rule_ids": ["R-BATCH-001-2"], "evidence_ids": ["E-2"], "reason": "r"},
          {"candidate_id": "S-2", "verdict": "intended", "rule_ids": ["R-NOTIFY-001-2"], "evidence_ids": ["E-9"], "reason": "r"},
          {"candidate_id": "S-3", "verdict": "defect", "rule_ids": ["R-GEN-002"], "evidence_ids": ["E-9"], "reason": "r"}]
    ok, bad = semantic.check_citations(js, cands)
    assert [j["candidate_id"] for j in ok] == ["S-1"]
    assert {b["candidate_id"] for b in bad} == {"S-2", "S-3"}
