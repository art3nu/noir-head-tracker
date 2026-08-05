@echo off
REM ---------------------------------------------------------------------------
REM  Install: checks what is missing, then puts four shortcuts on the Desktop.
REM
REM  Needs no administrator rights and installs nothing system-wide. Everything
REM  it makes is a shortcut you can delete.
REM ---------------------------------------------------------------------------
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title NoIR - install

echo.
echo   noir-head-tracker - install
echo   ===========================
echo.

set MISSING=0

REM -- Python ----------------------------------------------------------------
where py >nul 2>&1
if errorlevel 1 (
  where python >nul 2>&1
  if errorlevel 1 (
    echo   [X] Python is not installed.
    echo       Get 3.10-3.12 from python.org and TICK "Add python.exe to PATH".
    set MISSING=1
  ) else ( set PY=python & echo   [ok] Python )
) else ( set PY=py & echo   [ok] Python )

REM -- opentrack -------------------------------------------------------------
set OT=
if exist "D:\Tools\opentrack\opentrack.exe" set OT=D:\Tools\opentrack\opentrack.exe
if exist "%ProgramFiles%\opentrack\opentrack.exe" set OT=%ProgramFiles%\opentrack\opentrack.exe
if exist "%ProgramFiles(x86)%\opentrack\opentrack.exe" set OT=%ProgramFiles(x86)%\opentrack\opentrack.exe
if "!OT!"=="" (
  echo   [X] opentrack not found.
  echo       https://github.com/opentrack/opentrack/releases
  echo       Portable works and needs no admin rights: unpack it anywhere.
  set MISSING=1
) else (
  echo   [ok] opentrack   !OT!
)

REM -- the phone app ---------------------------------------------------------
echo   [ ?] Live Link Face on the phone - free, from Epic Games:
echo          iPhone X or newer, or Android on Snapdragon 8 Gen 1+
echo          Capture Mode must be ARKit

if "!MISSING!"=="1" (
  echo.
  echo   Install what is marked [X] above, then run this again.
  echo.
  pause
  exit /b 1
)

REM -- self-test before promising anything ------------------------------------
echo.
echo   checking the tracker itself...
%PY% -X utf8 noir.py --selftest >nul 2>&1
if errorlevel 1 (
  echo   [X] the self-test failed - something is wrong with this copy
  pause
  exit /b 1
)
echo   [ok] self-test passed

REM -- shortcuts -------------------------------------------------------------
echo.
echo   putting shortcuts on the Desktop...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make_shortcuts.ps1" "%~dp0"
if errorlevel 1 (
  echo   [X] could not create shortcuts
  pause
  exit /b 1
)

echo.
echo   ===========================================================
echo    Done. Start with  "Head tracking - SETUP"  on the Desktop.
echo.
echo    It checks where your phone is placed BEFORE anything else,
echo    because that is what breaks first and no later setting can
echo    make up for it.
echo   ===========================================================
echo.
pause
