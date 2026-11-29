# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""画面とコマンドラインに出す文の型：1つの文（Msg）と、文や行をつなぐもの（Join）と、利用者に示す文を持つ例外（TextError）

文の定義（日本語と英語の文）は texts.py に、今の言語の文にする関数（render）は i18n.py にある。表示の判断をする
モジュールは、このモジュールの型と texts.py の定義だけを使い、文にしない。文にするのは、表示する直前の1か所だけ。
"""

import dataclasses
from dataclasses import dataclass


class _NotText:
    """文にする前の型。文字列として使おうとしたら（str()・f 文字列・% の書式。f 文字列も、書式を指定しなければ
    str() を通る）、文にし忘れたとして止める（型を検査する道具がないため、実行の時点で見つける）"""

    # 文はプログラムの誤りを示すもので、利用者には出さないので、英語で書く
    def __str__(self) -> str:
        raise TypeError(f"not rendered; use i18n.render: {self!r}")


@dataclass(frozen=True, repr=True)
class Msg(_NotText):
    """1つの文。言語ごとの文（単数と複数で分けるときは (単数, 複数) の組。値 count で選ぶ）と、差し込む値

    定義（値なし）を、値を渡して呼ぶと、値を持った Msg を返す（例：texts.Export.FAILED(name=…, error=…)）。値には、
    文字列・数・パスと、ほかの Msg・Join を入れられる。
    """

    ja: str | tuple[str, str]
    en: str | tuple[str, str]
    values: tuple[tuple[str, object], ...] = ()

    def __call__(self, **values: object) -> Msg:
        return dataclasses.replace(self, values=tuple(values.items()))


@dataclass(frozen=True, repr=True)
class Join(_NotText):
    """文や行をつないだもの。sep は区切り（言語で変わる区切りは Msg、変わらない区切りは文字列。例："\\n"）。parts の
    None は除く"""

    sep: Msg | str
    parts: tuple[object, ...]


class TextError(Exception):
    """利用者に示す文（文の型）を持つ例外。画面とコマンドラインが、表示するときに文にする

    文は args の初めに入れる（解析のプロセスから画面のプロセスへ pickle で渡すとき、Exception は args で作り直すため。
    サブクラスがほかの値を持つときも、args に入れる）。str() は、記録に書くための、言語によらない文の型の repr にする。
    """

    def __init__(self, text: Msg | Join, *args: object):
        super().__init__(text, *args)

    @property
    def text(self) -> Msg | Join:
        """利用者に示す文"""
        return self.args[0]

    def __str__(self) -> str:
        return repr(self.text)
