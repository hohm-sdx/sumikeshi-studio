# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""利用者ごとの設定（Windows では %APPDATA%\\SumikeshiStudio\\settings.json）の項目と読み書き

起動の画面・墨消しの画面・様式の画面が読み書きし、コマンドラインと導入（forminstall）は読むだけ。
JSON のファイルがなければ、前のバージョンの設定のファイル（同じフォルダの SumikeshiStudio.ini）の値を読む。画面の起動の
ときに、その値で JSON のファイルを書く（migrate）。INI のファイルは変えない。
書くのは画面のプロセスの画面のスレッドだけで、画面は一度に1つだけ起動するので、ほかのプロセスと書き合わない。
"""

import base64
import contextlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from . import crashlog, datadir, formstore, i18n, nativecheck, prefsini, version

FORMS_FOLDER_KEY = "forms/folder"  # 起動の画面で指定した様式のフォルダ
# この端末で使わない様式の識別子の一覧。使う様式ではなく使わない様式の一覧にするのは、
# ほかの人が後から足した様式を、この端末でも初めから使うようにするため
FORMS_OFF_KEY = "forms/off_here"
# 覚えておくフォルダ。次に起動したときにも使う
OPEN_FOLDER_KEY = "folders/open"  # 最後に開いたときに見ていた場所
OUTPUT_FOLDER_KEY = "folders/output"  # 最後に出力したフォルダ
# 起動の画面で選んだ画面の言語（ja・en）。選んでいなければ書かず、Windows の表示の言語に合わせる
LANGUAGE_KEY = "ui/language"
# 導入したアプリで、最初の起動でサンプルの様式を入れるかを尋ねた（尋ねなかったが様式があったときも書く）
SAMPLES_OFFERED_KEY = "setup/samples_offered"
# 起動のときの部品の確認を、この利用者が通ったインストール（version.install_stamp）。今のインストールと違えば、
# 部品の確認の上限を長くする（新しく置いた部品は、スマート アプリ コントロールの判定に時間がかかるため）
PARTS_CHECKED_KEY = "setup/parts_checked"
# ウィンドウの大きさと最大化の状態（Qt の saveGeometry のバイト列を Base64 にした文字列）
EDITOR_GEOMETRY_KEY = "windows/form_editor"  # 範囲を描く画面
FORMS_WINDOW_GEOMETRY_KEY = "windows/forms_window"  # 様式の画面

# 項目の値の型（JSON の中の型）。前のバージョンの INI から移すときに、この型に合わせる
TEXT, TEXTS, FLAG, BYTES = "text", "texts", "flag", "bytes"
KINDS = {
    FORMS_FOLDER_KEY: TEXT,
    FORMS_OFF_KEY: TEXTS,
    OPEN_FOLDER_KEY: TEXT,
    OUTPUT_FOLDER_KEY: TEXT,
    LANGUAGE_KEY: TEXT,
    SAMPLES_OFFERED_KEY: FLAG,
    EDITOR_GEOMETRY_KEY: BYTES,
    FORMS_WINDOW_GEOMETRY_KEY: BYTES,
}

# Qt のアプリケーションの名前。ZIP の版の設定のフォルダの名前と同じ（設定のフォルダの名前は、導入の種類で決める。
# datadir.dir_name）
SETTINGS_NAME = datadir.DATA_DIR_NAME
FILE_NAME = "settings.json"
# 前のバージョンの設定のファイル（Qt の QSettings が書いた）
INI_NAME = "SumikeshiStudio.ini"
# 書けないときにやり直す回数と間隔（Windows では、ほかのプロセスが設定のファイルを開いているあいだは、置き換えられない。
# Python と PowerShell は、削除の共有を付けずにファイルを開くため）
WRITE_TRIES = 10
WRITE_WAIT = 0.05


def path() -> Path:
    """設定のファイル。Windows では %APPDATA%\\SumikeshiStudio\\settings.json（導入とアンインストールのスクリプトと同じ
    決め方。パッケージのアプリでは、フォルダの名前が datadir.PACKAGED_DIR_NAME）。APPDATA がなければ
    ~/.config/SumikeshiStudio/settings.json"""
    base = os.environ.get("APPDATA")
    return (
        (Path(base) if base else Path.home() / ".config")
        / datadir.dir_name()
        / FILE_NAME
    )


def ini_path() -> Path:
    """前のバージョンの設定のファイル（設定のファイルと同じフォルダ）"""
    return path().with_name(INI_NAME)


def from_ini(values: dict) -> dict:
    """前のバージョンの INI から読んだ値を、項目ごとの型にする。型が合わない値と、項目でない鍵は除く"""
    out = {}
    for key, v in values.items():
        kind = KINDS.get(key)
        if kind == TEXT and isinstance(v, str):
            out[key] = v
        elif kind == TEXTS and isinstance(v, (str, list)):
            out[key] = (
                [v] if isinstance(v, str) else v
            )  # 要素が1つの一覧は、Qt が文字列として書く
        elif kind == FLAG and v in ("true", "false"):
            out[key] = v == "true"
        elif kind == BYTES and isinstance(v, bytes):
            out[key] = base64.b64encode(v).decode("ascii")
    return out


def stored() -> dict:
    """設定の値。設定のファイルがなければ、前のバージョンの INI の値。設定のファイルが JSON として読めなければ（利用者が
    手で壊したときだけ起きる）、空。先頭の BOM は除いて読む（ほかのソフトで書き換えると付くことがあり、json は BOM のある
    文を読めないため）。ファイルを開けなければ OSError"""
    try:
        data = retry(path().read_bytes)
    except FileNotFoundError:
        return from_ini(retry(lambda: prefsini.read(ini_path())))
    try:
        values = json.loads(data.decode("utf-8-sig"))
    except ValueError:
        return {}
    return values if isinstance(values, dict) else {}


def retry(action):
    """action を動かす。PermissionError なら、少し待ってやり直す"""
    for _ in range(WRITE_TRIES - 1):
        try:
            return action()
        except PermissionError:
            time.sleep(WRITE_WAIT)
    return action()


def write(values: dict) -> None:
    """設定のファイルを、同じフォルダの一時的なファイルに書いてから置き換える（途中で止まっても、書きかけのファイルを
    残さない）"""
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(
        dir=target.parent, prefix=FILE_NAME + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(values, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        retry(lambda: os.replace(temp, target))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def value(key: str):
    """項目の値（なければ None。設定のファイルを開けなければ None）"""
    try:
        return stored().get(key)
    except OSError:
        return None


def set_value(key: str, new) -> None:
    """項目の値を書く（None なら項目を消す）。ほかの項目と知らない鍵は残す。書けなければ、異常終了の記録に残して続ける
    （設定のファイルを開けないときも書かない。ほかの項目を消さないため）"""
    try:
        values = stored()
        if new is None:
            values.pop(key, None)
        else:
            values[key] = new
        write(values)
    except OSError as e:
        crashlog.report_unexpected(e)


def migrate() -> None:
    """設定のファイルがなく、前のバージョンの INI があれば、INI の値で設定のファイルを書く（画面の起動のときに呼ぶ）"""
    if path().exists() or not ini_path().exists():
        return
    try:
        write(from_ini(prefsini.read(ini_path())))
    except OSError as e:
        crashlog.report_unexpected(e)


def forms_choice() -> formstore.FolderChoice:
    """様式のフォルダ：起動の画面で指定したフォルダ、なければ既定の場所"""
    folder = value(FORMS_FOLDER_KEY)
    return formstore.choose_folder(folder if isinstance(folder, str) else "")


def forms_off() -> frozenset[str]:
    """この端末で使わない様式の識別子（利用者ごとの設定。なくなった様式の識別子も含みうるが、使われない）"""
    ids = value(FORMS_OFF_KEY)
    if not isinstance(ids, list):
        return frozenset()
    return frozenset(i for i in ids if isinstance(i, str) and i)


def set_forms_off(ids) -> None:
    """この端末で使わない様式の識別子を覚える"""
    set_value(FORMS_OFF_KEY, sorted(set(ids)) or None)


def saved_language() -> str | None:
    """起動の画面で選んだ画面の言語（i18n.JA・i18n.EN）。選んでいない・知らない値なら None"""
    lang = value(LANGUAGE_KEY)
    return lang if lang in i18n.LANGUAGES else None


def save_language(lang: str) -> None:
    """起動の画面で選んだ画面の言語を覚える（次に起動したときも使う）"""
    set_value(LANGUAGE_KEY, lang)


def samples_offered() -> bool:
    """導入したアプリで、最初の起動のサンプルの様式の問いを済ませたか"""
    return value(SAMPLES_OFFERED_KEY) is True


def set_samples_offered() -> None:
    """最初の起動のサンプルの様式の問いを済ませたことを覚える（次の起動からは尋ねない）"""
    set_value(SAMPLES_OFFERED_KEY, True)


def parts_checked() -> str | None:
    """起動のときの部品の確認を、この利用者が通ったインストール（version.install_stamp。通っていなければ None）"""
    stamp = value(PARTS_CHECKED_KEY)
    return stamp if isinstance(stamp, str) else None


def set_parts_checked(stamp: str) -> None:
    """起動のときの部品の確認を、インストール stamp で通ったことを覚える"""
    set_value(PARTS_CHECKED_KEY, stamp)


def part_check_plan() -> tuple[float, Callable[[], None] | None]:
    """起動のときの部品の確認の上限と、通ったときに覚える処理。この利用者が今のインストール（version.install_stamp）の
    部品の確認を通る前は FIRST_START_LIMIT 秒で、通ったらそのインストールを覚える。通った後は STARTUP_LIMIT 秒で、
    覚える処理はない（設定のファイルに書くので、画面では、覚える処理を画面のスレッドで動かす）"""
    stamp = version.install_stamp()
    if parts_checked() == stamp:
        return nativecheck.STARTUP_LIMIT, None
    return nativecheck.FIRST_START_LIMIT, partial(set_parts_checked, stamp)


def remembered_folder(key: str) -> str:
    """覚えているフォルダ。覚えていないか、なくなっていれば空"""
    folder = value(key)
    return (
        folder if isinstance(folder, str) and folder and Path(folder).is_dir() else ""
    )


def restore_geometry(window, key: str) -> None:
    """ウィンドウの大きさと最大化の状態を、利用者ごとの設定から戻す。
    覚えていなければ何もしない。前に使っていた画面がなくなっていれば、Qt が今の画面の中に戻す"""
    text = value(key)
    if not isinstance(text, str):
        return
    try:
        data = base64.b64decode(text, validate=True)
    except ValueError:
        return
    window.restoreGeometry(data)


def remember_geometry(window, key: str) -> None:
    """ウィンドウの大きさと最大化の状態を、利用者ごとの設定に覚える（閉じるときに呼ぶ）"""
    data = window.saveGeometry().data()
    set_value(key, base64.b64encode(data).decode("ascii"))
