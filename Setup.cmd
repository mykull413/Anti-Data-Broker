@echo off
rem Double-click to set up Anti Data Broker: your details, how it reaches your email, the daily run and a desktop shortcut.
rem It installs right here: the program and your records stay in this folder. "Setup.cmd remove" undoes the setup;
rem "Setup.cmd readers add you@example.com" reads one more of your addresses; "Setup.cmd mailbox" shows or changes
rem how each address is reached; "Setup.cmd tbtest" tests sending through Thunderbird.
setlocal
title Anti Data Broker setup
set "TOP=%~dp0"
set "ARGS=%*"
set "CMD=install"
if /i "%~1"=="remove" set "ARGS=--remove"
if /i "%~1"=="readers" set "CMD="
if /i "%~1"=="tbtest" set "CMD="
if /i "%~1"=="mailbox" set "CMD="

rem Run from inside the zip, Windows puts the files in a temporary folder it empties later: stop before anything is saved there.
if not "%TOP:\Temp\=%"=="%TOP%" goto zipped
if not "%TOP:.zip\=%"=="%TOP%" goto zipped

set "APP=%TOP%app\"
if not exist "%APP%anti_data_broker.py" set "APP=%TOP%"
if not exist "%APP%anti_data_broker.py" goto zipped

if exist "%TOP%python\python.exe" goto bundled
where py >nul 2>nul || goto nopython
py -3 "%APP%anti_data_broker.py" %CMD% %ARGS%
goto done

:bundled
"%TOP%python\python.exe" "%APP%anti_data_broker.py" %CMD% %ARGS%

:done
echo.
pause
exit /b

:zipped
echo.
echo Setup is running from inside the zip file, so nothing it saved would last.
echo.
echo   1. Close this window.
echo   2. Right-click the zip file and choose "Extract All".
echo   3. Move the AntiDataBroker folder where you want to keep it (Documents is a good place).
echo   4. Open that folder and double-click Setup.cmd.
echo.
pause
exit /b 1

:nopython
echo.
echo The python folder that comes with Anti Data Broker is missing from this folder.
echo Extract the whole zip again, or install Python 3 from https://www.python.org/downloads/ and run Setup.cmd again.
echo.
pause
exit /b 1
