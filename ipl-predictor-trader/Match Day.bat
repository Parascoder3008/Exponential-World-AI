@echo off
rem Double-click at the toss. Asks for the match, then runs the bot on probet247 in a
rem browser window. Close this window or create a file named STOP here to stop it.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\ipl.exe" (echo Run "IPL Predictor.bat" once first to set up. & pause & exit /b 1)

set /p REFRESH=Fetch the latest results and retrain first (about a minute)? [y/N]
if /i "%REFRESH%"=="y" ".venv\Scripts\ipl.exe" refresh

echo.
echo Team names as in the data, e.g. Perth Scorchers, Sydney Sixers, Desert Vipers.
set /p BAT=Team batting FIRST:
set /p BOWL=Team bowling first:
set /p VENUE=Ground (e.g. Perth Stadium):
set /p LEAGUE=League code (bbl, ilt, sat, ipl, psl ...):
set /p PAR=First-innings runs line at the toss (Enter to use the ground's history):
set MODE=paper
set /p MODE=Mode: paper (log only), advise (you click), execute (bot clicks) [paper]:

set EXTRA=
if not "%PAR%"=="" set EXTRA=--par %PAR%
if /i "%MODE%"=="execute" (
  echo.
  echo EXECUTE places bets on whatever account the browser is logged into.
  set /p SURE=Type PLACE BETS to go on:
)
if /i "%MODE%"=="execute" (
  if not "%SURE%"=="PLACE BETS" (echo Not confirmed. & pause & exit /b 1)
  set EXTRA=%EXTRA% --yes-place-bets
)

echo.
echo A browser window opens. Log in (or click Demo login), open the match, then press Enter here.
echo Keep the window visible: the scoreboard does not load in a hidden browser.
".venv\Scripts\ipl.exe" bot --site probet247.json --mode %MODE% --record ticks.csv --league %LEAGUE% ^
  --batting-first "%BAT%" --bowling-first "%BOWL%" --venue "%VENUE%" %EXTRA%
pause
