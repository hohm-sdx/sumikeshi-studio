@echo off
rem Copyright (C) 2026 Hideki Ohmura
rem SPDX-License-Identifier: AGPL-3.0-only
rem Install or update Sumikeshi Studio (see scripts\install.ps1). No network access.
setlocal
rem Use Windows PowerShell in its fixed place. If it is not there, look for powershell.exe only in the folders of PATH
rem (not in the current folder, so that a powershell.exe placed there does not run). If neither is found, stop.
set "SUMIKESHI_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%SUMIKESHI_POWERSHELL%" for %%P in (powershell.exe) do set "SUMIKESHI_POWERSHELL=%%~$PATH:P"
if not defined SUMIKESHI_POWERSHELL goto missing
rem install.ps1 extracts the tool from app\app.zip into the installation folder. It does not move, change, or delete
rem this folder, so this batch file stays where it is while PowerShell runs. Return the exit code of PowerShell.
"%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" -Source "%~dp0." %*
exit /b %errorlevel%
:missing
echo Stopped because Windows PowerShell was not found.
echo Windows PowerShell Ç™å©Ç¬Ç©ÇÁÇ»Ç¢ÇΩÇﬂÅAíÜé~ÇµÇ‹ÇµÇΩÅB
pause
exit /b 1
