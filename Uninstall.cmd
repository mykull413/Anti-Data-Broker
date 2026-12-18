@echo off
rem Double-click to uninstall Anti Data Broker from this folder: it stops the daily run, removes the desktop shortcut,
rem deletes the saved passwords and Thunderbird's link to this copy, and offers to delete your records too.
rem It asks before changing anything. Another copy of Anti Data Broker on this PC keeps its own setup.
setlocal
title Anti Data Broker uninstall
set "TOP=%~dp0"

set "APP=%TOP%app\"
if not exist "%APP%anti_data_broker.py" set "APP=%TOP%"
if not exist "%APP%anti_data_broker.py" goto missing

if exist "%TOP%python\python.exe" goto bundled
where py >nul 2>nul || goto missing
py -3 "%APP%anti_data_broker.py" install --uninstall
goto done

:bundled
"%TOP%python\python.exe" "%APP%anti_data_broker.py" install --uninstall

:done
echo.
pause
exit /b

:missing
echo.
echo The program files are missing from this folder, so there is nothing set up to undo from here.
echo To finish removing Anti Data Broker, delete this folder.
echo.
pause
exit /b 1
