# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""利用者ごとの設定（prefs）と、前のバージョンの設定のファイルを読む部品（prefsini）のテスト

前のバージョンの設定のファイルは、Qt の QSettings に書かせた INI を使い、書かせた値を正解として比べる。
"""

import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sumikeshi_studio import prefs, prefsini

# QSettings に書かせる文字列：日本語と UNC のパス、Qt が引用符で囲む値（カンマ・セミコロン・等号・前後の空白）、
# Qt がエスケープする文字（円記号・引用符・制御文字・\0 の後の数字）、@ で始まる値、末尾の円記号のパス
TEXTS = (
    r"C:\tools\forms",
    r"\\事務所サーバー\共有\様式, 2026年",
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
    "@@二つの@",
    'C:\\"引用符"\\a',
    "C:\\forms\\",
    "タブ\tと改行\nと\x01\x7fと\x00123",
    "",
)
# QSettings に書かせる一覧と、prefsini が返す値（要素が1つの一覧は Qt が文字列として書き、空の一覧は @Invalid()）
LISTS = (
    (["2027bun_01", "a,b", "c"], ["2027bun_01", "a,b", "c"]),
    (
        [" 前後の空白 ", "@様式", "x;y", r"\\server\共有"],
        [" 前後の空白 ", "@様式", "x;y", r"\\server\共有"],
    ),
    (["only"], "only"),
    ([], None),
)


def real_geometry() -> bytes:
    """本物のウィンドウの saveGeometry のバイト列"""
    QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = QtWidgets.QWidget()
    w.resize(321, 234)
    return w.saveGeometry().data()


def qsettings(path: Path):
    """path の INI を読み書きする QSettings（テストでだけ Qt を使う）"""
    QtCore = pytest.importorskip("PySide6.QtCore", exc_type=ImportError)
    return QtCore.QSettings(str(path), QtCore.QSettings.Format.IniFormat)


class Window:
    """saveGeometry・restoreGeometry だけを持つ、ウィンドウの代わり"""

    def __init__(self, data: bytes = b""):
        self.data = data
        self.restored = None

    def saveGeometry(self):
        return SimpleNamespace(data=lambda: self.data)

    def restoreGeometry(self, data):
        self.restored = data


def stored_json() -> dict:
    return json.loads(prefs.path().read_text("utf-8"))


def test_settings_file_is_under_appdata(tmp_path, monkeypatch):
    """設定のファイルは、環境変数 APPDATA の下の SumikeshiStudio\\settings.json。APPDATA がなければ ~/.config の下"""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    assert prefs.path() == tmp_path / "roaming" / "SumikeshiStudio" / "settings.json"
    assert prefs.ini_path() == prefs.path().with_name("SumikeshiStudio.ini")
    monkeypatch.delenv("APPDATA")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert (
        prefs.path()
        == tmp_path / "home" / ".config" / "SumikeshiStudio" / "settings.json"
    )


def test_values_are_written_as_typed_json(tmp_path, monkeypatch):
    """項目は、型のある JSON（文字列・配列・真偽）で書き、読み戻せる。日本語はそのまま書く。使わない様式がなくなったら、
    項目を消す"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "様式"
    folder.mkdir()
    assert prefs.value(prefs.FORMS_FOLDER_KEY) is None
    assert not prefs.samples_offered() and prefs.saved_language() is None
    prefs.set_value(prefs.FORMS_FOLDER_KEY, str(folder))
    prefs.set_forms_off(["x-2", "u-1", "x-2"])
    prefs.save_language("en")
    prefs.set_samples_offered()
    prefs.set_value(prefs.OUTPUT_FOLDER_KEY, str(folder))
    assert stored_json() == {
        prefs.FORMS_FOLDER_KEY: str(folder),
        prefs.FORMS_OFF_KEY: ["u-1", "x-2"],
        prefs.LANGUAGE_KEY: "en",
        prefs.SAMPLES_OFFERED_KEY: True,
        prefs.OUTPUT_FOLDER_KEY: str(folder),
    }
    assert "様式" in prefs.path().read_text("utf-8")
    assert prefs.forms_choice().path == folder
    assert prefs.forms_off() == {"u-1", "x-2"}
    assert prefs.saved_language() == "en" and prefs.samples_offered()
    assert prefs.remembered_folder(prefs.OUTPUT_FOLDER_KEY) == str(folder)
    folder.rmdir()
    assert prefs.remembered_folder(prefs.OUTPUT_FOLDER_KEY) == ""
    prefs.set_forms_off([])
    prefs.set_value(prefs.FORMS_FOLDER_KEY, None)
    assert prefs.FORMS_OFF_KEY not in stored_json()
    assert prefs.FORMS_FOLDER_KEY not in stored_json()
    assert list(tmp_path.rglob("*.tmp")) == []


def test_geometry_is_kept_as_base64(tmp_path, monkeypatch):
    """ウィンドウの大きさのバイト列は Base64 の文字列で書き、戻すときはバイト列で渡す。覚えていない・Base64 でない値なら
    何もしない"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    data = bytes(range(256))
    prefs.remember_geometry(Window(data), prefs.EDITOR_GEOMETRY_KEY)
    assert stored_json()[prefs.EDITOR_GEOMETRY_KEY] == base64.b64encode(data).decode()
    w = Window()
    prefs.restore_geometry(w, prefs.EDITOR_GEOMETRY_KEY)
    assert w.restored == data
    for v in (None, "Base64 でない", 12):
        prefs.set_value(prefs.FORMS_WINDOW_GEOMETRY_KEY, v)
        w = Window()
        prefs.restore_geometry(w, prefs.FORMS_WINDOW_GEOMETRY_KEY)
        assert w.restored is None


def test_wrong_types_and_unknown_keys(tmp_path, monkeypatch):
    """型が合わない値は、その項目がないものとして扱う。知らない鍵は、書くときも残す"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prefs.path().parent.mkdir(parents=True)
    wrong = {
        prefs.FORMS_FOLDER_KEY: ["C:\\a"],
        prefs.FORMS_OFF_KEY: "u-1",
        prefs.LANGUAGE_KEY: "fr",
        prefs.SAMPLES_OFFERED_KEY: "true",
        prefs.OPEN_FOLDER_KEY: 1,
        "future/key": {"新しい": [1, 2]},
    }
    prefs.path().write_text(json.dumps(wrong), "utf-8")
    assert prefs.forms_choice().path == prefs.formstore.default_folder()
    assert prefs.forms_off() == frozenset()
    assert prefs.saved_language() is None
    assert not prefs.samples_offered()
    assert prefs.remembered_folder(prefs.OPEN_FOLDER_KEY) == ""
    prefs.save_language("ja")
    assert stored_json() == wrong | {prefs.LANGUAGE_KEY: "ja"}


@pytest.mark.parametrize("text", [b'{"forms/folder": ', b"\xff\xfe", b"[1, 2]"])
def test_broken_file_reads_as_empty_and_is_replaced_on_next_write(
    tmp_path, monkeypatch, text
):
    """設定のファイルが JSON のオブジェクトとして読めなければ、すべての項目がないものとして扱い、前のバージョンの設定の
    ファイルには戻らない。次に書くときに、書いた項目だけのファイルで置き換える"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prefs.path().parent.mkdir(parents=True)
    prefs.path().write_bytes(text)
    prefs.ini_path().write_text("[ui]\nlanguage=en\n", "utf-8")
    assert prefs.saved_language() is None
    prefs.migrate()
    assert prefs.path().read_bytes() == text
    prefs.set_samples_offered()
    assert stored_json() == {prefs.SAMPLES_OFFERED_KEY: True}


def test_failed_write_keeps_the_previous_file(tmp_path, monkeypatch, capsys):
    """書く途中で失敗しても、前のファイルはそのまま残り、一時的なファイルも残らない。失敗は記録に残して続ける"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prefs.save_language("ja")
    before = prefs.path().read_bytes()

    def broken_fsync(fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(prefs.os, "fsync", broken_fsync)
    prefs.save_language("en")
    assert prefs.path().read_bytes() == before
    assert [p.name for p in prefs.path().parent.iterdir()] == ["settings.json"]
    assert "No space left on device" in capsys.readouterr().err


def test_replace_is_retried_while_another_process_has_the_file_open(
    tmp_path, monkeypatch, capsys
):
    """置き換えられないとき（Windows で、ほかのプロセスが設定のファイルを開いているあいだ）は、少し待ってやり直す。
    やり直しても置き換えられなければ、その値を書かずに、記録に残して続ける"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(prefs, "WRITE_WAIT", 0)
    prefs.save_language("ja")
    replace = os.replace
    calls = []

    def busy(times):
        def fake(src, dst):
            calls.append(dst)
            if len(calls) <= times:
                raise PermissionError(13, "Access is denied")
            replace(src, dst)

        return fake

    monkeypatch.setattr(prefs.os, "replace", busy(prefs.WRITE_TRIES - 1))
    prefs.save_language("en")
    assert len(calls) == prefs.WRITE_TRIES and prefs.saved_language() == "en"
    calls.clear()
    monkeypatch.setattr(prefs.os, "replace", busy(prefs.WRITE_TRIES))
    prefs.save_language("ja")
    assert len(calls) == prefs.WRITE_TRIES and prefs.saved_language() == "en"
    assert [p.name for p in prefs.path().parent.iterdir()] == ["settings.json"]
    assert "Access is denied" in capsys.readouterr().err


def test_unopenable_file_is_not_overwritten(tmp_path, monkeypatch, capsys):
    """設定のファイルを開けないときは、読む値はないものとし、書かない（ほかの項目を消さないため）"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(prefs, "WRITE_WAIT", 0)
    prefs.save_language("ja")
    before = prefs.path().read_bytes()
    read_bytes = Path.read_bytes

    def locked(self):
        if self == prefs.path():
            raise PermissionError(13, "Access is denied")
        return read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    assert prefs.saved_language() is None
    prefs.set_samples_offered()
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert prefs.path().read_bytes() == before
    assert "Access is denied" in capsys.readouterr().err


def test_ini_written_by_qsettings_is_read_as_written(tmp_path):
    """QSettings に書かせた INI を、書かせた値のとおりに読む（文字列、一覧、真偽、0〜255 のすべてのバイト、本物の
    saveGeometry のバイト列、空のバイト列）"""
    ini = tmp_path / "settings.ini"
    s = qsettings(ini)
    expected = {}
    for n, text in enumerate(TEXTS):
        s.setValue(f"texts/t{n:02d}", text)
        expected[f"texts/t{n:02d}"] = text
    for n, (written, read) in enumerate(LISTS):
        s.setValue(f"lists/l{n}", written)
        expected[f"lists/l{n}"] = read
    s.setValue("flags/yes", True)
    s.setValue("flags/no", False)
    expected |= {"flags/yes": "true", "flags/no": "false"}
    QtCore = pytest.importorskip("PySide6.QtCore", exc_type=ImportError)
    for name, data in (
        ("all", bytes(range(256))),
        ("real", real_geometry()),
        ("empty", b""),
    ):
        s.setValue(f"bytes/{name}", QtCore.QByteArray(data))
        expected[f"bytes/{name}"] = data
    s.setValue("top", "節のない鍵")
    expected["top"] = "節のない鍵"
    s.sync()
    del s
    assert prefsini.read(ini) == expected


def test_old_settings_are_used_and_moved_on_screen_start(tmp_path, monkeypatch):
    """設定のファイルがなければ、前のバージョンの INI の8つの項目を読む（読むだけでは書かない）。画面の起動のときに
    （migrate）、項目ごとの型にした値で設定のファイルを書く。INI は変えない。設定のファイルがあれば、移さない"""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    folder = tmp_path / "出力, 2026年"
    folder.mkdir()
    geometry = real_geometry()
    prefs.ini_path().parent.mkdir(parents=True)
    s = qsettings(prefs.ini_path())
    QtCore = pytest.importorskip("PySide6.QtCore", exc_type=ImportError)
    s.setValue(prefs.FORMS_FOLDER_KEY, r"\\事務所サーバー\共有\様式, 2026年")
    s.setValue(prefs.FORMS_OFF_KEY, ["u-1"])
    s.setValue(prefs.OPEN_FOLDER_KEY, str(folder))
    s.setValue(prefs.OUTPUT_FOLDER_KEY, str(folder))
    s.setValue(prefs.LANGUAGE_KEY, "en")
    s.setValue(prefs.SAMPLES_OFFERED_KEY, True)
    s.setValue(prefs.EDITOR_GEOMETRY_KEY, QtCore.QByteArray(geometry))
    s.setValue(prefs.FORMS_WINDOW_GEOMETRY_KEY, QtCore.QByteArray(bytes(range(256))))
    s.setValue("試験/値", "項目でない鍵")
    s.sync()
    del s
    ini = prefs.ini_path().read_bytes()
    assert str(prefs.forms_choice().path) == r"\\事務所サーバー\共有\様式, 2026年"
    assert prefs.forms_off() == {"u-1"}
    assert prefs.remembered_folder(prefs.OPEN_FOLDER_KEY) == str(folder)
    assert prefs.saved_language() == "en" and prefs.samples_offered()
    w = Window()
    prefs.restore_geometry(w, prefs.EDITOR_GEOMETRY_KEY)
    assert w.restored == geometry
    assert not prefs.path().exists()
    prefs.migrate()
    assert stored_json() == {
        prefs.FORMS_FOLDER_KEY: r"\\事務所サーバー\共有\様式, 2026年",
        prefs.FORMS_OFF_KEY: ["u-1"],
        prefs.OPEN_FOLDER_KEY: str(folder),
        prefs.OUTPUT_FOLDER_KEY: str(folder),
        prefs.LANGUAGE_KEY: "en",
        prefs.SAMPLES_OFFERED_KEY: True,
        prefs.EDITOR_GEOMETRY_KEY: base64.b64encode(geometry).decode(),
        prefs.FORMS_WINDOW_GEOMETRY_KEY: base64.b64encode(bytes(range(256))).decode(),
    }
    assert prefs.ini_path().read_bytes() == ini
    prefs.save_language("ja")
    prefs.ini_path().write_text("[ui]\nlanguage=en\n", "utf-8")
    prefs.migrate()
    assert prefs.saved_language() == "ja"


def test_settings_with_bom_are_read(tmp_path, monkeypatch):
    """設定のファイル（settings.json）と前のバージョンの INI の先頭に BOM があっても（ほかのソフトで書き換えたとき）、
    すべての項目を読む"""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    prefs.ini_path().parent.mkdir(parents=True)
    prefs.ini_path().write_bytes(
        "[ui]\nlanguage=en\n[forms]\nfolder=C:\\\\様式\n".encode("utf-8-sig")
    )
    assert prefs.saved_language() == "en"
    assert str(prefs.forms_choice().path) == "C:\\様式"
    values = {prefs.LANGUAGE_KEY: "en", prefs.FORMS_OFF_KEY: ["u-1"]}
    prefs.path().write_bytes(json.dumps(values, ensure_ascii=False).encode("utf-8-sig"))
    assert prefs.stored() == values
    assert prefs.saved_language() == "en" and prefs.forms_off() == {"u-1"}


def test_migrate_without_old_settings_writes_nothing(tmp_path, monkeypatch):
    """前のバージョンの INI がなければ、画面の起動のときも設定のファイルを書かない"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prefs.migrate()
    assert list(tmp_path.iterdir()) == []


def test_old_values_of_other_types_are_not_moved(tmp_path, monkeypatch):
    """前のバージョンの INI の値が、項目の型に合わなければ（様式のフォルダが一覧、真偽が true・false でないなど）、その
    項目だけ移さない"""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prefs.ini_path().parent.mkdir(parents=True)
    prefs.ini_path().write_text(
        "[forms]\nfolder=C:\\\\a, C:\\\\b\noff_here=@Invalid()\n"
        "[setup]\nsamples_offered=1\n[ui]\nlanguage=ja\n"
        "[windows]\nform_editor=AdnQyw\nforms_window=@ByteArray(\\x1\\xd9)\n",
        "utf-8",
    )
    prefs.migrate()
    assert stored_json() == {
        prefs.LANGUAGE_KEY: "ja",
        prefs.FORMS_WINDOW_GEOMETRY_KEY: base64.b64encode(b"\x01\xd9").decode(),
    }


@pytest.mark.parametrize(
    "raw",
    [
        '"閉じていない',
        "C:\\a\\",
        "C:\\a;コメント",
        '"C:\\a";コメント',
        "C:\\q",
        "\\x110000",
        "@Variant(\\0\\0\\0\\x7f)",
        "@Rect(1 2 3 4)",
        "a, @Variant(x)",
        "@ByteArray(あ)",
    ],
)
def test_values_qt_does_not_write_are_unreadable(tmp_path, raw):
    """Qt が書かない形の値は、その項目だけ読まない（ほかの項目は読む）"""
    ini = tmp_path / "settings.ini"
    ini.write_text(f"[forms]\nfolder={raw}\n[ui]\nlanguage=ja\n", "utf-8")
    assert prefsini.read(ini) == {"ui/language": "ja"}


def test_ini_lines(tmp_path):
    """同じ鍵が2回あれば後の値を読む。コメントの行と「=」のない行は飛ばし、[General] の鍵は節なしで読む。改行は CRLF でも
    読む。UTF-8 として読めないファイルは空。ファイルがなければ空"""
    ini = tmp_path / "settings.ini"
    ini.write_bytes(
        "; コメント\r\n[forms]\r\nfolder=C:\\\\前\r\nfolder=C:\\\\後\r\n=\r\n見出しでない行\r\n"
        "[General]\r\ntop=節なし\r\n".encode()
    )
    assert prefsini.read(ini) == {"forms/folder": "C:\\後", "top": "節なし"}
    ini.write_bytes(b"[forms]\nfolder=\xff\n")
    assert prefsini.read(ini) == {}
    assert prefsini.read(tmp_path / "ない.ini") == {}
