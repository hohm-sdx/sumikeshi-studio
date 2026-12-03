# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
# 墨消しスタジオ（Sumikeshi Studio）のアンインストール：プログラムのフォルダ・ショートカット・アプリの一覧の登録を消す。
# 導入した場所（install.ps1 が入れた場所）の scripts\ に入っていて、アプリの一覧のアンインストールか uninstall.bat から
# 起動する。導入の種類は、scripts\ の親のフォルダ（導入した場所）で決める。
# このスクリプトのあるフォルダも消すので、プロセスの今いるフォルダを一時的なフォルダにしてから消す（PowerShell は起動の
# ときにスクリプトをすべて読むので、ファイルを消しても動き続ける）。
# すべてのユーザー向けでは、管理者権限でこのスクリプトを起動し直す（-Elevated）。利用者のデータを消すかは、起動し直す前に、
# アンインストールを始めた利用者の権限で尋ねて消す（管理者権限の段階は、ほかのアカウントとして動くことがあるため）。
# 問いの答えは引数でも渡せる（-Yes・-DeleteData。試験で人の操作なしに流すため）。渡さなかった問いは尋ねる。
# install.ps1 と共通の処理（導入先の値・文の言語・パスの比べ方・管理者権限で起動し直す処理など）は、同じフォルダの common.ps1 にある。
param(
    [switch]$Elevated,
    [string]$Language = "",
    [switch]$Yes,
    [string]$DeleteData = "",
    [string]$ResultFile = "",
    [switch]$NoWait
)
$ErrorActionPreference = "Stop"
# common.ps1 がないか読み込めないときは、展開し直す・インストールし直すよう伝えて、2 で終える（1 で終えると、uninstall.bat が
# 実行ポリシーなどで PowerShell がこのスクリプトを読み込めなかったと見分けて、管理者に見せるよう案内するため）。文の言語を
# 選ぶ Msg は common.ps1 にあるので、.bat の文と同じく、英語と日本語の両方を英語から出す
try { . "$PSScriptRoot\common.ps1" } catch {
    $CommonMissing = @("A file needed for uninstalling (scripts\common.ps1) is missing or could not be read. Reinstall Sumikeshi Studio, and then uninstall it again.", "アンインストールに必要なファイル（scripts\common.ps1）がないか、読み込めません。墨消しスタジオをインストールし直してから、もう一度アンインストールしてください。", "Press Enter to close.", "Enter を押すと閉じます。")
    Write-Host $CommonMissing[0]
    Write-Host $CommonMissing[1]
    if (-not $NoWait) {
        Write-Host ""
        Write-Host $CommonMissing[2]
        Read-Host $CommonMissing[3] | Out-Null
    }
    exit 2
}

$Here = Split-Path -Parent $PSScriptRoot
[IO.Directory]::SetCurrentDirectory($env:TEMP)
Set-Location -LiteralPath $env:TEMP

$Lang = Get-Language $Language

# パスとして読めない値（使えない文字を含むなど）は、違う場所とする
function Test-SamePathQuietly([string]$A, [string]$B) {
    try { return Test-SamePath $A $B } catch { return $false }
}

# 起動の画面で選んだ様式のフォルダ（Get-SavedFormsFolder の値。選んでいなければ ""、読めなければ $null）の場所の種類。DefaultForms は既定の場所。
# データを削除するかを尋ねる前に出す文と、問いの文を選ぶ。"default"：選んでいないか既定の場所、"inside"：データか設定の
# フォルダ（またはその中）で、データと一緒に削除される、"outside"：その外で、削除しない、"unknown"：読めない
function Get-FormsPlace($Forms, [string]$DefaultForms, [string]$Data, [string]$Settings) {
    if ($null -eq $Forms) { return "unknown" }
    if (-not $Forms -or (Test-SamePathQuietly $Forms $DefaultForms)) { return "default" }
    foreach ($Folder in @($Data, $Settings)) {
        try { if ((Test-SamePath $Forms $Folder) -or (Test-Under $Forms $Folder)) { return "inside" } } catch { }
    }
    return "outside"
}

# 前のバージョンの設定のファイル（Qt の QSettings が書いた .ini）の値を、Qt と同じ決まりで読む。読むのは、Qt が文字列を書くときの形だけ：
# \ の後の a b f n r t v " ? ' \ を1文字に戻す。" で囲んだ部分はそのまま（Qt は、カンマ・セミコロン・= か前後の空白を含む
# 値を " で囲む）。" で囲んでいない値は末尾の空白を除く。先頭の @@ は @ にする（Qt は @ で始まる文字列の前に @ を足す）。
# ほかの形（\x などのエスケープ、" の外のカンマ・セミコロン、閉じていない "、@ で始まるほかの値）なら $null
function ConvertFrom-QtIniValue([string]$Value) {
    $EscapeKeys = 'abfnrtv"?''\'
    $EscapeValues = "`a`b`f`n`r`t`v`"?'\"
    $Out = New-Object Text.StringBuilder
    $InQuotes = $false
    $Quoted = $false
    $Value = $Value.TrimStart(" ", "`t")
    $i = 0
    while ($i -lt $Value.Length) {
        $c = $Value[$i]
        if ($c -eq [char]"\") {
            if ($i + 1 -ge $Value.Length) { return $null }
            $k = $EscapeKeys.IndexOf($Value[$i + 1])
            if ($k -lt 0) { return $null }
            [void]$Out.Append($EscapeValues[$k])
            $i += 2
            continue
        }
        if ($c -eq [char]'"') { $InQuotes = -not $InQuotes; $Quoted = $true; $i++; continue }
        if ((-not $InQuotes) -and ($c -eq [char]"," -or $c -eq [char]";")) { return $null }
        [void]$Out.Append($c)
        $i++
    }
    if ($InQuotes) { return $null }
    $Text = $Out.ToString()
    if (-not $Quoted) { $Text = $Text.TrimEnd(" ", "`t") }
    if ($Text.StartsWith("@@")) { return $Text.Substring(1) }
    if ($Text.StartsWith("@")) { return $null }
    return $Text
}

# 前のバージョンの設定のファイルの [forms] の folder。選んでいなければ ""、読めなければ $null
function Read-FormsFolder([string]$Ini) {
    if (-not (Test-Path -LiteralPath $Ini)) { return "" }
    try { $Lines = Get-Content -LiteralPath $Ini -Encoding UTF8 -ErrorAction Stop } catch { return $null }
    $Section = ""
    $Value = $null
    foreach ($Line in $Lines) {
        $Text = $Line.Trim()
        if ($Text -match '^\[(.*)\]$') { $Section = $Matches[1]; continue }
        if ($Section -ceq "forms" -and $Text -cmatch '^folder\s*=(.*)$') { $Value = $Matches[1] }
    }
    if ($null -eq $Value) { return "" }
    return ConvertFrom-QtIniValue $Value
}

# 起動の画面で選んだ様式のフォルダ（設定のフォルダ Settings の settings.json の forms/folder。settings.json がなければ、前の
# バージョンの設定のファイル SumikeshiStudio.ini を Read-FormsFolder で読む）。選んでいなければ ""、読めなければ $null（settings.json
# が JSON として読めないときと、値が文字列でないとき）
function Get-SavedFormsFolder([string]$Settings) {
    $Json = Join-Path $Settings "settings.json"
    if (-not (Test-Path -LiteralPath $Json)) { return Read-FormsFolder (Join-Path $Settings "SumikeshiStudio.ini") }
    try { $Value = ([IO.File]::ReadAllText($Json, [Text.Encoding]::UTF8) | ConvertFrom-Json -ErrorAction Stop).'forms/folder' } catch { return $null }
    if ($null -eq $Value) { return "" }
    if ($Value -is [string]) { return $Value }
    return $null
}

# 「Y」と答えたときだけ真（何も入力しなければ「いいえ」）
function Read-Yes([string]$Question) {
    $Answer = (Read-Host $Question).Normalize([Text.NormalizationForm]::FormKC).Trim().ToLower()
    return $Answer -in @("y", "yes")
}

# プログラムを消す（自分だけは管理者権限のない段階、すべてのユーザー向けは管理者権限の段階で呼ぶ）。消せたら $true
function Remove-Program([string]$Dir, [string]$Hive, [string]$Desktop, [string]$Programs, [switch]$AllUsers) {
    # 同じインストール先へのインストールと同時に動かさない（インストールが展開している .new と、入れたばかりのインストール先を
    # 消さないように）。問いに答えた後の、消す処理のあいだだけ取る
    $Lock = Enter-InstallLock $Dir
    if (-not $Lock) {
        Write-Host (Msg "同じインストール先へのインストールかアンインストールが実行中のため、アンインストールしませんでした。実行中の処理が終わってから、もう一度アンインストールしてください。" "Nothing was uninstalled because setup or uninstallation for the same installation folder is running. After it finishes, uninstall again.")
        return $false
    }
    try {
        $Users = Get-ToolUsers $Dir -AllUsers:$AllUsers
        if ($Users.Count -gt 0) {
            Write-Host ((Msg "墨消しスタジオが動いているため、中止しました（起動している人：{0}）。墨消しスタジオを閉じてから、もう一度実行してください。ほかの人がサインインしたまま起動しているときは、閉じてもらうか、サインアウトしてもらってください。" "Stopped because Sumikeshi Studio is running (started by: {0}). Close the app, and then run this again. If another person left it running while signed in, ask them to close it or sign out.") -f ($Users -join ", "))
            return $false
        }
        # 名前を変えられなければ、使われているファイルがある。ここまでは何も消していない（アプリの一覧から消えて
        # ファイルだけが残ることを避けるため、一覧の登録は、名前を変えた後に消す）
        $Old = "$Dir.old"
        if (Test-Path -LiteralPath $Old) { Remove-Item -LiteralPath $Old -Recurse -Force }
        try { Rename-Item -LiteralPath $Dir -NewName (Split-Path $Old -Leaf) } catch {
            Write-Host ((Msg "インストール先（{0}）のファイルが使われているため、中止しました。墨消しスタジオやエクスプローラーなど、そのフォルダのファイルを開いているものを閉じてから、もう一度実行してください。" "Stopped because files in {0} are in use. Close Sumikeshi Studio and anything else that has files in that folder open, and then run this again.") -f $Dir)
            return $false
        }
        foreach ($Folder in @($Desktop, $Programs)) {
            foreach ($Name in $AppNames) {
                $Link = Join-Path $Folder "$Name.lnk"
                if (Test-Path -LiteralPath $Link) { Remove-Item -LiteralPath $Link }
            }
        }
        if (Test-Path "${Hive}:\$UninstallKey") { Remove-Item -Path "${Hive}:\$UninstallKey" -Recurse -Force }
        # 前のインストールが途中で止まって残した .new も消す（本体を展開した大きさのフォルダが残らないように）
        foreach ($Left in @($Old, "$Dir.new")) {
            if (-not (Test-Path -LiteralPath $Left)) { continue }
            try { Remove-Item -LiteralPath $Left -Recurse -Force } catch {
                Write-Host ((Msg "{0} を削除できませんでした。手で削除してください。" "Could not delete {0}. Delete it manually.") -f $Left)
            }
        }
        return $true
    } finally { Exit-InstallLock $Lock }
}

function Invoke-Main {
    if (-not (Test-Choice "DeleteData" $DeleteData @("y", "n"))) { return }
    if (-not (Test-Choice "Language" $Language @("ja", "en"))) { return }
    if (Test-Wow64) {
        Write-Host (Msg "64ビットの Windows で、32ビットの PowerShell から実行されたため、アンインストールを中止しました。インストールしたフォルダの uninstall.bat を、ダブルクリックで実行してください。" "Uninstallation stopped because it was run from 32-bit PowerShell on 64-bit Windows. Run uninstall.bat in the installation folder by double-clicking it.")
        return
    }
    if (Test-SamePath $Here $AllUsersDir) { $AllUsers = $true }
    elseif ((-not $Elevated) -and (Test-SamePath $Here $PerUserDir)) { $AllUsers = $false }
    else {
        Write-Host ((Msg "このスクリプトは、インストールした場所（{0} か {1}）にないため、アンインストールしません。" "This script is not in an installation folder ({0} or {1}), so nothing is uninstalled.") -f $PerUserDir, $AllUsersDir)
        return
    }
    if ($Elevated) {
        if (Remove-Program $AllUsersDir "HKLM" ([Environment]::GetFolderPath("CommonDesktopDirectory")) ([Environment]::GetFolderPath("CommonPrograms")) -AllUsers) {
            $script:ExitCode = 0
            Set-ElevatedResult $ResultFile
        }
        return
    }
    if (-not $Yes -and -not (Read-Yes ((Msg "墨消しスタジオ（{0}）をアンインストールしますか？ アンインストールするときは Y を入力して Enter を押してください（何も入力せずに Enter を押すとやめます）。[y/N]" "Uninstall Sumikeshi Studio ({0})? To uninstall, type Y and press Enter (pressing Enter alone cancels). [y/N]") -f $Here))) {
        Write-Host (Msg "アンインストールしませんでした。" "Nothing was uninstalled.")
        $script:ExitCode = 0
        return
    }
    $Data = Join-Path $env:LOCALAPPDATA "SumikeshiStudio"
    $Settings = Join-Path $env:APPDATA "SumikeshiStudio"
    $RemoveData = $false
    if ((Test-Path -LiteralPath $Data) -or (Test-Path -LiteralPath $Settings)) {
        # 起動の画面で既定の場所と違う様式のフォルダを選んでいれば、削除するかどうかを示す。データか設定のフォルダの中に
        # あれば、データと一緒に削除されるので、問いの文に入れる
        $Forms = Get-SavedFormsFolder $Settings
        $DefaultForms = Join-Path $Data "forms"
        $Place = Get-FormsPlace $Forms $DefaultForms $Data $Settings
        if ($Place -eq "unknown") {
            Write-Host ((Msg "起動の画面で選んだ様式のフォルダは、{0} か {1} の中にあれば削除し、ほかの場所にあれば削除しません。" "The forms folder selected on the start screen is deleted if it is in {0} or {1}, and is not deleted if it is elsewhere.") -f $Data, $Settings)
        } elseif ($Place -eq "outside") {
            Write-Host ((Msg "様式のフォルダ（{0}）は、既定の場所でないので削除しません。" "The forms folder ({0}) is not the default location, so it is not deleted.") -f $Forms)
        }
        if ($DeleteData) { $RemoveData = $DeleteData -eq "y" } elseif ($Place -eq "inside") {
            $RemoveData = Read-Yes ((Msg "このアカウントの作業ログ・設定・様式（{0}、{1}。起動の画面で選んだ様式のフォルダ {2} を含む）も削除しますか？ 削除するときは Y を入力して Enter を押してください（何も入力せずに Enter を押すと残します）。[y/N]" "Also delete the work log, settings, and forms for this account ({0}, {1}, including the forms folder selected on the start screen, {2})? To delete them, type Y and press Enter (pressing Enter alone keeps them). [y/N]") -f $Data, $Settings, $Forms)
        } else {
            $RemoveData = Read-Yes ((Msg "このアカウントの作業ログ・設定・既定の場所の様式（{0}、{1}）も削除しますか？ 削除するときは Y を入力して Enter を押してください（何も入力せずに Enter を押すと残します）。[y/N]" "Also delete the work log, settings, and forms in the default location for this account ({0}, {1})? To delete them, type Y and press Enter (pressing Enter alone keeps them). [y/N]") -f $Data, $Settings)
        }
    }
    if ($AllUsers -and -not (Test-Elevated)) {
        # プログラムを消せたかは、管理者権限の段階が書いた結果で決める（ウィンドウを × で閉じると、消せていても番号が 0 で
        # なくなり、削除すると答えたデータが残るため）。結果がなければ番号で決める
        $Result = New-ResultPath
        $Code = Start-Elevated $PSCommandPath @("-Elevated", "-Language", $Lang, "-ResultFile", "`"$Result`"") "uninstall"
        if (-not (Get-ElevatedResult $Result) -and $Code -ne 0) { return }
    } elseif ($AllUsers) {
        if (-not (Remove-Program $AllUsersDir "HKLM" ([Environment]::GetFolderPath("CommonDesktopDirectory")) ([Environment]::GetFolderPath("CommonPrograms")) -AllUsers)) { return }
    } else {
        if (-not (Remove-Program $PerUserDir "HKCU" ([Environment]::GetFolderPath("Desktop")) ([Environment]::GetFolderPath("Programs")))) { return }
    }
    if ($RemoveData) {
        foreach ($Path in @($Data, $Settings)) {
            try { if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force } } catch {
                Write-Host ((Msg "{0} を削除できませんでした。手で削除してください。" "Could not delete {0}. Delete it manually.") -f $Path)
            }
        }
    }
    Write-Host (Msg "アンインストールしました。" "Uninstalled.")
    if ($AllUsers) { Write-Host (Msg "ほかのユーザーの作業ログ・設定・様式は残っています。要らなければ、各ユーザーの C:\Users\（ユーザー名）\AppData\Local\SumikeshiStudio と C:\Users\（ユーザー名）\AppData\Roaming\SumikeshiStudio を削除してください。" "The work logs, settings, and forms of other users remain. If they are not needed, delete C:\Users\<user name>\AppData\Local\SumikeshiStudio and C:\Users\<user name>\AppData\Roaming\SumikeshiStudio for each user.") }
    $script:ExitCode = 0
}

# 終了の番号。最後まで済んだとき（やめると答えたときを含む）だけ 0 にし、途中で止めたときは 2 のまま返す（1 は、PowerShell が
# このスクリプトを読み込めなかったときの番号として、uninstall.bat が見分ける）
$script:ExitCode = 2
try {
    Invoke-Main
} catch {
    Write-Host ((Msg "アンインストールの途中で、思わぬエラーが起きました（{0}）。この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。" "An unexpected error occurred during uninstallation ({0}). A screenshot of this window may help investigate the cause.") -f $_.Exception.Message)
} finally {
    if (-not $NoWait) {
        Write-Host ""
        Read-Host (Msg "Enter を押すと閉じます。" "Press Enter to close.") | Out-Null
    }
}
exit $script:ExitCode
