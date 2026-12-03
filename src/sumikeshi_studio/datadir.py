# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""アプリのデータのフォルダ（作業ログ・異常終了の記録・様式のフォルダの既定の場所）、パスの比べ方、導入の種類

Windows では %LOCALAPPDATA%\\SumikeshiStudio。LOCALAPPDATA がなければ ~/.local/share/SumikeshiStudio。
導入の種類は、パッケージのアプリ（MSIX）として動いていればパッケージのアプリ。そうでなければ、アプリを起動した Python の
場所で決める：%ProgramFiles%\\SumikeshiStudio の下ならすべてのユーザー向け、%LOCALAPPDATA%\\Programs\\SumikeshiStudio の下なら
自分だけ（packaging/zip/scripts/install.ps1 が入れる場所）、どちらでもなければ展開した場所か開発の環境。
パッケージのアプリでは、データのフォルダと設定のフォルダの名前を SumikeshiStudioPackage にし、様式のフォルダの既定の場所を
ドキュメントの下の SumikeshiStudio\\forms にする。標準ライブラリだけを使う。
"""

import functools
import ntpath
import os
import sys
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path

DATA_DIR_NAME = "SumikeshiStudio"
# パッケージのアプリの、データのフォルダ（%LOCALAPPDATA% の下）と設定のフォルダ（%APPDATA% の下）の名前。ZIP の版と違う
# 名前にして、2つの版の設定と作業ログを分ける。パッケージのアプリが AppData の下に新しく作るファイルは、パッケージごとの
# 場所（PACKAGE_CACHE の下の Local・Roaming）に書かれるが、ZIP の版が前に作ったファイルは、本来の場所のまま読み書き
# されるため（同じ名前だと、ZIP の版を先に使った PC でだけ共有になる）
PACKAGED_DIR_NAME = "SumikeshiStudioPackage"
# パッケージのアプリの様式のフォルダの既定の場所を置く、ドキュメントの下のフォルダの名前（AppData の下に置くと、
# アンインストールで確認なしに消え、エクスプローラーからも見えにくいため）
DOCUMENTS_DIR_NAME = "SumikeshiStudio"
# 導入先のフォルダの名前（packaging/zip/scripts/install.ps1 と同じ）
INSTALL_DIR_NAME = "SumikeshiStudio"
ALL_USERS, PER_USER, PACKAGED = "all_users", "per_user", "packaged"  # 導入の種類
# パッケージごとの場所（%LOCALAPPDATA% からの位置。{family} はパッケージファミリー名）
PACKAGE_CACHE = ("Packages", "{family}", "LocalCache")
ERROR_INSUFFICIENT_BUFFER = 122
FOLDERID_DOCUMENTS = uuid.UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7")
# アプリの一覧の鍵（HKCU・HKLM の下。packaging/zip/scripts/install.ps1 が書く）
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SumikeshiStudio"


def _root() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) if base else Path.home() / ".local" / "share"


def dir_name() -> str:
    """データのフォルダと設定のフォルダの名前（導入の種類で決める）"""
    return PACKAGED_DIR_NAME if install_kind() == PACKAGED else DATA_DIR_NAME


def data_dir() -> Path:
    """データのフォルダ"""
    return _root() / dir_name()


def forms_parent() -> Path:
    """様式のフォルダの既定の場所を置くフォルダ：データのフォルダ。パッケージのアプリでは、ドキュメントの下の
    DOCUMENTS_DIR_NAME"""
    if install_kind() == PACKAGED:
        return documents_dir() / DOCUMENTS_DIR_NAME
    return data_dir()


def documents_dir() -> Path:
    """アプリの利用者のドキュメントのフォルダ（Windows の既知のフォルダ。OneDrive などに移していれば、移した先）。
    Windows でないときと、読めないときは、ホームの下の Documents"""
    fallback = Path.home() / "Documents"
    if sys.platform != "win32":
        return fallback
    import ctypes

    guid = (ctypes.c_ubyte * 16).from_buffer_copy(FOLDERID_DOCUMENTS.bytes_le)
    found = ctypes.c_wchar_p()
    try:
        code = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(found)
        )
    except OSError, AttributeError:
        return fallback
    try:
        return Path(found.value) if code == 0 and found.value else fallback
    finally:
        ctypes.windll.ole32.CoTaskMemFree(found)


@functools.cache
def package_family() -> str | None:
    """このプロセスのパッケージファミリー名（このアプリのパッケージのアプリとして動いているとき）。そうでなければ（Windows
    でないときも）None。パッケージのアプリから起動した解析のプロセスも、同じパッケージで動く。

    このプロセスの Python が、このプロセスのパッケージの場所の下にないときは None にする。ほかのアプリのパッケージから
    ZIP の版の Python が起動されると、そのアプリのパッケージの ID を受け継ぐことがあるため（設定・作業ログ・様式の既定の
    場所を、パッケージの版のものにしない）。パッケージの場所を読めないときは、ファミリー名だけで決める（このアプリの
    パッケージの版を、ZIP の版と誤らないため）"""
    if sys.platform != "win32":
        return None
    import ctypes

    try:
        kernel32 = ctypes.WinDLL("kernel32")
    except OSError, AttributeError:
        return None
    family = read_package_family(kernel32)
    root = read_current_package(kernel32, "GetCurrentPackagePath")
    if family and root and not is_under(plain_path(sys.executable), plain_path(root)):
        return None
    return family


def read_package_family(kernel32) -> str | None:
    """kernel32 の GetCurrentPackageFamilyName で読む。パッケージがなければ、1回目の呼び出しが
    APPMODEL_ERROR_NO_PACKAGE を返す"""
    return read_current_package(kernel32, "GetCurrentPackageFamilyName")


def read_current_package(kernel32, function: str) -> str | None:
    """kernel32 の、このプロセスのパッケージの値を読む関数（GetCurrentPackageFamilyName・GetCurrentPackagePath。どちらも、
    長さを受け取る引数と、文字を書く場所を取る）で読む。パッケージがないとき、関数がないとき（Windows 8 より前）は None"""
    import ctypes

    length = ctypes.c_uint32(0)
    try:
        read = getattr(kernel32, function)
    except AttributeError:
        return None
    if read(ctypes.byref(length), None) != ERROR_INSUFFICIENT_BUFFER:
        return None
    value = ctypes.create_unicode_buffer(length.value)
    if read(ctypes.byref(length), value) != 0:
        return None
    return value.value or None


def plain_path(path: str) -> str:
    """Windows の長いパスの印（\\\\?\\・\\\\?\\UNC\\）を除いたパス（同じ場所かを、印の有無によらず比べるため）"""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def shown(path: Path, env: Mapping[str, str] = os.environ) -> Path:
    """画面とコマンドラインに示し、エクスプローラーで開くパス。パッケージのアプリでは、AppData の下のデータのフォルダと
    設定のフォルダ（PACKAGED_DIR_NAME。いつもパッケージのアプリが新しく作る）の中は、パッケージごとの場所の
    Local・Roaming の下に書かれるので、その場所にする（エクスプローラーはパッケージの外で動くので、本来の場所を開いても
    中身が見えない）。ほかのパスは、そのまま"""
    family = package_family()
    local = env.get("LOCALAPPDATA")
    if not family or not local:
        return path
    cache = Path(local).joinpath(*(p.format(family=family) for p in PACKAGE_CACHE))
    for variable, below in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
        if not (base := env.get(variable)):
            continue
        try:
            rest = Path(path).relative_to(Path(base))
        except ValueError:
            continue
        if rest.parts[:1] == (PACKAGED_DIR_NAME,):
            return cache / below / rest
    return path


def same_path(a: str, b: str) -> bool:
    """2つのパスが同じ場所を指す（Windows の書き方の違い：大文字と小文字、末尾の区切り、/ と \\ を問わない）"""
    if not a or not b:
        return False
    return ntpath.normcase(ntpath.normpath(a)) == ntpath.normcase(ntpath.normpath(b))


def install_dirs(env: Mapping[str, str] = os.environ) -> dict[str, str | None]:
    """導入の種類ごとの導入先（環境変数がなければ None）"""
    program_files, local = env.get("ProgramFiles"), env.get("LOCALAPPDATA")
    return {
        ALL_USERS: os.path.join(program_files, INSTALL_DIR_NAME)
        if program_files
        else None,
        PER_USER: os.path.join(local, "Programs", INSTALL_DIR_NAME) if local else None,
    }


def is_under(path: str, folder: str) -> bool:
    """path が folder の下にある（Windows の書き方の違いを問わない。folder 自身は含めない）"""
    if not path or not folder:
        return False
    a = ntpath.normcase(ntpath.normpath(path))
    b = ntpath.normcase(ntpath.normpath(folder)).rstrip("\\")
    return a.startswith(b + "\\")


def install_kind(
    executable: str = sys.executable, env: Mapping[str, str] = os.environ
) -> str | None:
    """導入の種類：パッケージのアプリとして動いていれば PACKAGED。そうでなければ、アプリを起動した Python がある
    導入先の種類（ALL_USERS・PER_USER）。どちらでもなければ None"""
    if package_family():
        return PACKAGED
    for kind, folder in install_dirs(env).items():
        if folder and is_under(executable, folder):
            return kind
    return None


def _per_user_registry() -> str | None:
    """この利用者のアプリの一覧の鍵（HKCU）の InstallLocation。鍵がなければ None（Windows のときだけ読む）"""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "InstallLocation")
    except OSError:
        return None
    return str(value)


def per_user_install(
    env: Mapping[str, str] = os.environ,
    registry: Callable[[], str | None] = _per_user_registry,
) -> str | None:
    """この利用者の自分だけの導入の場所：アプリの一覧の鍵（HKCU）の InstallLocation か、自分だけの導入先の
    フォルダがあればそのパス。どちらもなければ None"""
    if location := registry():
        return location
    folder = install_dirs(env)[PER_USER]
    return folder if folder and Path(folder).is_dir() else None
