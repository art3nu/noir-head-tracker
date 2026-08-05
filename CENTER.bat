@echo off
REM ---------------------------------------------------------------------------
REM  Re-centre. Double-click this while sitting the way you actually sit.
REM
REM  The tracker learns a resting pose in its first seconds. If you were not in
REM  your driving position then - leaning over the keyboard, or the phone got
REM  moved - the game camera rests wherever you happened to be looking, and no
REM  amount of turning your head fixes it.
REM
REM  Deliberately does NOT touch opentrack: once a game has attached to
REM  opentrack's TrackIR interface, restarting opentrack can drop that link and
REM  cost you a game restart too. This only cycles our own tracker.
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
echo   3. Press a key, then hold still for 4 seconds.
echo.
pause >nul

powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*noir.py*' -and $_.Name -like 'python*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
timeout /t 2 /nobreak >nul

echo   Hold still...
start "" /b %PY% -u noir.py --calib-sec 4 --stats-sec 30 > live.log 2>&1
timeout /t 9 /nobreak >nul

findstr /C:"neutral pose" live.log >nul
if errorlevel 1 (
  echo.
  echo   [!] No neutral pose recorded - the phone was not sending.
  echo       Open Live Link Face and run this again.
) else (
  echo.
  echo   Done. New centre:
  findstr /C:"neutral pose" live.log
)
echo.
echo   Back to the game. This window can be closed.
timeout /t 6 /nobreak >nul
