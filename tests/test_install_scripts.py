# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""導入とアンインストールのスクリプト（windows/install.bat・scripts/install.ps1・uninstall.bat・scripts/uninstall.ps1）のテスト

Windows PowerShell 5.1 と Windows の部品はこの環境で動かせないので（pwsh で構文の解析と関数の一部は動かせる）、スクリプトの
文を読んで、決めた動き（止める条件、出す文、アプリの一覧の鍵と値、ショートカットの場所、Python の起動のしかた）を確かめる。
本体の ZIP の確かめ・展開・入れ替えは、pwsh で関数を動かして確かめる。動きそのもの（Windows PowerShell 5.1 の展開・UAC・
レジストリ・ショートカット）は、Windows の PC で、試験用のパッケージで確かめる。
"""

import json
import re
import subprocess
from pathlib import Path

import pytest
from powershell import (
    PWSH,
    PWSH_MISSING,
    code_only,
    parse_errors,
    ps7_syntax,
    pwsh_env,
    run_json,
    shadowed,
)
from test_setup_scripts import NOT_MESSAGES, message_problems, read

from sumikeshi_studio import datadir

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "windows"
INSTALL = WINDOWS / "scripts" / "install.ps1"
# Msg の形でなくてよい、日本語の文字がある行と、その理由
ALLOWED = NOT_MESSAGES
NETWORK = (
    "Invoke-WebRequest",
    "Invoke-RestMethod",
    "WebClient",
    "BitsTransfer",
    "DownloadFile",
)
# .bat が使う PowerShell を決める行：決まった場所（%SystemRoot% の下）のものを使い、なければ PATH のフォルダだけから探す
# （名前だけで起動すると、cmd は今いるフォルダを先に探し、そこに置かれた powershell.exe などが動くため）。%%~$PATH: は
# PATH のフォルダだけを探す。どちらにもなければ、文を出して 1 で終える
FIND_POWERSHELL = [
    "setlocal",
    'set "SUMIKESHI_POWERSHELL=%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"',
    'if not exist "%SUMIKESHI_POWERSHELL%" for %%P in (powershell.exe) do set "SUMIKESHI_POWERSHELL=%%~$PATH:P"',
    "if not defined SUMIKESHI_POWERSHELL goto missing",
]
# 見つからないときの文は、英語の行を先にする（コンソールの文字コードが 65001 のとき、CP932 の行の後の行が正しく読まれる
# かわからないため）
POWERSHELL_MISSING = [
    ":missing",
    "echo Stopped because Windows PowerShell was not found.",
    "echo Windows PowerShell が見つからないため、中止しました。",
    "pause",
    "exit /b 1",
]


def bat_commands(path: Path) -> list[str]:
    """.bat のコマンドの行（@echo と rem の行を除く）。改行は CRLF だけ。cmd は .bat をコンソールの文字コードで読むので、
    ASCII だけで書く。ただし、PowerShell が見つからないときの日本語の文の1行だけは CP932（日本語の Windows で読める
    ように。2バイト目に cmd の記号を含む字は使わない）。rem の行にも cmd が読む記号を書かない"""
    data = path.read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n") > 0
    lines = data.decode("cp932").split("\r\n")
    japanese = [s for s in lines if not s.isascii()]
    assert japanese in ([], [POWERSHELL_MISSING[2]])
    # その行のバイト列（CP932）に cmd の記号と \ がない（2バイト目がそれに当たる字は、ほかの文字コードのコンソールで
    # 記号として読まれる）
    for line in japanese:
        assert not re.search(rb'[&|<>^%"()!\\]', line.encode("cp932")), line
    assert not [s for s in lines if s.startswith("rem ") and re.search(r"[<>|&]", s)]
    commands = [s for s in lines if s and not s.lower().startswith(("@echo", "rem "))]
    # setlocal は今いるフォルダも保存し、バッチ ファイルを抜けるとき（(goto) を含む）に戻すので、今いるフォルダを
    # 移すのは (goto) の後
    for c in commands:
        if "setlocal" in commands and 'cd /d "%TEMP%"' in c:
            assert c.index("(goto) 2>nul") < c.index('cd /d "%TEMP%"'), c
    return commands


def script(path: Path = INSTALL) -> str:
    return read(path).replace("\r\n", "\n")


def body(text: str, name: str) -> str:
    """関数 name の本体（1文字目の「}」の行まで）"""
    start = text.index(f"function {name}")
    return text[start : text.index("\n}\n", start) + 2]


def test_install_messages_are_in_both_languages():
    """導入が出す文は、すべて Msg "日本語" "英語" の形で、英語の側に日本語がなく、値の番号が両方で同じ"""
    assert message_problems(script(), ALLOWED) == []


@pytest.mark.parametrize("name", ["install.ps1", "uninstall.ps1"])
def test_scripts_brackets_are_balanced(name):
    """文字列とコメントの外の (){}[] が対応している（pwsh がない環境でも、構文の誤りのうち、かっこの数え誤りを
    文から見つける。閉じかっこが1つ足りないだけで、Windows の PowerShell はスクリプトを1行も動かさない）"""
    stack = []
    for n, line in enumerate(
        code_only(script(WINDOWS / "scripts" / name)).split("\n"), 1
    ):
        for c in line:
            if c in "({[":
                stack.append((c, n))
            elif c in ")}]":
                want = {")": "(", "}": "{", "]": "["}[c]
                assert stack and stack[-1][0] == want, (
                    f"{n}行の {c}（開いたもの：{stack[-1:]}）"
                )
                stack.pop()
    assert not stack, f"閉じていない：{stack}"


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_scripts_parse_without_errors(tmp_path):
    """windows/scripts/ の .ps1 は、PowerShell の構文の解析で誤りがない（0.3.0rc4 では閉じかっこが1つ足りず、Windows の
    PowerShell が install.ps1 を1行も動かさなかった）"""
    paths = [WINDOWS / "scripts" / n for n in ("install.ps1", "uninstall.ps1")]
    assert parse_errors(paths, tmp_path) == {str(p): [] for p in paths}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_parse_errors_finds_missing_parenthesis(tmp_path):
    """構文の解析は、閉じかっこの足りない行を誤りとして見つける（0.3.0rc4 の誤りと同じ形）"""
    bad = tmp_path / "bad.ps1"
    bad.write_text(
        'Write-Host ((Msg "日本語" "English") -f $a, ($b -join ", ")\n', "utf-8-sig"
    )
    (errors,) = parse_errors([bad], tmp_path / "work").values()
    assert errors and "MissingEndParenthesis" in " ".join(errors)


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize("name", ["install.ps1", "uninstall.ps1"])
def test_scripts_do_not_hide_script_variables(name, tmp_path):
    """導入とアンインストールのスクリプトの関数は、スクリプト全体の変数（ほかの関数が $script: を付けずに読むもの）と同じ
    名前を、引数にも代入にも使わない（PowerShell の変数は、呼んだ関数の変数が呼ばれた関数からも見え、名前の大文字・
    小文字を区別しないので、呼ばれた関数が別の値を読むことになる）"""
    assert shadowed([WINDOWS / "scripts" / name], tmp_path) == []


@pytest.mark.parametrize("name", ["install.ps1", "uninstall.ps1"])
def test_scripts_use_only_windows_powershell_51_syntax(name):
    """windows/scripts/ の .ps1 は、Windows に標準で入っている Windows PowerShell 5.1 にない演算子（PowerShell 7 で足されたもの）を使わない"""
    assert ps7_syntax(script(WINDOWS / "scripts" / name)) == []


def test_ps7_syntax_finds_operators_outside_strings_and_comments():
    """5.1 にない演算子を、文字列とコメントの外でだけ見つける（$? と、文字列の中の ? や && は数えない）"""
    lines = [
        "a && b",
        "a || b",
        "$x = $y ?? 1",
        "$x ??= 1",
        "${x}?.Name",
        "${x}?[0]",
        "$v = $ok ? 1 : 2",
        'Write-Host "a && b ?? c ? d"',
        "Write-Host 'x || y'",
        "# a && b",
        "if ($?) { $LASTEXITCODE }",
        "$a -match '^a?$'",
    ]
    found = ps7_syntax("\n".join(lines))
    assert [f.split("：")[0] for f in found] == [f"{n}行" for n in range(1, 8)]


def test_install_bat_runs_install_ps1_and_returns_its_code():
    """入口の install.bat は、install.ps1 を動かし、その終了の番号を返す（install.ps1 は展開したフォルダを移さず、変えず、
    消さないので、今いるフォルダを変える必要も、(goto) でバッチ ファイルを抜ける必要もない）。-Source は末尾の \\ の後に . を
    付ける。受け取った引数（%*）は、そのまま install.ps1 に渡す。install.ps1 は scripts\\ にある。改行は CRLF。PowerShell は
    名前だけで起動しない（FIND_POWERSHELL）"""
    run = (
        '"%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File '
        '"%~dp0scripts\\install.ps1" -Source "%~dp0." %*'
    )
    assert bat_commands(WINDOWS / "install.bat") == [
        *FIND_POWERSHELL,
        run,
        "exit /b %errorlevel%",
        *POWERSHELL_MISSING,
    ]


def test_start_bat_passes_no_arguments_and_ends_its_cmd():
    """start.bat は引数を渡さない（開くファイルは、ショートカットか起動の画面にドラッグする。ショートカットは pythonw.exe を
    直接指すので cmd を通らない）。最後に exit（/b なし）で、自分を動かした cmd を終える。ファイルを start.bat に
    ドラッグすると、cmd がその名前を読み、引用符のない「&」を含む名前の後ろを、start.bat が終わった後に別のコマンドとして
    動かすため（引数を渡さないだけでは防げない）"""
    assert bat_commands(WINDOWS / "start.bat") == [
        'start "" "%~dp0python\\pythonw.exe" -I -m sumikeshi_studio',
        "exit",
    ]


def test_elevation_starts_powershell_from_its_own_folder():
    """管理者権限で起動し直すときは、今動いている PowerShell のフォルダ（$PSHOME）の powershell.exe を起動する（名前だけ
    だと、探す場所しだいでほかの powershell.exe が動くおそれがあるため）"""
    for path in (INSTALL, WINDOWS / "scripts" / "uninstall.ps1"):
        text = script(path)
        assert (
            text.count('Start-Process -FilePath (Join-Path $PSHOME "powershell.exe")')
            == 1
        ), path
        assert 'Start-Process -FilePath "powershell.exe"' not in text, path


def test_entrance_bat_files_are_install_and_uninstall():
    """windows/ の一番上の .bat は、導入の入口の install.bat、アンインストールの入口の uninstall.bat、起動の start.bat、
    コマンドラインの sumikeshi-cli.bat の4つ。PowerShell のスクリプトは scripts\\ の install.ps1 と uninstall.ps1 の2つ"""
    assert sorted(p.name for p in WINDOWS.glob("*.bat")) == [
        "install.bat",
        "start.bat",
        "sumikeshi-cli.bat",
        "uninstall.bat",
    ]
    assert sorted(p.name for p in (WINDOWS / "scripts").glob("*.ps1")) == [
        "install.ps1",
        "uninstall.ps1",
    ]


def test_install_shows_previous_folder_only_when_it_remains():
    """前のデスクトップのショートカットが導入先と違う場所を指していれば、その場所（前の形で使っていたフォルダ）を示す。
    そのフォルダがないときと、そのフォルダが今の展開したフォルダのとき（前の形のフォルダに新しい ZIP を展開し直して実行した
    とき。展開したフォルダは削除してかまわないと、その前の文で示す）は示さない"""
    text = script()
    per_user = body(text, "Install-PerUser")
    assert (
        '$Previous = New-Shortcuts $Dir ([Environment]::GetFolderPath("Desktop"))'
        in per_user
    )
    (line,) = [
        s for s in per_user.splitlines() if "前のデスクトップのショートカットは" in s
    ]
    assert line.lstrip().startswith(
        "if ($Previous -and (Test-Path -LiteralPath $Previous) -and -not (Test-SamePath $Previous $Source)) { Write-Host ("
    )
    installed = next(
        s for s in per_user.splitlines() if "インストールしました（{0}）" in s
    )
    assert "展開したフォルダ（{2}）は、削除してかまいません。" in installed
    assert per_user.index(installed) < per_user.index(line)
    shortcuts = body(text, "New-Shortcuts")
    assert (
        "if ($Target -and -not (Test-Under $Target $Dir)) { $Previous = Split-Path (Split-Path $Target) }"
        in shortcuts
    )


def test_install_places_and_app_list_values():
    """導入先とアプリの一覧の鍵はツール（datadir）と同じ。値の名前、発行元とリンク、種類ごとの表示の名前"""
    text = script()
    assert f'$AppDirName = "{datadir.INSTALL_DIR_NAME}"' in text
    assert f'$UninstallKey = "{datadir.UNINSTALL_KEY}"' in text
    assert '$PerUserDir = Join-Path $env:LOCALAPPDATA "Programs\\$AppDirName"' in text
    assert "$AllUsersDir = Join-Path $env:ProgramFiles $AppDirName" in text
    assert '$Publisher = "Hideki Ohmura"' in text
    assert '$InfoUrl = "https://github.com/hohm-sdx/sumikeshi-studio/releases"' in text
    register = body(text, "Register-App")
    for name in ("DisplayName", "DisplayVersion", "Publisher", "InstallLocation",
                 "InstallDate", "DisplayIcon", "UninstallString", "URLInfoAbout"):  # fmt: skip
        assert f'"{name}"' in register, name
    for name in ("NoModify", "NoRepair", "EstimatedSize"):
        assert f'"{name}" = ' in register, name
    assert "-PropertyType DWord" in register
    # アンインストールのコマンドは、導入先の scripts\ の uninstall.ps1 を指す（更新でも登録し直す）
    assert "$(Join-Path $Dir 'scripts\\uninstall.ps1')" in register
    assert (
        'Register-App "HKCU" $Dir (WinMsg "墨消しスタジオ" "Sumikeshi Studio")' in text
    )
    assert (
        'Register-App "HKLM" $Dir (WinMsg "墨消しスタジオ（すべてのユーザー）" "Sumikeshi Studio (all users)")'
        in text
    )


def test_install_stops_on_mixed_or_elevated_just_for_me():
    """自分だけ：管理者として実行されていれば止め、すべてのユーザー向けがあれば止める。すべてのユーザー：この利用者の
    自分だけの導入があれば止める。どちらも、導入を始める前に止める"""
    main = body(script(), "Invoke-Main")
    just_me = main[main.index('if ($Choice -eq "1")') :]
    just_me = just_me[: just_me.index("Install-PerUser")]
    assert "if (Test-Elevated)" in just_me
    assert (
        'if ((Test-Path "HKLM:\\$UninstallKey") -or (Test-Path -LiteralPath $AllUsersDir))'
        in just_me
    )
    rest = main[main.index("Install-PerUser $App") :]
    mixed = 'if ((Test-Path "HKCU:\\$UninstallKey") -or (Test-Path -LiteralPath $PerUserDir))'
    assert (
        rest.index(mixed) < rest.index("Install-AllUsers") < rest.index("-Verb RunAs")
    )
    assert 'if (-not $Choice) { $Choice = "1" }' in main  # 何も入力しなければ自分だけ


def test_install_stops_on_installed_or_network_source():
    """導入したフォルダ（導入先と、その .old・.new）の中から実行したときは、何かをする前に止める。すべての
    ユーザー向けは、ネットワーク上のフォルダ（UNC パスか、ネットワークのドライブ）からなら、管理者権限に切り替える
    前に止める。管理者権限の段階が最後まで終わらなければ、元のウィンドウに終了の番号を示す"""
    text = script()
    installed = body(text, "Get-InstalledFolder")
    assert "@($PerUserDir, $AllUsersDir)" in installed
    assert '@($Dir, "$Dir.old", "$Dir.new")' in installed
    assert "(Test-SamePath $Path $Folder) -or (Test-Under $Path $Folder)" in installed
    network = body(text, "Test-NetworkPath")
    assert (
        '$Path.StartsWith("\\\\")' in network and "[IO.DriveType]::Network" in network
    )
    main = body(text, "Invoke-Main")
    assert main.index("if (Get-InstalledFolder $Source)") < main.index(
        "$App = Read-AppPackage"
    )
    rest = main[main.index("Install-PerUser $App") :]
    assert rest.index("if (Test-NetworkPath $Source)") < rest.index("-Verb RunAs")
    after = rest[rest.index("-Verb RunAs") :]
    assert "最後まで終わりませんでした（終了の番号 {0}）" in after


def test_install_never_changes_extracted_folder():
    """install.ps1 は、展開したフォルダ（-Source）を移さず、コピーせず、消さず、何も書き込まない（読むのは app\\app.json と
    app\\app.zip だけ）。そのため、展開したフォルダの中身（配布用パッケージにないもの・リンク）と置き場所（ドライブの直下）を
    確かめない。本体の ZIP を確かめてから（Read-AppPackage）、種類を尋ねる"""
    text = script()
    code = code_only(text)
    for word in (
        "Move-Item",
        "Copy-Item",
        "$PackageItems",
        "Test-DriveRoot",
        "Get-ForeignItems",
    ):
        assert word not in code, word
    for line in code.splitlines():
        if "$Source" in line:
            assert not re.search(
                r"(Remove-Item|Rename-Item|Set-Content|New-Item|Out-File)", line
            ), line
    assert '$AppZip = Join-Path $Source "app\\app.zip"' in text
    assert '$AppJson = Join-Path $Source "app\\app.json"' in text
    main = body(text, "Invoke-Main")
    assert main.index("$App = Read-AppPackage") < main.index("$Choice = Get-KindAnswer")
    assert main.index("$App = Read-AppPackage") < main.index(
        "if ($Elevated) { Install-AllUsers $App; return }"
    )


def test_install_kinds_do_their_own_steps():
    """自分だけ：自分のプロセスを見て、本体を展開して入れ（Install-Files）、HKCU、その利用者のデスクトップとスタートメニュー、
    サンプルの様式の問い（名前と年分）。すべてのユーザー：PC 全体のプロセスを見て、同じく本体を展開して入れ、HKLM、共通の
    デスクトップとすべてのユーザーのスタートメニュー。利用者ごとのことはしない。バージョンは app.json の値"""
    text = script()
    per_user = body(text, "Install-PerUser")
    assert per_user.index("Get-ToolUsers $Dir\n") < per_user.index(
        "Install-Files $Dir $App"
    )
    assert (
        'GetFolderPath("Desktop")' in per_user
        and 'GetFolderPath("Programs")' in per_user
    )
    assert '"sumikeshi_studio.forminstall", "--years"' in per_user
    all_users = body(text, "Install-AllUsers")
    assert all_users.index("Get-ToolUsers $Dir -AllUsers") < all_users.index(
        "Install-Files $Dir $App"
    )
    assert 'GetFolderPath("CommonDesktopDirectory")' in all_users
    assert 'GetFolderPath("CommonPrograms")' in all_users
    for per_user_thing in (
        "forminstall",
        "LOCALAPPDATA",
        "APPDATA",
        'GetFolderPath("Desktop")',
        "HKCU",
    ):
        assert per_user_thing not in all_users, per_user_thing
    for kind in (per_user, all_users):
        assert "$App.version" in kind and "Invoke-Compile $Dir" in kind
        assert kind.index("Install-Files $Dir $App") < kind.index("Invoke-Compile $Dir")


def test_install_files_check_before_replacing_previous():
    """本体を入れる処理：空きを確かめ、.new に展開し、ファイルの数を app.json と比べ、.new の Python で部品を確かめて
    （Test-AppPython。nativecheck）から、前の導入を .old に名前を変え（変えられなければ使われているとして中止）、.new を導入先に
    名前を変える。どこかで止まったら .new を消す。プロセスは、管理者権限の段階では PC 全体を、そうでなければ自分のものを見る"""
    text = script()
    files = body(text, "Install-Files")
    order = [
        "$Free = Get-FreeBytes",
        "[IO.Compression.ZipFile]::ExtractToDirectory($AppZip, $New)",
        "if ($Count -ne [int]$App.files)",
        "$Ok = Test-AppPython $New (Test-Path -LiteralPath $Dir)",
        "Rename-Item -LiteralPath $Dir -NewName (Split-Path $Old -Leaf)",
        "Remove-Item -LiteralPath $New -Recurse -Force",
        "Rename-Item -LiteralPath $New -NewName (Split-Path $Dir -Leaf)",
    ]
    assert [files.index(w) for w in order] == sorted(files.index(w) for w in order)
    python = body(text, "Test-AppPython")
    assert '$Python = Join-Path $New "python\\python.exe"' in python
    assert python.index('& $Python -I -B -c "pass"') < python.index(
        "sumikeshi_studio.nativecheck"
    )
    assert "if ($Code -eq 20) { return $false }" in python
    users = body(text, "Get-ToolUsers")
    assert "Win32_Process" in users and "GetOwner" in users and "Get-Process" in users


# 本体の ZIP の確かめ（Read-AppPackage）と、本体を入れる処理（Install-Files）を、本物の関数のまま動かす。.new の Python の
# 確かめ（Windows でしか動かない）・空き・名前の変更（使われているとき）・出す文は、見立てに置き換える
INSTALL_FILES_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Test-AppPython([string]$New, [bool]$Previous) { $script:PreviousSeen = $Previous; return -not $script:Blocked }
function Get-FreeBytes([string]$Folder) { return $script:Free }
function Rename-Item {
    param([string]$LiteralPath, [string]$NewName)
    if ($script:InUse -and $LiteralPath -eq $script:Dir) { throw "使われています" }
    if ($script:NewFails -and $LiteralPath -eq "$($script:Dir).new") { throw "新しいファイルが使われています" }
    if ($script:RestoreFails -and $LiteralPath -eq "$($script:Dir).old") { throw "前のファイルが使われています" }
    Microsoft.PowerShell.Management\Rename-Item -LiteralPath $LiteralPath -NewName $NewName
}
$SpaceMargin = 1.25
$work = '<WORK>'
$result = [ordered]@{}
$result.package = [ordered]@{}
foreach ($case in @("ok", "nojson", "nozip", "size", "sha")) {
    $Source = Join-Path $work "package_$case"
    $AppZip = Join-Path $Source "app/app.zip"
    $AppJson = Join-Path $Source "app/app.json"
    $Messages.Clear()
    $App = Read-AppPackage
    $result.package[$case] = [ordered]@{ ok = [bool]$App; files = $(if ($App) { $App.files } else { $null }); messages = @($Messages) }
}
$Source = Join-Path $work "package_ok"
$AppJson = Join-Path $Source "app/app.json"
$result.install = [ordered]@{}
foreach ($case in @("update", "fresh", "count", "blocked", "inuse", "space", "broken", "outside", "swapfail", "restorefail", "freshswapfail")) {
    $AppZip = Join-Path $Source $(if ($case -eq "broken") { "app/broken.zip" } elseif ($case -eq "outside") { "app/outside.zip" } else { "app/app.zip" })
    $App = [IO.File]::ReadAllText($AppJson) | ConvertFrom-Json
    if ($case -eq "count") { $App.files = 99 }
    $base = Join-Path $work "install_$case"
    $Dir = Join-Path $base "SumikeshiStudio"
    if ($case -notin @("fresh", "freshswapfail")) {
        New-Item -ItemType Directory -Force -Path $Dir | Out-Null
        foreach ($n in @("setup.bat", "start.bat")) { Set-Content -LiteralPath (Join-Path $Dir $n) "old" }
    }
    $Blocked = $case -eq "blocked"
    $InUse = $case -eq "inuse"
    $NewFails = $case -in @("swapfail", "restorefail", "freshswapfail")
    $RestoreFails = $case -eq "restorefail"
    $Free = $(if ($case -eq "space") { 1 } else { [long]1e15 })
    $Messages.Clear()
    $PreviousSeen = $null
    $ok = Install-Files $Dir $App
    # 導入の手順と同じく、前の導入（.old）を消すのは、入れ終わったときだけ
    if ($ok) { Remove-Old $Dir }
    $result.install[$case] = [ordered]@{
        ok = $ok
        files = @(if (Test-Path -LiteralPath $Dir) { Get-ChildItem -LiteralPath $Dir -Recurse -File -Name | ForEach-Object { $_.Replace("\", "/") } | Sort-Object })
        leftovers = @(@("$Dir.old", "$Dir.new") | Where-Object { Test-Path -LiteralPath $_ }).Count
        kept = @(if (Test-Path -LiteralPath "$Dir.old") { Get-ChildItem -LiteralPath "$Dir.old" -Recurse -File -Name | ForEach-Object { $_.Replace("\", "/") } | Sort-Object })
        outside = Test-Path -LiteralPath (Join-Path $base "evil.txt")
        previous = $PreviousSeen
        messages = @($Messages)
    }
}
$result | ConvertTo-Json -Depth 5 -Compress
"""


def write_package(
    folder: Path, files: dict[str, str], json_change=None, zip_name="app.zip"
):
    """配布用パッケージに見立てたフォルダ（app\\app.zip と app\\app.json）を作る。json_change で app.json の値を変える"""
    import hashlib
    import zipfile

    app = folder / "app"
    app.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(app / zip_name, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    data = (app / zip_name).read_bytes()
    values = {"version": "9.9.9", "zip": "app.zip", "files": len(files), "bytes": len(data),
              "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip
    if json_change:
        json_change(values)
    if zip_name == "app.zip":
        (app / "app.json").write_text(json.dumps(values), "ascii")


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_install_files_extract_check_and_replace(tmp_path):
    """Read-AppPackage は、app.json があり、app.zip の大きさと SHA-256 が app.json の値と同じときだけ値を返し、そうでなければ
    展開し直すように出して $null。Install-Files は、本体を .new に展開して前の導入と入れ替える（前のバージョンにだけあった
    ファイルは残らない。導入がなければ、そのまま入れる）。ファイルの数が合わない・部品が止められた・使われている・空きが
    足りない・ZIP を展開できない・展開先の外を指す項目があるとき、.new を導入先に名前を変えられないときは、止めて、前の導入を
    そのままにし（.old に名前を変えた後なら、導入先の名前に戻す）、.new を残さない。前の導入を戻すことも失敗したときは、.old を
    残し、その場所と、導入先の名前に戻すことを出す。
    空きが足りないときは、展開する前に止め、何も変えていないと出す。展開先の外を指す項目は、.NET の ExtractToDirectory が拒み、
    外にファイルを書かない（この環境の .NET。Windows PowerShell 5.1 の .NET Framework での動きは、試験用の仮想マシンで確かめる）"""
    files = {
        "start.bat": "new",
        "python/python.exe": "MZ",
        "scripts/uninstall.ps1": "u",
    }
    write_package(tmp_path / "package_ok", files)
    write_package(tmp_path / "package_ok", {}, zip_name="broken.zip")
    (tmp_path / "package_ok" / "app" / "broken.zip").write_bytes(b"PK\\x03\\x04 broken")
    write_package(
        tmp_path / "package_ok",
        {"../evil.txt": "x", "start.bat": "new"},
        zip_name="outside.zip",
    )
    write_package(tmp_path / "package_nojson", files)
    (tmp_path / "package_nojson" / "app" / "app.json").unlink()
    write_package(tmp_path / "package_nozip", files)
    (tmp_path / "package_nozip" / "app" / "app.zip").unlink()
    write_package(
        tmp_path / "package_size", files, lambda v: v.update(bytes=v["bytes"] + 1)
    )
    write_package(tmp_path / "package_sha", files, lambda v: v.update(sha256="0" * 64))
    text = script()
    functions = "\n".join(
        [next(line for line in text.splitlines() if line.startswith("function Msg("))]
        + [
            body(text, name)
            for name in (
                "Read-AppPackage",
                "Get-UnpackedBytes",
                "Install-Files",
                "Remove-Old",
            )
        ]
    )
    ps = INSTALL_FILES_HARNESS.replace("<FUNCTIONS>", functions).replace(
        "<WORK>", str(tmp_path)
    )
    got = run_json(ps, tmp_path / "pwsh")
    broken = "配布用パッケージの app\\app.zip が見つからないか、壊れています。"
    assert got["package"]["ok"] == {"ok": True, "files": 3, "messages": []}
    for case in ("nojson", "nozip", "size", "sha"):
        assert got["package"][case]["ok"] is False, case
        assert got["package"][case]["messages"][0].startswith(broken), case
    new = ["python/python.exe", "scripts/uninstall.ps1", "start.bat"]
    old = ["setup.bat", "start.bat"]
    install = got["install"]
    assert install["update"] == {"ok": True, "files": new, "leftovers": 0, "kept": [], "outside": False,
                                 "previous": True,
                                 "messages": [f"インストール先（{tmp_path}/install_update/SumikeshiStudio）に展開しています…"]}  # fmt: skip
    assert install["fresh"]["ok"] is True and install["fresh"]["files"] == new
    # 部品の確認に、前の導入があるか（止められて中止したときの文に、前の導入がそのままであることを入れるか）を渡す
    assert (install["fresh"]["previous"], install["blocked"]["previous"]) == (
        False,
        True,
    )
    for case in ("count", "blocked", "inuse", "space", "broken", "outside", "swapfail"):
        assert (
            install[case]["ok"],
            install[case]["files"],
            install[case]["leftovers"],
        ) == (False, old, 0), case
    assert install["outside"]["outside"] is False
    assert (
        "展開したファイルの数（3）が、配布用パッケージの数（99）と合わないため"
        in install["count"]["messages"][-1]
    )
    assert (
        install["inuse"]["messages"][-1].startswith("インストール先（")
        and "使われているため" in install["inuse"]["messages"][-1]
    )
    (space,) = install["space"]["messages"]
    assert "空きが足りないため、中止しました" in space and "何も変えていません" in space
    for case in ("broken", "outside"):
        assert "展開できなかったため、中止しました" in install[case]["messages"][-1], (
            case
        )
        assert "前のインストールは、そのままです" in install[case]["messages"][-1], case
    dirs = {c: f"{tmp_path}/install_{c}/SumikeshiStudio" for c in ("swapfail", "restorefail", "freshswapfail")}  # fmt: skip
    assert install["swapfail"]["messages"][-1] == (
        f"インストール先（{dirs['swapfail']}）を新しいファイルに入れ替えられなかったため、中止しました"
        "（新しいファイルが使われています）。前のインストールは、そのままです。少し待ってから、もう一度実行してください。"
    )
    restore = install["restorefail"]
    assert (restore["ok"], restore["files"], restore["leftovers"], restore["kept"]) == (
        False,
        [],
        1,
        old,
    )
    assert restore["messages"][-1] == (
        f"インストール先（{dirs['restorefail']}）を新しいファイルに入れ替えられず、前のインストールも元に戻せなかったため、"
        f"中止しました（前のファイルが使われています）。ツールを使う前に、フォルダ {dirs['restorefail']}.old の名前を "
        "SumikeshiStudio に戻すか、もう一度インストールしてください。"
    )
    fresh = install["freshswapfail"]
    assert (fresh["ok"], fresh["files"], fresh["leftovers"]) == (False, [], 0)
    assert fresh["messages"][-1] == (
        f"インストール先（{dirs['freshswapfail']}）に新しいファイルを置けなかったため、中止しました"
        "（新しいファイルが使われています）。少し待ってから、もう一度実行してください。"
    )


def test_update_uses_kind_of_previous_installation(tmp_path):
    """このアカウントから見て前のインストール（アプリの一覧の鍵か、インストール先のフォルダ）が見つかれば、種類を
    尋ねずに同じ種類を答えにし、そのことを1行出す。どちらもないときと両方あるときは、-Kind のまま（空なら尋ねる。
    両方あるときは、選んだ種類の確かめで止まる）。-Kind が見つかった種類と違えば、-Kind のまま返し、1行も出さない
    （選んだ種類の確かめで、何も変えずに止まる）。アプリの一覧の鍵は、HKCU・HKLM の名前のドライブをフォルダで作って
    見立てる"""
    text = script()
    msg = next(line for line in text.splitlines() if line.startswith("function Msg("))
    ps = (
        f"$Lang = 'ja'\n{msg}\n"
        + body(text, "Get-InstalledKind")
        + body(text, "Get-KindAnswer")
        + f"$work = '{tmp_path}'\n"
        + """\
$UninstallKey = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SumikeshiStudio"
$states = [ordered]@{
    none = @(); per_user_dir = @("per_user_dir"); per_user_key = @("hkcu"); all_users_dir = @("all_users_dir")
    all_users_key = @("hklm"); both = @("per_user_dir", "hklm")
}
$result = [ordered]@{}
foreach ($state in $states.Keys) {
    $base = Join-Path $work $state
    $PerUserDir = Join-Path $base "Programs\\SumikeshiStudio"
    $AllUsersDir = Join-Path $base "Program Files\\SumikeshiStudio"
    foreach ($hive in @("HKCU", "HKLM")) {
        $root = Join-Path $base $hive
        New-Item -ItemType Directory -Force -Path $root | Out-Null
        if (Get-PSDrive -Name $hive -ErrorAction SilentlyContinue) { Remove-PSDrive -Name $hive }
        New-PSDrive -Name $hive -PSProvider FileSystem -Root $root | Out-Null
    }
    foreach ($item in $states[$state]) {
        $path = @{ per_user_dir = $PerUserDir; all_users_dir = $AllUsersDir; hkcu = "HKCU:\\$UninstallKey"; hklm = "HKLM:\\$UninstallKey" }[$item]
        New-Item -ItemType Directory -Force -Path $path | Out-Null
    }
    foreach ($Kind in @("", "1", "2")) {
        $items = @(Get-KindAnswer 6>&1)
        $lines = @($items | Where-Object { $_ -is [System.Management.Automation.InformationRecord] } | ForEach-Object { [string]$_.MessageData })
        $answer = (@($items | Where-Object { $_ -isnot [System.Management.Automation.InformationRecord] }) -join "")
        $result["$state/$Kind"] = [ordered]@{ answer = $answer; lines = $lines }
    }
}
$result | ConvertTo-Json -Depth 4 -Compress
"""
    )
    got = run_json(ps, tmp_path / "pwsh")
    per_user = (
        "このアカウントには自分だけの墨消しスタジオがあるので、同じ種類で更新します。"
    )
    all_users = (
        "すべてのユーザー向けにインストールされているので、同じ種類で更新します。"
    )
    expected = {}
    for state in ("none", "both"):
        for kind in ("", "1", "2"):
            expected[f"{state}/{kind}"] = {"answer": kind, "lines": []}
    for state in ("per_user_dir", "per_user_key"):
        expected[f"{state}/"] = {"answer": "1", "lines": [per_user]}
        expected[f"{state}/1"] = {"answer": "1", "lines": [per_user]}
        expected[f"{state}/2"] = {"answer": "2", "lines": []}
    for state in ("all_users_dir", "all_users_key"):
        expected[f"{state}/"] = {"answer": "2", "lines": [all_users]}
        expected[f"{state}/2"] = {"answer": "2", "lines": [all_users]}
        expected[f"{state}/1"] = {"answer": "1", "lines": []}
    assert got == expected


def test_install_starts_python_isolated_and_elevates_itself():
    """Python は -I で起動し、.new で動かすとき（起動と部品の確認）は -B で .pyc を書かない。問いを出す
    Python は、出力を取り込まずに同じコンソールで動かす。すべてのユーザー向けは、言語と -NoWait を渡して管理者権限で
    自分を起動し直す。終わるときは、-NoWait がなければ Enter を待つ"""
    text = script()
    direct = re.findall(
        r'& (?:\$Python|\(Join-Path \$Dir "python\\python\.exe"\)) (\S+)', text
    )
    arrays = re.findall(r'Invoke-Python [^@\n]*@\(("[^)]*)\)', text)
    assert len(direct) >= 2
    assert set(direct) == {"-I"}
    assert [a for a in arrays if not a.startswith('"-I"')] == []
    assert (
        '$FormArguments = @("-I", "-m", "sumikeshi_studio.forminstall", "--years")'
        in text
    )
    assert 'Invoke-Python (Join-Path $Dir "python\\python.exe") $FormArguments' in text
    assert (
        '& $Python -I -B -c "pass"' in text
        and '$CheckArguments = @("-I", "-B", "-m", "sumikeshi_studio.nativecheck")'
        in text
    )
    assert "Invoke-Python $Python $CheckArguments" in text
    assert "-NoNewWindow -Wait -PassThru" in body(text, "Invoke-Python")
    assert '"-Elevated", "-Language", $Lang, "-WindowsLanguage", $WinLang)' in text
    assert 'if ($NoWait) { $Arguments += "-NoWait" }' in body(text, "Invoke-Main")
    assert "-Verb RunAs -Wait -PassThru" in text
    assert "NativeErrorCode -eq 4551" in text
    assert text.rstrip().endswith("exit $script:ExitCode")
    assert 'Read-Host (Msg "Enter を押すと閉じます。" "Press Enter to close.")' in text


def test_install_does_not_use_network():
    text = script()
    assert [w for w in NETWORK if w in text] == []


def ending(text: str) -> str:
    """スクリプトの終わりの finally から後"""
    return text[text.rindex("} finally {") :]


def test_install_takes_answers_as_arguments():
    """-Kind・-Samples・-NoWait を受け取る。値は、何をするより先に決まりに合うかを確かめ、合わなければ文を出して止める
    （既定の答えにしない）。-Kind は種類の問いの答えになるだけで（渡さなければ、前のインストールの種類か、尋ねた答え）、
    管理者権限の確かめや起動し直しは変わらない。-Samples は forminstall に --samples で渡す。-NoWait なら、終わるときに Enter を待たない"""
    text = script()
    head = text[: text.index("$ErrorActionPreference")]
    for line in ('[string]$Kind = ""', '[string]$Samples = ""', "[switch]$NoWait"):
        assert line in head
    choice = body(text, "Test-Choice")
    assert "if (-not $Value -or $Value -in $Allowed) { return $true }" in choice
    assert choice.index("Write-Host") < choice.index("return $false")
    main = body(text, "Invoke-Main")
    checks = [
        'Test-Choice "Kind" $Kind @("1", "2")',
        'Test-Choice "Samples" $Samples @("y", "n")',
        'Test-Choice "Language" $Language @("ja", "en")',
        'Test-Choice "WindowsLanguage" $WindowsLanguage @("ja", "en")',
    ]
    for check in checks:
        assert f"if (-not ({check})) {{ return }}" in main
    assert max(main.index(c) for c in checks) < main.index("Get-InstalledFolder")
    assert [s.strip() for s in main.splitlines() if "$Kind" in s] == [
        'if (-not (Test-Choice "Kind" $Kind @("1", "2"))) { return }',
    ]
    assert main.index("$Choice = Get-KindAnswer") < main.index("while ($Choice -notin")
    assert (
        'if ($Samples) { $FormArguments += @("--samples", $Samples.ToLower()) }'
        in body(text, "Install-PerUser")
    )
    end = ending(text)
    assert end.index("if (-not $NoWait) {") < end.index("Read-Host")


def test_uninstall_takes_answers_as_arguments():
    """-Yes・-DeleteData・-NoWait を受け取る。値は、何をするより先に確かめる。-Yes ならアンインストールしてよいかを
    尋ねず、-DeleteData があればデータを消すかを尋ねずにその答えにする（どちらも管理者権限に切り替える前に決める
    ので、管理者権限の段階には渡さない）。-NoWait は管理者権限の段階に引き継ぎ、終わるときに Enter を待たない"""
    text = script(UNINSTALL)
    head = text[: text.index("$ErrorActionPreference")]
    for line in ("[switch]$Yes", '[string]$DeleteData = ""', "[switch]$NoWait"):
        assert line in head
    main = body(text, "Invoke-Main")
    checks = [
        'Test-Choice "DeleteData" $DeleteData @("y", "n")',
        'Test-Choice "Language" $Language @("ja", "en")',
    ]
    for check in checks:
        assert f"if (-not ({check})) {{ return }}" in main
    assert max(main.index(c) for c in checks) < main.index("Test-SamePath $Here")
    assert "if (-not $Yes -and -not (Read-Yes ((Msg" in main
    assert 'if ($DeleteData) { $RemoveData = $DeleteData -eq "y" } elseif' in main
    order = ["if ($DeleteData)", "$RemoveData = Read-Yes", "-Verb RunAs"]
    assert [main.index(s) for s in order] == sorted(main.index(s) for s in order)
    assert '"-Elevated", "-Language", $Lang)' in main
    assert 'if ($NoWait) { $Arguments += "-NoWait" }' in main
    end = ending(text)
    assert end.index("if (-not $NoWait) {") < end.index("Read-Host")


UNINSTALL = WINDOWS / "scripts" / "uninstall.ps1"
# install.ps1 と uninstall.ps1 の両方に置く関数（どちらのスクリプトも単独で動くように、同じものを2つに書く）
SHARED = (
    "Get-SavedLanguage",
    "Test-Under",
    "Test-SamePath",
    "Test-Elevated",
    "Test-Choice",
    "Get-ToolUsers",
)


def test_uninstall_messages_and_bat():
    """アンインストールが出す文は、すべて Msg の形。uninstall.bat は install.bat と同じ形の1行（アンインストールも、
    自分の入った導入先のフォルダの名前を変えて消すので、(goto) でバッチ ファイルを抜けてから PowerShell を起動する）で、
    受け取った引数をそのまま scripts\\ の uninstall.ps1 に渡す"""
    assert message_problems(script(UNINSTALL), ALLOWED) == []
    expected = (
        '(goto) 2>nul & cd /d "%TEMP%" & "%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File '
        '"%~dp0scripts\\uninstall.ps1" %*'
    )
    assert bat_commands(WINDOWS / "uninstall.bat") == [
        *FIND_POWERSHELL,
        expected,
        *POWERSHELL_MISSING,
    ]


def test_shared_functions_are_the_same_in_both_scripts():
    """両方に置く関数は、同じ中身（片方だけ直して食い違わないように）。導入先とアプリの一覧の鍵も同じ"""
    install, uninstall = script(), script(UNINSTALL)
    for name in SHARED:
        assert body(install, name) == body(uninstall, name), name
    for line in (
        '$AppDirName = "',
        "$UninstallKey = ",
        "$PerUserDir = ",
        "$AllUsersDir = ",
    ):
        found = {s for s in (install + uninstall).splitlines() if s.startswith(line)}
        assert len(found) == 1, found


def test_uninstall_asks_first_and_removes_program_before_data():
    """自分の場所から種類を決め（導入した場所でなければ何もしない）、今いるフォルダを一時的なフォルダにする。アンイン
    ストールしてよいか（既定は「いいえ」）と、自分のデータを消すか（既定は残す）を、管理者権限に切り替える前に
    尋ねる。プログラムは、動いていれば中止し、フォルダの名前を変えられてから、ショートカットとアプリの一覧の登録を
    消す。データは、プログラムを消せた後に、尋ねた利用者の権限で消す"""
    text = script(UNINSTALL)
    head = text[: text.index("function ")]
    assert "[IO.Directory]::SetCurrentDirectory($env:TEMP)" in head
    # 自分は導入した場所の scripts\ にあるので、種類は scripts\ の親のフォルダで決める
    assert "$Here = Split-Path -Parent $PSScriptRoot" in head
    assert 'return $Answer -in @("y", "yes")' in body(text, "Read-Yes")
    main = body(text, "Invoke-Main")
    assert main.index("Test-SamePath $Here $AllUsersDir") < main.index("Read-Yes")
    order = ["[y/N]", "$RemoveData = Read-Yes", "-Verb RunAs", "Remove-Program $PerUserDir",
             "if ($RemoveData)"]  # fmt: skip
    assert [main.index(s) for s in order] == sorted(main.index(s) for s in order)
    assert '$Data = Join-Path $env:LOCALAPPDATA "SumikeshiStudio"' in main
    assert '$Settings = Join-Path $env:APPDATA "SumikeshiStudio"' in main
    remove = body(text, "Remove-Program")
    steps = ["Get-ToolUsers", "Rename-Item -LiteralPath $Dir", "Remove-Item -LiteralPath $Link",
             'Remove-Item -Path "${Hive}:\\$UninstallKey"', "try { Remove-Item -LiteralPath $Old -Recurse"]  # fmt: skip
    assert [remove.index(s) for s in steps] == sorted(remove.index(s) for s in steps)
    assert (
        'Remove-Program $AllUsersDir "HKLM"' in main
        and 'Remove-Program $PerUserDir "HKCU"' in main
    )
    assert (
        'GetFolderPath("CommonDesktopDirectory")' in main
        and 'GetFolderPath("Desktop")' in main
    )
    assert [w for w in NETWORK if w in text] == []
    assert text.rstrip().endswith("exit $script:ExitCode")


# ---------------------------------------------------------------- 起動の画面で選んだ様式のフォルダの読み方

# uninstall.ps1 の ConvertFrom-QtIniValue と同じ決まりを、Python で書いたもの（Windows PowerShell 5.1 はこの環境で動かせないので、
# 決まりそのものを、QSettings が書いた実物で確かめる）
ESCAPES = dict(zip("abfnrtv\"?'\\", "\a\b\f\n\r\t\v\"?'\\", strict=True))


def qt_ini_value(value: str) -> str | None:
    out, in_quotes, quoted, i = [], False, False, 0
    value = value.lstrip(" \t")
    while i < len(value):
        c = value[i]
        if c == "\\":
            if i + 1 >= len(value) or value[i + 1] not in ESCAPES:
                return None
            out.append(ESCAPES[value[i + 1]])
            i += 2
            continue
        if c == '"':
            in_quotes, quoted = not in_quotes, True
            i += 1
            continue
        if not in_quotes and c in ",;":
            return None
        out.append(c)
        i += 1
    if in_quotes:
        return None
    text = "".join(out)
    if not quoted:
        text = text.rstrip(" \t")
    if text.startswith("@@"):
        return text[1:]
    return None if text.startswith("@") else text


def read_forms_folder(text: str) -> str | None:
    """uninstall.ps1 の Read-FormsFolder と同じ：選んでいなければ ""、読めなければ None"""
    section, value = "", None
    for line in text.splitlines():
        line = line.strip()
        if m := re.fullmatch(r"\[(.*)\]", line):
            section = m[1]
            continue
        if section == "forms" and (m := re.fullmatch(r"folder\s*=(.*)", line)):
            value = m[1]
    return "" if value is None else qt_ini_value(value)


# Windows のフォルダの名前に使える文字（空白・カンマ・セミコロン・=・@・#・%・&・括弧・'・日本語、UNC パス）を含む値
FOLDERS = [
    r"C:\tools\forms",
    r"\\fileserver\共有\様式, 2026年",
    r"\\server\share\forms",
    r"C:\様式 フォルダ",
    r"D:\a;b",
    r"D:\a=b",
    r"D:\a,b;c=d",
    r"D:\@様式",
    r"D:\#a %TEMP% &(x) 'y' [z] {w} ~!^",
    "C:\\末尾の空白 ",
    " C:\\先頭の空白",
    "@先頭の@",
]


def test_forms_folder_written_by_qsettings_is_read_back(tmp_path):
    """QSettings が書いた設定のファイルの [forms] の folder を、uninstall.ps1 の決まりで読むと元の値に戻る"""
    QtCore = pytest.importorskip("PySide6.QtCore", exc_type=ImportError)
    for n, folder in enumerate(FOLDERS):
        ini = tmp_path / f"{n}.ini"
        settings = QtCore.QSettings(str(ini), QtCore.QSettings.Format.IniFormat)
        settings.setValue("ui/language", "ja")
        settings.setValue("forms/folder", folder)
        settings.setValue("forms/off_here", ["u-1", "u-2"])
        settings.sync()
        assert read_forms_folder(ini.read_text("utf-8")) == folder, folder
    assert read_forms_folder("[ui]\nlanguage=ja\n") == ""  # 選んでいない
    assert read_forms_folder("[forms]\nfolder=\n") == ""


def test_forms_folder_in_unexpected_form_is_not_read():
    """Qt が文字列を書く形でない値は読まない（場所なしの文を出す）"""
    for value in (
        "@Invalid()",
        '"閉じていない',
        "C:\\a, C:\\b",
        r"C:\x41",
        "C:\\a\\",
        "C:\\a;コメント",
    ):
        assert read_forms_folder(f"[forms]\nfolder={value}\n") is None, value


def test_uninstall_reads_forms_folder_with_the_same_rules():
    """uninstall.ps1 の読み方は、上の Python の決まりと同じ形で書いてある。既定の場所（データのフォルダの forms）と
    違う場所を選んでいれば場所を示し、読めなければ場所なしの文を出す"""
    from sumikeshi_studio import formstore

    text = script(UNINSTALL)
    convert = body(text, "ConvertFrom-QtIniValue")
    assert "$EscapeKeys = 'abfnrtv\"?''\\'" in convert
    assert '$EscapeValues = "`a`b`f`n`r`t`v`"?\'\\"' in convert
    assert (
        'if ((-not $InQuotes) -and ($c -eq [char]"," -or $c -eq [char]";")) { return $null }'
        in convert
    )
    assert 'if (-not $Quoted) { $Text = $Text.TrimEnd(" ", "`t") }' in convert
    assert 'if ($Text.StartsWith("@@")) { return $Text.Substring(1) }' in convert
    read = body(text, "Read-FormsFolder")
    assert "$Section -ceq \"forms\" -and $Text -cmatch '^folder\\s*=(.*)$'" in read
    main = body(text, "Invoke-Main")
    assert f'$DefaultForms = Join-Path $Data "{formstore.DEFAULT_FOLDER}"' in main
    assert main.index("$Forms = Get-SavedFormsFolder $Settings") < main.index(
        "$RemoveData = Read-Yes"
    )
    assert "は、既定の場所でないので削除しません。" in main


def ps_text(value: str) -> str:
    """PowerShell の単一引用符の文字列"""
    return "'" + value.replace("'", "''") + "'"


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_saved_settings_are_read_from_settings_json_first(tmp_path, monkeypatch):
    """導入とアンインストールは、ツールの設定のファイル（prefs が書く settings.json）の言語と様式のフォルダを読む。
    settings.json がなければ、前のバージョンの設定のファイル（QSettings が書いた SumikeshiStudio.ini）を読む。settings.json が
    あれば INI は読まない。settings.json が JSON として読めないとき・値が文字列でないときは、言語は読まず（Windows の表示の
    言語に進む）、様式のフォルダは読めない（$null）とする"""
    QtCore = pytest.importorskip("PySide6.QtCore", exc_type=ImportError)
    from sumikeshi_studio import prefs

    def appdata(name: str):
        monkeypatch.setenv("APPDATA", str(tmp_path / name))
        prefs.path().parent.mkdir(parents=True)
        return prefs.path()

    def old(language: str, folder: str):
        settings = QtCore.QSettings(
            str(prefs.ini_path()), QtCore.QSettings.Format.IniFormat
        )
        settings.setValue(prefs.LANGUAGE_KEY, language)
        settings.setValue(prefs.FORMS_FOLDER_KEY, folder)
        settings.sync()

    expected = {}
    for n, folder in enumerate(FOLDERS):
        appdata(f"json{n}")
        prefs.set_value(prefs.FORMS_FOLDER_KEY, folder)
        prefs.save_language(prefs.i18n.EN if n % 2 else prefs.i18n.JA)
        expected[f"json{n}"] = [prefs.saved_language(), folder]
    appdata("both")
    prefs.set_value(prefs.FORMS_FOLDER_KEY, FOLDERS[1])
    prefs.save_language(prefs.i18n.JA)
    old("en", FOLDERS[0])
    expected["both"] = ["ja", FOLDERS[1]]
    appdata("broken").write_text('{"ui/language": "en", ', "utf-8")
    old("en", FOLDERS[0])
    expected["broken"] = [None, None]
    appdata("no_keys")
    prefs.set_samples_offered()
    old("en", FOLDERS[0])
    expected["no_keys"] = [None, ""]
    appdata("other_types").write_text(
        json.dumps({prefs.FORMS_FOLDER_KEY: ["C:\\a"], prefs.LANGUAGE_KEY: "EN"}),
        "utf-8",
    )
    expected["other_types"] = [None, None]
    appdata("array").write_text("[1, 2]", "utf-8")
    expected["array"] = [None, ""]
    appdata("ini_only")
    old("en", FOLDERS[1])
    expected["ini_only"] = ["en", FOLDERS[1]]
    appdata("none")
    expected["none"] = [None, ""]
    functions = "\n".join(
        [body(script(), "Get-SavedLanguage")]
        + [
            body(script(UNINSTALL), name)
            for name in (
                "ConvertFrom-QtIniValue",
                "Read-FormsFolder",
                "Get-SavedFormsFolder",
            )
        ]
    )
    calls = "".join(
        f"$env:APPDATA = {ps_text(str(tmp_path / name))}; "
        f"$r[{ps_text(name)}] = @((Get-SavedLanguage), "
        '(Get-SavedFormsFolder (Join-Path $env:APPDATA "SumikeshiStudio")))\n'
        for name in expected
    )
    ps = f"{functions}\n$r = [ordered]@{{}}\n{calls}$r | ConvertTo-Json -Depth 3"
    assert run_json(ps, tmp_path / "pwsh") == expected


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_uninstall_tells_forms_folder_in_data_is_deleted(tmp_path):
    """起動の画面で選んだ様式のフォルダの場所の種類（Get-FormsPlace）：既定の場所でなくても、データか設定のフォルダ
    （%LOCALAPPDATA%・%APPDATA% の SumikeshiStudio）か、その中にあれば、データと一緒に削除される「inside」にする。
    このときは「削除しません」と出さず、データを削除するかの問いの文に、その様式のフォルダを入れる。設定のファイルを
    読めないときは、どちらの場合もありうることを示す"""
    text = script(UNINSTALL)
    data, settings = (
        r"C:\Users\a\AppData\Local\SumikeshiStudio",
        r"C:\Users\a\AppData\Roaming\SumikeshiStudio",
    )
    cases = {
        "選んでいない": "",
        "既定の場所": data + r"\forms",
        "既定の場所（大文字と末尾の区切り）": data.upper() + "\\FORMS\\",
        "データのフォルダの中": data + r"\forms2",
        "データのフォルダそのもの": data,
        "設定のフォルダの中": settings + r"\様式",
        "名前が似た別のフォルダ": data + r"2\forms",
        "共有フォルダ": r"\\server\share\forms",
        "パスとして読めない値": "C:\\a|b",
    }
    functions = "\n".join(
        body(text, name)
        for name in (
            "Test-Under",
            "Test-SamePath",
            "Test-SamePathQuietly",
            "Get-FormsPlace",
        )
    )
    # 既定の場所は、Invoke-Main が Join-Path $Data "forms" で決めて渡す（この環境の pwsh の Join-Path は / でつなぐので、
    # Windows と同じ \ でつないだものを渡す）
    places = f"'{data}\\forms' '{data}' '{settings}'"
    calls = "; ".join(
        f"$r['{k}'] = Get-FormsPlace '{v}' {places}" for k, v in cases.items()
    )
    ps = f"{functions}\n$r = [ordered]@{{}}; {calls}; $r['読めない'] = Get-FormsPlace $null {places}\n$r | ConvertTo-Json"
    got = run_json(ps, tmp_path / "pwsh")
    assert got == {
        "選んでいない": "default",
        "既定の場所": "default",
        "既定の場所（大文字と末尾の区切り）": "default",
        "データのフォルダの中": "inside",
        "データのフォルダそのもの": "inside",
        "設定のフォルダの中": "inside",
        "名前が似た別のフォルダ": "outside",
        "共有フォルダ": "outside",
        "パスとして読めない値": "outside",
        "読めない": "unknown",
    }
    main = body(text, "Invoke-Main")
    # 「削除しません」の文は outside のときだけ。inside のときは、問いの文に様式のフォルダを入れる
    outside = main.index('elseif ($Place -eq "outside")')
    assert main.index("は、既定の場所でないので削除しません。") > outside
    inside = main.index('elseif ($Place -eq "inside")')
    assert (
        "起動の画面で選んだ様式のフォルダ {2} を含む）も削除しますか？" in main[inside:]
    )
    assert "か {1} の中にあれば削除し、ほかの場所にあれば削除しません。" in main


# 部品の確認（Test-AppPython）を、本物の関数のまま動かす。.new の python.exe は、受け取った引数を args.txt に書き、決めた
# 終了の番号で終わるシェルのスクリプトに置き換える（Windows の Python は、この環境で動かせないため）
TEST_APP_PYTHON_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
$Tell = "（スクリーンショット）"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
$result = [ordered]@{}
foreach ($case in @("passed", "blocked", "other", "notstarted", "previous")) {
    $New = Join-Path '<WORK>' "$case/SumikeshiStudio.new"
    $Messages.Clear()
    $ok = Test-AppPython $New ($case -eq "previous")
    $result[$case] = [ordered]@{ ok = $ok; messages = @($Messages); args = @(Get-Content -LiteralPath (Join-Path $New "args.txt")) }
}
$result | ConvertTo-Json -Depth 5 -Compress
"""

FAKE_PYTHON = """#!/bin/sh
echo "$*" >> "$(dirname "$0")/../args.txt"
case "$*" in
  *"-c pass"*) exit {start} ;;
  *nativecheck*) exit {check} ;;
esac
exit 99
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_app_python_check_branches(tmp_path):
    """Test-AppPython は、.new の Python を -I -B -c "pass" で起動してから、部品の確認（-I -B -m sumikeshi_studio.nativecheck）を
    動かす。確認の終了の番号が 0 なら続け（$true）、20（部品が止められた。文は nativecheck が出す）なら止め（$false）、ほかの番号
    なら、確かめられなかったことを出して続ける（$true）。Python が 0 でない番号で終われば、展開し直すように出して止める。前の
    導入があれば、確認に --previous を渡す"""
    codes = {"passed": (0, 0), "blocked": (0, 20), "other": (0, 3), "notstarted": (1, 0), "previous": (0, 0)}  # fmt: skip
    for case, (start, check) in codes.items():
        python = tmp_path / case / "SumikeshiStudio.new" / "python" / "python.exe"
        python.parent.mkdir(parents=True)
        python.write_text(FAKE_PYTHON.format(start=start, check=check), "ascii")
        python.chmod(0o755)
    text = script()
    functions = "\n".join(
        [next(line for line in text.splitlines() if line.startswith("function Msg("))]
        + [
            body(text, name)
            for name in ("Test-Blocked", "Test-AppPython", "Invoke-Python")
        ]
    )
    ps = TEST_APP_PYTHON_HARNESS.replace("<FUNCTIONS>", functions).replace(
        "<WORK>", str(tmp_path)
    )
    got = run_json(ps, tmp_path / "pwsh")
    checking = "ツールの部品を読み込めるかを確かめています…"
    run = ["-I -B -c pass", "-I -B -m sumikeshi_studio.nativecheck"]
    assert got["passed"] == {"ok": True, "messages": [checking], "args": run}
    assert got["blocked"] == {"ok": False, "messages": [checking], "args": run}
    other = "部品を確かめられませんでした（終了の番号 3）。インストールは続けます。"
    assert got["other"] == {"ok": True, "messages": [checking, other], "args": run}
    ended = (
        "同梱の Python（python\\python.exe）が、終了の番号 1 で終わりました。ZIP をすべて展開し直してから、"
        "もう一度実行してください。（スクリーンショット）"
    )
    assert got["notstarted"] == {"ok": False, "messages": [ended], "args": run[:1]}
    assert got["previous"]["args"] == [run[0], run[1] + " --previous"]


# 導入先ごとの mutex（Enter-InstallLock）を、本物の関数のまま、別々の pwsh のプロセスで取り合う。role が hold のプロセスは、
# mutex を取ったことを書いてから、<WORK>/release ができるまで待ち、mutex を放さずに終わる（異常終了と同じく、放されずに残る）。
# role が install のプロセスは、自分だけの導入（Install-PerUser）を動かす（取れたら、後の処理は見立てに置き換える）
INSTALL_LOCK_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Get-ToolUsers { return @() }
function Show-Update { }
function Get-InstalledVersion { return $null }
function Install-Files([string]$Dir, $App) { $script:Messages.Add("入れた"); return $false }
$PerUserDir = '<WORK>/SumikeshiStudio'
$role = $args[0]
if ($role -eq "hold") {
    $Lock = Enter-InstallLock $PerUserDir
    [Console]::Out.WriteLine("held: $([bool]$Lock)")
    [Console]::Out.Flush()
    $end = (Get-Date).AddSeconds(120)
    while (-not (Test-Path -LiteralPath '<WORK>/release') -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 100 }
    exit 0
}
$script:ExitCode = 1
Install-PerUser $null
[ordered]@{ messages = @($Messages); exit = $script:ExitCode; left = @(@("$PerUserDir.new", "$PerUserDir.old") | Where-Object { Test-Path -LiteralPath $_ }).Count } | ConvertTo-Json -Compress
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_install_stops_while_same_folder_is_being_installed(tmp_path):
    """同じ導入先への導入が動いているあいだに始めた導入は、何も変えずに（前の導入が部品の確認に使う .new と、.old も消さずに）、
    中止したことと、動いている導入が終わってからもう一度実行することを出して止まる。動いていた導入のプロセスが mutex を
    放さずに終わっても（異常終了）、次の導入は止まらない"""
    text = script()
    functions = "\n".join(
        [next(line for line in text.splitlines() if line.startswith("function Msg("))]
        + [
            body(text, name)
            for name in (
                "Enter-InstallLock",
                "Exit-InstallLock",
                "Remove-Leftovers",
                "Install-PerUser",
            )
        ]
    )
    work = tmp_path / "pwsh"
    work.mkdir()
    ps = work / "lock.ps1"
    ps.write_text(INSTALL_LOCK_HARNESS.replace("<FUNCTIONS>", functions).replace("<WORK>", str(tmp_path)), "utf-8")  # fmt: skip
    for leftover in ("SumikeshiStudio.new", "SumikeshiStudio.old"):
        (tmp_path / leftover).mkdir()
    command = [PWSH, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(ps)]
    env = pwsh_env(work)
    holder = subprocess.Popen(command + ["hold"], stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env)  # fmt: skip
    try:
        assert holder.stdout.readline().strip() == "held: True"
        busy = subprocess.run(command + ["install"], capture_output=True, text=True, encoding="utf-8", env=env,
                              timeout=180, check=True)  # fmt: skip
    finally:
        (tmp_path / "release").touch()
        holder.wait(timeout=180)
    stopped = (
        "同じインストール先へのインストールが実行中のため、中止しました。実行中のインストールが終わってから、"
        "もう一度実行してください。"
    )
    assert json.loads(busy.stdout) == {"messages": [stopped], "exit": 1, "left": 2}
    after = subprocess.run(command + ["install"], capture_output=True, text=True, encoding="utf-8", env=env,
                           timeout=180, check=True)  # fmt: skip
    assert json.loads(after.stdout) == {"exit": 1, "left": 0, "messages": ["入れた"]}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_leftovers_keep_previous_installation_without_installed_folder(tmp_path):
    """導入の始めに残ったフォルダを消すとき、導入先がなく .old があれば（入れ替えと、前の導入を元に戻す処理の両方が失敗した
    後）、.old を消さずに導入先の名前に戻す。導入先があれば、今までどおり .new と .old を消す"""
    for case in ("restore", "remove"):
        base = tmp_path / case
        (base / "SumikeshiStudio.old").mkdir(parents=True)
        (base / "SumikeshiStudio.old" / "start.bat").write_text("old", "ascii")
        (base / "SumikeshiStudio.new").mkdir()
        if case == "remove":
            (base / "SumikeshiStudio").mkdir()
    text = script()
    ps = (
        body(text, "Remove-Leftovers")
        + r"""
$result = [ordered]@{}
foreach ($case in @("restore", "remove")) {
    $Dir = Join-Path '<WORK>' "$case/SumikeshiStudio"
    Remove-Leftovers $Dir
    $result[$case] = @(Get-ChildItem -LiteralPath (Split-Path $Dir) -Recurse -Name | ForEach-Object { $_.Replace("\", "/") } | Sort-Object)
}
$result | ConvertTo-Json -Compress
""".replace("<WORK>", str(tmp_path))
    )
    got = run_json(ps, tmp_path / "pwsh")
    assert got == {
        "restore": ["SumikeshiStudio", "SumikeshiStudio/start.bat"],
        "remove": ["SumikeshiStudio"],
    }
