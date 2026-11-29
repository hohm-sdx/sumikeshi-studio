# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""画面の裏で動かす処理：画面の持ち主のスレッド（screen_owner）、起動の準備、ファイルを開く処理、ファイルの出力、
様式のフォルダの読み書き。ページの解析は backend.Analyzer が行う

確認画面を先に出すため、重いライブラリを読み込むモジュール（imaging・export など）は、
このモジュールを読み込んだときではなく、裏で動く処理の中で読み込む。

各クラスの説明に、その関数を呼ぶスレッドの決まりを書く。「画面のスレッド」は、Qt のイベントループを動かすスレッド
（部品を作ったスレッド。コマンドラインでは主スレッド）を指す。画面のスレッドでつないだ受け手（画面のスレッドの部品の
メソッド、lambda など）は、裏のスレッドから出した合図も、画面のスレッドで受け取る（PySide6 で確かめた）。
"""

import threading
import time
from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, QObject, Qt, QThread, Signal

from . import (
    backend,
    crashlog,
    folders,
    formstore,
    ocr,
    review,
    texts,
)


class _ScreenPost(QObject):
    """画面のスレッドで関数を動かす post（backend.Owner）。合図を QueuedConnection でつなぐので、どのスレッドから
    頼んでも、関数は画面のスレッドのイベントループで、頼んだ処理が終わってから動く"""

    _run = Signal(object)

    def __init__(self):
        super().__init__()
        self._run.connect(self._call, Qt.ConnectionType.QueuedConnection)

    def post(self, fn: Callable[[], None]) -> None:
        self._run.emit(fn)

    def _call(self, fn: Callable[[], None]) -> None:
        fn()


_screen_owner: backend.Owner | None = None


def screen_owner() -> backend.Owner:
    """画面のスレッドを持ち主にする backend.Owner。画面のスレッドで初めて呼んだときに作り、プロセスが終わるまで
    使い回す（合図を受ける部品を、裏のスレッドで消さないため。Python の側の参照が裏のスレッドで消えると、部品がその
    スレッドで消えることがある）

    スレッドの決まり：初めは画面のスレッド（Qt のアプリケーションのスレッド）から呼ぶ。Qt のアプリケーションがないか、
    ほかのスレッドで初めて呼べば RuntimeError（Qt の部品は作ったスレッドに属するので、裏のスレッドで作ると、頼んだ
    関数がそのスレッドのイベントループに送られ、動かないため）。"""
    global _screen_owner
    if _screen_owner is None:
        app = QCoreApplication.instance()
        # プログラムの誤りを示す文で、利用者には出さないので、英語で書く
        if app is None:
            raise RuntimeError("screen_owner needs a Qt application")
        if QThread.currentThread() is not app.thread():
            raise RuntimeError(
                "screen_owner must be first called on the Qt application thread"
            )
        _screen_owner = backend.Owner(_ScreenPost().post)
    return _screen_owner


class FormsLoader(QObject):
    """様式のフォルダを裏のスレッドで読む

    共有フォルダにつながらないと、フォルダの一覧を読むのに数十秒かかることがあり、画面のスレッドで読むと
    そのあいだ画面が止まるため。画面を閉じるときに読み終わるのを待たないよう、デーモンのスレッドで読む。

    スレッドの決まり：start は画面のスレッドから呼ぶ。_run は、start を呼ぶたびに作るデーモンのスレッドで動き、done は
    そのスレッドから出す。
    """

    done = Signal(
        object, object
    )  # 読んだ様式のフォルダの決め方（FolderChoice）, Loaded

    def start(self, choice: formstore.FolderChoice, off: frozenset[str]) -> None:
        """様式を読み始める。off は、この端末で使わない様式の識別子"""
        threading.Thread(target=self._run, args=(choice, off), daemon=True).start()

    def _run(self, choice: formstore.FolderChoice, off: frozenset[str]) -> None:
        loaded = backend.load_forms(choice, off)
        try:
            self.done.emit(choice, loaded)
        except RuntimeError:  # 読み終わる前に画面を閉じ、受け取る部品がなくなった
            pass


class FileOpener(QObject):
    """選ばれたファイルとフォルダを裏のスレッドで開く（フォルダをたどり、ファイルを開いてページを数える）

    サブフォルダまで開くとファイルが増え、共有フォルダやクラウドストレージのファイルは開くのに時間がかかることが
    あり、画面のスレッドで開くとそのあいだ画面が止まるため。取り消せる。

    スレッドの決まり：start と cancel は画面のスレッドから呼ぶ。_run と _tell は、start で作るデーモンのスレッドで
    動き、progress と done はそのスレッドから出す。
    """

    # 進み具合：（数, 全体の数）。全体の数が負なら、フォルダをたどっている途中で、数はそれまでに見つけたファイルの数
    progress = Signal(int, int)
    done = Signal(object)  # review.Opened。取り消したら None
    # 進み具合を知らせる間隔（秒）。ファイルが多いとき、1件ごとに画面に知らせないため
    PROGRESS_SECONDS = 0.05

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._cancel = threading.Event()
        self._told = 0.0

    def start(
        self,
        selection: folders.Selection,
        depth: int | None,
        engine: ocr.Engine,
        engine_label: str,
    ) -> None:
        threading.Thread(
            target=self._run,
            args=(selection, depth, engine, engine_label),
            daemon=True,
        ).start()

    def cancel(self) -> None:
        self._cancel.set()

    def _tell(self, count: int, total: int, last: bool = False) -> None:
        now = time.monotonic()
        if last or now - self._told >= self.PROGRESS_SECONDS:
            self._told = now
            self.progress.emit(count, total)

    def _run(self, selection, depth, engine, engine_label) -> None:
        cancelled = self._cancel.is_set
        try:
            opened = None
            if selection.walk_to(depth, cancelled, lambda n: self._tell(n, -1)):
                inputs = selection.inputs(depth)
                opened = review.open_inputs(
                    inputs,
                    engine,
                    engine_label,
                    lambda n, total: self._tell(n, total, n == total),
                    cancelled,
                )
        # どんな失敗でも、開けなかった理由として画面に知らせる（知らせないと、画面が開く途中のまま止まる）
        except Exception as e:  # noqa: BLE001
            crashlog.report_unexpected(e)
            opened = review.Opened(failed=[texts.error_reason(e)])
        try:
            self.done.emit(opened)
        except RuntimeError:  # 開き終わる前に画面を閉じ、受け取る部品がなくなった
            pass
