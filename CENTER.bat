@echo off
REM ---------------------------------------------------------------------------
REM  Re-centre. Double-click, sit the way you drive, hold still.
REM
REM  There are TWO centres in this chain and clearing one is not enough:
REM
REM    1. ours      - the tracker learns a resting pose and subtracts it
REM    2. opentrack - it takes whatever pose it sees the moment tracking
REM                   starts as its own zero
REM
REM  Measured 2026-08-04: with our side sending an exact zero, opentrack was
REM  still handing the game yaw -14, pitch -43, roll -21, because its zero had
REM  been captured while the phone was badly placed. Stop+Start on its tracking
REM  cleared it to 0.0 on all three axes.
REM
REM  Order matters. Ours first, so that opentrack's Start sees a corrected
REM  stream and centres on THAT.
REM
REM  Does not restart the opentrack APPLICATION - only its tracking. Restarting
REM  the app can drop a running game's TrackIR link and cost a game restart.
REM ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title Re-centre head tracking

where py >nul 2>&1 && (set PY=py) || (set PY=python)

echo.
echo   RE-CENTRE
echo   ---------
echo.
echo   1. Sit the way you sit when driving.
echo   2. Look STRAIGHT at the middle of the screen.
echo   3. Press a key, then hold still for about 10 seconds.
echo.
pause >nul

echo   [1/3] restarting the tracker and learning your resting pose...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*noir.py*' -and $_.Name -like 'python*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
timeout /t 2 /nobreak >nul
start "" /b %PY% -u noir.py --calib-sec 4 --stats-sec 30 > live.log 2>&1
timeout /t 9 /nobreak >nul

findstr /C:"neutral pose" live.log >nul
if errorlevel 1 (
  echo.
  echo   [X] The phone was not sending - no resting pose recorded.
  echo       Open Live Link Face and run this again.
  echo.
  pause
  exit /b 1
)
echo       ok:
findstr /C:"neutral pose" live.log

echo   [2/3] clearing opentrack's own centre...
powershell -NoProfile -File "%~dp0tools\recenter_opentrack.ps1"

echo   [3/3] checking...
echo.
%PY% -X utf8 steady_check.py

echo.
echo   Back to the game. This window can be closed.
pause
