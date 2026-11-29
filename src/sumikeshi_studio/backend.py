# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""解析と出力を進める部品（Qt なし）：解析のプロセスへの依頼（Analyzer）、解析のプロセスの数と作り方、失敗の文、
様式のフォルダの読み込み、起動の準備の失敗の文

画面（workers・app など）とコマンドライン（cli）が使う。Qt を使わない。裏のスレッドで起きたこと（解析のプロセスの処理の
終わりなど）は、持ち主のスレッド（画面のスレッド。コマンドラインでは主スレッド）に Owner.post で渡してから扱い、受け手には
Notice で知らせる。画面の Owner.post は Qt の合図を通るので、画面の部品は画面のスレッドでだけ触られる。

ページの解析は、別のプロセス（解析のプロセス）で行う。同じプロセスのスレッドで解析すると、画面が止まることが
あるため（PDF のライブラリが PyMuPDF だったときに測ると、ページを画像にするあいだ GIL を持ったままになり、画面が
1ページにつき約0.15〜0.25秒止まった）。CPU とメモリに余裕があれば、解析のプロセスを2つにして、2ページを同時に
解析する。
"""

import multiprocessing
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import CancelledError, Executor, Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import partial
from pathlib import Path

from . import analysis, crashlog, formstore, nativecheck, ocr, texts
from .analysis import AnalysisJob
from .dispatch import CallPlan, CrashPlan, Dispatcher, Ledger, SendCall, Shrink
from .message import Join, Msg, TextError
from .review import Document, Failure, FailureKind
from .texts import Common

# 解析のプロセスを2つにする条件。解析のプロセス1つのメモリは約0.5GB（1つ増やしたときの空きメモリの減りは、論理 CPU 8・
# メモリ 8GB の環境で約0.2〜0.3GB）なので、空きメモリの少ない PC では1つにする。起動したときの空きが 2GB 以上あれば、
# 2つにしても、メモリが少ない状態に切り替える境目（workcache.LOW_MEMORY）までは余裕が残る見込み。8コアの環境では、
# 20ページの解析が約3割短くなった
TWO_PROCESSES_MIN_CPUS = 4
TWO_PROCESSES_MIN_AVAILABLE = 2 * 1024**3  # 起動したときの空きメモリ（バイト）
# 解析のプロセスの数を指定する環境変数（Windows で1つと2つを比べるためのもの）
ENV_PROCESSES = "SUMIKESHI_STUDIO_ANALYSIS_PROCESSES"
# 出力の墨消しを出すときに解析のプロセスが終わっていたら、画面のスレッドが作り直すのを待つ時間（秒）。作り直しは、
# 画面のスレッドで、終わったことが知らされた直後に行う
RESTART_WAIT = 30.0


class AnalysisError(TextError):
    """解析のプロセスを起動できなかった・途中で終わった（Analyzer.call の callback に渡す例外。画面に出す文を持つ）"""


class NotRestarted(Exception):
    """出力の墨消しを出すときに解析のプロセスが終わっていて、作り直されなかった（解析のプロセスを止めた、作り直しに
    失敗した）。出力のスレッド（Analyzer._replacement）で出し、Exporter.run が受け取る"""


def process_count() -> int:
    """解析のプロセスの数：論理 CPU が4つ以上で、空きメモリが2GB以上なら2つ、そうでなければ1つ"""
    if value := os.environ.get(ENV_PROCESSES, "").strip():
        try:
            return max(1, int(value))
        except ValueError:
            pass
    import psutil

    cpus = os.cpu_count() or 1
    available = psutil.virtual_memory().available
    if cpus >= TWO_PROCESSES_MIN_CPUS and available >= TWO_PROCESSES_MIN_AVAILABLE:
        return 2
    return 1


def new_executor(processes: int) -> Executor:
    """解析のプロセスを processes 個持つ executor を作る（テストでは、スレッドで動くものに置き換える）

    OCR のスレッドの数（CPU の4分の3）は、解析のプロセスで分ける（8コアで2つなら3ずつ）。
    """
    return ProcessPoolExecutor(
        processes,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=analysis.configure,
        initargs=(max(2, ocr.THREADS // processes),),
    )


def failure_of(e: BaseException) -> Failure:
    """解析と出力で受けた、種類をほかで決めていない例外 e の失敗。文を持つ例外は、その文にする。ほかの例外（想定外の
    例外）は、汎用の文にし、経過を記録に残す（解析のプロセスでの経過も含まれる）"""
    # imaging は重いライブラリを読み込むが、失敗が届くときには、起動の準備で読み込み済み
    from .imaging import InputError

    crashlog.report_unexpected(e)
    kind = FailureKind.INPUT if isinstance(e, InputError) else FailureKind.OTHER
    return Failure(kind, texts.error_reason(e))


def report_if_failed(future: Future) -> None:
    """出せなかった処理（例外を入れた Future）の例外を記録に残す。結果を受け取らない処理（準備）のため"""
    if future.done() and not future.cancelled() and (e := future.exception()):
        crashlog.report_unexpected(e)


def load_forms(choice: formstore.FolderChoice, off: frozenset[str]) -> formstore.Loaded:
    """様式のフォルダの様式を読む。どんな失敗でも、理由を Loaded.error に入れて返す（呼んだ側は blocking_text を見て、
    ファイルを開かない）。off は、この PC で使わない様式の識別子

    FormsLoader の裏のスレッドと、コマンドラインの主スレッド（cli.run）から呼ばれる。
    """
    try:
        return formstore.load(choice, off)
    except Exception as e:  # noqa: BLE001
        crashlog.report_unexpected(e)
        return formstore.Loaded(
            choice.path,
            choice.origin,
            error=texts.Forms.LOAD_BLOCKED(error=texts.error_reason(e)),
            off=off,
        )


def preload_failure(e: BaseException) -> Msg:
    """起動の準備の失敗の理由：例外の型の名前と文（問い合わせのときに要るので、汎用の文にしない）。アプリケーション
    制御に止められたときは、止められたことの説明を前に置く"""
    error = texts.error_with_kind(e)
    if isinstance(e, TextError):
        return error
    blocked = nativecheck.policy_message(f"{type(e).__name__}: {e}")
    return Common.PRELOAD_BLOCKED(blocked=blocked, error=error) if blocked else error


class Owner:
    """持ち主のスレッド（画面のスレッド。コマンドラインでは主スレッド）と、ほかのスレッドから、持ち主のスレッドで関数を
    動かすように頼む post

    post(fn) は、どのスレッドから呼んでもよく、fn を、持ち主のスレッドで、後で（呼んだ処理が終わってから）引数なしで
    呼ぶ。画面は Qt の合図（workers.screen_owner）で、コマンドラインは自分のループで作る。thread は、持ち主のスレッドの
    識別子（threading.get_ident。省くと、作ったスレッド）。
    """

    def __init__(
        self, post: Callable[[Callable[[], None]], None], thread: int | None = None
    ):
        self.post = post
        self.thread = threading.get_ident() if thread is None else thread

    def check(self) -> None:
        """持ち主のスレッドで呼ばれていなければ RuntimeError"""
        if threading.get_ident() != self.thread:
            # プログラムの誤りを示す文で、利用者には出さないので、英語で書く
            raise RuntimeError("must be called on the owner thread (use Owner.post)")


class Notice:
    """Qt なしの小さい合図：受け手（connect した関数）を、つないだ順に、出した値で呼ぶ

    emit は、持ち主のスレッドでだけ呼ぶ（ほかのスレッドで呼べば RuntimeError）。画面の部品を裏のスレッドで触らないため。
    受け手が例外を出したときは、Qt の合図と同じく、例外を知らせて（sys.excepthook）、残りの受け手と、出した側の処理を
    続ける。
    """

    def __init__(self, owner: Owner):
        self.owner = owner
        self._receivers: list[Callable] = []

    def connect(self, receiver: Callable) -> None:
        self._receivers.append(receiver)

    def disconnect(self, receiver: Callable) -> None:
        self._receivers.remove(receiver)

    def emit(self, *args) -> None:
        self.owner.check()
        for receiver in list(self._receivers):
            try:
                receiver(*args)
            except Exception:  # noqa: BLE001  受け手の誤りで、出した側の処理を止めない（Qt の合図と同じ）
                sys.excepthook(*sys.exc_info())


class Analyzer:
    """ページの解析を、解析のプロセスに頼む（解析のプロセスの数だけ、同時に頼む）

    依頼の順は dispatch.Dispatcher が、同時に動いていた処理の数は dispatch.Ledger が決める。このクラスは、できごとを
    それに知らせ、返った指示のとおりに解析のプロセスに処理を出し、処理の終わりを持ち主のスレッドに渡す（owner.post）。

    スレッドの決まり：関数は、持ち主のスレッド（持ち主のスレッド。コマンドラインでは主スレッド）から呼ぶ。例外は次の3つ。
    - start は、起動の準備のスレッド（Preloader.run）から呼ばれる。
    - masker と、masker が返す関数と、_replacement は、出力のスレッド（Exporter.run）から呼ばれる。
    - executor に出した処理の終わり（Future の add_done_callback）は、処理の終わりを知らせるスレッド（executor の裏の
      スレッド。取り消したときは、取り消したスレッド）で呼ばれる。終わりは owner.post で持ち主のスレッドに渡してから
      扱う（_done・_call_done・_restart_if_current）。台帳（ledger）だけは、ロックの中で、そのスレッドで変える。
    Dispatcher は持ち主のスレッドだけで使う（解析のプロセスの数だけは、start で起動の準備のスレッドからも決める）。
    """

    def __init__(self, owner: Owner):
        self.owner = owner
        # ページの解析が終わった：(番号（token）, ページ, 結果, Failure か None)。持ち主のスレッドで出す
        self.page_done = Notice(owner)
        # 今の解析のプロセスの組。start と、start から呼ぶ _submit の作り直し（起動の準備のスレッド）と、_pump の
        # 立ち上げ直し・_restart・shutdown（持ち主のスレッド）で変わる。出力のスレッド（masker・_replacement）は、ロックを
        # 持たずに読む（作り直したかを、別の executor に変わったかで見分ける）
        self.executor: Executor | None = None
        # 依頼の順を決める部品（待っている依頼・出した依頼・待たせた call・1つに減らす途中か）。組（executor）を作り
        # 直しても、前の組に出した依頼は、結果を受け取るまで残る
        self.dispatch = Dispatcher()
        # 組ごとの、出してまだ終わっていない処理の台帳。組が途中で終わったときに、どのページが原因かを決めるのに使う。
        # ロックの中で読み書きする。処理を出すスレッド（持ち主のスレッド・起動の準備のスレッド・出力のスレッド。_tracked）と、
        # 処理の終わりを知らせるスレッド（_tracked の settle）で変わるため
        self.lock = threading.Lock()
        self.ledger = Ledger()

    def start(self) -> Future:
        """解析のプロセスを立ち上げ、準備（OCR と型）を頼む

        準備は解析のプロセスの数だけ頼み、最初に頼んだものの Future（終わると pid が入る）を返す。

        起動の準備のスレッド（Preloader.run）から呼ばれる。そのあいだに、持ち主のスレッドが call で処理を出すことがある
        （様式の編集の画面は、起動の準備の終わりを待たずに開け、call を呼ぶ）。executor を決める前の call は、
        解析のプロセスを起動できなかったとして callback に知らせる。
        """
        self.dispatch.processes = process_count()
        self.executor = new_executor(self.dispatch.processes)
        ready = [self._submit(analysis.prepare) for _ in range(self.dispatch.processes)]
        # 出せなかった準備があれば、その失敗を返す（2つ目の解析のプロセスを起動できなかったときも、起動の準備の失敗にする）。
        # 返さない失敗は、ここで記録に残す（返した失敗は、受け取った起動の準備のスレッドが記録に残す）
        failed = [f for f in ready if f.done() and not f.cancelled() and f.exception()]
        for future in failed[1:]:
            report_if_failed(future)
        return failed[0] if failed else ready[0]

    def submit(self, token, jobs: list[AnalysisJob]):
        """依頼を列の先頭に入れる（回したページを、待っているページより先に解析する）"""
        self.dispatch.submit(token, jobs)
        self._pump()

    def clear(self):
        """待っている依頼を取り消す。解析中の依頼の結果は届く（呼ぶ側が番号で見分けて捨てる）"""
        self.dispatch.clear()

    def prioritize(self, token, index: int):
        """表示したページ（index）とそれより後のページを、待っているほかの依頼より先に解析する（Dispatcher.prioritize）"""
        self.dispatch.prioritize(token, index)

    def limit_to_one(self):
        """メモリが少ないとき：解析のプロセスを1つにする。出した依頼と処理（解析中のページ・描き直しなど）が終わるのを
        待ってから、今の解析のプロセスを終えて、1つで立ち上げ直す（そのあいだは新しい依頼を出さない）。プロセスの数は
        戻さない"""
        if self.dispatch.limit_to_one(self.executor is not None):
            self._pump()

    def shutdown(self):
        """待っている依頼を取り消し、解析中のページが終わったら解析のプロセスを終える"""
        self.dispatch.stop()
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None

    def _pump(self):
        """依頼の順を決める部品の指示を、なくなるまで実行する"""
        while (step := self.dispatch.next_step(self.executor is not None)) is not None:
            if isinstance(step, Shrink):
                self.executor.shutdown(wait=False)
                self.executor = new_executor(1)
                # 準備（OCR）は、次の依頼より先に動く
                report_if_failed(self._submit(analysis.prepare))
                self.dispatch.shrunk()
            elif isinstance(step, SendCall):
                self._send_call(step.fn, step.args, step.callback)
            else:
                self._send_page(step.token, step.job)

    def _send_page(self, token, job: AnalysisJob) -> None:
        future = self._submit(analysis.analyze, job, page=True)
        self.dispatch.page_sent(future, job)
        future.add_done_callback(
            lambda f, t=token, j=job, e=self.executor, c=self.dispatch.cleared: (
                self.owner.post(partial(self._done, t, j, f, e, c))
            )
        )

    def call(self, fn: Callable, *args, callback: Callable) -> None:
        """解析のプロセスで fn(*args) を動かし、終わったら持ち主のスレッドで callback(結果, 例外) を呼ぶ

        様式の登録・編集の画面で、保存の前に確かめる処理や、題名を読む処理に使う（重い処理で画面を止めないため）。
        解析の依頼の列には入れず、すぐに出す（解析中のページが終わった後に動く）。ほかの依頼と同時に動かさない依頼が
        動いているあいだは、それが終わってから出す。
        """
        plan = self.dispatch.call(fn, args, callback, self.executor is not None)
        if plan is CallPlan.NOT_STARTED:
            callback(None, AnalysisError(Common.ANALYSIS_NOT_STARTED))
        elif plan is CallPlan.SEND:
            self._send_call(fn, args, callback)

    def _send_call(self, fn: Callable, args: tuple, callback: Callable) -> None:
        future = self._submit(fn, *args)
        # 出した executor（出す途中で作り直したときは、作り直した後のもの）
        executor = self.executor
        self.dispatch.call_sent(future)
        future.add_done_callback(
            lambda f: self.owner.post(partial(self._call_done, callback, f, executor))
        )

    def _call_done(self, callback: Callable, future: Future, executor: Executor):
        self.dispatch.received(future)
        cancelled = future.cancelled()  # 閉じるときに取り消した
        result, error = None, None
        if not cancelled:
            try:
                result = future.result()
            except BrokenProcessPool:
                # 解析のプロセスが途中で終わった。次の依頼を待たずに作り直す（その後に始めた出力の墨消しを、終わった
                # 解析のプロセスに出さないため）
                self._restart_if_current(executor)
                error = AnalysisError(Common.ANALYSIS_CRASHED)
            except Exception as e:  # noqa: BLE001  どんな失敗でも呼んだ側に知らせる
                crashlog.report_unexpected(e)
                error = e
        # 1つに減らす途中なら立ち上げ直し、1ページずつの依頼が待っていれば出す
        self._pump()
        if not cancelled:
            callback(result, error)

    def _submit(self, fn: Callable, *args, page: bool = False) -> Future:
        """解析のプロセスで fn(*args) を動かす。page は、ページの解析の依頼であること

        待っているあいだに解析のプロセスが終わっていたら、作り直して出す。出せなければ（解析のプロセスを起動できない
        など）、その例外を入れた Future を返す（呼んだ側は、ほかの失敗と同じく結果で受け取り、記録に残す。例外を外へ
        出すと、依頼の数と状態が戻らず、以後の解析が止まるため）。

        持ち主のスレッドと、起動の準備のスレッド（start）から呼ばれる。
        """
        call = (analysis.call_guarded, fn, *args)
        try:
            try:
                return self._tracked(self.executor, *call, page=page)
            except BrokenProcessPool:
                self._restart()
                return self._tracked(self.executor, *call, page=page)
        except Exception as e:  # noqa: BLE001  どんな失敗でも、その依頼の失敗として届ける
            failed = Future()
            failed.set_exception(e)
            return failed

    def _tracked(
        self, executor: Executor, fn: Callable, *args, page: bool = False
    ) -> Future:
        """executor に fn(*args) を出し、終わるまで台帳に入れる（どのスレッドからも呼べる）。page は、ページの解析の
        依頼であること（途中で終わったときに、台帳が、そのとき出していた処理の数を残す）

        持ち主のスレッド（_submit）・起動の準備のスレッド（start から _submit）・出力のスレッド（masker が返す関数）から
        呼ばれる。中の settle は、処理の終わりを知らせるスレッド（executor の裏のスレッド。取り消したときは、取り消した
        スレッド）で呼ばれる。
        """
        with self.lock:
            self.ledger.begin(executor)
        future = None
        try:
            future = executor.submit(fn, *args)
        finally:
            with self.lock:
                self.ledger.submitted(executor, future)

        def settle(f: Future) -> None:
            broken = not f.cancelled() and isinstance(f.exception(), BrokenProcessPool)
            with self.lock:
                self.ledger.settled(executor, f, broken, page)

        future.add_done_callback(settle)
        return future

    def masker(self):
        """出力でページを墨消しする処理を、今の解析のプロセスで並べて行う関数（export.PageMasker。解析のプロセスが
        なければ None）。出力のスレッドから呼ぶ。出した処理は、解析のプロセスが途中で終わったときに、同時に動いていた
        処理の数に入れる（同時に解析していたページを、原因とみなさないため）

        1つ目の墨消しを出すときに、解析のプロセスが前の墨消しなどで終わっていたら、持ち主のスレッドが作り直すのを待ち、
        作り直した解析のプロセスに出す（_replacement）。墨消しを出した後に終わったときは、出し直さずに
        BrokenProcessPool を出す（そのファイルのページが原因かもしれず、出し直すと、また終わるため）

        返す関数も、出力のスレッドで動く。"""
        executor = self.executor
        if executor is None:
            return None

        def mask_pages(jobs):
            nonlocal executor
            futures = []
            try:
                for job in jobs:
                    call = (analysis.call_guarded, analysis.mask_page, job)
                    try:
                        future = self._tracked(executor, *call)
                    except BrokenProcessPool:
                        if futures:
                            raise
                        executor = self._replacement(executor)
                        future = self._tracked(executor, *call)
                    except RuntimeError:
                        # 受け取った後に、解析のプロセスを1つに減らすために終えた executor（limit_to_one）。今の
                        # executor で出し直す
                        current = self.executor
                        if current is None or current is executor:
                            raise
                        executor = current
                        future = self._tracked(executor, *call)
                    future.add_done_callback(
                        lambda f, e=executor: self._mask_done(e, f)
                    )
                    futures.append(future)
                for future in futures:
                    yield future.result()
            finally:
                for future in futures:
                    future.cancel()

        return mask_pages

    def _replacement(self, ended: Executor) -> Executor:
        """途中で終わった executor ended の代わりに、持ち主のスレッドが作り直した executor を返す（出力のスレッドから
        呼ぶ）。作り直しを頼み（作り直してあれば、持ち主のスレッドは何もしない）、RESTART_WAIT 秒まで待つ。解析の
        プロセスを止めたときと、作り直されないときは NotRestarted"""
        self.owner.post(partial(self._restart_if_current, ended))
        deadline = time.monotonic() + RESTART_WAIT
        while True:
            current = self.executor
            if current is None:
                raise NotRestarted
            if current is not ended:
                return current
            if time.monotonic() > deadline:
                raise NotRestarted
            time.sleep(0.05)

    def _mask_done(self, executor: Executor, future: Future) -> None:
        """出力の墨消しが終わった（executor のスレッドから呼ばれる）。解析のプロセスが途中で終わっていたら、画面の
        スレッドで、次の依頼を待たずに作り直す（次の出力の墨消しを、終わった解析のプロセスに出さないため）"""
        if not future.cancelled() and isinstance(future.exception(), BrokenProcessPool):
            self.owner.post(partial(self._restart_if_current, executor))

    def _restart(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.executor = new_executor(self.dispatch.processes)

    def _restart_if_current(self, executor: Executor) -> None:
        """途中で終わった executor が今のものなら作り直す（同じ組の処理が続けて失敗しても、作り直すのは1回だけ）"""
        if self.executor is not None and executor is self.executor:
            self._restart()

    def _done(
        self, token, job: AnalysisJob, future: Future, executor: Executor, cleared: int
    ):
        self.dispatch.received(future)
        with self.lock:
            # 途中で終わった組で、終わったときに出していた処理の数（出せなかった依頼は1つ）
            together = self.ledger.take_together(future)
        if future.cancelled():  # 閉じるときに取り消した
            return
        result, failure = None, None
        try:
            result = future.result()
        except BrokenProcessPool:
            # 解析のプロセスが途中で終わった。作り直してから、やり直すかを決める
            self._restart_if_current(executor)
            plan = self.dispatch.crashed(
                token, job, together, cleared, self.executor is not None
            )
            if plan is CrashPlan.RETRY:
                self._pump()
                return
            failure = Failure(FailureKind.CRASHED, Common.ANALYSIS_CRASHED)
        except formstore.FormError as e:
            # 様式の型の画像を読めない（様式のフォルダにつながらないなど）。
            # 型の画像を読めないページは、ほかの様式だけで続けずに「処理できません」とする（その様式の欄を
            # 墨消ししないまま進めないため）
            failure = Failure(FailureKind.FORM, e.text)
        except Exception as e:  # noqa: BLE001
            failure = failure_of(e)
        self.page_done.emit(token, job.index, result, failure)
        self._pump()


class Preloader:
    """起動の準備：署名のない部品の確認（nativecheck.check_at_start）、解析のプロセスの立ち上げ（OCR と型の準備）と、
    画面のプロセスで使う重いライブラリの読み込み

    スレッドの決まり：持ち主のスレッドで作り（Session.start）、start で起動の準備のスレッド（thread）を立てる。run は、
    起動の準備のスレッドで動き、Analyzer.start を呼ぶ。done（失敗したときは理由の文（文の型）、成功したときは None）と、
    progress（止められた部品を読み込み直す前の文。部品が通ったら None）は、持ち主のスレッドで出す。check は、部品を確かめる関数（文を渡す
    関数を受け取り、上限まで止められたら画面に出す文を、そうでなければ None を返す。テストでは置き換える）。
    """

    def __init__(
        self,
        owner: Owner,
        analyzer: Analyzer,
        check: Callable[[Callable[[Msg], None]], Msg | Join | None] | None = None,
    ):
        self.owner = owner
        self.analyzer = analyzer
        self.check = check or nativecheck.check_at_start
        self.done = Notice(owner)
        self.progress = Notice(owner)
        # ツールを終えるときは Session.shutdown が終わるのを待つ（待ちきれなければ、プロセスと一緒に終わる）
        self.thread = threading.Thread(target=self.run, name="preload", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def run(self) -> None:
        if (blocked := self._check()) is not None:
            self.owner.post(partial(self.done.emit, blocked))
            return
        # 部品が通ったら、読み込み直していることを示す文を消す（準備は、解析のプロセスを立ち上げるまで続く）
        self.owner.post(partial(self.progress.emit, None))
        try:
            # 解析のプロセスの準備を先に始め、そのあいだに画面のプロセスの読み込みを行う
            ready = self.analyzer.start()
            from . import export, imaging  # noqa: F401  開く・出力に使う。読み込むこと自体が準備

            ready.result()
            error = None
        except CancelledError:  # 準備の途中で画面を閉じた
            return
        except BrokenProcessPool as e:
            crashlog.report_unexpected(e)
            error = Common.ANALYSIS_NOT_STARTED
        # どんな失敗でも画面に知らせる。スマート アプリ コントロールなどに部品を止められたときは、何が起きたか分かる文にする
        except Exception as e:  # noqa: BLE001
            crashlog.report_unexpected(e)
            error = preload_failure(e)
        self.owner.post(partial(self.done.emit, error))

    def _check(self) -> Msg | Join | None:
        """署名のない部品を、解析のプロセスと重いライブラリが読み込む前に確かめる"""
        return check_parts(
            lambda text: self.owner.post(partial(self.progress.emit, text)), self.check
        )


def check_parts(
    say: Callable[[Msg], None],
    check: Callable[[Callable[[Msg], None]], Msg | Join | None] | None = None,
) -> Msg | Join | None:
    """起動のときに、署名のない部品を確かめる（check。省くと nativecheck.check_at_start）。上限まで止められたら画面に
    出す文を、そうでなければ None を返す。確かめる処理の失敗では、起動を止めない（部品が止められていれば、この後の
    読み込みの失敗を、今の文で知らせる）"""
    try:
        return (check or nativecheck.check_at_start)(say)
    except Exception as e:  # noqa: BLE001
        crashlog.report_unexpected(e)
        return None


def checked(_say: Callable[[Msg], None]) -> None:
    """起動のときの部品の確認を、起動の準備より前に済ませたときに、Session に渡す確認（何もしない。コマンドライン）"""


class Exporter:
    """ファイルを順に出力する。1ファイルの失敗で残りを止めない

    ページを墨消しする処理は、解析のプロセスに頼んで並べて行う。
    masker_of は、そのときの解析のプロセスで墨消しする関数（Analyzer.masker）を返す関数（None を返せば、このスレッドで
    行う。解析のプロセスを使わないテストのため）。

    出力の途中で解析のプロセスが終わったら、そのファイルは出力できなかったとし、残りのファイルは、作り直した解析の
    プロセスで墨消しする（Analyzer.masker が作り直すのを待つ）。このスレッドでは墨消ししない（このプロセスには、解析の
    プロセスのメモリの上限も、異常終了への備えもないため）。作り直せなければ、残りのファイルを出力しない。

    replace は、上書きを確かめた出力先（画面の確認で「はい」と答えた、すでにあるファイル。コマンドラインの
    --overwrite）。ほかの出力先は、正式な名前にするときに同じ名前のファイルがあれば、置き換えずに、出力できなかったと
    する（export.export の replace）。

    スレッドの決まり：持ち主のスレッドで作る（Session.exporter）。出力するページと、その解析の結果のオブジェクトは、作った
    ときに受け取る（後から持ち主のスレッドでページの結果を別の結果に替えても、作ったときの結果で出力する。結果の中身は、
    出力のあいだ変えない。墨消しの画面は、出力中は範囲の編集と回す操作を受け付けない）。start で出力のスレッド（thread）を
    立てる。run は出力のスレッドで動き、masker_of を呼ぶ。progress・file_done・all_done は、持ち主のスレッドで出す。
    """

    def __init__(
        self,
        owner: Owner,
        jobs: list[tuple[Document, Path]],
        masker_of: Callable[[], Callable | None] = lambda: None,
        replace: Iterable[Path] = (),
    ):
        self.owner = owner
        # 進んだページの数・全ページの数・ファイルの番号（jobs の順。0始まり）・そのファイルの進み具合の文（文の型）
        self.progress = Notice(owner)
        # Document, 出力先, ExportReport か None, Failure か None
        self.file_done = Notice(owner)
        self.all_done = Notice(owner)
        # ツールを終えるときは Session.shutdown が終わるのを待つ（画面は、出力のあいだ閉じない）
        self.thread = threading.Thread(target=self.run, name="export", daemon=True)
        self.jobs = [
            (
                doc,
                out,
                [(st.source, st.result) for st in doc.kept],
            )  # 削除したページは除く
            for doc, out in jobs
        ]
        self.masker_of = masker_of
        self.replace = frozenset(replace)

    def start(self) -> None:
        self.thread.start()

    def _tell(self, notice: Notice, *args) -> None:
        """持ち主のスレッドで notice を出す（出力のスレッドから呼ぶ）"""
        self.owner.post(partial(notice.emit, *args))

    def run(self) -> None:
        """出力のスレッドで、jobs のファイルを順に出力する（結果と進み具合は、持ち主のスレッドに知らせる）"""
        from . import export

        total = sum(len(pages) for _, _, pages in self.jobs)
        done = 0
        ended = False  # 解析のプロセスが途中で終わったことがある
        not_restarted = False  # 終わった解析のプロセスを作り直せなかった
        for k, (doc, out, pages) in enumerate(self.jobs):

            def progress(d, _n, message, base=done, k=k):
                self._tell(self.progress, base + d, total, k, message)

            mask_pages = None if not_restarted else self.masker_of()
            if ended and mask_pages is None:
                # 解析のプロセスがなくなったので、このスレッドで墨消しせずに、残りのファイルを出力しない
                not_restarted = True
                self._tell(
                    self.file_done,
                    doc,
                    out,
                    None,
                    Failure(FailureKind.NOT_STARTED, Common.ANALYSIS_NOT_STARTED),
                )
                done += len(pages)
                continue

            def unchanged(doc=doc):
                """開いた後に入力ファイルが変わっていれば、出力しない"""
                export.check_unchanged(doc.path, doc.stamp)

            try:
                unchanged()  # 墨消しを始める前
                # 正式な名前にする直前にも照合する（出力の途中で変わったとき）
                report = export.export(
                    pages,
                    out,
                    progress,
                    mask_pages=mask_pages,
                    before_replace=unchanged,
                    replace=out in self.replace,
                )
                self._tell(self.file_done, doc, out, report, None)
            except export.ExportError as e:  # 入力ファイルが変わった、置き換えられない
                self._tell(
                    self.file_done, doc, out, None, Failure(FailureKind.EXPORT, e.text)
                )
            except BrokenProcessPool as e:
                # 出力の途中で解析のプロセスが終わった。このファイルは出力できなかったとし、残りのファイルは、
                # 作り直した解析のプロセスで墨消しする
                crashlog.report_unexpected(e)
                ended = True
                self._tell(
                    self.file_done,
                    doc,
                    out,
                    None,
                    Failure(FailureKind.CRASHED, Common.ANALYSIS_CRASHED),
                )
            except NotRestarted:
                ended = not_restarted = True
                self._tell(
                    self.file_done,
                    doc,
                    out,
                    None,
                    Failure(FailureKind.NOT_STARTED, Common.ANALYSIS_NOT_STARTED),
                )
            except Exception as e:  # noqa: BLE001  どんな失敗でも画面に知らせる
                self._tell(self.file_done, doc, out, None, failure_of(e))
            done += len(pages)
        self._tell(self.all_done)


class Background:
    """様式のフォルダの読み書きなど、短いが待たされることのある処理を裏のスレッドで行う（画面が使う）

    共有フォルダにつながらないと、読み書きに数十秒かかることがあるため。画面を閉じるときに終わるのを
    待たないよう、デーモンのスレッドで行う。終わったら、持ち主のスレッドで callback(結果, 例外) を呼ぶ。

    スレッドの決まり：run は持ち主のスレッドから呼ぶ。fn は、run を呼ぶたびに作るデーモンのスレッドで動く。running の
    増減と callback は、持ち主のスレッドで行う。
    """

    def __init__(self, owner: Owner):
        self.owner = owner
        self.running = 0  # 途中の処理の数（様式を保存している途中は、ツールを終えない）

    def run(self, fn: Callable, *args, callback: Callable) -> None:
        self.running += 1

        def work():
            try:
                result, error = fn(*args), None
            except Exception as e:  # noqa: BLE001  どんな失敗でも呼んだ側に知らせる
                crashlog.report_unexpected(e)
                result, error = None, e
            self.owner.post(partial(self._deliver, callback, result, error))

        threading.Thread(target=work, daemon=True).start()

    def _deliver(self, callback: Callable, result, error):
        self.running -= 1
        callback(result, error)


class Session:
    """画面どうしで共有し、コマンドラインも使う、解析のプロセス（Analyzer）・起動の準備・出力のスレッド・様式のフォルダの
    読み書き（Background。画面だけが使う）。使う OCR（RapidOCR）

    起動の画面（コマンドラインでは cli.run）が作り、墨消しの画面と様式の編集の画面に渡す。起動の準備は、起動の画面を
    出した直後から裏で行う。

    スレッドの決まり：持ち主のスレッドで作り、関数は持ち主のスレッドから呼ぶ。ready_changed（起動の準備が終わった。
    失敗したときは理由の文（文の型）、成功したときは None）は、持ち主のスレッドで出す。
    """

    # ツールを終えるときに、起動の準備と出力のスレッドの終わりを待つ時間（秒）
    SHUTDOWN_WAIT = 30.0

    def __init__(
        self,
        owner: Owner,
        check: Callable[[Callable[[Msg], None]], Msg | Join | None] | None = None,
    ):
        self.owner = owner
        # 起動の準備で部品を確かめる関数（Preloader の check。省くと nativecheck.check_at_start）
        self.check = check
        # ページの解析を、解析のプロセスに頼む（処理の終わりは、持ち主のスレッドで受け取る）
        self.analyzer = Analyzer(owner)
        # 様式のフォルダの読み書き（裏のスレッドで行う）
        self.background = Background(owner)
        self.ready_changed = Notice(owner)
        # 起動の準備で、止められた部品を読み込み直しているときの文（preparing。そうでなければ None）と、それが変わった合図
        self.preparing: Msg | None = None
        self.preparing_changed = Notice(owner)
        self.threads: list[
            threading.Thread
        ] = []  # 起動の準備と出力のスレッド（終わったものは keep のときに除く）
        self.started = False
        self.ready = False
        self.error: Msg | Join | None = None  # 起動の準備に失敗した理由

    @property
    def preloading(self) -> bool:
        """起動の準備（解析のプロセスの立ち上げなど）の途中"""
        return self.started and not self.ready and self.error is None

    @property
    def engine(self) -> ocr.Engine:
        """使う OCR（RapidOCR だけ。設定の「ocr/engine」は読まない）"""
        return ocr.Engine.RAPIDOCR

    def start(self) -> None:
        """起動の準備を裏で始める（2回目からは何もしない）"""
        if self.started:
            return
        self.started = True
        pre = Preloader(self.owner, self.analyzer, self.check)
        pre.done.connect(self._preloaded)
        pre.progress.connect(self._progress)
        self.keep(pre.thread)
        pre.start()

    def exporter(
        self, jobs: list[tuple[Document, Path]], replace: Iterable[Path] = ()
    ) -> Exporter:
        """ファイルを出力する Exporter を作る（墨消しする処理は、今の解析のプロセスで行う）。呼んだ側が合図をつないでから
        start を呼ぶ。ツールを終えるときは、出力のスレッドの終わりを待つ"""
        th = Exporter(self.owner, jobs, self.analyzer.masker, replace)
        self.keep(th.thread)
        return th

    def keep(self, thread: threading.Thread) -> None:
        """裏のスレッドを、ツールを終えるときに終わりを待つものとして持つ。終わったスレッドは、ここで除く"""
        self.threads = [t for t in self.threads if t.ident is None or t.is_alive()]
        self.threads.append(thread)

    def _progress(self, text: Msg | None) -> None:
        self.preparing = text
        self.preparing_changed.emit(text)

    def _preloaded(self, error: Msg | Join | None) -> None:
        self.ready, self.error = error is None, error
        self.preparing = None
        self.ready_changed.emit(error)

    def shutdown(self) -> None:
        """解析のプロセスを終え、裏のスレッドの終わりを待つ（ツールを終えるとき）"""
        self.analyzer.shutdown()  # 解析中のページが終わると、解析のプロセスも終わる
        for th in list(self.threads):
            if th.ident is not None:
                th.join(self.SHUTDOWN_WAIT)
