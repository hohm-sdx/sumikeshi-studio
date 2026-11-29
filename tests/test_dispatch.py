# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""解析の依頼の順を決める部品と、同時に動いていた処理を数える台帳（dispatch）を、スレッドなしのできごとの並びで確かめる"""

import dataclasses
from pathlib import Path

from sumikeshi_studio import imaging, ocr
from sumikeshi_studio.analysis import AnalysisJob
from sumikeshi_studio.dispatch import (
    CallPlan,
    CrashPlan,
    Dispatcher,
    Ledger,
    SendCall,
    SendPage,
    Shrink,
)


def job(index: int, alone: bool = False, retried: bool = False) -> AnalysisJob:
    source = imaging.SourcePage(Path("a.pdf"), index, 200.0)
    return AnalysisJob(
        index, source, None, ocr.Engine.RAPIDOCR, (), retried=retried, alone=alone
    )


class Outer:
    """外側の層の代わり：指示を受け取ったとおりに出したことを知らせ、出したものを記録する"""

    def __init__(self, dispatcher: Dispatcher):
        self.d = dispatcher
        self.sent: list[tuple[str, object]] = []  # (出した処理の印, 指示)
        self.shrunk = 0
        self.number = 0

    def pump(self, started: bool = True) -> list[object]:
        """next_step を、指示がなくなるまで聞いて実行する。実行した指示の並びを返す"""
        done = []
        while (step := self.d.next_step(started)) is not None:
            done.append(step)
            if isinstance(step, Shrink):
                self.shrunk += 1
                self.d.shrunk()
            elif isinstance(step, SendPage):
                self.d.page_sent(self.handle(step), step.job)
            elif isinstance(step, SendCall):
                self.d.call_sent(self.handle(step))
        return done

    def handle(self, step) -> str:
        self.number += 1
        name = f"h{self.number}"
        self.sent.append((name, step))
        return name


def indexes(steps) -> list[int]:
    return [s.job.index for s in steps if isinstance(s, SendPage)]


def queued(d: Dispatcher) -> list[int]:
    return [j.index for _, j in d.queue]


def test_pages_are_sent_up_to_processes_and_new_requests_go_first():
    """依頼は列に置き、解析のプロセスの数だけ出す。新しい依頼は列の先頭に入れ、空いたら先に出す。解析のプロセスが
    なければ（立ち上げる前・止めた後）、何も出さない"""
    d = Dispatcher()
    d.processes = 2
    outer = Outer(d)
    d.submit("t", [job(0), job(1), job(2)])
    assert outer.pump(started=False) == [] and queued(d) == [0, 1, 2]
    assert indexes(outer.pump()) == [0, 1]
    assert queued(d) == [2] and (d.running, d.calling) == (2, 0)
    d.submit("t", [job(5), job(6)])
    assert outer.pump() == [] and queued(d) == [5, 6, 2]
    d.received("h1")
    assert indexes(outer.pump()) == [5]
    assert queued(d) == [6, 2] and d.running == 2


def test_prioritize_moves_shown_page_and_later_pages_ahead():
    """表示したページとそれより後の同じファイルのページを、ほかの待っている依頼より先にする（それぞれの中の順は保つ）。
    そのページを待っていなければ、何も変えない"""
    d = Dispatcher()
    d.submit("a", [job(0), job(1), job(2), job(3)])
    d.submit("b", [job(10)])
    d.prioritize("a", 2)
    assert queued(d) == [2, 3, 10, 0, 1]
    d.prioritize("a", 7)
    assert queued(d) == [2, 3, 10, 0, 1]


def test_clear_and_stop():
    """clear は待っている依頼を消し、回数を1つ増やす。stop は待っている依頼と待たせた call を消す"""
    d = Dispatcher()
    d.submit("t", [job(0)])
    d.clear()
    assert (queued(d), d.cleared) == ([], 1)
    d.submit("t", [job(1)])
    d.page_sent("p", job(9, alone=True))
    assert d.call(len, ("x",), print, started=True) is CallPlan.WAIT
    d.stop()
    assert (queued(d), list(d.waiting_calls)) == ([], [])


def test_call_is_sent_at_once_waits_for_alone_job_or_fails_before_start():
    """call は、解析のプロセスがなければ起動できなかった扱いにし、1ページずつの依頼が動いていれば待たせ、それ以外は
    すぐに出す。待たせた call は、1ページずつの依頼の結果を受け取った後に、待っているページより先に出す"""
    d = Dispatcher()
    d.processes = 2
    outer = Outer(d)
    assert d.call(len, ("x",), print, started=False) is CallPlan.NOT_STARTED
    assert d.call(len, ("x",), print, started=True) is CallPlan.SEND
    d.submit("t", [job(0, alone=True), job(1)])
    d.call_sent("c1")
    assert outer.pump() == []  # call が動いているので、1ページずつの依頼を出さない
    d.received("c1")
    assert indexes(outer.pump()) == [0]
    assert outer.pump() == [] and d.alone_running
    assert d.call(sorted, ([2, 1],), print, started=True) is CallPlan.WAIT
    d.received(outer.sent[-1][0])
    steps = outer.pump()
    assert [type(s) for s in steps] == [SendCall, SendPage]
    assert steps[0] == SendCall(sorted, ([2, 1],), print) and indexes(steps) == [1]


def test_alone_job_waits_for_others_and_blocks_later_jobs():
    """1ページずつの依頼は、ほかの依頼と call が動いていないときにだけ出し、動いているあいだは、ほかの依頼を出さない"""
    d = Dispatcher()
    d.processes = 2
    outer = Outer(d)
    d.submit("t", [job(0)])
    assert indexes(outer.pump()) == [0]
    d.submit("t", [job(1, alone=True), job(2)])
    assert outer.pump() == []
    d.received("h1")
    assert indexes(outer.pump()) == [1]
    assert outer.pump() == [] and queued(d) == [2]
    d.received("h2")
    assert indexes(outer.pump()) == [2]


def test_limit_to_one_waits_for_sent_jobs_and_calls_then_shrinks_once():
    """メモリが少ないときは、解析のプロセスを1つにする。出した依頼と call の結果をすべて受け取ってから1回だけ立ち上げ
    直す指示を出し、そのあいだは新しい依頼を出さない（待たせた call は出す）。1つのときと、立ち上げる前は何もしない"""
    d = Dispatcher()
    assert d.limit_to_one(started=True) is False
    d.processes = 2
    assert d.limit_to_one(started=False) is False and d.processes == 2
    outer = Outer(d)
    d.submit("t", [job(0), job(1), job(2)])
    outer.pump()
    d.call_sent("c")
    assert d.limit_to_one(started=True) is True
    assert (d.processes, d.shrinking) == (1, True)
    d.received("h1")
    d.received("h2")
    assert outer.pump() == [] and queued(d) == [2]
    d.received("c")
    steps = outer.pump()
    assert isinstance(steps[0], Shrink) and indexes(steps) == [2]
    assert outer.shrunk == 1 and not d.shrinking


def test_crashed_page_is_retried_alone_once_unless_cleared_or_stopped():
    """解析のプロセスが途中で終わったページ：ほかの処理と同時に動いていたなら、やり直しの数に入れずに1ページずつで
    やり直す。そのページだけで終わったなら、1回だけ、1ページずつでやり直す。やり直した後にまた終わったとき、待って
    いる依頼を取り消した後のとき、解析のプロセスを止めた後のときは、やり直さない。やり直す依頼は、列の先頭（すでに
    並んでいる1ページずつの依頼の後ろ）に入れる"""
    d = Dispatcher()
    d.submit("t", [job(7, alone=True), job(8)])
    assert (
        d.crashed("t", job(0), together=2, cleared=0, started=True) is CrashPlan.RETRY
    )
    assert d.queue[1] == ("t", job(0, alone=True))
    assert (
        d.crashed("t", job(1), together=1, cleared=0, started=True) is CrashPlan.RETRY
    )
    assert d.queue[2] == ("t", job(1, retried=True, alone=True))
    assert queued(d) == [7, 0, 1, 8]
    # 1ページずつで出した依頼は、同時に動いていた処理があっても、やり直しの数に入れる
    retried = job(2, retried=True, alone=True)
    assert (
        d.crashed("t", retried, together=2, cleared=0, started=True) is CrashPlan.FAIL
    )
    alone = job(3, alone=True)
    assert d.crashed("t", alone, together=2, cleared=0, started=True) is CrashPlan.RETRY
    assert ("t", dataclasses.replace(alone, retried=True)) in d.queue
    d.clear()
    assert d.crashed("t", job(4), together=1, cleared=0, started=True) is CrashPlan.FAIL
    assert (
        d.crashed("t", job(5), together=1, cleared=1, started=False) is CrashPlan.FAIL
    )
    assert queued(d) == []


def test_ledger_counts_jobs_running_together_when_group_ends():
    """台帳：組（executor）ごとに、出して終わっていない処理を数える。組が途中で終わると、最初に終わった処理のときの数
    （出している途中の処理を含む）を、その組の処理がすべて終わるまで覚え、ページの解析の依頼には、その数を残す
    （受け取るときに1回だけ取り出す。残っていなければ1）。組の処理がすべて終わったら、その組の数を消す"""
    ledger = Ledger()
    ledger.begin("g")
    ledger.submitted("g", "p1")
    ledger.begin("g")
    ledger.submitted("g", "c1")
    ledger.begin("g")  # 出している途中
    assert (ledger.live, ledger.submitting) == ({"g": {"p1", "c1"}}, {"g": 1})
    ledger.settled("g", "p1", broken=True, page=True)
    assert ledger.ended == {"g": 3} and ledger.together == {"p1": 3}
    ledger.submitted("g", "p2")
    ledger.settled("g", "c1", broken=True, page=False)
    ledger.settled("g", "p2", broken=True, page=True)
    assert ledger.together == {"p1": 3, "p2": 3}
    assert (ledger.live, ledger.submitting, ledger.ended) == ({}, {}, {})
    assert ledger.take_together("p1") == 3 and ledger.take_together("p1") == 1
    assert ledger.take_together("other") == 1


def test_ledger_forgets_group_when_submit_fails_or_jobs_end_normally():
    """出せなかった処理（submit が例外を出した）は、出している途中の数から外す。ふつうに終わった処理は、数を残さない"""
    ledger = Ledger()
    ledger.begin("g")
    ledger.submitted("g", None)
    assert (ledger.live, ledger.submitting) == ({}, {})
    ledger.begin("g")
    ledger.submitted("g", "p")
    ledger.settled("g", "p", broken=False, page=True)
    assert (ledger.live, ledger.ended, ledger.together) == ({}, {}, {})
