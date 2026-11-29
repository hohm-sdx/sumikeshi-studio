# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""解析と出力を進める部品（backend）の、持ち主のスレッド（Owner）と Qt なしの小さい合図（Notice）のテスト（Qt なし）"""

import sys
import threading

import pytest

from sumikeshi_studio import backend


def owner() -> backend.Owner:
    """このスレッドを持ち主にし、頼まれた関数を pending にためる Owner"""
    pending = []
    made = backend.Owner(pending.append)
    made.pending = pending
    return made


def in_thread(fn):
    """fn を別のスレッドで動かし、結果か例外を返す"""
    got = []

    def run():
        try:
            got.append(fn())
        except Exception as e:  # noqa: BLE001  呼んだ側で確かめる
            got.append(e)

    t = threading.Thread(target=run)
    t.start()
    t.join(30)
    return got[0]


def test_notice_calls_receivers_in_order_until_disconnected():
    """小さい合図は、つないだ受け手を、つないだ順に、出した値で呼ぶ。切った受け手は呼ばない"""
    notice = backend.Notice(owner())
    got = []

    def first(*values):
        got.append(("first", values))

    notice.connect(first)
    notice.connect(lambda *a: got.append(("second", a)))
    notice.emit(1, "a")
    notice.disconnect(first)
    notice.emit(2, "b")
    assert got == [("first", (1, "a")), ("second", (1, "a")), ("second", (2, "b"))]
    with pytest.raises(ValueError):
        notice.disconnect(first)


def test_notice_is_emitted_only_on_owner_thread():
    """小さい合図を、持ち主のスレッドでないスレッドで出すと RuntimeError になり、受け手は呼ばれない（画面の部品を
    裏のスレッドで触らないため）。持ち主のスレッドに post で渡せば出せる"""
    made = owner()
    notice = backend.Notice(made)
    got = []
    notice.connect(got.append)
    error = in_thread(lambda: notice.emit("裏"))
    assert isinstance(error, RuntimeError) and got == []
    in_thread(lambda: made.post(lambda: notice.emit("渡した")))
    assert got == []  # post は、持ち主のスレッドで後で動かす
    for fn in made.pending:
        fn()
    assert got == ["渡した"]


def test_notice_keeps_going_when_receiver_fails(monkeypatch):
    """受け手が例外を出しても、例外を知らせて（sys.excepthook）、残りの受け手を呼ぶ（Qt の合図と同じ）"""
    reported = []
    monkeypatch.setattr(sys, "excepthook", lambda *info: reported.append(info[0]))
    notice = backend.Notice(owner())
    got = []

    def broken(value):
        raise KeyError(value)

    notice.connect(broken)
    notice.connect(got.append)
    notice.emit("値")
    assert reported == [KeyError] and got == ["値"]


def test_owner_thread_defaults_to_creating_thread():
    """持ち主のスレッドは、省くと作ったスレッド。check は、ほかのスレッドで RuntimeError"""
    made = owner()
    made.check()
    assert made.thread == threading.get_ident()
    assert isinstance(in_thread(made.check), RuntimeError)
    other = in_thread(lambda: backend.Owner(lambda fn: None))
    assert other.thread != threading.get_ident()
    with pytest.raises(RuntimeError):
        other.check()


def run_pending(made: backend.Owner) -> None:
    """持ち主のスレッドで動かすように頼まれた関数を、頼まれた順に動かす"""
    while made.pending:
        made.pending.pop(0)()


def test_background_calls_back_on_owner_thread(monkeypatch):
    """裏の処理は、別のスレッドで関数を動かし、結果か例外を、持ち主のスレッドで callback に渡す。動いている数は、
    callback を呼ぶまで数える。例外は、想定外の例外なら記録に残す"""
    reported = []
    monkeypatch.setattr(backend.crashlog, "report_unexpected", reported.append)
    made = owner()
    background = backend.Background(made)
    got, done = [], threading.Event()

    def work(x):
        got.append(("動いた", threading.get_ident() != made.thread))
        done.set()
        return x * 2

    background.run(work, 21, callback=lambda r, e: got.append((r, e)))
    assert done.wait(30)
    for _ in range(300):  # 裏のスレッドが post で頼むまで待つ
        if made.pending:
            break
        threading.Event().wait(0.01)
    assert background.running == 1 and got == [("動いた", True)]
    run_pending(made)
    assert background.running == 0 and got == [("動いた", True), (42, None)]

    def broken():
        raise KeyError("試験")

    finished = []
    background.run(broken, callback=lambda r, e: finished.append((r, type(e))))
    for _ in range(3000):
        if made.pending:
            break
        threading.Event().wait(0.01)
    run_pending(made)
    assert finished == [(None, KeyError)] and [type(e) for e in reported] == [KeyError]


def test_session_keeps_threads_until_they_end_and_waits_on_shutdown(monkeypatch):
    """Session は、起動の準備と出力のスレッドを持ち、終わったものは次に持つときに除く。ツールを終えるときは、動いて
    いるスレッドの終わりを待つ（始めていないスレッドは待たない）"""
    session = backend.Session(owner())
    gate = threading.Event()
    running = threading.Thread(target=lambda: gate.wait(30))
    ended = threading.Thread(target=lambda: None)
    not_started = threading.Thread(target=lambda: None)
    ended.start()
    ended.join()
    session.keep(ended)
    running.start()
    session.keep(running)
    session.keep(not_started)
    assert session.threads == [running, not_started]  # 終わった ended は除いた
    waited = []
    real_join = threading.Thread.join

    def join(self, timeout=None):
        waited.append((self, timeout))
        gate.set()
        real_join(self, timeout)

    monkeypatch.setattr(threading.Thread, "join", join)
    session.shutdown()
    assert waited == [(running, session.SHUTDOWN_WAIT)] and not running.is_alive()
