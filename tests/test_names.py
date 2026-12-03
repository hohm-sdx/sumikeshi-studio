# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""アプリの名前と、配布用パッケージのバージョンのファイルのテスト"""

import sys
from pathlib import Path

from sumikeshi_studio import __version__, texts, version

ROOT = Path(__file__).resolve().parents[1]


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig")


def test_version_text_reads_version_file(tmp_path, monkeypatch):
    """配布用パッケージでは、python フォルダの隣の version.txt から作った日を読む。前の形の、時刻も書いた
    version.txt も読める"""
    python = tmp_path / "python"
    python.mkdir()
    monkeypatch.setattr(sys, "base_prefix", str(python))
    assert version.version_text() == f"{__version__} (no version.txt)"
    (tmp_path / "version.txt").write_text(
        f"Sumikeshi Studio {__version__}\r\nBuilt: 2026-11-24\r\n", "utf-8-sig"
    )
    assert version.version_text() == f"{__version__} (built 2026-11-24)"
    (tmp_path / "version.txt").write_text(
        f"Sumikeshi Studio {__version__}\r\nBuilt: 2026-11-08 08:10\r\n", "utf-8-sig"
    )
    assert version.version_text() == f"{__version__} (built 2026-11-08 08:10)"
    (tmp_path / "version.txt").write_text(
        f"Sumikeshi Studio {__version__}\r\n", "utf-8-sig"
    )
    assert version.version_text() == f"{__version__} (no build time in version.txt)"


def test_install_stamp_uses_creation_time_of_version_file(tmp_path, monkeypatch):
    """今のインストールを見分ける文は、version_text と、version.txt を作った時刻（st_birthtime_ns）。version.txt を
    作り直すと変わる。version.txt がないときと、作った時刻を読めないとき（作った時刻を返さないファイルシステム）は、
    version_text だけ"""
    from types import SimpleNamespace

    python = tmp_path / "python"
    python.mkdir()
    monkeypatch.setattr(sys, "base_prefix", str(python))
    assert version.install_stamp() == version.version_text()
    file = tmp_path / "version.txt"
    file.write_text(
        f"Sumikeshi Studio {__version__}\r\nBuilt: 2026-12-01\r\n", "utf-8-sig"
    )
    born = {"value": 1700000000123456789}
    real_stat = Path.stat

    def stat(self, **kwargs):
        if self == file:
            if born["value"] is None:
                return SimpleNamespace()
            return SimpleNamespace(st_birthtime_ns=born["value"])
        return real_stat(self, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    first = version.install_stamp()
    assert (
        first
        == f"{__version__} (built 2026-12-01); version.txt created 1700000000123456789"
    )
    born["value"] += 1
    assert version.install_stamp() != first
    born["value"] = None
    assert version.install_stamp() == f"{__version__} (built 2026-12-01)"


def test_setup_removes_other_language_shortcut():
    """導入では、もう一方の言語の名前のショートカットがあれば消してから、今の名前で作る。ショートカットは、導入先の
    pythonw.exe を -I を付けて起動する（ショートカットを作る Windows の部品はこの環境で動かせないので、書いてあることだけを
    確かめる。動きは Windows で確かめる）"""
    text = read(ROOT / "packaging" / "zip" / "scripts" / "install.ps1")
    # 名前は Windows の表示の言語で決め（アプリの名前の日本語か英語）、もう一方の言語の名前を消す
    japanese, english = texts.Common.APP_NAME.ja, texts.Common.APP_NAME.en
    assert f'$AppName = WinMsg "{japanese}" "{english}"' in text
    common = read(ROOT / "packaging" / "zip" / "scripts" / "common.ps1")
    assert f'$AppNames = @("{japanese}", "{english}")' in common
    assert "foreach ($Name in $AppNames | Where-Object { $_ -ne $AppName }) {" in text
    assert '$Other = Join-Path $Folder "$Name.lnk"' in text
    assert (
        "if (Test-Path -LiteralPath $Other) { Remove-Item -LiteralPath $Other }" in text
    )
    assert '$Link = $Shell.CreateShortcut((Join-Path $Folder "$AppName.lnk"))' in text
    assert '$Link.TargetPath = Join-Path $Dir "python\\pythonw.exe"' in text
    assert text.count("$Link.Arguments = ") == 1
    assert '$Link.Arguments = "-I -m sumikeshi_studio"' in text


def test_command_line_bat_runs_cli_in_console():
    """コマンドラインからの出力の .bat は、コンソールのある python.exe で cli を呼び（start を使わずに終わるまで待つ）、
    引数を渡し、終了の番号を返す。ファイルなどに書き出したときも UTF-8 にする（-X utf8）。-I で起動する。
    改行は CRLF（Windows のコマンドプロンプトで読むため）"""
    data = (ROOT / "packaging" / "zip" / "sumikeshi-cli.bat").read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n") > 0
    lines = data.decode("ascii").splitlines()
    run = '"%~dp0python\\python.exe" -I -X utf8 -m sumikeshi_studio.cli %*'
    assert lines[0] == "@echo off" and run in lines
    assert lines[-1] == "exit /b %ERRORLEVEL%" and "start " not in data.decode()


def test_bat_files_start_python_isolated():
    """packaging/zip/ の下の .bat で、python.exe・pythonw.exe を呼ぶ行は、どれも -I を付ける（実行したフォルダに
    ある同じ名前のモジュールや、PC の PYTHONPATH などの環境変数を読み込まない）"""
    calls = []
    for path in sorted((ROOT / "packaging" / "zip").glob("**/*.bat")):
        # .bat は ASCII と、PowerShell が見つからないときの日本語の文の1行（CP932）
        for line in path.read_text("cp932").splitlines():
            for exe in ("python.exe", "pythonw.exe"):
                at = line.lower().find(exe)
                if at >= 0:
                    after = line[at + len(exe) :].lstrip('"').split()
                    calls.append((path.relative_to(ROOT).as_posix(), after[:1]))
    assert {p for p, _ in calls} >= {
        "packaging/zip/sumikeshi-cli.bat",
        "packaging/zip/start.bat",
    }
    assert [c for c in calls if c[1] != ["-I"]] == []
