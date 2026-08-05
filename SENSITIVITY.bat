@echo off
REM ---------------------------------------------------------------------------
REM  Pick how far the camera swings for a given head turn.
REM
REM  A monitor is not a windscreen: you cannot turn 90 degrees and still read
REM  the screen. So a small real turn has to become a large in-game one.
REM
REM  Two knobs:
REM    gain - how much further the camera goes than your head
REM    expo - WHERE that gain lives. Above 1 keeps the centre calm and saves
REM           the reach for big turns. That matters: the tracking wanders a
REM           few degrees even when you sit still, and a hot centre turns that
REM           wander into a twitching camera.
REM ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title Head tracking sensitivity

where py >nul 2>&1 && (set PY=py) || (set PY=python)

:menu
cls
echo.
echo   SENSITIVITY
echo   -----------
echo.
echo     A 20 deg head turn becomes:
echo.
echo     1  gain 1     20 deg  - camera follows your head exactly
echo     2  gain 1.5   30 deg  - a little more reach
echo     3  gain 2     40 deg  - mirrors and the near pillar
echo     4  gain 3     60 deg  - far enough to look out a side window
echo     5  gain 4     80 deg  - a lot; small monitors only
echo     6  custom
echo     0  quit
echo.
echo     Climb ONE step at a time and drive between them. Nobody can pick
echo     this from a table - it depends on your monitor, how far away you
echo     sit and how far you turn your head before the phone loses your face.
echo.
set /p pick=  choose:

REM  expo stays 1 - linear - for every preset.
REM
REM  It used to be 1.5 on everything above "none", which put the gain at the
REM  edges and left the centre soft. Driven, that reads as not smooth: sluggish
REM  where you spend most of your time, then a rush at the end. Anyone who
REM  actually wants a calm centre can set it under custom and feel the
REM  difference themselves.
if "%pick%"=="1" (set G=1   & set E=1 & goto run)
if "%pick%"=="2" (set G=1.5 & set E=1 & goto run)
if "%pick%"=="3" (set G=2   & set E=1 & goto run)
if "%pick%"=="4" (set G=3   & set E=1 & goto run)
if "%pick%"=="5" (set G=4   & set E=1 & goto run)
if "%pick%"=="6" goto custom
if "%pick%"=="0" exit /b 0
goto menu

:custom
echo.
set /p G=  gain (1 = none, 2-3 typical):
set /p E=  expo (1 = even and smooth, above 1 softens the centre):
goto run

:run
echo.
echo   Sit as you drive, look at the middle of the screen,
echo   press a key and HOLD STILL for a few seconds.
echo.
pause >nul

powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*noir.py*' -and $_.Name -like 'python*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
timeout /t 2 /nobreak >nul
REM  --save writes settings.json, so START.bat and CENTER.bat pick this up too.
REM  Without it each launcher passed its own subset of flags and quietly undid
REM  the others: re-centring reset the sensitivity to 1, and nothing at all
REM  survived a reboot. Only gain and expo are named here - pitch-gain,
REM  pitch-down and deadzone now come from the saved file instead of being
REM  dropped on the floor.
start "" /b %PY% -u noir.py --calib-sec 4 --stats-sec 30 --gain %G% --expo %E% --save > live.log 2>&1
timeout /t 9 /nobreak >nul

findstr /C:"neutral pose" live.log >nul
if errorlevel 1 (
  echo   [X] the phone was not sending - open Live Link Face and try again
  pause
  exit /b 1
)
powershell -NoProfile -File "%~dp0tools\recenter_opentrack.ps1"
echo.
echo   Running with gain %G%, expo %E%. Go and try it in the game.
echo   Not right? Run this again and pick another line.
echo.
pause
