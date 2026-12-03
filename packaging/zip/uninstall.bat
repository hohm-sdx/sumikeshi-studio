@echo off
rem Copyright (C) 2026 Hideki Ohmura
rem SPDX-License-Identifier: AGPL-3.0-only
rem Uninstall Sumikeshi Studio (see scripts\uninstall.ps1). No network access.
setlocal
rem Find Windows PowerShell with scripts\find_powershell.bat, as install.bat does. If none is found, stop. call reads
rem its line again, which doubles carets and expands percent signs in the folder name. So the path is put in a
rem variable, and call is given the variable with doubled percent signs, which call expands only once. The call ends
rem before PowerShell renames the installation folder.
set "SUMIKESHI_FINDER=%~dp0scripts\find_powershell.bat"
if not exist "%SUMIKESHI_FINDER%" goto finder_missing
call "%%SUMIKESHI_FINDER%%"
if not defined SUMIKESHI_POWERSHELL goto missing
rem If PowerShell could not run uninstall.ps1 (exit code 1, for example because the execution policy set by Group Policy
rem blocks it), show the script and the execution policies for the administrator and wait, as install.bat does. The
rem messages are set here, because after the goto below ends this batch file, only the rest of that line runs.
rem Read -NoWait (tests pass the answers as arguments and must not wait) and the code page of the console, which chooses the
rem language (932: Japanese). A batch file cannot read the language settings of the app.
rem chcp (and cmd below) are started from System32, not by name: cmd looks in the current folder first.
set "SUMIKESHI_NOWAIT="
for %%A in (%*) do if /i "%%~A"=="-NoWait" set "SUMIKESHI_NOWAIT=1"
set "SUMIKESHI_CHCP=-"
for /f "tokens=*" %%L in ('"%SystemRoot%\System32\chcp.com"') do set "SUMIKESHI_CHCP=%%L"
if not "%SUMIKESHI_CHCP:932=%"=="%SUMIKESHI_CHCP%" goto messages_ja
set "SUMIKESHI_STOPPED=Uninstallation stopped because PowerShell could not run this script:"
set "SUMIKESHI_ABOVE=The error from PowerShell is shown above. The execution policies on this PC are as follows:"
set "SUMIKESHI_SHOW=Show this window to the administrator of this PC."
set "SUMIKESHI_CLOSE=Press Enter to close."
goto run
:messages_ja
set "SUMIKESHI_STOPPED=PowerShell が次のスクリプトを実行できなかったため、アンインストールを中止しました。"
set "SUMIKESHI_ABOVE=PowerShell のエラーは、この上に出ています。この PC の実行ポリシーは、次のとおりです。"
set "SUMIKESHI_SHOW=この画面を、PC の管理者に見せてください。"
set "SUMIKESHI_CLOSE=Enter を押すと閉じます。"
:run
rem The goto ends this batch file before PowerShell renames and deletes its folder, so that cmd does not read the file
rem again afterwards (which prints "The system cannot find the path specified." and makes the exit code 1).
rem PowerShell and the check of its exit code are on the same line: %-variables on the line are expanded when the line is
rem read, before the goto. The messages are shown only for exit code 1, and cmd.exe /c exit 1 sets 1 again after them.
rem After the goto, cmd /c ends with the return value of the last command, not with the errorlevel. An if whose condition
rem is false returns 0, which would replace exit code 2 of PowerShell. So the if is put in parentheses, and the last
rem command starts cmd.exe with the errorlevel at that time: call expands %%errorlevel%% again when it runs, after
rem PowerShell (or the messages). Delayed expansion is not used, because it would remove "!" from the folder name.
rem The cd comes after the goto: setlocal also saves the current folder, and ending the batch file restores it.
(goto) 2>nul & cd /d "%TEMP%" & "%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\uninstall.ps1" %* & (if errorlevel 1 if not errorlevel 2 (echo. & echo %SUMIKESHI_STOPPED% & echo "%~dp0scripts\uninstall.ps1" & echo %SUMIKESHI_ABOVE% & "%SUMIKESHI_POWERSHELL%" -NoProfile -Command "Get-ExecutionPolicy -List" & echo %SUMIKESHI_SHOW% & (if not "%SUMIKESHI_NOWAIT%"=="1" set /p "SUMIKESHI_ENTER=%SUMIKESHI_CLOSE%") & "%SystemRoot%\System32\cmd.exe" /d /c exit 1)) & call "%SystemRoot%\System32\cmd.exe" /d /c exit %%errorlevel%%
:missing
echo Stopped because Windows PowerShell was not found.
echo Windows PowerShell が見つからないため、中止しました。
pause
exit /b 1
rem English first, as for the missing PowerShell above. The Japanese message is shown only when the code page of the
rem console is 932: one of its characters has a caret as its second byte, which other code pages read as a caret.
rem This part comes after the missing PowerShell, so that the goto to that label does not read the Japanese line.
:finder_missing
echo A file needed for uninstalling (scripts\find_powershell.bat) is missing. Reinstall Sumikeshi Studio, and then uninstall it again.
set "SUMIKESHI_CHCP=-"
for /f "tokens=*" %%L in ('"%SystemRoot%\System32\chcp.com"') do set "SUMIKESHI_CHCP=%%L"
if not "%SUMIKESHI_CHCP:932=%"=="%SUMIKESHI_CHCP%" goto finder_missing_ja
pause
exit /b 1
:finder_missing_ja
echo アンインストールに必要なファイル（scripts\find_powershell.bat）がありません。墨消しスタジオをインストールし直してから、もう一度アンインストールしてください。
pause
exit /b 1
