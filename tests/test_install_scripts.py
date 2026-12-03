# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""導入とアンインストールのスクリプト（packaging/zip/ の install.bat・scripts/install.ps1・uninstall.bat・scripts/uninstall.ps1）のテスト

Windows PowerShell 5.1 と Windows の部品はこの環境で動かせないので（pwsh で構文の解析と関数の一部は動かせる）、スクリプトの
文を読んで、決めた動き（止める条件、出す文、アプリの一覧の鍵と値、ショートカットの場所、展開した実行ファイルを起動しないこと）を確かめる。
本体の ZIP の確かめ・展開・入れ替えは、pwsh で関数を動かして確かめる。動きそのもの（Windows PowerShell 5.1 の展開・UAC・
レジストリ・ショートカット）は、Windows の PC で、試験用のパッケージで確かめる。
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from powershell import (
    PWSH,
    PWSH_MISSING,
    calls,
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
ZIP_FILES = ROOT / "packaging" / "zip"
INSTALL = ZIP_FILES / "scripts" / "install.ps1"
# install.ps1・uninstall.ps1 が始めにドットソースで読み込む、共通の処理
COMMON = ZIP_FILES / "scripts" / "common.ps1"
SCRIPTS = ("install.ps1", "uninstall.ps1", "common.ps1")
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
# PATH のフォルダだけを探す。どれにもなければ、文を出して 1 で終える。決まった場所は、Sysnative を先に見る（64ビットの
# Windows の32ビットのプログラムからだけ見える、64ビットの System32。32ビットのプログラムが System32 の powershell.exe を
# 起動すると、32ビットの PowerShell になり、Program Files (x86) と WOW6432Node に入れてしまうため）
FIND_POWERSHELL = [
    'set "SUMIKESHI_POWERSHELL=%SystemRoot%\\Sysnative\\WindowsPowerShell\\v1.0\\powershell.exe"',
    'if not exist "%SUMIKESHI_POWERSHELL%" set "SUMIKESHI_POWERSHELL=%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"',
    'if not exist "%SUMIKESHI_POWERSHELL%" for %%P in (powershell.exe) do set "SUMIKESHI_POWERSHELL=%%~$PATH:P"',
]
# 上の行を書く、共通の .bat（.bat が call で呼ぶ。setlocal を使わないので、変数が呼んだ .bat に残る）
FINDER = ZIP_FILES / "scripts" / "find_powershell.bat"


def call_finder(place: str) -> list[str]:
    """共通の .bat（place はその .bat の %~dp0 からの位置）で PowerShell を探す行。call は行を読み直して、フォルダの名前の
    ^ を二重にし、% を展開し直すので、パスを変数に入れ、% を二重にした変数の名前を渡す（call が1回だけ展開する）。
    共通の .bat がなければ finder_missing へ、PowerShell がなければ missing へ進む"""
    return [
        "setlocal",
        f'set "SUMIKESHI_FINDER=%~dp0{place}"',
        'if not exist "%SUMIKESHI_FINDER%" goto finder_missing',
        'call "%%SUMIKESHI_FINDER%%"',
        "if not defined SUMIKESHI_POWERSHELL goto missing",
    ]


# 共通の .bat がないときに install.bat が出す文（英語の行を先にする。どのコード ページでも動く所にあるので、日本語の行は
# POWERSHELL_MISSING の日本語の行と同じ決まりで書く）
FINDER_MISSING_INSTALL = [
    ":finder_missing",
    "echo scripts\\find_powershell.bat was not found in the package. Extract the whole ZIP again, and then run install.bat.",
    "echo 配布用パッケージの scripts\\find_powershell.bat が見つかりません。ZIP をもう一度すべて展開してから、install.bat を実行してください。",
    "pause",
    "exit /b 1",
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
# PowerShell がスクリプトを読み込めなかったときに .bat が出す文。
# 1つ目の {} は「インストール」か「アンインストール」（英語は Setup か Uninstallation）
BLOCKED = {
    "ja": (
        "PowerShell が次のスクリプトを実行できなかったため、{}を中止しました。",
        "PowerShell のエラーは、この上に出ています。この PC の実行ポリシーは、次のとおりです。",
        "この画面を、PC の管理者に見せてください。",
        "Enter を押すと閉じます。",
    ),
    "en": (
        "{} stopped because PowerShell could not run this script:",
        "The error from PowerShell is shown above. The execution policies on this PC are as follows:",
        "Show this window to the administrator of this PC.",
        "Press Enter to close.",
    ),
}
# 引数の -NoWait と、言語を選ぶコンソールのコード ページを読む行（install.bat・uninstall.bat で同じ）
READ_OPTIONS = [
    'set "SUMIKESHI_NOWAIT="',
    'for %%A in (%*) do if /i "%%~A"=="-NoWait" set "SUMIKESHI_NOWAIT=1"',
    'set "SUMIKESHI_CHCP=-"',
    'for /f "tokens=*" %%L in (\'"%SystemRoot%\\System32\\chcp.com"\') do set "SUMIKESHI_CHCP=%%L"',
]
# 共通の .bat がないときに uninstall.bat が出す文。英語の行は必ず先に出す。日本語の文の「タ」は CP932 の2バイト目が ^ なので、
# 日本語の行は、コード ページが 932 のときにだけ動く所（:finder_missing_ja の後）に置く。PowerShell がないときの行
# （POWERSHELL_MISSING）より後に置き、その goto が日本語の行を読み飛ばさないようにする
FINDER_MISSING_UNINSTALL = [
    ":finder_missing",
    "echo A file needed for uninstalling (scripts\\find_powershell.bat) is missing. Reinstall Sumikeshi Studio, and then uninstall it again.",
    *READ_OPTIONS[2:],
    'if not "%SUMIKESHI_CHCP:932=%"=="%SUMIKESHI_CHCP%" goto finder_missing_ja',
    "pause",
    "exit /b 1",
    ":finder_missing_ja",
    "echo アンインストールに必要なファイル（scripts\\find_powershell.bat）がありません。墨消しスタジオをインストールし直してから、もう一度アンインストールしてください。",
    "pause",
    "exit /b 1",
]
POLICY_LIST = '"%SUMIKESHI_POWERSHELL%" -NoProfile -Command "Get-ExecutionPolicy -List"'
# どのコード ページでも動く所に置く日本語の行（2バイト目に cmd の記号を含む字を使わない）
ANY_CODE_PAGE = (POWERSHELL_MISSING[2], FINDER_MISSING_INSTALL[2])


def bat_commands(path: Path) -> list[str]:
    """.bat のコマンドの行（@echo と rem の行を除く）。改行は CRLF だけ。cmd は .bat をコンソールの文字コードで読むので、
    ASCII だけで書く。ただし、日本語の文の行は CP932（日本語の Windows で読めるように）。PowerShell が見つからないときの
    1行は、どのコード ページでも動くので、2バイト目に cmd の記号を含む字を使わない。ほかの日本語の行は、コード ページが
    932 のときにだけ動く所（:blocked_ja・:messages_ja・:finder_missing_ja の後）に置き、2バイト目が cmd の記号の字は「ポ」
    （2バイト目が |）と「タ」（2バイト目が ^）だけにする。rem の行にも cmd が読む記号を書かない"""
    data = path.read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n") > 0
    lines = data.decode("cp932").split("\r\n")
    label = ""
    for line in lines:
        if line.startswith(":"):
            label = line
        if line.isascii() or line in ANY_CODE_PAGE:
            continue
        assert label in (":blocked_ja", ":messages_ja", ":finder_missing_ja"), line
        marked = {
            c
            for c in line
            if not c.isascii() and c.encode("cp932")[-1:] in b'&|<>^%"()!\\'
        }
        assert marked <= {"ポ", "タ"}, line
    # その行のバイト列（CP932）に cmd の記号と \ がない（2バイト目がそれに当たる字は、ほかの文字コードのコンソールで
    # 記号として読まれる）
    assert not re.search(rb'[&|<>^%"()!\\]', POWERSHELL_MISSING[2].encode("cp932"))
    for text in ANY_CODE_PAGE:
        assert not [
            c
            for c in text
            if not c.isascii() and c.encode("cp932")[-1:] in b'&|<>^%"()!\\'
        ], text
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
    """関数 name の本体（1文字目の「}」の行まで。名前が name で始まるほかの関数は選ばない）"""
    start = re.search(rf"^function {re.escape(name)}[ (]", text, re.MULTILINE).start()
    return text[start : text.index("\n}\n", start) + 2]


def msg_function() -> str:
    """文の言語で文を選ぶ関数 Msg（common.ps1 の1行）"""
    return next(
        line for line in script(COMMON).splitlines() if line.startswith("function Msg(")
    )


@pytest.mark.parametrize("path", [INSTALL, COMMON])
def test_install_messages_are_in_both_languages(path):
    """導入と共通の処理が出す文は、すべて Msg "日本語" "英語" の形で、英語の側に日本語がなく、値の番号が両方で同じ"""
    assert message_problems(script(path), ALLOWED) == []


@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_brackets_are_balanced(name):
    """文字列とコメントの外の (){}[] が対応している（pwsh がない環境でも、構文の誤りのうち、かっこの数え誤りを
    文から見つける。閉じかっこが1つ足りないだけで、Windows の PowerShell はスクリプトを1行も動かさない）"""
    stack = []
    for n, line in enumerate(
        code_only(script(ZIP_FILES / "scripts" / name)).split("\n"), 1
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
    """packaging/zip/scripts/ の .ps1 は、PowerShell の構文の解析で誤りがない（構文の誤りが1つでもあると、Windows の
    PowerShell はスクリプトを1行も動かさないため）"""
    paths = [ZIP_FILES / "scripts" / n for n in SCRIPTS]
    assert parse_errors(paths, tmp_path) == {str(p): [] for p in paths}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_parse_errors_finds_missing_parenthesis(tmp_path):
    """構文の解析は、閉じかっこの足りない行を誤りとして見つける"""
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
    小文字を区別しないので、呼ばれた関数が別の値を読むことになる）。ドットソースで読み込む common.ps1 も、同じスクリプトと
    して調べる"""
    assert shadowed([ZIP_FILES / "scripts" / name, COMMON], tmp_path) == []


@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_use_only_windows_powershell_51_syntax(name):
    """packaging/zip/scripts/ の .ps1 は、Windows に標準で入っている Windows PowerShell 5.1 にない演算子（PowerShell 7 で足されたもの）を使わない"""
    assert ps7_syntax(script(ZIP_FILES / "scripts" / name)) == []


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
    """入口の install.bat は、install.ps1 を動かし、その終了の番号が 0（最後まで済んだ）か 2（動いて途中で止めた）なら、その
    番号を返す（install.ps1 は展開したフォルダを移さず、変えず、消さないので、今いるフォルダを変える必要も、(goto) でバッチ
    ファイルを抜ける必要もない）。ほかの番号（PowerShell が install.ps1 を読み込めなかったとき。グループ ポリシーの実行ポリシー
    では 1）なら、文（BLOCKED。引用符で囲んだスクリプトのパスを含む）と実行ポリシーの一覧（-Command は実行ポリシーの対象外）を
    出し、-NoWait がなければ Enter を待ってから、その番号で終える。言語は、コンソールのコード ページが 932 なら日本語、ほかは
    英語。-Source は末尾の \\ の後に . を付ける。受け取った引数（%*）は、そのまま install.ps1 に渡す。install.ps1 は scripts\\ に
    ある。改行は CRLF。PowerShell は名前だけで起動せず、共通の .bat（scripts\\find_powershell.bat）で探す"""
    run = (
        '"%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File '
        '"%~dp0scripts\\install.ps1" -Source "%~dp0." %*'
    )

    def block(lang):
        stopped, above, show, close = BLOCKED[lang]
        kind = "インストール" if lang == "ja" else "Setup"
        return [
            f"echo {stopped.format(kind)}",
            'echo "%~dp0scripts\\install.ps1"',
            f"echo {above}",
            POLICY_LIST,
            f"echo {show}",
            f'if not defined SUMIKESHI_NOWAIT set /p "SUMIKESHI_ENTER={close}"',
            "exit /b %SUMIKESHI_CODE%",
        ]

    assert bat_commands(ZIP_FILES / "install.bat") == [
        *call_finder("scripts\\find_powershell.bat"),
        run,
        'set "SUMIKESHI_CODE=%errorlevel%"',
        'if "%SUMIKESHI_CODE%"=="0" exit /b 0',
        'if "%SUMIKESHI_CODE%"=="2" exit /b 2',
        *READ_OPTIONS,
        "echo.",
        'if not "%SUMIKESHI_CHCP:932=%"=="%SUMIKESHI_CHCP%" goto blocked_ja',
        *block("en"),
        ":blocked_ja",
        *block("ja"),
        *FINDER_MISSING_INSTALL,
        *POWERSHELL_MISSING,
    ]


def test_finder_bat_sets_powershell_for_its_caller():
    """共通の .bat（find_powershell.bat）は、決まった場所（%SystemRoot% の下。Sysnative を先に見る）の PowerShell を、なければ
    PATH のフォルダだけから探して、SUMIKESHI_POWERSHELL に入れる（なければ空にする）。call で呼ばれるので、setlocal を使わず
    （変数を呼んだ .bat に残す）、ほかに何もしない。PowerShell を探す行は、このファイルだけにある"""
    assert bat_commands(FINDER) == FIND_POWERSHELL
    data = FINDER.read_bytes()
    assert data.startswith(b"@echo off\r\n") and data.isascii()
    for path in ZIP_FILES.rglob("*.bat"):
        if path == FINDER:
            continue
        assert "Sysnative" not in path.read_bytes().decode("cp932"), path
        assert "$PATH:" not in path.read_bytes().decode("cp932"), path


def test_bats_start_windows_commands_from_their_fixed_place():
    """packaging/zip/ の .bat は、chcp と cmd を、名前だけでなく、決まった場所（%SystemRoot%\\System32）のパスで起動する。
    名前だけで起動すると、cmd は今いるフォルダを先に探し、そこに置かれた chcp.bat・cmd.exe などが動くため（PowerShell を
    find_powershell.bat が決まった場所と PATH のフォルダだけから探すのと同じ理由）"""
    bare = re.compile(r"(?i)(?<![\\\w%])(chcp|cmd)(\.com|\.exe|\.bat)?(?![\w%])")
    found = []
    for path in sorted(ZIP_FILES.rglob("*.bat")):
        for line in bat_commands(path):
            found += [(path.name, line) for _ in bare.finditer(line)]
    assert found == []


def test_start_bat_passes_no_arguments_and_ends_its_cmd():
    """start.bat は引数を渡さない（開くファイルは、ショートカットか起動の画面にドラッグする。ショートカットは pythonw.exe を
    直接指すので cmd を通らない）。最後に exit（/b なし）で、自分を動かした cmd を終える。ファイルを start.bat に
    ドラッグすると、cmd がその名前を読み、引用符のない「&」を含む名前の後ろを、start.bat が終わった後に別のコマンドとして
    動かすため（引数を渡さないだけでは防げない）"""
    assert bat_commands(ZIP_FILES / "start.bat") == [
        'start "" "%~dp0python\\pythonw.exe" -I -m sumikeshi_studio',
        "exit",
    ]


def test_elevation_starts_powershell_from_its_own_folder():
    """管理者権限で起動し直すときは、今動いている PowerShell のフォルダ（$PSHOME）の powershell.exe を起動する（名前だけ
    だと、探す場所しだいでほかの powershell.exe が動くおそれがあるため）。起動し直す処理は common.ps1 の Start-Elevated の
    1か所だけで、install.ps1・uninstall.ps1 は、それを呼ぶ。起動は .NET の Process.Start で行う（起動できなかった理由の Windows
    の番号を受け取るため。Start-Process は、番号を持つ例外を、番号のない例外に置き換えて投げる）"""
    text = script(COMMON)
    elevate = body(text, "Start-Elevated")
    assert (
        elevate.count(
            '$Info = New-Object Diagnostics.ProcessStartInfo (Join-Path $PSHOME "powershell.exe")'
        )
        == 1
    )
    assert elevate.count("$Process = [Diagnostics.Process]::Start($Info)") == 1
    assert "$Info.FileName" not in elevate
    assert text.count("Diagnostics.Process") == 2
    for path in (INSTALL, UNINSTALL, COMMON):
        assert "Start-Process" not in code_only(script(path)), path
    for path in (INSTALL, UNINSTALL):
        assert script(path).count("Start-Elevated $PSCommandPath @(") == 1, path


def test_entrance_bat_files_are_install_and_uninstall():
    """packaging/zip/ の一番上の .bat は、導入の入口の install.bat、アンインストールの入口の uninstall.bat、起動の start.bat、
    コマンドラインの sumikeshi-cli.bat の4つ。PowerShell のスクリプトは scripts\\ の install.ps1・uninstall.ps1 と、その2つが
    読み込む common.ps1 の3つ"""
    assert sorted(p.name for p in ZIP_FILES.glob("*.bat")) == [
        "install.bat",
        "start.bat",
        "sumikeshi-cli.bat",
        "uninstall.bat",
    ]
    assert sorted(p.name for p in (ZIP_FILES / "scripts").glob("*.ps1")) == sorted(
        SCRIPTS
    )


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
    """導入先とアプリの一覧の鍵はアプリ（datadir）と同じ（common.ps1 に書く）。値の名前、発行元とリンク、種類ごとの表示の名前"""
    common = script(COMMON)
    assert f'$AppDirName = "{datadir.INSTALL_DIR_NAME}"' in common
    assert f'$UninstallKey = "{datadir.UNINSTALL_KEY}"' in common
    assert '$PerUserDir = Join-Path $env:LOCALAPPDATA "Programs\\$AppDirName"' in common
    assert "$AllUsersDir = Join-Path $env:ProgramFiles $AppDirName" in common
    text = script()
    assert '$Publisher = "Hideki Ohmura"' in text
    assert '$InfoUrl = "https://github.com/hohm-sdx/sumikeshi-studio/releases"' in text
    register = body(text, "Register-App")
    for name in ("DisplayName", "DisplayVersion", "Publisher", "InstallLocation",
                 "InstallDate", "DisplayIcon", "UninstallString", "URLInfoAbout"):  # fmt: skip
        assert f'"{name}"' in register, name
    for name in ("NoModify", "NoRepair", "EstimatedSize"):
        assert f'"{name}" = ' in register, name
    assert "-PropertyType DWord" in register
    # アンインストールのコマンドは、cmd.exe（System32 の絶対パス）で導入先の uninstall.bat を起動する（PowerShell が
    # uninstall.ps1 を読み込めなかったとき、uninstall.bat が文を出して待つため。更新でも登録し直す）
    assert '$Cmd = Join-Path ([Environment]::SystemDirectory) "cmd.exe"' in register
    assert (
        '"UninstallString" = "`"$Cmd`" /d /s /c `"`"$(Join-Path $Dir \'uninstall.bat\')`"`""'
        in register
    )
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
        rest.index(mixed)
        < rest.index("Install-AllUsers")
        < rest.index("Start-Elevated $PSCommandPath")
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
    assert rest.index("if (Test-NetworkPath $Source)") < rest.index(
        "Start-Elevated $PSCommandPath"
    )
    after = rest[rest.index("Start-Elevated $PSCommandPath") :]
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
    """自分だけ：自分のプロセスを見て、本体を展開して入れ（Install-Files）、HKCU、その利用者のデスクトップとスタートメニュー。
    すべてのユーザー：PC 全体のプロセスを見て、同じく本体を展開して入れ、HKLM、共通のデスクトップとすべてのユーザーの
    スタートメニュー。利用者ごとのことはしない。バージョンは app.json の値。アプリの一覧に登録するのは、本体を入れた後"""
    text = script()
    per_user = body(text, "Install-PerUser")
    assert per_user.index("Get-ToolUsers $Dir\n") < per_user.index(
        "Install-Files $Dir $App"
    )
    assert (
        'GetFolderPath("Desktop")' in per_user
        and 'GetFolderPath("Programs")' in per_user
    )
    all_users = body(text, "Install-AllUsers")
    assert all_users.index("Get-ToolUsers $Dir -AllUsers") < all_users.index(
        "Install-Files $Dir $App"
    )
    assert 'GetFolderPath("CommonDesktopDirectory")' in all_users
    assert 'GetFolderPath("CommonPrograms")' in all_users
    for per_user_thing in (
        "LOCALAPPDATA",
        "APPDATA",
        'GetFolderPath("Desktop")',
        "HKCU",
    ):
        assert per_user_thing not in all_users, per_user_thing
    for kind in (per_user, all_users):
        assert "$App.version" in kind
        assert kind.index("Install-Files $Dir $App") < kind.index("Register-App")


def test_install_files_check_before_replacing_previous():
    """本体を入れる処理：空きを確かめ、.new に展開し、ファイルの数を app.json と比べてから、前の導入を .old に名前を変え
    （変えられなければ使われているとして中止）、.new を導入先に名前を変える。どこかで止まったら .new を消す。プロセスは、
    管理者権限の段階では PC 全体を、そうでなければ自分のものを見る"""
    text = script()
    files = body(text, "Install-Files")
    order = [
        "$Free = Get-FreeBytes",
        "[IO.Compression.ZipFile]::ExtractToDirectory($AppZip, $New)",
        "if ($Count -ne [int]$App.files)",
        "Rename-Item -LiteralPath $Dir -NewName (Split-Path $Old -Leaf)",
        "Remove-Item -LiteralPath $New -Recurse -Force",
        "Rename-Item -LiteralPath $New -NewName (Split-Path $Dir -Leaf)",
    ]
    assert [files.index(w) for w in order] == sorted(files.index(w) for w in order)
    users = body(script(COMMON), "Get-ToolUsers")
    assert "Win32_Process" in users and "GetOwner" in users and "Get-Process" in users


# 本体の ZIP の確かめ（Read-AppPackage）と、本体を入れる処理（Install-Files）を、本物の関数のまま動かす。空き・名前の変更
# （使われているとき）・出す文は、見立てに置き換える
INSTALL_FILES_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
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
foreach ($case in @("update", "fresh", "count", "inuse", "space", "broken", "outside", "swapfail", "restorefail", "freshswapfail")) {
    $AppZip = Join-Path $Source $(if ($case -eq "broken") { "app/broken.zip" } elseif ($case -eq "outside") { "app/outside.zip" } else { "app/app.zip" })
    $App = [IO.File]::ReadAllText($AppJson) | ConvertFrom-Json
    if ($case -eq "count") { $App.files = 99 }
    $base = Join-Path $work "install_$case"
    $Dir = Join-Path $base "SumikeshiStudio"
    if ($case -notin @("fresh", "freshswapfail")) {
        New-Item -ItemType Directory -Force -Path $Dir | Out-Null
        foreach ($n in @("setup.bat", "start.bat")) { Set-Content -LiteralPath (Join-Path $Dir $n) "old" }
    }
    $InUse = $case -eq "inuse"
    $NewFails = $case -in @("swapfail", "restorefail", "freshswapfail")
    $RestoreFails = $case -eq "restorefail"
    $Free = $(if ($case -eq "space") { 1 } else { [long]1e15 })
    $Messages.Clear()
    $ok = Install-Files $Dir $App
    # 導入の手順と同じく、前の導入（.old）を消すのは、入れ終わったときだけ
    if ($ok) { Remove-Old $Dir }
    $result.install[$case] = [ordered]@{
        ok = $ok
        files = @(if (Test-Path -LiteralPath $Dir) { Get-ChildItem -LiteralPath $Dir -Recurse -File -Name | ForEach-Object { $_.Replace("\", "/") } | Sort-Object })
        leftovers = @(@("$Dir.old", "$Dir.new") | Where-Object { Test-Path -LiteralPath $_ }).Count
        kept = @(if (Test-Path -LiteralPath "$Dir.old") { Get-ChildItem -LiteralPath "$Dir.old" -Recurse -File -Name | ForEach-Object { $_.Replace("\", "/") } | Sort-Object })
        outside = Test-Path -LiteralPath (Join-Path $base "evil.txt")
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
    ファイルは残らない。導入がなければ、そのまま入れる）。ファイルの数が合わない・使われている・空きが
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
        [msg_function()]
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
                                 "messages": [f"インストール先（{tmp_path}/install_update/SumikeshiStudio）に展開しています…"]}  # fmt: skip
    assert install["fresh"]["ok"] is True and install["fresh"]["files"] == new
    for case in ("count", "inuse", "space", "broken", "outside", "swapfail"):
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
        f"中止しました（前のファイルが使われています）。墨消しスタジオを使う前に、フォルダ {dirs['restorefail']}.old の名前を "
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
    msg = msg_function()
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


# インストールのときに動くスクリプト（install.ps1 と、読み込む common.ps1）が使ってよいコマンド（スクリプトの中で定義した
# 関数のほか）とメソッド。どれも、プロセスを起動しない（プロセスを起動するのは、[Diagnostics.Process]::Start($Info) の
# 1か所だけ）。足すときは、そのコマンドやメソッドがプロセスを起動しないことを確かめてから足す
INSTALL_CMDLETS = {
    "Add-Type",
    "ConvertFrom-Json",
    "ForEach-Object",
    "Get-ChildItem",
    "Get-CimInstance",
    "Get-Content",
    "Get-Date",
    "Get-FileHash",
    "Get-Item",
    "Get-ItemProperty",
    "Get-Location",
    "Get-Process",
    "Get-UICulture",
    "Invoke-CimMethod",
    "Join-Path",
    "Measure-Object",
    "New-Item",
    "New-ItemProperty",
    "New-Object",
    "Out-Null",
    "Read-Host",
    "Remove-Item",
    "Rename-Item",
    "Sort-Object",
    "Split-Path",
    "Test-Path",
    "Where-Object",
    "Write-Host",
}
INSTALL_STATIC_METHODS = {
    "[Diagnostics.Process]::Start",
    "[guid]::NewGuid",
    "[IO.File]::Open",
    "[Environment]::GetFolderPath",
    "[IO.Compression.ZipFile]::ExtractToDirectory",
    "[IO.Compression.ZipFile]::OpenRead",
    "[IO.File]::ReadAllText",
    "[IO.Path]::GetFullPath",
    "[IO.Path]::GetPathRoot",
    "[Security.Cryptography.SHA256]::Create",
    "[Security.Principal.WindowsIdentity]::GetCurrent",
}
INSTALL_METHODS = {
    "ComputeHash",
    "CreateShortcut",
    "Dispose",
    "Equals",
    "GetBytes",
    "GetEnumerator",
    "IsInRole",
    "Normalize",
    "ReleaseMutex",
    "Save",
    "StartsWith",
    "ToLowerInvariant",
    "ToString",
    "ToUpper",
    "Trim",
    "TrimEnd",
    "WaitForExit",
    "WaitOne",
    "Write",
}
# New-Object で作ってよい型（COM は、ショートカットを作る WScript.Shell だけ）
INSTALL_NEW_OBJECTS = {
    "IO.DriveInfo",
    "System.Threading.Mutex",
    "Security.Principal.WindowsPrincipal",
    "Diagnostics.ProcessStartInfo",
    "-ComObject WScript.Shell",
}


def launch_problems(found: list[dict[str, str]]) -> list[str]:
    """呼び出しの一覧（powershell.calls）のうち、決めたもの（INSTALL_CMDLETS などと、スクリプトの中で定義した関数）の
    ほかの呼び出し。ドットで読み込むのは common.ps1 の1か所だけ、& は使わない。Invoke-CimMethod はプロセスの持ち主を
    読む GetOwner だけ、Add-Type はアセンブリの読み込みだけ"""
    functions = {c["name"] for c in found if c["kind"] == "function"}
    problems = []
    for c in found:
        kind, name, text = c["kind"], c["name"], c["text"]
        if kind == "function":
            continue
        if kind == "Dot":
            ok = text == '. "$PSScriptRoot\\common.ps1"'
        elif kind == "command":
            ok = name in INSTALL_CMDLETS or name in functions
            if name == "New-Object":
                ok = any(
                    re.match(rf"New-Object {re.escape(n)}\b", text)
                    for n in INSTALL_NEW_OBJECTS
                )
            elif name == "Invoke-CimMethod":
                ok = (
                    re.fullmatch(
                        r"Invoke-CimMethod -InputObject \$\w+ -MethodName GetOwner",
                        text,
                    )
                    is not None
                )
            elif name == "Add-Type":
                ok = re.fullmatch(r"Add-Type -AssemblyName [\w.]+", text) is not None
        elif kind == "static":
            ok = name in INSTALL_STATIC_METHODS
        elif kind == "method":
            ok = name in INSTALL_METHODS
        else:
            ok = False  # & など
        if not ok:
            problems.append(f"{c['file']}: {kind} {text}")
    return problems


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_install_starts_no_extracted_executable(tmp_path):
    """install.ps1（と、読み込む common.ps1）は、展開した実行ファイル（同梱の Python など）を起動しない。ふるまいを見るウイルス
    対策製品が、同じプロセスが書いた実行ファイルを起動する所で、インストールのプロセスを終了させることがあるため。
    スクリプトの中のコマンドとメソッドの呼び出しを、構文の解析ですべて並べ、決めたもの（プロセスを起動しないもの）の
    ほかに呼び出しがないことを確かめる。プロセスを起動するのは、管理者権限で自分を起動し直す1か所（$PSHOME の
    powershell.exe を指す ProcessStartInfo を [Diagnostics.Process]::Start に渡す）だけ。読み込むスクリプトは、同じ
    scripts\\ の common.ps1 だけ"""
    found = calls([INSTALL, COMMON], tmp_path / "pwsh")
    assert launch_problems(found) == []
    assert [c["text"] for c in found if c["kind"] == "Dot"] == [
        '. "$PSScriptRoot\\common.ps1"'
    ]
    assert [
        c["text"] for c in found if c["name"] == "[Diagnostics.Process]::Start"
    ] == ["[Diagnostics.Process]::Start($Info)"]
    assert [
        c["text"]
        for c in found
        if c["name"] == "New-Object" and "ProcessStartInfo" in c["text"]
    ] == [
        'New-Object Diagnostics.ProcessStartInfo (Join-Path $PSHOME "powershell.exe")'
    ]
    text = script() + script(COMMON)
    # 起動するファイルの名前を、後で変えない
    assert ".FileName" not in code_only(text)
    for word in (
        "python\\python.exe",
        "sumikeshi_studio.",
        "compileall",
        "nativecheck",
        "forminstall",
        "Samples",
    ):
        assert word not in text, word


def test_install_elevates_itself():
    """すべてのユーザー向けは、言語と -NoWait を渡して管理者権限で自分を起動し直す。終わるときは、-NoWait がなければ
    Enter を待つ"""
    text = script()
    assert (
        'Start-Elevated $PSCommandPath @("-Source", "`"$Source`"", "-Elevated", "-Language", $Lang, '
        '"-WindowsLanguage", $WinLang, "-ResultFile", "`"$Result`"") "install"'
        in body(text, "Invoke-Main")
    )
    # 管理者権限の段階は、最後まで済んだら、Enter を待つ前に結果のファイルに書く（インストールとアンインストール）
    assert "$script:ExitCode = 0\n        Set-ElevatedResult $ResultFile\n" in body(
        text, "Install-AllUsers"
    )
    assert "$script:ExitCode = 0\n            Set-ElevatedResult $ResultFile\n" in body(
        script(UNINSTALL), "Invoke-Main"
    )
    elevate = body(script(COMMON), "Start-Elevated")
    assert 'if ($NoWait) { $All += "-NoWait" }' in elevate
    assert '$Info.Verb = "RunAs"' in elevate
    assert elevate.index("$Process.WaitForExit()") < elevate.index(
        "return $Process.ExitCode"
    )
    assert text.rstrip().endswith("exit $script:ExitCode")
    assert 'Read-Host (Msg "Enter を押すと閉じます。" "Press Enter to close.")' in text


def test_install_does_not_use_network():
    text = script()
    assert [w for w in NETWORK if w in text] == []


def ending(text: str) -> str:
    """スクリプトの終わりの finally から後"""
    return text[text.rindex("} finally {") :]


ELEVATE_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "<LANG>"
$NoWait = $true
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
# 起動する実行ファイルを、ない場所に置き換える（ProcessStartInfo を作る所だけを置き換え、Process.Start は本物）
function New-Object([string]$TypeName, $ArgumentList) {
    $script:Requested = @($TypeName, [string]$ArgumentList)
    $script:Made = [Diagnostics.ProcessStartInfo]::new((Join-Path '<WORK>' "none.exe"))
    return $script:Made
}
Set-Location -LiteralPath '<WORK>'
$Result = Start-Elevated '<WORK>/scripts/install.ps1' @("-Source", '"C:\x"', "-Elevated") "<TASK>"
$Failures = [ordered]@{}
foreach ($Task in @("install", "uninstall")) {
    foreach ($Code in @(1223, 5, $null)) { $Failures["$Task/$Code"] = Get-ElevationFailure $Task $Code }
}
$Codes = [ordered]@{
    nested = Get-Win32Code ([Management.Automation.MethodInvocationException]::new("m", [ComponentModel.Win32Exception]::new(1223)))
    plain = Get-Win32Code ([InvalidOperationException]::new("no number"))
}
[ordered]@{
    result = $Result; messages = @($Messages); type = $Requested[0]; file = $Requested[1]
    pshome = (Join-Path $PSHOME "powershell.exe"); arguments = $Made.Arguments; verb = $Made.Verb
    shell = $Made.UseShellExecute; dir = $Made.WorkingDirectory; failures = $Failures; codes = $Codes
} | ConvertTo-Json -Depth 3
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.skipif(
    shutil.which("xdg-open") is not None,
    reason="xdg-open があると、.NET がない実行ファイルを xdg-open で開こうとする（起動できない場面を作れない）",
)
@pytest.mark.parametrize("lang", ["ja", "en"])
def test_elevation_failure_shows_windows_error_code(tmp_path, lang):
    """管理者権限で起動できなかったときは、Windows のエラーの番号で文を変える。「いいえ」を押したとき（1223）は
    取り消された文、ほかの番号のときは番号を入れた文、番号が分からないときは番号のない文。番号は画面にだけ出し、ファイルには
    書かない。番号は、Process.Start の例外（PowerShell が包んだ MethodInvocationException）の中の Win32Exception から読む。
    起動できなかったら $null を返す。起動する powershell.exe・引数（-NoWait を足す）・管理者権限の指定・作業フォルダは、
    Start-Process と同じ（本物の Process.Start に、ない実行ファイルを渡して確かめる）"""
    work = tmp_path / "work"
    work.mkdir()
    common = script(COMMON)
    functions = "\n".join(
        [msg_function()]
        + [
            body(common, n)
            for n in ("Get-Win32Code", "Get-ElevationFailure", "Start-Elevated")
        ]
    )
    ps = (
        ELEVATE_HARNESS.replace("<FUNCTIONS>", functions)
        .replace("<LANG>", lang)
        .replace("<WORK>", str(work))
        .replace("<TASK>", "install")
    )
    got = run_json(ps, tmp_path / "pwsh")
    elevating, failed = got["messages"]
    assert got["result"] is None
    assert (
        elevating
        == {
            "ja": "管理者権限で続けます。表示される確認で「はい」を押すか、管理者のアカウントのパスワードを入力してください。",
            "en": "Continuing with administrator rights. In the prompt that appears, click Yes or enter the password of an administrator account.",
        }[lang]
    )
    pattern = {
        "ja": r"管理者権限で起動できなかったため、インストールしませんでした（Windows のエラーの番号：\d+）。",
        "en": r"Setup was not done because it could not start with administrator rights \(Windows error code: \d+\)\.",
    }[lang]
    assert re.fullmatch(pattern, failed), failed
    assert got["type"] == "Diagnostics.ProcessStartInfo"
    assert got["file"] == got["pshome"]
    assert got["arguments"] == (
        f'-NoProfile -ExecutionPolicy Bypass -File "{work}/scripts/install.ps1" -Source "C:\\x" -Elevated -NoWait'
    )
    assert (got["verb"], got["shell"], got["dir"]) == ("RunAs", True, str(work))
    assert got["codes"] == {"nested": 1223, "plain": None}
    assert (
        got["failures"]
        == {
            "ja": {
                "install/1223": "管理者権限での実行が取り消されたため、インストールしませんでした。",
                "install/5": "管理者権限で起動できなかったため、インストールしませんでした（Windows のエラーの番号：5）。",
                "install/": "管理者権限で起動できなかったため、インストールしませんでした。",
                "uninstall/1223": "管理者権限での実行が取り消されたため、アンインストールしませんでした。",
                "uninstall/5": "管理者権限で起動できなかったため、アンインストールしませんでした（Windows のエラーの番号：5）。",
                "uninstall/": "管理者権限で起動できなかったため、アンインストールしませんでした。",
            },
            "en": {
                "install/1223": "Setup was not done because running with administrator rights was canceled.",
                "install/5": "Setup was not done because it could not start with administrator rights (Windows error code: 5).",
                "install/": "Setup was not done because it could not start with administrator rights.",
                "uninstall/1223": "Nothing was uninstalled because running with administrator rights was canceled.",
                "uninstall/5": "Nothing was uninstalled because it could not start with administrator rights (Windows error code: 5).",
                "uninstall/": "Nothing was uninstalled because it could not start with administrator rights.",
            },
        }[lang]
    )


def test_install_takes_answers_as_arguments():
    """-Kind・-NoWait を受け取る。値は、何をするより先に決まりに合うかを確かめ、合わなければ文を出して止める
    （既定の答えにしない）。-Kind は種類の問いの答えになるだけで（渡さなければ、前のインストールの種類か、尋ねた答え）、
    管理者権限の確かめや起動し直しは変わらない。-NoWait なら、終わるときに Enter を待たない"""
    text = script()
    head = text[: text.index("$ErrorActionPreference")]
    for line in ('[string]$Kind = ""', "[switch]$NoWait"):
        assert line in head
    choice = body(script(COMMON), "Test-Choice")
    assert "if (-not $Value -or $Value -in $Allowed) { return $true }" in choice
    assert choice.index("Write-Host") < choice.index("return $false")
    main = body(text, "Invoke-Main")
    checks = [
        'Test-Choice "Kind" $Kind @("1", "2")',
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
    order = [
        "if ($DeleteData)",
        "$RemoveData = Read-Yes",
        "Start-Elevated $PSCommandPath",
    ]
    assert [main.index(s) for s in order] == sorted(main.index(s) for s in order)
    assert (
        'Start-Elevated $PSCommandPath @("-Elevated", "-Language", $Lang, "-ResultFile", "`"$Result`"") "uninstall"'
        in main
    )
    assert 'if ($NoWait) { $All += "-NoWait" }' in body(
        script(COMMON), "Start-Elevated"
    )
    end = ending(text)
    assert end.index("if (-not $NoWait) {") < end.index("Read-Host")


UNINSTALL = ZIP_FILES / "scripts" / "uninstall.ps1"
# install.ps1 と uninstall.ps1 の両方が使う関数（common.ps1 に書く）
SHARED = (
    "Get-SavedLanguage",
    "Get-Language",
    "Msg",
    "Test-Wow64",
    "Test-Under",
    "Test-SamePath",
    "Test-Elevated",
    "Test-Choice",
    "Get-ToolUsers",
    "Start-Elevated",
    "Enter-InstallLock",
    "Exit-InstallLock",
    "New-ResultPath",
    "Set-ElevatedResult",
    "Get-ElevatedResult",
)


def test_uninstall_messages_and_bat():
    """アンインストールが出す文は、すべて Msg の形。uninstall.bat は、自分の入った導入先のフォルダの名前を変えて消すので、
    (goto) でバッチ ファイルを抜けてから PowerShell を起動する1行で、受け取った引数をそのまま scripts\\ の uninstall.ps1 に
    渡す。PowerShell が uninstall.ps1 を読み込めなかったとき（番号 1）は、同じ行の続きで、install.bat と同じ文（BLOCKED）と
    実行ポリシーの一覧を出し、-NoWait がなければ Enter を待って、1 で終える（.bat を抜けた後は続きの行を読めないため）。
    .bat を抜けた後の cmd /c は、最後に動いたコマンドの戻り値で終わり、条件が偽の if は 0 を返すので、if を括弧で括り、
    行の最後で、その時の番号（call が動くときに %errorlevel% を展開する）で cmd.exe を終える（0・2 とほかの番号も、
    PowerShell の番号のまま返すため）。文は、その行より前に、コード ページで選んで変数に入れる（行の % の変数は、行を読む
    ときに展開されるため）。PowerShell は、install.bat と同じく共通の .bat で探す。共通の .bat がないときの日本語の行は、
    PowerShell が見つかったときに読む行より後に置く（コード ページが 932 でないとき、ふだんの流れが読み飛ばす CP932 の行を
    増やさないため）"""
    assert message_problems(script(UNINSTALL), ALLOWED) == []
    # 共通の .bat がないときの日本語の行を、コード ページが 932 のときにだけ出す理由
    assert "タ".encode("cp932")[-1:] == b"^"

    def messages(lang):
        stopped, above, show, close = BLOCKED[lang]
        kind = "アンインストール" if lang == "ja" else "Uninstallation"
        return [
            f'set "SUMIKESHI_STOPPED={stopped.format(kind)}"',
            f'set "SUMIKESHI_ABOVE={above}"',
            f'set "SUMIKESHI_SHOW={show}"',
            f'set "SUMIKESHI_CLOSE={close}"',
        ]

    expected = (
        '(goto) 2>nul & cd /d "%TEMP%" & "%SUMIKESHI_POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File '
        '"%~dp0scripts\\uninstall.ps1" %* & (if errorlevel 1 if not errorlevel 2 (echo. & echo %SUMIKESHI_STOPPED% & '
        'echo "%~dp0scripts\\uninstall.ps1" & echo %SUMIKESHI_ABOVE% & '
        + POLICY_LIST
        + " & echo %SUMIKESHI_SHOW% & "
        '(if not "%SUMIKESHI_NOWAIT%"=="1" set /p "SUMIKESHI_ENTER=%SUMIKESHI_CLOSE%") & '
        '"%SystemRoot%\\System32\\cmd.exe" /d /c exit 1)) & '
        'call "%SystemRoot%\\System32\\cmd.exe" /d /c exit %%errorlevel%%'
    )
    assert bat_commands(ZIP_FILES / "uninstall.bat") == [
        *call_finder("scripts\\find_powershell.bat"),
        *READ_OPTIONS,
        'if not "%SUMIKESHI_CHCP:932=%"=="%SUMIKESHI_CHCP%" goto messages_ja',
        *messages("en"),
        "goto run",
        ":messages_ja",
        *messages("ja"),
        ":run",
        expected,
        *POWERSHELL_MISSING,
        *FINDER_MISSING_UNINSTALL,
    ]


# すべてのユーザー向けのインストールの Invoke-Main を、種類の問いに 2 と答えた後から動かす。管理者権限で起動し直した段階
# （Start-Elevated の戻り値）と、管理者として実行したときのインストール（Install-AllUsers が最後まで済めば終了の番号を 0
# にする）の結果は、<ELEVATED>・<CODE>・<FINISH> で決める。出した文と終了の番号を出す
INSTALL_ELEVATION_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Test-Wow64 { return $false }
function Get-InstalledFolder { return $false }
function Read-AppPackage { return @{ Version = "0" } }
function Get-KindAnswer { return "2" }
# 前のインストールはないものとし、結果のファイル（%TEMP% の下）だけは本当に見る
function Test-Path([string]$Path, [string]$LiteralPath) {
    if ($LiteralPath -and $LiteralPath.StartsWith($env:TEMP)) { return Microsoft.PowerShell.Management\Test-Path -LiteralPath $LiteralPath }
    return $false
}
function Test-Elevated { return $script:ElevatedNow }
function Test-NetworkPath { return $false }
function Start-Elevated($Script, $Arguments, $Kind) {
    # 管理者権限の段階が最後まで済んだら、渡された結果のファイルに書く（Set-ElevatedResult）
    if ($script:Done) { Set-ElevatedResult ($Arguments[$Arguments.IndexOf("-ResultFile") + 1].Trim('"')) }
    return $script:Code
}
function Install-AllUsers { if ($script:Finish) { $script:ExitCode = 0 } }
$env:TEMP = $args[0]
$Kind = ""; $Language = ""; $WindowsLanguage = ""; $WinLang = "ja"; $Source = "C:\x"; $Elevated = $false
$AllUsersDir = "C:\Program Files\SumikeshiStudio"; $PerUserDir = "C:\u"; $UninstallKey = "Software\x"
$ElevatedNow = <ELEVATED>; $Code = <CODE>; $Finish = <FINISH>; $Done = <DONE>
$script:ExitCode = 2
Invoke-Main
[ordered]@{ messages = @($Messages); code = $script:ExitCode; left = @(Get-ChildItem -LiteralPath $env:TEMP -Name) } | ConvertTo-Json -Compress
"""
INSTALLED_ALL_USERS = "この PC のすべてのユーザー向けにインストールしました"
# 管理者権限の段階の PowerShell が install.ps1 を見つけられなかったとき（番号 -196608）の文。{0} は展開したフォルダ
ELEVATED_SOURCE_UNREADABLE = (
    "展開したフォルダ（{0}）からは、すべてのユーザー向けにインストールできませんでした。この PC の中のフォルダ"
    "（「ダウンロード」など）に ZIP を展開してから、もう一度実行してください。"
)


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize(
    ("elevated", "code", "finish", "done", "expected"),
    [
        ("$false", "0", "$false", "$true", 0),
        # 結果のファイルを書けなかったとき（別のアカウントの管理者権限の段階など）は、番号で決める
        ("$false", "0", "$false", "$false", 0),
        # 済んだ後に、管理者権限のウィンドウを × で閉じた（番号は 0xC000013A）
        ("$false", "-1073741510", "$false", "$true", 0),
        ("$false", "2", "$false", "$false", 2),
        ("$false", "5", "$false", "$false", 2),
        # 管理者権限の段階の PowerShell が install.ps1 を見つけられなかった（subst で作ったドライブなど。0xFFFD0000）
        ("$false", "-196608", "$false", "$false", 2),
        ("$false", "$null", "$false", "$false", 2),
        ("$true", "$null", "$true", "$false", 0),
        ("$true", "$null", "$false", "$false", 2),
    ],
)
def test_install_for_all_users_reports_success_only_when_finished(
    tmp_path, elevated, code, finish, done, expected
):
    """すべてのユーザー向けのインストールで「インストールしました」を出し、終了の番号を 0 にするのは、管理者権限の段階が
    最後まで済んだと結果のファイルに書いたとき（ウィンドウを × で閉じて番号が 0 でなくても）か、結果がなく番号が 0 のとき
    （管理者として実行したときは、Install-AllUsers が最後まで済んだとき）だけ。結果のファイルは、読んだら消す。管理者権限の段階が 0 で
    ない番号で終わったときは、最後まで終わらなかったことと番号を出し、起動できなかったとき（$null）は何も足さずに、
    どちらも 2 のまま返す。番号が -196608（管理者権限の段階の PowerShell が install.ps1 を見つけられなかった）のときは、
    番号の代わりに、展開したフォルダからはインストールできなかったことと、この PC の中のフォルダに展開し直すことを出す"""
    functions = "\n".join(
        [
            msg_function(),
            body(script(COMMON), "Test-Choice"),
            *[
                body(script(COMMON), name)
                for name in (
                    "New-ResultPath",
                    "Set-ElevatedResult",
                    "Get-ElevatedResult",
                )
            ],
            body(script(), "Invoke-Main"),
        ]
    )
    ps = (
        INSTALL_ELEVATION_HARNESS.replace("<FUNCTIONS>", functions)
        .replace("<ELEVATED>", elevated)
        .replace("<CODE>", code)
        .replace("<FINISH>", finish)
        .replace("<DONE>", done)
    )
    temp = tmp_path / "temp"
    temp.mkdir()
    got = run_json(ps, tmp_path / "pwsh", [str(temp)])
    assert got["code"] == expected
    assert got["left"] == []
    succeeded = [m for m in got["messages"] if m.startswith(INSTALLED_ALL_USERS)]
    assert len(succeeded) == (1 if expected == 0 else 0), got["messages"]
    if code == "$null":
        # 起動できなかったとき（UAC の「いいえ」など）は、Start-Elevated が文を出しているので、何も足さない
        assert got["messages"] == ([succeeded[0]] if expected == 0 else [])
    if elevated == "$false" and expected == 2 and code == "-196608":
        assert got["messages"] == [ELEVATED_SOURCE_UNREADABLE.format("C:\\x")]
    elif elevated == "$false" and expected == 2 and code != "$null":
        stopped = (
            f"すべてのユーザー向けのインストールは、最後まで終わりませんでした（終了の番号 {code}）。"
            "管理者権限のウィンドウに出た文を確かめてください。"
        )
        assert got["messages"] == [stopped]


# すべてのユーザー向けのアンインストールの Invoke-Main を、データも削除すると答えた形で動かす。管理者権限で起動し直した段階
# の結果（Start-Elevated の戻り値）は <CODE> で決める。出した文、削除したフォルダ、終了の番号を出す
UNINSTALL_ELEVATION_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
$Removed = New-Object System.Collections.Generic.List[string]
function Test-Wow64 { return $false }
function Test-SamePath($A, $B) { return $B -eq $AllUsersDir }
function Test-Path { return $true }
function Get-SavedFormsFolder { return "" }
function Get-FormsPlace { return "default" }
function Test-Elevated { return $false }
function Start-Elevated($Script, $Arguments, $Kind) {
    if ($script:Done) { Set-ElevatedResult ($Arguments[$Arguments.IndexOf("-ResultFile") + 1].Trim('"')) }
    return $script:Code
}
function Remove-Program { return $true }
# データの削除は記録だけにし、結果のファイル（%TEMP% の下）は本当に消す
function Remove-Item([string]$LiteralPath, [switch]$Recurse, [switch]$Force) {
    if ($LiteralPath.StartsWith($env:TEMP)) { Microsoft.PowerShell.Management\Remove-Item -LiteralPath $LiteralPath -Force }
    else { $script:Removed.Add($LiteralPath) }
}
$env:TEMP = $args[0]
$env:LOCALAPPDATA = "/local"; $env:APPDATA = "/roaming"
$DeleteData = "y"; $Language = ""; $Here = "C:\Program Files\SumikeshiStudio"; $Elevated = $false; $Yes = $true
$AllUsersDir = "C:\Program Files\SumikeshiStudio"; $PerUserDir = "C:\u"
$Code = <CODE>; $Done = <DONE>
$script:ExitCode = 2
Invoke-Main
[ordered]@{ messages = @($Messages); removed = @($Removed); code = $script:ExitCode; left = @(Microsoft.PowerShell.Management\Get-ChildItem -LiteralPath $env:TEMP -Name) } | ConvertTo-Json -Compress
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize(
    ("code", "done", "removed"),
    [
        ("0", "$true", True),
        # 結果のファイルを書けなかったとき（別のアカウントの管理者権限の段階など）は、番号で決める
        ("0", "$false", True),
        # 消せた後に、管理者権限のウィンドウを × で閉じた（番号は 0xC000013A）
        ("-1073741510", "$true", True),
        ("2", "$false", False),
        ("5", "$false", False),
        ("$null", "$false", False),
    ],
)
def test_uninstall_for_all_users_stops_when_elevated_step_fails(
    tmp_path, code, done, removed
):
    """すべてのユーザー向けのアンインストールは、管理者権限の段階がプログラムを消せたと結果のファイルに書いたとき（ウィンドウを
    × で閉じて番号が 0 でなくても）か、結果がなく番号が 0 のときだけ、この利用者のデータを削除し、「アンインストールしました。」
    を出して 0 で終える。ほかの番号で終わったとき（ほかの利用者がアプリを起動していたときなど）と、起動できなかったとき
    （$null）は、データを削除せず、何も出さずに 2 のまま返す（プログラムが残っているので）。結果のファイルは、読んだら消す"""
    functions = "\n".join(
        [
            msg_function(),
            body(script(COMMON), "Test-Choice"),
            *[
                body(script(COMMON), name)
                for name in (
                    "New-ResultPath",
                    "Set-ElevatedResult",
                    "Get-ElevatedResult",
                )
            ],
            body(script(UNINSTALL), "Invoke-Main"),
        ]
    )
    ps = (
        UNINSTALL_ELEVATION_HARNESS.replace("<FUNCTIONS>", functions)
        .replace("<CODE>", code)
        .replace("<DONE>", done)
    )
    temp = tmp_path / "temp"
    temp.mkdir()
    got = run_json(ps, tmp_path / "pwsh", [str(temp)])
    assert got["left"] == []
    if removed:
        assert got["code"] == 0
        assert got["removed"] == ["/local/SumikeshiStudio", "/roaming/SumikeshiStudio"]
        assert got["messages"][0] == "アンインストールしました。"
    else:
        assert got == {"messages": [], "removed": [], "code": 2, "left": []}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_elevated_result_is_not_written_over_existing_file(tmp_path):
    """管理者権限の段階は、結果のファイルを新しく作るときだけ書く（利用者が書けるフォルダなので、同じ名前のファイルやリンクが
    既にあれば、その先を書き換えない）。書けないときは、元の段階は今までの形の番号で決める"""
    common = script(COMMON)
    ps = "\n".join(
        [body(common, "Set-ElevatedResult"), body(common, "Get-ElevatedResult")]
        + [
            "$New = Join-Path $args[0] 'new.txt'",
            "$Old = Join-Path $args[0] 'old.txt'",
            "[IO.File]::WriteAllText($Old, 'keep')",
            "Set-ElevatedResult $New",
            "Set-ElevatedResult $Old",
            "$Kept = [IO.File]::ReadAllText($Old)",
            "[ordered]@{ new = (Get-ElevatedResult $New); old = $Kept; left = @(Get-ChildItem -LiteralPath $args[0] -Name) } | ConvertTo-Json -Compress",
        ]
    )
    folder = tmp_path / "temp"
    folder.mkdir()
    got = run_json(ps, tmp_path / "pwsh", [str(folder)])
    assert got == {"new": True, "old": "keep", "left": ["old.txt"]}


# 32ビットの場所の前のバージョン（install.ps1 の Test-X86Install・Remove-X86Install・Get-InstalledKind）を、作業用のフォルダで
# 動かす。<RUNNING> は、そのフォルダで動いているアプリの利用者
X86_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
$UninstallKey = "Software\Microsoft\Windows\CurrentVersion\Uninstall\SumikeshiStudio"
$AppDirName = "SumikeshiStudio"
${env:ProgramFiles(x86)} = $args[0]
<VALUES>
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Get-ToolUsers { return @(<RUNNING>) }
$PerUserDir = Join-Path $args[0] "per-user"
$AllUsersDir = Join-Path $args[0] "all-users"
$result = [ordered]@{ key = $X86Key; kind = (Get-InstalledKind) }
$result.removed = Remove-X86Install
$result.left = @(Get-ChildItem -LiteralPath $args[0] -Name)
$result.messages = @($Messages)
$result | ConvertTo-Json -Compress
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize(
    ("x86", "running", "expected"),
    [
        (True, "", {"kind": "2", "removed": True, "left": [], "message": "removed"}),
        (
            True,
            '"A"',
            {
                "kind": "2",
                "removed": False,
                "left": ["SumikeshiStudio"],
                "message": "stopped",
            },
        ),
        (False, "", {"kind": "", "removed": True, "left": [], "message": None}),
    ],
)
def test_install_replaces_previous_version_in_32_bit_location(
    tmp_path, x86, running, expected
):
    """前のバージョンを32ビットの PowerShell からすべてのユーザー向けに入れた場所（Program Files (x86) と WOW6432Node の登録）に
    インストールがあれば、すべてのユーザー向けのインストールがあるとみなし（種類を尋ねずに、すべてのユーザー向けで更新する）、
    管理者権限の段階で消して、そのことを出す。そこでアプリが動いていれば、何も消さずに止める"""
    text = script()
    start = text.index("$X86Dir = ")
    values = text[start : text.index("\n", text.index("$X86Key = ")) + 1]
    functions = "\n".join(
        [msg_function()]
        + [
            body(text, name)
            for name in ("Test-X86Install", "Remove-X86Install", "Get-InstalledKind")
        ]
    )
    root = tmp_path / "programs-x86"
    root.mkdir()
    folder = root / "SumikeshiStudio"
    if x86:
        (folder / "python").mkdir(parents=True)
    ps = (
        X86_HARNESS.replace("<VALUES>", values)
        .replace("<FUNCTIONS>", functions)
        .replace("<RUNNING>", running)
    )
    got = run_json(ps, tmp_path / "pwsh", [str(root)])
    assert (
        got["key"]
        == "Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SumikeshiStudio"
    )
    assert (got["kind"], got["removed"], got["left"]) == (
        expected["kind"],
        expected["removed"],
        expected["left"],
    )
    messages = {
        "removed": [f"前のバージョンの墨消しスタジオ（{folder}）を削除しました。"],
        "stopped": [
            (
                f"前のバージョンの墨消しスタジオ（{folder}）を削除できないため、中止しました。"
                "墨消しスタジオを閉じてから、もう一度実行してください。"
            )
        ],
        None: [],
    }
    assert got["messages"] == messages[expected["message"]]
    # 管理者権限の段階は、アプリが動いていないことを確かめた後、インストール先に入れる前に消す
    install = body(text, "Install-AllUsers")
    order = [
        "Get-ToolUsers $Dir -AllUsers",
        "if (-not (Remove-X86Install)) { return }",
        "Install-Files $Dir $App",
    ]
    assert [install.index(s) for s in order] == sorted(install.index(s) for s in order)


# common.ps1 がないか読み込めないときに、install.ps1・uninstall.ps1 が出す文（英語、日本語の順）
COMMON_MISSING = {
    "install.ps1": [
        "scripts\\common.ps1 was not found or could not be read. Extract the whole ZIP again, and then run install.bat.",
        "配布用パッケージの scripts\\common.ps1 が見つからないか、読み込めません。ZIP をもう一度すべて展開してから、install.bat を実行してください。",
    ],
    "uninstall.ps1": [
        "A file needed for uninstalling (scripts\\common.ps1) is missing or could not be read. Reinstall Sumikeshi Studio, and then uninstall it again.",
        "アンインストールに必要なファイル（scripts\\common.ps1）がないか、読み込めません。墨消しスタジオをインストールし直してから、もう一度アンインストールしてください。",
    ],
}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize("name", ["install.ps1", "uninstall.ps1"])
@pytest.mark.parametrize("common", ["missing", "broken"])
def test_scripts_tell_to_extract_again_when_common_cannot_be_read(
    tmp_path, name, common
):
    """同じフォルダの common.ps1 がないか、構文の誤りで読み込めないときは、展開し直す（アンインストールはインストールし
    直す）よう、英語と日本語の両方で伝えて、2 で終える（1 で終えると、.bat が、実行ポリシーなどで PowerShell がスクリプトを
    読み込めなかったと見分け、管理者に見せるよう案内するため）"""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(ZIP_FILES / "scripts" / name, scripts / name)
    if common == "broken":
        (scripts / "common.ps1").write_text("function Msg( {\n", "utf-8-sig")
    args = ["-NoWait"] + (["-Source", str(tmp_path)] if name == "install.ps1" else [])
    out = subprocess.run(
        [
            PWSH,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(scripts / name),
            *args,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=pwsh_env(tmp_path / "pwsh"),
        timeout=180,
        check=False,
    )
    assert out.returncode == 2, out.stderr
    assert out.stdout.splitlines() == COMMON_MISSING[name]


# アンインストールの Remove-Program を、作業用のフォルダの導入先で動かす（アプリのプロセスはない。ショートカットのフォルダと
# アプリの一覧の鍵は、ないものとする）。消した後に残ったフォルダの名前を出す
REMOVE_PROGRAM_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "ja"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Get-ToolUsers { return @() }
$AppNames = @("墨消しスタジオ", "Sumikeshi Studio")
$UninstallKey = "Software\x"
$role = $args[0]
$Root = $args[1]
$Dir = Join-Path $Root "SumikeshiStudio"
if ($role -eq "hold") {
    $Lock = Enter-InstallLock $Dir
    [Console]::Out.WriteLine("held: $([bool]$Lock)")
    [Console]::Out.Flush()
    $end = (Get-Date).AddSeconds(120)
    while (-not (Test-Path -LiteralPath (Join-Path $Root "release")) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 100 }
    exit 0
}
foreach ($Path in @($Dir, "$Dir.new")) {
    if (-not (Test-Path -LiteralPath $Path)) { [void](New-Item -ItemType Directory -Path (Join-Path $Path "python")) }
}
$ok = Remove-Program $Dir "HKCU" (Join-Path $Root "desktop") (Join-Path $Root "programs")
[ordered]@{ ok = $ok; left = @(Get-ChildItem -LiteralPath $Root -Name -Directory); messages = @($Messages) } | ConvertTo-Json -Compress
"""


def remove_program_command(tmp_path: Path) -> list[str]:
    """REMOVE_PROGRAM_HARNESS を動かす pwsh のコマンド（役と、導入先を置くフォルダを後に足す）"""
    functions = "\n".join(
        [msg_function()]
        + [
            body(script(COMMON), name)
            for name in ("Enter-InstallLock", "Exit-InstallLock")
        ]
        + [body(script(UNINSTALL), "Remove-Program")]
    )
    work = tmp_path / "pwsh"
    work.mkdir(exist_ok=True)
    ps = work / "remove.ps1"
    ps.write_text(REMOVE_PROGRAM_HARNESS.replace("<FUNCTIONS>", functions), "utf-8")
    return [PWSH, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(ps)]


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_uninstall_removes_new_folder_left_by_stopped_setup(tmp_path):
    """アンインストールは、導入先と、その .old のほかに、前のインストールが途中で止まって残した .new も消す（アンインストール
    した後に、本体を展開した大きさのフォルダが残らないように）"""
    root = tmp_path / "programs-root"
    root.mkdir()
    out = subprocess.run(remove_program_command(tmp_path) + ["uninstall", str(root)], capture_output=True, text=True,
                         encoding="utf-8", env=pwsh_env(tmp_path / "pwsh"), timeout=180, check=True)  # fmt: skip
    assert json.loads(out.stdout) == {"ok": True, "left": [], "messages": []}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_uninstall_stops_while_same_folder_is_being_installed(tmp_path):
    """同じインストール先へのインストール（かアンインストール）が mutex を持っているあいだは、アンインストールは何も消さずに
    （インストールが展開している .new も、入れたばかりのインストール先も消さずに）、止めたことを出して止まる。mutex は、
    インストールと同じ値（インストール先）から作る。持っていた処理が終われば、アンインストールできる"""
    root = tmp_path / "programs-root"
    root.mkdir()
    command = remove_program_command(tmp_path)
    env = pwsh_env(tmp_path / "pwsh")
    holder = subprocess.Popen(command + ["hold", str(root)], stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env)  # fmt: skip
    try:
        assert holder.stdout.readline().strip() == "held: True"
        busy = subprocess.run(command + ["uninstall", str(root)], capture_output=True, text=True, encoding="utf-8",
                              env=env, timeout=180, check=True)  # fmt: skip
    finally:
        (root / "release").touch()
        holder.wait(timeout=180)
    stopped = (
        "同じインストール先へのインストールかアンインストールが実行中のため、アンインストールしませんでした。"
        "実行中の処理が終わってから、もう一度アンインストールしてください。"
    )
    assert json.loads(busy.stdout) == {
        "ok": False,
        "left": ["SumikeshiStudio", "SumikeshiStudio.new"],
        "messages": [stopped],
    }
    (root / "release").unlink()
    after = subprocess.run(command + ["uninstall", str(root)], capture_output=True, text=True, encoding="utf-8",
                           env=env, timeout=180, check=True)  # fmt: skip
    assert json.loads(after.stdout) == {"ok": True, "left": [], "messages": []}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_install_date_is_gregorian_whatever_calendar_is_chosen(tmp_path):
    """アプリの一覧の InstallDate は、利用者が Windows の暦を和暦にしていても、西暦の yyyyMMdd（今の暦によらない書き方）"""
    line = next(
        s.strip()
        for s in script().splitlines()
        if s.strip().startswith('"InstallDate"')
    )
    expression = line.split("=", 1)[1].strip()
    ps = (
        "$culture = [Globalization.CultureInfo]::new('ja-JP')\n"
        "$culture.DateTimeFormat.Calendar = [Globalization.JapaneseCalendar]::new()\n"
        "[Threading.Thread]::CurrentThread.CurrentCulture = $culture\n"
        f"$value = {expression}\n"
        "[ordered]@{ value = $value; want = [DateTime]::Now.ToString('yyyyMMdd', [Globalization.CultureInfo]::InvariantCulture) } | ConvertTo-Json -Compress\n"
    )
    got = run_json(ps, tmp_path / "pwsh")
    assert got["value"] == got["want"]


def test_scripts_return_2_when_they_ran_and_stopped():
    """install.ps1・uninstall.ps1 は、最後まで済んだときだけ 0 にし、動いた後に途中で止めたときは初めの 2 のまま返す（1 は、
    PowerShell がスクリプトを読み込めなかったときの番号として、install.bat・uninstall.bat が見分ける）。install.ps1 の元の段階は、
    管理者権限の段階の番号が 0 でなければ、その番号を文で示し（-196608 のときは、番号の代わりに展開し直す場所を示す）、自分は
    2 のまま返す"""
    for path in (INSTALL, UNINSTALL):
        text = script(path)
        assert text.count("$script:ExitCode = 2\ntry {") == 1, path
        assert not re.search(r"\$script:ExitCode = (?!0\b|2\b)", text), path
    main = body(script(), "Invoke-Main")
    assert (
        "if ($Done -or $Code -eq 0) { $script:ExitCode = 0 } elseif ($Code -eq -196608) {"
        in main
    )
    assert "} else {" in main[main.index("elseif ($Code -eq -196608)") :]
    assert "-f $Code)" in main
    assert "$script:ExitCode = $Code" not in main


WOW64_HARNESS = r"""
$ErrorActionPreference = "Stop"
$Lang = "<LANG>"
<FUNCTIONS>
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Test-Wow64 { return $true }
$Reached = $false
function Get-InstalledFolder { $script:Reached = $true; return $true }
function Test-SamePath { $script:Reached = $true; return $false }
$Kind = ""; $Language = ""; $WindowsLanguage = ""; $DeleteData = ""; $Source = "x"; $Here = "x"
Invoke-Main
[ordered]@{ messages = @($Messages); reached = $Reached } | ConvertTo-Json -Compress
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("name", ["install.ps1", "uninstall.ps1"])
def test_scripts_stop_in_32_bit_powershell_on_64_bit_windows(tmp_path, name, lang):
    """install.ps1・uninstall.ps1 は、64ビットの Windows で32ビットの PowerShell として動いていたら（Test-Wow64）、引数の
    確かめの直後に、.bat をダブルクリックで実行するよう伝えて止める（ほかに何もしない。終了の番号は 1 のまま）。
    64ビットの PowerShell では止めない"""
    text = script(ZIP_FILES / "scripts" / name)
    common = script(COMMON)
    line = next(s for s in common.splitlines() if s.startswith("function Test-Wow64 "))
    assert line == (
        "function Test-Wow64 { return [Environment]::Is64BitOperatingSystem -and -not "
        "[Environment]::Is64BitProcess }"
    )
    functions = "\n".join(
        [msg_function(), body(common, "Test-Choice"), body(text, "Invoke-Main")]
    )
    ps = WOW64_HARNESS.replace("<FUNCTIONS>", functions).replace("<LANG>", lang)
    got = run_json(ps, tmp_path / "pwsh")
    expected = {
        (
            "install.ps1",
            "ja",
        ): "64ビットの Windows で、32ビットの PowerShell から実行されたため、インストールを中止しました。"
        "展開したフォルダの install.bat を、ダブルクリックで実行してください。",
        (
            "install.ps1",
            "en",
        ): "Setup stopped because it was run from 32-bit PowerShell on 64-bit Windows. "
        "Run install.bat in the extracted folder by double-clicking it.",
        (
            "uninstall.ps1",
            "ja",
        ): "64ビットの Windows で、32ビットの PowerShell から実行されたため、アンインストールを中止しました。"
        "インストールしたフォルダの uninstall.bat を、ダブルクリックで実行してください。",
        (
            "uninstall.ps1",
            "en",
        ): "Uninstallation stopped because it was run from 32-bit PowerShell on 64-bit Windows. "
        "Run uninstall.bat in the installation folder by double-clicking it.",
    }[name, lang]
    assert got == {"messages": [expected], "reached": False}
    # この環境の pwsh（64ビット）では、止めない
    real = run_json(
        line + "\nTest-Wow64 | ConvertTo-Json -Compress", tmp_path / "pwsh2"
    )
    assert real is False


def test_shared_functions_are_only_in_common():
    """両方のスクリプトが使う関数と、導入先・アプリの一覧の鍵の値は、common.ps1 の1か所だけに書く。install.ps1・uninstall.ps1 は、
    $ErrorActionPreference を決めた直後（ほかの処理より前。間はコメントだけ）に、同じフォルダの common.ps1 をドットソースで
    読み込む（読み込めないときの文を出すために、try で囲む）。
    uninstall.ps1 は、自分のフォルダ（導入先の scripts\\）を消す前に読み込むので、管理者権限で起動し直した段階も読み込める"""
    common = script(COMMON)
    for name in SHARED:
        assert (
            common.count(f"function {name}(") + common.count(f"function {name} {{") == 1
        ), name
    for path in (INSTALL, UNINSTALL):
        text = script(path)
        for name in SHARED:
            assert not re.search(rf"^function {name}[ (]", text, re.MULTILINE), (
                path,
                name,
            )
        assert re.search(
            r'^\$ErrorActionPreference = "Stop"\n(#[^\n]*\n)*'
            r'try \{ \. "\$PSScriptRoot\\common\.ps1" \} catch \{\n',
            text,
            re.MULTILINE,
        ), path
        assert "$Lang = Get-Language $Language\n" in text
    for line in (
        '$AppDirName = "',
        "$UninstallKey = ",
        "$PerUserDir = ",
        "$AllUsersDir = ",
        "$AppNames = ",
    ):
        assert [s for s in common.splitlines() if s.startswith(line)], line
        for path in (INSTALL, UNINSTALL):
            assert not [s for s in script(path).splitlines() if s.startswith(line)]
    uninstall = script(UNINSTALL)
    assert uninstall.index('. "$PSScriptRoot\\common.ps1"') < uninstall.index(
        "\n    Invoke-Main\n"
    )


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
    order = ["[y/N]", "$RemoveData = Read-Yes", "Start-Elevated $PSCommandPath",
             "Remove-Program $PerUserDir", "if ($RemoveData)"]  # fmt: skip
    assert [main.index(s) for s in order] == sorted(main.index(s) for s in order)
    assert '$Data = Join-Path $env:LOCALAPPDATA "SumikeshiStudio"' in main
    assert '$Settings = Join-Path $env:APPDATA "SumikeshiStudio"' in main
    remove = body(text, "Remove-Program")
    # mutex を取ってから、.new を消し終えるまで持つ（同時に動くインストールの .new と導入先を消さないように）
    steps = ["Enter-InstallLock $Dir", "try {", "Get-ToolUsers", "Rename-Item -LiteralPath $Dir", "Remove-Item -LiteralPath $Link",
             'Remove-Item -Path "${Hive}:\\$UninstallKey"', "foreach ($Left in @($Old, \"$Dir.new\"))",
             "} finally { Exit-InstallLock $Lock }"]  # fmt: skip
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


LANGUAGE_HARNESS = r"""
<GET_LANGUAGE>
function Get-SavedLanguage { return $script:Saved }
function Get-UICulture { return [pscustomobject]@{ TwoLetterISOLanguageName = $script:Ui } }
$r = [ordered]@{}
foreach ($case in @(
    @("arg", "en", "ja", "ja", "ja"),
    @("arg_upper", "EN", "ja", "ja", "ja"),
    @("env", "", "en", "ja", "ja"),
    @("bad_arg_env", "fr", "en", "ja", "ja"),
    @("saved", "", "fr", "en", "ja"),
    @("ui_ja", "", "", $null, "ja"),
    @("ui_other", "", "", $null, "de")
)) {
    $env:SUMIKESHI_STUDIO_LANGUAGE = $case[2]
    $script:Saved = $case[3]
    $script:Ui = $case[4]
    $r[$case[0]] = Get-Language $case[1]
}
$r | ConvertTo-Json -Compress
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_language_is_chosen_in_the_order_of_the_tool(tmp_path):
    """出す文の言語は、アプリと同じ順に決める：引数（管理者権限の段階が受け取る言語）、環境変数 SUMIKESHI_STUDIO_LANGUAGE、
    アプリの設定のファイルの言語、Windows の表示の言語（日本語でなければ英語）。ja・en でない値は飛ばす"""
    ps = LANGUAGE_HARNESS.replace(
        "<GET_LANGUAGE>", body(script(COMMON), "Get-Language")
    )
    assert run_json(ps, tmp_path / "pwsh") == {
        "arg": "en",
        "arg_upper": "EN",
        "env": "en",
        "bad_arg_env": "en",
        "saved": "en",
        "ui_ja": "ja",
        "ui_other": "en",
    }


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_saved_settings_are_read_from_settings_json_first(tmp_path, monkeypatch):
    """導入とアンインストールは、アプリの設定のファイル（prefs が書く settings.json）の言語と様式のフォルダを読む。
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
        [body(script(COMMON), "Get-SavedLanguage")]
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
        body(text + script(COMMON), name)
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
$script:ExitCode = 2
Install-PerUser $null
[ordered]@{ messages = @($Messages); exit = $script:ExitCode; left = @(@("$PerUserDir.new", "$PerUserDir.old") | Where-Object { Test-Path -LiteralPath $_ }).Count } | ConvertTo-Json -Compress
"""


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_install_stops_while_same_folder_is_being_installed(tmp_path):
    """同じ導入先への導入が動いているあいだに始めた導入は、何も変えずに（前の導入が展開に使う .new と、.old も消さずに）、
    中止したことと、動いている導入が終わってからもう一度実行することを出して止まる。動いていた導入のプロセスが mutex を
    放さずに終わっても（異常終了）、次の導入は止まらない"""
    text = script()
    common = script(COMMON)
    functions = "\n".join(
        [msg_function()]
        + [body(common, name) for name in ("Enter-InstallLock", "Exit-InstallLock")]
        + [body(text, name) for name in ("Remove-Leftovers", "Install-PerUser")]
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
        "同じインストール先へのインストールかアンインストールが実行中のため、中止しました。実行中の処理が終わってから、"
        "もう一度実行してください。"
    )
    assert json.loads(busy.stdout) == {"messages": [stopped], "exit": 2, "left": 2}
    after = subprocess.run(command + ["install"], capture_output=True, text=True, encoding="utf-8", env=env,
                           timeout=180, check=True)  # fmt: skip
    assert json.loads(after.stdout) == {"exit": 2, "left": 0, "messages": ["入れた"]}


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
def test_leftovers_keep_previous_installation_without_installed_folder(tmp_path):
    """導入の始めに残ったフォルダを消すとき、導入先がなく .old があれば（入れ替えと、前の導入を元に戻す処理の両方が失敗した
    後）、.old を消さずに導入先の名前に戻す。導入先があれば、.new と .old を消す"""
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
    $result["$case-ok"] = Remove-Leftovers $Dir
    $result[$case] = @(Get-ChildItem -LiteralPath (Split-Path $Dir) -Recurse -Name | ForEach-Object { $_.Replace("\", "/") } | Sort-Object)
}
$result | ConvertTo-Json -Compress
""".replace("<WORK>", str(tmp_path))
    )
    got = run_json(ps, tmp_path / "pwsh")
    assert got == {
        "restore-ok": True,
        "restore": ["SumikeshiStudio", "SumikeshiStudio/start.bat"],
        "remove-ok": True,
        "remove": ["SumikeshiStudio"],
    }


@pytest.mark.skipif(PWSH is None, reason=PWSH_MISSING)
@pytest.mark.parametrize("lang", ["ja", "en"])
def test_leftovers_that_cannot_be_deleted_stop_setup(tmp_path, lang):
    """残ったフォルダ（.new・.old）を消せなければ（アプリが動いている・そのフォルダをウィンドウで開いているなど）、消せなかった
    フォルダと、閉じるものと次にすることを1文ずつ出して $false を返す。導入の手順は、そこで止める（自分だけ・すべての
    ユーザー向けのどちらも）"""
    base = tmp_path / "work"
    (base / "SumikeshiStudio").mkdir(parents=True)
    (base / "SumikeshiStudio.new").mkdir()
    (base / "SumikeshiStudio.old").mkdir()
    text = script()
    msg = msg_function()
    ps = (
        f'$Lang = "{lang}"\n'
        + msg
        + "\n"
        + body(text, "Remove-Leftovers")
        + r"""
$Messages = New-Object System.Collections.Generic.List[string]
function Write-Host([string]$Text) { $script:Messages.Add($Text) }
function Remove-Item([string]$LiteralPath, [switch]$Recurse, [switch]$Force) {
    if ($LiteralPath.EndsWith(".old")) { throw "used by another process" }
    [IO.Directory]::Delete($LiteralPath, $true)
}
$Dir = Join-Path '<WORK>' "SumikeshiStudio"
$ok = Remove-Leftovers $Dir
[ordered]@{ ok = $ok; messages = @($Messages); left = @(Get-ChildItem -LiteralPath '<WORK>' -Name | Sort-Object) } | ConvertTo-Json -Compress
""".replace("<WORK>", str(base))
    )
    got = run_json(ps, tmp_path / "pwsh")
    old = base / "SumikeshiStudio.old"
    messages = {
        "ja": [
            f"前回のインストールで残ったフォルダ（{old}）を削除できず、インストールを中止しました。",
            "墨消しスタジオを閉じてください。上のフォルダをウィンドウで開いている場合は、そのウィンドウも閉じてください。",
            "その後、もう一度 install.bat を実行してください。",
            "それでもインストールが完了しない場合は、PC を再起動してから実行してください。",
        ],
        "en": [
            f"Setup was stopped because the folder left by the previous installation ({old}) could not be deleted.",
            "Close Sumikeshi Studio. If the folder above is open in a window, close that window as well.",
            "Then run install.bat again.",
            "If setup still does not finish, restart the PC and then run it again.",
        ],
    }[lang]
    assert got == {
        "ok": False,
        "messages": messages,
        "left": ["SumikeshiStudio", "SumikeshiStudio.old"],
    }
    # 導入の手順は、残ったフォルダを消せなければ、ほかに何もせずに止める
    for name in ("Install-PerUser", "Install-AllUsers"):
        assert "if (-not (Remove-Leftovers $Dir)) { return }" in body(text, name)
