@echo off
rem Double-click to set up Anti Data Broker: your details, the app password, the daily run and a desktop shortcut.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\setup.ps1"
pause
