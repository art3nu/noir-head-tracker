@echo off
REM ---------------------------------------------------------------------------
REM  How steady is the tracking when you are NOT moving?
REM
REM  This is the number that decides whether a placement works. Calibration only
REM  removes a CONSTANT offset; it cannot fix a signal that wanders. If the head
REM  is still and the reading still swings by tens of degrees, the phone cannot
REM  see the face well enough, and no setting downstream will rescue it.
REM
REM  Sit normally, look at the screen, hold still, double-click, wait 10 s.
REM ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title Head tracking - steadiness check

where py >nul 2>&1 && (set PY=py) || (set PY=python)

echo.
echo   STEADINESS CHECK
echo   ----------------
echo.
echo   Sit as you would to drive. Look at the middle of the screen.
echo   Press a key, then HOLD STILL for ten seconds.
echo.
pause >nul
echo   Measuring...
echo.

%PY% -X utf8 steady_check.py

echo.
pause
