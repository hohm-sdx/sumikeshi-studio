# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
# 墨消しスタジオ（Sumikeshi Studio）配布用パッケージの導入と更新：導入の種類（自分だけ・この PC のすべてのユーザー）を
# 選び、決まった場所に入れて、アプリの一覧とショートカットに登録する。通信しない。
# 本体は、配布用パッケージの app\app.zip にある（中身が、そのまま導入先のフォルダになる）。app\app.json の値で app.zip を
# 確かめてから、導入先の横の .new に展開し、.new の Python で部品を確かめてから、前の導入（.old に名前を変える）と入れ替える。
# 展開したフォルダは、移さず、消さない（何も書き込まない）。
# このスクリプトは展開したフォルダの scripts\ にあり、展開したフォルダ（.bat のあるフォルダ）は -Source で受け取る。
# すべてのユーザー向けでは、管理者権限でこのスクリプトを起動し直す（-Elevated）。管理者権限の段階は、UAC で入力した
# 管理者のアカウントとして動くことがあるので、利用者ごとのこと（サンプルの様式・設定・その利用者のデスクトップ）はしない。
# 前のインストールが見つかれば、種類は尋ねずに同じ種類で更新する。
# 問いの答えは引数でも渡せる（-Kind・-Samples。試験で人の操作なしに流すため）。渡さなかった問いは尋ねる。
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [switch]$Elevated,
    [string]$Language = "",
    [string]$WindowsLanguage = "",
    [string]$Kind = "",
    [string]$Samples = "",
    [switch]$NoWait
)
$ErrorActionPreference = "Stop"

$AppDirName = "SumikeshiStudio"
$UninstallKey = "Software\Microsoft\Windows\CurrentVersion\Uninstall\SumikeshiStudio"
$Publisher = "Hideki Ohmura"
$InfoUrl = "https://github.com/hohm-sdx/sumikeshi-studio/releases"
# ショートカットとアプリの一覧が指すアイコンのファイル（導入先からの相対パス。ツールのパッケージの中にある）
$IconFile = "python\Lib\site-packages\sumikeshi_studio\icons\sumikeshi-studio.ico"
$PerUserDir = Join-Path $env:LOCALAPPDATA "Programs\$AppDirName"
$AllUsersDir = Join-Path $env:ProgramFiles $AppDirName
# "C:\x\." の形で渡される（.bat の %~dp0 は \ で終わり、"…\" と渡すと末尾の \" が引用符の文字と読まれるため）
$Source = [IO.Path]::GetFullPath($Source).TrimEnd("\")
# 本体の ZIP と、その値（バージョン・ZIP の名前・ファイルの数・大きさ・SHA-256。make_dist.py が書く）
$AppZip = Join-Path $Source "app\app.zip"
$AppJson = Join-Path $Source "app\app.json"
# 展開に要る空きの見込み：展開した大きさに、この割合を掛ける（.pyc への変換と、ファイルの置き方で増える分）
$SpaceMargin = 1.25

# 出す文の言語。ツールと同じ順に決める：環境変数 SUMIKESHI_STUDIO_LANGUAGE、ツールの起動の画面で選んだ言語（設定の
# ファイル settings.json の ui/language。settings.json がなければ、前のバージョンの設定のファイル SumikeshiStudio.ini の [ui] の
# language。settings.json があって読めなければ、前のバージョンの設定のファイルは読まない）、Windows の表示の言語。管理者権限の
# 段階は、起動し直す前に決めた言語を受け取る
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
$Lang = $Language
if ($Lang -notin @("ja", "en")) { $Lang = $env:SUMIKESHI_STUDIO_LANGUAGE }
if ($Lang -notin @("ja", "en")) { $Lang = Get-SavedLanguage }
if (-not $Lang) { $Lang = if ((Get-UICulture).TwoLetterISOLanguageName -eq "ja") { "ja" } else { "en" } }
function Msg([string]$Ja, [string]$En) { if ($Lang -eq "ja") { return $Ja } return $En }
$env:SUMIKESHI_STUDIO_LANGUAGE = $Lang
# ショートカットとアプリの一覧の名前は、Windows の表示の言語で決める（管理者権限の段階は、起動し直す前の値を受け取る。
# 管理者のアカウントの表示の言語が違うことがあるため）
$WinLang = $WindowsLanguage
if ($WinLang -notin @("ja", "en")) { $WinLang = if ((Get-UICulture).TwoLetterISOLanguageName -eq "ja") { "ja" } else { "en" } }
function WinMsg([string]$Ja, [string]$En) { if ($WinLang -eq "ja") { return $Ja } return $En }
$AppName = WinMsg "墨消しスタジオ" "Sumikeshi Studio"
$AppNames = @("墨消しスタジオ", "Sumikeshi Studio")
$Tell = Msg "この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。" "A screenshot of this window may help investigate the cause."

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

# path が導入先（とその .old・.new）と同じかその中なら、そのフォルダ。どれでもなければ $null
function Get-InstalledFolder([string]$Path) {
    foreach ($Dir in @($PerUserDir, $AllUsersDir)) {
        foreach ($Folder in @($Dir, "$Dir.old", "$Dir.new")) {
            if ((Test-SamePath $Path $Folder) -or (Test-Under $Path $Folder)) { return $Folder }
        }
    }
    return $null
}

# ネットワーク上のフォルダ（UNC パスか、割り当てたネットワークのドライブ）か
function Test-NetworkPath([string]$Path) {
    if ($Path.StartsWith("\\")) { return $true }
    try { return (New-Object IO.DriveInfo([IO.Path]::GetPathRoot($Path))).DriveType -eq [IO.DriveType]::Network } catch { return $false }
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

# スマート アプリ コントロールや会社のアプリケーション制御に止められたか（Windows のエラーの番号 4551）
function Test-Blocked($ErrorRecord) {
    $e = $ErrorRecord.Exception
    while ($e) {
        if ($e -is [System.ComponentModel.Win32Exception] -and $e.NativeErrorCode -eq 4551) { return $true }
        if ($e.Message -match "アプリケーション制御|Application Control") { return $true }
        $e = $e.InnerException
    }
    return $false
}

# 動いているツールのプロセスを起動した人の名前（なければ空）。ツールのプロセスは、実行ファイルが folder の下にある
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

# 前に途中で止まったときに残ったフォルダ（.new・.old）を消す。導入先がなく .old があるとき（入れ替えと、前の導入を元に
# 戻す処理の両方が失敗した後）は、.old を消さずに導入先の名前に戻す（.old が前の導入で、消すと、この導入が止まったときに
# 使えるものがなくなる）
function Remove-Leftovers([string]$Dir) {
    if ((Test-Path -LiteralPath "$Dir.old") -and -not (Test-Path -LiteralPath $Dir)) {
        Rename-Item -LiteralPath "$Dir.old" -NewName (Split-Path $Dir -Leaf)
    }
    foreach ($Path in @("$Dir.new", "$Dir.old")) {
        if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force }
    }
}

# app.json を読み、app.zip の大きさと SHA-256 が app.json の値と同じかを確かめる。同じなら app.json の値を返す。ないか違えば、
# 文を出して $null を返す（ZIP の中から直接開いたとき・展開が途中で終わったとき・ファイルが壊れたとき）
function Read-AppPackage {
    $App = $null
    try {
        $App = [IO.File]::ReadAllText($AppJson) | ConvertFrom-Json
        $File = Get-Item -LiteralPath $AppZip -ErrorAction Stop
        $Same = ($File.Length -eq [long]$App.bytes) -and ((Get-FileHash -LiteralPath $AppZip -Algorithm SHA256).Hash -eq ([string]$App.sha256).ToUpper())
    } catch {
        $Same = $false
    }
    if ($Same) { return $App }
    Write-Host (Msg "配布用パッケージの app\app.zip が見つからないか、壊れています。ZIP をもう一度すべて展開してから（直らなければ、ダウンロードし直してから）、install.bat を実行してください。" "app\app.zip of the package is missing or damaged. Extract all files from the ZIP again (if that does not help, download it again), and then run install.bat.")
    return $null
}

# app.zip を展開した大きさ（バイト）
function Get-UnpackedBytes {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $Archive = [IO.Compression.ZipFile]::OpenRead($AppZip)
    try { return [long](($Archive.Entries | Measure-Object -Property Length -Sum).Sum) } finally { $Archive.Dispose() }
}

# Folder のあるドライブの空き（バイト）
function Get-FreeBytes([string]$Folder) {
    return (New-Object IO.DriveInfo([IO.Path]::GetPathRoot($Folder))).AvailableFreeSpace
}

# .new の同梱の Python を起動できるか（-B。.new に .pyc を書かない。.pyc の中のパスが .new のままになるため）と、ツールの部品を
# 読み込めるか（nativecheck。止められた部品は、nativecheck が上限まで読み込み直す）を確かめる。止められたときは $false（文は、
# ここか nativecheck が出す）。前の導入があれば（$Previous）、部品が止められて中止したときの文に、前の導入がそのままであることを
# 入れる
function Test-AppPython([string]$New, [bool]$Previous) {
    $Python = Join-Path $New "python\python.exe"
    try {
        & $Python -I -B -c "pass"
    } catch {
        if (Test-Blocked $_) {
            Write-Host ((Msg "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、同梱の Python（python\python.exe）の起動を止めました。このパソコンでは、このままではツールを使えません。{0}" "Windows Smart App Control (or your organization's application control) blocked the bundled Python (python\python.exe) from starting. The tool cannot be used on this PC as it is. {0}") -f $Tell)
            return $false
        }
        throw
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host ((Msg "同梱の Python（python\python.exe）が、終了の番号 {0} で終わりました。ZIP をすべて展開し直してから、もう一度実行してください。{1}" "The bundled Python (python\python.exe) ended with exit code {0}. Extract all files from the ZIP again, and then run this again. {1}") -f $LASTEXITCODE, $Tell)
        return $false
    }
    Write-Host (Msg "ツールの部品を読み込めるかを確かめています…" "Checking that the components of the tool can be loaded…")
    $CheckArguments = @("-I", "-B", "-m", "sumikeshi_studio.nativecheck")
    if ($Previous) { $CheckArguments += "--previous" }
    $Code = Invoke-Python $Python $CheckArguments
    if ($Code -eq 20) { return $false }
    if ($Code -ne 0) { Write-Host ((Msg "部品を確かめられませんでした（終了の番号 {0}）。インストールは続けます。" "Could not check the components (exit code {0}). Setup continues.") -f $Code) }
    return $true
}

# 本体（app.zip）を導入先 Dir に入れる：空きを確かめ、Dir.new に展開してファイルの数を app.json と比べ、Dir.new の Python で
# 部品を確かめてから、前の導入を Dir.old に名前を変え、Dir.new を Dir に名前を変える。どこかで止まったときは、Dir.new を消して
# $false を返す（Dir.old に名前を変えられなければ、使われているファイルがあるとして中止する。Dir.new を Dir に名前を変え
# られなければ、Dir.old を Dir に戻す。次の導入の始めの Remove-Leftovers が Dir.old を消すので、残したままにしない）
function Install-Files([string]$Dir, $App) {
    $New = "$Dir.new"
    $Old = "$Dir.old"
    New-Item -ItemType Directory -Force -Path (Split-Path $Dir) | Out-Null
    $Cannot = Msg "インストール先（{0}）に展開できなかったため、中止しました（{1}）。前のインストールは、そのままです。" "Stopped because the files could not be extracted to {0} ({1}). The previous installation is unchanged."
    try {
        $Need = [long]((Get-UnpackedBytes) * $SpaceMargin)
    } catch {
        Write-Host ($Cannot -f $New, $_.Exception.Message)
        return $false
    }
    $Free = Get-FreeBytes (Split-Path $Dir)
    if ($Free -lt $Need) {
        Write-Host ((Msg "インストール先のドライブ（{0}）の空きが足りないため、中止しました（要る空き：約{1:N0}MB、今の空き：約{2:N0}MB）。何も変えていません。空きを作ってから、もう一度実行してください。" "Stopped because there is not enough free space on the drive of the installation folder ({0}) (needed: about {1:N0} MB, free: about {2:N0} MB). Nothing was changed. Make free space, and then run this again.") -f [IO.Path]::GetPathRoot($Dir), ($Need / 1MB), ($Free / 1MB))
        return $false
    }
    Write-Host ((Msg "インストール先（{0}）に展開しています…" "Extracting the files to {0}…") -f $Dir)
    try {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($AppZip, $New)
        $Count = @(Get-ChildItem -LiteralPath $New -Recurse -File -Force).Count
        if ($Count -ne [int]$App.files) {
            Write-Host ((Msg "展開したファイルの数（{0}）が、配布用パッケージの数（{1}）と合わないため、中止しました。ZIP をもう一度すべて展開してから、実行してください。" "Stopped because the number of extracted files ({0}) does not match the package ({1}). Extract all files from the ZIP again, and then run this again.") -f $Count, $App.files)
            $Ok = $false
        } else {
            $Ok = Test-AppPython $New (Test-Path -LiteralPath $Dir)
        }
    } catch {
        Write-Host ($Cannot -f $New, $_.Exception.Message)
        $Ok = $false
    }
    $HadOld = $false
    if ($Ok -and (Test-Path -LiteralPath $Dir)) {
        try { Rename-Item -LiteralPath $Dir -NewName (Split-Path $Old -Leaf); $HadOld = $true } catch {
            Write-Host ((Msg "インストール先（{0}）のファイルが使われているため、中止しました。ツールやエクスプローラーなど、そのフォルダのファイルを開いているものを閉じてから、もう一度実行してください。" "Stopped because files in {0} are in use. Close the tool and anything else that has files in that folder open, and then run this again.") -f $Dir)
            $Ok = $false
        }
    }
    if (-not $Ok) {
        if (Test-Path -LiteralPath $New) { Remove-Item -LiteralPath $New -Recurse -Force }
        return $false
    }
    try {
        Rename-Item -LiteralPath $New -NewName (Split-Path $Dir -Leaf)
        return $true
    } catch {
        $Reason = $_.Exception.Message
    }
    $Restored = $true
    if ($HadOld) {
        try { Rename-Item -LiteralPath $Old -NewName (Split-Path $Dir -Leaf) } catch {
            $Restored = $false
            $Reason = $_.Exception.Message
        }
    }
    # 名前を変えられなかった Dir.new は、ほかのプロセスが開いていて消せないことがある。残っても、次の導入の始めの
    # Remove-Leftovers が消す
    try { Remove-Item -LiteralPath $New -Recurse -Force } catch { }
    if (-not $Restored) {
        Write-Host ((Msg "インストール先（{0}）を新しいファイルに入れ替えられず、前のインストールも元に戻せなかったため、中止しました（{1}）。ツールを使う前に、フォルダ {2} の名前を {3} に戻すか、もう一度インストールしてください。" "Stopped because {0} could not be replaced with the new files, and the previous installation could not be restored ({1}). Before using the tool, rename the folder {2} to {3}, or install again.") -f $Dir, $Reason, $Old, (Split-Path $Dir -Leaf))
    } elseif ($HadOld) {
        Write-Host ((Msg "インストール先（{0}）を新しいファイルに入れ替えられなかったため、中止しました（{1}）。前のインストールは、そのままです。少し待ってから、もう一度実行してください。" "Stopped because {0} could not be replaced with the new files ({1}). The previous installation is unchanged. Wait a moment, and then run this again.") -f $Dir, $Reason)
    } else {
        Write-Host ((Msg "インストール先（{0}）に新しいファイルを置けなかったため、中止しました（{1}）。少し待ってから、もう一度実行してください。" "Stopped because the new files could not be placed in {0} ({1}). Wait a moment, and then run this again.") -f $Dir, $Reason)
    }
    return $false
}

# 初回の起動を速くするため、ライブラリとツール本体のコードを中間の形（.pyc）に変換しておく（導入先で行う）。
# 失敗しても、ツールは変換なしで動く
function Invoke-Compile([string]$Dir) {
    Write-Host (Msg "初回の起動を速くする準備をしています（数十秒かかります）…" "Preparing to make the first start faster (this takes tens of seconds)…")
    & (Join-Path $Dir "python\python.exe") -I -W ignore::SyntaxWarning -m compileall -q -j 0 (Join-Path $Dir "python\Lib\site-packages") | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host (Msg "準備の一部ができませんでした。ツールは起動できます。" "Part of the preparation could not be done. The tool can still be started.") }
}

# アプリの一覧に登録する（Hive は HKCU か HKLM）
function Register-App([string]$Hive, [string]$Dir, [string]$Name, [string]$Version) {
    $Key = "${Hive}:\$UninstallKey"
    New-Item -Path $Key -Force | Out-Null
    $PowerShell = Join-Path ([Environment]::SystemDirectory) "WindowsPowerShell\v1.0\powershell.exe"
    $Size = [int]((Get-ChildItem -LiteralPath $Dir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1KB)
    $Values = [ordered]@{
        "DisplayName"     = $Name
        "DisplayVersion"  = $Version
        "Publisher"       = $Publisher
        "InstallLocation" = $Dir
        "InstallDate"     = (Get-Date -Format "yyyyMMdd")
        "DisplayIcon"     = "$(Join-Path $Dir $IconFile),0"
        "UninstallString" = "`"$PowerShell`" -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dir 'scripts\uninstall.ps1')`""
        "URLInfoAbout"    = $InfoUrl
    }
    foreach ($Item in $Values.GetEnumerator()) {
        New-ItemProperty -Path $Key -Name $Item.Key -Value $Item.Value -PropertyType String -Force | Out-Null
    }
    foreach ($Item in ([ordered]@{ "NoModify" = 1; "NoRepair" = 1; "EstimatedSize" = $Size }).GetEnumerator()) {
        New-ItemProperty -Path $Key -Name $Item.Key -Value $Item.Value -PropertyType DWord -Force | Out-Null
    }
}

# デスクトップとスタートメニューにショートカットを作る（もう一方の言語の名前のものは消す）。前のデスクトップの
# ショートカットが導入先と違う場所を指していれば、その場所（展開した場所で使っていた古いフォルダ）を返す
function New-Shortcuts([string]$Dir, [string]$Desktop, [string]$Programs) {
    $Shell = New-Object -ComObject WScript.Shell
    $Previous = $null
    $DesktopLink = Join-Path $Desktop "$AppName.lnk"
    if (Test-Path -LiteralPath $DesktopLink) {
        $Target = $Shell.CreateShortcut($DesktopLink).TargetPath
        if ($Target -and -not (Test-Under $Target $Dir)) { $Previous = Split-Path (Split-Path $Target) }
    }
    foreach ($Folder in @($Desktop, $Programs)) {
        foreach ($Name in $AppNames | Where-Object { $_ -ne $AppName }) {
            $Other = Join-Path $Folder "$Name.lnk"
            if (Test-Path -LiteralPath $Other) { Remove-Item -LiteralPath $Other }
        }
        New-Item -ItemType Directory -Force -Path $Folder | Out-Null
        $Link = $Shell.CreateShortcut((Join-Path $Folder "$AppName.lnk"))
        $Link.TargetPath = Join-Path $Dir "python\pythonw.exe"
        $Link.Arguments = "-I -m sumikeshi_studio"
        $Link.WorkingDirectory = $Dir
        $Link.IconLocation = "$(Join-Path $Dir $IconFile),0"
        $Link.Description = WinMsg "スキャンした帳票の PDF・画像の、様式で決めた欄を墨消しする" "Redact the fields defined in the forms on scanned PDF and image documents"
        $Link.Save()
    }
    return $Previous
}

function Get-InstalledVersion([string]$Hive) {
    try { return (Get-ItemProperty -Path "${Hive}:\$UninstallKey" -ErrorAction Stop).DisplayVersion } catch { return $null }
}

function Show-Update([string]$Old, [string]$New) {
    if ($Old) { Write-Host ((Msg "バージョン {0} を {1} に更新します。" "Updating version {0} to {1}.") -f $Old, $New) }
}

function Show-Running([string[]]$Users) {
    Write-Host ((Msg "墨消しスタジオが動いているため、中止しました（起動している人：{0}）。ツールを閉じてから、もう一度実行してください。ほかの人がサインインしたまま起動しているときは、閉じてもらうか、サインアウトしてもらってください。" "Stopped because Sumikeshi Studio is running (started by: {0}). Close the tool, and then run this again. If another person left it running while signed in, ask them to close it or sign out.") -f ($Users -join ", "))
}

# 同じ導入先への導入を、同時に1つだけ動かす：導入先ごとの名前付きの mutex を取る。ほかの導入が持っていれば、何も変えずに
# 中止する文を出して $null を返す（後から始めた導入が、前の導入が部品の確認に使っている .new を消さないように）。導入の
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
    Write-Host (Msg "同じインストール先へのインストールが実行中のため、中止しました。実行中のインストールが終わってから、もう一度実行してください。" "Stopped because another setup to the same installation folder is running. Run this again after that setup finishes.")
    return $null
}

function Exit-InstallLock($Mutex) {
    try { $Mutex.ReleaseMutex() } catch { }
    $Mutex.Dispose()
}

function Remove-Old([string]$Dir) {
    try { if (Test-Path -LiteralPath "$Dir.old") { Remove-Item -LiteralPath "$Dir.old" -Recurse -Force } } catch {
        Write-Host ((Msg "前のインストールのフォルダ（{0}）を削除できませんでした。手で削除してください。" "Could not delete the folder of the previous installation ({0}). Delete it manually.") -f "$Dir.old")
    }
}

# ---------------------------------------------------------------- 自分だけ（管理者権限なし）
function Install-PerUser($App) {
    $Dir = $PerUserDir
    $Lock = Enter-InstallLock $Dir
    if (-not $Lock) { return }
    try {
        Remove-Leftovers $Dir
        $Users = Get-ToolUsers $Dir
        if ($Users.Count -gt 0) { Show-Running $Users; return }
        Show-Update (Get-InstalledVersion "HKCU") $App.version
        if (-not (Install-Files $Dir $App)) { return }
        Invoke-Compile $Dir
        Register-App "HKCU" $Dir (WinMsg "墨消しスタジオ" "Sumikeshi Studio") $App.version
        $Previous = New-Shortcuts $Dir ([Environment]::GetFolderPath("Desktop")) ([Environment]::GetFolderPath("Programs"))
        # 様式のフォルダに様式がなければ、サンプルの様式（名前と年分を示す）を入れるかを、この画面で尋ねる（-Samples を
        # 渡したときは尋ねずにその答えにする）
        $FormArguments = @("-I", "-m", "sumikeshi_studio.forminstall", "--years")
        if ($Samples) { $FormArguments += @("--samples", $Samples.ToLower()) }
        $Code = Invoke-Python (Join-Path $Dir "python\python.exe") $FormArguments
        if ($Code -ne 0) { Write-Host ((Msg "サンプルの様式を入れる処理が、終了の番号 {0} で終わりました。インストールは続けます。" "The step that adds the sample forms ended with exit code {0}. Setup continues.") -f $Code) }
        Remove-Old $Dir
        Write-Host ((Msg "インストールしました（{0}）。スタートメニューとデスクトップの「{1}」から起動できます。展開したフォルダ（{2}）は、削除してかまいません。" "Installed in {0}. Start the tool from `"{1}`" on the Start menu or the desktop. You can delete the extracted folder ({2}).") -f $Dir, $AppName, $Source)
        # 前の形で使っていたフォルダに新しい ZIP を展開し直して実行したときは、そのフォルダが展開したフォルダなので、上の文と
        # 重ねて示さない
        if ($Previous -and (Test-Path -LiteralPath $Previous) -and -not (Test-SamePath $Previous $Source)) { Write-Host ((Msg "前のデスクトップのショートカットは、{0} を指していました。そのフォルダはもう使わないので、削除してかまいません。" "The previous desktop shortcut pointed to {0}. That folder is no longer used, and you can delete it.") -f $Previous) }
        $script:ExitCode = 0
    } finally { Exit-InstallLock $Lock }
}

# ---------------------------------------------------------------- すべてのユーザー（管理者権限の段階）
function Install-AllUsers($App) {
    $Dir = $AllUsersDir
    $Lock = Enter-InstallLock $Dir
    if (-not $Lock) { return }
    try {
        Remove-Leftovers $Dir
        $Users = Get-ToolUsers $Dir -AllUsers
        if ($Users.Count -gt 0) { Show-Running $Users; return }
        Show-Update (Get-InstalledVersion "HKLM") $App.version
        # 新しく書いたファイルは、Program Files の権限を引き継ぐ
        if (-not (Install-Files $Dir $App)) { return }
        Invoke-Compile $Dir
        Register-App "HKLM" $Dir (WinMsg "墨消しスタジオ（すべてのユーザー）" "Sumikeshi Studio (all users)") $App.version
        New-Shortcuts $Dir ([Environment]::GetFolderPath("CommonDesktopDirectory")) ([Environment]::GetFolderPath("CommonPrograms")) | Out-Null
        Remove-Old $Dir
        $script:ExitCode = 0
    } finally { Exit-InstallLock $Lock }
}

# 同梱の Python を、同じコンソールで、出力を取り込まずに動かし、終了の番号を返す（問いを出す処理は、出力を取り込むと
# 問いの文が画面に出ないため）
function Invoke-Python([string]$Exe, [string[]]$Arguments) {
    $Process = Start-Process -FilePath $Exe -ArgumentList $Arguments -NoNewWindow -Wait -PassThru
    return $Process.ExitCode
}

# ---------------------------------------------------------------- 始めの確認と、種類の選び方
# このアカウントから見た、前のインストールの種類（"1"：自分だけ、"2"：すべてのユーザー向け）。どちらもないときと、
# 両方あるときは空（種類を尋ね、選んだ種類の確かめで止める）
function Get-InstalledKind {
    $PerUser = (Test-Path "HKCU:\$UninstallKey") -or (Test-Path -LiteralPath $PerUserDir)
    $AllUsers = (Test-Path "HKLM:\$UninstallKey") -or (Test-Path -LiteralPath $AllUsersDir)
    if ($PerUser -and -not $AllUsers) { return "1" }
    if ($AllUsers -and -not $PerUser) { return "2" }
    return ""
}

# 種類の答え。前のインストールが見つかれば、尋ねずに同じ種類で更新し、そのことを1行出す。-Kind が見つかった種類と
# 違えば、-Kind のまま返す（選んだ種類の確かめで、何も変えずに止まる）。空なら尋ねる
function Get-KindAnswer {
    $Installed = Get-InstalledKind
    if (-not $Installed -or ($Kind -and $Kind -ne $Installed)) { return $Kind }
    if ($Installed -eq "1") {
        Write-Host (Msg "このアカウントには自分だけの墨消しスタジオがあるので、同じ種類で更新します。" "Sumikeshi Studio is installed just for this account, so it is updated with the same type of installation.")
    } else {
        Write-Host (Msg "すべてのユーザー向けにインストールされているので、同じ種類で更新します。" "Sumikeshi Studio is installed for all users, so it is updated with the same type of installation.")
    }
    return $Installed
}

function Invoke-Main {
    if (-not (Test-Choice "Kind" $Kind @("1", "2"))) { return }
    if (-not (Test-Choice "Samples" $Samples @("y", "n"))) { return }
    if (-not (Test-Choice "Language" $Language @("ja", "en"))) { return }
    if (-not (Test-Choice "WindowsLanguage" $WindowsLanguage @("ja", "en"))) { return }
    # 導入したフォルダ（とその .old・.new）の中から実行すると、入れ替えで、動いているこのスクリプトのフォルダを .old に入れて
    # 消してしまう
    if (Get-InstalledFolder $Source) {
        Write-Host ((Msg "インストールしたフォルダ（{0}）の中からは、インストールできません。配布用パッケージの ZIP を展開したフォルダの install.bat を実行してください。" "Setup cannot be run from the installed folder ({0}). Run install.bat in the folder where you extracted the ZIP of the package.") -f $Source)
        return
    }
    $App = Read-AppPackage
    if (-not $App) { return }
    if ($Elevated) { Install-AllUsers $App; return }

    $Choice = Get-KindAnswer
    while ($Choice -notin @("1", "2")) {
        Write-Host (Msg "インストールの種類を選んでください。" "Choose the type of installation.")
        Write-Host (Msg "  1：自分だけ（このアカウントだけが使えます。管理者権限は要りません）" "  1: Just for me (only this account can use it; no administrator rights needed)")
        Write-Host (Msg "  2：この PC のすべてのユーザー（管理者権限が要ります）" "  2: All users of this PC (administrator rights needed)")
        $Choice = (Read-Host (Msg "1 か 2 を入力して Enter を押してください（何も入力せずに Enter を押すと 1 になります）。[1/2]" "Type 1 or 2 and press Enter (pressing Enter alone chooses 1). [1/2]")).Normalize([Text.NormalizationForm]::FormKC).Trim()
        if (-not $Choice) { $Choice = "1" }
    }
    if ($Choice -eq "1") {
        if (Test-Elevated) {
            Write-Host (Msg "管理者として実行されているため、自分だけのインストールはできません。install.bat を、右クリックの「管理者として実行」でなく、ダブルクリックで実行してください。" "Just-for-me installation cannot be done because setup is running as administrator. Run install.bat by double-clicking it, not with `"Run as administrator`".")
            return
        }
        if ((Test-Path "HKLM:\$UninstallKey") -or (Test-Path -LiteralPath $AllUsersDir)) {
            Write-Host ((Msg "この PC には、すべてのユーザー向けの墨消しスタジオがあります（{0}）。自分だけのインストールはしません。すべてのユーザー向けのものを使ってください。" "Sumikeshi Studio for all users is already installed on this PC ({0}). Just-for-me installation is not done. Use the installation for all users.") -f $AllUsersDir)
            return
        }
        Install-PerUser $App
        return
    }
    if ((Test-Path "HKCU:\$UninstallKey") -or (Test-Path -LiteralPath $PerUserDir)) {
        Write-Host ((Msg "このアカウントには、自分だけの墨消しスタジオがあります（{0}）。すべてのユーザー向けにインストールする前に、「インストールされているアプリ」から、自分だけのものをアンインストールしてください。" "Sumikeshi Studio is installed just for this account ({0}). Before installing for all users, uninstall it from `"Installed apps`".") -f $PerUserDir)
        return
    }
    if (Test-Elevated) { Install-AllUsers $App } else {
        # 割り当てたネットワークのドライブはログオン セッションごとにあり、管理者権限のプロセス（UAC で入力した別の
        # アカウントや、別のログオン セッション）からは見えないことがある
        if (Test-NetworkPath $Source) {
            Write-Host (Msg "ネットワーク上のフォルダからは、すべてのユーザー向けにインストールできません（管理者権限では、ネットワークのドライブを読めないことがあるため）。ダウンロードなど、この PC の中のフォルダに ZIP を展開してから、もう一度実行してください。" "Setup for all users cannot be run from a network folder (the network drive may not be readable with administrator rights). Extract the ZIP to a folder on this PC, such as Downloads, and then run this again.")
            return
        }
        Write-Host (Msg "管理者権限で続けます。表示される確認で「はい」を押すか、管理者のアカウントのパスワードを入力してください。" "Continuing with administrator rights. In the prompt that appears, click Yes or enter the password of an administrator account.")
        # -NoWait は引き継ぐ（管理者権限のウィンドウが Enter を待つと、引数で答えを渡した呼び出し元も止まるため）
        $Arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Source", "`"$Source`"", "-Elevated", "-Language", $Lang, "-WindowsLanguage", $WinLang)
        if ($NoWait) { $Arguments += "-NoWait" }
        try {
            $Process = Start-Process -FilePath (Join-Path $PSHOME "powershell.exe") -ArgumentList $Arguments -Verb RunAs -Wait -PassThru
        } catch {
            Write-Host (Msg "管理者権限での実行が取り消されたため、インストールしませんでした。" "Setup was not done because running with administrator rights was canceled.")
            return
        }
        $script:ExitCode = $Process.ExitCode
        if ($script:ExitCode -ne 0) {
            Write-Host ((Msg "すべてのユーザー向けのインストールは、最後まで終わりませんでした（終了の番号 {0}）。管理者権限のウィンドウに出た文を確かめてください。" "Setup for all users did not finish (exit code {0}). Check the messages in the administrator window.") -f $script:ExitCode)
        }
    }
    if ($script:ExitCode -ne 0) { return }
    Write-Host ((Msg "この PC のすべてのユーザー向けにインストールしました（{0}）。各ユーザーが最初に起動したときに、サンプルの様式を入れるかを尋ねます。展開したフォルダ（{1}）は、削除してかまいません。" "Installed for all users of this PC in {0}. When each user starts the tool for the first time, it asks whether to add the sample forms. You can delete the extracted folder ({1}).") -f $AllUsersDir, $Source)
}

# 終了の番号。導入が最後まで済んだときだけ 0 にする。Invoke-Main の出力は取り込まない（Python の出力が画面に出るように）
$script:ExitCode = 1
try {
    Invoke-Main
} catch {
    Write-Host ((Msg "インストールの途中で、思わぬエラーが起きました（{0}）。{1}" "An unexpected error occurred during setup ({0}). {1}") -f $_.Exception.Message, $Tell)
} finally {
    if (-not $NoWait) {
        Write-Host ""
        Read-Host (Msg "Enter を押すと閉じます。" "Press Enter to close.") | Out-Null
    }
}
exit $script:ExitCode
