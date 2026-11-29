# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""前のバージョンの設定のファイル（Qt の QSettings が書いた INI）を読む

新しいバージョンに替えた後、prefs が前の設定の値を使うために読む。鍵の意味は知らない。読むのは、Qt 6 が文字列（NUL を
含む文字列は @String(…)）・文字列の一覧・真偽（true・false の文字列）・バイト列（@ByteArray(…)）・空の一覧（@Invalid()）を
書く形だけ。Qt が書かない形の値（閉じていない引用符、末尾の円記号、引用符の外のセミコロン、知らないエスケープ、ほかの
@ で始まる値）は、読めないとして返さない。
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

# \ の後の1文字のエスケープ
ESCAPES = {
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    '"': '"',
    "?": "?",
    "'": "'",
    "\\": "\\",
}
# 数で書いた文字（\x の後の16進数か、8進数）と、1文字のエスケープ
ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]+)|([0-7]+)|(.))", re.DOTALL)
MAX_CODE = 0x10FFFF
BYTES_START, STRING_START, END = "@ByteArray(", "@String(", ")"
EMPTY = "@Invalid()"  # Qt が空の一覧と値のない項目を書く形
GENERAL = "General"  # Qt が節のない鍵を書く節
SPACES = " \t"


class Unreadable(ValueError):
    """Qt が書かない形の値"""


def read(path: Path) -> dict[str, str | list[str] | bytes | None]:
    """INI のファイルの値を「節/鍵」ごとに返す。値は文字列・文字列の一覧・バイト列、空の一覧は None。
    読めない値の鍵は含めない。同じ鍵が2回あれば後の値（Qt と同じ）。ファイルがないか、UTF-8 として読めなければ空。
    先頭の BOM は除く（ほかのソフトで書き換えると付くことがある。Qt の QSettings も除いて読む）。開けなければ OSError"""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return {}
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {}
    values: dict[str, str | list[str] | bytes | None] = {}
    section = ""
    # 改行だけで分ける（str.splitlines は、Qt が改行と見なさない文字でも分けるため）
    for line in re.split(r"\r\n|\r|\n", text):
        line = line.strip(SPACES)
        if not line or line.startswith(";"):  # 空の行と、Qt のコメントの行
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        key, equals, raw = line.partition("=")
        key = key.strip(SPACES)
        if not equals or not key:
            continue
        if section and section != GENERAL:
            key = f"{section}/{key}"
        try:
            values[key] = parse_value(raw)
        except Unreadable:
            values.pop(key, None)
    return values


def parse_value(raw: str) -> str | list[str] | bytes | None:
    """「=」の後の書き方を値にする。引用符の外のカンマがあれば文字列の一覧（要素が1つの一覧は、Qt が文字列として書く）。
    読めなければ Unreadable"""
    items = split_items(raw)
    if len(items) > 1:
        return [list_item(i) for i in items]
    return single(items[0])


def split_items(raw: str) -> list[str]:
    """エスケープと引用符を戻し、引用符の外のカンマで分ける"""
    items: list[str] = []
    item = Item()
    in_quotes = False
    i = skip_spaces(raw, 0)
    while i < len(raw):
        c = raw[i]
        if c == "\\":
            char, i = unescape_at(raw, i)
            item.chars.append(char)
            item.keep = len(item.chars)
        elif c == '"':
            in_quotes, item.quoted = not in_quotes, True
            i = i + 1 if in_quotes else skip_spaces(raw, i + 1)
        elif in_quotes or c not in ",;":
            item.chars.append(c)
            i += 1
        elif c == ",":
            items.append(item.text())
            item = Item()
            i = skip_spaces(raw, i + 1)
        else:
            raise Unreadable  # 引用符の外のセミコロン（Qt は、セミコロンを含む値を引用符で囲む）
    if in_quotes:
        raise Unreadable
    items.append(item.text())
    return items


@dataclass
class Item:
    """一覧の要素（一覧でなければ値）の書きかけ"""

    chars: list[str] = field(default_factory=list)  # 戻した文字（1文字ずつ）
    keep: int = 0  # 末尾の空白を除かない長さ（エスケープで書いた文字まで）
    # 引用符で囲んだ部分がある（Qt の決まり：そのときは末尾の空白を除かない）
    quoted: bool = False

    def text(self) -> str:
        """要素の文字列（引用符で囲んでいなければ、末尾の空白を除く）"""
        text = "".join(self.chars)
        if self.quoted:
            return text
        return text[: self.keep] + text[self.keep :].rstrip(SPACES)


def skip_spaces(raw: str, i: int) -> int:
    """i から空白を飛ばした位置"""
    while i < len(raw) and raw[i] in SPACES:
        i += 1
    return i


def unescape_at(raw: str, i: int) -> tuple[str, int]:
    """raw[i] の円記号から始まるエスケープを1文字に戻し、その文字と次の位置を返す"""
    m = ESCAPE.match(raw, i)
    if m is None:
        raise Unreadable  # 末尾の円記号
    hex_digits, oct_digits, char = m.groups()
    if char is not None:
        if char not in ESCAPES:
            raise Unreadable
        return ESCAPES[char], m.end()
    code = int(hex_digits, 16) if hex_digits is not None else int(oct_digits, 8)
    if code > MAX_CODE:
        raise Unreadable
    return chr(code), m.end()


def single(text: str) -> str | bytes | None:
    """1つの値：@@ で始まれば @ を1つ除いた文字列、@String(…) なら中の文字列、@ByteArray(…) ならバイト列、@Invalid()
    なら None"""
    if text.startswith("@@"):
        return text[1:]
    if text == EMPTY:
        return None
    if text.startswith(STRING_START) and text.endswith(END):
        return text[len(STRING_START) : -len(END)]
    if text.startswith(BYTES_START) and text.endswith(END):
        try:
            return text[len(BYTES_START) : -len(END)].encode("latin-1")
        except UnicodeEncodeError:
            raise Unreadable from None  # 1バイトにできない文字
    if text.startswith("@"):
        raise Unreadable  # このツールの設定が使わない型（@Variant(…) など）
    return text


def list_item(text: str) -> str:
    """一覧の要素（文字列だけを読む）"""
    item = single(text)
    if not isinstance(item, str):
        raise Unreadable
    return item
