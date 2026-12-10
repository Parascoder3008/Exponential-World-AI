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
".venv\Scripts\python.exe" -m pip install -e ".[app,browser,ai]" || goto failed
".venv\Scripts\python.exe" -m playwright install chromium || goto failed

:model
if exist "models\bundle.joblib" goto menu
echo Training the model from the match data in this folder (under a minute)...
".venv\Scripts\ipl.exe" train || goto failed

rem ---- menu ------------------------------------------------------------------------
:menu
rem Started with "auto" (the Windows start-up entry): straight into auto mode, once.
if /i "%~1"=="auto" if not defined T20AUTO set "T20AUTO=1" & goto autorun
echo.
echo   T20 Trader
echo   1  Match day: pre-match card, then run the bot on a live match
echo   2  Dashboard: watch the bot's signals (opens in the browser)
echo   3  Predictor: type in a score, get win chances and fair odds
echo   4  Update: fetch the latest results and retrain
echo   5  Report: score the matches the bot has watched (forward test)
echo   6  Exit
echo   7  Claude key: add or change the API key and model for Claude's labels and reviews
echo   8  Auto: run every Big Bash match by itself, and start with Windows
echo   9  Auto off: stop starting with Windows
set CHOICE=
set /p CHOICE=Choose 1-9:
if "%CHOICE%"=="1" goto match
if "%CHOICE%"=="2" goto dashboard
if "%CHOICE%"=="3" goto predictor
if "%CHOICE%"=="4" goto update
if "%CHOICE%"=="5" goto report
if "%CHOICE%"=="6" exit /b 0
if "%CHOICE%"=="7" goto claude
if "%CHOICE%"=="8" goto auto
if "%CHOICE%"=="9" goto autooff
goto menu

:auto
rem A file in the Startup folder runs this launcher in auto mode at every Windows sign-in.
>"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\T20 Trader auto.cmd" echo @start "T20 Trader auto" /min cmd /c ""%~f0" auto"
echo Auto will start with Windows from now on (option 9 turns that off).
:autorun
title T20 Trader auto
".venv\Scripts\ipl.exe" auto
pause
goto menu

:autooff
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\T20 Trader auto.cmd" 2>nul
echo Auto no longer starts with Windows. Close its window to stop it now.
goto menu

:claude
".venv\Scripts\python.exe" -c "import anthropic" >nul 2>&1 || ".venv\Scripts\python.exe" -m pip install "anthropic>=1.1"
".venv\Scripts\ipl.exe" claude-key
pause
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
rem Takes the match from Cricbuzz (toss, ground, XIs) and the odds from the exchange page,
rem shows the pre-match card, then starts the bot. The PC is kept awake while it runs.
".venv\Scripts\ipl.exe" matchday
pause
goto menu

:failed
echo.
echo Setup did not finish. Check the internet connection and run this again.
pause
exit /b 1
