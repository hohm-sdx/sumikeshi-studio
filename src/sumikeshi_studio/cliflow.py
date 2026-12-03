# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""コマンドラインからの出力の判断：引数を読み、開いたファイルを1つずつ解析して出力するときに、次に何をするか、終了の
番号、出す文を決める（画面の presenter と同じ役目）

Qt を読み込まない。解析と出力は、頼む先（Port。cli.Runner が、Qt の部品で行う）に頼み、その結果を受け取るメソッドで次を
決める。そのため、Qt のイベントループなしで確かめられる。出す文は文にせず、文の型（message.Msg・Join）を Port の
say・complain に渡す（文にして出すのは cli）。
"""

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import datadir, exportlog, exportplan, formstore, review, wording, worklog
from .analysis import AnalysisJob
from .i18n import LANGUAGES
from .message import Join, Msg
from .review import Document, FailureKind
from .texts import Cli, Common, Export, Open

# 終了の番号
EXIT_OK = 0  # 開いたすべてのファイルを出力した（確かめるべきページがあっても 0）
EXIT_NOT_EXPORTED = 1  # 出力しなかったファイルがある
EXIT_NOT_STARTED = 2  # どのファイルも処理しなかった（引数の誤り、様式、起動の準備）
EXIT_STOPPED = 3  # Ctrl+C で途中で止めた
# 使い方に出す、コマンドラインの入口の名前（配布用パッケージの .bat と、パッケージのアプリの実行の別名）
PROGRAM = "sumikeshi-cli.bat"
PACKAGED_PROGRAM = "sumikeshi-cli"


def usage(kind: str | None) -> Msg:
    """使い方の文（kind は導入の種類。datadir.install_kind）。入口の名前は、パッケージのアプリでは実行の別名、ほかは
    配布用パッケージの .bat"""
    return Cli.HELP(program=PACKAGED_PROGRAM if kind == datadir.PACKAGED else PROGRAM)


def check_pages(doc: Document) -> list[tuple[Msg, list[int]]]:
    """確かめるべきページ：種類（ラベルの文の定義）と、そのページ（1始まり）の組。ページのない種類は除く

    種類の決め方は、墨消しの画面の一覧のラベル（reviewpresenter.page_parts）と同じ review の関数で、ラベルの文も同じ。
    1つのページが2つ以上の種類に入ることがある（様式不明のページは、要確認と墨消しなしにも入る）。
    """
    kinds = [
        (Common.REVIEW_LABEL, review.review_pages(doc.pages)),
        (Common.ORIENTATION_LABEL, review.orientation_pages(doc.pages)),
        (Common.UNKNOWN_FORM, review.unknown_pages(doc.pages)),
        (Common.NO_MASK_LABEL, review.no_mask_pages(doc)),
        (Common.FAILED_LABEL, review.failed_pages(doc)),
    ]
    return [(label, pages) for label, pages in kinds if pages]


# ---------------------------------------------------------------- 引数


class UsageError(Exception):
    """引数の誤り（理由の文の型 text を持つ）"""

    def __init__(self, text: Msg):
        super().__init__(text)
        self.text = text


@dataclass
class Args:
    inputs: list[Path] = field(default_factory=list)
    out: Path | None = None
    overwrite: bool = False
    forms: Path | None = None
    language: str | None = None
    help: bool = False
    depth: int | None = 0  # フォルダを開く深さ（None はすべて）
    recursive: bool = False
    depth_given: bool = False


def language_arg(argv: list[str]) -> str | None:
    """引数の --language の値（ja・en でなければ None）。引数の誤りの文もその言語で出すため、ほかの引数より先に読む"""
    for i, a in enumerate(argv):
        if a.startswith("--language="):
            value = a.partition("=")[2]
        elif a == "--language" and i + 1 < len(argv):
            value = argv[i + 1]
        else:
            continue
        return value if value in LANGUAGES else None
    return None


def parse_args(argv: list[str]) -> Args:  # noqa: C901, PLR0912  オプションの書き方が9つあり、値も検査する
    """引数を読む。誤りは UsageError（argparse は英語の文を出すので使わない）

    パスは、画面と同じく絶対パスにする。作業ログに相対パスのまま書くと、「=」で始まるファイル名が値の先頭に来て、
    表計算のソフトで開いたときに式として扱われるおそれがあるため。
    """
    args = Args()
    i = 0
    while i < len(argv):
        a = argv[i]
        name, eq, value = a.partition("=") if a.startswith("--") else (a, "", "")
        if a in ("-h", "--help"):
            args.help = True
        elif a == "--overwrite":
            args.overwrite = True
        elif a == "--recursive":
            args.recursive = True
        elif name in ("--out", "-o", "--forms", "--language", "--depth"):
            if not eq:
                i += 1
                if i >= len(argv):
                    raise UsageError(Cli.NEED_VALUE(option=name))
                value = argv[i]
            if not value:
                raise UsageError(Cli.NEED_VALUE(option=name))
            if name == "--forms":
                args.forms = Path(value).resolve()
            elif name == "--language":
                if value not in LANGUAGES:
                    raise UsageError(Cli.BAD_LANGUAGE)
                args.language = value
            elif name == "--depth":
                if not (value.isascii() and value.isdigit()):
                    raise UsageError(Cli.BAD_DEPTH)
                args.depth, args.depth_given = int(value), True
            else:
                args.out = Path(value).resolve()
        elif a.startswith("-") and a != "-":
            raise UsageError(Cli.UNKNOWN_OPTION(arg=a))
        else:
            args.inputs.append(Path(a).resolve())
        i += 1
    if args.recursive:
        if args.depth_given:
            raise UsageError(Cli.DEPTH_AND_RECURSIVE)
        args.depth = None
    return args


def check_args(args: Args) -> None:
    """処理を始める前に確かめる引数（入力・出力先のフォルダ）。誤りは UsageError"""
    if not args.inputs:
        raise UsageError(Cli.NEED_INPUT)
    if args.out is None:
        raise UsageError(Cli.NEED_OUT)
    if not args.out.is_dir():
        raise UsageError(Cli.OUT_MISSING(folder=args.out))


# ---------------------------------------------------------------- 処理を始める前の文


def start_text(version: str, docs: list[Document], failed: list) -> Msg:
    """処理を始めるときの1行目（アプリの名前とバージョン、開いたファイルと開けなかったファイルの数、全ページの数）"""
    pages = f"{sum(len(d.pages) for d in docs):,}"
    count = len(docs) + len(failed)
    return Cli.START(name=Common.APP_NAME, version=version, count=count, pages=pages)


def forms_line(folder: Path, count: int) -> Msg:
    """使う様式のフォルダと、使う様式の数の行"""
    return Cli.FORMS_LINE(folder=folder, count=count)


def no_forms_text(folder: Path) -> Msg:
    """使う様式が1つもないため、処理を始めないときの文"""
    return Cli.NO_FORMS(folder=folder)


def skipped_lines(names: list[str]) -> list[Msg]:
    """除いた墨消し済みのPDF の説明と、その名前の行（除いたものがなければ空。件数が多くても、記録として残すため
    すべて出す）"""
    if not names:
        return []
    return [
        Open.SKIPPED_NOTE(count=len(names)),
        *(Cli.PROGRESS(message=n) for n in names),
    ]


def opened_text(failed: list, docs: list[Document]) -> Msg | Join | None:
    """開けなかったファイルの文。開けなかったファイルがなく、開けたファイルもなければ、開けるファイルがなかったことの
    文。どちらでもなければ None"""
    if failed:
        return wording.open_failure_text(failed, bool(docs))
    if not docs:
        return Open.NO_FILES
    return None


def select_targets(
    docs: list[Document], names: dict[Document, Path], overwrite: bool
) -> tuple[list[Document], list[Msg]]:
    """処理するファイルと、処理しないファイルの文（出力先のパスが長すぎる、出力先に同じ名前のファイルがある
    （--overwrite がないとき））"""
    targets, skipped = [], []
    for d in docs:
        if exportplan.path_too_long(names[d]):
            reason = Cli.TOO_LONG(out=names[d])
        elif not overwrite and names[d].exists():
            reason = Cli.EXISTS(out=names[d])
        else:
            targets.append(d)
            continue
        skipped.append(Cli.NOT_EXPORTED(name=d.label, reason=reason))
    return targets, skipped


# ---------------------------------------------------------------- 開いたファイルを1つずつ解析して出力する


def summary_lines(done: int, failed: int, check: int) -> list[Msg]:
    """終わりに出す行：出力したファイル・出力しなかったファイル・確かめるべきページのあるファイルの数と、作業ログの場所"""
    return [
        Cli.SUMMARY(done=done, failed=failed, check=check),
        Export.LOG_PATH(file=worklog.shown_log_dir() / worklog.LOG_NAME),
    ]


def stopped_lines(count: int) -> list[Msg]:
    """ファイルを開き終わる前に Ctrl+C で止めたときの行（Flow.stopped と同じ並び。どのファイルも出力せず、出力しないと
    決めたファイルもない）。count は処理しなかったファイルの数"""
    return [Cli.STOPPED(count=count), *summary_lines(0, 0, 0)]


class Port(Protocol):
    """Flow が頼む、解析と出力の操作と、文を出す操作"""

    def say(self, text: Msg | Join) -> None:
        """文を標準出力に出す"""

    def complain(self, text: Msg | Join) -> None:
        """文を標準エラー出力に出す"""

    def submit(self, token: object, jobs: list[AnalysisJob]) -> None:
        """ページの解析を頼む（結果は Flow.page_done に渡す）"""

    def clear(self) -> None:
        """待っている解析の依頼を取り消す"""

    def export(self, doc: Document, out: Path, replace: list[Path]) -> None:
        """1ファイルの出力を始める（進み具合は Flow.export_progress、結果は Flow.file_done、終わりは Flow.release に
        渡す）。replace は、置き換えてよい出力先"""

    def quit(self) -> None:
        """待つのをやめる（Flow が終了の番号を決めた）"""


class Flow:
    """開いたファイルを1つずつ解析して出力する進め方"""

    def __init__(
        self,
        port: Port,
        forms: tuple[formstore.FormSpec, ...],
        targets: list[Document],
        names: dict[Document, Path],
        overwrite: bool,
        not_exported: int,
        stop: threading.Event | None = None,
    ):
        self.port = port
        self.forms = forms  # 解析に使う様式
        self.targets = targets
        self.names = names
        self.overwrite = overwrite
        self.not_exported = not_exported  # 出力しなかったファイルの数（開けない・出力先に同じ名前 を含む）
        self.exported = 0
        self.check_files = 0  # 確かめるべきページのあるファイルの数
        self.index = 0  # 処理しているファイル（targets の番号）
        self.done = 0  # そのファイルの解析が終わったページの数
        self.token: object | None = None
        self.exporting = False
        self.ready = False  # 解析のプロセスの準備が終わった（prepared を受け取った）
        # Ctrl+C を受け取ったか（cli がシグナルの受け手で立てる。準備の前の区切りでも、同じものを確かめる）
        self.stop = stop or threading.Event()
        self.code: int | None = None

    @property
    def stop_requested(self) -> bool:
        return self.stop.is_set()

    def request_stop(self) -> None:
        """Ctrl+C を受け取った（止めるのは check_stop・prepared と、次のファイルに進むとき）"""
        self.stop.set()

    def prepared(self, error: Msg | Join | None) -> None:
        self.ready = True
        # Ctrl+C は解析のプロセスにも届き、立ち上げの途中で終わらせることがある。その失敗より、止めたことを示す
        if self.stop_requested:
            self.stopped()
            return
        if error is not None:
            failed = Common.FAILED_REASON(failed=Common.PRELOAD_FAILED, error=error)
            self.port.complain(failed)
            self.finish(EXIT_NOT_STARTED, summary=False)
            return
        self.next_doc()

    def next_doc(self) -> None:
        if self.stop_requested:
            self.stopped()
            return
        if self.index >= len(self.targets):
            self.finish(EXIT_OK if self.not_exported == 0 else EXIT_NOT_EXPORTED)
            return
        doc = self.targets[self.index]
        self.port.say(
            Cli.FILE_HEAD(
                index=self.index + 1,
                total=len(self.targets),
                name=doc.label,
                count=len(doc.pages),
            )
        )
        self.token, self.done = object(), 0
        self.port.submit(
            self.token,
            [
                AnalysisJob(i, st.source, None, doc.engine, self.forms)
                for i, st in enumerate(doc.pages)
            ],
        )

    def page_done(self, token, index: int, result, failure) -> None:
        if token is not self.token:
            return
        doc = self.targets[self.index]
        st = doc.pages[index]
        st.source = review.with_result_dpi(st.source, result)
        # 作業画像は持たない（出力は元のファイルから描き直し、作業画像は高さ・幅だけを使う。1つのファイルのページが
        # 多くても、メモリが増え続けないように）
        st.result = (
            result.without_work().sharing(self.forms) if result is not None else None
        )
        st.failure = failure
        self.done += 1
        line = Cli.NOT_ANALYZED if st.error is not None else Cli.ANALYZED
        self.port.say(line(number=index + 1, done=self.done, pages=len(doc.pages)))
        if self.done < len(doc.pages):
            return
        self.token = None
        if self.stop_requested:
            self.stopped()
            return
        # 解析中に解析のプロセスが異常終了したページは、墨消しせずに入れるためにページを描くと、また終了するので、そのファイルは
        # 出力を試さない
        crashed = [
            st.number + 1
            for st in doc.pages
            if st.failure is not None and st.failure.kind == FailureKind.CRASHED
        ]
        if crashed:
            self.not_exported += 1
            reason = Cli.CRASHED_PAGES(pages=wording.page_ranges(crashed))
            self.port.say(Cli.NOT_EXPORTED(name=doc.label, reason=reason))
            self.release(doc)
            return
        self.export(doc)

    def export(self, doc: Document) -> None:
        out = self.names[doc]
        if (
            not self.overwrite and out.exists()
        ):  # 解析のあいだに、出力先に同じ名前のファイルができた
            self.not_exported += 1
            reason = Cli.EXISTS(out=out)
            self.port.say(Cli.NOT_EXPORTED(name=doc.label, reason=reason))
            self.release(doc)
            return
        # --overwrite がなければ、出力の途中で出力先にできた同じ名前のファイルも置き換えない
        self.exporting = True
        self.port.export(doc, out, [out] if self.overwrite else [])

    def export_progress(self, message: Msg) -> None:
        """出力の進み具合（export が出す、そのファイルの進み具合の文）"""
        self.port.say(Cli.PROGRESS(message=message))

    def file_done(self, doc: Document, out: Path, report, failure) -> None:
        if report is None:
            self.not_exported += 1
            self.port.say(Cli.PROGRESS(message=wording.failure_text(doc, failure.text)))
            return
        log_error = exportlog.write_worklog(doc, out, report)
        self.exported += 1
        # 出力先のフォルダからの相対パス（画面の結果のダイアログと同じ）
        self.port.say(Cli.EXPORTED(out=str(doc.folder / out.name), count=report.masked))
        if checks := check_pages(doc):
            self.check_files += 1
            self.port.say(Cli.CHECK_HEAD)
            for label, pages in checks:
                ranges = wording.page_ranges(pages)
                if label is Common.FAILED_LABEL:
                    self.port.say(Cli.FAILED_LINE(label=label, pages=ranges))
                    for st in doc.kept:
                        if st.error is not None:
                            reason = Cli.PAGE_FAILED_REASON(
                                number=st.number + 1, error=st.error
                            )
                            self.port.say(reason)
                else:
                    self.port.say(Cli.CHECK_LINE(label=label, pages=ranges))
        if log_error is not None:
            self.port.say(Export.LOG_FAILED(error=log_error, file=worklog.LOG_NAME))

    def release(self, doc: Document) -> None:
        """1ファイルを終えた。作業画像を手放し、次のファイルに進む"""
        self.exporting = False
        for st in doc.pages:
            st.result = None
        self.index += 1
        self.next_doc()

    def check_stop(self) -> None:
        """Ctrl+C を受け取っていたら、解析のプロセスの準備のあいだは準備を待たずに、解析中のファイルはそこで止める
        （出力中なら、出力の終わりを待つ）"""
        if not self.stop_requested or self.exporting:
            return
        if not self.ready:
            self.stopped()
        elif self.token is not None:
            self.port.clear()
            self.token = None
            self.stopped()

    def stopped(self) -> None:
        if self.code is not None:
            return
        self.port.say(Cli.STOPPED(count=len(self.targets) - self.index))
        self.finish(EXIT_STOPPED)

    def finish(self, code: int, summary: bool = True) -> None:
        if self.code is not None:
            return
        self.code = code
        if summary:
            for line in summary_lines(
                self.exported, self.not_exported, self.check_files
            ):
                self.port.say(line)
        self.port.quit()
