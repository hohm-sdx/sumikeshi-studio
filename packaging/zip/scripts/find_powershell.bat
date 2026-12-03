@echo off
rem Copyright (C) 2026 Hideki Ohmura
rem SPDX-License-Identifier: AGPL-3.0-only
rem Set SUMIKESHI_POWERSHELL to the Windows PowerShell that the batch files run, or clear it when none is found.
rem The batch files run this file with call. It has no setlocal, so that the variable stays set in the batch file
rem that called it.
rem Use Windows PowerShell in its fixed place. Sysnative is there only for 32-bit programs on 64-bit Windows, and
rem gives the 64-bit System32 (from a 32-bit program, System32 gives the 32-bit PowerShell, which sees Program Files
rem (x86) as Program Files). If neither is there, look for powershell.exe only in the folders of PATH (not in the
rem current folder, so that a powershell.exe placed there does not run).
set "SUMIKESHI_POWERSHELL=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%SUMIKESHI_POWERSHELL%" set "SUMIKESHI_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%SUMIKESHI_POWERSHELL%" for %%P in (powershell.exe) do set "SUMIKESHI_POWERSHELL=%%~$PATH:P"
