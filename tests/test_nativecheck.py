# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""ツールの部品を Windows が読み込めるかの確認（nativecheck.py）のテスト。Windows の関数は呼ばず、読み込む関数と、
待つ関数・時計を置き換えて確かめる。ツールが使わないとした部品（NOT_USED）をツールの処理が読み込まないことは、Linux で
別のプロセスを動かして確かめる"""

import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest
from conftest import shown
from PIL import Image
from scan import page_image

from sumikeshi_studio import i18n, nativecheck

BLOCKED_TEXT = "アプリケーション制御ポリシーによってこのファイルがブロックされました。"


def make_python(root: Path) -> Path:
    python = root / "python"
    site = python / "Lib" / "site-packages"
    for rel in (
        "python314.dll",
        "_ctypes.pyd",
        "python.exe",  # .exe は確かめない
        "Lib/site-packages/numpy/_core/_multiarray_umath.cp314-win_amd64.pyd",
        "Lib/site-packages/numpy/random/mtrand.cp314-win_amd64.pyd",
        "Lib/site-packages/numpy.libs/libscipy_openblas64_-ed4f.dll",
        "Lib/site-packages/google/_upb/_message.pyd",
        "Lib/site-packages/numpy/__init__.py",
    ):
        p = python / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
    assert site.is_dir()
    return python


def test_parts_are_only_parts_the_tool_uses(tmp_path):
    """確かめる部品は、python フォルダと site-packages の .pyd・.dll のうち、ツールが使うもの（NOT_USED に当たる部品は
    読み込まない）"""
    python = make_python(tmp_path)
    assert sorted(p.name for p in nativecheck.parts(python)) == [
        "_ctypes.pyd",
        "_multiarray_umath.cp314-win_amd64.pyd",
        "libscipy_openblas64_-ed4f.dll",
        "python314.dll",
    ]
    assert not nativecheck.used(
        python, python / "Lib/site-packages/google/_upb/_message.pyd"
    )
    site = python / nativecheck.SITE
    assert (
        shown(nativecheck.label(site, python / "python314.dll"))
        == "Python：python314.dll"
    )
    assert (
        shown(nativecheck.label(site, site / "shapely.libs" / "geos.dll"))
        == "shapely：geos.dll"
    )


class FakeWindows:
    """読み込む関数と、待つ関数・時計の見込み。部品ごとに、止める回数（BLOCKED_FOREVER なら止め続ける）を決める。
    止められた読み込みは BLOCKED_SECONDS 秒、通る読み込みは 0.01 秒かかるとして、時計を進める"""

    BLOCKED_SECONDS = 5.0

    def __init__(self, blocks: dict[str, float]):
        self.blocks = dict(blocks)
        self.now = 1000.0
        self.loads: list[tuple[float, str, float]] = []  # 始めた時刻・部品・終えた時刻
        self.waits: list[float] = []
        self.said: list[str] = []

    def load(self, path):
        start = self.now
        code = self._load(path)
        self.loads.append((start, path.name, self.now))
        return code

    def _load(self, path):
        if path.name == "_ctypes.pyd":
            self.now += 0.01
            return 126  # ほかの理由で読み込めない（ここでは扱わない）
        left = self.blocks.get(path.name, 0)
        if left > 0:
            self.blocks[path.name] = left - 1
            self.now += self.BLOCKED_SECONDS
            return nativecheck.POLICY_BLOCKED
        self.now += 0.01
        return 0

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += seconds

    def clock(self):
        return self.now

    def check(self, paths, limit):
        return nativecheck.check(
            paths,
            self.load,
            limit,
            wait=self.wait,
            clock=self.clock,
            say=lambda text: self.said.append(shown(text)),
        )


def test_check_retries_only_blocked_parts(tmp_path):
    """止められた部品だけを読み込み直す。1回目は待たずに、2回目からは前の読み込み直しが終わってから10秒待つ。通ったら
    やめる。読み込み直す前に、止められた部品の数と回の番号を出す"""
    python = make_python(tmp_path)
    fake = FakeWindows({"libscipy_openblas64_-ed4f.dll": 3, "python314.dll": 1})
    outcome = fake.check(nativecheck.parts(python), nativecheck.INSTALL_LIMIT)
    assert outcome.blocked == [] and outcome.retries == 3
    first = [name for _, name, _ in fake.loads[:4]]
    assert sorted(first) == sorted(p.name for p in nativecheck.parts(python))
    assert [name for _, name, _ in fake.loads[4:]] == [
        "libscipy_openblas64_-ed4f.dll",
        "python314.dll",
        "libscipy_openblas64_-ed4f.dll",
        "libscipy_openblas64_-ed4f.dll",
    ]
    assert fake.waits == [nativecheck.RETRY_INTERVAL] * 2 == [10, 10]
    # 1回目の読み込み直しは、すべての部品を1回読み込んだ直後に始める
    assert fake.loads[4][0] == fake.loads[3][2]
    assert fake.said == [
        "Windows に止められた部品（2個）を、読み込み直しています（1回目）…",
        "Windows に止められた部品（1個）を、読み込み直しています（2回目）…",
        "Windows に止められた部品（1個）を、読み込み直しています（3回目）…",
    ]
    # 秒数は、確認を始めてから（1回目の読み込みの前から）数える：1回目の読み込み（止められた2つの10秒と、ほかの2つ）と、
    # 読み込み直し（止められた読み込み2回の10秒・待つ20秒・通る読み込み2回）
    assert outcome.seconds == pytest.approx(
        (5 * 2 + 0.01 * 2) + (5 * 2 + 10 * 2 + 0.01 * 2)
    )
    assert shown(nativecheck.report(python, outcome)) == (
        0,
        "止められた部品を3回読み込み直して、ツールの部品をすべて読み込めました（約40秒）。",
    )


def test_check_without_blocked_parts_does_not_retry(tmp_path):
    """止められた部品がなければ、読み込み直さず、待たない"""
    python = make_python(tmp_path)
    fake = FakeWindows({})
    outcome = fake.check(nativecheck.parts(python), nativecheck.INSTALL_LIMIT)
    assert (outcome.blocked, outcome.retries, fake.waits, fake.said) == ([], 0, [], [])
    assert shown(nativecheck.report(python, outcome)) == (
        0,
        "ツールの部品は、すべて読み込めました。",
    )


@pytest.mark.parametrize("limit", [nativecheck.INSTALL_LIMIT, 30])
def test_check_stops_retrying_at_limit(tmp_path, limit):
    """2回目からの読み込み直しは、待った後に始める時刻が、確認を始めてから（1回目の読み込みの前から）上限を過ぎるなら、
    待たずにやめる。上限は引数で渡す（導入のときは5分）。上限まで止められた部品は、終わるときの番号 20 で、しばらく
    待ってからもう一度実行する案内を添えて示す"""
    python = make_python(tmp_path)
    fake = FakeWindows({"libscipy_openblas64_-ed4f.dll": float("inf")})
    outcome = fake.check(nativecheck.parts(python), limit)
    assert [p.name for p in outcome.blocked] == ["libscipy_openblas64_-ed4f.dll"]
    start = fake.loads[0][0]
    starts = [t - start for t, _, _ in fake.loads[4:]]
    # 1回目の読み込み直しは、1回目の読み込みの直後に、待たずに始める
    assert starts[0] == pytest.approx(fake.loads[3][2] - start)
    assert all(t <= limit for t in starts)
    # 最後の読み込み直しが終わった時刻に10秒を足すと、上限を過ぎる
    assert starts[-1] + FakeWindows.BLOCKED_SECONDS + 10 > limit
    assert outcome.retries == len(starts) == len(fake.said)
    assert fake.waits == [10] * (outcome.retries - 1)
    code, text = shown(nativecheck.report(python, outcome))
    assert code == nativecheck.USED_BLOCKED == 20
    assert text.splitlines() == [
        (
            "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、"
            "ツールが使う次の部品を止めました。このままでは、ツールは起動しないか、途中で止まります。"
            "しばらく待ってから install.bat をもう一度実行すると、インストールできることがあります。"
            "この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。"
        ),
        "・numpy：libscipy_openblas64_-ed4f.dll",
    ]


def test_check_retries_once_even_when_first_loads_pass_limit(tmp_path):
    """1回目の読み込みが上限を過ぎても、止められた部品があれば、1回目の読み込み直しは待たずに行う。2回目からは行わない"""
    python = make_python(tmp_path)
    fake = FakeWindows({"libscipy_openblas64_-ed4f.dll": float("inf")})
    outcome = fake.check(nativecheck.parts(python), 3)
    assert fake.loads[3][2] - fake.loads[0][0] > 3
    assert (outcome.retries, fake.waits, len(fake.loads)) == (1, [], 5)
    assert [p.name for p in outcome.blocked] == ["libscipy_openblas64_-ed4f.dll"]


def make_site(root: Path) -> Path:
    """配布用パッケージの署名のない部品（UNSIGNED）を、空のファイルで置いた site-packages"""
    site = root / "site-packages"
    for rel in nativecheck.UNSIGNED_FILES:
        p = site / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
    return site


def test_start_parts_are_unsigned_parts_the_tool_uses(tmp_path):
    """起動のときに確かめる部品は、署名のない部品（UNSIGNED。配布用パッケージを作るときに署名を検証する一覧）のうち、
    ツールが使う14個"""
    site = make_site(tmp_path)
    found = nativecheck.start_parts(site)
    rels = [p.relative_to(site).as_posix() for p in found]
    assert len(found) == 14 and set(rels) <= nativecheck.UNSIGNED_FILES
    assert not any(
        PurePosixPath(r).full_match(n) for r in rels for n in nativecheck.NOT_USED
    )
    assert "cv2/cv2.pyd" in rels and "pypdfium2_raw/pdfium.dll" in rels


def check_at_start(fake, site):
    return nativecheck.check_at_start(
        lambda text: fake.said.append(shown(text)),
        fake.load,
        wait=fake.wait,
        clock=fake.clock,
        site=site,
    )


def test_check_at_start_retries_blocked_parts(tmp_path):
    """起動のときも、止められた部品だけを、1回目は待たずに、2回目からは10秒ごとに読み込み直す。通れば文を返さない"""
    site = make_site(tmp_path)
    fake = FakeWindows({"cv2.pyd": 2})
    assert check_at_start(fake, site) is None
    assert len(fake.loads) == 14 + 2
    assert fake.waits == [10]
    assert fake.said == [
        "Windows に止められた部品（1個）を、読み込み直しています（1回目）…",
        "Windows に止められた部品（1個）を、読み込み直しています（2回目）…",
    ]


def test_check_at_start_stops_at_one_minute(tmp_path):
    """起動のときの上限は、確認を始めてから（すべての部品を初めて読み込む前から）1分。上限まで止められたら、することを
    先に、止められた部品の名前を後に置いた文を返す"""
    assert nativecheck.STARTUP_LIMIT == 60
    site = make_site(tmp_path)
    blocked = {"cv2.pyd": float("inf"), "lib.cp314-win_amd64.pyd": float("inf")}
    fake = FakeWindows(blocked)
    text = shown(check_at_start(fake, site))
    assert text == (
        "少し待ってから、ツールを起動し直してください。"
        "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、ツールの部品"
        "（cv2：cv2.pyd、shapely：lib.cp314-win_amd64.pyd）を止めました。"
        "この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。"
    )
    start = fake.loads[0][0]
    # 読み込み直す回ごとに、止められた2つを読み込む。回の始めの時刻（確認を始めてから）
    starts = [t - start for t, _, _ in fake.loads[14::2]]
    # 1回目の読み込みは、止められた2つで10秒、ほかの12個で0.12秒かかる。止められた読み込み2回で10秒かかるので、
    # 読み込み直しは20秒ごとになる（約10・30・50秒。次は約70秒で、1分を過ぎる）
    assert starts == pytest.approx([10.12, 30.12, 50.12])
    assert len(fake.said) == 3
    i18n.set_language(i18n.EN)
    fake = FakeWindows({"cv2.pyd": float("inf")})
    assert shown(check_at_start(fake, site)) == (
        "Wait a moment, and then start the tool again. "
        "Windows Smart App Control (or your organization's application control) blocked a component of the tool "
        "(cv2: cv2.pyd). A screenshot of this window may help investigate the cause."
    )
    fake = FakeWindows(blocked)
    assert "blocked components of the tool (cv2: cv2.pyd, shapely: lib." in shown(
        check_at_start(fake, site)
    )
    i18n.set_language(i18n.JA)


def test_check_at_start_outside_windows(tmp_path):
    """Windows でないときは、起動のときに確かめない。ない部品（開発の環境）は、止められたものとしない"""
    assert nativecheck.check_at_start(lambda text: None) is None
    fake = FakeWindows({})
    missing = tmp_path / "空の site-packages"
    missing.mkdir()
    loads = []
    assert (
        nativecheck.check_at_start(
            lambda text: None, lambda p: loads.append(p) or 126, site=missing
        )
        is None
    )
    assert len(loads) == 14 and fake.said == []


def test_install_values():
    """読み込み直す間隔は10秒、導入のときの上限は5分"""
    assert (nativecheck.RETRY_INTERVAL, nativecheck.INSTALL_LIMIT) == (10, 300)


def test_policy_message():
    """起動の準備の失敗が、アプリケーション制御に止められたものなら、止められた部品の名前を入れて画面に出す"""
    error = f"ImportError: DLL load failed while importing _multiarray_umath: {BLOCKED_TEXT}"
    assert shown(nativecheck.policy_message(error)) == (
        "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、ツールの部品"
        "（_multiarray_umath）を止めました。配布用パッケージの ZIP を展開して install.bat を実行すると、"
        "止められた部品の名前が出ます。"
        "この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。"
    )
    assert "ツールの部品を止めました" in shown(
        nativecheck.policy_message(f"OSError: [WinError 4551] {BLOCKED_TEXT}")
    )
    assert nativecheck.policy_message("ImportError: No module named 'numpy'") is None


def test_main_skips_outside_windows(capsys):
    """Windows ではないときは確かめない"""
    assert nativecheck.main() == 0
    assert capsys.readouterr().out == "Windows ではないため、確かめません\n"


def test_main_on_windows(tmp_path, monkeypatch, capsys):
    """Windows では、導入した Python のフォルダ（sys.executable のフォルダ）の部品を確かめる。止められた部品が上限まで
    止められたら、読み込み直す文と、止められた部品を示す文を出して、20 で終わる。前の導入があるとき（--previous。
    install.ps1 が渡す）は、前の導入がそのままであることを足す（初めての導入では足さない）。通れば 0。文の言語は、
    install.ps1 が環境変数に入れた言語。始めに、エラーのダイアログを出さないモードにする"""
    python = make_python(tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    k = FakeKernel32()
    monkeypatch.setattr(nativecheck, "windows_kernel32", lambda: k)
    monkeypatch.setattr(sys, "executable", str(python / "python.exe"))
    monkeypatch.setenv(i18n.LANGUAGE_ENV, "ja")
    # 上限を 0 秒にして、待たずに1回だけ読み込み直す
    monkeypatch.setattr(nativecheck, "INSTALL_LIMIT", 0)
    loads = []

    def load(path):
        loads.append(path.name)
        return nativecheck.POLICY_BLOCKED if path.name == "python314.dll" else 0

    monkeypatch.setattr(nativecheck, "windows_load", load)
    blocked = (
        "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、"
        "ツールが使う次の部品を止めました。このままでは、ツールは起動しないか、途中で止まります。"
    )
    later = (
        "しばらく待ってから install.bat をもう一度実行すると、インストールできることがあります。"
        "この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。"
    )
    retrying = "Windows に止められた部品（1個）を、読み込み直しています（1回目）…"
    assert nativecheck.main([]) == nativecheck.USED_BLOCKED == 20
    assert k.calls[:2] == [("GetErrorMode",), ("SetErrorMode", 1)]
    assert capsys.readouterr().out.splitlines() == [
        retrying,
        blocked + later,
        "・Python：python314.dll",
    ]
    assert sorted(loads[:4]) == sorted(p.name for p in nativecheck.parts(python))
    assert loads[4:] == ["python314.dll"]
    assert nativecheck.main(["--previous"]) == 20
    assert capsys.readouterr().out.splitlines() == [
        retrying,
        blocked + "前のインストールは、そのままです。" + later,
        "・Python：python314.dll",
    ]
    monkeypatch.setattr(nativecheck, "windows_load", lambda path: 0)
    assert nativecheck.main(["--previous"]) == nativecheck.NONE_BLOCKED == 0
    assert capsys.readouterr().out == "ツールの部品は、すべて読み込めました。\n"


# ---- ツールが使わないとした部品を、ツールの処理が読み込まないこと

# 別のプロセスで動かす処理：画面のモジュールを読み込み、解析の準備（OCR）、配布用パッケージの3様式でのページの解析と出力を行い、読み込んだ
# site-packages のファイル（/proc/self/maps に載ったもの）を、site-packages からのパスで1行ずつ書く
LOADED_PARTS = """
import sys, sysconfig
from pathlib import Path
import sumikeshi_studio.launcher
from sumikeshi_studio import analysis, backend, export, formstore, imaging, pipeline
backend.process_count()
analysis.prepare()
forms = tuple(formstore.read_spec(p) for p in formstore.BUNDLED_DIR.glob("*.json"))
out = Path(sys.argv[1])
for i, src in enumerate(sys.argv[2:]):
    page = imaging.open_pages(Path(src))[0]
    export.export([(page, pipeline.analyze(page, formset=forms))], out / f"{i}.pdf")
site = Path(sysconfig.get_paths()["platlib"]).resolve()
loaded = set()
for line in open("/proc/self/maps"):
    parts = line.split(maxsplit=5)
    if len(parts) == 6 and parts[5].strip().startswith(f"{site}/"):
        loaded.add(Path(parts[5].strip()).relative_to(site).as_posix())
print("\\n".join(sorted(loaded)))
"""


@pytest.mark.skipif(
    not Path("/proc/self/maps").exists(),
    reason="/proc/self/maps がない（Linux で確かめる）",
)
def test_tool_does_not_load_not_used_parts(scan, tmp_path):
    """ツールが使わないとした部品（NOT_USED）を、ツールの処理が読み込まない

    別のプロセスで、画面のモジュールを読み込み、解析の準備（OCR と見本）を行い、配布用パッケージの3様式のページと見本のないページ
    （OCR で向きを判定する）を解析・出力して、そのプロセスが読み込んだ site-packages のファイルを調べる。入力は、PDF の後に、
    TIFF と BMP の画像を開く（Pillow は、開く形式の読み方が読み込まれていないと、すべての読み方を読み込み、PIL._webp・
    PIL._avif を読み込む。Windows の試験用の PC で、TIFF と BMP を開いたときに起きた）。
    Linux で読み込まれたもので確かめる（Windows では、試験用の PC で確かめる）。
    """
    pytest.importorskip(
        "PySide6.QtWidgets", reason="画面の部品を読み込めない", exc_type=ImportError
    )
    image = Image.fromarray(page_image("2027bun_01", filled=True))
    images = [tmp_path / "scan.tif", tmp_path / "scan.bmp"]
    for path, kind in zip(images, ("TIFF", "BMP"), strict=True):
        image.save(path, format=kind, dpi=(200, 200))
    pages = [scan("2027bun_01", filled=True), scan("2026bun_08"), *images]
    out = subprocess.run(
        [sys.executable, "-c", LOADED_PARTS, str(tmp_path), *map(str, pages)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    loaded = [PurePosixPath(line) for line in out.splitlines()]
    # 解析と出力の部品を読み込んだこと（調べ方が働いていること）
    assert any(p.parts[0] == "onnxruntime" for p in loaded)
    assert any(p.parts[0] == "cv2" for p in loaded)
    assert any(p.parts[0] == "pypdfium2_raw" for p in loaded)
    assert [
        str(p) for p in loaded if any(p.full_match(n) for n in nativecheck.NOT_USED)
    ] == []


def test_texts_in_english(tmp_path, monkeypatch, capsys):
    """英語の画面と英語の導入では、止められた部品を知らせる文を英語にする。導入（install.ps1）は、決めた言語を
    環境変数で渡す"""
    python = make_python(tmp_path)
    i18n.set_language(i18n.EN)
    fake = FakeWindows({"_multiarray_umath.cp314-win_amd64.pyd": float("inf")})
    code, text = shown(
        nativecheck.report(python, fake.check(nativecheck.parts(python), 25))
    )
    assert code == nativecheck.USED_BLOCKED
    assert text.splitlines() == [
        (
            "Windows Smart App Control (or your organization's application control) blocked the following components "
            "that the tool uses. As it is, the tool will not start or will stop partway. "
            "If you wait a while and run install.bat again, setup may succeed. "
            "A screenshot of this window may help investigate the cause."
        ),
        "- numpy: _multiarray_umath.cp314-win_amd64.pyd",
    ]
    assert fake.said == [
        "Retrying 1 component blocked by Windows (attempt 1)…",
        "Retrying 1 component blocked by Windows (attempt 2)…",
    ]
    fake = FakeWindows({"python314.dll": 2, "libscipy_openblas64_-ed4f.dll": 1})
    outcome = fake.check(nativecheck.parts(python), nativecheck.INSTALL_LIMIT)
    assert fake.said == [
        "Retrying 2 components blocked by Windows (attempt 1)…",
        "Retrying 1 component blocked by Windows (attempt 2)…",
    ]
    assert shown(nativecheck.report(python, outcome))[1] == (
        "All components of the tool were loaded after 2 retries (about 25 seconds)."
    )
    one = nativecheck.Outcome([], 1, 0.2)
    assert shown(nativecheck.report(python, one))[1] == (
        "All components of the tool were loaded after 1 retry (about 1 second)."
    )
    assert shown(
        nativecheck.policy_message(f"OSError: [WinError 4551] {BLOCKED_TEXT}")
    ).startswith(
        "Windows Smart App Control (or your organization's application control) blocked a component of the tool. "
    )
    i18n.set_language(i18n.JA)
    monkeypatch.setenv(i18n.LANGUAGE_ENV, "en")
    assert nativecheck.main() == 0
    assert capsys.readouterr().out == "Not checked, because this is not Windows\n"


class FakeKernel32:
    """kernel32 の代わり。エラーのモードと部品の読み込みの呼び出しを、順に記録する"""

    def __init__(self, mode=0, handle=None):
        self.calls = []
        self.mode = mode
        self.handle = handle

        def get_error_mode():
            self.calls.append(("GetErrorMode",))
            return self.mode

        def set_error_mode(mode):
            self.calls.append(("SetErrorMode", mode))
            previous, self.mode = self.mode, mode
            return previous

        def load(path, file, flags):
            self.calls.append(("LoadLibraryExW", path, file, flags))
            return self.handle

        def free(handle):
            self.calls.append(("FreeLibrary", handle))
            return 1

        # ctypes の関数と同じく、restype・argtypes を付けられる関数にする
        self.GetErrorMode = get_error_mode
        self.SetErrorMode = set_error_mode
        self.LoadLibraryExW = load
        self.FreeLibrary = free


@pytest.mark.parametrize(("handle", "expected"), [(None, 4551), (0x7FF0, 0)])
def test_windows_load_turns_off_error_dialogs_before_loading(
    monkeypatch, tmp_path, handle, expected
):
    """windows_load は、部品を読み込む前に、プロセスのエラーのモードに SEM_FAILCRITICALERRORS を足す（ほかの値は残す）。
    エクスプローラーから起動したプロセスは、ダイアログを出すモードで始まり、止められた部品で「正しくないイメージ」の
    ダイアログが出て、OK を押すまで読み込みが返らなかったため。止められたら、放す処理を呼ばずに、エラーの番号を返す"""
    k = FakeKernel32(mode=0x8000, handle=handle)
    monkeypatch.setattr(nativecheck.sys, "platform", "win32")
    monkeypatch.setattr(nativecheck, "windows_kernel32", lambda: k)
    monkeypatch.setattr(
        nativecheck.ctypes, "get_last_error", lambda: 4551, raising=False
    )
    part = tmp_path / "_multiarray_umath.cp314-win_amd64.pyd"
    assert nativecheck.windows_load(part) == expected
    loaded = [
        ("GetErrorMode",),
        ("SetErrorMode", 0x8001),
        ("LoadLibraryExW", str(part), None, nativecheck.DONT_RESOLVE_DLL_REFERENCES),
    ]
    assert k.calls == loaded + ([("FreeLibrary", handle)] if handle else [])
    assert k.mode == 0x8000 | nativecheck.SEM_FAILCRITICALERRORS


def test_no_error_dialogs_keeps_mode_and_skips_other_systems(monkeypatch):
    """no_error_dialogs は、すでに SEM_FAILCRITICALERRORS があっても、ほかの値とともに残す。Windows のほかでは、
    kernel32 を呼ばない"""
    k = FakeKernel32(mode=0x8001)
    monkeypatch.setattr(nativecheck.sys, "platform", "win32")
    nativecheck.no_error_dialogs(k)
    assert k.calls == [("GetErrorMode",), ("SetErrorMode", 0x8001)]
    monkeypatch.setattr(nativecheck.sys, "platform", "linux")
    monkeypatch.setattr(nativecheck, "windows_kernel32", lambda: pytest.fail("呼んだ"))
    nativecheck.no_error_dialogs()


@pytest.mark.parametrize(
    ("module", "call"),
    [
        ("launcher", "nativecheck.no_error_dialogs"),
        ("cli", "nativecheck.no_error_dialogs"),
        ("forminstall", "nativecheck.no_error_dialogs"),
        ("nativecheck", "no_error_dialogs"),
    ],
)
def test_entries_turn_off_error_dialogs_first(module, call):
    """部品を読み込むプロセスの入口（画面・コマンドライン・サンプルの様式を入れる処理・インストールのときの確認）は、
    main の始め（スレッドを作り、部品を読み込む前）に、エラーのダイアログを出さないモードにする。解析のプロセスは、
    親のプロセス（画面かコマンドライン）のモードを受け継ぐ"""
    import ast

    source = (Path(nativecheck.__file__).parent / f"{module}.py").read_text("utf-8")
    main = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    body = main.body
    if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # 説明の文
    first = body[0]
    assert isinstance(first, ast.Expr) and isinstance(first.value, ast.Call)
    assert ast.unparse(first.value) == f"{call}()"
