# I-002 복수 선택 상태에서 온도 단위(°C/°F)를 바꾸면 카드가 다시 그려지면서 마지막에 선택한 카드만 강조되고 나머지 선택 카드의 강조가 사라짐

- **상태**: 확정(2026-11-28, 사람 승인) · 알려진 결함 K-06 재발견
- **심각도(확정)**: Major
- **처음 나온 후보**: C-R014-002(I-R014-002)
- **층**: 1층 (P1 기준)
- **심각도 제안**: Major (확정은 사람)
- **규칙**: R-SELECT-001-1 — REQ-SELECT-001, 3절 상태 정합성

## 재현 절차

**준비 단계**

- 없음(기본 상태: 정지·냉방·24°C·약풍·잠금 해제, ADMIN, 게이트웨이 온라인)

**사용자 단계**

1. 복수 선택 버튼을 누른다
2. 장비 카드 7번(IDU-06)을 누른다
3. 단위 '°C'를 누른다

**실패한 단계**: 마지막 단계 뒤 화면의 `selected`

## 기대 결과와 실제 결과

- 기대: `selected`가 [2, 5, 7] (REQ-SELECT-001, 3절 상태 정합성)
- 실제: `selected` = **[7]**
- 감지기 설명: 카드 강조와 내부 선택 목록

## 증거

- 단계 기록: E-R014-00842 ~ E-R014-00855 (`steps.jsonl`)
- 재현: 새 창에서 2번 중 **2번 재현**
- 재현 스크립트: `issues/I-002/repro.py` (SHA-256 앞 16자리 `99779AA85C9F04F3`)

## 환경

- 판: target/original/virtual-controller.html (SHA-256 66A7170DD4B0EA6C)
- 브라우저: Chromium 149.0.7827.55
- Playwright: 1.61.0
- Python: 3.10.9
- 창 크기: 1440×900
- 외부 글꼴: 차단(빈 응답)

## 의심 원인 (원인 분석관 제안)

- 위치: renderGrid() 안의 강조 조건 `if (device.id === selectedUnitId) card.classList.add('selected');` (호출 경로: switchTempUnit() → renderGrid())
- 설명: selectUnit()은 복수 선택 모드에서 선택한 장비를 selectedUnitIds 배열에 추가합니다. 대표 장비인 selectedUnitId에는 마지막으로 누른 장비(7)만 들어갑니다. switchTempUnit()은 renderGrid()를 부르고, renderGrid()는 grid.innerHTML = ''로 카드를 모두 지운 뒤 새로 만듭니다. 이때 'selected' 클래스를 붙이는 조건이 선택 배열(selectedUnitIds)이 아니라 대표 장비 하나(selectedUnitId)와만 비교합니다. 그래서 다시 그려진 화면에는 7번 카드만 강조되고, 내부 선택 목록은 [2, 5, 7] 그대로 남아 둘이 어긋납니다. 단일 선택일 때는 두 값이 같아서 문제가 드러나지 않고, 복수 선택일 때만 생깁니다. 재현 절차에는 7번만 누르는 단계가 있어서, 2번과 5번이 어떻게 이미 선택돼 있었는지는 받은 소스만으로 확인할 수 없습니다. 이전 상태나 저장소에서 복원된 상태로 보이며 확실하지 않습니다. 그래도 강조 집합이 [7]로 줄어든 원인은 위 조건식일 가능성이 높습니다.

## 수정 제안 (글로만 제안, 적용하지 않음)

renderGrid()의 강조 조건을 선택 배열 기준으로 바꿀 것을 제안합니다. 예: `if (selectedUnitIds.includes(device.id)) card.classList.add('selected');`. 이렇게 하면 단위 전환이나 그 밖의 이유로 카드를 다시 그려도 강조 집합이 selectedUnitIds와 같아집니다. 패널에서 표시 기준으로 쓰는 selectedUnitId는 지금처럼 따로 두면 됩니다. 수정한 뒤에는 재현 절차대로 했을 때 강조된 카드와 selectedUnitIds가 모두 [2, 5, 7]인지 확인하는 회귀 검증을 권장합니다. 단일 선택 모드에서도 카드가 하나만 강조되는지 함께 확인해 주세요.

## 증상 서명

`R-SELECT-001-1|selected|screen|select_card+switch_unit+toggle_multi` · 발생 횟수 1

## 승인 메모

결정표 2의 5번(2026-11-28 사람 확정). 고친 판에 남겨 둠
