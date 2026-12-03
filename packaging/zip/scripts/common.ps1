# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
# 墨消しスタジオ（Sumikeshi Studio）のインストールとアンインストールのスクリプト（install.ps1・uninstall.ps1）が、始めに
# ドットソースで読み込む共通の処理。どちらのスクリプトとも同じ scripts\ に置く（配布用パッケージの外と、導入先）。
# 読み込んだスクリプトの変数 $Lang（文の言語。Get-Language で決める）を Msg が、$NoWait を Start-Elevated が読む。

# 導入先とアプリの一覧の鍵
$AppDirName = "SumikeshiStudio"
$UninstallKey = "Software\Microsoft\Windows\CurrentVersion\Uninstall\SumikeshiStudio"
$PerUserDir = Join-Path $env:LOCALAPPDATA "Programs\$AppDirName"
$AllUsersDir = Join-Path $env:ProgramFiles $AppDirName
$AppNames = @("墨消しスタジオ", "Sumikeshi Studio")

# 出す文の言語。アプリと同じ順に決める：環境変数 SUMIKESHI_STUDIO_LANGUAGE、アプリの起動の画面で選んだ言語（設定の
# ファイル settings.json の ui/language。settings.json がなければ、前のバージョンの設定のファイル SumikeshiStudio.ini の [ui] の
# language。settings.json があって読めなければ、前のバージョンの設定のファイルは読まない）、Windows の表示の言語。管理者権限の
# 段階は、起動し直す前に決めた言語を、引数（Requested）で受け取る
function Get-SavedLanguage {
    $Dir = Join-Path $env:APPDATA "SumikeshiStudio"
    $Json = Join-Path $Dir "settings.json"
    try {
        if (Test-Path -LiteralPath $Json) {
            $Value = ([IO.File]::ReadAllText($Json, [Text.Encoding]::UTF8) | ConvertFrom-Json -ErrorAction Stop).'ui/language'
            if ($Value -is [string] -and $Value -cin @("ja", "en")) { return $Value }
            return $null
        }
        $Section = ""
        foreach ($Line in Get-Content -LiteralPath (Join-Path $Dir "SumikeshiStudio.ini") -Encoding UTF8 -ErrorAction Stop) {
            $Line = $Line.Trim()
            if ($Line -match '^\[(.*)\]$') { $Section = $Matches[1]; continue }
            if ($Section -eq "ui" -and $Line -match '^language\s*=\s*"?(ja|en)"?$') { return $Matches[1] }
        }
    } catch { }
    return $null
}

function Get-Language([string]$Requested) {
    foreach ($Value in @($Requested, $env:SUMIKESHI_STUDIO_LANGUAGE)) {
        if ($Value -in @("ja", "en")) { return $Value }
    }
    $Saved = Get-SavedLanguage
    if ($Saved) { return $Saved }
    if ((Get-UICulture).TwoLetterISOLanguageName -eq "ja") { return "ja" }
    return "en"
}

function Msg([string]$Ja, [string]$En) { if ($Lang -eq "ja") { return $Ja } return $En }

# 64ビットの Windows で、32ビットの PowerShell として動いているか。32ビットのプロセスでは、%ProgramFiles% が Program Files (x86) に、
# HKLM\Software が WOW6432Node に振り向けられ、すべてのユーザー向けのフォルダとアプリの一覧の鍵が、本来の場所とずれるため
function Test-Wow64 { return [Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess }

# path が folder の下にあるか（大文字と小文字を区別しない）
function Test-Under([string]$Path, [string]$Folder) {
    if (-not $Path -or -not $Folder) { return $false }
    $p = [IO.Path]::GetFullPath($Path)
    $f = [IO.Path]::GetFullPath($Folder).TrimEnd("\") + "\"
    return $p.StartsWith($f, [StringComparison]::OrdinalIgnoreCase)
}

function Test-SamePath([string]$A, [string]$B) {
    if (-not $A -or -not $B) { return $false }
    return [IO.Path]::GetFullPath($A).TrimEnd("\").Equals([IO.Path]::GetFullPath($B).TrimEnd("\"), [StringComparison]::OrdinalIgnoreCase)
}

function Test-Elevated {
    $Principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# 引数の値が、渡していない（空）か、決まった値のどれか（大文字と小文字を区別しない）か。合わなければ文を出して $false
# （既定の答えに置き換えると、試験で意図と違う導入を流したことに気づけないため）
function Test-Choice([string]$Name, [string]$Value, [string[]]$Allowed) {
    if (-not $Value -or $Value -in $Allowed) { return $true }
    Write-Host ((Msg "引数 -{0} の値（{1}）が決まりに合わないため、中止しました。-{0} は {2} にしてください。" "Stopped because the value of -{0} ({1}) is not valid. Use {2} for -{0}.") -f $Name, $Value, ($Allowed -join (Msg " か " " or ")))
    return $false
}

# 動いているアプリのプロセスを起動した人の名前（なければ空）。アプリのプロセスは、実行ファイルが folder の下にある
# python.exe・pythonw.exe。管理者権限がなければ、ほかの利用者のプロセスのパスは読めないので、自分のプロセスだけを見る
function Get-ToolUsers([string]$Folder, [switch]$AllUsers) {
    $Users = @()
    if ($AllUsers) {
        foreach ($p in Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'") {
            if (-not (Test-Under $p.ExecutablePath $Folder)) { continue }
            $Owner = Invoke-CimMethod -InputObject $p -MethodName GetOwner
            $Users += if ($Owner.User) { "$($Owner.Domain)\$($Owner.User)" } else { "?" }
        }
    } else {
        foreach ($p in Get-Process -Name python, pythonw -ErrorAction SilentlyContinue) {
            if (Test-Under $p.Path $Folder) { $Users += $env:USERNAME }
        }
    }
    return @($Users | Sort-Object -Unique)
}

# 同じ導入先への導入とアンインストールを、同時に1つだけ動かす：導入先ごとの名前付きの mutex を取る。ほかの導入か
# アンインストールが持っていれば $null を返す（呼んだ側が文を出して止める。後から始めた処理が、前の導入が展開に使っている
# .new を消したり、入れたばかりの導入先を消したりしないように）。導入の
# プロセスが途中で終わったときは、Windows が mutex を放すので、次の導入は止まらない（放されずに残った mutex を取ると
# AbandonedMutexException になるが、取れている）。名前は Global\ に置く（すべてのユーザー向けは、ほかの利用者が別の
# セッションで同時に始めることがあるため）
function Enter-InstallLock([string]$Dir) {
    $Bytes = [Text.Encoding]::UTF8.GetBytes([IO.Path]::GetFullPath($Dir).TrimEnd("\").ToLowerInvariant())
    $Sha = [Security.Cryptography.SHA256]::Create()
    try { $Hash = -join ($Sha.ComputeHash($Bytes)[0..15] | ForEach-Object { $_.ToString("x2") }) } finally { $Sha.Dispose() }
    $Mutex = $null
    try {
        $Mutex = New-Object System.Threading.Mutex($false, "Global\SumikeshiStudio-Install-$Hash")
        if ($Mutex.WaitOne(0)) { return $Mutex }
    } catch [System.Threading.AbandonedMutexException] {
        return $Mutex
    } catch [UnauthorizedAccessException] {
        # ほかの利用者の導入が作った mutex を開けない（その導入が動いている）
    }
    if ($Mutex) { $Mutex.Dispose() }
    return $null
}

function Exit-InstallLock($Mutex) {
    try { $Mutex.ReleaseMutex() } catch { }
    $Mutex.Dispose()
}

# 管理者権限の段階が最後まで済んだことを、元の段階に伝えるファイル（元の利用者の %TEMP% に置く）。終了の番号は、管理者権限の
# ウィンドウを × で閉じると、済んでいても 0 でなくなるため。管理者権限の段階は、Enter を待つ前に書く。書けなければ（別の
# アカウントで、その場所に書けないときなど）、元の段階は今までの形の番号で決める
function New-ResultPath { return Join-Path $env:TEMP ("SumikeshiStudio-" + [guid]::NewGuid().ToString("N") + ".txt") }

# 管理者権限で、利用者が書けるフォルダに書くので、同じ名前のファイルやリンクが既にあれば書かない（その先を書き換えないように）
function Set-ElevatedResult([string]$File) {
    if (-not $File) { return }
    try {
        $Stream = [IO.File]::Open($File, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
        try {
            $Bytes = [Text.Encoding]::ASCII.GetBytes("done")
            $Stream.Write($Bytes, 0, $Bytes.Length)
        } finally { $Stream.Dispose() }
    } catch { }
}

function Get-ElevatedResult([string]$File) {
    try {
        if (-not (Test-Path -LiteralPath $File)) { return $false }
        $Done = ([IO.File]::ReadAllText($File)).Trim() -eq "done"
        Remove-Item -LiteralPath $File -Force
        return $Done
    } catch { return $false }
}

# 例外 Err（と、その中の例外）にある Windows のエラーの番号（Win32Exception の NativeErrorCode）。なければ $null
function Get-Win32Code($Err) {
    for ($Inner = $Err; $Inner; $Inner = $Inner.InnerException) {
        if ($Inner -is [ComponentModel.Win32Exception]) { return $Inner.NativeErrorCode }
    }
    return $null
}

# 管理者権限で起動できなかったときの文。Task は install か uninstall、Code は Windows のエラーの番号（分からなければ $null）。
# 1223（ERROR_CANCELLED）は、ユーザー アカウント制御の確認で「いいえ」を押したとき
function Get-ElevationFailure([string]$Task, $Code) {
    if ($Task -eq "install") {
        if ($Code -eq 1223) { return Msg "管理者権限での実行が取り消されたため、インストールしませんでした。" "Setup was not done because running with administrator rights was canceled." }
        if ($null -ne $Code) { return (Msg "管理者権限で起動できなかったため、インストールしませんでした（Windows のエラーの番号：{0}）。" "Setup was not done because it could not start with administrator rights (Windows error code: {0}).") -f $Code }
        return Msg "管理者権限で起動できなかったため、インストールしませんでした。" "Setup was not done because it could not start with administrator rights."
    }
    if ($Code -eq 1223) { return Msg "管理者権限での実行が取り消されたため、アンインストールしませんでした。" "Nothing was uninstalled because running with administrator rights was canceled." }
    if ($null -ne $Code) { return (Msg "管理者権限で起動できなかったため、アンインストールしませんでした（Windows のエラーの番号：{0}）。" "Nothing was uninstalled because it could not start with administrator rights (Windows error code: {0}).") -f $Code }
    return Msg "管理者権限で起動できなかったため、アンインストールしませんでした。" "Nothing was uninstalled because it could not start with administrator rights."
}

# スクリプト ScriptPath を、管理者権限の PowerShell で起動し直し、終わるまで待つ。ScriptArguments は、そのスクリプトに渡す引数。
# $NoWait なら -NoWait も渡す（管理者権限のウィンドウが Enter を待つと、引数で答えを渡した呼び出し元も止まるため）。
# 起動したら終了の番号を返す。起動できなかったら、Task（install か uninstall）の文（Get-ElevationFailure）を出して $null を返す。
# 起動するのは、今動いている PowerShell のフォルダ（$PSHOME）の powershell.exe（名前だけだと、探す場所しだいでほかの
# powershell.exe が動くおそれがあるため）。Start-Process でなく .NET の Process.Start で起動するのは、起動できなかった理由の
# Windows の番号を受け取るため（Start-Process は、番号を持つ例外を、番号のない例外に置き換えて投げる）。引数のつなぎ方と
# 作業フォルダは、Start-Process と同じにする
function Start-Elevated([string]$ScriptPath, [string[]]$ScriptArguments, [string]$Task) {
    Write-Host (Msg "管理者権限で続けます。表示される確認で「はい」を押すか、管理者のアカウントのパスワードを入力してください。" "Continuing with administrator rights. In the prompt that appears, click Yes or enter the password of an administrator account.")
    $All = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$ScriptPath`"") + $ScriptArguments
    if ($NoWait) { $All += "-NoWait" }
    $Info = New-Object Diagnostics.ProcessStartInfo (Join-Path $PSHOME "powershell.exe")
    $Info.Arguments = $All -join " "
    $Info.Verb = "RunAs"
    $Info.UseShellExecute = $true
    $Info.WorkingDirectory = (Get-Location -PSProvider FileSystem).ProviderPath
    $Process = $null
    $Code = $null
    try {
        $Process = [Diagnostics.Process]::Start($Info)
    } catch {
        $Code = Get-Win32Code $_.Exception
    }
    if (-not $Process) {
        Write-Host (Get-ElevationFailure $Task $Code)
        return $null
    }
    $Process.WaitForExit()
    return $Process.ExitCode
}
