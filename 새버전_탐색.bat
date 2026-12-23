@echo off
chcp 65001 > nul
cd /d "%~dp0"
rem 실무용: 새 버전 HTML 파일을 AI 없이 한 번 돌립니다(약 40~60분).
rem 쓰는 법: 새버전_탐색.bat  HTML파일경로  [씨앗(기본 1)]  [동작 수(기본 7000)]
if "%~1"=="" (
  echo 사용법: 새버전_탐색.bat  HTML파일경로  [씨앗]  [동작 수]
  pause
  exit /b 1
)
set SEED=%~2
if "%SEED%"=="" set SEED=1
set BUDGET=%~3
if "%BUDGET%"=="" set BUDGET=7000
echo 새 버전 탐색: %~1  씨앗 %SEED%  동작 %BUDGET%  AI 없이
python -m hunter.run --target "%~1" --charters deep --budget %BUDGET% --no-ai --seed %SEED%
echo.
echo 결과: runs 폴더 아래 가장 최근 폴더의 보고서.html 과 요약.txt 를 여세요.
echo 앞 버전과 견주기: python tools\version_diff.py runs\앞실행 runs\새실행 앞버전 새버전
pause
