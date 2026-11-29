# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""画面とコマンドラインの両方に出す文の組み立て：解析と出力の値（注記・開けなかったファイル・出力の失敗・ページの
番号の範囲など）から、出す文（texts の定義）と差し込む値を決める

文にはしない（今の画面の言語に依存しない）。返すのは文の型（message.Msg・Join）で、文にするのは表示する直前の1か所
（i18n.render）。画面の部品（PySide6）を使わない。1つの画面だけに出す文は、その画面の表示の判断のモジュール
（reviewpresenter・exportpresenter・formspresenter）が決める。
"""

from collections.abc import Sequence

from . import texts
from .message import Join, Msg
from .notes import Note, NoteKind
from .review import Document

# ---------------------------------------------------------------- ファイルを開く


def skipped_note(skipped: Sequence[str]) -> Msg | None:
    """除いた墨消し済みのPDFがあったことを、メッセージに添える文（なければ None）"""
    return texts.Open.SKIPPED_NOTE(count=len(skipped)) if skipped else None


def open_failure_text(
    failed: list[Msg | str], opened: bool, skipped: Sequence[str] = ()
) -> Join:
    """開けなかったファイルがあったときの文。opened は、ほかに開いたファイルがあるか。除いた墨消し済みのPDFがあれば、
    1行空けて、その件数を添える"""
    head = texts.Open.FAILED_SOME if opened else texts.Open.FAILED_ALL
    tail = ("", skipped_note(skipped)) if skipped else ()
    return Join("\n", (head, *failed, *tail))


# ---------------------------------------------------------------- 解析の結果の注記


def note_text(notes: Sequence[Note]) -> Join | None:
    """解析の結果の注記（notes.Note の並び）の文（「⚠ 要確認」の後の文）。注記がなければ None"""
    if not notes:
        return None
    return Join(texts.Notes.SEPARATOR, tuple(_note_sentence(n) for n in notes))


def _note_sentence(note: Note) -> Msg:
    """注記1つの文。欄と様式の名前は、括弧で囲んで並べる（英語は "" で囲む）"""
    names = list(note.names)
    if note.kind == NoteKind.UNKNOWN_FORM:
        return texts.Notes.UNKNOWN_FORM
    if note.kind == NoteKind.SIMILAR_FORMS:
        if len(names) == 2:
            return texts.Notes.SIMILAR_TWO_FORMS(first=names[0], second=names[1])
        return texts.Notes.SIMILAR_FORMS(
            names=texts.quoted(names, title=True), first=names[0]
        )
    if note.kind == NoteKind.PAPERS:
        return texts.Notes.PAPERS(count=len(names), names=texts.names(names))
    if note.kind == NoteKind.MANY_PAPERS:
        return texts.Notes.MANY_PAPERS(count=note.count)
    if note.kind == NoteKind.OTHER_PAPER:
        return texts.Notes.OTHER_PAPER
    if note.kind == NoteKind.VARIANT:
        return texts.Notes.VARIANT(name=names[0])
    if note.kind == NoteKind.FIELDS:
        return texts.Notes.FIELDS(names=texts.quoted(names), count=len(names))
    return texts.Notes.ALL_FIELDS


# ---------------------------------------------------------------- 出力


def failure_text(doc: Document, error: Msg | Join) -> Msg:
    """1ファイルを出力できなかったときの行（墨消しの画面の結果と、コマンドラインの出力）"""
    return texts.Export.FAILED(name=doc.label, error=error)


def page_ranges(nums: list[int]) -> Join:
    """ページの番号を、続くものは「3〜5」とまとめて並べる（例：1、3〜5、8）

    画面とコマンドラインに出す番号は、すべてこの形にする。作業ログの番号は、まとめずに1つずつ「, 」でつなぐ
    （exportlog.page_list）。
    """
    parts: list[object] = []
    start = None
    for i, n in enumerate(nums):
        if start is None:
            start = n
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            parts.append(
                n if n == start else texts.Punctuation.PAGE_RANGE(start=start, end=n)
            )
            start = None
    return texts.names(parts)


# ---------------------------------------------------------------- 様式の操作の結果


def done_with_warnings(done: object, warnings: list[object]) -> Join:
    """様式の保存・削除などはできたが、その後の処理でできなかったことがあるときの文（起動の画面と、導入のときに様式を
    入れる処理）。done は、できたことの文"""
    bullets = (texts.Punctuation.BULLET(item=w) for w in warnings)
    return Join("\n", (texts.Forms.DONE_BUT(done=done), *bullets))
