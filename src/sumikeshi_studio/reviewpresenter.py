# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""墨消しの画面の表示の判断：出す文と、ボタンを押せるかの条件

文にはしない（今の画面の言語に依存しない）。返すのは文の型（message.Msg・Join）で、画面の部品が表示する直前に
文にする（i18n.render）。画面の部品（PySide6）を使わないため、画面を起動せずにテストできる。左の一覧のファイルと
ページの行、画面の下のラベル、ページの上の帯の文、操作の説明、ツールバーのボタンを押せるかの条件、起動の準備と様式の
フォルダの読み込みのラベルを決める。様式の画面の側は formspresenter.py。重いライブラリを読み込むモジュール
（pipeline）は、型の注釈でだけ読み込む。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import folders, texts, wording
from .formstore import UNKNOWN, display_name  # formstore は標準ライブラリだけを読み込む
from .message import Join, Msg
from .review import (
    Document,
    Opened,
    PageState,
    count_boxes,
    export_targets,
    needs_review,
    no_mask,
    no_mask_pages,
    not_processed,
    orientation_unsure,
    review_pages,
)
from .texts import Common, Punctuation, Review
from .tones import ERROR, GOOD, NEUTRAL, WARN

if TYPE_CHECKING:
    from . import pipeline
    from .folders import Counts
    from .formstore import Loaded

# 画面に並べるラベル（文, 種類）と、マウスを重ねたときの説明も付けたもの（説明がなければ空の文字列）
Label = tuple[Msg | Join | str, str]
Part = tuple[Msg | Join | str, str, Msg | str]


# ---------------------------------------------------------------- 開いたファイル


def skipped_tip(skipped: Sequence[str]) -> Join:
    """除いた墨消し済みのPDFの、マウスを重ねたときの説明。相対パスは folders.SKIPPED_SHOWN 件まで並べる"""
    shown = skipped[: folders.SKIPPED_SHOWN]
    rest = len(skipped) - len(shown)
    more = Review.MORE(count=rest) if rest else None
    return Join("\n", (Review.SKIPPED_TIP, *shown, more))


def no_files_text(skipped: Sequence[str] = ()) -> Join:
    """開けるファイルが1つもなかったときの文。除いた墨消し済みのPDFがあれば、その件数を添える"""
    return Join("\n", (texts.Open.NO_FILES, wording.skipped_note(skipped)))


def opened_text(opened: Opened) -> Msg | Join | None:
    """ファイルを開き終えたときに知らせる文：開けなかったファイルがあれば、その文。開けたファイルも開けなかった
    ファイルもなければ、開けるファイルがなかったことの文。どちらでもなければ None。除いた墨消し済みのPDFがあれば、
    その件数を添える（コマンドラインの cliflow.opened_text と同じ決め方）"""
    if opened.failed:
        return wording.open_failure_text(
            opened.failed, bool(opened.docs), opened.skipped
        )
    if not opened.docs:
        return no_files_text(opened.skipped)
    return None


# ---------------------------------------------------------------- 一覧と画面下の表示の文


def doc_parts(d: Document) -> tuple[str, list[Label]]:
    """一覧のファイルの行：文と、並べるラベル（文, 種類）。ページの数は、削除したページを除いて数える
    （確認の対象でないため）"""
    labels: list[Label] = []
    kept = d.kept
    if not kept:
        labels.append((Review.ALL_DELETED_LABEL, NEUTRAL))
    elif d.failed:
        labels.append((Review.HAS_FAILED_LABEL, ERROR))
    elif not all(st.ready for st in kept):
        labels.append((Review.ANALYZING_LABEL, NEUTRAL))
    else:
        viewed = sum(st.viewed for st in kept)
        labels.append(
            (
                Review.VIEWED_LABEL(viewed=viewed, total=len(kept)),
                GOOD if viewed == len(kept) else NEUTRAL,
            )
        )
    if kept and (deleted := len(d.pages) - len(kept)):
        labels.append((Review.DELETED_COUNT_LABEL(count=deleted), NEUTRAL))
    if none := len(no_mask_pages(d)):
        labels.append((Join(" ", (Common.NO_MASK_LABEL, none)), WARN))
    if review_pages(d.pages):
        labels.append((Review.HAS_REVIEW_LABEL, WARN))
    if d.exported:
        labels.append((Review.EXPORTED_LABEL, GOOD))
    return d.label, labels


def page_parts(st: PageState) -> tuple[Msg | Join, list[Label]]:
    """一覧のページの行：文と、並べるラベル（文, 種類）"""
    number = Common.PAGE_NUMBER(number=st.number + 1)
    if st.deleted:
        return number, [(Review.DELETED_PAGE_LABEL, NEUTRAL)]
    if not_processed(st):
        return number, [(Common.FAILED_LABEL, ERROR)]
    if st.result is None:
        return number, [(Review.ANALYZING_LABEL, NEUTRAL)]
    c = count_boxes([st])
    labels: list[Label] = []
    if c.auto and c.off:
        labels.append((Review.FIELDS_OFF_LABEL(auto=c.auto, off=c.off), NEUTRAL))
    elif c.auto:
        labels.append((Review.FIELDS_LABEL(auto=c.auto), NEUTRAL))
    if c.manual:
        labels.append((Review.ADDED_LABEL(count=c.manual), NEUTRAL))
    if no_mask(st):
        labels.append((Common.NO_MASK_LABEL, WARN))
    if orientation_unsure(st):
        labels.append((Common.ORIENTATION_LABEL, WARN))
    if needs_review(st):
        labels.append((Common.REVIEW_LABEL, WARN))
    labels.append(("✓", GOOD) if st.viewed else (Review.NOT_VIEWED_LABEL, NEUTRAL))
    return texts.row(number, display_name(st.result.form)), labels


def joined(parts: tuple[Msg | Join | str, list[Label]]) -> Join:
    """行の文とラベルの文をつないだもの（一覧の表示の文。読み上げとテストで使う）"""
    text, labels = parts
    return texts.row(text, *(label for label, _ in labels))


def form_text(res: pipeline.PageResult) -> Msg | str:
    """画面下の「帳票：」の後に出す文。様式の名前と版（formstore.FormSpec.detail_label）"""
    spec = next((s for s in res.used if s.name == res.form), None)
    return spec.detail_label() if spec is not None else display_name(res.form)


def status_parts(
    docs: list[Document],
    pages: list[PageState],
    cur: PageState | None,
    forms: Loaded | None = None,
    skipped: Sequence[str] = (),
) -> list[Part]:
    """画面下に並べるラベル（文, 種類, マウスを重ねたときの説明）。cur は表示しているページ。forms は、開いた
    ファイルの解析に使う様式。skipped は、開くときに除いた墨消し済みのPDF（review.Opened.skipped）。表示しているページの
    「⚠ 要確認」などは、ページの上の帯に出す（page_messages）"""
    if cur is None:
        return []
    parts = [_position_part(docs, cur)]
    if cur.result is not None and not cur.deleted:
        parts.append((Review.FORM_LABEL(form=form_text(cur.result)), NEUTRAL, ""))
    # OCR の名前は出さない（使う OCR は RapidOCR だけのため。作業ログの「OCR」の列には書く）
    parts.extend(_progress_parts(docs, pages))
    if skipped:
        parts.append(
            (Review.SKIPPED_LABEL(count=len(skipped)), NEUTRAL, skipped_tip(skipped))
        )
    if forms is not None:
        parts.extend(forms_parts(forms))
    return parts


def _position_part(docs: list[Document], cur: PageState) -> Part:
    """画面下の、表示しているページの位置（何ファイル目の何ページ目か）"""
    doc = cur.doc
    position = Review.POSITION_LABEL(
        doc=doc.number + 1, docs=len(docs), page=cur.number + 1, pages=len(doc.pages)
    )
    return position, NEUTRAL, ""


def _progress_parts(docs: list[Document], pages: list[PageState]) -> list[Part]:
    """画面下の、解析・確認・出力の進み具合：解析中・処理できなかったページ・まだ表示していないページ・出力済み"""
    # 削除したページは、解析を待たず、出力もしないため数えない
    waiting = sum(not st.ready and st.error is None and not st.deleted for st in pages)
    errors = sum(st.error is not None and not st.deleted for st in pages)
    # 削除したページ、処理できないページがあるファイル（出力しない）、出力したファイル（出力し終えた）の
    # ページは数えない（出力した後に解除・追加・削除すると未出力に戻り、また数える）
    unviewed = sum(
        st.ready
        and not st.viewed
        and not st.deleted
        and not st.doc.failed
        and not st.doc.exported
        for st in pages
    )
    parts: list[Part] = []
    if waiting:
        parts.append((Review.WAITING_LABEL(count=waiting), NEUTRAL, ""))
    if errors:
        parts.append(
            (Review.FAILED_PAGES_LABEL(count=errors), ERROR, Review.FAILED_PAGES_TIP)
        )
    if unviewed:
        parts.append((Review.UNVIEWED_LABEL(count=unviewed), WARN, Review.UNVIEWED_TIP))
    if len(docs) > 1:
        done = sum(d.exported for d in docs)
        parts.append(
            (Review.EXPORTED_FILES_LABEL(done=done, count=len(docs)), NEUTRAL, "")
        )
    return parts


def forms_parts(forms: Loaded) -> list[Part]:
    """画面下の、使う様式の数。この PC で使わない様式は、名前を並べず数だけを出す（どの様式を使わないかは
    起動の画面の一覧で見る。使わない様式が多いと、名前を並べた文が長くなるため）"""
    parts: list[Part] = [
        (Review.FORMS_IN_USE_LABEL(count=len(forms.active)), NEUTRAL, "")
    ]
    if off := len(forms.off_names()):
        parts.append((Review.FORMS_OFF_LABEL(count=off), ERROR, Review.FORMS_OFF_TIP))
    return parts


def page_messages(cur: PageState | None) -> list[Label]:
    """表示しているページの上の帯に出す文（文, 種類）：削除したページ、向き、要確認"""
    if cur is None:
        return []
    if cur.deleted:
        return [(Review.DELETED_PAGE_MESSAGE, ERROR)]
    if cur.result is None:
        return []
    messages: list[Label] = []
    if not cur.result.orientation_confident:
        messages.append((Review.ORIENTATION_MESSAGE, WARN))
    if cur.result.notes:
        note = wording.note_text(cur.result.notes)
        messages.append((Review.REVIEW_MESSAGE(note=note), WARN))
    # 様式不明のページは、「⚠ 要確認」の文が同じこと（墨消ししていない）を言うので、「墨消しなし」の文は出さない
    # （一覧のラベルは重ねて出す）
    if no_mask(cur) and cur.result.form != UNKNOWN:
        messages.append((Review.NO_MASK_MESSAGE(label=Common.NO_MASK_LABEL), WARN))
    return messages


def failed_page_text(st: PageState) -> Msg:
    """処理できないページの表示の文：理由と、削除するか・したかの説明（削除すれば、ほかのページを出力できる）"""
    hint = Review.FAILED_PAGE_DELETED_HINT if st.deleted else Review.FAILED_PAGE_HINT
    return Review.FAILED_PAGE_TEXT(error=st.error, hint=hint)


def not_drawn_text(error: BaseException) -> Msg:
    """手放したページの作業画像を描き直せなかったときの、ページの表示の文"""
    return Review.NOT_DRAWN(error=texts.error_reason(error))


def delete_question(st: PageState) -> Msg:
    """ページを削除する前の問い"""
    return Review.DELETE_QUESTION(file=st.doc.path.name, number=st.number + 1)


def delete_texts(deleted: bool) -> tuple[Msg, Msg]:
    """ツールバーのページの削除の操作の文と、マウスを重ねたときの説明。削除したページなら「削除を取り消す」"""
    if deleted:
        return Review.PAGE_UNDELETE, Review.PAGE_UNDELETE
    return Review.PAGE_DELETE, Review.PAGE_DELETE_TIP


def delete_menu_text(deleted: bool) -> Msg | Join:
    """一覧の右クリックのページの削除の項目の文。削除の項目には、一覧で Delete キーでも削除できることを右端に示す
    （タブの後ろの文は、キーの表示として右端に出る）"""
    if deleted:
        return Review.PAGE_UNDELETE
    return Join("\t", (Review.PAGE_DELETE, "Delete"))


def discard_question(left: int) -> Msg:
    """開き直す・閉じる前に、出力していない作業を破棄してよいかの問い。left は、出力していないファイルの数"""
    return Review.DISCARD_QUESTION(count=left)


def page_command_text(deleted: bool) -> Msg:
    """元に戻す履歴の、ページの削除（deleted）か、その取り消しの操作の名前"""
    return Review.PAGE_DELETE_COMMAND if deleted else Review.PAGE_RESTORE_COMMAND


def preload_failed_text(error: Msg | Join) -> Msg:
    """起動の準備に失敗したときのメッセージの文"""
    return Common.FAILED_REASON_LINES(failed=Common.PRELOAD_FAILED, error=error)


# ---------------------------------------------------------------- 墨消しの画面のボタンと、起動の準備のラベル

# 画面の側は、これらの結果で部品を更新する

# 「操作の説明」のメッセージに出す、操作とすること
HELP_ROWS = (
    (Review.HELP_CLICK_KEY, Review.HELP_CLICK),
    (Review.HELP_DRAG_EMPTY_KEY, Review.HELP_DRAG_EMPTY),
    (Review.HELP_DRAG_CORNER_KEY, Review.HELP_DRAG_CORNER),
    (Review.HELP_RESIZE_KEY, Review.HELP_RESIZE),
    (Review.HELP_MOVE_KEY, Review.HELP_MOVE),
    (Review.HELP_DELETE_AREA_KEY, Review.HELP_DELETE_AREA),
    (Review.HELP_SCROLL_KEY, Review.HELP_SCROLL),
    (Review.HELP_DELETE_PAGE_KEY, Review.HELP_DELETE_PAGE),
    (Review.HELP_PAGES_KEY, Review.HELP_PAGES),
    (Review.HELP_UNDO_KEY, Review.HELP_UNDO),
    (Review.HELP_ZOOM_KEY, Review.HELP_ZOOM),
)


def help_text() -> Join:
    rows = (
        Punctuation.BULLET(item=Review.HELP_ROW(key=key, what=what))
        for key, what in HELP_ROWS
    )
    return Join("\n", (Review.HELP_TITLE, "", *rows))


def editing_locked(exporting: bool, opening) -> bool:
    """今のファイルを編集する操作（範囲の操作・回転・ページの削除・元に戻す）を受け付けない

    出力のあいだと、ファイルを開くために様式のフォルダを読んでいるあいだ（opening は、読み終わったら開くファイル。
    読んでいなければ None。読み終わったら今のファイルを閉じる）。読んでいるあいだに編集した内容が、
    確認なしに消えないようにするため。
    """
    return exporting or opening is not None


def can_export(docs: list[Document], exporting: bool, opening) -> bool:
    """出力できる。様式のフォルダを読み終わってから別のファイルを開くあいだは、出力しない
    （開くことを選んだ時点で、今のファイルを破棄することを確かめている。出力の途中で開かないように）"""
    return not exporting and opening is None and bool(export_targets(docs))


def export_text(count: int) -> Msg:
    """「墨消しPDFを出力」のボタンの文。出力できるファイルがあれば、その数を出す"""
    if not count:
        return Review.EXPORT_LABEL
    return Review.EXPORT_COUNT(label=Review.EXPORT_LABEL, count=count)


@dataclass(frozen=True)
class Actions:
    """墨消しの画面のツールバーのボタンを押せるか（「元に戻す」「やり直す」は、元に戻す操作の記録を見るので画面で決める）"""

    prev: bool  # 前のページ
    next: bool  # 次のページ
    turn: bool  # 左・右に90度回す
    delete_page: bool  # このページを削除（削除を取り消す）
    page_deleted: (
        bool  # 表示しているページを削除した（ボタンの文を「削除を取り消す」にする）
    )
    open: bool  # ファイルを開く・フォルダを開く
    export_count: int  # 出力できるファイルの数
    export: bool  # 墨消しPDFを出力


def actions(
    docs: list[Document], pages: list[PageState], current: int, exporting: bool, opening
) -> Actions:
    """ボタンを押せるか。current は表示しているページ（全ファイルを通した番号。表示していなければ -1）"""
    locked = editing_locked(exporting, opening)
    has = bool(pages)
    cur = pages[current] if has and current >= 0 else None
    return Actions(
        prev=has and current > 0,
        next=has and current < len(pages) - 1,
        turn=bool(cur and cur.ready and not cur.deleted) and not locked,
        delete_page=cur is not None and not locked,
        page_deleted=cur is not None and cur.deleted,
        open=not exporting,
        export_count=len(export_targets(docs)),
        export=can_export(docs, exporting, opening),
    )


def wait_parts(
    preload_error: Msg | Join | None,
    ready: bool,
    pending,
    opening,
    loading: bool = False,
    preparing: Msg | None = None,
    blocked: bool = False,
) -> list[Part]:
    """画面下に、ほかのラベルより先に並べる、起動の準備と様式のフォルダの読み込みと、ファイルを開く途中のラベル
    （文, 種類, マウスを重ねたときの説明）。pending は、起動の準備が終わったら開くファイル。loading は、様式を
    読み終わってファイルを開いている途中か。preparing は、起動のときの部品の確認で止められた部品を読み込み直している
    ときの文（起動の画面の枠の見出しと同じ文）。blocked は、部品を止められて起動の準備ができなかったとき（起動の画面と
    同じく、中立の色で「✕」を付けない）"""
    waits: list[Part] = []
    if preload_error is not None:
        failed = Common.FAILED_REASON(failed=Common.PRELOAD_FAILED, error=preload_error)
        if blocked:
            waits.append((failed, NEUTRAL, ""))
        else:
            waits.append((Join("", ("✕ ", failed)), ERROR, ""))
    elif not ready:
        tip = Review.PRELOADING_PENDING_TIP if pending else Review.PRELOADING_TIP
        waits.append((preparing or Review.PRELOADING_LABEL, NEUTRAL, tip))
    if opening is not None and loading:
        waits.append((Review.OPENING_LABEL, NEUTRAL, Review.OPENING_TIP))
    elif opening is not None:
        waits.append((Common.FORMS_READING, NEUTRAL, Review.FORMS_READING_TIP))
    return waits


# ---------------------------------------------------------------- 開く深さとファイルを開く途中の文

# 深さを選ぶダイアログの選択肢（深さ, 文）。深さは、開いたフォルダを 0 として数える（None はすべて）
DEPTH_CHOICES: tuple[tuple[int | None, Msg], ...] = (
    (0, Review.DEPTH_0),
    (1, Review.DEPTH_1),
    (2, Review.DEPTH_2),
    (3, Review.DEPTH_3),
    (None, Review.DEPTH_ALL),
)


def depth_text(label: Msg, counts: Counts, depth: int | None) -> Msg:
    """深さを選ぶダイアログの選択肢の文。label は DEPTH_CHOICES の文。数え終わった深さは件数、上限で数えるのを
    止めた深さは「n件以上」、数えている深さは「数えています…」"""
    count = counts.count(depth)
    if counts.exact(depth):
        return Review.DEPTH_COUNT(label=label, number=f"{count:,}", count=count)
    if counts.stopped:
        return Review.DEPTH_COUNT_MORE(label=label, number=f"{count:,}", count=count)
    return Review.DEPTH_COUNTING(label=label)


def opening_text(count: int, total: int) -> Msg:
    """ファイルを開く途中の文（workers.FileOpener.progress の値）"""
    if total < 0:
        return Review.FOLDER_READING(number=f"{count:,}", count=count)
    return Review.OPENING_PROGRESS(done=f"{count:,}", total=f"{total:,}")
