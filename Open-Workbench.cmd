@echo off
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0web\start-workbench.ps1" -Open
if errorlevel 1 pause
