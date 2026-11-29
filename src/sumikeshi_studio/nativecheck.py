# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""ツールの部品（.pyd・.dll）を Windows が読み込めるかを、1つずつ確かめる

スマート アプリ コントロールや会社のアプリケーション制御は、署名がなく判定できない部品を、読み込むときに止める。
止められると、Python の import は「DLL load failed while importing …」の例外になり、どのファイルが止められたかが
分からない。導入（install.ps1）のときに、python フォルダと site-packages の、ツールが使う .pyd・.dll を1つずつ
読み込み、止められた部品を読み込み直し、それでも止められた部品を、分かる文で示す。

ツールの起動のとき（backend.Preloader）にも、署名のない部品のうちツールが使うものを読み込み、止められた部品を読み込み
直す（check_at_start）。一度通った部品にはスマート アプリ コントロールが判定の結果を保存するが、その結果には期限があり、
期限を過ぎた後の起動で判定し直されて止められることがあるため（推測。試験用の仮想マシンで、通った部品の拡張属性に、通った
時刻の24時間後を表す値があった）。

読み込みは LoadLibraryExW の DONT_RESOLVE_DLL_REFERENCES で行う（その部品が使う DLL は読み込まず、初めの処理も
動かさない）。止められたかは、Windows のエラーの番号 4551（ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION）で見分ける。
この指定でも、スマート アプリ コントロールは判定する（Windows の PC での試験で、pypdfium2 5.15.1 の pdfium.dll を
4551 で読み込めず、導入のスクリプトがその部品を示した）。

使い方：python.exe -I -m sumikeshi_studio.nativecheck [--previous]（--previous は、前の導入があること。止められて中止したときの文に、
前の導入がそのままであることを入れる）
止められた部品がない（読み込み直して通ったときを含む）なら 0、ツールが使う部品が上限まで読み込み直しても止められたら
20 で終わる（Python が例外で終わったときの 1 と分けるため）。文の言語は、導入（install.ps1）が環境変数
SUMIKESHI_STUDIO_LANGUAGE に入れた言語にする。
"""

import ctypes
import re
import sys
import sysconfig
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import i18n, texts
from .i18n import render
from .message import Join, Msg
from .texts import Common, Install

POLICY_BLOCKED = 4551  # ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION
NONE_BLOCKED, USED_BLOCKED = 0, 20  # 終わるときの番号
DONT_RESOLVE_DLL_REFERENCES = 0x1
# エラーのモード（SetErrorMode）の値：重大なエラーのダイアログを出さずに、呼んだ側にエラーを返す
SEM_FAILCRITICALERRORS = 0x1
SUFFIXES = (".pyd", ".dll")
SITE = "Lib/site-packages"
# 止められた部品を読み込み直す間隔と、導入のときの上限（秒。上限は、確認を始めたとき（すべての部品を初めて読み込む前）から
# 数える）。
# スマート アプリ コントロールは、署名のない部品の判定が間に合わないと止め、時間を空けて読み込み直すと通ることがある
# （同じ部品が、続けて十数回止められた後に通ったことがある）
RETRY_INTERVAL = 10
INSTALL_LIMIT = 300
STARTUP_LIMIT = 60  # 起動のときの上限（起動を長く待たせないため、導入のときより短い）
# ツールが読み込まない、署名のない部品（site-packages からのパス）。導入のときの確認でも読み込まない（読み込むと、
# 止められたときに、使わない部品のために Windows の通知が出るため）
NOT_USED = (
    "numpy/_core/_multiarray_tests.*",
    "numpy/_core/_operand_flag_tests.*",
    "numpy/_core/_rational_tests.*",
    "numpy/_core/_struct_ufunc_tests.*",
    "numpy/_core/_umath_tests.*",
    "numpy/_core/_simd.*",
    "numpy/fft/*",
    "numpy/linalg/lapack_lite.*",
    "numpy/random/*",
    "PIL/_avif.*",
    "PIL/_imagingcms.*",
    "PIL/_imagingmath.*",
    "PIL/_imagingmorph.*",
    "PIL/_imagingtk.*",
    "PIL/_webp.*",
    "google/**",
)
# 配布用パッケージの署名のない部品（site-packages からの相対パス。ライブラリのバージョンを上げて変わったら、確かめて
# 書き直す）。配布用パッケージを作るとき（tools/make_dist.py）に、署名を検証して、この一覧と同じかを確かめる。ツールが
# 読み込むのは14個で、ほかは読み込まない。ツールの起動のときは、読み込む14個を確かめる
UNSIGNED = {
    "numpy 2.5.4": [
        "numpy/_core/_multiarray_tests.cp314-win_amd64.pyd",
        "numpy/_core/_multiarray_umath.cp314-win_amd64.pyd",
        "numpy/_core/_operand_flag_tests.cp314-win_amd64.pyd",
        "numpy/_core/_rational_tests.cp314-win_amd64.pyd",
        "numpy/_core/_simd.cp314-win_amd64.pyd",
        "numpy/_core/_struct_ufunc_tests.cp314-win_amd64.pyd",
        "numpy/_core/_umath_tests.cp314-win_amd64.pyd",
        "numpy/fft/_pocketfft_umath.cp314-win_amd64.pyd",
        "numpy/linalg/_umath_linalg.cp314-win_amd64.pyd",
        "numpy/linalg/lapack_lite.cp314-win_amd64.pyd",
        "numpy/random/_bounded_integers.cp314-win_amd64.pyd",
        "numpy/random/_common.cp314-win_amd64.pyd",
        "numpy/random/_generator.cp314-win_amd64.pyd",
        "numpy/random/_mt19937.cp314-win_amd64.pyd",
        "numpy/random/_pcg64.cp314-win_amd64.pyd",
        "numpy/random/_philox.cp314-win_amd64.pyd",
        "numpy/random/_sfc64.cp314-win_amd64.pyd",
        "numpy/random/bit_generator.cp314-win_amd64.pyd",
        "numpy/random/mtrand.cp314-win_amd64.pyd",
        "numpy.libs/libscipy_openblas64_-ed4f167a5330424524f45258e7ca2c8d.dll",
    ],
    "pillow 13.0.0": [
        "PIL/_avif.cp314-win_amd64.pyd",
        "PIL/_imaging.cp314-win_amd64.pyd",
        "PIL/_imagingcms.cp314-win_amd64.pyd",
        "PIL/_imagingft.cp314-win_amd64.pyd",
        "PIL/_imagingmath.cp314-win_amd64.pyd",
        "PIL/_imagingmorph.cp314-win_amd64.pyd",
        "PIL/_imagingtk.cp314-win_amd64.pyd",
        "PIL/_webp.cp314-win_amd64.pyd",
    ],
    "opencv-python-headless 5.0.0.93": ["cv2/cv2.pyd"],
    "shapely 2.2.0": [
        "shapely/_geometry_helpers.cp314-win_amd64.pyd",
        "shapely/_geos.cp314-win_amd64.pyd",
        "shapely/lib.cp314-win_amd64.pyd",
        "shapely.libs/geos-bf067cd6ff74ee0ad5f3ff52c7ef08c9.dll",
        "shapely.libs/geos_c-6dd9fd915eef8a7928285416bef1e666.dll",
    ],
    "pyclipper 1.4.0": ["pyclipper/_pyclipper.cp314-win_amd64.pyd"],
    "psutil 7.2.2": ["psutil/_psutil_windows.pyd"],
    "pypdfium2 5.14.0 (PDFium 159.0.8138)": ["pypdfium2_raw/pdfium.dll"],
    "protobuf 7.36.2": ["google/_upb/_message.pyd"],
}
UNSIGNED_FILES = frozenset(f for files in UNSIGNED.values() for f in files)
# 止められたことを示す文を判別する正規表現（日本語の Windows の文と、英語の Windows の文）
POLICY_PATTERN = r"4551|アプリケーション制御|Application Control"


def parts(python: Path) -> list[Path]:
    """確かめる部品：python フォルダの .pyd・.dll と、site-packages の中の .pyd・.dll のうち、ツールが使うもの"""
    found = [p for p in python.iterdir() if p.suffix.lower() in SUFFIXES]
    site = python / SITE
    if site.is_dir():
        found += [p for p in site.rglob("*") if p.suffix.lower() in SUFFIXES]
    return sorted(p for p in found if p.is_file() and used(python, p))


def windows_kernel32():
    """kernel32（テストでは見立てに置き換える）"""
    return ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]


def no_error_dialogs(kernel32=None) -> None:
    """このプロセスを、Windows がエラーのダイアログを出さずに、呼んだ側にエラーを返すモードにする（Windows のほかでは
    何もしない）。部品を読み込むプロセスの入口の始めに呼ぶ。

    エクスプローラーから起動したプロセスは、ダイアログを出すモードで始まる。このモードのまま、止められた部品を ctypes で
    読み込むと、「正しくないイメージ」のダイアログが出て、OK を押すまで読み込みが返らない。import は、Python が読み込む
    あいだだけダイアログを出さないモードにするので、ダイアログは出ない。スレッドだけでなくプロセス全体のモードにするのは、
    ctypes で部品を読み込むライブラリ（pypdfium2 の pdfium.dll）が、どのスレッドでも動くため。子のプロセス（解析の
    プロセス）は、このモードを受け継ぐ
    """
    if sys.platform != "win32":
        return
    kernel32 = kernel32 or windows_kernel32()
    kernel32.SetErrorMode(kernel32.GetErrorMode() | SEM_FAILCRITICALERRORS)


def windows_load(path: Path) -> int:
    """部品を読み込めたら 0、読み込めなければ Windows のエラーの番号を返す（読み込んだものはすぐ放す）。読み込む前に、
    エラーのダイアログを出さないモードにする（入口で済ませていても、呼び方によらず、止められたらすぐ返すため）"""
    kernel32 = windows_kernel32()
    no_error_dialogs(kernel32)
    kernel32.LoadLibraryExW.restype = ctypes.c_void_p
    kernel32.LoadLibraryExW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
    handle = kernel32.LoadLibraryExW(str(path), None, DONT_RESOLVE_DLL_REFERENCES)
    if not handle:
        return ctypes.get_last_error()  # type: ignore[attr-defined]
    kernel32.FreeLibrary(handle)
    return 0


def blocked_parts(paths: Sequence[Path], load: Callable[[Path], int]) -> list[Path]:
    """止められた部品（エラーの番号が 4551 のもの）。ほかの理由で読み込めないものは、ここでは扱わない"""
    return [p for p in paths if load(p) == POLICY_BLOCKED]


@dataclass(frozen=True)
class Outcome:
    """部品を確かめた結果：上限まで読み込み直しても止められた部品・読み込み直した回数・確認を始めてから（すべての部品を
    初めて読み込む前から）確認が終わるまでの秒数"""

    blocked: list[Path]
    retries: int
    seconds: float


def check(
    paths: Sequence[Path],
    load: Callable[[Path], int],
    limit: float,
    *,
    wait: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    say: Callable[[Msg], None] = lambda text: None,
) -> Outcome:
    """部品 paths を1回ずつ読み込み、止められた部品だけを読み込み直す。1回目は待たずに、2回目からは、前の読み込み直しが
    終わってから RETRY_INTERVAL 秒待って読み込み直す。上限 limit 秒は、確認を始めたとき（すべての部品を初めて読み込む前）
    から数える。1回目の読み込み直しは、止められた部品があれば必ず行う。2回目からは、待った後に始める時刻が上限を過ぎるなら、
    待たずにやめる。読み込み直す前に、そのことを示す文を say に渡す"""
    start = clock()
    stuck = blocked_parts(paths, load)
    retries = 0
    while stuck:
        if retries:
            if clock() - start + RETRY_INTERVAL > limit:
                break
            wait(RETRY_INTERVAL)
        retries += 1
        say(Common.PARTS_RETRYING(count=len(stuck), attempt=retries))
        stuck = blocked_parts(stuck, load)
    return Outcome(stuck, retries, clock() - start)


def label(site: Path, path: Path) -> Msg:
    """画面に出す部品の名前：「ライブラリ：ファイル名」（site-packages の外のもの（python フォルダのもの）は
    「Python：ファイル名」）"""
    try:
        rel = path.relative_to(site)
    except ValueError:
        return Install.PART_LABEL(library="Python", file=path.name)
    library = rel.parts[0].removesuffix(".libs")
    return Install.PART_LABEL(library=library, file=path.name)


def used_name(rel: str) -> bool:
    """site-packages からのパス rel の部品を、ツールが使うか（NOT_USED に当たらなければ使う部品とする）"""
    return not any(PurePosixPath(rel).full_match(pattern) for pattern in NOT_USED)


def used(python: Path, path: Path) -> bool:
    """ツールが使う部品か（python フォルダのものは使う部品とする）"""
    try:
        rel = path.relative_to(python / SITE).as_posix()
    except ValueError:
        return True
    return used_name(rel)


def report(
    python: Path, outcome: Outcome, previous: bool = False
) -> tuple[int, object]:
    """終わるときの番号と、画面に出す文。previous は、前の導入があるか（止められて中止したときに、前の導入がそのままで
    あることを示す。初めての導入では示さない）"""
    if outcome.blocked:
        kept = Install.PREVIOUS_KEPT if previous else None
        return USED_BLOCKED, Join(
            "\n",
            (
                texts.sentences(
                    Install.USED_BLOCKED, kept, Install.RETRY_LATER, Install.TELL
                ),
                texts.bullets(label(python / SITE, p) for p in outcome.blocked),
            ),
        )
    if outcome.retries:
        seconds = max(1, round(outcome.seconds))
        return NONE_BLOCKED, Install.LOADED_AFTER_RETRY(
            count=outcome.retries, seconds=Install.ABOUT_SECONDS(count=seconds)
        )
    return NONE_BLOCKED, Install.ALL_LOADED


def start_parts(site: Path) -> list[Path]:
    """起動のときに確かめる部品：署名のない部品のうち、ツールが使うもの"""
    return [site / rel for rel in sorted(UNSIGNED_FILES) if used_name(rel)]


def check_at_start(
    say: Callable[[Msg], None],
    load: Callable[[Path], int] | None = None,
    *,
    wait: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    site: Path | None = None,
) -> Join | None:
    """ツールの起動のときに、署名のない部品のうちツールが使うものを読み込み、止められた部品を STARTUP_LIMIT 秒まで
    読み込み直す（読み込み直す前に、say に文を渡す）。上限まで止められたら、画面に出す文を返す。Windows でないときは
    確かめない。ない部品は、エラーの番号が 4551 でないので、止められたものとしない（開発の環境）"""
    if load is None:
        if sys.platform != "win32":
            return None
        load = windows_load
    site = site or Path(sysconfig.get_paths()["platlib"])
    outcome = check(
        start_parts(site), load, STARTUP_LIMIT, wait=wait, clock=clock, say=say
    )
    if not outcome.blocked:
        return None
    names = texts.names(label(site, p) for p in outcome.blocked)
    blocked = Common.START_BLOCKED(count=len(outcome.blocked), names=names)
    return texts.sentences(Common.RESTART_LATER, blocked, Install.TELL)


def policy_message(error: str) -> Join | None:
    """起動の準備の失敗の文が、アプリケーション制御に止められたものなら、画面に出す文を返す"""
    if not re.search(POLICY_PATTERN, error):
        return None
    name = re.search(r"importing ([\w.]+)", error)
    text = Install.POLICY_NAMED(name=name[1]) if name else Install.POLICY
    return texts.sentences(text, Install.TELL)


def main(argv: Sequence[str] | None = None) -> int:
    """引数 --previous は、前の導入があること（install.ps1 が渡す）"""
    no_error_dialogs()
    previous = "--previous" in (sys.argv[1:] if argv is None else argv)
    # 導入と同じ言語にする（install.ps1 が環境変数に入れる。Qt を読み込まないので、設定のファイルは読まない）
    i18n.set_language(i18n.choose_language(None))
    if sys.platform != "win32":
        print(render(Install.NOT_WINDOWS))
        return 0
    python = Path(sys.executable).parent
    outcome = check(
        parts(python),
        windows_load,
        INSTALL_LIMIT,
        say=lambda text: print(render(text), flush=True),
    )
    code, text = report(python, outcome, previous)
    print(render(text))
    return code


if __name__ == "__main__":
    sys.exit(main())
