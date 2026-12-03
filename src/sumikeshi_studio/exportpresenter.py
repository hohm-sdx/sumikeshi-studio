# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""墨消しの画面だけに出す、出力の前後の文の判断：出力できない理由、出力の前に確かめる文とその順、出力の結果の文と
ダイアログ

文にはしない（今の画面の言語に依存しない）。返すのは文の型（message.Msg・Join）で、画面の部品が表示する直前に
文にする（i18n.render）。画面の部品（PySide6）を使わないため、画面を起動せずにテストできる。墨消しした PDF を作る
処理は export.py（解析のプロセスで動かす）、どのファイルをどこに出力するか（出力の計画）は exportplan.py、作業ログの
1行は exportlog.py、コマンドラインにも出す文（出力の失敗・作業ログの行・ページの番号の範囲など）は wording.py にある。
重いライブラリを読み込むモジュール（export）は、型の注釈でだけ読み込む。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from . import worklog
from .exportplan import ExportPlan, Refusal
from .message import Join, Msg
from .review import (
    Document,
    deleted_docs,
    deleted_pages,
    no_mask,
    no_mask_pages,
    review_pages,
    skipped_docs,
    unviewed_pages,
)
from .texts import Common, Export, Punctuation
from .wording import page_ranges

if TYPE_CHECKING:
    from . import export


# ---------------------------------------------------------------- 出力


def unviewed_warning(docs: list[Document]) -> Join | None:
    """出力する前に出す警告の文。表示していないページがなければ None

    ファイルごとに、表示していないページを示す。そのうち「⚠ 要確認」「⚠ 向き」「墨消しなし」のページは分けて示す。
    """
    found = [(d, u) for d in docs if (u := _unviewed_of(d)) is not None]
    if not found:
        return None
    head = _unviewed_head([u for _, u in found])
    blocks = [_unviewed_block(d, u) for d, u in found]
    return Join("\n", (*head, "", *blocks, "", Export.UNVIEWED_QUESTION))


@dataclass(frozen=True)
class _Unviewed:
    """1ファイルの表示していないページ（1始まり）を、警告で示す行ごとに分けたもの"""

    plain: list[int]  # 下の3つのどれでもないページ
    review: list[int]  # 「⚠ 要確認」のページ
    turn: list[int]  # 「⚠ 向き」のページ
    nomask: list[int]  # 「墨消しなし」のページ（「⚠ 要確認」「⚠ 向き」のページを除く）


def _unviewed_of(doc: Document) -> _Unviewed | None:
    """doc の表示していないページを、警告で示す行ごとに分ける。表示していないページがなければ None"""
    pages = [st for st in doc.kept if not st.viewed]
    if not pages:
        return None
    review = [st.number + 1 for st in pages if st.result and st.result.notes]
    turn = [
        st.number + 1
        for st in pages
        if st.result and not st.result.orientation_confident
    ]
    # 「⚠ 要確認」「⚠ 向き」のページは、そちらの説明で足りるので重ねて示さない
    nomask = [
        st.number + 1
        for st in pages
        if no_mask(st) and st.number + 1 not in review and st.number + 1 not in turn
    ]
    plain = [
        st.number + 1
        for st in pages
        if st.number + 1 not in review
        and st.number + 1 not in turn
        and st.number + 1 not in nomask
    ]
    return _Unviewed(plain, review, turn, nomask)


def _unviewed_block(doc: Document, unviewed: _Unviewed) -> Join:
    """警告の、1ファイルの行（ファイル名と、表示していないページの行）"""
    no_mask_label = Common.NO_MASK_LABEL
    rows = (
        (unviewed.plain, Export.UNVIEWED_PAGES, {}),
        (unviewed.review, Export.UNVIEWED_REVIEW_PAGES, {}),
        (unviewed.turn, Export.UNVIEWED_TURN_PAGES, {}),
        (unviewed.nomask, Export.UNVIEWED_LABEL_PAGES, {"label": no_mask_label}),
    )
    lines = [Punctuation.BULLET(item=doc.label)]
    lines += [
        msg(pages=page_ranges(pages), **values) for pages, msg, values in rows if pages
    ]
    return Join("\n", tuple(lines))


def _unviewed_head(found: list[_Unviewed]) -> list[Msg]:
    """警告の初めの説明。「⚠ 要確認」「⚠ 向き」「墨消しなし」の説明は、そのページがどれかのファイルにあるときだけ"""
    head = [Export.UNVIEWED_HEAD, Export.UNVIEWED_EXPLAIN]
    if any(u.review for u in found):
        head.append(Export.UNVIEWED_REVIEW_EXPLAIN)
    if any(u.turn for u in found):
        head.append(Export.UNVIEWED_TURN_EXPLAIN)
    if any(u.nomask for u in found):
        head.append(Export.UNVIEWED_LABEL_EXPLAIN(label=Common.NO_MASK_LABEL))
    return head


def progress_text(index: int, total: int, name: str, message: Msg) -> Join:
    """出力の進み具合のダイアログの文：何ファイル目か（index は1始まり）とファイルの名前の行と、そのファイルの進み具合
    （message。export が出す文）"""
    head = Export.PROGRESS_FILE(index=index, total=total, name=name)
    return Join("", (head, message))


def shown_output(out: Path, folder: Path) -> str:
    """画面に出す出力先：出力先のフォルダからの相対パス"""
    try:
        return str(out.relative_to(folder))
    except ValueError:
        return str(out)


def refusal_text(plan: ExportPlan) -> Msg | Join | None:
    """出力の計画で出力できないときに出す文（出力できるときは None）"""
    if plan.refusal is Refusal.OVERWRITES_INPUT:
        return Export.NO_OVERWRITE
    if plan.refusal is Refusal.ALL_TOO_LONG:
        return too_long_text(plan.too_long, plan.folder)
    return None


def _listed(head: Msg, items: list[object], tail: Msg | None = None) -> Join:
    """見出しの行、項目ごとの箇条の行、終わりの行（なければ除く）を並べた文"""
    return Join("\n", (head, *(Punctuation.BULLET(item=x) for x in items), tail))


def too_long_text(too_long: list[tuple[Document, Path]], folder: Path) -> Join:
    """出力するファイルのすべての出力先のパスが長すぎて、出力できないときの文"""
    paths = [shown_output(out, folder) for _, out in too_long]
    return _listed(Export.TOO_LONG_REFUSAL, paths, Export.SHALLOW_FOLDER)


def too_long_question(too_long: list[tuple[Document, Path]], folder: Path) -> Join:
    """出力の前の確認：出力先のパスが長すぎるファイルを除いて、ほかのファイルを出力してよいか"""
    paths = [shown_output(out, folder) for _, out in too_long]
    return _listed(Export.TOO_LONG_QUESTION, paths, Export.SHALLOW_FOLDER)


def skipped_question(skipped: list[Document]) -> Join:
    """出力の前の確認：処理できないページがあるファイルを除いて、ほかのファイルを出力してよいか"""
    return _listed(
        Export.SKIPPED_QUESTION, [d.label for d in skipped], Export.SKIPPED_TIP
    )


def overwrite_question(existing: list[Path], folder: Path) -> Join:
    """出力の前の確認：出力先にすでにある同じ名前のファイルを、上書きしてよいか（出力先のフォルダからの相対パスで
    並べる）"""
    return _listed(
        Export.OVERWRITE_QUESTION, [shown_output(p, folder) for p in existing]
    )


def export_questions(docs: list[Document], plan: ExportPlan) -> list[Join]:
    """出力の前に、この順に1つずつ確かめる文：処理できないページがあるファイルは除くこと、出力先のパスが長すぎる
    ファイルは除くこと、表示していないページがあれば警告、出力先に同じ名前のファイルがあれば上書きしてよいか。
    確かめることがなければ空"""
    questions = []
    if skipped := skipped_docs(docs):
        questions.append(skipped_question(skipped))
    if plan.too_long:
        questions.append(too_long_question(plan.too_long, plan.folder))
    # 表示していないページは、墨消しする範囲を確かめないまま出力することになるため、警告して確かめる。
    # 「はい」を押し続けて進まないよう、既定のボタンは「いいえ」にする（ほかの確認も「いいえ」が既定）
    if warning := unviewed_warning([d for d, _ in plan.jobs]):
        questions.append(warning)
    if plan.existing:
        questions.append(overwrite_question(plan.existing, plan.folder))
    return questions


def result_warns(doc: Document, log_error: Msg | None) -> bool:
    """出力の結果で、1ファイルの記号を「⚠」にする：表示していないページがあるか、作業ログに書けなかった（log_error は
    その理由）。result_text の記号と、出力の結果の画面を警告にするかの判断（export_result の problems）の両方に使う
    （2つが食い違わないように）"""
    return bool(unviewed_pages(doc)) or log_error is not None


def result_text(
    doc: Document, out: Path, report: export.ExportReport, log_error: Msg | None = None
) -> Join:
    """出力の結果の画面に出す、1ファイル分の文。log_error は、作業ログに書けなかった理由。入力と出力は、開いた
    フォルダと出力先のフォルダからの相対パス"""
    unviewed = unviewed_pages(doc)
    mark = "⚠" if result_warns(doc, log_error) else "✓"
    lines: list[object] = [
        Export.RESULT_LINE(
            mark=mark,
            name=doc.label,
            out=str(doc.folder / out.name),
            count=report.masked,
        )
    ]
    # 削除は意図した操作なので、それだけでは記号を「⚠」にしない
    if deleted := deleted_pages(doc):
        lines.append(Export.RESULT_DELETED_PAGES(pages=page_ranges(deleted)))
    if unviewed:
        lines.append(Export.RESULT_UNVIEWED_PAGES(pages=page_ranges(unviewed)))
    # 記号（✓・⚠）は変えない。控除証明書など、もともと番号のない用紙のページは多いため
    if nomask := [n for n in no_mask_pages(doc) if n not in deleted_pages(doc)]:
        lines.append(Export.RESULT_NO_MASK_PAGES(pages=page_ranges(nomask)))
    if log_error is not None:
        lines.append(Export.LOG_FAILED(error=log_error, file=worklog.LOG_NAME))
    if pages := review_pages(doc.pages):
        lines.append(Export.RESULT_REVIEW_PAGES(pages=page_ranges(pages)))
    return Join("\n", tuple(lines))


def all_deleted_text(doc: Document) -> Msg:
    return Punctuation.BULLET(item=Export.ALL_DELETED(name=doc.label))


def skipped_text(doc: Document) -> Msg:
    return Export.SKIPPED_RESULT(name=doc.label)


def too_long_result(doc: Document) -> Msg:
    """出力の結果の画面の、出力先のパスが長すぎて出力しなかったファイルの文"""
    return Export.TOO_LONG_RESULT(name=doc.label)


@dataclass(frozen=True)
class ExportResult:
    """出力の結果のダイアログに出すもの（文は、ダイアログが表示する直前に文にする）"""

    text: Join
    warning: bool  # 警告のダイアログにする（⚠ や ✗ の付いたファイルがある）
    # ダイアログに置く、フォルダを開くボタン（ボタンの文, フォルダ, 開けなかったときのメッセージに入れるフォルダの名前）
    folders: list[tuple[Msg, Path, Msg]]


def export_result(
    out_dir: Path,
    results: list[object],
    problems: list[bool],
    docs: list[Document],
    log_dir: Path,
    too_long: Sequence[Document] = (),
) -> ExportResult:
    """出力の結果の画面の文・警告にするか・フォルダを開くボタン。results・problems は、出力したファイルごとの結果の
    文と、「⚠」「✗」にしたか。log_dir は示す作業ログのフォルダ（worklog.shown_log_dir()。パスを組み立てるだけでフォルダ
    は作らないので、警告にしないときも求めてよい）。too_long は、出力先のパスが長すぎて出力しなかったファイル"""
    skipped = [skipped_text(d) for d in skipped_docs(docs)]
    skipped += [too_long_result(d) for d in too_long]
    # 全ページを削除したファイルは、意図した操作なので「⚠」「✗」にしない
    deleted = [all_deleted_text(d) for d in deleted_docs(docs)]
    lines = [Export.OUTPUT_FOLDER_LINE(folder=out_dir), *results, *skipped, *deleted]
    # 結果の画面に、出力先のフォルダを開くボタンを置く。⚠ や ✗ があるときは、作業ログのフォルダを開くボタンも
    # 置く（作業ログのファイルそのものは開かない。Excel で開いたままにすると、次の出力で作業ログに書けないため）
    # 3つ目は、そのフォルダを開けなかったときのメッセージ
    out_failed = Export.FOLDER_OPEN_FAILED(
        what=Export.OUTPUT_FOLDER_WHAT, folder=out_dir
    )
    folders = [(Export.OPEN_OUTPUT_BUTTON, out_dir, out_failed)]
    warning = any(problems) or bool(skipped)
    if warning:
        lines.append(Export.CHECK_MARKED)
        lines.append(Export.LOG_PATH(file=log_dir / worklog.LOG_NAME))
        log_failed = Export.FOLDER_OPEN_FAILED(
            what=Export.LOG_FOLDER_WHAT, folder=log_dir
        )
        folders.append((Export.OPEN_LOG_BUTTON, log_dir, log_failed))
    return ExportResult(Join("\n", tuple(lines)), warning, folders)
