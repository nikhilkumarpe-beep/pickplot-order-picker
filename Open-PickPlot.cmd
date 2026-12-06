@echo off
powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-PickPlot.ps1" -SetupDemo %*
if errorlevel 1 pause
