"""v2 판정이 결함을 잡는지 보기(2026-12-01): 결함 없는 v2 판에 개발용 결함 하나씩 넣은 사본을 만들어(봉인 시험 문제와 무관),
정해 둔 짧은 동작 순서를 돌리고 기대한 규칙 위반이 나오는지 찍음. 실행: python tools/v2_sensitivity.py"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hunter import oracle, oracle_v2  # noqa: E402
from hunter.vccs_v2 import VccsV2  # noqa: E402

BASE = (ROOT / "target/v2_base/virtual-controller.html").read_text(encoding="utf-8")
R1, R2 = oracle.load_rules(), yaml.safe_load(open(ROOT / "rules/v2/rule_cards.yaml", encoding="utf-8"))
A = lambda n, **k: {"name": n, "args": k}
MUTANTS = [
    ("카드 그룹 이름이 첫 그룹으로 나옴", "const gn = groupOf(d.id);", "const gn = groupOf(d.id) || (V2.groups[0] || {}).name;",
     [A("group_create", name="회의실", dev_ids=[1, 2])], "R-GRP-001-5"),
    ("송풍 예약도 온도를 바꿈", "if ('setTemp' in ch && ['FAN', 'DRY'].includes(ch.mode || d.mode)) { delete ch.setTemp; note = ' (송풍·제습이라 설정 온도는 적용 안 함)'; }", "",
     [A("schedule_create", name="송풍", days=[1], time_="08:05", target="DEV", set_={"mode": "FAN", "setTemp": 20}, dev_ids=[3]), A("clock_advance", minutes=10)], "R-SCH-001-6"),
    ("건물 전체 끄기가 잠금도 풂", "after.status = 'STOP'; return { id: d.id, after }; });\n      jobs.forEach",
     "after.status = 'STOP'; after.locked = false; return { id: d.id, after }; });\n      jobs.forEach",
     [A("api", method="PATCH", path="/api/devices/4", body={"locked": True}), A("building_off")], "R-GRP-006-2"),
    ("API 잠김 거부가 409", "if (d.locked && set.locked !== false) return [423, 'LOCKED'", "if (d.locked && set.locked !== false) return [409, 'LOCKED'",
     [A("api", method="PATCH", path="/api/devices/5", body={"locked": True}), A("api", method="PATCH", path="/api/devices/5", body={"setTemp": 22})], "R-LOCK-001-V2-2"),
    ("현황판 그룹 밖 열이 늘 나옴", "const ng = V2.groups.length && targetsOf('NG').length ? [['NG', '그룹 밖']] : [];", "const ng = [['NG', '그룹 밖']];",
     [A("select_card", dev_id=1)], "R-GRP-008-1"),
    # 2026-12-01 명령 기록으로 판정하게 바꾼 두 가지(동작마다 처리 끝을 기다리므로 기다리지 않고 적용 바로 뒤에 전체 켜기(화면 적용은 바뀐 항목 없음으로 막혀 다시 안 보냄); 1번 장비는 첫 명령 처리가 약 1.35초로 가장 김)
    ("처리 중 장비에도 또 보냄", "const busy = ids.filter(id => V2.processing.has(id) || V2.rebooting.has(id));", "const busy = [];",
     [A("select_card", dev_id=1), A("set_power", on=True), A("apply_nowait"), A("quick_power", key="ALL", on=True)], "R-CMD-002-1"),
    ("명령이 바로 반영됨", "const delay = 300 + ((j.id * 7919 + seq * 104729) % 1200);", "const delay = 30;",
     [A("select_card", dev_id=6), A("set_power", on=True), A("apply")], "R-CMD-001-1"),
    # 2026-12-03(전체 검수 A6) 새로 판정하게 된 카드
    ("편집 중 현장 변경에 패널을 안 다시 불러옴", "if (!editing && busyShown) V2.syncAfterJobs = true; else syncPanelFromSelectedDevice();",
     "if (!editing && busyShown) V2.syncAfterJobs = true; else {}",
     [A("select_card", dev_id=3), A("set_fan", fan="HIGH"), A("local_power", dev_id=3, on=True)], "R-LOCAL-003-1"),
    ("통신이 끊겨도 처리 중 명령이 반영됨", "V2.rebooting.has(j.id) || !isGatewayOnline ||", "V2.rebooting.has(j.id) ||",
     [A("select_card", dev_id=1), A("set_mode", mode="HEAT"), A("apply_nowait"), A("setup_gateway", online=False)], "R-CMD-006-2"),
    ("명령 조회 결과가 모두 실패인데 일부 성공", "c.status = failed.length === jobs.length ? 'FAILED' :", "c.status = false ? 'FAILED' :",
     [A("set_fail", dev_id=5, on=True), A("api", method="PATCH", path="/api/devices/5", body={"mode": "HEAT"}, role=None)], "R-CMD-006-3"),
    # 2026-12-05 로직 변경 점검: R-GRP-006-3을 직접 보게 함(전에는 R-GRP-006-2로 대신 봐서 못 잡음). 홀수 번호 장비만 취소 → '취소됨' 이력은 남아 R-GRP-006-4로는 못 잡음
    ("건물 전체 끄기가 처리 중 명령 일부를 취소 안 함", "if (j.gen !== (V2.gen[j.id] || 0)) {", "if (j.gen !== (V2.gen[j.id] || 0) && j.id % 2) {",
     [A("toggle_multi")] + [A("select_card", dev_id=i) for i in range(4, 17)] + [A("set_fan", fan="HIGH"), A("apply_nowait"), A("building_off"), A("wait", ms=2500)],
     "R-GRP-006-3"),
    # 2026-12-05 사용자 결정(D-120)으로 새로 판정하게 된 것
    ("응답 없음 표시를 저장 안 함", "nextSch: V2.nextSch, noResp: [...V2.noResp] }));", "nextSch: V2.nextSch }));",
     [A("set_fail", dev_id=5, on=True), A("api", method="PATCH", path="/api/devices/5", body={"mode": "HEAT"}, role=None), A("wait", ms=2000), A("refresh")],
     "R-CMD-004-3"),
    ("예약이 바꾼 값을 패널에 안 불러옴", "if (!pre.editing && busyShown) V2.syncAfterJobs = true; else syncPanelFromSelectedDevice();",
     "if (!pre.editing && busyShown) V2.syncAfterJobs = true;",
     [A("schedule_create", name="난방", days=[1], time_="08:05", target="DEV", set_={"mode": "HEAT"}, dev_ids=[4]), A("select_card", dev_id=4),
      A("clock_advance", minutes=10)], "R-SCH-011-2"),
    ("재부팅 중 장비도 '처리 중'으로 부름", "return [p ? '처리 중' : '', r ? '재부팅 중' : ''].filter(Boolean).join('·');", "return '처리 중';",
     [A("select_card", dev_id=4), A("set_fan", fan="HIGH"), A("reboot", dev_id=4), A("apply")], "R-CMD-002-8"),
]

ok_all = True
with sync_playwright() as p, tempfile.TemporaryDirectory() as td:
    b = p.chromium.launch()
    for title, old, new, seq, want in MUTANTS:
        assert BASE.count(old) == 1, title
        f = Path(td) / "m.html"
        f.write_text(BASE.replace(old, new), encoding="utf-8")
        v = VccsV2(b, f).open()
        ctx, got = oracle_v2.CtxV2(), set()
        for i, a in enumerate(seq):
            r = v.run(a, f"E-M-{i}")
            if r.get("state"):
                got |= {x["rule_id"] for x in oracle_v2.evaluate(R1, R2, r, ctx)[0]}
        v.close()
        hit = want in got
        ok_all &= hit
        print(("잡음 " if hit else "놓침 ") + f"{title} → 기대 {want}, 나온 위반 {sorted(got)}")
    b.close()
print("모두 잡음" if ok_all else "놓친 것 있음")
