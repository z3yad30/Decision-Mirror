@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion

REM ==========================================================================
REM  run-eval.bat  -  extraction v2.2 evaluation, one double-click.
REM
REM  ما بيعملش أي حاجة في نسختك الأصلية. بياخد clone نظيف للبرانش في فولدر
REM  مؤقت تحت %TEMP%\dm-eval، بينسخ .env بتاعك عليه، بيشغّل الـextraction
REM  للـdev والـheldout لحد RUN COMPLETE، بعدها evaluate_run و
REM  build_task4_report، وفي الآخر بيضغط النتائج في zip على الـDesktop.
REM
REM  This never touches C:\Users\Royal\Projects\Decision-Mirror. It clones the
REM  branch into %TEMP%\dm-eval, copies your .env there, runs the extraction
REM  until each split prints RUN COMPLETE, evaluates both runs, and zips the
REM  results to your Desktop.
REM
REM  آخر سطر بيطلع يا DONE مع مسار الـzip، يا FAILED مع السبب.
REM  The last line is either DONE with the zip path, or FAILED with the reason.
REM ==========================================================================

REM ---- settings you can change ---------------------------------------------
set "REPO_URL=https://github.com/z3yad30/Decision-Mirror.git"
set "BRANCH=zeyad-t04-extraction-v2-2"
set "SRC_REPO=C:\Users\Royal\Projects\Decision-Mirror"
set "WORK=%TEMP%\dm-eval"
set "PROMPT_VERSION=v2.2"
set "MODEL=openai/gpt-oss-120b"
set "MAX_TRIES=40"
set "WAIT_SECONDS=900"

REM ---- derived paths -------------------------------------------------------
set "LOG_DIR=%WORK%\eval-logs"
set "DEV_RUN_ID=%PROMPT_VERSION%__openai-gpt-oss-120b__all-dev__5825600d"
set "HELDOUT_RUN_ID=%PROMPT_VERSION%__openai-gpt-oss-120b__all-heldout__5825600d"
set "OLD_DEV_RUN_ID=v2.0__openai-gpt-oss-120b__all-dev__5825600d"
set "DESKTOP=%USERPROFILE%\Desktop"
if not exist "%DESKTOP%" if exist "%USERPROFILE%\OneDrive\Desktop" set "DESKTOP=%USERPROFILE%\OneDrive\Desktop"
set "ZIP=%DESKTOP%\dm-eval-results.zip"

echo ==========================================================
echo  Decision Mirror - extraction %PROMPT_VERSION% evaluation
echo  Branch : %BRANCH%
echo  Work   : %WORK%
echo  Zip    : %ZIP%
echo ==========================================================
echo.

REM ---- 1. tools and inputs ------------------------------------------------
where git >nul 2>&1
if errorlevel 1 call :fail "git is not on PATH. Install Git for Windows, then run this file again."

if not exist "%SRC_REPO%\.env" call :fail ".env not found at %SRC_REPO%\.env . Put your .env (with GROQ_API_KEY) in your project folder, or edit SRC_REPO at the top of this file."

set "PY=python"
if exist "%SRC_REPO%\.venv\Scripts\python.exe" set "PY=%SRC_REPO%\.venv\Scripts\python.exe"
echo Using Python: %PY%
"%PY%" --version >nul 2>&1
if errorlevel 1 call :fail "Python not found (%PY%). Activate or install your venv, or edit PY at the top of this file."
echo.

REM ---- 2. clean clone in %TEMP% -------------------------------------------
if exist "%WORK%" (
  echo Removing the previous %WORK% ...
  rmdir /s /q "%WORK%" >nul 2>&1
  if exist "%WORK%" call :fail "could not delete %WORK% . Close any window using it and run this file again."
)
echo Cloning %BRANCH% ...
git clone --depth 1 --branch "%BRANCH%" "%REPO_URL%" "%WORK%"
if errorlevel 1 call :fail "git clone failed. Check the internet connection and that the branch %BRANCH% exists."
if not exist "%WORK%\scripts\run_extraction.py" call :fail "clone finished but %WORK%\scripts\run_extraction.py is missing."

mkdir "%LOG_DIR%" >nul 2>&1
copy /y "%SRC_REPO%\.env" "%WORK%\.env" >nul
if errorlevel 1 call :fail "could not copy .env into %WORK% ."
echo Copied .env from %SRC_REPO%.
cd /d "%WORK%"
echo.

REM ---- 3+4. extraction, dev then heldout ----------------------------------
call :run_split dev
if not "%ERRORLEVEL%"=="0" goto :eof
call :run_split heldout
if not "%ERRORLEVEL%"=="0" goto :eof

REM ---- 5. evaluate, compare with v2.0, rebuild the report -----------------
REM  لو اسم الـrun-id مختلف لأي سبب، ناخد آخر فولدر اتعمل فعلاً.
if not exist "evaluation\runs\%DEV_RUN_ID%\manifest.json" (
  for /d %%D in ("evaluation\runs\v2.2__*__all-dev__*") do set "DEV_RUN_ID=%%~nxD"
)
if not exist "evaluation\runs\%DEV_RUN_ID%\manifest.json" call :fail "no dev run folder found under %WORK%\evaluation\runs ."
if not exist "evaluation\runs\%HELDOUT_RUN_ID%\manifest.json" (
  for /d %%D in ("evaluation\runs\v2.2__*__all-heldout__*") do set "HELDOUT_RUN_ID=%%~nxD"
)
if not exist "evaluation\runs\%HELDOUT_RUN_ID%\manifest.json" call :fail "no held-out run folder found under %WORK%\evaluation\runs ."

echo.
echo Evaluating %DEV_RUN_ID% ...
"%PY%" scripts\evaluate_run.py --run-id "%DEV_RUN_ID%"
if errorlevel 1 call :fail "evaluate_run.py failed on %DEV_RUN_ID% ."

echo Evaluating %HELDOUT_RUN_ID% ...
"%PY%" scripts\evaluate_run.py --run-id "%HELDOUT_RUN_ID%"
if errorlevel 1 call :fail "evaluate_run.py failed on %HELDOUT_RUN_ID% ."

echo Comparing %OLD_DEV_RUN_ID% with %DEV_RUN_ID% ...
"%PY%" scripts\compare_runs.py "%OLD_DEV_RUN_ID%" "%DEV_RUN_ID%"
if errorlevel 1 echo [WARN] compare_runs.py failed - the numbers are still in evaluation\results.

echo Rebuilding the Task 4 report (v2.0 numbers; v2.2 is not in it) ...
"%PY%" scripts\build_task4_report.py
if errorlevel 1 echo [WARN] build_task4_report.py failed - the evaluation results are still saved.

REM ---- 6. zip the results -------------------------------------------------
echo.
if not exist "%WORK%\evaluation\comparisons" mkdir "%WORK%\evaluation\comparisons" >nul 2>&1
echo Zipping results ...
if exist "%ZIP%" del /q "%ZIP%" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path '%WORK%\evaluation\results','%WORK%\evaluation\runs','%WORK%\evaluation\comparisons' -DestinationPath '%ZIP%' -Force"
if errorlevel 1 call :fail "Compress-Archive failed. The results are still in %WORK%\evaluation ."
if not exist "%ZIP%" call :fail "the zip was not created. The results are still in %WORK%\evaluation ."

echo.
echo Results folder : %WORK%\evaluation
echo Metrics        : %WORK%\evaluation\results\%DEV_RUN_ID%\metrics.json
echo Metrics        : %WORK%\evaluation\results\%HELDOUT_RUN_ID%\metrics.json
echo.
echo DONE - %ZIP%
echo DONE - %ZIP%
echo.
pause
exit /b 0


REM ==========================================================================
REM  :run_split  -  run one split until it prints RUN COMPLETE.
REM  بيعيد المحاولة لوحده لو الـAPI رجّع كود 3 (نهاية الكوتا).
REM ==========================================================================
:run_split
set "SPLIT=%~1"
set /a TRIES=0
:split_loop
set /a TRIES+=1
if !TRIES! GTR %MAX_TRIES% call :fail "gave up on %SPLIT% after %MAX_TRIES% attempts. Last log: %LOG_DIR%\%SPLIT%.log"
echo.
echo [%SPLIT%] extraction attempt !TRIES! of %MAX_TRIES% ...
"%PY%" scripts\run_extraction.py --prompt %PROMPT_VERSION% --model %MODEL% --set all --split %SPLIT% > "%LOG_DIR%\%SPLIT%.log" 2>&1
set "RC=%ERRORLEVEL%"
type "%LOG_DIR%\%SPLIT%.log"

if "%RC%"=="3" (
  echo.
  echo [WAIT] quota reached on %SPLIT% - waiting %WAIT_SECONDS% seconds, then retrying.
  echo [WAIT] الكوتا خلصت - هستنى %WAIT_SECONDS% ثانية وبعدها نكمل من نفس المكان.
  timeout /t %WAIT_SECONDS% /nobreak >nul 2>&1
  goto split_loop
)
if not "%RC%"=="0" call :fail "run_extraction returned %RC% on %SPLIT% . See %LOG_DIR%\%SPLIT%.log"

findstr /C:"RUN COMPLETE" "%LOG_DIR%\%SPLIT%.log" >nul
if errorlevel 1 (
  if !TRIES! LSS %MAX_TRIES% (
    echo [%SPLIT%] not finished yet - running the same command again.
    goto split_loop
  )
  call :fail "no RUN COMPLETE for %SPLIT% after %MAX_TRIES% attempts. See %LOG_DIR%\%SPLIT%.log"
)
echo [OK] %SPLIT% extraction finished.
exit /b 0


REM ==========================================================================
REM  :fail  -  print the reason and stop.
REM ==========================================================================
:fail
set "FAIL_MSG=%~1"
goto fail_final

:fail_final
echo.
echo FAILED - %FAIL_MSG%
echo FAILED - %FAIL_MSG%
echo.
pause
exit /b 1
