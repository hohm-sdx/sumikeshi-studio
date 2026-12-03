# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""解析の依頼の判断：依頼の順を決める部品（Dispatcher）と、同時に動いていた処理を数える台帳（Ledger）

どちらも、Qt もスレッドも使わない。外側の層（backend.Analyzer）が、できごと（依頼が来た・出した・結果を受け取った・
処理が終わった）を知らせ、Dispatcher が返す指示のとおりに、解析のプロセスに処理を出す。そのため、判断を、スレッドなしの
決まったできごとの並びで確かめられる。

数には2つの時点があるので、部品を2つに分ける。Dispatcher の「出した依頼」は、画面のスレッドが結果を受け取った時点で
減り、Ledger の「出してまだ終わっていない処理」は、処理が終わった時点（処理の終わりを知らせるスレッド）で減る。
Dispatcher は画面のスレッドだけから、Ledger はロックの中だけから呼ぶ。
"""

import dataclasses
from collections import deque
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .analysis import AnalysisJob


@dataclass(frozen=True)
class SendPage:
    """ページの解析の依頼 job を、解析のプロセスに出す（出したら Dispatcher.page_sent を呼ぶ）"""

    token: object
    job: AnalysisJob


@dataclass(frozen=True)
class SendCall:
    """待たせていた call を、解析のプロセスに出す（出したら Dispatcher.call_sent を呼ぶ）"""

    fn: Callable
    args: tuple
    callback: Callable


@dataclass(frozen=True)
class Shrink:
    """解析のプロセスを終えて、1つで立ち上げ直す（済んだら Dispatcher.shrunk を呼ぶ）"""


class CallPlan(Enum):
    """call を頼まれたときの扱い"""

    SEND = "send"  # すぐに出す（出したら Dispatcher.call_sent を呼ぶ）
    WAIT = "wait"  # 1ページずつの依頼が終わるまで待たせた（後で SendCall の指示が出る）
    NOT_STARTED = (
        "not_started"  # 解析のプロセスがないので、起動できなかったとして知らせる
    )


class CrashPlan(Enum):
    """解析のプロセスが途中で終わったページの扱い"""

    RETRY = "retry"  # 列に入れ直した（次の指示を聞き直す）
    FAIL = "fail"  # やり直さない（処理できないページとして知らせる）


class Dispatcher:
    """解析の依頼の順を決める部品

    依頼は列に置き、解析のプロセスには空いた数だけ出す。まとめて出すと、回したページや開き直したファイルの解析が、
    先に出したすべての依頼の後になるため。新しい依頼は列の先頭に入れる。

    外側の層は、依頼が来るたびと結果を受け取るたびに、next_step を None が返るまで聞いて、その指示を実行する。
    started は、解析のプロセスがあるか（外側の層の executor があるか）。
    """

    def __init__(self) -> None:
        self.processes = 1  # 解析のプロセスの数
        self.queue: deque[tuple[object, AnalysisJob]] = deque()  # 待っている依頼
        # 解析のプロセスに出して、まだ結果を受け取っていない依頼（解析の依頼は AnalysisJob、call は None）。出した
        # 処理の印（外側の層の Future）で引く
        self.sent: dict[Hashable, AnalysisJob | None] = {}
        # 1ページずつの依頼が動いているあいだに頼まれた call（fn, args, callback）。その依頼が終わってから出す
        self.waiting_calls: deque[tuple[Callable, tuple, Callable]] = deque()
        # clear の回数。それより前に出した依頼は、解析のプロセスが途中で終わっても、やり直さない
        self.cleared = 0
        # 解析のプロセスを1つに減らす途中。出した依頼と call の結果を受け取るまで、新しい依頼を出さない
        self.shrinking = False

    @property
    def running(self) -> int:
        """出して、まだ結果を受け取っていない解析の依頼の数"""
        return sum(job is not None for job in self.sent.values())

    @property
    def calling(self) -> int:
        """出して、まだ結果を受け取っていない call の数"""
        return sum(job is None for job in self.sent.values())

    @property
    def alone_running(self) -> bool:
        """ほかの依頼と同時に動かさない依頼（AnalysisJob.alone）が、まだ結果を受け取っていない"""
        return any(job is not None and job.alone for job in self.sent.values())

    # ---------------------------------------------------------------- できごと

    def submit(self, token, jobs: list[AnalysisJob]) -> None:
        """依頼を列の先頭に入れる（回したページを、待っているページより先に解析する）"""
        self.queue.extendleft((token, job) for job in reversed(jobs))

    def clear(self) -> None:
        """待っている依頼を取り消す。出した依頼の結果は届く（呼ぶ側が番号で見分けて捨てる）"""
        self.queue.clear()
        self.cleared += 1

    def stop(self) -> None:
        """解析のプロセスを止める：待っている依頼と、待たせた call を消す"""
        self.queue.clear()
        self.waiting_calls.clear()

    def prioritize(self, token, index: int) -> None:
        """表示したページ（index）とそれより後のページを、待っているほかの依頼より先に解析する

        先のページへ飛んだときに、解析が順に届くまで待たないようにする（順に待つと、それより前のページの解析が
        すべて済むまで待つことになる）。そこから順にめくっても待たないよう、後のページもまとめて前に出す。
        それぞれの中では今の順を保つ。そのページを待っていなければ（解析中・解析済み）何もしない。
        """
        ahead = [(t, job) for t, job in self.queue if t == token and job.index >= index]
        if not any(job.index == index for _, job in ahead):
            return
        rest = [
            (t, job) for t, job in self.queue if not (t == token and job.index >= index)
        ]
        self.queue = deque(ahead + rest)

    def limit_to_one(self, started: bool) -> bool:
        """メモリが少ないとき：解析のプロセスを1つにする途中にする（出した依頼と call の結果を受け取ってから、
        next_step が Shrink を返す）。プロセスの数は戻さない。1つのときと、解析のプロセスがないときは何もせず False"""
        if self.processes <= 1 or not started:
            return False
        self.processes = 1
        self.shrinking = True
        return True

    def call(self, fn: Callable, args: tuple, callback: Callable, started: bool):
        """call を頼まれた：すぐに出すか、1ページずつの依頼が終わるまで待たせるか、起動できなかったとするか"""
        if not started:
            return CallPlan.NOT_STARTED
        if self.alone_running:
            self.waiting_calls.append((fn, args, callback))
            return CallPlan.WAIT
        return CallPlan.SEND

    def page_sent(self, handle: Hashable, job: AnalysisJob) -> None:
        """ページの解析の依頼を出した（handle は、出した処理の印）"""
        self.sent[handle] = job

    def call_sent(self, handle: Hashable) -> None:
        """call を出した"""
        self.sent[handle] = None

    def received(self, handle: Hashable) -> None:
        """出した依頼か call の結果を受け取った"""
        del self.sent[handle]

    def shrunk(self) -> None:
        """解析のプロセスを1つで立ち上げ直した"""
        self.shrinking = False

    def crashed(
        self, token, job: AnalysisJob, together: int, cleared: int, started: bool
    ) -> CrashPlan:
        """解析のプロセスが途中で終わったページ job の扱い。together は、終わったときに出していた処理の数（Ledger）、
        cleared は、その依頼を出したときの clear の回数、started は、作り直した後に解析のプロセスがあるか

        待っている依頼を取り消した（開き直した・閉じた）後と、解析のプロセスを止めた後は、やり直さない。やり直すときは、
        列の先頭（すでに並んでいる1ページずつの依頼の後ろ）に入れる。
        """
        if started and cleared == self.cleared:
            if together > 1 and not job.alone:
                # ほかのページ・call で出した処理・出力の墨消しと同時に動いていたので、どれが原因か分からない。
                # やり直しの数に入れずに、1ページずつやり直す（同時にやり直すと、原因のページがまた終わったときに、
                # ほかのページも「処理できません」になるため）
                self._requeue_alone(token, dataclasses.replace(job, alone=True))
                return CrashPlan.RETRY
            if not job.retried:
                # このページの解析だけで終わったか、1ページずつで出した依頼が終わった（出力の墨消しと同時でも。
                # 数に入れずにやり直し続けないため）。このページが原因とみなし、1回だけ、1ページずつでやり直す
                self._requeue_alone(
                    token, dataclasses.replace(job, retried=True, alone=True)
                )
                return CrashPlan.RETRY
        return CrashPlan.FAIL

    def _requeue_alone(self, token, job: AnalysisJob) -> None:
        at = 0
        while at < len(self.queue) and self.queue[at][1].alone:
            at += 1
        self.queue.insert(at, (token, job))

    # ---------------------------------------------------------------- 指示

    def next_step(self, started: bool) -> SendPage | SendCall | Shrink | None:
        """次に実行する指示（なければ None）

        1つに減らす途中で、出した依頼と call の結果をすべて受け取っていれば、立ち上げ直す。1ページずつの依頼が動いて
        いなければ、待たせた call を出す（1つに減らす途中でも出す）。待っている依頼は、1つに減らす途中でなく、空いた
        解析のプロセスがあるときに出す。1ページずつの依頼は、ほかの依頼と call が動いていないときにだけ出し、動いている
        あいだは、ほかの依頼を出さない（出力の墨消しは数えない。出力のスレッドが出すため）。
        """
        if not started:
            return None
        if self.shrinking and not self.running and not self.calling:
            return Shrink()
        if not self.alone_running and self.waiting_calls:
            return SendCall(*self.waiting_calls.popleft())
        if self.shrinking or not self.queue or self.running >= self.processes:
            return None
        token, job = self.queue[0]
        if self.alone_running or (job.alone and (self.running or self.calling)):
            return None
        self.queue.popleft()
        return SendPage(token, job)


class Ledger:
    """同時に動いていた処理を数える台帳

    解析のプロセスの組（外側の層の executor）ごとに、出してまだ終わっていない処理（解析の依頼・call・出力の墨消し）を
    数える。組が途中で終わったときに、どのページが原因かを決めるのに使う。外側の層が、ロックの中で呼ぶ（処理を出す
    スレッドと、処理の終わりを知らせるスレッドの両方から呼ばれるため）。

    出している途中（submit から戻る前）の処理も数える。submit から戻る前に組が終わると、ほかの処理が先に終わったと
    知らされ、その時点でまだ数えていない処理を数え落とすため。
    """

    def __init__(self) -> None:
        self.live: dict[
            Hashable, set[Hashable]
        ] = {}  # 組ごとの、出して終わっていない処理
        self.submitting: dict[Hashable, int] = {}  # 組ごとの、出している途中の処理の数
        # 途中で終わった組の、終わったときに出していた処理の数（その組の処理がすべて終わるまで覚える）
        self.ended: dict[Hashable, int] = {}
        # 途中で終わって失敗したページの解析の依頼ごとの、その数（1つなら、そのページが原因とわかる）
        self.together: dict[Hashable, int] = {}

    def begin(self, group: Hashable) -> None:
        """組 group に、処理を出し始める"""
        self.submitting[group] = self.submitting.get(group, 0) + 1

    def submitted(self, group: Hashable, handle: Hashable | None) -> None:
        """組 group に出し終えた。handle は出した処理の印（出せなかったときは None）"""
        self.submitting[group] -= 1
        if handle is not None:
            self.live.setdefault(group, set()).add(handle)
        self._forget(group)

    def settled(
        self, group: Hashable, handle: Hashable, broken: bool, page: bool
    ) -> None:
        """組 group の処理 handle が終わった。broken は、組が途中で終わったために失敗したか、page は、ページの解析の
        依頼か。組が途中で終わると、出していた処理がすべて、続けて失敗する。最初の1つが終わるときの数が、終わったときに
        出していた処理の数"""
        live = self.live.get(group, set())
        if broken:
            count = self.ended.setdefault(
                group, len(live) + self.submitting.get(group, 0)
            )
            if page:
                self.together[handle] = count
        live.discard(handle)
        self._forget(group)

    def take_together(self, handle: Hashable) -> int:
        """失敗したページの解析の依頼 handle の、終わったときに出していた処理の数を取り出す（残っていなければ1。出せ
        なかった依頼も1）"""
        return self.together.pop(handle, 1)

    def _forget(self, group: Hashable) -> None:
        """組に出した処理がすべて終わったら、その組の数を消す"""
        if not self.live.get(group) and not self.submitting.get(group):
            self.live.pop(group, None)
            self.submitting.pop(group, None)
            self.ended.pop(group, None)
