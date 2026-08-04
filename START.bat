@echo off
REM ---------------------------------------------------------------------------
REM  NoIR - head tracking for games. Double-click this.
REM
REM  The one thing that actually goes wrong here is the port. Live Link Face
REM  sends to UDP 11111 and only ONE program can listen on it, so if the avatar
REM  bridge is already running this would sit there receiving nothing and look
REM  broken. Checked up front, in plain words, instead.
REM ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title NoIR - head tracking

echo.
echo   NoIR - turns your iPhone into a head tracker for games
echo   ------------------------------------------------------
echo.

REM -- is python here at all? -------------------------------------------------
where py >nul 2>&1
if errorlevel 1 (
  where python >nul 2>&1
  if errorlevel 1 (
    echo   [X] Python not found.
    echo       Install Python 3.12 from python.org and TICK "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
  )
  set PY=python
) else (
  set PY=py
)

REM -- is UDP 11111 already taken? --------------------------------------------
netstat -ano -p UDP | findstr /C:":11111 " >nul
if not errorlevel 1 (
  echo   [!] Something already holds UDP port 11111.
  echo.
  echo       That is almost certainly the AVATAR BRIDGE. The phone can only be
  echo       heard by one program at a time, so close that window first:
  echo       look for a console window running llf_bridge.py and close it.
  echo.
  echo       Press a key once it is closed, or close this window to give up.
  echo.
  pause
  netstat -ano -p UDP | findstr /C:":11111 " >nul
  if not errorlevel 1 (
    echo   [X] Port 11111 is STILL taken. Nothing was started.
    echo.
    pause
    exit /b 1
  )
)

echo   Sit up straight for the first 3 seconds - that is the calibration.
echo   Then open opentrack and press Start.
echo.
echo   Close this window to stop tracking.
echo.

%PY% noir.py --calib-sec 3 --stats-sec 20
echo.
echo   Tracking stopped.
pause
