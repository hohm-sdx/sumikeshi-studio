# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""出力の計画：開いたファイルをどこに出力するか（出力先の名前）と、出力できるか（元のファイルに上書きしないこと、出力先の
パスの長さ）

墨消しの画面とコマンドラインの両方が使う。文は作らない。出力できない理由は種類（Refusal）で持ち、文は exportpresenter が作る。
重いライブラリを読み込むモジュール（export）は、使う関数の中でだけ読み込む。
"""

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .review import Document, export_targets


class Refusal(StrEnum):
    """出力できない理由"""

    # 出力先のどれかが、開いたファイルのどれかと同じファイル
    OVERWRITES_INPUT = "overwrites_input"
    # 出力するファイルのすべての出力先のパスが長すぎる（ExportPlan.too_long に、そのファイルと出力先を入れる）
    ALL_TOO_LONG = "all_too_long"


@dataclass(frozen=True)
class ExportPlan:
    jobs: list[tuple[Document, Path]]  # 出力するファイルと出力先
    refusal: Refusal | None = None  # 出力できない理由（None なら出力できる）
    existing: list[Path] = field(default_factory=list)  # 出力先にすでにあるファイル
    folder: Path = Path()  # 出力先のフォルダ
    # 出力先のパスが長すぎるため、出力しないファイルと出力先（出力できるときは、jobs に入れない）
    too_long: list[tuple[Document, Path]] = field(default_factory=list)


def output_names(docs: list[Document], folder: Path) -> dict[Document, Path]:
    """開いたファイルごとの出力先（folder の下の、開いたフォルダからの相対パスのフォルダの「元の名前_redacted.pdf」）

    名前は開いた全ファイルを通して決める。出力の順や、出力するファイルの選び方によって名前が変わらないようにするため。
    """
    from . import export

    outs = export.output_paths([d.path for d in docs], folder, [d.folder for d in docs])
    return dict(zip(docs, outs))


def overwrites_input(docs: list[Document], outs: list[Path]) -> bool:
    """出力先のどれかが、開いたファイルのどれかと同じファイルか"""
    inputs = {d.path.resolve() for d in docs}
    return any(out.resolve() in inputs for out in outs)


# 長いパスを使えない Windows の PC での、ファイルのパスの長さの上限（文字の数。MAX_PATH の260は終わりの文字を含む）。
# 作るフォルダの上限（CreateDirectoryW は、それより12文字短い）は、出力の途中の一時的な名前がこの上限に収まれば、
# いつも収まる
MAX_FILE_PATH = 259
# 出力の途中の一時的な名前（export.export の「.<出力の名前>.<8桁>.tmp」）が、出力の名前より長い文字の数
TEMPORARY_EXTRA = len("..00000000.tmp")


def long_paths() -> bool:
    """長いパス（260文字以上）を使えるか。Windows では、PC の設定（LongPathsEnabled）と、プロセスが長いパスに
    対応しているかで決まる（ntdll の RtlAreLongPathsEnabled）。ほかの OS では、いつも真"""
    if os.name != "nt":
        return True
    import ctypes

    try:
        enabled = ctypes.WinDLL("ntdll").RtlAreLongPathsEnabled
    except OSError, AttributeError:
        return False
    # 戻り値は BOOLEAN（1バイト）。型を付けないと int として読み、上位のバイトに残った値で真になるおそれがある
    enabled.restype = ctypes.c_ubyte
    enabled.argtypes = []
    return bool(enabled())


def _length(path: Path) -> int:
    """Windows の数え方のパスの長さ（UTF-16 の単位の数）"""
    return len(str(path).encode("utf-16-le")) // 2


def path_too_long(out: Path) -> bool:
    """長いパスを使えない PC で、出力の途中の一時的な名前のパスが上限を超えるか"""
    return not long_paths() and _length(out) + TEMPORARY_EXTRA > MAX_FILE_PATH


def plan_export(docs: list[Document], folder: Path) -> ExportPlan:
    """出力するファイルを folder の下に「元の名前_redacted.pdf」で出力するときの、出力先を決める。出力先のパスが
    長すぎるファイル（path_too_long）は除く（すべてがそうなら、出力できない理由にする）"""
    names = output_names(docs, folder)
    jobs = [(d, names[d]) for d in export_targets(docs)]
    if overwrites_input(docs, [out for _, out in jobs]):
        return ExportPlan(jobs, refusal=Refusal.OVERWRITES_INPUT, folder=folder)
    too_long = [(d, out) for d, out in jobs if path_too_long(out)]
    if too_long and len(too_long) == len(jobs):
        return ExportPlan(
            jobs, refusal=Refusal.ALL_TOO_LONG, folder=folder, too_long=too_long
        )
    jobs = [job for job in jobs if job not in too_long]
    return ExportPlan(
        jobs,
        existing=[out for _, out in jobs if out.exists()],
        folder=folder,
        too_long=too_long,
    )
