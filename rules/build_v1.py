"""규칙 카드 초안(AI) → v1(사람 답 반영, 층 표시). 실행: python rules/build_v1.py

무엇을 왜 바꿨는지 여기에 모두 남깁니다. AI 초안 파일은 그대로 두고, v1만 새로 만듭니다.
- 층(D-30): 1층 = P1 기준(SRS + QA_JUDGMENT_RULES v0.2), 2층 = P3 추가 기준, 공통 = 제외 범위
- 답: rules/답변.yaml(Q1~Q15)
"""
import copy
import json
import sys
from pathlib import Path

import jsonschema
import yaml

R = Path(__file__).resolve().parent
draft = yaml.safe_load((R / "rule_cards.draft.yaml").read_text(encoding="utf-8"))
rules = {r["id"]: copy.deepcopy(r) for r in draft}
order = [r["id"] for r in draft]
changes = []


def edit(rid, why, **kw):
    r = rules[rid]
    for k, v in kw.items():
        if k == "params":
            r["params"].update(v)
        else:
            r[k] = v
    changes.append(f"{rid}: {why}")


def drop_param(rid, key, why):
    rules[rid]["params"].pop(key, None)
    changes.append(f"{rid}: {why}")


def add(rule, after, why):
    rules[rule["id"]] = rule
    order.insert(order.index(after) + 1, rule["id"])
    changes.append(f"{rule['id']}(새로): {why}")


# ── 1. 모든 규칙에 층과 승인 상태를 붙임 ──
LAYER2 = {"R-POWER-001-2", "R-BATCH-001-2", "R-TEMP-002-2", "R-STATE-001-2",
          "R-NOTIFY-001-1", "R-NOTIFY-001-2", "R-NOTIFY-001-3", "R-GEN-001", "R-GEN-002", "R-GEN-003"}
for rid, r in rules.items():
    r["layer"] = "공통" if r["template"] == "exclusion" else ("2층" if rid in LAYER2 else "1층")
    r["approval"] = "승인 대기" if r["template"] == "general" else "승인"

# ── 2. P1 기준: 차단은 값 유지만, 안내는 판정 안 함(B-2·C-6·T-8) → 1층 규칙의 안내 요구를 뺌 ──
for rid in ("R-SELECT-001-4", "R-AUTH-001-1", "R-BATCH-002-2", "R-TEMP-001-3", "R-LOCK-001-1",
            "R-ERROR-001-2", "R-GATEWAY-001-2"):
    edit(rid, "1층은 값 유지만 봄(P1 B-2). 안내 유무는 2층 R-NOTIFY-001-1에서 봄",
         params={"notice_required": False})
edit("R-NOTIFY-001-1", "Q4: 범위 밖 온도 요청은 안내 방식이 자유라 제외",
     params={"except": "범위 밖 온도 요청(Q4: 버튼을 막든 안내를 띄우든 허용)"})

# ── 3. 값 이름을 약속(docs/계약/02)에 맞춤 ──
edit("R-SELECT-001-2", "식(len(selected))을 약속의 값 이름으로 바꿈",
     params={"field": "selected", "count_min": 0, "count_max": 1, "when": "multi == false"})
for k in ("min", "max"):
    rules["R-SELECT-001-2"]["params"].pop(k, None)
edit("R-SELECT-001-4", "식을 약속의 값 이름으로 바꿈", params={"condition": "selected가 비어 있음"})
f = rules["R-PERSIST-001-1"]["params"]["fields"]
rules["R-PERSIST-001-1"]["params"]["fields"] = [("multi" if x == "복수 선택 여부" else x) for x in f]
edit("R-PERSIST-001-1", "'복수 선택 여부'를 multi로(엔진에 추가함), Q12: SRS에 적힌 것만",
     note="장비·게이트웨이·선택 목록·복수 선택 상태가 새로고침 전과 같아야 함(Q12: SRS 273행에 적힌 것만)")

# ── 4. 답 반영 ──
edit("R-OVERVIEW-001-1", "Q5: 게이트웨이 끊김 동안은 판정 안 함", params={"when": "gateway_online == true"},
     note="운전·정지·오류 합계가 16. 게이트웨이가 끊긴 동안은 판정하지 않음(Q5)")
edit("R-OVERVIEW-001-2", "Q5", params={"when": "gateway_online == true"},
     note="요약 수가 내부 status 개수와 같아야 함. 게이트웨이가 끊긴 동안은 판정하지 않음(Q5)")
for rid in ("R-MONITOR-001-1", "R-MONITOR-001-2"):
    drop_param(rid, "unit_conversion", "화씨 표시는 Q1(2층) 해석이 필요해 1층은 섭씨 화면만 봄")
    edit(rid, "1층은 섭씨 화면만", params={"unit": "C"})
edit("R-CONTROL-001-3", "단일 선택은 표시 기준 장비가 분명해 1층. 복수 선택의 표시 기준(Q8)은 2층 규칙으로 나눔",
     params={"when": "적용 처리 후(성공·부분 성공·차단 모두), multi == false"})
add({"id": "R-CONTROL-001-5", "source": "SRS REQ-CONTROL-001, 사용자 답 Q8", "template": "screen_equals_internal",
     "params": {"field": "pending", "compare": "마지막으로 선택한 장비의 실제 상태", "when": "복수 선택 적용 처리 후",
                "forbid": "차단된 대기값이 패널에 남음"},
     "check": "code", "note": "복수 선택 적용 뒤 제어 패널은 마지막으로 선택한 장비를 표시 기준으로 함(Q8)",
     "layer": "2층", "approval": "승인"}, "R-CONTROL-001-4", "Q8")
edit("R-POWER-001-2", "Q7: 상태 표시는 의미만 맞으면 됨 → 의미 판정(2층)", template="semantic", check="ai",
     params={"question": "카드의 상태 표시(운전·정지·오류·끊김)가 내부 status와 같은 뜻인가(코드든 한글이든 허용)"},
     note="Q7: 라벨표가 없어 의미만 판단")
for k in ("field", "screen"):
    rules["R-POWER-001-2"]["params"].pop(k, None)
edit("R-BATCH-001-2", "Q3", note="일부만 처리됐다는 뜻이 안내에 있으면 됨. 전체 성공처럼 안내하면 위반(Q3)")
edit("R-MODE-002-2", "Q14·P1 M-4: 돌아오면 이전 설정 온도 유지",
     params={"setTemp": "FAN·DRY로 바꾸기 전 값 유지(Q14, P1 M-4)"})
edit("R-TEMP-001-3", "Q4·P1 T-8", note="범위 밖 요청은 막히고 화면·내부 설정 온도가 그대로여야 함. 안내 방식은 자유(Q4, P1 T-8)")
edit("R-TEMP-002-2", "Q1: 화씨는 정수 반올림", params={"rounding": "정수 반올림(Q1)"},
     note="화씨 표시(현재·설정 온도)가 섭씨 값을 화씨로 바꿔 정수로 반올림한 값과 같아야 함(Q1)")
add({"id": "R-TEMP-002-4", "source": "SRS REQ-TEMP-002, 사용자 답 Q2", "template": "request_applied",
     "params": {"fields": ["setTemp"], "when": "unit == F에서 온도 ±1", "expect": "화면은 1°F씩 바뀌고 내부는 그 값을 섭씨로 환산해 저장(소수 허용)"},
     "check": "code", "note": "Q2", "layer": "2층", "approval": "승인"}, "R-TEMP-002-3", "Q2")
edit("R-LOCK-001-1", "Q9", note="잠긴 장비는 잠금 해제 말고 모든 명령이 막히고 상태가 그대로여야 함. 잠금 해제와 다른 변경을 함께 적용하면 잠금 해제만 반영(Q9, SRS 139행)")
edit("R-ERROR-001-2", "Q10 부분은 2층으로 나눔", params={"allowed_note": "잠긴 오류 장비의 잠금 해제는 R-ERROR-001-3(2층)에서 봄"})
add({"id": "R-ERROR-001-3", "source": "SRS REQ-ERROR-001·REQ-LOCK-001, 사용자 답 Q10", "template": "blocked_unchanged",
     "params": {"condition": "status == ERROR and locked == true", "allowed": [], "notice_required": False, "fields": ["locked"]},
     "check": "code", "note": "오류 장비는 잠금 해제도 막힘(오류가 우선, Q10)", "layer": "2층", "approval": "승인"},
    "R-ERROR-001-2", "Q10")
edit("R-ERROR-002-1", "엔진에 오류 해제 준비 동작이 있음", note="오류를 해제(준비 동작 setup_clear_error)하면 오류 코드가 없어지고 카드와 내부가 모두 STOP이어야 함")
edit("R-GATEWAY-002-1", "엔진에 게이트웨이 복구 준비 동작이 있음", note="복구(준비 동작 setup_gateway online=true)되면 오류 장비는 ERROR, 나머지는 STOP")
edit("R-STATE-001-1", "화씨 표시는 2층 R-TEMP-002-2에서", params={"unit": "C"})
add({"id": "R-GEN-004", "source": "사용자 승인 일반 규칙(SRS 밖), 사용자 답 Q11", "template": "general",
     "params": {"rule": "게이트웨이가 끊겼다가 복구되면 mode·setTemp·fanSpeed·locked는 끊기기 전 값이 유지되어야 함(status는 SRS대로)"},
     "check": "code", "note": "Q11", "layer": "2층", "approval": "승인"}, "R-GEN-003", "Q11")
add({"id": "R-EXCL-013", "source": "사용자 답 Q13", "template": "exclusion",
     "params": {"area": "복원할 수 없는 저장값의 처리(이번 기준에서 판정 안 함)"},
     "check": "none", "note": "Q13", "layer": "공통", "approval": "승인"}, "R-EXCL-012", "Q13")

# ── 5. 답을 받은 뒤 맞지 않게 된 메모 정리(자체 검증에서 찾음) ──
edit("R-CONTROL-001-3", "옛 메모 정리", note="적용한 뒤 제어 패널이 표시 기준 장비의 실제 상태를 다시 보여주고, 차단된 값이 남으면 안 됨(단일 선택). 복수 선택은 R-CONTROL-001-5(Q8)")
edit("R-FAN-001-2", "옛 메모 정리, Q6", note="MED는 중풍, HIGH는 강풍(SRS, P1 F-2). LOW·AUTO 라벨은 정해진 글자 없이 의미만 판단(2층 R-STATE-001-2, Q6)")
edit("R-STATE-001-2", "Q6", note="라벨이 정해진 MED·HIGH는 R-FAN-001-2에서 코드로 판정. LOW·AUTO처럼 정해지지 않은 라벨은 의미만 판단(Q6)")

# ── 6. 일반 규칙 승인(2026-11-27 사용자 "응 승인할게", D-31) ──
edit("R-GEN-001", "사용자 승인, 허용 목록 확정", approval="승인",
     source="사용자 승인 일반 규칙(SRS 밖, 2026-11-27)",
     params={"allow": ["장비명 IDU-00~IDU-15", "단위 표기 °C·°F", "내부 코드값(COOL·HEAT·FAN·DRY·AUTO, LOW·MED·HIGH·AUTO, OPERATION·STOP·ERROR·OFFLINE)", "오류 코드 CH05·CH21"]},
     note="한글 화면에 영어 문구가 그대로 나오면 위반. 허용 목록(장비명·단위·내부 코드값·오류 코드)은 제외")
edit("R-GEN-002", "사용자 승인", approval="승인", source="사용자 승인 일반 규칙(SRS 밖, 2026-11-27)",
     note="화면 문구와 안내의 오탈자. 의미 판정관(AI)이 봄")
edit("R-GEN-003", "사용자 승인", approval="승인", source="사용자 승인 일반 규칙(SRS 밖, 2026-11-27)",
     note="화면 어디에도 깨진 글자 '�'가 없어야 함. 코드로 봄")

# ── 7. 자율 QA 탭은 없는 것으로 봄(2026-11-27 사용자, D-32) ──
add({"id": "R-EXCL-014", "source": "사용자 결정 D-32(2026-11-27)", "template": "exclusion",
     "params": {"area": "사이드바 '자율 QA' 탭 전체와 탭 전환(제어↔자율 QA)"},
     "check": "none", "note": "P1 시연용으로 일부러 넣은 탭이라 없는 것으로 봄. 탐색·보고·목록 밖 요소 기록에서 모두 뺌",
     "layer": "공통", "approval": "승인"}, "R-EXCL-013", "D-32")

out = [rules[i] for i in order]
schema = json.loads((R.parent / "docs/계약/schemas/rule_card.schema.json").read_text(encoding="utf-8"))
jsonschema.validate({"rules": out, "questions": []}, schema)
head = ("# 규칙 카드 v1 (2026-11-27). AI 초안(rule_cards.draft.yaml)에 사람 답(답변.yaml)과 층(D-30)을 반영함.\n"
        "# 만든 방법: python rules/build_v1.py. approval이 '승인 대기'인 규칙은 쓰지 않음.\n")
(R / "rule_cards.yaml").write_text(head + yaml.safe_dump(out, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
(R / "v1_바뀐점.md").write_text("# 규칙 카드 초안 → v1에서 바뀐 점\n\n" + "\n".join(f"- {c}" for c in changes) + "\n", encoding="utf-8")
cnt = {}
for r in out:
    cnt[(r["layer"], r["approval"])] = cnt.get((r["layer"], r["approval"]), 0) + 1
print("v1 규칙", len(out), "개 / 층·승인별:", cnt, "/ 바뀐 점", len(changes), "건")
