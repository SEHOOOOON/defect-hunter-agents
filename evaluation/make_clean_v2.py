"""고친 판 v2 만들기(D-54): 옛 고친 판(target/clean)에 사람이 확정한 원본 결함의 수정을 덧입혀 target/clean_v2를 만듭니다.

- 고칠 때마다 한 곳씩, 찾을 글이 정확히 한 번 나오는지 확인합니다(덧입히기가 틀리면 멈춤).
- 고친 내용과 이유는 target/clean_v2/고친_목록.md에 남깁니다. 결함마다 '원본에서는 일어나고 v2에서는 안 일어나는지'는 evaluation.check_v2가 확인합니다.
- 탐색팀(AI)은 이 판의 소스를 보지 않습니다(원인 분석관만 주석을 지운 사본을 봄).

실행: python -m evaluation.make_clean_v2
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "target" / "clean" / "virtual-controller.html"
OUT = ROOT / "target" / "clean_v2" / "virtual-controller.html"

FIXES = [
    ("K-04", "잠긴 카드의 영어 'Lock'을 한글로",
     '<span class="card-lock-indicator">🔒 Lock</span>',
     '<span class="card-lock-indicator">🔒 잠금</span>'),
    ("K-05", "오류 장비 카드에 오류 코드를 보이게",
     '<span class="card-lock-indicator">🔒 잠금</span>\n          </div>',
     '<span class="card-lock-indicator">🔒 잠금</span>\n            ${device.errorCode ? `<span class="card-error-code" style="background:#dc2626; color:#fff; font-size:10px; padding:1px 5px; border-radius:3px; font-weight:700; margin-left:5px;">오류 ${device.errorCode}</span>` : \'\'}\n          </div>'),
    ("K-06", "카드를 다시 그릴 때 선택한 장비를 모두 강조(마지막 장비만 강조하던 것)",
     "        if (device.id === selectedUnitId) card.classList.add('selected');",
     "        if (selectedUnitIds.includes(device.id)) card.classList.add('selected');"),
    ("K-09", "게이트웨이가 돌아올 때 선택을 건드리지 않음(복수 선택에서 한 대씩 빠지던 것)",
     "        renderGrid();\n        selectUnit(selectedUnitId);\n      } else {",
     "        renderGrid();\n        syncPanelFromSelectedDevice();\n      } else {"),
    ("K-09", "게이트웨이가 끊길 때 선택을 건드리지 않음",
     "        renderGrid();\n        selectUnit(selectedUnitId);\n      }\n      saveStateToLocalStorage();",
     "        renderGrid();\n        syncPanelFromSelectedDevice();\n      }\n      saveStateToLocalStorage();"),
    ("K-12", "화씨 화면에서 +1 뒤 −1이면 처음 설정 온도로 돌아오게",
     "        pendingState.setTemp = (targetF - 32) / 1.8;",
     "        const baseDev = devices.find(d => d.id === pendingState.id);\n"
     "        pendingState.setTemp = (baseDev && Math.round(baseDev.setTemp * 1.8 + 32) === targetF) ? baseDev.setTemp : (targetF - 32) / 1.8;"),
    ("K-13", "표시 단위를 저장(새로고침 뒤 유지)",
     "      localStorage.setItem('vccs_simulator_multiselect', JSON.stringify(isMultiSelectMode));\n    }",
     "      localStorage.setItem('vccs_simulator_multiselect', JSON.stringify(isMultiSelectMode));\n"
     "      localStorage.setItem('vccs_simulator_unit', currentTempUnit);\n    }"),
    ("K-13", "새로고침 때 저장한 단위를 조용히 되살림",
     "      const savedMultiSelect = localStorage.getItem('vccs_simulator_multiselect');\n",
     "      const savedMultiSelect = localStorage.getItem('vccs_simulator_multiselect');\n"
     "      const savedUnit = localStorage.getItem('vccs_simulator_unit');\n"
     "      if (savedUnit === 'F' || savedUnit === 'C') currentTempUnit = savedUnit;\n"),
    ("K-13", "불러오기가 끝난 뒤 단위 단추·카드 표시를 저장된 단위로 맞춤(조용히)",
     "        initHardwareView,\n      };\n    };",
     "        initHardwareView,\n      };\n      if (currentTempUnit === 'F') switchTempUnit('F', true);\n    };"),
    ("K-15", "이미 그 단위면 전환 안내를 띄우지 않음(되살릴 때도 조용히)",
     "    function switchTempUnit(unit) {\n      currentTempUnit = unit;",
     "    function switchTempUnit(unit, silent = false) {\n      if (unit === currentTempUnit && !silent) return;\n      currentTempUnit = unit;"),
    ("K-15", "되살릴 때는 안내·기록을 남기지 않음",
     "      appendQALog('SYSTEM', `[온도 단위 변환] 설정 단위를 ${unit === 'C' ? '섭씨(°C)' : '화씨(°F)'} 단위로 변경합니다.`, 'info');\n"
     "      showToast(`온도 단위 ${unit === 'C' ? '섭씨(°C)' : '화씨(°F)'}로 전환 완료`, false);",
     "      if (!silent) {\n"
     "        appendQALog('SYSTEM', `[온도 단위 변환] 설정 단위를 ${unit === 'C' ? '섭씨(°C)' : '화씨(°F)'} 단위로 변경합니다.`, 'info');\n"
     "        showToast(`온도 단위 ${unit === 'C' ? '섭씨(°C)' : '화씨(°F)'}로 전환 완료`, false);\n      }"),
    ("K-13", "단위를 바꾸면 바로 저장",
     "      if (window.__vccs) {\n        window.__vccs.currentTempUnit = currentTempUnit;\n      }\n    }",
     "      if (window.__vccs) {\n        window.__vccs.currentTempUnit = currentTempUnit;\n      }\n      if (!silent) saveStateToLocalStorage();\n    }"),
    ("K-17", "권한을 저장(새로고침하면 VIEWER가 ADMIN으로 바뀌던 것, 예시 결정 5)",
     "    function switchUserRole(role) {\n      currentUserRole = role;",
     "    function switchUserRole(role) {\n      currentUserRole = role;\n      try { localStorage.setItem('vccs_simulator_role', role); } catch (e) {}"),
    ("K-17", "새로고침 때 저장한 권한을 되살림",
     "      const savedUnit = localStorage.getItem('vccs_simulator_unit');\n",
     "      const savedUnit = localStorage.getItem('vccs_simulator_unit');\n"
     "      const savedRole = localStorage.getItem('vccs_simulator_role');\n"
     "      if (savedRole === 'VIEWER' || savedRole === 'ADMIN') currentUserRole = savedRole;\n"),
    # K-14·K-16: 사용자가 누른 값만 보냄(예시 결정 4: 누른 값. 온도는 처음 값으로 돌아왔으면 요청 아님)
    ("K-16", "패널에서 바꾼 값을 기억(장비를 다시 고르면 지움)",
     "    let pendingState = {}; // holds unsaved state in the right-hand 제어 패널 before clicking \"적용\"",
     "    let pendingState = {}; // holds unsaved state in the right-hand 제어 패널 before clicking \"적용\"\n"
     "    let editedFields = new Set();"),
    ("K-16", "장비를 고르면 바꾼 값 기억을 지움",
     "    function syncPanelFromSelectedDevice() {\n      const device = devices.find(d => d.id === selectedUnitId);",
     "    function syncPanelFromSelectedDevice() {\n      editedFields = new Set();\n      const device = devices.find(d => d.id === selectedUnitId);"),
    ("K-16", "전원을 바꿨다고 기억", "      pendingState.status = status;\n      updatePanelUI();",
     "      pendingState.status = status;\n      editedFields.add('status');\n      updatePanelUI();"),
    ("K-16", "모드를 바꿨다고 기억", "      pendingState.mode = mode;\n      updatePanelUI();",
     "      pendingState.mode = mode;\n      editedFields.add('mode');\n      updatePanelUI();"),
    ("K-16", "온도를 바꿨다고 기억", "        pendingState.setTemp = target;\n      } else {",
     "        pendingState.setTemp = target;\n        editedFields.add('setTemp');\n      } else {"),
    ("K-16", "화씨 온도를 바꿨다고 기억",
     "        pendingState.setTemp = (baseDev && Math.round(baseDev.setTemp * 1.8 + 32) === targetF) ? baseDev.setTemp : (targetF - 32) / 1.8;",
     "        pendingState.setTemp = (baseDev && Math.round(baseDev.setTemp * 1.8 + 32) === targetF) ? baseDev.setTemp : (targetF - 32) / 1.8;\n"
     "        editedFields.add('setTemp');"),
    ("K-16", "풍량을 바꿨다고 기억", "      pendingState.fanSpeed = speed;\n      updatePanelUI();",
     "      pendingState.fanSpeed = speed;\n      editedFields.add('fanSpeed');\n      updatePanelUI();"),
    ("K-16", "잠금을 바꿨다고 기억", "      pendingState.locked = locked;\n      updatePanelUI();",
     "      pendingState.locked = locked;\n      editedFields.add('locked');\n      updatePanelUI();"),
    ("K-07", "바꾼 값이 없으면 막힌 장비가 있어도 '변경 없음'(권한·연결 확인 다음, Q17·Q24)",
     "      let appliedCount = 0;\n      let errorCount = 0;\n      let lockedCount = 0;",
     "      const refDev = devices.find(d => d.id === pendingState.id);\n"
     "      // 요청 = 누른 값 중 실제로 바뀌는 장비가 하나라도 있는 값(온도는 기준 장비 값으로 돌아오면 요청 아님, Q17·Q30)\n"
     "      const req = ['status', 'mode', 'setTemp', 'fanSpeed', 'locked'].filter(f => editedFields.has(f) && (f === 'setTemp'\n"
     "        ? (!refDev || pendingState.setTemp !== refDev.setTemp)\n"
     "        : selectedUnitIds.some(id => { const d = devices.find(x => x.id === id); return d && d[f] !== pendingState[f]; })));\n"
     "      if (req.length === 0 && !editedFields.has('purify')) {\n"
     "        showToast('변경된 설정 항목이 없습니다.', true);\n        syncPanelFromSelectedDevice();\n        return;\n      }\n"
     "      let appliedCount = 0;\n      let errorCount = 0;\n      let lockedCount = 0;\n      let partialLocked = 0;"),
    ("K-14", "잠긴 장비는 잠금 해제를 요청했을 때만 풀고, 그때 다른 요청은 막혔다고 셈(Q9·Q26)",
     "          if (pendingState.locked === false) {\n            device.locked = false;\n            appliedCount++;",
     "          if (req.includes('locked') && pendingState.locked === false) {\n            device.locked = false;\n            appliedCount++;\n"
     "            if (req.some(f => f !== 'locked')) partialLocked++;"),
    ("K-16", "운전 상태는 요청했을 때만", "        if (device.status !== pendingState.status) {",
     "        if (req.includes('status') && device.status !== pendingState.status) {"),
    ("K-16", "모드는 요청했을 때만", "        if (device.mode !== pendingState.mode) {",
     "        if (req.includes('mode') && device.mode !== pendingState.mode) {"),
    ("K-16", "온도는 요청했을 때만, 그 장비의 결과 모드가 송풍·제습이 아니면",
     "        if (device.setTemp !== pendingState.setTemp) {\n          if (pendingState.mode !== 'FAN' && pendingState.mode !== 'DRY') {",
     "        if (req.includes('setTemp') && device.setTemp !== pendingState.setTemp) {\n          if (device.mode !== 'FAN' && device.mode !== 'DRY') {"),
    ("K-16", "풍량은 요청했을 때만", "        if (device.fanSpeed !== pendingState.fanSpeed) {",
     "        if (req.includes('fanSpeed') && device.fanSpeed !== pendingState.fanSpeed) {"),
    ("K-16", "잠금은 요청했을 때만", "        if (device.locked !== pendingState.locked) {",
     "        if (req.includes('locked') && device.locked !== pendingState.locked) {"),
    ("K-03·K-08·K-10", "안내를 하나로: 다 됐으면 성공, 일부만 됐으면 일부라고, 막힌 이유는 모두(오류·잠금) 알림",
     "      if (appliedCount > 0) {\n"
     "        showToast(`${appliedCount}대 실내기 제어 관제점 명령이 게이트웨이로 전송되어 성공적으로 적용되었습니다.`, true);\n"
     "      } else if (errorCount === 0) {\n"
     "        showToast('변경된 설정 항목이 없습니다.', true);\n"
     "      }\n"
     "      \n"
     "      if (errorCount > 0) {\n"
     "        showToast(`에러 상태의 ${errorCount}대 기기는 제어가 차단되었습니다.`, false);\n"
     "      }\n"
     "      if (lockedCount > 0) {\n"
     "        showToast(`LOCK 상태의 ${lockedCount}대 기기는 다른 관제점 제어가 차단되었습니다.`, false);\n"
     "      }",
     "      const reasons = [];\n"
     "      if (errorCount > 0) reasons.push(`에러 상태 ${errorCount}대는 제어가 차단됨`);\n"
     "      if (lockedCount > 0) reasons.push(`LOCK 상태 ${lockedCount}대는 제어가 차단됨`);\n"
     "      if (partialLocked > 0) reasons.push(`LOCK 상태 ${partialLocked}대는 잠금 해제만 반영되고 나머지는 차단됨`);\n"
     "      if (appliedCount > 0 && reasons.length === 0) {\n"
     "        showToast(`${appliedCount}대 실내기 제어 관제점 명령이 게이트웨이로 전송되어 성공적으로 적용되었습니다.`, true);\n"
     "      } else if (appliedCount > 0) {\n"
     "        showToast(`${appliedCount}대에 일부만 적용되었습니다. ${reasons.join(', ')}.`, false);\n"
     "      } else if (reasons.length > 0) {\n"
     "        showToast(`제어가 차단되었습니다. ${reasons.join(', ')}.`, false);\n"
     "      } else {\n"
     "        showToast('변경된 설정 항목이 없습니다.', true);\n"
     "      }"),
]


def build() -> dict:
    s = SRC.read_text(encoding="utf-8")
    log = []
    for kid, why, a, b in FIXES:
        n = s.count(a)
        if n != 1:
            raise SystemExit(f"{kid} '{why}': 찾을 글이 {n}번 나옴(1번이어야 함)")
        s = s.replace(a, b, 1)
        log.append((kid, why))
    if "editedFields.add('purify')" not in s:  # 공기청정(범위 밖 시연 기능)도 바꾼 값으로 셈
        a = "      pendingState.purify = state;"
        assert s.count(a) == 1
        s = s.replace(a, a + "\n      editedFields.add('purify');", 1)
        log.append(("(범위 밖)", "공기청정 단추도 바꾼 값으로 기억(시연 기능, 동작 유지)"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(s.encode("utf-8"))  # 줄바꿈을 원본처럼 LF로 둠(Windows에서 CRLF로 바뀌면 바꿈 명세가 안 맞음)
    sha = hashlib.sha256(OUT.read_bytes()).hexdigest().upper()
    lines = ["# 고친 판 v2 — 고친 목록(D-54)", "", f"- 바탕: `target/clean/virtual-controller.html`(옛 고친 판), 결과 SHA-256 `{sha}`",
             "- 사람이 확정한 원본 결함만 고침. 선택 해제 결함(K-11)은 다시 확인해 결함이 아니어서 고치지 않음(철회 제안, 사용자 확인 전).", "",
             "| 결함 | 고친 것 |", "|---|---|"] + [f"| {k} | {w} |" for k, w in log]
    (OUT.parent / "고친_목록.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"fixes": len(log), "sha256": sha}


if __name__ == "__main__":
    r = build()
    print(f"고친 판 v2: 고친 곳 {r['fixes']}개 · SHA-256 {r['sha256'][:16]}")
    sys.exit(0)
