# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""解析の結果の注記（画面で確かめてほしいこと）を、種類と値で持つ形

解析は、注記を文にしない。画面は、表示するときに、注記を画面の言語の文にする（wording.note_text）。解析の
プロセスから届いた結果を、画面の言語によらずに持てるようにするため。
"""

from dataclasses import dataclass
from enum import StrEnum


class NoteKind(StrEnum):
    """注記の種類。値（Note.names・Note.count）の意味は、種類ごとに決まる"""

    # 様式を判別できず、墨消ししていない
    UNKNOWN_FORM = "unknown_form"
    # names の様式のどれか題名で決められず、先頭の様式で墨消しした
    SIMILAR_FORMS = "similar_forms"
    # names の帳票が写っている（2枚以上。同じ様式なら同じ名前が重なる）
    PAPERS = "papers"
    # 用紙が多く、count 枚を超える分は墨消ししていない
    MANY_PAPERS = "many_papers"
    # 様式を判別できない用紙も写っていて、その用紙は墨消ししていない
    OTHER_PAPER = "other_paper"
    # names[0] の様式のバリエーションのため、範囲がずれているおそれがある
    VARIANT = "variant"
    # names の欄（重なりのない、確かめる必要の高い順）の範囲が、欄に合っていないおそれがある
    FIELDS = "fields"
    # すべての欄の範囲が、欄に合っていないおそれがある
    ALL_FIELDS = "all_fields"


@dataclass(frozen=True)
class Note:
    """注記1つ。1ページの注記は、この並び（tuple）で持ち、画面は並びの順に文をつなぐ"""

    kind: NoteKind
    names: tuple[str, ...] = ()
    count: int = 0
