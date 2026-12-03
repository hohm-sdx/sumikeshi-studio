# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""ページの解析を解析のプロセスに頼む仕組み（backend.Analyzer）のテスト（表示なしで動かす）

依頼の順と取り消しは、解析の代わりの関数をスレッドで動かして確かめる。結果の受け渡し・エラーの届き方・
解析のプロセスが終わったときの続け方は、本物の解析のプロセスで確かめる。
"""

import dataclasses
import os
import pickle
import signal
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import nativecrash
import numpy as np
import pytest
from conftest import BreakingPool, cached_analyze, note_shown, shown
from userforms import bundled_forms, write_form

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip(
    "PySide6.QtWidgets", reason="画面の部品を読み込めない環境", exc_type=ImportError
)

from sumikeshi_studio import (
    analysis,
    backend,
    crashlog,
    export,
    formstore,
    i18n,
    imaging,
    nativecheck,
    ocr,
    pipeline,
    texts,
    workers,
)
from sumikeshi_studio.analysis import AnalysisJob
from sumikeshi_studio.review import FailureKind

FIELDS = 10  # 扶養控除等申告書 令和9年分の型にある個人番号欄の数


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait_for(qapp, cond, sec=180):
    end = time.time() + sec
    while not cond():
        qapp.processEvents()
        time.sleep(0.01)
        assert time.time() < end, "時間内に終わらなかった"


def job(index, source=None, turns=None, engine=ocr.Engine.RAPIDOCR, formset=None):
    """解析の依頼（formset を省くと、配布用パッケージの3様式）"""
    formset = bundled_forms() if formset is None else formset
    return AnalysisJob(index, source or f"p{index}", turns, engine, formset)


def fake_analyzer(monkeypatch, processes, pool=ThreadPoolExecutor):
    """解析の代わりの関数をスレッドで動かす Analyzer（解析のプロセスの数は processes。executor は pool で作る）

    代わりの関数は、受け取ったページ（source）を calls に記録し、gate が開くまで終わらない。
    ページが "crash" なら毎回、"crash_once" なら1回目だけ、解析のプロセスが途中で終わったときと同じ
    BrokenProcessPool を出す。"crash_now" は、gate を待たずに毎回出す。届いた (番号, ページ, 結果, エラー) は
    received に入る。
    """
    monkeypatch.setenv(backend.ENV_PROCESSES, str(processes))
    monkeypatch.setattr(backend, "new_executor", pool)
    monkeypatch.setattr(analysis, "prepare", os.getpid)
    calls, gate = [], threading.Event()

    def analyze(source, quarter_turns, engine, formset=None):
        calls.append(source)
        if source == "crash_now":
            raise BrokenProcessPool("解析のプロセスが終わった")
        gate.wait(30)
        if source == "crash" or (source == "crash_once" and calls.count(source) == 1):
            raise BrokenProcessPool("解析のプロセスが終わった")
        if source == "broken":
            raise ValueError("壊れたページ")
        if source == "no_template":
            raise formstore.FormError(
                texts.Forms.TEMPLATE_IMAGE_UNREADABLE(name="住宅", path="パス")
            )
        return f"{source} の結果"

    monkeypatch.setattr(pipeline, "analyze", analyze)
    a = backend.Analyzer(workers.screen_owner())
    a.start().result()
    # 解析のプロセスの数だけ頼んだ準備がすべて終わるのを待つ（準備も、途中で終わったときに同時に動いていた処理に数える）
    end = time.time() + 30
    while a.ledger.live:
        time.sleep(0.01)
        assert time.time() < end, "準備が終わらなかった"
    received = []
    a.page_done.connect(
        lambda token, index, result, failure: received.append(
            (token, index, result, shown(failure))
        )
    )
    return a, calls, gate, received


@pytest.fixture
def fake(qapp, monkeypatch):
    """解析のプロセスが1つの、代わりの Analyzer（fake_analyzer）"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 1)
    yield a, calls, gate, received
    gate.set()
    a.shutdown()


@pytest.fixture
def fake2(qapp, monkeypatch):
    """解析のプロセスが2つの、代わりの Analyzer（fake_analyzer）"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 2)
    yield a, calls, gate, received
    gate.set()
    a.shutdown()


def test_preloader_tells_part_blocked_by_application_control(qapp):
    """起動の準備で、スマート アプリ コントロールなどに部品を止められたら、起動のときの部品の確認で止められたときと同じ
    文を示す（部品の名前と元の例外の文は、画面に出さない。例外は異常終了の記録に書く）。Session は、部品を止められた
    ことを blocked で示す"""

    class Blocked:
        def start(self):
            raise ImportError(
                "DLL load failed while importing cv2: "
                "アプリケーション制御ポリシーによってこのファイルがブロックされました。"
            )

    got = []
    pre = backend.Preloader(workers.screen_owner(), Blocked())
    pre.done.connect(got.append)
    pre.run()  # 裏のスレッドを立てずに、このスレッドで動かす（done は、画面のスレッドで後で出す）
    wait_for(qapp, lambda: got, sec=30)
    assert got[0] == texts.Common.PARTS_BLOCKED_AGAIN
    assert nativecheck.is_blocked(got[0])
    # 最初の起動（上限が5分）なら、数分たってから起動し直すよう伝える文
    got.clear()
    pre = backend.Preloader(
        workers.screen_owner(),
        Blocked(),
        limit=nativecheck.FIRST_START_LIMIT,
    )
    pre.done.connect(got.append)
    pre.run()
    wait_for(qapp, lambda: got, sec=30)
    assert got[0] == texts.Common.PARTS_BLOCKED_FIRST


def test_preloader_checks_parts_before_starting_analysis(qapp, monkeypatch):
    """起動の準備は、解析のプロセスを立ち上げる前に、署名のない部品を確かめる（nativecheck.check_at_start）。読み込み
    直す前の文は progress で、上限まで止められたときの文は done で、画面のスレッドで知らせ、解析のプロセスは立ち上げない。
    確かめる処理が例外で終わったときは、記録に残して、起動の準備を続ける"""

    class Analyzer:
        started = 0

        def start(self):
            self.started += 1
            raise RuntimeError("試験の立ち上げ")

    blocked = texts.Common.PARTS_BLOCKED_AGAIN

    def check(say, **_):
        say(texts.Common.PARTS_CHECKING)
        return blocked

    analyzer = Analyzer()
    got, progress = [], []
    pre = backend.Preloader(workers.screen_owner(), analyzer, check)
    pre.done.connect(got.append)
    pre.progress.connect(progress.append)
    pre.run()
    wait_for(qapp, lambda: got, sec=30)
    assert got == [blocked] and analyzer.started == 0
    assert [shown(t) for t in progress] == ["Windows がアプリの部品を確かめています…"]

    def broken(say, **_):
        raise OSError("試験の確認の失敗")

    reported = []
    monkeypatch.setattr(crashlog, "report_unexpected", reported.append)
    got.clear()
    pre = backend.Preloader(workers.screen_owner(), analyzer, broken)
    pre.done.connect(got.append)
    pre.run()
    wait_for(qapp, lambda: got, sec=30)
    assert analyzer.started == 1
    assert [type(e).__name__ for e in reported] == ["OSError", "RuntimeError"]
    assert shown(got[0]) == "RuntimeError: 試験の立ち上げ"


def test_preloader_tells_psutil_blocked_after_check(qapp, monkeypatch):
    """起動のときの部品の確認の後に psutil の部品を止められたときも、起動の準備の失敗として、何が起きたか分かる文を示す
    （画面のプロセスで psutil を初めて読み込むのは、解析のプロセスの数を決めるとき（backend.process_count）で、起動の
    準備の中）"""

    def blocked():
        raise ImportError(
            "DLL load failed while importing _psutil_windows: "
            "アプリケーション制御ポリシーによってこのファイルがブロックされました。"
        )

    monkeypatch.setattr(backend, "process_count", blocked)
    monkeypatch.setattr(crashlog, "report_unexpected", lambda e: None)
    owner = workers.screen_owner()
    got = []
    pre = backend.Preloader(owner, backend.Analyzer(owner), lambda say, **_: None)
    pre.done.connect(got.append)
    pre.run()
    wait_for(qapp, lambda: got, sec=30)
    assert got[0] == texts.Common.PARTS_BLOCKED_AGAIN


def test_preloader_lengthens_limit_until_parts_pass_on_this_installation(
    qapp, monkeypatch, tmp_path
):
    """部品の確認の上限と覚える処理（prefs.part_check_plan）は、この利用者が今のインストール（version.install_stamp）の
    部品の確認を通る前は FIRST_START_LIMIT（5分）と、そのインストールを覚える処理、通った後は STARTUP_LIMIT（1分）と
    None。Preloader は、確認に上限を渡し、確認が passed を呼んだら、覚える処理を画面のスレッドで動かす（確認は起動の準備の
    スレッドで動く）。上限まで止められたとき（passed を呼ばない）は覚えない。インストールが変われば（入れ直して version.txt
    を作った時刻が変わる・バージョンが変わる）、また長い上限に戻る"""
    from sumikeshi_studio import nativecheck, prefs, version

    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    stamp = ["0.4.2 (built 2026-12-01); version.txt created 1"]
    monkeypatch.setattr(version, "install_stamp", lambda: stamp[0])
    seen = []

    def check(passes):
        def run(say, *, limit, passed):
            seen.append((limit, threading.current_thread() is threading.main_thread()))
            if passes:
                passed()
            return None if passes else nativecheck.blocked_text(limit)

        return run

    class Analyzer:
        def start(self):
            raise RuntimeError("試験の立ち上げ")

    def preload(passes):
        got = []
        limit, remember = prefs.part_check_plan()
        pre = backend.Preloader(
            workers.screen_owner(), Analyzer(), check(passes), limit, remember
        )
        pre.done.connect(got.append)
        threading.Thread(target=pre.run).start()
        wait_for(qapp, lambda: got, sec=30)
        qapp.processEvents()
        return got

    unexpected = []
    monkeypatch.setattr(crashlog, "report_unexpected", unexpected.append)
    # 上限まで止められたときは、止められた文が届き、思わぬ例外の経路を通らない
    assert preload(False) == [nativecheck.blocked_text(nativecheck.FIRST_START_LIMIT)]
    assert unexpected == []
    assert prefs.parts_checked() is None
    preload(True)
    assert prefs.parts_checked() == stamp[0]
    assert prefs.part_check_plan() == (nativecheck.STARTUP_LIMIT, None)
    preload(True)
    stamp[0] = "0.4.2 (built 2026-12-01); version.txt created 2"
    preload(True)
    first, short = nativecheck.FIRST_START_LIMIT, nativecheck.STARTUP_LIMIT
    assert [limit for limit, _ in seen] == [first, first, short, first]
    assert not any(main for _, main in seen)  # 確認は、起動の準備のスレッドで動く
    assert prefs.parts_checked() == stamp[0]
    # 上限を渡さない Session（墨消しの画面を単独で開いたとき）は、STARTUP_LIMIT
    assert backend.Preloader(workers.screen_owner(), Analyzer()).limit == short


def test_session_tells_retrying_text_until_preloaded(qapp, monkeypatch):
    """起動の準備で読み込み直しているあいだは、Session.preparing にその文を持ち、preparing_changed で知らせる。準備が
    終わったら None に戻す。部品が通ったら、解析のプロセスの準備が終わる前に None に戻す"""
    from sumikeshi_studio import nativecheck

    retry = texts.Common.PARTS_CHECKING

    def check(say, **_):
        say(retry)
        return texts.Common.PARTS_BLOCKED_AGAIN

    monkeypatch.setattr(nativecheck, "check_at_start", check)
    session = backend.Session(workers.screen_owner())
    seen, ready = [], []
    session.preparing_changed.connect(lambda text: seen.append(session.preparing))
    session.ready_changed.connect(ready.append)
    session.start()
    # 止められたときは、止められた文（ready_changed）の後に、確認が終わったこと（checking が偽）を知らせる
    wait_for(qapp, lambda: ready and not session.checking, sec=30)
    session.shutdown()
    assert seen == [retry]
    assert (
        session.preparing is None and session.error == texts.Common.PARTS_BLOCKED_AGAIN
    )
    assert session.blocked and not session.checking

    def passed(say, **_):
        say(retry)

    cleared = threading.Event()

    class Analyzer:  # 解析のプロセスの準備は、部品が通った後の文を受け取るまで終わらない
        def start(self):
            assert cleared.wait(30)
            future = Future()
            future.set_result(None)
            return future

    def note(text):
        seen.append(session.preparing)
        if text is None:
            cleared.set()

    seen.clear()
    ready.clear()
    session = backend.Session(workers.screen_owner(), passed)
    session.analyzer = Analyzer()
    session.preparing_changed.connect(note)
    session.ready_changed.connect(ready.append)
    session.start()
    wait_for(qapp, lambda: ready, sec=30)
    assert seen == [retry, None] and ready == [None]


class FakeChild:
    """別のプロセスの部品の確認（PartCheckChild）の代わり：kind と reason を返す。retry なら、返す前に読み込み直す前の文を
    say に渡す。hold を渡すと、stop で止めるまで返らない（そのときは STOPPED）"""

    def __init__(self, kind, reason="", retry=False, hold=None):
        self.kind, self.reason, self.retry, self.hold = kind, reason, retry, hold
        self.limits, self.stops = [], 0

    def __call__(self, limit, say):  # Preloader が作る
        self.limits.append(limit)
        self.say = say
        return self

    def run(self):
        if self.retry:
            self.say(texts.Common.PARTS_CHECKING)
        if self.hold is not None:
            assert self.hold.wait(30)
            return backend.PartCheckChild.STOPPED, "was stopped"
        return self.kind, self.reason

    def stop(self):
        self.stops += 1
        if self.hold is not None:
            self.hold.set()


class ReadyAnalyzer:
    """解析のプロセスの代わり：fail に入れた例外を、start の1回目から順に出し、尽きたら終わった準備を返す。ready_error を
    渡すと、準備（返した Future）がその例外で終わる"""

    def __init__(self, fail=(), ready_error=None):
        self.fail, self.ready_error, self.started = list(fail), ready_error, 0

    def start(self):
        self.started += 1
        if self.fail:
            raise self.fail.pop(0)
        future = Future()
        if self.ready_error is not None:
            future.set_exception(self.ready_error)
        else:
            future.set_result(1)
        return future


def policy_error():
    return ImportError(
        "DLL load failed while importing _psutil_windows: "
        "アプリケーション制御ポリシーによってこのファイルがブロックされました。"
    )


def run_preloader(
    qapp, child, analyzer, limit=nativecheck.FIRST_START_LIMIT, remember=None
):
    """child を使う Preloader を、このスレッドで動かし、出した合図を順に返す（done が出るまで待つ。出さないときは、
    合図を待たずに返す）"""
    events = []
    pre = backend.Preloader(
        workers.screen_owner(), analyzer, limit=limit, remember=remember, child=child
    )
    pre.done.connect(lambda error: events.append(("done", error)))
    pre.checked.connect(lambda: events.append(("checked",)))
    pre.rechecking.connect(lambda: events.append(("rechecking",)))
    pre.progress.connect(lambda text: events.append(("progress", text)))
    pre.run()
    wait_for(qapp, lambda: any(e[0] == "done" for e in events), sec=30)
    qapp.processEvents()
    return events


def test_preloader_checks_parts_in_separate_process(qapp, monkeypatch):
    """画面から起動したとき（child を使うとき）は、部品の確認を別のプロセスで行う。通ったら、覚える処理を画面の
    スレッドで動かしてから、解析のプロセスを立ち上げる。止められたら、上限まで止められたときの文にする（このプロセスの
    中では確かめない）。上限を過ぎても終わらなかったら、確かめ直さずに同じ文にし、異常終了の記録に理由を書く。読み込み
    直す前の文は progress で知らせる"""
    written = []
    monkeypatch.setattr(crashlog, "write", written.append)
    monkeypatch.setattr(
        nativecheck,
        "check_at_start",
        lambda *a, **k: pytest.fail("このプロセスで確かめた"),
    )
    remembered = []
    child = FakeChild(backend.PartCheckChild.PASSED, retry=True)
    analyzer = ReadyAnalyzer()
    events = run_preloader(
        qapp,
        child,
        analyzer,
        remember=lambda: remembered.append(threading.current_thread()),
    )
    assert child.limits == [nativecheck.FIRST_START_LIMIT]
    assert remembered == [threading.main_thread()] and analyzer.started == 1
    assert events == [
        ("progress", texts.Common.PARTS_CHECKING),
        ("checked",),
        ("progress", None),
        ("done", None),
    ]
    assert written == []
    for kind, reason in (
        (backend.PartCheckChild.BLOCKED, ""),
        (backend.PartCheckChild.TIMEOUT, "did not finish within 90 s; stopped it"),
    ):
        analyzer = ReadyAnalyzer()
        events = run_preloader(qapp, FakeChild(kind, reason), analyzer, limit=60)
        # 止められた文を先に出す（checked を受けた側が、止められたかを見られるように）
        assert events == [("done", texts.Common.PARTS_BLOCKED_AGAIN), ("checked",)]
        assert analyzer.started == 0
    assert written == [
        "part check: the separate process did not finish within 90 s; stopped it"
    ]


def test_preloader_checks_again_in_this_process_when_child_fails(qapp, monkeypatch):
    """別のプロセスが異常のとき（起動できない・0 と 20 のほかの番号で終わった）は、異常終了の記録に理由を書き、
    rechecking を出してから、このプロセスの中で確かめ直す（check_at_start に、同じ上限と、通ったときに覚える処理を渡す）。
    確かめ直して止められたら、止められたときの文にする"""
    written, checks = [], []
    monkeypatch.setattr(crashlog, "write", written.append)

    def check(say, *, limit, passed, **_):
        checks.append(limit)
        if outcome[0]:
            passed()
            return None
        return nativecheck.blocked_text(limit)

    monkeypatch.setattr(nativecheck, "check_at_start", check)
    remembered = []
    outcome = [True]
    reason = "ended with exit code 1 (last output: ModuleNotFoundError: x)"
    events = run_preloader(
        qapp,
        FakeChild(backend.PartCheckChild.ABNORMAL, reason),
        ReadyAnalyzer(),
        remember=lambda: remembered.append(1),
    )
    assert events == [("rechecking",), ("checked",), ("progress", None), ("done", None)]
    assert checks == [nativecheck.FIRST_START_LIMIT] and remembered == [1]
    assert written == [
        f"part check: the separate process {reason}; checking again in this process"
    ]
    outcome[0] = False
    analyzer = ReadyAnalyzer()
    events = run_preloader(
        qapp,
        FakeChild(backend.PartCheckChild.ABNORMAL, "could not be started (x)"),
        analyzer,
    )
    assert events == [
        ("rechecking",),
        ("done", texts.Common.PARTS_BLOCKED_FIRST),
        ("checked",),
    ]
    assert analyzer.started == 0


def test_preloader_checks_again_when_child_raises(qapp, monkeypatch):
    """別のプロセスの部品の確認が、思わぬ例外を出したときも（読むスレッドを立てられないなど）、ほかの異常と同じく、異常終了
    の記録に理由を書き、このプロセスの中で確かめ直す（起動の画面が「確かめています…」のまま押せなくならないように）"""
    written = []
    monkeypatch.setattr(crashlog, "write", written.append)
    monkeypatch.setattr(nativecheck, "check_at_start", lambda say, **_: None)

    class RaisingChild(FakeChild):
        def run(self):
            raise RuntimeError("can't start new thread")

    events = run_preloader(
        qapp, RaisingChild(backend.PartCheckChild.PASSED), ReadyAnalyzer()
    )
    assert events == [("rechecking",), ("checked",), ("progress", None), ("done", None)]
    reason = "raised RuntimeError: can't start new thread"
    assert written == [
        f"part check: the separate process {reason}; checking again in this process"
    ]


def test_preloader_checks_again_when_blocked_after_child_passed(qapp, monkeypatch):
    """別のプロセスで通った後に、このプロセスが部品の読み込みで止められたら（psutil など。止められたときの文になる失敗）、
    異常終了の記録に理由を書き、このプロセスの中で確かめ直してから、起動の準備をやり直す。解析のプロセスが止められた
    ときと、このプロセスで確かめて通った後に止められたときは、確かめ直さない"""
    written, checks = [], []
    monkeypatch.setattr(crashlog, "write", written.append)
    monkeypatch.setattr(crashlog, "report_unexpected", lambda e: None)

    def check(say, *, limit, passed, **_):
        checks.append(limit)

    monkeypatch.setattr(nativecheck, "check_at_start", check)
    analyzer = ReadyAnalyzer(fail=[policy_error()])
    events = run_preloader(
        qapp, FakeChild(backend.PartCheckChild.PASSED), analyzer, limit=60
    )
    assert events == [
        ("checked",),
        ("progress", None),
        ("rechecking",),
        ("checked",),
        ("progress", None),
        ("done", None),
    ]
    assert analyzer.started == 2 and checks == [60]
    recheck = (
        "part check: passed in the separate process, but this process was blocked"
        " when loading parts; checking again in this process"
    )
    assert written == [recheck]
    # 解析のプロセス（準備）が止められたときは、確かめ直さない
    written.clear()
    events = run_preloader(
        qapp,
        FakeChild(backend.PartCheckChild.PASSED),
        ReadyAnalyzer(ready_error=policy_error()),
        limit=60,
    )
    assert events[-1] == ("done", texts.Common.PARTS_BLOCKED_AGAIN)
    assert ("rechecking",) not in events and written == [] and checks == [60]


def test_preloader_checks_again_only_once_after_child(qapp, monkeypatch):
    """起動の準備が部品の読み込みで止められたときに、このプロセスの中で確かめ直すのは、別のプロセスで通った後だけ。別の
    プロセスが異常で、このプロセスの中ですでに確かめ直した後は、もう一度確かめ直さない（上限の時間をもう一度待たせない）。
    画面のプロセスの重いライブラリ（export・imaging）の読み込みが止められたときも、別のプロセスで通った後なら確かめ直す"""
    import builtins

    written, checks = [], []
    monkeypatch.setattr(crashlog, "write", written.append)
    monkeypatch.setattr(crashlog, "report_unexpected", lambda e: None)

    def check(say, *, limit, passed, **_):
        checks.append(limit)
        passed()

    monkeypatch.setattr(nativecheck, "check_at_start", check)
    # 別のプロセスが異常で確かめ直した後に、準備が止められた
    events = run_preloader(
        qapp,
        FakeChild(backend.PartCheckChild.ABNORMAL, "could not be started (x)"),
        ReadyAnalyzer(fail=[policy_error(), policy_error()]),
        limit=60,
    )
    assert events.count(("rechecking",)) == 1 and checks == [60]
    assert events[-1] == ("done", texts.Common.PARTS_BLOCKED_AGAIN)
    # 別のプロセスで通った後に、export・imaging の読み込みが止められた（1回だけ）
    checks.clear()
    real_import = builtins.__import__
    failed = []

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level == 1 and not name and "imaging" in (fromlist or ()) and not failed:
            failed.append(1)
            raise policy_error()
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    events = run_preloader(
        qapp, FakeChild(backend.PartCheckChild.PASSED), ReadyAnalyzer(), limit=60
    )
    monkeypatch.setattr(builtins, "__import__", real_import)
    assert failed == [1] and checks == [60]
    assert events.count(("rechecking",)) == 1 and events[-1] == ("done", None)


def test_preloader_stop_ends_child_without_notices(qapp):
    """stop（アプリを閉じるとき）は、別のプロセスの部品の確認を止め、その後は何も知らせない"""
    hold = threading.Event()
    child = FakeChild(backend.PartCheckChild.PASSED, hold=hold)
    events = []
    pre = backend.Preloader(workers.screen_owner(), ReadyAnalyzer(), child=child)
    for name in ("done", "checked", "rechecking", "progress"):
        getattr(pre, name).connect(lambda *a, name=name: events.append(name))
    pre.start()
    wait_for(qapp, lambda: pre.child is not None, sec=30)
    pre.stop()
    pre.thread.join(30)
    qapp.processEvents()
    assert not pre.thread.is_alive() and child.stops == 1 and events == []


def test_session_rechecking_and_shutdown_stop_child(qapp):
    """Session は、確かめ直し始めたら（rechecking）、確認のあいだに戻し、確認を始めた時刻を今にする。shutdown は、別の
    プロセスの部品の確認を止める"""
    session = backend.Session(workers.screen_owner())
    seen = []
    session.rechecking.connect(
        lambda: seen.append((session.checking, session.check_started))
    )
    before = time.monotonic()
    session._rechecking()
    assert seen and seen[0][0] and seen[0][1] >= before

    class Pre:
        stopped = 0

        def stop(self):
            self.stopped += 1

    session.preloader = Pre()
    session.shutdown()
    assert session.preloader.stopped == 1


def child_script(tmp_path, body: str) -> list[str]:
    """PartCheckChild に渡す、別のプロセスのコマンド（body を動かす Python）"""
    script = tmp_path / "child.py"
    script.write_text(body, "utf-8")
    return [sys.executable, "-I", str(script)]


@pytest.mark.parametrize(
    ("body", "kind", "reason"),
    [
        (
            f"print({nativecheck.CHILD_RETRYING!r}, flush=True)\nprint('other')\n",
            "passed",
            "",
        ),
        ("import sys\nsys.exit(20)\n", "blocked", ""),
        (
            "import sys\nprint('line 1')\nprint('ModuleNotFoundError: no module')\nsys.exit(3)\n",
            "abnormal",
            "ended with exit code 3 (last output: line 1 | ModuleNotFoundError: no module)",
        ),
    ],
)
def test_part_check_child_reads_lines_and_exit_code(tmp_path, body, kind, reason):
    """PartCheckChild は、別のプロセスの読み込み直す前の行で say に文を渡し、終了の番号で結果を決める（0 は通った、20 は
    止められた、ほかは異常で、最後の出力を理由に入れる）"""
    said = []
    child = backend.PartCheckChild(60, said.append, child_script(tmp_path, body))
    assert child.run() == (kind, reason)
    assert said == ([texts.Common.PARTS_CHECKING] if kind == "passed" else [])


def test_part_check_child_timeout_start_failure_and_stop(tmp_path, monkeypatch):
    """上限に余裕を足した秒を過ぎても終わらなければ止めて TIMEOUT、起動できなければ ABNORMAL、stop で止めたら STOPPED"""
    monkeypatch.setattr(backend, "CHILD_MARGIN", 0.5)
    sleeper = child_script(tmp_path, "import time\ntime.sleep(60)\n")
    child = backend.PartCheckChild(0.5, lambda text: None, sleeper)
    started = time.monotonic()
    assert child.run() == ("timeout", "did not finish within 1 s; stopped it")
    assert time.monotonic() - started < 20 and child.process.poll() is not None
    missing = backend.PartCheckChild(
        60, lambda text: None, [str(tmp_path / "なし.exe")]
    )
    kind, reason = missing.run()
    assert kind == "abnormal" and reason.startswith(
        "could not be started (FileNotFoundError"
    )
    child = backend.PartCheckChild(60, lambda text: None, sleeper)
    result = []
    worker = threading.Thread(target=lambda: result.append(child.run()))
    worker.start()
    end = time.monotonic() + 20
    while child.process is None and time.monotonic() < end:
        time.sleep(0.05)
    child.stop()
    worker.join(20)
    assert result == [("stopped", "was stopped")]
    stopped = backend.PartCheckChild(60, lambda text: None, sleeper)
    stopped.stop()
    assert stopped.run() == ("stopped", "was stopped before starting")


def test_part_check_child_command_and_window(monkeypatch):
    """別のプロセスの部品の確認は、受け取った上限の秒を、起動するコマンド（--limit）に渡す。Windows では、画面の
    プロセス（pythonw.exe）から python.exe を起動しても、コンソールのウィンドウを出さない（CREATE_NO_WINDOW）"""
    from sumikeshi_studio import nativecheck

    child = backend.PartCheckChild(123, lambda text: None)
    assert child.command == nativecheck.child_command(123)
    assert child.command[child.command.index("--limit") + 1] == "123"
    seen = []

    def popen(command, **options):
        seen.append((command, options))
        raise OSError("試験の起動")

    assert backend.CREATE_NO_WINDOW == 0x08000000
    for platform, flags in (("win32", backend.CREATE_NO_WINDOW), ("linux", 0)):
        monkeypatch.setattr(sys, "platform", platform)
        seen.clear()
        kind, _ = backend.PartCheckChild(
            123, lambda text: None, ["python.exe"], popen=popen
        ).run()
        assert kind == "abnormal"
        assert seen[0][1]["creationflags"] == flags


def test_process_count(monkeypatch):
    """論理 CPU が4つ以上で、空きメモリが2GB以上なら2つ（2GB ちょうどで2つ、それより1バイトでも少なければ1つ）。
    環境変数で指定もできる"""
    import psutil

    monkeypatch.delenv(backend.ENV_PROCESSES, raising=False)
    memory = psutil.virtual_memory()
    for cpus, available, want in [(8, 2 << 30, 2), (8, (2 << 30) - 1, 1),
                                  (4, 2 << 30, 2), (3, 8 << 30, 1),
                                  (8, 1 << 30, 1), (8, 4 << 30, 2)]:  # fmt: skip
        monkeypatch.setattr(os, "cpu_count", lambda c=cpus: c)
        monkeypatch.setattr(
            psutil, "virtual_memory", lambda a=available: memory._replace(available=a)
        )
        assert backend.process_count() == want
    monkeypatch.setenv(backend.ENV_PROCESSES, "1")
    assert backend.process_count() == 1


def test_new_jobs_go_before_waiting_jobs(fake, qapp):
    """解析中に出した依頼（回したページ）は、待っている依頼より先に解析する"""
    a, calls, gate, received = fake
    a.submit(1, [job(0), job(1), job(2)])
    wait_for(qapp, lambda: calls == ["p0"])
    assert (
        len(a.dispatch.queue) == 2
    )  # 解析のプロセスには1件ずつ出し、残りは画面の側で待たせる
    a.submit(1, [job(9, turns=1)])
    gate.set()
    wait_for(qapp, lambda: len(received) == 4)
    assert calls == ["p0", "p9", "p1", "p2"]
    assert received[1] == (1, 9, "p9 の結果", "")


def test_clear_drops_waiting_jobs(fake, qapp):
    """開き直したときは待っている依頼を取り消す。解析中だった1件は、前の番号のまま届く"""
    a, calls, gate, received = fake
    a.submit(1, [job(0), job(1), job(2)])
    wait_for(qapp, lambda: calls == ["p0"])
    a.clear()
    a.submit(2, [job(5)])
    gate.set()
    wait_for(qapp, lambda: len(received) == 2)
    assert calls == ["p0", "p5"]
    assert [(token, index) for token, index, _, _ in received] == [(1, 0), (2, 5)]


def test_shown_page_and_following_pages_go_first(fake, qapp):
    """まだ解析していないページを表示したら、そのページとそれより後のページを先に解析する"""
    a, calls, gate, received = fake
    a.submit(1, [job(i) for i in range(10)])
    wait_for(qapp, lambda: calls == ["p0"])
    a.prioritize(1, 7)
    a.prioritize(1, 0)  # 解析中のページ：何もしない
    a.prioritize(2, 3)  # 別の番号（前に開いていたファイル）：何もしない
    gate.set()
    wait_for(qapp, lambda: len(received) == 10)
    assert calls == ["p0", "p7", "p8", "p9", "p1", "p2", "p3", "p4", "p5", "p6"]


def test_two_pages_are_analyzed_at_once(fake2, qapp):
    """解析のプロセスが2つなら、2ページを同時に頼み、残りは画面の側で待たせる"""
    a, calls, gate, received = fake2
    a.submit(1, [job(0), job(1), job(2), job(3)])
    wait_for(qapp, lambda: sorted(calls) == ["p0", "p1"])
    assert len(a.dispatch.queue) == 2
    gate.set()
    wait_for(qapp, lambda: len(received) == 4)
    assert sorted(index for _, index, _, _ in received) == [0, 1, 2, 3]


def test_limit_to_one_restarts_with_one_process_after_running_work(fake2, qapp):
    """メモリが少ないときは、解析中のページと出した処理が終わるのを待ってから、解析のプロセスを1つで立ち上げ直す。
    そのあいだは新しい依頼を出さず、立ち上げ直した後は1ページずつ解析する。依頼は落とさない"""
    a, calls, gate, received = fake2
    a.submit(1, [job(i) for i in range(5)])
    wait_for(qapp, lambda: sorted(calls) == ["p0", "p1"])
    old = a.executor
    drawn = []
    a.call(
        lambda: (gate.wait(30), "描き直し")[1], callback=lambda r, e: drawn.append(r)
    )
    a.limit_to_one()
    # 立ち上げ直すまでは、前の組に出した2ページと call を、動いている数に入れる
    assert (a.dispatch.processes, a.dispatch.shrinking, a.executor) == (1, True, old)
    assert (a.dispatch.running, a.dispatch.calling) == (2, 1)
    gate.set()
    wait_for(qapp, lambda: len(received) == 5 and drawn)
    assert drawn == ["描き直し"]
    assert (
        a.executor is not old and not a.dispatch.shrinking and a.dispatch.processes == 1
    )
    assert sorted(index for _, index, _, _ in received) == [0, 1, 2, 3, 4]
    a.limit_to_one()  # 1つのときは何もしない
    assert not a.dispatch.shrinking


def test_limit_to_one_waits_for_running_work_then_analyzes_one_at_a_time(
    qapp, monkeypatch
):
    """メモリが少ない状態に切り替えると、解析中のページと call で出した処理が終わるまでは、解析のプロセスを作り直さず、
    新しい依頼も出さない。終わってから解析のプロセスを1つで作り直し、残りのページを1ページずつ解析する。依頼は
    落とさない（作った解析のプロセスの組の数と、同時に動いた解析の数で確かめる）"""
    made = []

    def pool(n):
        made.append(n)
        return ThreadPoolExecutor(n)

    a, calls, gate, received = fake_analyzer(monkeypatch, 2, pool)
    fake = pipeline.analyze
    lock = threading.Lock()
    active = [0]
    seen = []  # (その時点で作った組の数, 同時に動いていた解析の数)

    def counted(*args, **kwargs):
        with lock:
            active[0] += 1
            seen.append((len(made), active[0]))
        try:
            return fake(*args, **kwargs)
        finally:
            with lock:
                active[0] -= 1

    monkeypatch.setattr(pipeline, "analyze", counted)
    try:
        a.submit(1, [job(i) for i in range(5)])
        wait_for(qapp, lambda: sorted(calls) == ["p0", "p1"])
        drawn = []
        a.call(
            lambda: (gate.wait(30), "描き直し")[1],
            callback=lambda r, e: drawn.append(r),
        )
        a.limit_to_one()
        for _ in range(30):
            qapp.processEvents()
            time.sleep(0.01)
        assert made == [2] and sorted(calls) == ["p0", "p1"]
        gate.set()
        wait_for(qapp, lambda: len(received) == 5 and drawn)
        assert made == [2, 1] and drawn == ["描き直し"]
        assert sorted(index for _, index, _, _ in received) == [0, 1, 2, 3, 4]
        assert all(failure == "" for _, _, _, failure in received)
        # 作り直した後は、1ページずつ解析した
        after = [n_active for n_made, n_active in seen if n_made == 2]
        assert len(after) == 3 and max(after) == 1
    finally:
        gate.set()
        a.shutdown()


def test_page_is_retried_once_when_process_ends(fake, qapp):
    """解析のプロセスが途中で終わったページは、1回だけやり直す。やり直しても終われば処理できないとする"""
    a, calls, gate, received = fake
    gate.set()
    a.submit(1, [job(0, "crash_once"), job(1, "crash"), job(2)])
    wait_for(qapp, lambda: len(received) == 3)
    assert calls == ["crash_once", "crash_once", "crash", "crash", "p2"]
    assert received == [
        (1, 0, "crash_once の結果", ""),
        (1, 1, None, shown(texts.Common.ANALYSIS_CRASHED)),
        (1, 2, "p2 の結果", ""),
    ]


def test_page_crashing_process_does_not_fail_page_analyzed_with_it(qapp, monkeypatch):
    """解析のプロセスが2つのとき、1ページ（crash_now）の解析で解析のプロセスが落ちると、同時に解析していたページ（p0）
    の依頼も失敗する（executor 全体が壊れる）。p0 は、落ちたページと同時にやり直さず、巻き込まれて「処理できません」に
    ならない。落ちたページだけが、1ページずつのやり直しでも2回落ちて「処理できません」になる。残りのページ（p2・p3）
    も解析する"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 2, BreakingPool)
    try:
        # p0 が動き出してから crash_now を出す（本物と同じく、動き出す前に executor が壊れた依頼は動かないため）
        a.submit(1, [job(0)])
        wait_for(qapp, lambda: calls == ["p0"])
        a.submit(1, [job(1, "crash_now"), job(2), job(3)])
        # p0 が gate を待っているあいだに、crash_now が落ちる。巻き込まれた p0 をもう一度出すまで待ってから gate を開く
        wait_for(qapp, lambda: calls.count("p0") >= 2 or len(received) >= 1)
        gate.set()
        wait_for(qapp, lambda: len(received) == 4)
        got = {index: (result, error) for _, index, result, error in received}
        assert got == {
            0: ("p0 の結果", ""),
            1: (None, shown(texts.Common.ANALYSIS_CRASHED)),
            2: ("p2 の結果", ""),
            3: ("p3 の結果", ""),
        }
        # crash_now は、p0 と同時の1回（数えない）と、1ページずつの2回。p0 は、巻き込まれた1回と1ページずつの1回
        assert (calls.count("crash_now"), calls.count("p0")) == (3, 2)
        assert not a.dispatch.sent and not a.dispatch.queue and not a.ledger.together
    finally:
        gate.set()
        a.shutdown()


def test_page_crashing_process_alone_is_counted_at_once(qapp, monkeypatch):
    """解析のプロセスが2つでも、ほかの依頼を出していないときに落ちたページは、そのページが原因なので、1回目から
    やり直しの数に入れる（1つのときと同じく、2回落ちたら「処理できません」。1ページずつのやり直しを足さない）"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 2, BreakingPool)
    try:
        gate.set()
        a.submit(1, [job(0, "crash_now")])
        wait_for(qapp, lambda: len(received) == 1)
        assert received == [(1, 0, None, shown(texts.Common.ANALYSIS_CRASHED))]
        assert calls == ["crash_now", "crash_now"]
        assert not a.ledger.live and not a.ledger.ended and not a.ledger.together
    finally:
        a.shutdown()


class FailOnceAfterRestart(BreakingPool):
    """作り直した2つ目の executor では、最初の解析の依頼を出すときに OSError になる（解析のプロセスを起動できない
    ときの代わり）"""

    made = 0

    def __init__(self, n):
        super().__init__(n)
        FailOnceAfterRestart.made += 1
        self.fail = FailOnceAfterRestart.made == 2

    def submit(self, fn, *args):
        if self.fail and analysis.analyze in args:
            self.fail = False
            raise OSError("プロセスを起動できない")
        return super().submit(fn, *args)


def test_failure_to_submit_does_not_stop_analysis(qapp, monkeypatch, capsys):
    """依頼を解析のプロセスに出せなかった（解析のプロセスを起動できないなど）ページは、その理由で「処理できません」に
    なり、残りのページと後から出した依頼の解析は続く（1ページずつのやり直しを出せなかったときも、ほかの依頼を
    止めたままにしない）。想定外の例外なので、理由は汎用の文にし、元の例外の経過は、受け取った所で1回だけ記録に残す"""
    FailOnceAfterRestart.made = 0
    a, _, gate, received = fake_analyzer(monkeypatch, 1, FailOnceAfterRestart)
    try:
        gate.set()
        a.submit(1, [job(0, "crash_now"), job(1)])
        wait_for(qapp, lambda: len(received) == 2, sec=20)
        a.submit(2, [job(5)])
        wait_for(qapp, lambda: len(received) == 3, sec=20)
        assert received == [
            (1, 0, None, "想定していないエラーが起きました（OSError）。"),
            (1, 1, "p1 の結果", ""),
            (2, 5, "p5 の結果", ""),
        ]
        assert capsys.readouterr().err.count("OSError: プロセスを起動できない") == 1
        assert (
            not a.dispatch.sent
        )  # 出せなかった依頼も、結果を受け取ったら一覧に残らない
    finally:
        a.shutdown()


def test_alone_job_waits_until_other_work_ends(fake2, qapp):
    """1ページずつの依頼（alone）は、解析中のページと call() で出した処理が終わるまで出さない"""
    a, calls, gate, received = fake2
    a.submit(1, [job(0)])
    a.submit(1, [dataclasses.replace(job(1), alone=True)])
    assert (a.dispatch.running, [j.index for _, j in a.dispatch.queue]) == (1, [1])
    gate.set()
    wait_for(qapp, lambda: len(received) == 2)
    gate.clear()
    drawn = []
    a.call(
        lambda: (gate.wait(30), "描き直し")[1], callback=lambda r, e: drawn.append(r)
    )
    a.submit(1, [dataclasses.replace(job(2), alone=True)])
    assert (a.dispatch.running, [j.index for _, j in a.dispatch.queue]) == (0, [2])
    gate.set()
    wait_for(qapp, lambda: len(received) == 3 and drawn)
    assert calls == ["p0", "p1", "p2"]


def test_nothing_else_is_submitted_while_alone_job_runs(fake2, qapp):
    """1ページずつの依頼（alone）を解析しているあいだは、解析のプロセスが空いていても、ほかの依頼を出さない"""
    a, calls, gate, received = fake2
    a.submit(1, [dataclasses.replace(job(0), alone=True)])
    a.submit(1, [job(1)])
    assert (a.dispatch.running, [j.index for _, j in a.dispatch.queue]) == (1, [1])
    gate.set()
    wait_for(qapp, lambda: len(received) == 2)
    assert calls == ["p0", "p1"]


def crash():
    raise BrokenProcessPool("解析のプロセスが終わった")


def test_crash_in_call_is_not_blamed_on_page(qapp, monkeypatch):
    """call() で出した処理（様式の画面の解析・描き直しなど）で解析のプロセスが落ちても、同時に解析していたページを原因と
    みなさず、1ページずつ解析し直す。そのあいだに頼んだ call は、そのページが済んでから出す（同時に動かさない）"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 2, BreakingPool)
    errors = []
    try:
        a.submit(1, [job(0)])
        wait_for(qapp, lambda: calls == ["p0"])
        a.call(crash, callback=lambda r, e: errors.append(shown(e.text)))
        wait_for(qapp, lambda: calls.count("p0") == 2 and errors)
        a.call(crash, callback=lambda r, e: errors.append(shown(e.text)))
        time.sleep(0.3)  # 解析のプロセスは空いているが、出さない
        qapp.processEvents()
        assert (a.dispatch.calling, len(a.dispatch.waiting_calls), len(errors)) == (
            0,
            1,
            1,
        )
        gate.set()
        wait_for(qapp, lambda: received and len(errors) == 2)
        assert received == [(1, 0, "p0 の結果", "")]
        assert errors == [shown(texts.Common.ANALYSIS_CRASHED)] * 2
        assert calls.count("p0") == 2
    finally:
        gate.set()
        a.shutdown()


def test_work_of_ended_executor_counts_until_results_are_received(qapp, monkeypatch):
    """解析のプロセスが途中で終わっても、終わった組に出していた解析の依頼と call は、画面のスレッドが結果を受け取る
    までは、動いている数に入れる（そのあいだに頼んだ依頼は、解析のプロセスの数を超えて出さない）。作り直すのは、結果を
    受け取ったとき。巻き込まれたページは1ページずつ解析し直し、後から頼んだ依頼も解析する"""
    # 2ページが gate を待っているあいだも call が動くように、executor のスレッドは解析のプロセスの数より1つ多くする
    a, calls, gate, received = fake_analyzer(
        monkeypatch, 2, lambda n: BreakingPool(n + 1)
    )
    errors = []
    try:
        a.submit(1, [job(0), job(1)])
        wait_for(qapp, lambda: sorted(calls) == ["p0", "p1"])
        old = a.executor
        a.call(crash, callback=lambda r, e: errors.append(shown(e.text)))
        # 画面のスレッドの処理を進めずに、終わった組の処理がすべて失敗で終わるのを待つ
        end = time.time() + 30
        while a.ledger.live:
            time.sleep(0.01)
            assert time.time() < end, "終わった組の処理が終わらなかった"
        assert (a.dispatch.running, a.dispatch.calling, a.executor) == (2, 1, old)
        a.submit(1, [job(2)])
        assert [j.index for _, j in a.dispatch.queue] == [2]
        gate.set()
        wait_for(qapp, lambda: len(received) == 3 and errors)
        assert a.executor is not old and errors == [
            shown(texts.Common.ANALYSIS_CRASHED)
        ]
        assert sorted(received) == [
            (1, 0, "p0 の結果", ""),
            (1, 1, "p1 の結果", ""),
            (1, 2, "p2 の結果", ""),
        ]
        assert calls[2:] == ["p0", "p1", "p2"]
        assert not a.dispatch.sent
    finally:
        gate.set()
        a.shutdown()


def test_crash_in_export_is_not_blamed_on_page(qapp, monkeypatch):
    """出力でページを墨消しする処理で解析のプロセスが落ちても、同時に解析していたページを原因とみなさない"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 2, BreakingPool)

    def mask_page(job):
        raise BrokenProcessPool("解析のプロセスが終わった")

    monkeypatch.setattr(analysis, "mask_page", mask_page)
    try:
        a.submit(1, [job(0)])
        for n in (2, 3):
            wait_for(qapp, lambda n=n: calls.count("p0") == n - 1)
            with pytest.raises(BrokenProcessPool):
                list(a.masker()(["出力するページ"]))
            wait_for(qapp, lambda n=n: calls.count("p0") == n)
        gate.set()
        wait_for(qapp, lambda: received)
        assert received == [(1, 0, "p0 の結果", "")]
    finally:
        gate.set()
        a.shutdown()


def test_error_of_one_page_does_not_stop_the_rest(fake, qapp):
    """1ページのエラーは、そのページのエラーとして届き、残りのページの解析は続く。様式の型の画像を読めない
    ときは、文だけを届ける。想定外の例外は、型の名前だけを入れた汎用の文を届ける"""
    a, _, gate, received = fake
    gate.set()
    a.submit(1, [job(0, "broken"), job(1, "no_template"), job(2)])
    wait_for(qapp, lambda: len(received) == 3)
    assert received == [
        (1, 0, None, "想定していないエラーが起きました（ValueError）。"),
        (1, 1, None, "様式「住宅」の見本の画像を読めません。（パス）"),
        (1, 2, "p2 の結果", ""),
    ]


def test_input_error_is_told_without_class_name(fake, qapp, monkeypatch):
    """入力のファイルを読めない理由（imaging.InputError）は、例外のクラスの名前を付けずに、文だけを届ける"""
    a, _, _, received = fake

    def analyze(source, quarter_turns, engine, formset=None):
        raise imaging.InputError("PDF の1ページ目を読めません: bad.pdf")

    monkeypatch.setattr(pipeline, "analyze", analyze)
    a.submit(1, [job(0)])
    wait_for(qapp, lambda: received, sec=20)
    assert received == [(1, 0, None, "PDF の1ページ目を読めません: bad.pdf")]


def test_failure_of_records_only_unexpected_error(capsys):
    """解析と出力の失敗：想定外の例外（文を持たない例外）は、型の名前だけを入れた汎用の文（日本語と英語）にし、経過を
    記録（エラーの出力）に1回だけ出す。文を持つ例外は、その文にし、記録に出さない"""

    def broken():
        raise KeyError("内部の値")

    try:
        broken()
    except KeyError as e:
        failure = backend.failure_of(e)
    assert failure.kind is FailureKind.OTHER
    assert shown(failure) == "想定していないエラーが起きました（KeyError）。"
    i18n.set_language(i18n.EN)
    try:
        assert shown(failure) == "An unexpected error occurred (KeyError)."
    finally:
        i18n.set_language(i18n.JA)
    err = capsys.readouterr().err
    assert err.count("Traceback") == 1 and "in broken" in err
    assert err.count("KeyError: '内部の値'") == 1
    failure = backend.failure_of(
        imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf"))
    )
    assert failure.kind is FailureKind.INPUT
    assert shown(failure) == "ファイルが見つかりません: a.pdf"
    failure = backend.failure_of(export.ExportError(texts.Export.COMPRESS_FAILED))
    assert failure.kind is FailureKind.OTHER
    assert shown(failure) == "画像の圧縮に失敗しました"
    assert capsys.readouterr().err == ""


def test_crashing_page_is_not_retried_forever_with_redraw(qapp, monkeypatch):
    """解析のプロセスが1つのとき、解析のプロセスを落とすページを解析しているあいだに描き直し（call）が出ていて、描き直しが
    失敗するたびに同じ描き直しを頼み直す呼び手（墨消しの画面の work_drawn → prefetch）がいても、そのページは2回目の
    1ページずつのやり直しで落ちたら「処理できません」になり、後ろのページも解析する。1ページずつで出した依頼が落ちたら、
    ほかの処理と同時でも、やり直しの数に入れる。1ページずつの依頼が動いているあいだは、call を出さずに待たせる"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 1, BreakingPool)
    inner = pipeline.analyze

    def analyze(source, *args, **kwargs):
        if source == "slow_crash":
            calls.append(source)
            time.sleep(0.2)  # 細工したページは、落ちるまでに時間がかかる
            raise BrokenProcessPool("解析のプロセスが終わった")
        return inner(source, *args, **kwargs)

    monkeypatch.setattr(pipeline, "analyze", analyze)
    draws = []

    def callback(result, error):
        draws.append(error)
        if error is not None:
            a.call(lambda: "描き直し", callback=callback)

    gate.set()
    try:
        a.submit(1, [job(0, "slow_crash"), job(1)])
        wait_for(qapp, lambda: "slow_crash" in calls, sec=30)
        a.call(
            lambda: "描き直し", callback=callback
        )  # ページ0の解析中に、描き直しを頼む
        end = (
            time.time() + 15
        )  # 止まらないときに、テストが終わらなくならないよう打ち切る
        while time.time() < end and len(received) < 2:
            qapp.processEvents()
            time.sleep(0.01)
        got = {index: error for _, index, _, error in received}
        assert got == {0: shown(texts.Common.ANALYSIS_CRASHED), 1: ""}, (
            calls.count("slow_crash"),
            draws,
        )
        assert calls.count("slow_crash") <= 3
    finally:
        a.shutdown()


def test_alone_job_crashing_with_export_counts_as_retry(qapp, monkeypatch):
    """1ページずつで出した依頼が、出力の墨消しと同時に落ちても、やり直しの数に入れる（2回目で「処理できません」）"""
    a, calls, gate, received = fake_analyzer(monkeypatch, 2, BreakingPool)
    masking, release = threading.Event(), threading.Event()

    def mask_page(job):
        masking.set()
        release.wait(30)
        return job

    monkeypatch.setattr(analysis, "mask_page", mask_page)
    exported = []

    def export(masker):
        try:
            exported.extend(masker(["出力するページ"]))
        except BrokenProcessPool as e:
            exported.append(e)

    try:
        a.submit(1, [dataclasses.replace(job(0, "crash"), alone=True)])
        wait_for(qapp, lambda: calls == ["crash"])
        threading.Thread(target=export, args=(a.masker(),), daemon=True).start()
        assert masking.wait(10)
        gate.set()  # 墨消しと同時に落ちる
        wait_for(qapp, lambda: received, sec=20)
        assert received == [(1, 0, None, shown(texts.Common.ANALYSIS_CRASHED))]
        assert calls.count("crash") == 2
        assert isinstance(exported[0], BrokenProcessPool)
    finally:
        release.set()
        gate.set()
        a.shutdown()


def test_job_from_before_clear_is_not_retried(fake, qapp, monkeypatch):
    """開き直して待っている依頼を取り消した（clear）後に、解析中だった前のファイルのページで解析のプロセスが落ちても、
    そのページをやり直さず、新しいファイルのページを先に解析する"""
    a, calls, gate, received = fake
    monkeypatch.setenv(backend.ENV_PROCESSES, "1")
    a.submit(1, [job(0, "crash"), job(1)])
    wait_for(qapp, lambda: calls == ["crash"])
    a.clear()
    a.submit(2, [job(5), job(6)])
    gate.set()
    wait_for(qapp, lambda: len([r for r in received if r[0] == 2]) == 2)
    assert calls == ["crash", "p5", "p6"]


def test_start_fails_when_second_preparation_cannot_be_submitted(qapp, monkeypatch):
    """解析のプロセスが2つのとき、2つ目の準備を出せなければ（解析のプロセスを起動できないなど）、起動の準備は、その
    失敗を返す（成功とみなさない）"""

    class FailSecond(BreakingPool):
        made = 0

        def submit(self, fn, *args):
            FailSecond.made += 1
            if FailSecond.made == 2:
                raise OSError("プロセスを起動できない")
            return super().submit(fn, *args)

    monkeypatch.setenv(backend.ENV_PROCESSES, "2")
    monkeypatch.setattr(backend, "new_executor", FailSecond)
    monkeypatch.setattr(analysis, "prepare", os.getpid)
    a = backend.Analyzer(workers.screen_owner())
    try:
        with pytest.raises(OSError, match="プロセスを起動できない"):
            a.start().result(timeout=10)
    finally:
        a.shutdown()


def test_crash_in_call_restarts_process_before_export(qapp, monkeypatch):
    """call で出した処理で解析のプロセスが落ちたら、次の依頼を待たずに作り直す（その後に出力を始めても、落ちた解析の
    プロセスで墨消ししない）"""
    a, _calls, gate, _received = fake_analyzer(monkeypatch, 1, BreakingPool)
    monkeypatch.setattr(analysis, "mask_page", lambda job: f"{job} を墨消しした")
    errors = []
    try:
        old = a.executor
        a.call(crash, callback=lambda r, e: errors.append(e))
        wait_for(qapp, lambda: errors, sec=20)
        assert a.executor is not old
        assert list(a.masker()(["出力するページ"])) == ["出力するページ を墨消しした"]
    finally:
        gate.set()
        a.shutdown()


def test_crash_of_page_and_call_restarts_process_once(qapp, monkeypatch):
    """解析中のページと call で出した処理が、同じ解析のプロセスの組で一緒に失敗しても、作り直すのは1回だけ（先に届いた
    方が作り直し、後の方は、作り直した組を終えない）"""
    made = []

    def counting(n):
        made.append(n)
        return BreakingPool(n)

    a, calls, gate, received = fake_analyzer(monkeypatch, 2, counting)
    errors = []
    try:
        a.submit(1, [job(0)])
        wait_for(qapp, lambda: calls == ["p0"])
        a.call(crash, callback=lambda r, e: errors.append(shown(e.text)))
        wait_for(qapp, lambda: errors and calls.count("p0") == 2)
        gate.set()
        wait_for(qapp, lambda: received)
        assert received == [(1, 0, "p0 の結果", "")]
        assert made == [2, 2]  # 最初の組と、作り直した1組
    finally:
        gate.set()
        a.shutdown()


def test_crash_in_export_restarts_process_before_next_export(qapp, monkeypatch):
    """出力の墨消しで解析のプロセスが落ちたら、解析の依頼や call を待たずに作り直す（次の出力の1つ目のファイルも、
    作り直した解析のプロセスで墨消しする）"""
    a, _calls, gate, _received = fake_analyzer(monkeypatch, 1, BreakingPool)

    def mask_page(job):
        if job == "落とすページ":
            raise BrokenProcessPool("解析のプロセスが終わった")
        return f"{job} を墨消しした"

    monkeypatch.setattr(analysis, "mask_page", mask_page)
    try:
        old = a.executor
        with pytest.raises(BrokenProcessPool):
            list(a.masker()(["落とすページ"]))
        end = time.time() + 2
        while time.time() < end and a.executor is old:
            qapp.processEvents()
            time.sleep(0.01)
        assert a.executor is not old
        assert list(a.masker()(["次のページ"])) == ["次のページ を墨消しした"]
    finally:
        gate.set()
        a.shutdown()


def in_thread(qapp, fn, timeout=10.0):
    """fn を別のスレッドで動かし、終わるまで画面のスレッドの処理（作り直しなど）を進める。(結果, 例外) を返す。
    qapp が None なら、画面のスレッドの処理を進めずに、終わるのを待つ"""
    got = {}

    def run():
        try:
            got["result"] = fn()
        except BaseException as e:  # noqa: BLE001  呼んだ側に返す
            got["error"] = e

    th = threading.Thread(target=run)
    th.start()
    end = time.time() + timeout
    while th.is_alive() and time.time() < end:
        if qapp is not None:
            qapp.processEvents()
        time.sleep(0.01)
    th.join(1)
    assert not th.is_alive(), "終わらなかった"
    return got.get("result"), got.get("error")


def test_masker_waits_for_new_process_when_previous_export_ended(qapp, monkeypatch):
    """出力の墨消しで解析のプロセスが終わった直後に、次のファイルの墨消しを出すとき、画面のスレッドが作り直す前の
    解析のプロセスを受け取っていても、作り直すのを待って、作り直した解析のプロセスで墨消しする（出力のスレッドでは
    墨消ししない）"""
    a, _calls, gate, _received = fake_analyzer(monkeypatch, 1, BreakingPool)
    threads = []

    def mask_page(job):
        if job == "落とすページ":
            raise BrokenProcessPool("解析のプロセスが終わった")
        threads.append(threading.current_thread().name)
        return f"{job} を墨消しした"

    monkeypatch.setattr(analysis, "mask_page", mask_page)
    try:
        old = a.executor
        # 墨消しを出した後に終わったときは、作り直しを待たずに BrokenProcessPool になる。画面のスレッドの処理を
        # 進めずに流し、作り直しを、次のファイルの墨消しの関数を受け取った後にする
        _, error = in_thread(None, lambda: list(a.masker()(["落とすページ"])))
        assert isinstance(error, BrokenProcessPool)
        # 画面のスレッドの作り直しを進める前に、次のファイルの墨消しの関数を受け取る（終わった解析のプロセスのまま）
        assert a.executor is old
        masker = a.masker()
        result, error = in_thread(qapp, lambda: list(masker(["次のページ"])))
        assert error is None and result == ["次のページ を墨消しした"]
        assert a.executor is not old and a.executor is not None
        assert all(name.startswith("ThreadPoolExecutor") for name in threads)
    finally:
        gate.set()
        a.shutdown()


def test_masker_gives_up_when_process_is_not_restarted(qapp, monkeypatch):
    """出力の墨消しを出すときに解析のプロセスが終わっていて、RESTART_WAIT 秒待っても作り直されないとき（作り直しに
    失敗したとき）と、解析のプロセスを止めた後は、墨消しせずに NotRestarted で知らせる"""
    a, _calls, gate, _received = fake_analyzer(monkeypatch, 1, BreakingPool)

    def mask_page(job):
        if job == "落とすページ":
            raise BrokenProcessPool("解析のプロセスが終わった")
        return f"{job} を墨消しした"

    monkeypatch.setattr(analysis, "mask_page", mask_page)
    monkeypatch.setattr(backend, "RESTART_WAIT", 0.3)

    def cannot_start(processes):
        raise RuntimeError("起動できない")

    try:
        old = a.executor
        # 墨消しを出した後に終わったときは、作り直しを待たずに BrokenProcessPool になる。画面のスレッドの処理を
        # 進めずに流し、作り直しを、次のファイルの墨消しの関数を受け取った後にする
        _, error = in_thread(None, lambda: list(a.masker()(["落とすページ"])))
        assert isinstance(error, BrokenProcessPool)
        monkeypatch.setattr(backend, "new_executor", cannot_start)
        masker = a.masker()
        start = time.time()
        _, error = in_thread(qapp, lambda: list(masker(["次のページ"])))
        assert isinstance(error, backend.NotRestarted)
        assert time.time() - start >= 0.3 and a.executor is old
    finally:
        gate.set()
        a.shutdown()
    # 止めた後は、墨消しの関数を返さない（出力のスレッドは、残りのファイルを出力しない）
    assert a.executor is None and a.masker() is None


def test_export_masking_moves_to_new_process_after_limit_to_one(qapp, monkeypatch):
    """出力のスレッドが墨消しする関数（masker）を受け取った後、最初の墨消しを出す前に、解析のプロセスを1つに減らして
    作り直しても、そのファイルは、作り直した解析のプロセスで墨消しする"""
    a, _calls, gate, _received = fake_analyzer(monkeypatch, 2)
    monkeypatch.setattr(analysis, "mask_page", lambda job: f"{job} を墨消しした")
    try:
        masker = a.masker()
        old = a.executor
        a.limit_to_one()  # 解析中のページも call もないので、すぐ作り直す
        assert a.executor is not old
        assert list(masker(["ページ"])) == ["ページ を墨消しした"]
    finally:
        gate.set()
        a.shutdown()


def test_export_after_limit_to_one_restarts_one_process(qapp, monkeypatch):
    """解析のプロセスを1つに減らした後に、出力の墨消しで解析のプロセスが終わっても、1つの解析のプロセスで作り直して、
    次のファイルの墨消しを続ける"""
    made = []

    def pool(n):
        made.append(n)
        return BreakingPool(n)

    a, _calls, gate, _received = fake_analyzer(monkeypatch, 2, pool)

    def mask_page(job):
        if job == "落とすページ":
            raise BrokenProcessPool("解析のプロセスが終わった")
        return f"{job} を墨消しした"

    monkeypatch.setattr(analysis, "mask_page", mask_page)
    try:
        a.limit_to_one()
        assert made == [2, 1]
        # 墨消しを出した後に終わったときは、作り直しを待たずに BrokenProcessPool になる。画面のスレッドの処理を
        # 進めずに流し、作り直しを、次のファイルの墨消しの関数を受け取った後にする
        _, error = in_thread(None, lambda: list(a.masker()(["落とすページ"])))
        assert isinstance(error, BrokenProcessPool)
        masker = a.masker()
        result, error = in_thread(qapp, lambda: list(masker(["次のページ"])))
        assert error is None and result == ["次のページ を墨消しした"]
        assert made == [2, 1, 1]
    finally:
        gate.set()
        a.shutdown()


# ---------------------------------------------------------------- 本物の解析のプロセス


@pytest.fixture(scope="module")
def process(qapp, tmp_path_factory):
    """本物の解析のプロセスを1つ立ち上げた Analyzer"""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(backend.ENV_PROCESSES, "1")
        a = backend.Analyzer(workers.screen_owner())
        a.pid = a.start().result(timeout=300)
        yield a
        a.shutdown()


def run(qapp, a, jobs, before_wait=None):
    """jobs を頼み、届いた (ページ, 結果, エラー) を、届いた順に返す"""
    token, got = object(), []

    def receive(t, index, result, failure):
        if t is token:
            got.append((index, result, shown(failure)))

    a.page_done.connect(receive)
    try:
        a.submit(token, jobs)
        if before_wait:
            before_wait()
        wait_for(qapp, lambda: len(got) == len(jobs), sec=300)
    finally:
        a.page_done.disconnect(receive)
    return got


def test_process_writes_crash_log_header(process):
    """解析のプロセスは、起動したときに異常終了の記録に見出しの行を書く"""
    log = Path(os.environ["LOCALAPPDATA"]) / "SumikeshiStudio" / crashlog.LOG_NAME
    assert f"role: analysis  pid: {process.pid}" in log.read_text("utf-8")


def test_process_ignores_ctrl_c(process, qapp):
    """解析のプロセスは Ctrl+C（SIGINT）を無視する（止めるかどうかは、コマンドラインから呼んだプロセスが決める）"""
    got = []
    process.call(
        signal.getsignal,
        signal.SIGINT,
        callback=lambda result, error: got.append((result, error)),
    )
    wait_for(qapp, lambda: got)
    assert got == [(signal.SIG_IGN, None)]


def test_load_forms_puts_any_failure_into_error(tmp_path, monkeypatch):
    """様式を読む処理は、どんな失敗でも理由を Loaded.error に入れて返す（ファイルを開かない理由になる）"""
    choice = formstore.FolderChoice(tmp_path, formstore.ORIGIN_USER)
    write_form(tmp_path, "u-0001", "登録した様式")
    loaded = backend.load_forms(choice, frozenset())
    assert [f.id for f in loaded.active] == ["u-0001"] and shown(
        loaded.blocking_text()
    ) == ""

    def broken(choice, off):
        raise RuntimeError("試験")

    monkeypatch.setattr(formstore, "load", broken)
    loaded = backend.load_forms(choice, frozenset({"u-0001"}))
    assert loaded.folder == tmp_path and loaded.off == frozenset({"u-0001"})
    assert shown(loaded.blocking_text()) == shown(loaded.error)
    assert shown(loaded.error).endswith(
        "想定していないエラーが起きました（RuntimeError）。"
    )


def test_process_gives_same_result_as_in_process(process, qapp, scan):
    page = imaging.open_pages(scan("2027bun_01", filled=True))[0]
    [(_, got, error)] = run(qapp, process, [job(0, page)])
    want = cached_analyze(page)  # このプロセスで解析した結果
    assert error == ""
    assert (got.quarter_turns, got.skew, got.form, note_shown(got), got.engine) == (
        want.quarter_turns,
        want.skew,
        want.form,
        note_shown(want),
        want.engine,
    )
    shape = [(b.x, b.y, b.w, b.h, b.kind, b.source, b.active) for b in got.boxes]
    assert shape == [
        (b.x, b.y, b.w, b.h, b.kind, b.source, b.active) for b in want.boxes
    ]
    assert len(got.boxes) == FIELDS
    assert np.array_equal(got.work, want.work)


def test_process_uses_user_forms(process, qapp, scan, tmp_path):
    """解析のプロセスは、依頼に入れた様式の型の画像を読んで使う

    一度読んだ型の画像は覚えておくので、その後に画像を読めなくなっても解析できる。まだ読んでいない様式の
    画像を読めなければ、そのページは「処理できません」になる。
    """
    page = imaging.open_pages(scan("2027bun_01", filled=True))[0]
    write_form(tmp_path, "u-0003", "登録した扶養控除等申告書", fields=2)
    formset = formstore.load(formstore.FolderChoice(tmp_path)).active
    [(_, got, error)] = run(qapp, process, [job(0, page, formset=formset)])
    assert error == "" and got.form == "登録した扶養控除等申告書"
    assert len(got.boxes) == 2 and [s.id for s in got.used] == ["u-0003"]
    (tmp_path / "u-0003-r1.png").unlink()  # 共有フォルダにつながらなくなった
    [(_, got, error)] = run(qapp, process, [job(0, page, formset=formset)])
    assert error == "" and got.form == "登録した扶養控除等申告書"
    write_form(tmp_path, "u-0004", "まだ読んでいない様式", base="nta-hoken-r8")
    late = formstore.load(formstore.FolderChoice(tmp_path)).active
    (tmp_path / "u-0004-r1.png").unlink()
    [(_, got, error)] = run(qapp, process, [job(0, page, formset=late)])
    assert got is None
    assert error.startswith("様式「まだ読んでいない様式」の見本の画像を読めません。")


def test_page_is_retried_after_process_ends(process, qapp, scan):
    """解析のプロセスが途中で終わると、作り直して、解析中だったページをやり直し、残りも続ける"""
    page = imaging.open_pages(scan("2027bun_01", filled=True))[0]
    pid = process.pid
    got = run(
        qapp,
        process,
        [job(0, page), job(1, page)],
        before_wait=lambda: os.kill(pid, signal.SIGTERM),
    )
    assert sorted(index for index, _, _ in got) == [0, 1]
    for _, result, error in got:
        assert error == "" and len(result.boxes) == FIELDS


def test_two_processes_retry_running_pages(qapp, scan, monkeypatch, tmp_path):
    """解析のプロセスが2つのとき、1つが途中で終わると、解析中だった2ページをやり直す"""
    monkeypatch.setenv(backend.ENV_PROCESSES, "2")
    a = backend.Analyzer(workers.screen_owner())
    try:
        a.start().result(timeout=300)
        assert a.dispatch.processes == 2
        pids = list(a.executor._processes)  # 立ち上がった解析のプロセス
        page = imaging.open_pages(scan("2027bun_01", filled=True))[0]
        got = run(
            qapp,
            a,
            [job(0, page), job(1, page)],
            before_wait=lambda: os.kill(pids[0], signal.SIGTERM),
        )
        assert sorted(index for index, _, _ in got) == [0, 1]
        for _, result, error in got:
            assert error == "" and len(result.boxes) == FIELDS
    finally:
        a.shutdown()


def test_native_exception_is_told_from_ordinary_os_errors():
    """Windows の例外から ctypes が作った OSError（winerror が負の数のもの、winerror がなく「exception: 」で始まる文のもの）を
    見分け、ふつうの OSError（ファイルを読めない・アクセスが拒否されたなど。winerror が正の数か None）を巻き込まない"""
    denied = PermissionError(13, "アクセスが拒否されました", "a.pdf")
    denied.winerror = 5
    ordinary = [
        FileNotFoundError(2, "見つかりません", "a.pdf"),
        denied,
        OSError("ディスクがいっぱいです"),
        MemoryError(),
        RuntimeError("exception: access violation reading 0x0"),
    ]
    native = [
        nativecrash.native_error(),
        OSError("exception: access violation reading 0x0000000000000000"),
        OSError("exception: stack overflow"),
    ]
    assert [analysis.native_exception(e) for e in ordinary] == [False] * 5
    assert [analysis.native_exception(e) for e in native] == [True] * 3


def test_windows_exception_ends_analysis_process(qapp, scan, monkeypatch):
    """解析のプロセスで、Windows の例外から作られた OSError が出たら（PDFium の中の C++ の例外を ctypes が受け止めたとき）、
    その解析のプロセスを終わらせ、ほかの異常終了と同じに扱う：ページの解析では、作り直して1ページずつやり直し、2回目で
    「解析のプロセスが異常終了しました。」にする。call() と出力の墨消しも同じく失敗する。その後も、作り直した解析の
    プロセスで、ほかのページの解析・call()・出力の墨消しができる（同じプロセスで続けると、PDFium が取ったメモリが残り、
    後の墨消しがメモリの上限で失敗するため）"""
    monkeypatch.setenv(backend.ENV_PROCESSES, "1")
    a = backend.Analyzer(workers.screen_owner())
    try:
        first = a.start().result(timeout=300)
        page = imaging.open_pages(scan("2027bun_01", filled=True))[0]
        got = {
            index: (result, error)
            for index, result, error in run(
                qapp, a, [job(0, nativecrash.NativeErrorPage()), job(1, page)]
            )
        }
        assert got[0] == (None, shown(texts.Common.ANALYSIS_CRASHED))
        assert got[1][1] == "" and len(got[1][0].boxes) == FIELDS
        calls = []
        a.call(nativecrash.raise_native, callback=lambda r, e: calls.append(e))
        wait_for(qapp, lambda: calls, sec=120)
        assert isinstance(calls[0], backend.AnalysisError)
        assert shown(calls[0].text) == shown(texts.Common.ANALYSIS_CRASHED)
        pids = []
        a.call(os.getpid, callback=lambda r, e: pids.append((r, e)))
        wait_for(qapp, lambda: pids, sec=120)
        assert pids[0][1] is None and pids[0][0] != first
        with pytest.raises(BrokenProcessPool):
            list(a.masker()([export.PageJob.of(nativecrash.NativeErrorPage(), None)]))
        old = a.executor
        wait_for(qapp, lambda: a.executor is not old, sec=30)
        (image,) = a.masker()([export.PageJob.of(page, None)])
        assert image.jpeg[:2] == b"\xff\xd8"  # JPEG
        log = Path(os.environ["LOCALAPPDATA"]) / "SumikeshiStudio" / crashlog.LOG_NAME
        text = log.read_text("utf-8")
        title = "Windows exception in a native call (ending the analysis process)"
        assert text.count(title) >= 4  # ページの2回・call()・出力の墨消し
        assert "Windows Error 0xe06d7363" in text
    finally:
        a.shutdown()


def test_screen_owner_runs_posted_functions_later_on_screen_thread(qapp):
    """画面の持ち主（screen_owner）は、画面のスレッドを持ち主にし、どのスレッドから頼んだ関数も、画面のスレッドの
    イベントループで、頼んだ順に、頼んだ処理が終わってから動かす。同じものを使い回す"""
    owner = workers.screen_owner()
    assert workers.screen_owner() is owner and owner.thread == threading.get_ident()
    ran = []
    owner.post(lambda: ran.append(("画面", threading.get_ident())))
    assert ran == []  # 頼んだ処理の中では動かさない
    t = threading.Thread(
        target=lambda: owner.post(lambda: ran.append(("裏", threading.get_ident())))
    )
    t.start()
    t.join(30)
    wait_for(qapp, lambda: len(ran) == 2, sec=30)
    assert ran == [("画面", owner.thread), ("裏", owner.thread)]


def test_screen_owner_must_be_made_on_application_thread(qapp, monkeypatch):
    """画面の持ち主を、裏のスレッドで初めて作ろうとすると RuntimeError（裏のスレッドに属する部品では、頼んだ関数が
    動かないため）。Qt のアプリケーションがないときも RuntimeError"""
    monkeypatch.setattr(workers, "_screen_owner", None)
    got = []

    def make():
        try:
            workers.screen_owner()
        except RuntimeError as e:
            got.append(e)

    t = threading.Thread(target=make)
    t.start()
    t.join(30)
    assert len(got) == 1 and workers._screen_owner is None
    monkeypatch.setattr(workers.QCoreApplication, "instance", lambda: None)
    with pytest.raises(RuntimeError):
        workers.screen_owner()
    assert workers._screen_owner is None


def test_job_with_memory_page_survives_pickle():
    """メモリの中の画像（様式の画面に貼り付けたクリップボードの画像）を入れた解析の依頼を、解析のプロセスに渡すときと
    同じく pickle に通しても、画素と解像度が変わらない（画面の
    テストは解析のプロセスを置き換えるので、ここで確かめる。墨消しする前の画像なので、ディスクには書かない）"""
    rgb = np.random.default_rng(0).integers(0, 256, (240, 170, 3), dtype=np.uint8)
    page = imaging.memory_page(rgb)
    job = AnalysisJob(3, page, None, ocr.Engine.RAPIDOCR, ())
    back = pickle.loads(pickle.dumps(job))
    assert isinstance(back.source, imaging.MemoryPage)
    assert back.source.rgb is not rgb and np.array_equal(back.source.rgb, rgb)
    assert (back.source.dpi, back.source.name) == (page.dpi, page.name)
    assert (back.index, back.quarter_turns, back.engine) == (
        3,
        None,
        ocr.Engine.RAPIDOCR,
    )
