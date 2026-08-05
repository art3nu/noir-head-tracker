@echo off
REM ---------------------------------------------------------------------------
REM  Guided setup. Run this first, and again any time you move the phone.
REM
REM  Placement is checked BEFORE anything else and the wizard refuses to go on
REM  if it is bad. That is deliberate: calibration removes a constant offset,
REM  and a badly placed phone produces a moving one. The symptom looks the same
REM  from the driver's seat, so people re-centre forever and never fix it.
REM ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title Head tracking - setup
where py >nul 2>&1 && (set PY=py) || (set PY=python)
%PY% -X utf8 setup_wizard.py
echo.
pause
