@echo off
rem SPDX-License-Identifier: MPL-2.0
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch-dev.ps1" %*
if errorlevel 1 pause
