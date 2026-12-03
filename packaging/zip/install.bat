@echo off
rem Copyright (C) 2026 Hideki Ohmura
rem SPDX-License-Identifier: AGPL-3.0-only
rem Install or update Sumikeshi Studio (see scripts\install.ps1). No network access.
setlocal
rem Find Windows PowerShell with scripts\find_powershell.bat. If none is found, stop. call reads its line again, which
rem doubles carets and expands percent signs in the folder name. So the path is put in a variable, and call is given
rem the variable with doubled percent signs, which call expands only once.
set "SUMIKESHI_FINDER=%~dp0scripts\find_powershell.bat"
if not exist "%SUMIKESHI_FINDER%" goto finder_missing
call "%%SUMIKESHI_FINDER%%"
if not defined SUMIKESHI_POWERSHELL goto missing
rem install.ps1 extracts the app from app\app.zip into the installation folder. It does not move, change, or delete
rem this folder, so this batch file stays where it is while PowerShell runs. install.ps1 returns 0 when setup finished
rem and 2 when it ran and stopped; return that code.
"%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" -Source "%~dp0." %*
set "SUMIKESHI_CODE=%errorlevel%"
if "%SUMIKESHI_CODE%"=="0" exit /b 0
if "%SUMIKESHI_CODE%"=="2" exit /b 2
rem Any other code means that PowerShell could not run install.ps1, for example because the execution policy set by Group
rem Policy, which -ExecutionPolicy Bypass does not override, blocks it. Its error is already shown above. Show the script
rem and the execution policies for the administrator, and wait, so that the window does not close at once. The path is
rem quoted so that a folder name with special characters does not break the line.
rem Read -NoWait (tests pass the answers as arguments and must not wait) and the code page of the console, which chooses the
rem language (932: Japanese). A batch file cannot read the language settings of the app.
rem chcp is started from System32, not by name: cmd looks in the current folder first.
set "SUMIKESHI_NOWAIT="
for %%A in (%*) do if /i "%%~A"=="-NoWait" set "SUMIKESHI_NOWAIT=1"
set "SUMIKESHI_CHCP=-"
for /f "tokens=*" %%L in ('"%SystemRoot%\System32\chcp.com"') do set "SUMIKESHI_CHCP=%%L"
echo.
if not "%SUMIKESHI_CHCP:932=%"=="%SUMIKESHI_CHCP%" goto blocked_ja
echo Setup stopped because PowerShell could not run this script:
echo "%~dp0scripts\install.ps1"
echo The error from PowerShell is shown above. The execution policies on this PC are as follows:
"%SUMIKESHI_POWERSHELL%" -NoProfile -Command "Get-ExecutionPolicy -List"
echo Show this window to the administrator of this PC.
if not defined SUMIKESHI_NOWAIT set /p "SUMIKESHI_ENTER=Press Enter to close."
exit /b %SUMIKESHI_CODE%
:blocked_ja
echo PowerShell が次のスクリプトを実行できなかったため、インストールを中止しました。
echo "%~dp0scripts\install.ps1"
echo PowerShell のエラーは、この上に出ています。この PC の実行ポリシーは、次のとおりです。
"%SUMIKESHI_POWERSHELL%" -NoProfile -Command "Get-ExecutionPolicy -List"
echo この画面を、PC の管理者に見せてください。
if not defined SUMIKESHI_NOWAIT set /p "SUMIKESHI_ENTER=Enter を押すと閉じます。"
exit /b %SUMIKESHI_CODE%
rem English first, as for the missing PowerShell below.
:finder_missing
echo scripts\find_powershell.bat was not found in the package. Extract the whole ZIP again, and then run install.bat.
echo 配布用パッケージの scripts\find_powershell.bat が見つかりません。ZIP をもう一度すべて展開してから、install.bat を実行してください。
pause
exit /b 1
:missing
echo Stopped because Windows PowerShell was not found.
echo Windows PowerShell が見つからないため、中止しました。
pause
exit /b 1
