# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""起動の画面と様式の画面の表示の判断：様式の一覧と様式の操作の文と条件

文にはしない（今の画面の言語に依存しない）。返すのは文の型（message.Msg・Join）で、画面の部品が表示する直前に
文にする（i18n.render）。画面の部品（Qt）を使わないので、画面を起動せずにテストできる（tests/test_formspresenter.py）。
状態のラベルの種類は、tones の文字（GOOD・ERROR など）で返し、画面の側で widgets.Tone にする。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from . import formstore, texts
from .formstore import FolderChoice, FormSpec, Loaded, Problem
from .message import Join, Msg, TextError
from .texts import Common, Forms
from .tones import ERROR, GOOD, NEUTRAL

if TYPE_CHECKING:
    from pathlib import Path

    from .formsave import Saved

MIN_DPI = 150  # 登録に使うページの解像度の下限（下回れば警告する）
# 保存の前の確認で、見本の画像と元の画像の整合した特徴点がこれ未満なら、位置合わせの手がかりが少ないと警告する。
# スキャンしたページで残る点は、この確認の点の約1割まで減る（ぼけたスキャンや 100dpi のスキャン）ので、位置合わせが
# 成り立つ下限の10倍にする
FEW_POINTS = 1500
# 様式のフォルダの出どころ（formstore.ORIGIN_USER・ORIGIN_DEFAULT）の、画面に出す文
ORIGIN_TEXTS = {
    formstore.ORIGIN_USER: Forms.ORIGIN_USER,
    formstore.ORIGIN_DEFAULT: Forms.ORIGIN_DEFAULT,
}

# ---------------------------------------------------------------- 様式の一覧


def form_rows(loaded: Loaded) -> list[tuple[str, FormSpec | None, Problem | None]]:
    """様式の一覧の行：(識別子, 読めた様式, 読めない様式のファイル)。読めた様式のあとに、読めないファイルを並べる"""
    rows = [(f.id, f, None) for f in loaded.forms]
    return rows + [(p.form_id, None, p) for p in loaded.problems]


def load_failed(error: BaseException, choice: FolderChoice | None = None) -> Loaded:
    """様式を読む処理が例外 error で終わったときの、読んだ結果の代わり。choice は読もうとした様式のフォルダ（渡さないと、
    一覧の上に「様式のフォルダ：None（）」と出る）"""
    folder, origin = (choice.path, choice.origin) if choice is not None else (None, "")
    return Loaded(
        folder, origin, error=Forms.LOAD_FAILED(error=texts.error_reason(error))
    )


def form_status(
    spec: FormSpec | None, problem: Problem | None = None, off: bool = False
) -> tuple[Msg, str]:
    """様式の一覧の状態のラベル（起動の画面と様式の編集の画面。off は、この PC で使わない様式）"""
    if spec is None:
        return Forms.UNREADABLE_STATUS(reason=problem.reason), ERROR
    if off:
        return Forms.OFF_STATUS, ERROR
    if not spec.editable:
        return Forms.NEWER_STATUS, GOOD
    return Forms.OK_STATUS, GOOD


def saved_text(spec: FormSpec | None) -> Msg | None:
    """起動の画面の一覧の、様式の名前の下に出す保存の情報。読めない様式と、保存の記録のない様式は None"""
    if spec is None or not (spec.updated_at or spec.updated_by):
        return None
    return Forms.SAVED_BY(when=spec.updated_at[:10], user=spec.updated_by)


def form_cells(spec: FormSpec | None, problem) -> list[Msg | Join | str]:
    """様式の画面の一覧の、行の文（名前・版・更新日時・更新した人・範囲の数・消した範囲の数・題名の語・状態）"""
    if spec is None:
        name = problem.name or problem.file
        return [name, "", "", "", "", "", "", form_status(None, problem)[0]]
    return [
        spec.name,
        Forms.REVISION(revision=spec.revision),
        spec.updated_at.replace("T", " ")[:16],
        spec.updated_by,
        str(len(spec.fields)),
        str(len(spec.erase)),
        texts.names(spec.title_words),
        form_status(spec)[0],
    ]


@dataclass(frozen=True)
class ListActions:
    """様式の一覧のボタンを押せるかと、一覧の下の文（登録・置き換えのボタンを出すかは、一覧を置いた画面で決まる）"""

    edit: bool
    replace: bool
    delete: bool
    register: bool
    # 様式を読み書きしていないときの、一覧の下の文（出す文がなければ None）。読み書きしている途中は、その処理の文を
    # 出したままにするので、画面の側は一覧の下の文を変えない
    status: Msg | str | None


def list_actions(
    form_id: str | None,
    spec: FormSpec | None,
    problem: Problem | None,
    busy: bool,
    loaded: Loaded | None,
) -> ListActions:
    """様式の一覧で選んだ行（選んでいなければ、どれも None）と、様式を読み書きしている途中か（busy）から、
    ボタンを押せるかと一覧の下の文を決める"""
    idle = not busy
    # 新しいバージョンのアプリで保存された様式は、編集・置き換え・削除のどれもしない
    # （古いバージョンの判断で、新しいバージョンで足した項目や新しい様式を消さないため）
    newer = (spec is not None and not spec.editable) or (
        problem is not None and problem.newer
    )
    can = idle and not newer
    status = None
    if idle:
        error = loaded.error if loaded is not None else None
        status = error or (Forms.NEWER_FORM if newer else None)
    return ListActions(
        edit=can and spec is not None,
        replace=can and spec is not None,
        delete=can and bool(form_id),
        register=idle,
        status=status,
    )


# ---------------------------------------------------------------- 起動の画面


def can_blackout(loaded: Loaded | None, loading: bool) -> bool:
    """墨消しの画面を開ける：様式を読み終わり、この PC で使う様式をすべて読めた"""
    return not loading and loaded is not None and loaded.blocking_text() is None


def can_edit_forms(ready: bool, folder_busy: bool) -> bool:
    """様式の編集の画面を開ける：起動の準備が成功して終わり、様式のフォルダを確かめる・コピーする途中でない

    様式の編集の画面は、起動の準備で Windows に止められていないかを確かめる部品（numpy など）を読み込むので、
    確かめる前（準備の途中）と、準備に失敗したときは開かない。押せない理由は、起動の画面の準備の状態のラベルが示す。
    """
    return ready and not folder_busy


def folder_label(path: Path | None, origin: str) -> Msg:
    """起動の画面と様式の画面の、様式のフォルダのラベル（場所と、その出どころ）"""
    return Forms.FOLDER_LABEL(path=path, origin=ORIGIN_TEXTS.get(origin, origin))


def status_message(
    loaded: Loaded | None,
    loading: bool,
    preload_error: Msg | Join | None,
    task: Msg | None = None,
) -> Msg | Join | str | None:
    """一覧の下に出す文（様式のフォルダで作業している・様式を読んでいる・読めない・様式がない・起動の準備ができな
    かった）。task は、様式のフォルダで行っている作業の文（確かめている・コピーしている・サンプルの様式を入れている）

    様式がないときは、ファイルは開けるが、どのページも様式不明になることを示す（起動のたびに押させないよう、確認の
    メッセージにはしない）。「使う」をすべて外したときは、様式があるので示さない。出す文がなければ None（読んだ結果の
    error は、例外の文の文字列のことがある）
    """
    if task is not None:
        return task
    status: Msg | Join | str | None
    if loading:
        status = Common.FORMS_READING
    elif loaded is None:
        status = None
    elif no_forms(loaded):
        status = Forms.NO_FORMS
    else:
        status = loaded.blocking_text()  # 読めない理由（error）があれば、その文
    if preload_error is None:
        return status
    failed = Common.FAILED_REASON(failed=Common.PRELOAD_FAILED, error=preload_error)
    return Join("\n", (failed, status))


def no_forms(loaded: Loaded | None) -> bool:
    """様式のフォルダを読めて、様式も読めない様式のファイルも1つもない（「サンプルの様式を入れる」を出すとき）"""
    return (
        loaded is not None
        and not loaded.error
        and not loaded.forms
        and not loaded.problems
    )


def mixed_notice(folder: Path) -> tuple[Msg, Msg]:
    """すべてのユーザー向けの導入から起動したときに、この利用者の自分だけの導入（folder）もあることを知らせる文
    （本文・説明）"""
    return Forms.MIXED_NOTICE(folder=folder), Forms.MIXED_INFO


def form_name(spec: FormSpec | None, problem: Problem | None) -> str:
    """一覧の行の様式の名前（読めない様式のファイルなら、読めた名前か、ファイルの名前）"""
    if spec is not None:
        return spec.name
    return problem.name or problem.file


def unuse_question(spec: FormSpec | None, problem: Problem | None) -> tuple[Msg, Msg]:
    """「使う」のチェックを外すときの確認の文（本文・説明）"""
    return Forms.UNUSE_QUESTION, Forms.UNUSE_INFO(name=form_name(spec, problem))


def not_ready_text(reason: Msg | Join | str | None) -> Msg:
    """まだファイルを開けないときの文（reason は一覧の下の文。status_message。None なら理由を添えない）"""
    return Forms.NOT_READY(reason=reason if reason is not None else "")


def unexpected_error_text(kind: type, value: BaseException) -> Msg:
    """予期しない例外が起きたときのメッセージ（捕まえていない例外。原因を調べるため、例外の文をそのまま出す。文を
    持つ例外は、その文）"""
    text = value.text if isinstance(value, TextError) else str(value)
    return Common.UNEXPECTED_ERROR(kind=kind.__name__, value=text)


# ---- サンプルの様式を入れる（起動の画面）


def done_with_warnings(done: object, warnings: list[object]) -> Join:
    """様式の保存・削除・サンプルの様式を入れることはできたが、その後の処理でできなかったことがあるときの文。done は、
    できたことの文"""
    bullets = (texts.Punctuation.BULLET(item=w) for w in warnings)
    return Join("\n", (Forms.DONE_BUT(done=done), *bullets))


def samples_question(folder: Path, items: list[str]) -> tuple[Msg, Join]:
    """サンプルの様式を入れるかの確認の本文と説明（入れる様式の名前と年分を、1行に1つずつ並べる）"""
    return Forms.SAMPLES_QUESTION(folder=folder), texts.bullets(items)


def samples_added_text(folder: Path, warnings: list[object]) -> Join:
    """サンプルの様式を入れたが、その後の処理でできなかったこと（warnings）があったときの文"""
    return done_with_warnings(Forms.SAMPLES_ADDED(folder=folder), warnings)


# ---- 起動の画面で様式のフォルダを替えたとき


def copy_question(
    reset: bool, old: Path, new: Path, count: int
) -> tuple[Msg, Msg, tuple[Msg, Msg, Msg]]:
    """様式のない新しいフォルダ new に、前のフォルダ old の様式（count 件）をコピーするかを尋ねる文（本文・説明・
    ボタン）。reset なら「既定の場所に戻す」の形（new が既定の場所、old が今のフォルダ）"""
    if reset:
        info = Forms.RESET_COPY_INFO(default=new, current=old, count=count)
        choices = (Forms.COPY_BACK, Forms.RESET_WITHOUT_COPY, Forms.DONT_RESET)
        return Forms.RESET_QUESTION, info, choices
    info = Forms.COPY_INFO(new=new, old=old, count=count)
    return Forms.COPY_QUESTION, info, (Forms.COPY, Forms.DONT_COPY, Forms.DONT_CHANGE)


def switched_text(old: Path, new: Path, count: int) -> tuple[Msg, Msg]:
    """「変更」で選んだフォルダに様式があったときに、そのフォルダの様式を使うことを示す文（本文・説明）"""
    return Forms.SWITCHED, Forms.SWITCHED_INFO(new=new, old=old, count=count)


def reset_info(default: Path, current: Path, count: int) -> Msg:
    """「既定の場所に戻す」の確認のメッセージの説明。既定の場所に様式があれば（count 件）、その様式を使うことを示す"""
    if count:
        return Forms.RESET_USE_INFO(default=default, current=current, count=count)
    return Forms.RESET_INFO(default=default, current=current)


def summary_text(loaded: Loaded | None, loading: bool, rows: int) -> Join | None:
    """一覧の下の、使う件数と説明（rows は一覧の行の数）。様式を読む前と、読んでいるあいだは None"""
    if loaded is None or loading:
        return None
    used = Forms.SUMMARY(count=rows, used=len(loaded.active))
    return texts.sentences(used, Forms.TIME_NOTE, Forms.SUMMARY_NOTE)


def ready_status(
    preload_error: Msg | Join | None,
    ready: bool,
    preparing: Msg | None = None,
    blocked: bool = False,
) -> tuple[Msg | Join, str]:
    """起動の準備の状態のラベル（preparing は、止められた部品を読み込み直しているときの文）。blocked は、部品を止められて
    起動の準備ができなかったとき（中立の色で、「✕」を付けない。理由は起動の画面の中央の枠に出す）"""
    if preload_error is not None and blocked:
        return Common.PRELOAD_FAILED, NEUTRAL
    if preload_error is not None:
        return Join("", ("✕ ", Common.PRELOAD_FAILED)), ERROR
    if ready:
        return Forms.READY, GOOD
    return (preparing or Common.PREPARING), NEUTRAL


# ---------------------------------------------------------------- 様式の編集の画面


def pick_page_status(
    analyzing: bool, registering: bool | None, pages: int
) -> Msg | None:
    """様式の編集の画面の下の文。registering は、用紙のページを選ぶのを待っているときに、登録なら True、
    置き換えなら False。待っていなければ None。pages は開いた用紙のページ数。出す文がなければ None"""
    if analyzing:
        return Forms.PICK_ANALYZING
    if registering is not None and pages > 1:
        return Forms.PICK_REGISTER if registering else Forms.PICK_REPLACE
    return None


def source_question(registering: bool) -> Msg:
    """用紙をどこから開くかの問い（registering なら登録、でなければ置き換え）"""
    return Forms.SOURCE_QUESTION if registering else Forms.REPLACE_SOURCE_QUESTION


def pick_title(registering: bool) -> Msg:
    """用紙のファイルを選ぶダイアログの題名（registering なら登録、でなければ置き換え）"""
    return Forms.PICK_TITLE if registering else Forms.REPLACE_PICK_TITLE


def open_similar_text(spec: FormSpec) -> Msg:
    """類似した様式があったときの、その様式を開くボタンの文"""
    return Forms.OPEN_SIMILAR(name=spec.name)


def clipboard_label(width: int, height: int) -> Msg:
    """クリップボードから貼り付けた用紙の名前（画像の幅と高さの画素数）"""
    return Forms.CLIPBOARD_LABEL(width=width, height=height)


def source_text(label: object) -> Msg:
    """開いた用紙のラベル（label はファイルの名前か、clipboard_label）"""
    return Forms.SOURCE_LABEL(name=label)


def page_items(count: int) -> list[Msg]:
    """開いた用紙のページの一覧の行（1ページから count ページまで）"""
    return [Common.PAGE_NUMBER(number=n) for n in range(1, count + 1)]


def analysis_failed_texts(error: BaseException) -> tuple[Msg, Msg]:
    """用紙のページを解析できなかったときの文（メッセージと、ページの表示の欄。表示の欄は、理由を次の行に置く）"""
    detail = texts.error_reason(error)
    return Forms.ANALYSIS_FAILED(error=detail), Forms.ANALYSIS_FAILED_LINES(
        error=detail
    )


# ---------------------------------------------------------------- 様式の一覧の操作


def saved_with_tip(spec: FormSpec | None) -> Msg | None:
    """版の列の説明（その版を保存したアプリのバージョン）。記録がなければ None"""
    if spec is None or not spec.saved_with:
        return None
    return Forms.SAVED_WITH(version=spec.saved_with)


def folder_problem(loaded: Loaded | None) -> Msg | str | None:
    """様式のフォルダを読めていないときの理由（まだ読んでいる・読めない・様式のフォルダがない）。読めていれば None
    （読んだ結果の error は、例外の文の文字列のことがある）"""
    if loaded is None:
        return Forms.LIST_READING
    if loaded.error:
        return loaded.error
    if loaded.folder is None:
        return Forms.NO_FOLDER
    return None


def delete_question(spec: FormSpec | None, problem: Problem | None) -> Msg:
    """様式を削除する前の問い"""
    return Forms.DELETE_QUESTION(name=form_name(spec, problem))


def delete_failed_text(error: BaseException) -> Msg:
    """様式を削除できなかったときの文（理由は、ファイルの操作の失敗の理由。texts.file_error_reason）"""
    return Forms.DELETE_FAILED(error=texts.file_error_reason(error))


def deleted_text(warnings: list[object]) -> Join:
    """様式を削除したが、その後の処理でできなかったこと（warnings）があったときの文"""
    return done_with_warnings(Forms.DELETED, warnings)


def template_failed_text(error: BaseException) -> Msg | Join:
    """見本の画像を読めなかったときの文（見本の画像を読めない例外なら、その文のまま）"""
    if isinstance(error, formstore.FormError):
        return error.text
    return Forms.TEMPLATE_FAILED(error=texts.error_reason(error))


def replacing_notice(
    spec: FormSpec, moved: tuple[list, list] | None, error: BaseException | None
) -> Msg | Join:
    """用紙の置き換えで範囲を描く画面を開くときの、状態の行の初めの値。moved は新しいページの上に移した範囲
    （(範囲, 消す範囲)。移せなければ None）、error は移せなかった理由（なければ None）

    移せたときは、前の記録で枠の線があった組の線が新しいページで見つからない範囲を示す。
    """
    if moved is None:
        reason = (
            None
            if error is None
            else Forms.NOT_MOVED_REASON(error=texts.error_reason(error))
        )
        return Join("", (Forms.NOT_MOVED, reason))
    fields, _ = moved
    lost = [
        new.name
        for old, new in zip(spec.fields, fields)
        if set(formstore.frame_pairs(old)) - set(new.frame or ())
    ]
    if not lost:
        return Forms.MOVED
    frames = Forms.FRAMES_LOST(names=texts.names(lost), count=len(lost))
    return texts.sentences(Forms.MOVED, frames)


def replace_question(warnings: list[Msg]) -> Join:
    """用紙の置き換えで範囲を描く画面を開く前に、警告を並べて、置き換えを続けるかを尋ねる文"""
    return Join("\n", (*warnings, Forms.REPLACE_QUESTION))


# ---------------------------------------------------------------- 様式の操作の結果の文


def unclear_text(name: str, line: str, deletions: tuple[str, ...]) -> Msg | Join:
    """保存の直前に、類似した様式と題名で見分けられないときの文。line は題名の語に入れる
    1行の案、deletions は消す行

    案を作れないとき（line が ""。登録済みの様式と同じ年分の見本から登録したときなど）は、年分を足しても見分けられない
    ので、例を出さずに、その様式を編集するよう伝える（例を出すと、例のとおりにしても見分けられず、誤った
    操作に導くため）。
    """
    if not line:
        return Forms.UNCLEAR_SAME(name=name)
    text = Forms.UNCLEAR(name=name, heading=Forms.WORDS_HEADING, line=line)
    delete = None
    if deletions:
        delete = Forms.UNCLEAR_DELETE(rows=texts.quoted(deletions), name=name)
    return texts.sentences(text, delete, Forms.SAVE_QUESTION)


def similar_text(similar: tuple[FormSpec, ...]) -> Msg | Join:
    """登録を始めるときに、選んだページが登録済みの様式の見本に類似していたときの文（similar は点の多い順）"""
    first, *rest = similar
    text = Forms.SIMILAR(name=first.name)
    if not rest:
        return text
    names = texts.quoted([s.name for s in rest], title=True)
    return texts.sentences(text, Forms.SIMILAR_OTHERS(names=names, count=len(rest)))


def replace_text(spec: FormSpec, other: FormSpec) -> Msg:
    """置き換えるときに、選んだページがほかの様式の見本により類似していたときの文"""
    return Forms.REPLACE_SIMILAR(name=spec.name, other=other.name)


# ---------------------------------------------------------------- 範囲を描く画面


def editor_title(spec: FormSpec | None, replacing: bool) -> Msg:
    """範囲を描く画面の題名（spec が None なら登録。replacing は「用紙を置き換える」で開いたとき）"""
    if spec is None:
        return Forms.REGISTER_TITLE
    if replacing:
        return Forms.REPLACE_TITLE(name=spec.name)
    return Forms.EDIT_TITLE(name=spec.name)


def register_notice(line_match_found: bool) -> Msg | None:
    """登録で範囲を描く画面を開くときの、状態の行の初めの値。罫線の一致度の下限の初めの値を、ほかの様式の罫線と
    比べて求められなかったときだけ、比べない値にしたことを知らせる（ほかは None）"""
    if line_match_found:
        return None
    return Forms.LIMIT_NOT_COMPARED(limit=f"{formstore.LINE_MATCH_MIN:.2f}")


def range_name(erase: bool, number: int) -> Msg:
    """描いた範囲の名前の初めの値（「範囲1」、見本から消す範囲なら「消す範囲1」）"""
    return (Forms.ERASE_RANGE_NAME if erase else Forms.RANGE_NAME)(number=number)


def range_kind_text(erase: bool) -> Msg:
    """範囲の表の種類の列の文"""
    return Forms.ERASE_KIND if erase else Common.MASK


def title_failed_text(error: BaseException) -> Msg:
    """題名を読めなかったときの文（読み取りが失敗したとき）"""
    return Forms.TITLE_FAILED_REASON(error=texts.error_reason(error))


def title_read_text() -> Msg:
    """読めた題名を、題名の語の欄に入れたときの文"""
    return Forms.TITLE_READ(heading=Forms.WORDS_HEADING)


def check_failed_text(error: BaseException) -> Msg:
    """保存の前に確かめることができなかったときの文"""
    return Forms.CHECK_FAILED(error=texts.error_reason(error))


def folder_failed_text(error: BaseException) -> Msg:
    """保存の直前に、様式のフォルダを読めなかったときの文"""
    return Forms.FOLDER_FAILED(error=texts.error_reason(error))


def save_failed_text(error: BaseException) -> Msg:
    """様式を保存できなかったときの文（理由は、ファイルの操作の失敗の理由。texts.file_error_reason）"""
    return Forms.SAVE_FAILED(error=texts.file_error_reason(error))


def save_done_text(warnings: list[object]) -> Join:
    """様式を保存したが、その後の処理でできなかったこと（warnings）があったときの文"""
    return done_with_warnings(Forms.SAVED, warnings)


# ---------------------------------------------------------------- 範囲を描く画面の保存の前の確認
# 画面の側は、文をダイアログに出し、解析のプロセス・裏のスレッドに頼む順だけを持つ


def save_problem(name: str, others: Sequence[FormSpec], has_fields: bool) -> Msg | None:
    """保存できない理由（名前と範囲）。今の順に調べ、最初に当たったものの文。なければ None"""
    if not name:
        return Forms.NAME_EMPTY
    if name in formstore.RESERVED_NAMES:
        return Forms.NAME_RESERVED(name=name)
    if formstore.has_control(name):  # 読み込むときに読めない様式になるため
        return Forms.NAME_CONTROL
    if any(f.name == name for f in others):
        return Forms.NAME_TAKEN(name=name)
    if not has_fields:
        return Forms.NO_FIELDS
    return None


def not_aligned_text(inliers: int, needed: int) -> Msg:
    """保存の前の確認で、新しい見本の画像と元の画像を位置合わせできなかったときの文。整合した特徴点が足りていても、
    移した形や大きさが用紙として成り立たなければ位置合わせは成り立たない（align.plausible）ので、そのときは点の数を
    足りないとは言わない"""
    if inliers >= needed:
        return Forms.NOT_ALIGNED_SIZE(inliers=inliers)
    return Forms.NOT_ALIGNED(inliers=inliers, needed=needed)


def written_warning(names: Sequence[str]) -> Msg:
    """記入があるとみた範囲の警告"""
    return Forms.WRITTEN(names=texts.quoted(names))


def page_warnings(
    distorted: bool, written: Sequence[str], source_dpi: float | None
) -> list[Msg]:
    """登録と置き換えで、範囲を描く画面を開く前に確かめてもらう警告（初めの範囲の記入、写真などで歪んだ画像、
    低い解像度）。どれも、続けるかを尋ねるだけで止めない"""
    warnings = []
    if written:
        warnings.append(written_warning(written))
    if distorted:
        warnings.append(Forms.DISTORTED)
    if source_dpi is not None and source_dpi < MIN_DPI:
        warnings.append(Forms.LOW_DPI(dpi=f"{source_dpi:.0f}", min_dpi=MIN_DPI))
    return warnings


def page_check_warnings(check, error, source_dpi: float | None) -> list[Msg]:
    """範囲を描く画面を開く前に確かめた結果（analysis.check_page）の警告。確かめられなければ、その理由を警告にする
    （確かめずに進んだことを知らせる）"""
    if error is not None:
        return [Forms.PAGE_CHECK_FAILED(error=texts.error_reason(error))]
    return page_warnings(check.distorted, check.written, source_dpi)


def register_question(warnings: list[Msg]) -> Join:
    """登録で範囲を描く画面を開く前に、警告を並べて、登録を続けるかを尋ねる文（警告がなくても尋ねる）"""
    return Join("\n", (*warnings, Forms.REGISTER_QUESTION))


def save_warnings(written: Sequence[str], inliers: int) -> list[Msg]:
    """保存の前に確かめてもらう警告：描いた範囲の記入（登録と置き換え）と、位置合わせの手がかりが少ない様式
    （inliers は、保存の前の確認で、見本の画像と元の画像の整合した特徴点の数）"""
    warnings = [written_warning(written)] if written else []
    if inliers < FEW_POINTS:
        warnings.append(Forms.FEW_POINTS(inliers=inliers))
    return warnings


def save_question(warnings: list[Msg]) -> Join:
    """保存の前に、警告を並べて、保存するかを尋ねる文"""
    return Join("\n", (*warnings, Forms.SAVE_QUESTION))


def overwrite_question(spec: FormSpec | None, saved: Saved | None) -> Msg | str | None:
    """保存の直前に読み直した版（saved）が、編集を始めたときの版と違うときに、上書きしてよいかを尋ねる文。
    同じなら None"""
    expected = spec.revision if spec is not None else None
    current = saved.revision if saved is not None else None
    if current == expected:
        return None
    if saved is None:
        return Forms.REMOVED_QUESTION
    return saved.conflict_text()
