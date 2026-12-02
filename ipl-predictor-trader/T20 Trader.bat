@echo off
rem T20 Trader: double-click to run. Copy this whole folder to any Windows PC; the first
rem run on each PC installs what it needs (Python, the libraries, a browser, the model).
rem Needs internet. Uses no AI service: the model is a file in this folder.
setlocal
cd /d "%~dp0"
title T20 Trader

rem ---- setup: skipped when this PC already has a working install -------------------
".venv\Scripts\python.exe" -c "import iplquant, playwright, streamlit" >nul 2>&1
if not errorlevel 1 goto model

echo First run on this computer: installing (5-10 minutes, about 1.5 GB)...
set PY=python
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto venv
set PY=py -3
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto venv
echo Python is not installed. Installing Python 3.12...
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
echo.
echo Python is installed. Close this window and double-click "T20 Trader.bat" again.
echo (If the line above shows an error instead, install Python from https://www.python.org/downloads/
echo  with "Add python.exe to PATH" ticked, then run this again.)
pause
exit /b 1

:venv
rem A .venv copied from another PC does not work here, so it is rebuilt.
if exist .venv rmdir /s /q .venv
%PY% -m venv .venv || goto failed
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -e ".[app,browser]" || goto failed
".venv\Scripts\python.exe" -m playwright install chromium || goto failed

:model
if exist "models\bundle.joblib" goto menu
echo Training the model from the match data in this folder (under a minute)...
".venv\Scripts\ipl.exe" train || goto failed

rem ---- menu ------------------------------------------------------------------------
:menu
echo.
echo   T20 Trader
echo   1  Match day: run the bot on a live match
echo   2  Dashboard: watch the bot's signals (opens in the browser)
echo   3  Predictor: type in a score, get win chances and fair odds
echo   4  Update: fetch the latest results and retrain
echo   5  Report: score the matches the bot has watched (forward test)
echo   6  Exit
set CHOICE=
set /p CHOICE=Choose 1-6:
if "%CHOICE%"=="1" goto match
if "%CHOICE%"=="2" goto dashboard
if "%CHOICE%"=="3" goto predictor
if "%CHOICE%"=="4" goto update
if "%CHOICE%"=="5" goto report
if "%CHOICE%"=="6" exit /b 0
goto menu

:update
".venv\Scripts\ipl.exe" refresh
goto menu

:report
".venv\Scripts\ipl.exe" forward
pause
goto menu

:dashboard
start "T20 dashboard" cmd /k ""%~dp0.venv\Scripts\ipl.exe" dashboard"
echo When the new window says it is serving, open http://127.0.0.1:8800
goto menu

:predictor
start "T20 predictor" cmd /k ""%~dp0.venv\Scripts\python.exe" -m streamlit run app.py --server.headless false --browser.gatherUsageStats false"
goto menu

:match
echo.
echo Team names as in the data, e.g. Perth Scorchers, Sydney Sixers, Desert Vipers.
set BAT=
set BOWL=
set VENUE=
set LEAGUE=
set PAR=
set MODE=paper
set EXTRA=
set /p BAT=Team batting FIRST:
set /p BOWL=Team bowling first:
set /p VENUE=Ground (e.g. Perth Stadium):
set /p LEAGUE=League code (bbl, ilt, sat, ipl, psl ...):
set /p PAR=First-innings runs line at the toss (Enter to use the ground's history):
set /p MODE=Mode: paper (log only), advise (you click), execute (bot clicks) [paper]:
if not "%PAR%"=="" set EXTRA=--par %PAR%
if not "%LEAGUE%"=="" set EXTRA=%EXTRA% --league %LEAGUE%
if /i not "%MODE%"=="execute" goto run
echo.
echo EXECUTE places bets on whatever account the browser is logged into.
set SURE=
set /p SURE=Type PLACE BETS to go on:
if not "%SURE%"=="PLACE BETS" echo Not confirmed. & goto menu
set EXTRA=%EXTRA% --yes-place-bets

:run
echo.
echo A browser window opens. Log in (or click Demo login), open the match, then press Enter here.
echo Keep that window open and visible: the scoreboard does not load in a hidden browser.
echo The PC is kept awake while the bot runs. To stop: Ctrl+C, or create a file named STOP here.
".venv\Scripts\ipl.exe" bot --site probet247.json --mode %MODE% --record ticks.csv ^
  --batting-first "%BAT%" --bowling-first "%BOWL%" --venue "%VENUE%" %EXTRA%
pause
goto menu

:failed
echo.
echo Setup did not finish. Check the internet connection and run this again.
pause
exit /b 1
