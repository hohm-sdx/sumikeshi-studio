# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
# 墨消しスタジオ（Sumikeshi Studio）配布用パッケージの導入と更新：導入の種類（自分だけ・この PC のすべてのユーザー）を
# 選び、決まった場所に入れて、アプリの一覧とショートカットに登録する。通信しない。
# 本体は、配布用パッケージの app\app.zip にある（中身が、そのまま導入先のフォルダになる）。app\app.json の値で app.zip を
# 確かめてから、導入先の横の .new に展開し、ファイルの数を確かめてから、前の導入（.old に名前を変える）と入れ替える。
# 展開したフォルダは、移さず、消さない（何も書き込まない）。
# インストールの途中では、展開した実行ファイル（同梱の Python など）を起動しない。ふるまいを見るウイルス対策製品は、同じ
# プロセスが書いた実行ファイルをそのプロセスが起動すると、そのプロセスを終了させることがあるため。
# このスクリプトは展開したフォルダの scripts\ にあり、展開したフォルダ（.bat のあるフォルダ）は -Source で受け取る。
# すべてのユーザー向けでは、管理者権限でこのスクリプトを起動し直す（-Elevated）。管理者権限の段階は、UAC で入力した
# 管理者のアカウントとして動くことがあるので、利用者ごとのこと（設定・その利用者のデスクトップ）はしない。
# 前のインストールが見つかれば、種類は尋ねずに同じ種類で更新する。
# 種類の問いの答えは引数でも渡せる（-Kind。試験で人の操作なしに流すため）。渡さなければ尋ねる。
# uninstall.ps1 と共通の処理（導入先の値・文の言語・パスの比べ方・管理者権限で起動し直す処理など）は、同じフォルダの common.ps1 にある。
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [switch]$Elevated,
    [string]$Language = "",
    [string]$WindowsLanguage = "",
    [string]$Kind = "",
    [string]$ResultFile = "",
    [switch]$NoWait
)
$ErrorActionPreference = "Stop"
# common.ps1 がないか読み込めないときは、展開し直す・インストールし直すよう伝えて、2 で終える（1 で終えると、install.bat が
# 実行ポリシーなどで PowerShell がこのスクリプトを読み込めなかったと見分けて、管理者に見せるよう案内するため）。文の言語を
# 選ぶ Msg は common.ps1 にあるので、.bat の文と同じく、英語と日本語の両方を英語から出す
try { . "$PSScriptRoot\common.ps1" } catch {
    $CommonMissing = @("scripts\common.ps1 was not found or could not be read. Extract the whole ZIP again, and then run install.bat.", "配布用パッケージの scripts\common.ps1 が見つからないか、読み込めません。ZIP をもう一度すべて展開してから、install.bat を実行してください。", "Press Enter to close.", "Enter を押すと閉じます。")
    Write-Host $CommonMissing[0]
    Write-Host $CommonMissing[1]
    if (-not $NoWait) {
        Write-Host ""
        Write-Host $CommonMissing[2]
        Read-Host $CommonMissing[3] | Out-Null
    }
    exit 2
}

$Publisher = "Hideki Ohmura"
$InfoUrl = "https://github.com/hohm-sdx/sumikeshi-studio/releases"
# ショートカットとアプリの一覧が指すアイコンのファイル（導入先からの相対パス。アプリのパッケージの中にある）
$IconFile = "python\Lib\site-packages\sumikeshi_studio\icons\sumikeshi-studio.ico"
# "C:\x\." の形で渡される（.bat の %~dp0 は \ で終わり、"…\" と渡すと末尾の \" が引用符の文字と読まれるため）
$Source = [IO.Path]::GetFullPath($Source).TrimEnd("\")
# 本体の ZIP と、その値（バージョン・ZIP の名前・ファイルの数・大きさ・SHA-256。make_dist.py が書く）
$AppZip = Join-Path $Source "app\app.zip"
$AppJson = Join-Path $Source "app\app.json"
# 展開に要る空きの見込み：展開した大きさに、この割合を掛ける（ファイルの置き方で増える分）
$SpaceMargin = 1.25

$Lang = Get-Language $Language
# ショートカットとアプリの一覧の名前は、Windows の表示の言語で決める（管理者権限の段階は、起動し直す前の値を受け取る。
# 管理者のアカウントの表示の言語が違うことがあるため）
$WinLang = $WindowsLanguage
if ($WinLang -notin @("ja", "en")) { $WinLang = if ((Get-UICulture).TwoLetterISOLanguageName -eq "ja") { "ja" } else { "en" } }
function WinMsg([string]$Ja, [string]$En) { if ($WinLang -eq "ja") { return $Ja } return $En }
$AppName = WinMsg "墨消しスタジオ" "Sumikeshi Studio"
$Tell = Msg "この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。" "A screenshot of this window may help investigate the cause."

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

# 前のバージョンを32ビットの PowerShell からすべてのユーザー向けに入れたときの場所（Program Files (x86) と、
# WOW6432Node の登録）。今のバージョンは、32ビットの PowerShell ではインストールしない（Test-Wow64）ので、ここにあるものは
# 前のバージョンで、すべてのユーザー向けの更新で置き換える（そのままでは、アプリの一覧に2つ並び、32ビットの場所のものは
# 設定の画面からアンインストールできない）
$X86Dir = if (${env:ProgramFiles(x86)}) { Join-Path ${env:ProgramFiles(x86)} $AppDirName } else { "" }
$X86Key = $UninstallKey -replace "^Software\\", "Software\WOW6432Node\"

function Test-X86Install { return ($X86Dir -and (Test-Path -LiteralPath $X86Dir)) -or (Test-Path "HKLM:\$X86Key") }

# 32ビットの場所の前のバージョンを消す（管理者権限の段階）。なければ何もしない。動いているか消せなければ、文を出して $false
function Remove-X86Install {
    if (-not (Test-X86Install)) { return $true }
    $Stop = (Msg "前のバージョンの墨消しスタジオ（{0}）を削除できないため、中止しました。墨消しスタジオを閉じてから、もう一度実行してください。" "Setup stopped because the previous version of Sumikeshi Studio ({0}) could not be deleted. Close Sumikeshi Studio, and then run this again.") -f $X86Dir
    if ($X86Dir -and (Get-ToolUsers $X86Dir -AllUsers).Count -gt 0) { Write-Host $Stop; return $false }
    try {
        if ($X86Dir -and (Test-Path -LiteralPath $X86Dir)) { Remove-Item -LiteralPath $X86Dir -Recurse -Force }
        if (Test-Path "HKLM:\$X86Key") { Remove-Item -Path "HKLM:\$X86Key" -Recurse -Force }
    } catch { Write-Host $Stop; return $false }
    Write-Host ((Msg "前のバージョンの墨消しスタジオ（{0}）を削除しました。" "Removed the previous version of Sumikeshi Studio ({0}).") -f $X86Dir)
    return $true
}

# 前に途中で止まったときに残ったフォルダ（.new・.old）を消す。導入先がなく .old があるとき（入れ替えと、前の導入を元に
# 戻す処理の両方が失敗した後）は、.old を消さずに導入先の名前に戻す（.old が前の導入で、消すと、この導入が止まったときに
# 使えるものがなくなる）。消せなければ（アプリが動いている・エクスプローラーでそのフォルダを開いているなど）、閉じるものと
# 次にすることを出して $false を返す
function Remove-Leftovers([string]$Dir) {
    if ((Test-Path -LiteralPath "$Dir.old") -and -not (Test-Path -LiteralPath $Dir)) {
        Rename-Item -LiteralPath "$Dir.old" -NewName (Split-Path $Dir -Leaf)
    }
    foreach ($Path in @("$Dir.new", "$Dir.old")) {
        if (-not (Test-Path -LiteralPath $Path)) { continue }
        try {
            Remove-Item -LiteralPath $Path -Recurse -Force
        } catch {
            Write-Host ((Msg "前回のインストールで残ったフォルダ（{0}）を削除できず、インストールを中止しました。" "Setup was stopped because the folder left by the previous installation ({0}) could not be deleted.") -f $Path)
            Write-Host (Msg "墨消しスタジオを閉じてください。上のフォルダをウィンドウで開いている場合は、そのウィンドウも閉じてください。" "Close Sumikeshi Studio. If the folder above is open in a window, close that window as well.")
            Write-Host (Msg "その後、もう一度 install.bat を実行してください。" "Then run install.bat again.")
            Write-Host (Msg "それでもインストールが完了しない場合は、PC を再起動してから実行してください。" "If setup still does not finish, restart the PC and then run it again.")
            return $false
        }
    }
    return $true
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

# 本体（app.zip）を導入先 Dir に入れる：空きを確かめ、Dir.new に展開してファイルの数を app.json と比べてから、前の導入を
# Dir.old に名前を変え、Dir.new を Dir に名前を変える。どこかで止まったときは、Dir.new を消して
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
            $Ok = $true
        }
    } catch {
        Write-Host ($Cannot -f $New, $_.Exception.Message)
        $Ok = $false
    }
    $HadOld = $false
    if ($Ok -and (Test-Path -LiteralPath $Dir)) {
        try { Rename-Item -LiteralPath $Dir -NewName (Split-Path $Old -Leaf); $HadOld = $true } catch {
            Write-Host ((Msg "インストール先（{0}）のファイルが使われているため、中止しました。墨消しスタジオやエクスプローラーなど、そのフォルダのファイルを開いているものを閉じてから、もう一度実行してください。" "Stopped because files in {0} are in use. Close Sumikeshi Studio and anything else that has files in that folder open, and then run this again.") -f $Dir)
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
        Write-Host ((Msg "インストール先（{0}）を新しいファイルに入れ替えられず、前のインストールも元に戻せなかったため、中止しました（{1}）。墨消しスタジオを使う前に、フォルダ {2} の名前を {3} に戻すか、もう一度インストールしてください。" "Stopped because {0} could not be replaced with the new files, and the previous installation could not be restored ({1}). Before using Sumikeshi Studio, rename the folder {2} to {3}, or install again.") -f $Dir, $Reason, $Old, (Split-Path $Dir -Leaf))
    } elseif ($HadOld) {
        Write-Host ((Msg "インストール先（{0}）を新しいファイルに入れ替えられなかったため、中止しました（{1}）。前のインストールは、そのままです。少し待ってから、もう一度実行してください。" "Stopped because {0} could not be replaced with the new files ({1}). The previous installation is unchanged. Wait a moment, and then run this again.") -f $Dir, $Reason)
    } else {
        Write-Host ((Msg "インストール先（{0}）に新しいファイルを置けなかったため、中止しました（{1}）。少し待ってから、もう一度実行してください。" "Stopped because the new files could not be placed in {0} ({1}). Wait a moment, and then run this again.") -f $Dir, $Reason)
    }
    return $false
}

# アプリの一覧に登録する（Hive は HKCU か HKLM）
function Register-App([string]$Hive, [string]$Dir, [string]$Name, [string]$Version) {
    $Key = "${Hive}:\$UninstallKey"
    New-Item -Path $Key -Force | Out-Null
    # アンインストールは、cmd.exe で uninstall.bat を起動する（PowerShell が uninstall.ps1 を読み込めなかったとき、uninstall.bat が
    # 文を出して待つため。/s は、/c の後の外側の引用符だけを外させる）
    $Cmd = Join-Path ([Environment]::SystemDirectory) "cmd.exe"
    $Size = [int]((Get-ChildItem -LiteralPath $Dir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1KB)
    $Values = [ordered]@{
        "DisplayName"     = $Name
        "DisplayVersion"  = $Version
        "Publisher"       = $Publisher
        "InstallLocation" = $Dir
        "InstallDate"     = (Get-Date).ToString("yyyyMMdd", [Globalization.CultureInfo]::InvariantCulture)
        "DisplayIcon"     = "$(Join-Path $Dir $IconFile),0"
        "UninstallString" = "`"$Cmd`" /d /s /c `"`"$(Join-Path $Dir 'uninstall.bat')`"`""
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
    Write-Host ((Msg "墨消しスタジオが動いているため、中止しました（起動している人：{0}）。墨消しスタジオを閉じてから、もう一度実行してください。ほかの人がサインインしたまま起動しているときは、閉じてもらうか、サインアウトしてもらってください。" "Stopped because Sumikeshi Studio is running (started by: {0}). Close the app, and then run this again. If another person left it running while signed in, ask them to close it or sign out.") -f ($Users -join ", "))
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
    if (-not $Lock) { Write-Host (Msg "同じインストール先へのインストールかアンインストールが実行中のため、中止しました。実行中の処理が終わってから、もう一度実行してください。" "Stopped because setup or uninstallation for the same installation folder is running. Run this again after it finishes."); return }
    try {
        if (-not (Remove-Leftovers $Dir)) { return }
        $Users = Get-ToolUsers $Dir
        if ($Users.Count -gt 0) { Show-Running $Users; return }
        Show-Update (Get-InstalledVersion "HKCU") $App.version
        if (-not (Install-Files $Dir $App)) { return }
        Register-App "HKCU" $Dir (WinMsg "墨消しスタジオ" "Sumikeshi Studio") $App.version
        $Previous = New-Shortcuts $Dir ([Environment]::GetFolderPath("Desktop")) ([Environment]::GetFolderPath("Programs"))
        Remove-Old $Dir
        Write-Host ((Msg "インストールしました（{0}）。スタートメニューとデスクトップの「{1}」から起動できます。展開したフォルダ（{2}）は、削除してかまいません。" "Installed in {0}. Start the app from `"{1}`" on the Start menu or the desktop. You can delete the extracted folder ({2}).") -f $Dir, $AppName, $Source)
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
    if (-not $Lock) { Write-Host (Msg "同じインストール先へのインストールかアンインストールが実行中のため、中止しました。実行中の処理が終わってから、もう一度実行してください。" "Stopped because setup or uninstallation for the same installation folder is running. Run this again after it finishes."); return }
    try {
        if (-not (Remove-Leftovers $Dir)) { return }
        $Users = Get-ToolUsers $Dir -AllUsers
        if ($Users.Count -gt 0) { Show-Running $Users; return }
        if (-not (Remove-X86Install)) { return }
        Show-Update (Get-InstalledVersion "HKLM") $App.version
        # 新しく書いたファイルは、Program Files の権限を引き継ぐ
        if (-not (Install-Files $Dir $App)) { return }
        Register-App "HKLM" $Dir (WinMsg "墨消しスタジオ（すべてのユーザー）" "Sumikeshi Studio (all users)") $App.version
        New-Shortcuts $Dir ([Environment]::GetFolderPath("CommonDesktopDirectory")) ([Environment]::GetFolderPath("CommonPrograms")) | Out-Null
        Remove-Old $Dir
        $script:ExitCode = 0
        Set-ElevatedResult $ResultFile
    } finally { Exit-InstallLock $Lock }
}

# ---------------------------------------------------------------- 始めの確認と、種類の選び方
# このアカウントから見た、前のインストールの種類（"1"：自分だけ、"2"：すべてのユーザー向け）。どちらもないときと、
# 両方あるときは空（種類を尋ね、選んだ種類の確かめで止める）
function Get-InstalledKind {
    $PerUser = (Test-Path "HKCU:\$UninstallKey") -or (Test-Path -LiteralPath $PerUserDir)
    $AllUsers = (Test-Path "HKLM:\$UninstallKey") -or (Test-Path -LiteralPath $AllUsersDir) -or (Test-X86Install)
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
    if (-not (Test-Choice "Language" $Language @("ja", "en"))) { return }
    if (-not (Test-Choice "WindowsLanguage" $WindowsLanguage @("ja", "en"))) { return }
    if (Test-Wow64) {
        Write-Host (Msg "64ビットの Windows で、32ビットの PowerShell から実行されたため、インストールを中止しました。展開したフォルダの install.bat を、ダブルクリックで実行してください。" "Setup stopped because it was run from 32-bit PowerShell on 64-bit Windows. Run install.bat in the extracted folder by double-clicking it.")
        return
    }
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
        if ((Test-Path "HKLM:\$UninstallKey") -or (Test-Path -LiteralPath $AllUsersDir) -or (Test-X86Install)) {
            $Found = if ((Test-Path "HKLM:\$UninstallKey") -or (Test-Path -LiteralPath $AllUsersDir)) { $AllUsersDir } else { $X86Dir }
            Write-Host ((Msg "この PC には、すべてのユーザー向けの墨消しスタジオがあります（{0}）。自分だけのインストールはしません。すべてのユーザー向けのものを使ってください。" "Sumikeshi Studio for all users is already installed on this PC ({0}). Just-for-me installation is not done. Use the installation for all users.") -f $Found)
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
            Write-Host (Msg "ネットワーク上のフォルダからは、すべてのユーザー向けにインストールできません（管理者権限では、ネットワークのドライブを読めないことがあるため）。この PC の中のフォルダ（「ダウンロード」など）に ZIP を展開してから、もう一度実行してください。" "Setup for all users cannot be run from a network folder (the network drive may not be readable with administrator rights). Extract the ZIP to a folder on this PC (such as your Downloads folder), and then run this again.")
            return
        }
        $Result = New-ResultPath
        $Code = Start-Elevated $PSCommandPath @("-Source", "`"$Source`"", "-Elevated", "-Language", $Lang, "-WindowsLanguage", $WinLang, "-ResultFile", "`"$Result`"") "install"
        $Done = Get-ElevatedResult $Result
        if ($null -eq $Code) { return }
        # 管理者権限の段階が最後まで済んだかは、その段階が書いた結果で決める（ウィンドウを × で閉じると、済んでいても番号が
        # 0 でなくなるため）。結果がなければ番号で決める。済んでいなければ、番号（1 は、その段階の PowerShell が install.ps1 を
        # 読み込めなかったとき）を文で示し、この段階は動いたので、初めの 2 のまま返す（1 を返すと、install.bat が、この段階が
        # 動かなかったと見分けるため）
        if ($Done -or $Code -eq 0) { $script:ExitCode = 0 } elseif ($Code -eq -196608) {
            # Windows PowerShell 5.1 は、-File に渡したスクリプトが見つからないと、この番号（0xFFFD0000）で終わる（公式の文書は
            # なく、公開の報告で知られた値）。管理者権限の段階は別のログオン セッションで動くので、subst で作ったドライブなど、
            # 元の利用者のセッションにだけあるドライブの install.ps1 が見えず、この番号で終わる。そのウィンドウはすぐ閉じて
            # 文を読めないので、この段階で、展開し直す場所を伝える
            Write-Host ((Msg "展開したフォルダ（{0}）からは、すべてのユーザー向けにインストールできませんでした。この PC の中のフォルダ（「ダウンロード」など）に ZIP を展開してから、もう一度実行してください。" "Setup for all users could not be done from the extracted folder ({0}). Extract the ZIP to a folder on this PC (such as your Downloads folder), and then run this again.") -f $Source)
        } else {
            Write-Host ((Msg "すべてのユーザー向けのインストールは、最後まで終わりませんでした（終了の番号 {0}）。管理者権限のウィンドウに出た文を確かめてください。" "Setup for all users did not finish (exit code {0}). Check the messages in the administrator window.") -f $Code)
        }
    }
    if ($script:ExitCode -ne 0) { return }
    Write-Host ((Msg "この PC のすべてのユーザー向けにインストールしました（{0}）。展開したフォルダ（{1}）は、削除してかまいません。" "Installed for all users of this PC in {0}. You can delete the extracted folder ({1}).") -f $AllUsersDir, $Source)
}

# 終了の番号。導入が最後まで済んだときだけ 0 にし、途中で止めたときは 2 のまま返す（1 は、PowerShell がこのスクリプトを
# 読み込めなかったときの番号として、install.bat が見分ける）
$script:ExitCode = 2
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
