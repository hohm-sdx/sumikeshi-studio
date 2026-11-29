# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""画面に出す文の言語（日本語・英語）と、文にする関数（render）

画面に出す文は、文の型（message.Msg・Join。文の定義は texts.py）で持ち、画面に出すとき（部品を作るとき・通知を出す
とき）に render で今の言語の文にする。言語を決める前や、言語を切り替える前に文にしないため。

言語は、画面のプロセスの起動のとき（launcher.main）に choose_language で決める。解析のプロセスでは文にしない
（例外と注記は文の型で返す）ので、言語を渡さない。Qt を使わない。
"""

import ctypes
import os
import string
import sys

from .message import Join, Msg
from .texts import error_reason

JA, EN = "ja", "en"
LANGUAGES = (JA, EN)
# 開発とテストで言語を決める環境変数（ja・en）。設定と Windows の言語より先に使う
LANGUAGE_ENV = "SUMIKESHI_STUDIO_LANGUAGE"
JAPANESE_PRIMARY = (
    0x11  # Windows の言語の番号（LANGID）の、日本語の主な言語の番号（下の10ビット）
)

_language = JA


def language() -> str:
    """今の言語（JA・EN）"""
    return _language


def set_language(lang: str) -> None:
    """言語を決める（JA・EN のどちらか）"""
    global _language
    if lang not in LANGUAGES:
        raise ValueError(f"unknown language: {lang!r}")
    _language = lang


class MissingValue(KeyError):
    """文に差し込む値が足りない"""


def render(text: object) -> str:
    """文の型（message.Msg・Join）を、今の言語の文にする。文字列はそのまま、数とパスは文字にする

    Msg は、今の言語の文に値を差し込む（値の Msg と Join と、例外（文を持つ例外はその文、ほかは汎用の文）も、先に
    文にする）。単数と複数の組は、値 count が1なら単数。
    値が足りなければ MissingValue。Join は、区切りを文にして部分をつなぐ（None の部分は除く）。
    """
    if isinstance(text, Msg):
        return _render_msg(text)
    if isinstance(text, Join):
        return render(text.sep).join(render(p) for p in text.parts if p is not None)
    if isinstance(text, str):
        return text
    if isinstance(text, (int, float, os.PathLike)):
        return os.fspath(text) if isinstance(text, os.PathLike) else str(text)
    raise TypeError(f"cannot render: {text!r}")


def _value_text(value: object) -> object:
    """文に差し込む値。文の型は文にする。例外は、文を持つ例外ならその文、ほかの例外は汎用の文にする
    （texts.error_reason。例外の文（str()）は、ツールの利用者に出さない。文を持つ例外の str() は、記録のための repr）"""
    if isinstance(value, BaseException):
        return render(error_reason(value))
    if isinstance(value, (Msg, Join)):
        return render(value)
    return value


def _render_msg(msg: Msg) -> str:
    template = getattr(msg, _language)
    values = dict(msg.values)
    if isinstance(template, tuple):
        template = template[0] if values.get("count") == 1 else template[1]
    shown = {k: _value_text(v) for k, v in values.items()}
    try:
        return template.format(**shown)
    except KeyError as e:
        # 文はプログラムの誤りを示すもので、利用者には出さないので、英語で書く
        raise MissingValue(f"no value {e.args[0]} for {template!r}") from None


def field_names(text: str) -> list[str]:
    """文の中の {name} の名前（出てくる順。同じ名前が2回あれば2つ）。文の定義の検査に使う"""
    return [
        name for _, name, _, _ in string.Formatter().parse(text) if name is not None
    ]


def _ui_language_id() -> int:
    """Windows の表示の言語の番号（GetUserDefaultUILanguage。テストでは置き換える）"""
    return ctypes.WinDLL("kernel32").GetUserDefaultUILanguage()


def system_language() -> str:
    """Windows の表示の言語が日本語なら JA、それ以外は EN。Windows 以外（開発用の環境）は、環境変数の
    LC_ALL・LC_MESSAGES・LANG で同じように決める"""
    if sys.platform == "win32":
        try:
            primary = _ui_language_id() & 0x3FF
        except Exception:  # noqa: BLE001  関数がないなど。英語にする
            return EN
        return JA if primary == JAPANESE_PRIMARY else EN
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if value := os.environ.get(name):
            return JA if value.startswith("ja") else EN
    return EN


def choose_language(saved: str | None) -> str:
    """起動のときの言語：環境変数 SUMIKESHI_STUDIO_LANGUAGE、設定に選んだ言語（saved）、Windows の表示の言語の順"""
    for lang in (os.environ.get(LANGUAGE_ENV), saved):
        if lang in LANGUAGES:
            return lang
    return system_language()
