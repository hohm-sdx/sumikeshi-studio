# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""コマンドラインから、画面を出さずに、ファイル（PDF・画像）を解析して墨消しした PDF を出力する

呼び方：python -I -m sumikeshi_studio.cli <入力のファイル・フォルダ> … --out <出力のフォルダ>。進み具合と結果は標準出力に、
処理を始められない理由は標準エラー出力に出す。確かめるべきページ（要確認・向き・様式不明・墨消しなし・処理できない）の
あるファイルも出力し、そのページを知らせる（人が出力した後に確かめる）。

Qt（PySide6）は読み込まない。設定のファイルは読むだけで、書かない。解析のプロセスと出力のスレッドは、画面と同じもの
（backend.Session・backend.Analyzer・backend.Exporter）を、主スレッドの小さいループ（Loop）で動かす。ファイルは1つずつ、
解析してから出力する（全ファイルを先に解析すると、全ページの作業画像をメモリに持つため）。引数の読み方・次に何をするか・終了の番号・出す文は cliflow が決め、このモジュールの Runner は、backend の合図を
受けて cliflow.Flow を呼ぶ。出す文を文にして出すのは、このモジュールの say・complain だけである。
"""

import queue
import signal
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from . import (
    backend,
    cliflow,
    crashlog,
    datadir,
    exportplan,
    folders,
    formstore,
    i18n,
    nativecheck,
    prefs,
    review,
    texts,
    version,
)
from .analysis import AnalysisJob
from .backend import Session
from .cliflow import EXIT_NOT_EXPORTED, EXIT_NOT_STARTED, EXIT_OK, EXIT_STOPPED, Flow
from .i18n import render
from .message import Join, Msg
from .review import Document

# Ctrl+C を受け取ったかを確かめる間隔（秒）。ループは、頼まれた関数を待つあいだも、この間隔で目を覚ます（Windows では、
# 待ちのあいだに Ctrl+C を受けても、待ちが中断されず、Python のシグナルの処理が動かないため）
STOP_CHECK = 0.2


def say(text: Msg | Join | str) -> None:
    """文を、標準出力に出す"""
    print(render(text), flush=True)


def complain(text: Msg | Join | str) -> None:
    """文を、標準エラー出力に出す"""
    print(render(text), file=sys.stderr, flush=True)


def stopped(count: int) -> int:
    """ファイルを開き終わる前に Ctrl+C で止めた：止めたことと終わりの行を出し、終了の番号を返す。count は処理しなかった
    ファイルの数"""
    for line in cliflow.stopped_lines(count):
        say(line)
    return EXIT_STOPPED


def stoppable_wait(stop: threading.Event) -> Callable[[float], None]:
    """秒数だけ待つ関数（部品の確認の読み込み直しの間に使う）。stop が立ったら（Ctrl+C）、待つのをやめる。STOP_CHECK 秒
    ずつ待って確かめる（Loop と同じ理由。Windows では、待ちのあいだに Ctrl+C を受けても、待ちが中断されないことがあるため）"""

    def wait(seconds: float) -> None:
        end = time.monotonic() + seconds
        while not stop.is_set() and (left := end - time.monotonic()) > 0:
            time.sleep(min(STOP_CHECK, left))

    return wait


class Loop:
    """コマンドラインの持ち主のスレッド（主スレッド）で、ほかのスレッドから頼まれた関数を、頼まれた順に動かす小さいループ

    owner（backend.Owner）の post は、どのスレッドからも呼べ、関数を列に入れる。run は、quit が呼ばれるまで、列の関数を
    動かす。check は、STOP_CHECK 秒ごとに呼ぶ（列が空でも、関数が続いても）。頼まれた関数と check が例外を出したときは、
    Qt のイベントループと同じく、例外を知らせて（sys.excepthook）続ける（ループの外に例外を出すと、Session.shutdown を
    呼ばずに終わり、解析のプロセスを終えないため）。

    スレッドの決まり：作るのと run・quit は、主スレッドから呼ぶ。
    """

    def __init__(self):
        self._queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self.owner = backend.Owner(self._queue.put)
        self._done = False

    def run(self, check: Callable[[], None]) -> None:
        checked = time.monotonic()
        while not self._done:
            try:
                fn = self._queue.get(timeout=STOP_CHECK)
            except queue.Empty:
                fn = None
            if fn is not None:
                self._call(fn)
            now = time.monotonic()
            if not self._done and now - checked >= STOP_CHECK:
                checked = now
                self._call(check)

    @staticmethod
    def _call(fn: Callable[[], None]) -> None:
        """fn を呼ぶ。例外は知らせて（sys.excepthook）、ループを止めない"""
        try:
            fn()
        except Exception:  # noqa: BLE001  1つの関数の誤りで、ループを止めない（Qt のイベントループと同じ）
            sys.excepthook(*sys.exc_info())

    def quit(self) -> None:
        self._done = True


class Runner:
    """進め方（cliflow.Flow）が頼む解析と出力を、Session の解析のプロセス・出力のスレッドで行い、その合図を Flow に渡す
    （cliflow.Port）。合図は、主スレッドの小さいループ（Loop）で受け取る"""

    def __init__(
        self,
        loop: Loop,
        session: Session,
        loaded: formstore.Loaded,
        targets: list[Document],
        names: dict[Document, Path],
        overwrite: bool,
        not_exported: int,
        stop: threading.Event | None = None,
    ):
        self.session = session
        self.flow = Flow(
            self, loaded.active, targets, names, overwrite, not_exported, stop
        )
        self.loop = loop

    def run(self) -> int:
        self.session.ready_changed.connect(self.prepared)
        self.session.analyzer.page_done.connect(self.page_done)
        say(texts.Common.PREPARING)
        self.session.start()
        self.loop.run(self.check_stop)
        self.session.shutdown()
        return self.flow.code if self.flow.code is not None else EXIT_NOT_STARTED

    # ---- 合図を受けて、Flow に渡す

    def prepared(self, error: Msg | Join | None) -> None:
        self.flow.prepared(error)

    def page_done(self, token, index: int, result, failure) -> None:
        self.flow.page_done(token, index, result, failure)

    def check_stop(self) -> None:
        self.flow.check_stop()

    def export_progress(self, _done: int, _total: int, _index: int, message) -> None:
        self.flow.export_progress(message)

    def file_done(self, doc: Document, out: Path, report, failure) -> None:
        self.flow.file_done(doc, out, report, failure)

    # ---- Flow が頼む操作（cliflow.Port）

    def say(self, text: Msg | Join) -> None:
        say(text)

    def complain(self, text: Msg | Join) -> None:
        complain(text)

    def submit(self, token: object, jobs: list[AnalysisJob]) -> None:
        self.session.analyzer.submit(token, jobs)

    def clear(self) -> None:
        self.session.analyzer.clear()

    def export(self, doc: Document, out: Path, replace: list[Path]) -> None:
        th = self.session.exporter([(doc, out)], replace)
        th.progress.connect(self.export_progress)
        th.file_done.connect(self.file_done)
        th.all_done.connect(lambda doc=doc: self.flow.release(doc))
        th.start()

    def quit(self) -> None:
        self.loop.quit()


def run(argv: list[str]) -> int:
    """コマンドラインの引数に従って、ファイルを墨消しした PDF を出力し、終了の番号を返す。異常終了の記録は開かない
    （main が開く）。Ctrl+C は、始めから受け付ける（様式を読む・部品を確かめる・ファイルを開く・解析のプロセスを準備する
    あいだも、区切りで止めて番号 3 にする）。終わったら、Ctrl+C の受け手を前のものに戻す"""
    stop = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        return start(argv, stop)
    finally:
        signal.signal(signal.SIGINT, previous)


def start(argv: list[str], stop: threading.Event) -> int:
    """run の中身：文の言語を決め、引数を読んで、ファイルを処理する（process）。stop は、Ctrl+C を受け取ったら立つ"""
    i18n.set_language(
        cliflow.language_arg(argv) or i18n.choose_language(prefs.saved_language())
    )
    if not argv:
        # 入力は必ず要るので、引数なしは渡し忘れとして使い方を出す。処理を始めていないので、--help の 0 でなく 2
        complain(cliflow.usage(datadir.install_kind()))
        return EXIT_NOT_STARTED
    try:
        args = cliflow.parse_args(argv)
        if args.help:
            say(cliflow.usage(datadir.install_kind()))
            return EXIT_OK
        cliflow.check_args(args)
    except cliflow.UsageError as e:
        complain(e.text)
        complain(texts.Cli.USAGE)
        return EXIT_NOT_STARTED
    return process(args, stop)


def process(args: cliflow.Args, stop: threading.Event) -> int:  # noqa: C901  処理を始めない条件ごとに、文を出して早く返す場合が5つと、Ctrl+C で止める場合が3つある
    """読んだ引数のファイルを処理する。stop は、Ctrl+C を受け取ったら立つ"""
    assert args.out is not None
    # 開くファイルの一覧は、様式を読む前に作る（ファイルはまだ開かない）。始める前に止めたときに、処理しなかったファイルの
    # 数を示すため
    inputs = folders.collect(args.inputs, args.depth)
    choice = (
        formstore.FolderChoice(args.forms, formstore.ORIGIN_USER)
        if args.forms is not None
        else prefs.forms_choice()
    )
    loaded = backend.load_forms(choice, prefs.forms_off())
    if stop.is_set():
        return stopped(len(inputs.files))
    if (text := loaded.blocking_text()) is not None:
        complain(text)
        return EXIT_NOT_STARTED
    if not loaded.active:
        complain(cliflow.no_forms_text(choice.path))
        return EXIT_NOT_STARTED
    # 起動のときの部品の確認（nativecheck.check_at_start）は、入力を開く前に済ませる。開く処理が、確かめる部品
    # （numpy・OpenCV・Pillow・PDFium）を読み込むため。読み込み直しを始めるときに、起動の画面の枠と同じ見出しと
    # 待つ時間の上限を、標準エラー出力に1行で出す。上限は設定のファイルから決めるが、確認を通ったことは書かない（設定の
    # ファイルは、画面のプロセスだけが書く。同じときに書くと、片方が書いた項目が消えるため）
    limit, _remember = prefs.part_check_plan()
    blocked = backend.check_parts(
        lambda text: complain(texts.sentences(text, nativecheck.wait_text(limit))),
        wait=stoppable_wait(stop),
        stop=stop.is_set,
        limit=limit,
        passed=backend.nobody,
    )
    if stop.is_set():
        return stopped(len(inputs.files))
    if blocked is not None:
        complain(
            texts.Common.FAILED_REASON(
                failed=texts.Common.PRELOAD_FAILED, error=blocked
            )
        )
        return EXIT_NOT_STARTED
    loop = Loop()
    session = Session(loop.owner, backend.checked)
    try:
        opened = review.open_inputs(
            inputs, session.engine, session.engine.label, cancelled=stop.is_set
        )
    except (ImportError, OSError) as e:
        # 開く処理が重いライブラリ（numpy・OpenCV・Pillow・PDFium）を読み込めないときは、画面の起動の準備の失敗と同じく
        # 扱う（Python の経過を出して 1 で終えると、一部を出力しなかったと読まれるため）
        crashlog.report_unexpected(e)
        complain(
            texts.Common.FAILED_REASON(
                failed=texts.Common.PRELOAD_FAILED,
                error=backend.preload_failure(e, limit),
            )
        )
        return EXIT_NOT_STARTED
    if opened is None:
        return stopped(len(inputs.files))
    docs, failed = opened.docs, opened.failed
    names = exportplan.output_names(docs, args.out)
    if exportplan.overwrites_input(docs, list(names.values())):
        complain(texts.Export.NO_OVERWRITE)
        return EXIT_NOT_STARTED
    say(cliflow.start_text(version.version_text(), docs, failed))
    for line in cliflow.skipped_lines(opened.skipped):
        say(line)
    say(cliflow.forms_line(choice.path, len(loaded.active)))
    if (text := cliflow.opened_text(failed, docs)) is not None:
        say(text)
    targets, skipped = cliflow.select_targets(docs, names, args.overwrite)
    for line in skipped:
        say(line)
    not_exported = len(failed) + len(docs) - len(targets)
    runner = Runner(
        loop, session, loaded, targets, names, args.overwrite, not_exported, stop
    )
    if not targets:
        runner.flow.finish(EXIT_NOT_EXPORTED)
        return EXIT_NOT_EXPORTED
    return runner.run()


def main() -> None:
    nativecheck.no_error_dialogs()
    # コンソールの文字コードに無い文字（⚠ など）で止まらないようにする（配布用パッケージの .bat は -X utf8 で UTF-8 にする）
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    crashlog.setup(crashlog.ROLE_COMMAND)
    sys.exit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
