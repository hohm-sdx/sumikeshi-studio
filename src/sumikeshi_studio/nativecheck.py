# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""アプリの部品（.pyd・.dll）を Windows が読み込めるかを、1つずつ確かめる

スマート アプリ コントロールや会社のアプリケーション制御は、署名がなく判定できない部品を、読み込むときに止める。
止められると、Python の import は「DLL load failed while importing …」の例外になり、どのファイルが止められたかが
分からない。アプリの起動のとき（画面は backend.Preloader、コマンドラインは cli）に、署名のない部品のうちアプリが使う
ものを1つずつ読み込み、止められた部品を読み込み直す（check_at_start）。インストールのときには確かめない（インストールの
スクリプトは、展開した実行ファイルを起動しないため）。一度通った部品にはスマート アプリ コントロールが判定の結果を保存
するが、その結果には期限があり、期限を過ぎた後の起動で判定し直されて止められることがあるため、起動のたびに
確かめる（期限があることは推測）。

読み込みは LoadLibraryExW の DONT_RESOLVE_DLL_REFERENCES で行う（その部品が使う DLL は読み込まず、初めの処理も
動かさない）。止められたかは、Windows のエラーの番号 4551（ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION）で見分ける。
この指定でも、スマート アプリ コントロールは判定する。

画面から起動したときは、画面のプロセスが、同梱の python.exe で別のプロセスとして確かめる（main。backend.PartCheckChild
が起動する）。同じプロセスの中で、読み込みがスマート アプリ コントロールの判定を待つあいだ、ほかのスレッドのスレッドの
開始と DLL の読み込みも待たされ、起動の画面が答えなくなるため。
判定の結果は部品のファイルと中身に保存され、別のプロセスで済ませた判定は、画面のプロセスにも効く。

使い方：python.exe -I -m sumikeshi_studio.nativecheck --limit <上限の秒>
止められた部品を読み込み直す前に、CHILD_RETRYING の行を標準出力に書く（文は画面の側で作る）。止められた部品がない（読み
込み直して通ったときを含む）なら CHILD_PASSED、上限まで止められたら CHILD_BLOCKED で終わる。止められた部品の名前などは、
異常終了の記録に書く。
"""

import ctypes
import re
import sys
import sysconfig
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .message import Msg
from .texts import Common

POLICY_BLOCKED = 4551  # ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION
# 別のプロセスの部品の確認（main）が、止められた部品を読み込み直す前に書く行と、終わるときの番号（Python が例外で終わった
# ときの 1 と分けるため、止められたときは 20）
CHILD_RETRYING = "sumikeshi-studio part check: retrying"
CHILD_PASSED, CHILD_BLOCKED = 0, 20
DONT_RESOLVE_DLL_REFERENCES = 0x1
# エラーのモード（SetErrorMode）の値：重大なエラーのダイアログを出さずに、呼んだ側にエラーを返す
SEM_FAILCRITICALERRORS = 0x1
# 止められた部品を読み込み直す間隔（秒）。スマート アプリ コントロールは、署名のない部品の判定が間に合わないと止め、
# 時間を空けて読み込み直すと通ることがある（同じ部品が、続けて何度も止められた後に通ることもある）
RETRY_INTERVAL = 10
# 起動のときの上限（秒。確認を始めたとき（すべての部品を初めて読み込む前）から数える）。この利用者が今のインストールの
# 部品の確認を通る前（FIRST_START_LIMIT）は長くする（新しく置いた部品は判定に時間がかかり、長く止められてから通る
# ことがあるため）。通った後（STARTUP_LIMIT）は、起動を長く待たせない
FIRST_START_LIMIT = 300
STARTUP_LIMIT = 60
# 部品の台帳（配布用パッケージのすべての .exe・.dll・.pyd。アプリのフォルダからの位置・入れたライブラリとバージョン・署名した
# 組織（署名がなければ NO_SIGNER）・アプリが使うか・SHA-256。tools/make_dist.py が、作るたびに実際の値と比べ、違えば作るのを
# 止める）。署名のない部品の一覧と、アプリが使わない部品の一覧は、この台帳から作る
PARTS_FILE = Path(__file__).with_name("parts.tsv")
PARTS_HEADER = ("path", "library", "signer", "used", "sha256")
NO_SIGNER = "-"
SITE_PREFIX = "python/Lib/site-packages/"


@dataclass(frozen=True)
class Part:
    """台帳の1行"""

    path: str  # アプリのフォルダからの位置（python/Lib/site-packages/… など）
    library: str  # 入れたライブラリとバージョン（python フォルダの Python は「Python 3.14.10」）
    signer: str  # 署名した組織。署名がなければ NO_SIGNER
    used: bool  # アプリが読み込むか（使わない部品は、起動のときの確認でも読み込まない）
    sha256: str


def read_parts(path: Path = PARTS_FILE) -> tuple[Part, ...]:
    """台帳を読む（1行目は列の名前。used は yes か no）"""
    lines = path.read_text("utf-8").splitlines()
    if tuple(lines[0].split("\t")) != PARTS_HEADER:
        raise ValueError(f"unexpected header of the parts ledger: {lines[0]!r}")
    parts = []
    for line in lines[1:]:
        place, library, signer, used, digest = line.split("\t")
        if used not in ("yes", "no"):
            raise ValueError(f"used must be yes or no in the parts ledger: {line!r}")
        parts.append(Part(place, library, signer, used == "yes", digest))
    return tuple(parts)


def format_parts(parts) -> str:
    """台帳の文（位置の順。read_parts で読める形）"""
    rows = sorted(parts, key=lambda p: p.path)
    lines = ["\t".join(PARTS_HEADER)] + [
        "\t".join((p.path, p.library, p.signer, "yes" if p.used else "no", p.sha256))
        for p in rows
    ]
    return "\n".join(lines) + "\n"


def part_key(rel: str) -> str:
    """部品を見分ける名前：フォルダと、ファイルの名前の最初の「.」の前（Windows の .pyd と Linux の .so の拡張モジュールが
    同じ名前になる）。*.libs のフォルダの DLL は、名前の後ろの「-<16進>」（Linux では2つ続くことがある）も除く（作るたびに
    変わる中身の印のため）"""
    place = PurePosixPath(rel)
    stem = place.name.split(".", 1)[0]
    if place.parent.name.endswith(".libs"):
        stem = re.sub(r"(-[0-9a-f]{6,})+$", "", stem)
    return (place.parent / stem).as_posix()


PARTS = read_parts()
# 署名のない部品（site-packages からの位置）と、アプリが使わない部品の名前（part_key）
UNSIGNED_FILES = frozenset(
    p.path.removeprefix(SITE_PREFIX) for p in PARTS if p.signer == NO_SIGNER
)
NOT_USED_KEYS = frozenset(
    part_key(p.path.removeprefix(SITE_PREFIX)) for p in PARTS if not p.used
)
# 止められたことを示す文を判別する正規表現（日本語の Windows の文と、英語の Windows の文）
POLICY_PATTERN = r"4551|アプリケーション制御|Application Control"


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


def never() -> bool:
    return False


def blocked_parts(
    paths: Sequence[Path], load: Callable[[Path], int], stop: Callable[[], bool] = never
) -> list[Path]:
    """止められた部品（エラーの番号が 4551 のもの）。ほかの理由で読み込めないものは、ここでは扱わない。stop が真に
    なったら、残りの部品を読み込まずに、それまでに止められた部品を返す"""
    blocked = []
    for path in paths:
        if stop():
            break
        if load(path) == POLICY_BLOCKED:
            blocked.append(path)
    return blocked


def first_load(
    paths: Sequence[Path], load: Callable[[Path], int], stop: Callable[[], bool] = never
) -> tuple[list[Path], tuple[tuple[Path, int], ...]]:
    """部品を1回ずつ読み込み、止められた部品（4551）と、ほかのエラーの番号で読み込めなかった部品とその番号に分ける。
    stop が真になったら、残りの部品を読み込まない"""
    blocked, failed = [], []
    for path in paths:
        if stop():
            break
        code = load(path)
        if code == POLICY_BLOCKED:
            blocked.append(path)
        elif code != 0:
            failed.append((path, code))
    return blocked, tuple(failed)


@dataclass(frozen=True)
class Outcome:
    """部品を確かめた結果：上限まで読み込み直しても止められた部品・読み込み直した回数・確認を始めてから（すべての部品を
    初めて読み込む前から）確認が終わるまでの秒数・1回目に 4551 のほかのエラーの番号で読み込めなかった部品とその番号
    （止められたものとせず、通ったとみなす。開発の環境では、ない部品が 126 になるため）"""

    blocked: list[Path]
    retries: int
    seconds: float
    failed: tuple[tuple[Path, int], ...] = ()


def check(
    paths: Sequence[Path],
    load: Callable[[Path], int],
    limit: float,
    *,
    wait: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    say: Callable[[Msg], None] = lambda text: None,
    stop: Callable[[], bool] = never,
    before_retry: Callable[[list[Path], int, float], None] = lambda *_: None,
) -> Outcome:
    """部品 paths を1回ずつ読み込み、止められた部品だけを読み込み直す。1回目は待たずに、2回目からは、前の読み込み直しが
    終わってから RETRY_INTERVAL 秒待って読み込み直す。上限 limit 秒は、確認を始めたとき（すべての部品を初めて読み込む前）
    から数える。1回目の読み込み直しは、止められた部品があれば必ず行う。2回目からは、待った後に始める時刻が上限を過ぎるなら、
    待たずにやめる。1回目の読み込み直しの前に、確かめていることを示す文（Common.PARTS_CHECKING）を say に1回だけ渡す。
    stop が真になったら（コマンドラインの Ctrl+C）、
    読み込みと読み込み直しをやめて返す（そのときの結果は使わない。wait も、stop が真になったら待つのをやめるものを渡す）。
    読み込み直す回の前に、before_retry に、止められたままの部品と、その回の番号と、確認を始めてからの秒数を渡す"""
    start = clock()
    stuck, failed = first_load(paths, load, stop)
    retries = 0
    while stuck and not stop():
        if retries:
            if clock() - start + RETRY_INTERVAL > limit:
                break
            wait(RETRY_INTERVAL)
            if stop():
                break
        retries += 1
        if retries == 1:
            say(Common.PARTS_CHECKING)
        before_retry(stuck, retries, clock() - start)
        stuck = blocked_parts(stuck, load, stop)
    return Outcome(stuck, retries, clock() - start, failed)


def part_name(site: Path, path: Path) -> str:
    """記録に書く部品の名前：site-packages からの位置（site-packages の外のものは、ファイルの名前）"""
    try:
        return path.relative_to(site).as_posix()
    except ValueError:
        return path.name


def used_name(rel: str) -> bool:
    """site-packages からのパス rel の部品を、アプリが使うか（台帳で使わないとした部品と、名前（part_key）が同じでなければ
    使う部品とする。Linux の拡張モジュールの名前でも見分けられる）"""
    return part_key(rel) not in NOT_USED_KEYS


def start_parts(site: Path) -> list[Path]:
    """起動のときに確かめる部品：署名のない部品のうち、アプリが使うもの"""
    return [site / rel for rel in sorted(UNSIGNED_FILES) if used_name(rel)]


def check_at_start(
    say: Callable[[Msg], None],
    load: Callable[[Path], int] | None = None,
    *,
    wait: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    site: Path | None = None,
    record: Callable[[str], None] = lambda text: None,
    stop: Callable[[], bool] = never,
    limit: float = STARTUP_LIMIT,
    passed: Callable[[], None] = lambda: None,
) -> Msg | None:
    """アプリの起動のときに、署名のない部品のうちアプリが使うものを読み込み、止められた部品を limit 秒まで読み込み直す
    （1回目の読み込み直しの前に、say に文を渡す）。止められた部品がなくなったら passed を呼ぶ。読み込み直す回の前に、
    止められたままの部品が前の回と変われば、record（異常終了の記録）に1行で書く。上限まで止められたら、
    止められた部品を record に1行で書き、画面に出す文（blocked_text。部品の名前は入れない）を返す。Windows でないときは確かめない。ない部品は、
    エラーの番号が 4551 でないので、止められたものとしない（開発の環境）。4551 のほかの番号で読み込めなかった部品は、
    通ったとみなし、部品と番号を record に1行ずつ書く（後で原因を調べられるように）。stop が真になったら
    （コマンドラインの Ctrl+C）、確かめるのをやめて None を返す（止めたことは呼んだ側が示す。passed も呼ばない）"""
    if load is None:
        if sys.platform != "win32":
            return None
        load = windows_load
    site = site or Path(sysconfig.get_paths()["platlib"])
    last: list[list[str]] = [[]]

    def note(stuck: list[Path], retry: int, seconds: float) -> None:
        # 上限に余裕を足した秒で止められると、終わりの行を書けないので、回ごとに書く（変わったときだけ）
        names = sorted(part_name(site, p) for p in stuck)
        if names != last[0]:
            last[0] = names
            record(
                f"part check: still blocked before retry {retry} ({seconds:.0f} s, limit {limit:.0f} s): "
                + ", ".join(names)
            )

    outcome = check(
        start_parts(site),
        load,
        limit,
        wait=wait,
        clock=clock,
        say=say,
        stop=stop,
        before_retry=note,
    )
    if stop():
        return None
    for path, code in outcome.failed:
        record(
            f"part check: {part_name(site, path)} could not be loaded (Windows error {code});"
            " not counted as blocked"
        )
    if not outcome.blocked:
        passed()
        return None
    record(
        f"part check: blocked by application control after {outcome.retries} retries"
        f" ({outcome.seconds:.0f} s, limit {limit:.0f} s): "
        + ", ".join(part_name(site, p) for p in outcome.blocked)
    )
    return blocked_text(limit)


def blocked_text(limit: float) -> Msg:
    """上限まで止められたときの文。上限が FIRST_START_LIMIT 以上なら、この利用者が今のインストールの部品の確認をまだ
    通っていない起動（数分たってから起動し直すよう伝える）、そうでなければ、一度通った後の起動の文"""
    if limit >= FIRST_START_LIMIT:
        return Common.PARTS_BLOCKED_FIRST
    return Common.PARTS_BLOCKED_AGAIN


def wait_text(limit: float) -> Msg:
    """確かめているあいだの、待つ時間の上限の文（limit は上限の秒。分にして示す）"""
    return Common.PARTS_WAIT(count=max(1, round(limit / 60)))


def is_blocked(text: object) -> bool:
    """起動の準備の失敗の文が、部品を止められたときの文か（起動の画面は、別のメッセージの窓を出さずに、中央の枠に出す）"""
    return text in (Common.PARTS_BLOCKED_FIRST, Common.PARTS_BLOCKED_AGAIN)


def policy_message(error: str, limit: float = STARTUP_LIMIT) -> Msg | None:
    """起動の準備の失敗の文が、アプリケーション制御に止められたものなら、画面に出す文（blocked_text）を返す。部品の
    名前と失敗の文は画面に出さない（呼んだ側が異常終了の記録に書く）"""
    if not re.search(POLICY_PATTERN, error):
        return None
    return blocked_text(limit)


def child_command(limit: float, executable: str | None = None) -> list[str]:
    """画面のプロセスが起動する、別のプロセスの部品の確認（main）のコマンド。動かすのは、画面の Python（pythonw.exe）と
    同じフォルダの python.exe（標準出力の行を返すため）。limit は上限の秒。executable は画面の Python（省くと、この
    プロセスの Python）。-X utf8 は、出力（Python の経過など）を UTF-8 で書かせるため（画面のプロセスは UTF-8 として読む。
    付けないと、Windows ではパイプに ANSI のコード ページで書く）"""
    python = Path(executable or sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    return [
        str(python),
        "-I",
        "-X",
        "utf8",
        "-m",
        "sumikeshi_studio.nativecheck",
        "--limit",
        f"{limit:g}",
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """別のプロセスの部品の確認の入口（child_command）。引数 --limit は上限の秒（画面の側が prefs.part_check_plan で決める）。
    読み込み直す前に CHILD_RETRYING の行を書き、通ったら CHILD_PASSED、上限まで止められたら CHILD_BLOCKED で終わる。
    引数が正しくなければ 2 で終わる（画面の側は、画面のプロセスで確かめ直す）"""
    no_error_dialogs()
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        limit = float(args[args.index("--limit") + 1])
    except ValueError, IndexError:
        print(
            "usage: python -I -m sumikeshi_studio.nativecheck --limit <seconds>",
            file=sys.stderr,
        )
        return 2
    from . import crashlog  # 異常終了の記録は、このプロセスの入口でだけ使う

    crashlog.setup(crashlog.ROLE_PART_CHECK)
    blocked = check_at_start(
        lambda text: print(CHILD_RETRYING, flush=True),
        record=crashlog.write,
        limit=limit,
    )
    code = CHILD_PASSED if blocked is None else CHILD_BLOCKED
    crashlog.write(
        f"part check in a separate process: {'passed' if blocked is None else 'blocked'} (exit code {code})"
    )
    crashlog.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
