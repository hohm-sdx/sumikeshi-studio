# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""データのフォルダとパスの比べ方（datadir.py）のテスト"""

import pytest

from sumikeshi_studio import datadir


def test_data_dir_is_under_local_app_data(tmp_path, monkeypatch):
    """データのフォルダは LOCALAPPDATA の下の SumikeshiStudio"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert datadir.data_dir() == tmp_path / "SumikeshiStudio"


def test_same_path_ignores_windows_spelling():
    """同じ場所かの判別は、大文字と小文字、末尾の区切り、/ と \\ の違いを問わない。空のパスは同じとしない"""
    base = r"C:\Users\利用者\AppData\Local\SumikeshiStudio\forms"
    for other in (
        base,
        base.upper(),
        base + "\\",
        base.replace("\\", "/"),
        base.lower() + "/",
    ):
        assert datadir.same_path(other, base)
    assert not datadir.same_path(r"\\server\共有\forms", base)
    assert not datadir.same_path("", base)
    assert not datadir.same_path(base, "")


WINDOWS_ENV = {
    "ProgramFiles": r"C:\Program Files",
    "LOCALAPPDATA": r"C:\Users\利用者\AppData\Local",
}


def test_install_kind_from_python_location():
    """アプリを起動した Python の場所で、導入の種類を決める（Windows の書き方の違いを問わない）"""
    all_users = r"C:\Program Files\SumikeshiStudio\python\pythonw.exe"
    per_user = (
        r"C:\Users\利用者\AppData\Local\Programs\SumikeshiStudio\python\pythonw.exe"
    )
    assert datadir.install_kind(all_users, WINDOWS_ENV) == datadir.ALL_USERS
    assert datadir.install_kind(all_users.lower(), WINDOWS_ENV) == datadir.ALL_USERS
    assert datadir.install_kind(per_user, WINDOWS_ENV) == datadir.PER_USER
    # 展開した場所・名前が似た別のフォルダ・環境変数がないとき
    for other in (
        r"C:\tools\sumikeshi-studio\python\pythonw.exe",
        r"C:\Program Files\SumikeshiStudio2\python\pythonw.exe",
    ):
        assert datadir.install_kind(other, WINDOWS_ENV) is None
    assert datadir.install_kind(all_users, {}) is None


def test_per_user_install_from_registry_or_folder(tmp_path):
    """自分だけの導入の場所は、アプリの一覧の鍵（HKCU）の InstallLocation か、自分だけの導入先のフォルダ"""
    env = {"LOCALAPPDATA": str(tmp_path)}
    assert (
        datadir.per_user_install(env, registry=lambda: r"D:\somewhere")
        == r"D:\somewhere"
    )
    assert datadir.per_user_install(env, registry=lambda: None) is None
    folder = tmp_path / "Programs" / "SumikeshiStudio"
    folder.mkdir(parents=True)
    assert datadir.per_user_install(env, registry=lambda: None) == str(folder)


class FakeKernel32:
    """GetCurrentPackageFamilyName と GetCurrentPackagePath を持つ仮の kernel32（family が None なら、パッケージがない。
    root が None なら、パッケージの場所を読めない）"""

    def __init__(self, family, root=None):
        self.family, self.root = family, root

    @staticmethod
    def answer(value, length, buffer):
        if value is None:
            return 15700  # APPMODEL_ERROR_NO_PACKAGE
        need = len(value) + 1
        if buffer is None or length._obj.value < need:
            length._obj.value = need
            return datadir.ERROR_INSUFFICIENT_BUFFER
        buffer.value = value
        return 0

    def GetCurrentPackageFamilyName(self, length, name):
        return self.answer(self.family, length, name)

    def GetCurrentPackagePath(self, length, path):
        return self.answer(self.root, length, path)


FAMILY = "SumikeshiStudio.Test_abcdefghjkmnp"


def test_read_package_family():
    """パッケージファミリー名は GetCurrentPackageFamilyName で読む。パッケージがないとき、関数がないとき（Windows 8 より前）は
    None"""
    assert datadir.read_package_family(FakeKernel32(FAMILY)) == FAMILY
    assert datadir.read_package_family(FakeKernel32(None)) is None
    assert datadir.read_package_family(object()) is None
    assert datadir.package_family() is None  # Windows でない


def packaged(monkeypatch, tmp_path):
    """パッケージのアプリとして動いているときの、パッケージファミリー名と AppData"""
    monkeypatch.setattr(datadir, "package_family", lambda: FAMILY)
    local, roaming = tmp_path / "Local", tmp_path / "Roaming"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    return local, roaming


def test_packaged_app_has_own_folders(monkeypatch, tmp_path):
    """パッケージのアプリとして動いていれば、導入の種類は PACKAGED（Python の場所によらない）。データのフォルダと設定の
    フォルダの名前は ZIP の版と違い（SumikeshiStudioPackage）、様式のフォルダの既定の場所はドキュメントの下"""
    from sumikeshi_studio import formstore, prefs

    local, roaming = packaged(monkeypatch, tmp_path)
    monkeypatch.setattr(datadir, "documents_dir", lambda: tmp_path / "Documents")
    all_users = r"C:\Program Files\SumikeshiStudio\python\pythonw.exe"
    assert datadir.install_kind(all_users, WINDOWS_ENV) == datadir.PACKAGED
    assert datadir.data_dir() == local / "SumikeshiStudioPackage"
    assert prefs.path() == roaming / "SumikeshiStudioPackage" / "settings.json"
    assert (
        formstore.default_folder()
        == tmp_path / "Documents" / "SumikeshiStudio" / "forms"
    )
    monkeypatch.setattr(datadir, "package_family", lambda: None)
    assert datadir.data_dir() == local / "SumikeshiStudio"
    assert prefs.path() == roaming / "SumikeshiStudio" / "settings.json"
    assert formstore.default_folder() == local / "SumikeshiStudio" / "forms"


def test_shown_paths_of_packaged_app(monkeypatch, tmp_path):
    """パッケージのアプリでは、データのフォルダと設定のフォルダの中のパスを、パッケージごとの場所
    （%LOCALAPPDATA%\\Packages\\<パッケージファミリー名>\\LocalCache の下の Local・Roaming）で示す。ZIP の版のフォルダと
    ほかのパスは、そのまま示す。パッケージのアプリでなければ、そのまま"""
    from sumikeshi_studio import crashlog, i18n, worklog

    local, roaming = packaged(monkeypatch, tmp_path)
    cache = local / "Packages" / FAMILY / "LocalCache"
    assert datadir.shown(local / "SumikeshiStudioPackage" / "worklog.csv") == (
        cache / "Local" / "SumikeshiStudioPackage" / "worklog.csv"
    )
    assert datadir.shown(roaming / "SumikeshiStudioPackage") == (
        cache / "Roaming" / "SumikeshiStudioPackage"
    )
    for other in (local / "SumikeshiStudio" / "forms", tmp_path / "Documents"):
        assert datadir.shown(other) == other
    assert worklog.shown_log_dir() == cache / "Local" / "SumikeshiStudioPackage"
    log = worklog.log_dir() / "crash.log"
    shown = cache / "Local" / "SumikeshiStudioPackage" / "crash.log"
    assert str(shown) in i18n.render(crashlog.abnormal_text(log))
    monkeypatch.setattr(datadir, "package_family", lambda: None)
    assert datadir.shown(local / "SumikeshiStudioPackage") == (
        local / "SumikeshiStudioPackage"
    )
    assert worklog.shown_log_dir() == worklog.log_dir()


def test_documents_dir_outside_windows():
    assert datadir.documents_dir() == datadir.Path.home() / "Documents"


PACKAGE_ROOT = (
    r"C:\\Program Files\\WindowsApps\\SumikeshiStudio.Test_1.0.0.0_x64__abcdefghjkmnp"
)


@pytest.mark.parametrize(
    ("root", "executable", "expected"),
    [
        # このアプリのパッケージの Python（起動用の EXE が起動する python\\pythonw.exe）
        (PACKAGE_ROOT, PACKAGE_ROOT + r"\python\pythonw.exe", FAMILY),
        # 大文字と小文字・区切り・\\?\ の付いた形の違いは問わない
        ("\\\\?\\" + PACKAGE_ROOT.upper(), PACKAGE_ROOT + "/python/python.exe", FAMILY),
        # ほかのアプリのパッケージから起動された ZIP の版の Python
        (
            r"C:\Program Files\WindowsApps\Contoso.FileManager_2.0.0.0_x64__8wekyb3d8bbwe",
            r"C:\Users\a\AppData\Local\Programs\SumikeshiStudio\python\pythonw.exe",
            None,
        ),
        # パッケージの場所を読めないときは、ファミリー名だけで決める（本物のパッケージの版を ZIP の版と誤らないため）
        (
            None,
            r"C:\Users\a\AppData\Local\Programs\SumikeshiStudio\python\pythonw.exe",
            FAMILY,
        ),
    ],
)
def test_package_family_only_for_python_in_the_package(
    monkeypatch, root, executable, expected
):
    """パッケージのアプリとするのは、パッケージファミリー名を読め、このプロセスの Python がこのプロセスのパッケージの場所
    （GetCurrentPackagePath）の下にあるときだけ。ほかのアプリのパッケージから ZIP の版の Python が起動されたときは、
    パッケージのアプリとしない（設定・作業ログ・様式の既定の場所を、パッケージの版のものにしない）"""
    import ctypes

    monkeypatch.setattr(datadir.sys, "platform", "win32")
    monkeypatch.setattr(datadir.sys, "executable", executable)
    monkeypatch.setattr(
        ctypes, "WinDLL", lambda name: FakeKernel32(FAMILY, root), raising=False
    )
    datadir.package_family.cache_clear()
    try:
        assert datadir.package_family() == expected
    finally:
        datadir.package_family.cache_clear()


def test_package_family_without_kernel32(monkeypatch):
    """kernel32 を開けないとき（Windows と名乗る試しの環境など）は、パッケージのアプリでないとする"""
    monkeypatch.setattr(datadir.sys, "platform", "win32")
    datadir.package_family.cache_clear()
    try:
        assert datadir.package_family() is None
    finally:
        datadir.package_family.cache_clear()
