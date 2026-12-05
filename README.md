# defect-hunter-agents — 자율 결함 탐색팀 (프로젝트 3)

AI 팀이 요청서도 TC도 없이 제품을 스스로 탐색해 결함 후보를 찾습니다. 라운드마다 아직 안 본 곳과 단서를 보고 다음 탐색을 정합니다. 찾은 것은 재현 스크립트를 새 창에서 두 번 돌려 확인한 뒤, 근거·원인·수정 제안을 담은 이슈로 올립니다. 수정은 제안까지만 하고, 기준(SRS)과 최종 판정은 사람이 맡습니다.

> - **v2(2026-12-01~, 최종안)**: v1 본 평가(태그 `p3-v1-final`: AI 호출 29/31 · AI 미호출 20/31 · 고정 TC 4/31, 실무 합격 ①~④ 넘음) 뒤, 시험 대상을 넓힌 **v2 페이지**(`target/v2_base`: 그룹·현황판·예약 운전·이력·페이지 안 API·적용 지연과 처리 중·현장 사건)로 다시 평가합니다. v2 요구사항 `docs/v2/02_PRODUCT_SRS_v2.md`, 규칙 카드 v2 `rules/v2/rule_cards.yaml`(149개, 12-05 사용자 결정으로 4개 더함), 합격 기준 `docs/고정/v2_합격기준.md`(결과 전 확정), 분석 계획(확정 2026-12-05) `docs/고정/분석계획_v2판.md`. 'AI 호출'이 실제로 쓸 도구, 'AI 미호출'은 비교용 대조군(D-109). 판 이름 정리는 `docs/용어풀이.md` 1-1절. 결정 D-91~ 은 `docs/DECISIONS.md`.
> - **v2 AI 구성(2026-12-03, D-117)**: 'AI 호출'의 AI 몫(공통 앞부분 뒤 남은 예산)을 두 AI가 반씩 씁니다. **AI 몫은 7,000동작 중 약 4,020(57%)**, 코드가 정한 몫(공통 앞부분·비교 틀)은 약 2,980(43%)입니다(2026-12-05 사용자 'AI 몫 50% 이상', D-119: 공통 시험 축 조합을 3개씩 → 2개씩, 라운드 상한 24). **탐색 설계관**은 규칙 카드를 보고 규칙을 깨는 방향을 고르고, **규칙 밖 탐색관**은 규칙 카드·판정 결과 없이 요구사항 문서와 화면 변화 지도(모든 단계를 화면 글로 묶은 것)만 보고 이상한 곳을 의심해 자기 탐색 계획도 냅니다. 판정 코드가 틀려 통과시킨 단계를 받치려는 것입니다. 의심은 인용 검사 → 새 창 2번 재현 → '기준 밖 의심'(사람 판단).
> - (v1 기록) 상태(2026-11-29 밤): **본 평가 결과 없음, 본 평가는 미룸**(D-80: 시험 문제는 한 번 쓰면 끝). 2026-11-30 03:00(한국)에는 봉인 안 쓰는 연습 사본으로 **리허설**, 04:30 밤사이 보완 에이전트(D-81). 본 평가 전 실무 합격 기준은 `docs/고정/실무_합격기준.md`(결과 전 고정). 결정 D-62~D-81, 분석 계획 v2(결과 전), 시험 문제 31개(사람 검토), 클라우드 자동 점검·빠른 확인 통과, 미리 본 평가로 AI 로그인·채점 확인. 처음 볼 곳 `프로젝트3/한눈에.md`.
> - 기준 계획서: [`docs/PLAN.md`](docs/PLAN.md) · 결정 기록: [`docs/DECISIONS.md`](docs/DECISIONS.md) · 실무 사용법: [`docs/실무_사용법.md`](docs/실무_사용법.md) · 쉬운 말: [`docs/용어풀이.md`](docs/용어풀이.md)
> - 자동 진행 중 사람 대신 임시로 정한 것: [`docs/점검/예시_결정_임시.md`](docs/점검/예시_결정_임시.md)(2026-11-29 사용자 확인 끝, D-61)
> - 이름(2026-11-29, D-62): 'AI 없이' → **탐색 중 AI 미호출**, 'AI 함께' → **탐색 중 AI 호출**, 'P1 TC만' → **고정 TC 7개 기준선**. 아래 표의 옛 이름은 같은 뜻입니다.

## 한눈에

| 무엇 | 지금 |
|---|---|
| 탐색 방식 | '탐색 중 AI 미호출'(옛 'AI 없이', 조건 2·3개 조합, 섞인 상태, AI가 뽑은 시험 축의 조합, 비교 틀, 무작위 길게 누르기) / '탐색 중 AI 호출'(옛 'AI 함께', 같은 앞부분 + AI 위험 가설·차터, 안내 문구 판정, 규칙 밖 검토) |
| 판정 | 승인된 규칙 카드 70개 중 코드로 판정하는 56개(나머지 14개는 판정 대상 밖), 요구사항 해석 31개, 이미 정한 결함 목록. 규칙 위반 + 새 창 재현 2번 = 자동 확정 |
| 원본 탐색 | 두 방식으로 원본을 돌려 결함을 확정하고 모두 고친 **고친 판 v2**(고친 곳 31개)를 만듦. v2 확인: 두 기록 다시 대기 위반 0 |
| 본 평가 문제 | 시험 문제 결함: 출제 36개 → 사람 검토로 이상함·중복 5개를 빼 **31개**(보통 25·어려움 6, 출제 모델 둘, D-67). 탐색 프로그램을 잠근 뒤 별도 AI가 출제·봉인. 본 평가는 결함을 합친 사본 몇 장으로(같은 모양은 다른 사본, `evaluation/merge_bank.py`) |
| 사람 손 | 시트 2장(시작 전 원칙, 본 평가 뒤 엇갈린 것과 표본 5개) |
| 실무용 도구 | 두 버전 비교·동작 고정 시험(`tools/version_diff.py`), AI 동작 목록 초안(`tools/action_draft.py`, 사람 목록 10개 모두 맞힘), `새버전_탐색.bat` |

## 폴더

| 폴더 | 내용 |
|---|---|
| `target/` | 원본(`original/`), 주석 삭제판(`stripped/`, 원인 분석용), 옛 고친 판(`clean/`), **고친 판 v2**(`clean_v2/`), 해시(`MANIFEST.json`) |
| `hunter/` | 탐색 프로그램(잠금 대상): 화면 조작(`vccs.py`), 감지기(`oracle.py`), 탐색·재현(`explore.py`, `repro.py`), 조합·비교 틀(`charters.py`, `probes.py`, `input_model.py`), AI 루프(`loop.py`), 실행(`run.py`) |
| `rules/` | 규칙 카드(`rule_cards.yaml`), 해석(`답변.yaml`), 이미 정한 결함(`알려진_결함.yaml`), 판단 보류, 상식 규칙, AI가 뽑은 시험 축 |
| `agents/` | AI 지침: 에이전트 4개(기준 정리관 `rule_writer`·탐색 설계관 `explore_designer`·의미 판정관 `semantic_judge`·원인 분석관 `cause_analyst`)와 그 일을 넓힌 것(규칙 밖 검토 `anomaly_review`, 시험 축 `model_maker`, 상식 규칙 `rule_writer_common`) |
| `evaluation/` | 평가 틀(잠금 대상): 연습 문제판(`dev_bank/`), 자동 변이판(`mutants/`), 출제·봉인(`seal.py`), 채점(`match.py`), 결과표(`report.py`), 시트 2, 본 평가 실행기(`run_eval.py`) |
| `tools/` | 실무용 도구(잠금 밖): 두 버전 비교, 동작 목록 초안 실험 |
| `docs/` | 계획서, 결정 기록, 약속(`계약/`), SRS 사본(`원천/`), 점검·조사 기록(`점검/`), 잠금 지문(`고정/`) |
| `baseline_tests/` | P1 기존 TC 13개와 시험 도구 사본. 비교군 '고정 TC 7개 기준선'(옛 'P1 TC만')에는 제품 TC 7개만 씀 |
| `issues/` | 사람이 승인한 이슈와 재현 스크립트 |
| `runs/` | 실행 기록(Git에 올리지 않음) |
| `../p3-sealed/` | 시험 문제판과 정답(탐색 쪽에서는 열지 않음) |

## 실행 방법

- **어디서**: 이 저장소 폴더에서 PowerShell로 실행합니다. 별도 서버나 실행 프로그램은 없습니다.
  - 제품(가상 중앙제어)은 HTML 파일 하나입니다.
  - 우리 탐색 프로그램(`hunter/`, Python)이 Playwright 브라우저(Chromium)로 그 파일을 직접 열어 누르고 읽습니다.
  - AI가 필요한 곳에서만 Claude Code(구독)를 부릅니다.
- **준비**: Python 3.10, `pip install -r requirements.txt`, `python -m playwright install chromium`, Claude Code 로그인(구독)
- **지금 되는 명령**

| 명령 | 하는 일 | AI 호출 |
|---|---|---|
| `python -m pytest -q tests` | 프로그램 자체 시험 | 없음 |
| `python -m hunter.make_rules` | 기준 정리관이 SRS로 규칙 카드 초안을 만듦 | 1~2회 |
| `python -m hunter.review_sheet` | 초안으로 사람 검토표(`rules/검토표.md`)를 만듦 | 없음 |
| `python -m hunter.run --target original` | 탐색 1회. 기본은 한 줄 흐름(정해진 차터 하나). `--target clean`은 고친 판, `--headed`는 브라우저를 보면서, `--no-ai`는 AI 없이 | 원인 분석관 결함마다 1회 |
| `python -m hunter.run --target clean --charters deep --budget 4000 --no-ai` | 비교군 '탐색 중 AI 미호출'(옛 'AI 없이', D-51): 조건 2개·3개 조합 → 비교 틀 묶음 → 남은 예산은 상태를 보며 무작위로 길게 누르기 | 없음 |
| `python -m hunter.run --target clean --charters systematic --budget 2000 --no-ai` | 옛 방식(조건 2개 조합까지만). 어려운 결함의 정의에 씀 | 없음 |
| `python -m hunter.run --target original --charters ai --budget 4000` | 비교군 '탐색 중 AI 호출'(옛 'AI 함께'): 공통 앞부분(조건 2개·3개 조합, 비교 틀) 뒤 탐색 설계관이 라운드마다 차터·관계·위험 가설을 냄(코드가 펼침), 끝에 의미 판정관·규칙 밖 검토 | 설계관 라운드마다 1회, 판정관 1~2회, 규칙 밖 검토 1회, 원인 분석관 새 결함마다 1회 |
| `python -m hunter.replay_check runs/R007` | 실행 기록을 브라우저 없이 감지기에 다시 대어 위반을 셈 | 없음 |
| `python -m hunter.approve C-R003-001 --decision 확정` | 사람이 확정한 후보를 `issues/`로 옮김 | 없음 |
| `python -m evaluation.bank build evaluation/dev_bank/DV-01` | 변형 명세로 결함 심은 판을 만들고 힌트 검사·관측 증명 | 없음 |
| `python -m evaluation.match runs/R008 evaluation/dev_bank/DV-01` | 실행의 이슈를 심은 결함과 원인으로 맞춤(결함 하나씩 되돌린 판, D-37) | 없음 |
| `python -m evaluation.golden collect runs/…` / `score` | 골든셋 후보·라벨표 만들기 / 의미 판정관 두 번 채점(순서 바꿈) | score만 2회 |
| `python -m evaluation.seal make` | 블라인드 출제 → `../p3-sealed/` 봉인 → 힌트 검사·관측 증명(내용은 찍지 않음, D-39) | 출제자 2회 |
| `python -m evaluation.seal extra` / `hard` | 유형표 밖 결함 더 출제 / 어려운 결함 출제('지금 방식으로 보이는' 결함은 반려, D-51) | 출제자 1회 |
| `python -m evaluation.hardness evaluation/dev_bank/DV-07` | 그 판의 결함이 지금 방식(조건 2개 조합)으로 보이는지 검사(어려운 결함의 정의) | 없음 |
| `python -m evaluation.review_sheet` | 시험 문제 검토표를 봉인 폴더 안에만 만듦(사람 전용) | 없음 |
| `python -m evaluation.make_clean_v2` / `python -m evaluation.check_v2` | 원본에서 확정한 결함을 모두 고친 **고친 판 v2**(`target/clean_v2/`)를 만듦 / 결함마다 '원본에서는 일어나고 v2에서는 안 일어남'을 직접 해 봄(D-54·D-56). `--target clean`은 v2, 옛 고친 판은 `clean_v1` | 없음 |
| `python -m hunter.input_model make` / `show` | AI가 요구사항으로 시험 축(조건 종류)을 뽑음 → 코드가 덮는 조합을 만듦(두 방식 공통 앞부분; v1 판은 축 3개씩, v2 판은 2개씩 — D-119) | make만 1회 |
| `python -m hunter.sheet runs/R024 runs/R025` | 원본 탐색 결과로 **시트 1** 재료를 만듦(자동 확정·이미 아는 결함·같은 질문 묶기·규칙과 두 길 비교의 어긋남) | 없음 |
| `python -m evaluation.seal build` / `refill --author-model claude-sonnet-5-5` | 시험 문제 명세를 v2 위에 다시 덧입힘(3방향 합치기) / v2로 옮기며 줄어든 몫만 다시 출제(수만 찍힘). `--author-model`로 출제 모델을 바꿈(출처 섞기) | refill만 출제자 1회 |
| `python -m evaluation.mutants make 40` / `tally evaluation/plans/변이.json` | v2에 흔한 실수 모양을 하나씩 넣은 자동 변이판 40개 / 변이 실행이 끝난 뒤 잡힌 수(연습용, 본 평가 점수 아님) | 없음 |
| `python -m evaluation.merge_bank [--count-only]` | 시험 문제 결함을 사본 몇 장으로 합침(같은 모양·가림이면 다음 사본, 순서 기록). `--count-only`는 같은 모양 겹침 수만. `--practice 폴더`는 연습 문제판으로 연습 사본(봉인 밖) | 없음 |
| `python -m evaluation.run_eval plan merged evaluation/plans/본평가_v2.json` | 본 평가 계획. v2 판(`docs/고정/분석계획_v2판.md`): 사본마다 'AI 호출' 3번 + 'AI 미호출' 1번 + 고친 판 두 방식 1번씩 = 4n + 2번(D-109). v1 판이면 옛 4n + 6번. `plan main …`은 옛 85번 계획, `plan mutants …`는 변이판 계획 | 없음 |
| `python -m evaluation.run_eval run evaluation/plans/본평가_v2.json --worker 1 [--retry-failed]` | 본 평가 실행기. 창 여러 개에서 `--worker 1·2·3`으로 띄우면 잠금 파일로 일을 나눠 가져감. 실패 규칙(분석 계획 v2 4절)으로 '실패'를 적고, `--retry-failed`는 한 번 실패한 일만 같은 씨앗으로 다시 | 계획대로 |
| `python -m evaluation.report evaluation/plans/본평가.json` | 결과표(다수결·정확 이항 구간·놓친 원인·사람에게 넘어간 것) | 없음 |
| `python -m evaluation.sheet2 evaluation/plans/본평가.json` | 본 평가 뒤 **시트 2**: 심은 결함과 안 맞은 신고·v2 신고·규칙 밖 의심·규칙 질문을 같은 질문끼리 묶고, '찾음' 맞춤 중 무작위 5개 점검 | 없음 |
| `python tools/version_diff.py runs/R024 runs/R028 원본 v2` | **실무용 두 버전 비교**: 같은 씨앗으로 돌린 두 버전의 기록에서 절차가 같은 차터만 단계별로 견주어 '새 버전에서 달라진 동작'만 모양별로 모음(변경 영향 분석·재검증 범위 정하기) | 없음 |
| `python tools/version_diff.py pin runs/R024_R028_비교.json 2 5 6` | 비교에서 '의도된 변경'으로 확인한 모양 번호를 **동작 고정 시험**(`tools/pinned/test_pin_…py`)으로 만듦. 예: 원본 → v2 고정 시험 4개는 v2에서 통과, 원본에서 실패 | 없음 |
| `python -m evaluation.freeze check docs/고정/엔진_20261129_7.json` | 잠근 탐색 프로그램이 바뀌지 않았는지 확인(본 평가 시작 때 자동으로도 확인) | 없음 |
| `탐색_실행.bat` 더블클릭 | 한 줄 흐름을 원본·브라우저 보기로 실행 | 없음(찾는 K-01은 이미 확정된 I-001이라 원인 분석을 다시 하지 않음) |

- 결과는 `runs/R001/`에 남습니다: `ledger.json`(실행 원장), `steps.jsonl`(단계 기록), `candidates/C-…/issue.md`(이슈 후보), `repro.py`(재현 스크립트)
- 사람이 승인한 이슈만 `issues/`로 옮깁니다.

## 기존 TC 실행

```powershell
cd baseline_tests
python -m pytest -q tests\test_controller.py
```

시험할 판은 환경변수 `VCCS_TARGET_HTML`로 바꿀 수 있습니다. 값이 없으면 `target/original`을 씁니다.

## AI 실행 방식

- Claude Code(구독) 헤드리스 실행(`claude.exe -p`)으로 돌리고, API 요금은 쓰지 않습니다.
- 실행할 때는 자식 프로세스 환경에서 `ANTHROPIC_API_KEY`를 지웁니다. 그 변수가 있으면 구독 대신 API 키로 청구되기 때문입니다.
- `--bare`는 쓰지 않습니다. 구독 로그인을 읽지 않기 때문입니다.
- 격리 옵션과 확인할 항목은 계획서 9-1절에 있습니다.
