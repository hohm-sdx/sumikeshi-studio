# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""起動の画面と様式の画面に出す、様式の一覧と様式の操作の文と条件（formspresenter.py）のテスト
（画面の部品は使わない）"""

import dataclasses
from pathlib import Path
from types import SimpleNamespace

from conftest import shown
from userforms import bundled, install_bundled, write_form

from sumikeshi_studio import (
    formsave,
    formspresenter,
    formstore,
    i18n,
    imaging,
    texts,
    tones,
)
from sumikeshi_studio.formstore import FolderChoice


def user_folder(folder):
    """配布用パッケージの3様式（扶養控除等申告書は編集したもの）、登録した様式、読めない様式のファイルを置いた様式のフォルダの、
    読んだ結果"""
    install_bundled(folder)
    write_form(folder, "nta-fuyou-r9", "扶養控除等申告書", fields=3, revision=2)
    write_form(folder, "u-aaaa", "医療費控除の明細書", base="nta-kihai-r8")
    (folder / "u-broken.json").write_text("{", encoding="utf-8")
    return formstore.load(FolderChoice(folder, formstore.ORIGIN_USER))


def test_form_rows_status_and_saved_text(tmp_path):
    """様式の一覧の行は、読めた様式（名前の順）のあとに読めないファイルを並べる。状態のラベルは、使える様式・この PC
    で使わない様式・新しいバージョンで保存した様式・読めないファイルで変わる。起動の画面の名前の下には保存の情報を
    出し、読めないファイルと保存の記録のない様式は出さない"""
    loaded = user_folder(tmp_path)
    rows = formspresenter.form_rows(loaded)
    assert [(i, s is not None, p is not None) for i, s, p in rows] == [
        ("nta-hoken-r8", True, False),
        ("u-aaaa", True, False),
        ("nta-kihai-r8", True, False),
        ("nta-fuyou-r9", True, False),
        ("u-broken", False, True),
    ]
    hoken, user, _, edited = (r[1] for r in rows[:4])
    problem = rows[4][2]
    assert shown(formspresenter.form_status(hoken)) == ("✓ 問題なし", tones.GOOD)
    assert shown(formspresenter.form_status(hoken, off=True)) == (
        "✕ この PC では使わない",
        tones.ERROR,
    )
    newer = dataclasses.replace(user, format=formstore.FORMAT + 1)
    assert shown(formspresenter.form_status(newer)) == (
        "✓ 使える（新しいバージョンで保存。このバージョンでは編集できません）",
        tones.GOOD,
    )
    assert shown(formspresenter.form_status(None, problem)) == (
        "✕ 読めません（ファイルの中身が様式の形になっていません）",
        tones.ERROR,
    )
    assert shown(formspresenter.saved_text(edited)) == "2026-11-07 yamada が保存"
    assert shown(formspresenter.saved_text(user)) == "2026-11-07 yamada が保存"
    # 配布用パッケージのファイルのまま（保存の記録がない）
    assert shown(formspresenter.saved_text(hoken)) == ""
    assert shown(formspresenter.saved_text(None)) == ""
    assert shown(formspresenter.form_cells(hoken, None))[:4] == [
        "保険料控除申告書",
        "第0版",
        "",
        "",
    ]
    assert shown(formspresenter.form_cells(edited, None)) == [
        "扶養控除等申告書",
        "第2版",
        "2026-11-07 10:15",
        "yamada",
        "3",
        "0",
        "、".join(edited.title_words),
        "✓ 問題なし",
    ]
    assert shown(formspresenter.form_cells(None, problem)) == [
        "u-broken.json",
        *[""] * 6,
        "✕ 読めません（ファイルの中身が様式の形になっていません）",
    ]


def test_load_failed_keeps_folder_only_when_given():
    """様式を読む処理が例外で終わったときの結果。理由は、想定外の例外なら汎用の文、文を持つ例外ならその文。読もうと
    した様式のフォルダを渡すと、その場所と出どころを持つ"""
    failed = formspresenter.load_failed(OSError("つながりません"))
    assert shown(failed.error) == (
        "様式を読めませんでした。想定していないエラーが起きました（OSError）。"
    )
    assert failed.folder is None and failed.forms == []
    unreadable = formstore.FormError(texts.Forms.FOLDER_UNREADABLE(folder="/共有"))
    assert shown(formspresenter.load_failed(unreadable).error) == (
        "様式を読めませんでした。"
        + shown(texts.Forms.FOLDER_UNREADABLE(folder="/共有"))
    )
    choice = FolderChoice(Path("/共有"), formstore.ORIGIN_USER)
    failed = formspresenter.load_failed(RuntimeError("x"), choice)
    assert (failed.folder, failed.origin) == (Path("/共有"), formstore.ORIGIN_USER)


def test_launcher_conditions(tmp_path):
    """起動の画面の、墨消しの画面を開けるか・様式の編集の画面を開けるか・一覧の下の文・件数の文・準備の状態のラベル"""
    install_bundled(tmp_path / "good")
    good = formstore.load(FolderChoice(tmp_path / "good", formstore.ORIGIN_USER))
    blocked = user_folder(tmp_path / "blocked")
    broken = formstore.Loaded(error="様式のフォルダを読めません。")
    assert formspresenter.can_blackout(good, False)
    assert not formspresenter.can_blackout(good, True)  # 読んでいる
    assert not formspresenter.can_blackout(None, False)  # 読む前
    assert not formspresenter.can_blackout(blocked, False)  # 使う様式を読めない
    assert not formspresenter.can_blackout(broken, False)  # 様式のフォルダを読めない
    assert formspresenter.can_edit_forms(True, False)
    # 準備の途中か、準備に失敗した
    assert not formspresenter.can_edit_forms(False, False)
    # 様式のフォルダを確かめている・コピーしている
    assert not formspresenter.can_edit_forms(True, True)
    assert shown(formspresenter.status_message(good, False, None)) == ""
    assert shown(formspresenter.status_message(None, False, None)) == ""
    assert (
        shown(formspresenter.status_message(good, True, None))
        == "様式のフォルダを読んでいます…"
    )
    assert (
        shown(formspresenter.status_message(broken, False, None))
        == "様式のフォルダを読めません。"
    )
    assert shown(formspresenter.status_message(blocked, False, None)) == shown(
        blocked.blocking_text()
    )
    assert shown(formspresenter.status_message(good, False, "理由")) == (
        "起動の準備ができませんでした。理由"
    )
    assert shown(formspresenter.status_message(broken, False, "理由")) == (
        "起動の準備ができませんでした。理由\n様式のフォルダを読めません。"
    )
    assert shown(formspresenter.summary_text(good, False, 3)) == (
        "3件のうち3件を使います。"
        + shown(texts.Forms.TIME_NOTE)
        + shown(texts.Forms.SUMMARY_NOTE)
    )
    assert shown(formspresenter.summary_text(good, True, 3)) == ""
    assert shown(formspresenter.summary_text(None, False, 0)) == ""
    assert shown(formspresenter.ready_status("理由", True)) == (
        "✕ 起動の準備ができませんでした",
        tones.ERROR,
    )
    assert shown(formspresenter.ready_status(None, True)) == (
        "✓ 準備ができました",
        tones.GOOD,
    )
    assert shown(formspresenter.ready_status(None, False)) == (
        "準備しています…",
        tones.NEUTRAL,
    )
    # 部品を止められて起動の準備ができなかったときは、中立の色で「✕」を付けない（理由は起動の画面の中央の枠に出す）
    assert shown(
        formspresenter.ready_status(texts.Common.PARTS_BLOCKED_FIRST, False, None, True)
    ) == ("起動の準備ができませんでした", tones.NEUTRAL)
    # 止められた部品を読み込み直しているあいだは、部品の確認の枠の見出しと同じ文
    assert shown(
        formspresenter.ready_status(None, False, texts.Common.PARTS_CHECKING)
    ) == ("Windows がアプリの部品を確かめています…", tones.NEUTRAL)


def test_no_forms_notice(tmp_path):
    """様式のフォルダを読めて、様式も読めない様式のファイルも1つもないときは、ファイルは開けるが、どのページも
    様式不明になることを一覧の下に示す。「使う」をすべて外したとき・読めない様式だけのときは示さない"""
    (tmp_path / "空").mkdir()
    empty = formstore.load(FolderChoice(tmp_path / "空", formstore.ORIGIN_USER))
    assert formspresenter.can_blackout(empty, False)
    assert shown(formspresenter.status_message(empty, False, None)) == (
        "様式のフォルダに様式がありません。このままファイルを開くと、どのページも「様式不明」になり、墨消しする欄が"
        "自動では決まりません。「サンプルの様式を入れる」で、国税庁の様式を入れられます。ほかの帳票は、"
        "「様式を編集」の「新しい様式を登録」で登録できます。"
    )
    assert formspresenter.no_forms(empty) and not formspresenter.no_forms(None)
    assert (
        shown(formspresenter.status_message(empty, True, None))
        == "様式のフォルダを読んでいます…"
    )
    assert shown(formspresenter.status_message(empty, False, "理由")).startswith(
        "起動の準備ができませんでした。理由\n様式のフォルダに様式がありません。"
    )
    install_bundled(tmp_path / "使わない")
    off = formstore.load(
        FolderChoice(tmp_path / "使わない", formstore.ORIGIN_USER),
        {"nta-fuyou-r9", "nta-hoken-r8", "nta-kihai-r8"},
    )
    assert (
        off.active == ()
        and shown(formspresenter.status_message(off, False, None)) == ""
    )
    (tmp_path / "読めない").mkdir()
    (tmp_path / "読めない" / "u-broken.json").write_text("{", encoding="utf-8")
    broken = formstore.load(FolderChoice(tmp_path / "読めない", formstore.ORIGIN_USER))
    assert shown(formspresenter.status_message(broken, False, None)) == shown(
        broken.blocking_text()
    )
    i18n.set_language(i18n.EN)
    assert shown(formspresenter.status_message(empty, False, None)).startswith(
        'The forms folder has no forms. If you open files now, every page becomes "Unknown form"'
    )


def test_list_actions(tmp_path):
    """様式の一覧のボタン（編集・置き換え・削除・登録）を押せるかと、一覧の下の文。削除は、配布用パッケージの様式も画面から
    登録した様式も、読めないファイルもできる。新しいバージョンのアプリで保存された様式は、登録のほかは押せない。
    読み書きの途中は、どれも押せない。出す文がないときと、読み書きの途中の一覧の下の文は None（読み書きの途中は、
    画面の側が一覧の下の文を変えない）"""
    loaded = user_folder(tmp_path)
    rows = {i: (i, s, p) for i, s, p in formspresenter.form_rows(loaded)}

    def buttons(row, busy=False, folder=loaded):
        a = formspresenter.list_actions(*row, busy, folder)
        status = None if a.status is None else shown(a.status)
        return (a.edit, a.replace, a.delete, a.register), status

    edited = rows["nta-fuyou-r9"]
    newer = (
        edited[0],
        dataclasses.replace(edited[1], format=formstore.FORMAT + 1),
        None,
    )
    newer_file = (
        "u-new",
        None,
        formstore.Problem("u-new.json", "", "理由", newer=True),
    )
    broken_nta = (
        "nta-hoken-r8",
        None,
        formstore.Problem("nta-hoken-r8.json", "", "理由"),
    )
    #                                     編集   置換   削除   登録
    assert buttons((None, None, None)) == ((False, False, False, True), None)
    assert buttons(rows["u-aaaa"]) == ((True, True, True, True), None)
    assert buttons(rows["nta-hoken-r8"]) == ((True, True, True, True), None)
    assert buttons(edited) == ((True, True, True, True), None)
    assert buttons(broken_nta) == ((False, False, True, True), None)
    assert buttons(rows["u-broken"]) == ((False, False, True, True), None)
    assert buttons(newer) == ((False,) * 3 + (True,), shown(texts.Forms.NEWER_FORM))
    assert buttons(newer_file) == (
        (False,) * 3 + (True,),
        shown(texts.Forms.NEWER_FORM),
    )
    assert buttons(rows["u-aaaa"], busy=True) == ((False,) * 4, None)
    assert buttons(newer, folder=None) == (
        (False,) * 3 + (True,),
        shown(texts.Forms.NEWER_FORM),
    )
    # 様式のフォルダを読めないときの文は、新しいバージョンのアプリで保存した様式の文より先に出す
    broken = formstore.Loaded(error="様式のフォルダを読めません。")
    assert buttons(newer, folder=broken)[1] == "様式のフォルダを読めません。"
    assert (
        buttons((None, None, None), folder=broken)[1] == "様式のフォルダを読めません。"
    )


def test_pick_page_status():
    """様式の編集の画面の下の文：解析中はそのことを、用紙のページを選ぶのを待っていて2ページ以上あれば、登録か
    置き換えかに合わせて選び方を出す"""
    analyzing = "ページを解析しています（向きと傾きを直しています）…"
    assert shown(formspresenter.pick_page_status(True, True, 2)) == analyzing
    assert shown(formspresenter.pick_page_status(True, None, 0)) == analyzing
    assert shown(formspresenter.pick_page_status(False, True, 2)) == (
        "様式にするページを選び、「このページを使う」を押してください"
    )
    assert shown(formspresenter.pick_page_status(False, False, 3)) == (
        "新しい用紙にするページを選び、「このページを使う」を押してください"
    )
    assert shown(formspresenter.pick_page_status(False, True, 1)) == ""
    assert shown(formspresenter.pick_page_status(False, None, 2)) == ""


def test_done_with_warnings():
    assert i18n.render(
        formspresenter.done_with_warnings("保存しました", ["一", "二"])
    ) == ("保存しました。ただし、次のことができませんでした。\n・一\n・二")


def test_unclear_text_without_suggestion():
    """保存の直前に、題名の語の案を作れないとき（登録済みの様式と同じ年分の見本から登録したときなど）は、例を出さずに、
    その様式を編集するよう伝える。案を作れるときは、案と消す行を示す"""
    text = shown(formspresenter.unclear_text("扶養控除等申告書", "", ()))
    assert text == (
        "この様式の見本は、様式『扶養控除等申告書』の見本に類似していて、2つの見本の題名からは"
        "見分けられませんでした。同じ帳票なら、新しく登録せずに、様式『扶養控除等申告書』を編集してください。"
    )
    assert "例：" not in text and "案：" not in text
    text = shown(
        formspresenter.unclear_text(
            "扶養控除等申告書", "令和8年分　扶養控除等", ("扶養控除等",)
        )
    )
    assert "1行（案：令和8年分　扶養控除等）を入れてください。" in text
    assert (
        "「扶養控除等」の行は、『扶養控除等申告書』の見本の題名にもあるので消してください。"
        in text
    )
    assert text.endswith("保存しますか？")


def test_similar_and_replace_text():
    """登録を始めるときと置き換えるときの、類似した様式があることを示す文"""
    fuyou, hoken = bundled("nta-fuyou-r9"), bundled("nta-hoken-r8")
    assert shown(formspresenter.similar_text((fuyou, hoken))) == (
        "選んだページは、登録済みの様式『扶養控除等申告書』の見本に類似しています。"
        "様式『保険料控除申告書』の見本にも類似しています。"
    )
    assert shown(formspresenter.similar_text((hoken,))) == (
        "選んだページは、登録済みの様式『保険料控除申告書』の見本に類似しています。"
    )
    assert shown(formspresenter.replace_text(fuyou, hoken)) == (
        "選んだページは、置き換える様式『扶養控除等申告書』よりも、様式『保険料控除申告書』の見本に類似しています。"
        "置き換える様式が『扶養控除等申告書』で正しいか確かめてください。"
    )


# ---- 範囲を描く画面の保存の前の確認


def test_save_problem_checks_in_order():
    """保存できない理由は、名前がない → 使えない名前 → 制御文字 → 同じ名前 → 範囲がない、の順に調べる"""
    hoken = bundled("nta-hoken-r8")
    assert (
        shown(formspresenter.save_problem("", [hoken], False))
        == "様式の名前を入れてください。"
    )
    assert shown(formspresenter.save_problem(formstore.UNKNOWN, [], True)) == (
        "「様式不明」は様式の名前に使えません。"
    )
    assert shown(formspresenter.save_problem("a\x07b", [], True)) == (
        "様式の名前に使えない文字（制御文字）があります。"
    )
    assert shown(formspresenter.save_problem(hoken.name, [hoken], False)) == (
        "「保険料控除申告書」という名前の様式がすでにあります。別の名前にしてください。"
    )
    assert shown(formspresenter.save_problem("住宅", [hoken], False)) == (
        "墨消しする範囲を1つ以上描いてください。"
    )
    assert formspresenter.save_problem("住宅", [hoken], True) is None


def test_not_aligned_text_and_save_warnings():
    assert shown(formspresenter.not_aligned_text(42, 150)) == (
        "この画像では位置合わせの手がかりが足りません（元の画像と整合した特徴点：42点。150点以上が要ります）。"
        "保存しません。消す範囲を狭くするか、別のページから登録してください。"
    )
    # 点は足りているが、移した大きさが合わずに成り立たないとき（点が足りないとは言わない）
    assert shown(formspresenter.not_aligned_text(200, 150)) == (
        "この画像では、元の画像と位置合わせした大きさが合いません（元の画像と整合した特徴点：200点）。"
        "保存しません。消す範囲を狭くするか、別のページから登録してください。"
    )
    written = "範囲「本人」「配偶者」に記入があるようです。"
    distorted = (
        "このページは、用紙が歪んで写っているようです。歪んだ画像を見本にすると、"
        "スキャンしたページで範囲が欄からずれることがあります。"
    )
    low = "元のページの解像度は 100dpi です。見本には 150dpi 以上のスキャンを使ってください。"
    # 範囲を描く画面を開く前の警告は、記入・歪み・解像度の順
    assert shown(formspresenter.page_warnings(True, ["本人", "配偶者"], 100)) == [
        written,
        distorted,
        low,
    ]
    assert shown(formspresenter.page_warnings(False, [], 149.6)) == [
        "元のページの解像度は 150dpi です。見本には 150dpi 以上のスキャンを使ってください。"
    ]  # 下限より低ければ、表示は四捨五入した値
    assert shown(formspresenter.page_warnings(False, [], 150)) == []
    assert shown(formspresenter.page_warnings(False, [], None)) == []
    # 保存の前の警告は、描いた範囲の記入だけ
    assert shown(formspresenter.save_warnings(["本人", "配偶者"], 6000)) == [written]
    assert shown(formspresenter.save_warnings([], 1500)) == []
    # 確認の点が 1,500 点未満なら、位置合わせの手がかりが少ないことを知らせる（記入の警告の後に並べる）
    few = (
        "この様式は、文字や線が少なく、位置合わせの手がかりが少ないようです（1499点）。"
        "スキャンの状態によっては、様式不明になることがあります。"
    )
    assert formspresenter.FEW_POINTS == 1500
    assert shown(formspresenter.save_warnings([], 1499)) == [few]
    assert shown(formspresenter.save_warnings(["本人", "配偶者"], 1499)) == [
        written,
        few,
    ]


def test_overwrite_question():
    """保存の直前に読み直した版が、編集を始めたときの版と違うときだけ尋ねる"""
    user = dataclasses.replace(
        bundled("nta-hoken-r8"), id="u-0001", revision=2, folder="/様式"
    )
    same = formsave.Saved(2, "2026-11-07T10:15:00", "yamada")
    later = formsave.Saved(3, "2026-11-08T09:00:00", "tanaka")
    assert formspresenter.overwrite_question(user, same) is None
    assert (
        formspresenter.overwrite_question(None, None) is None
    )  # 新しい様式で、まだない
    assert shown(formspresenter.overwrite_question(user, None)) == (
        "この様式は、ほかの人が様式のフォルダから外しています（削除の操作など）。"
        "保存し直しますか？"
    )
    assert shown(formspresenter.overwrite_question(user, later)) == shown(
        later.conflict_text()
    )


# ---------------------------------------------------------------- 英語の画面


def test_english_texts(tmp_path):
    """英語の画面では、様式の一覧と様式の操作の文を英語の文にし、値・数・区切り・箇条を英語の書き方にする"""
    loaded = user_folder(tmp_path)
    i18n.set_language(i18n.EN)
    rows = formspresenter.form_rows(loaded)
    spec = {i: s for i, s, _ in rows}
    assert shown(formspresenter.form_status(spec["nta-hoken-r8"])) == (
        "✓ OK",
        tones.GOOD,
    )
    assert (
        shown(formspresenter.form_status(spec["u-aaaa"], None, True))[0]
        == "✕ Not used on this PC"
    )
    problem = rows[-1][2]
    assert shown(formspresenter.form_status(None, problem))[0].startswith(
        "✕ Cannot read ("
    )
    assert (
        shown(formspresenter.saved_text(spec["nta-fuyou-r9"]))
        == "Saved by yamada on 2026-11-07"
    )
    cells = shown(formspresenter.form_cells(spec["nta-fuyou-r9"], None))
    assert cells[1] == "Revision 2"
    words = dataclasses.replace(spec["u-aaaa"], title_words=("医療費控除", "令和9年分"))
    assert shown(formspresenter.form_cells(words, None))[6] == "医療費控除, 令和9年分"
    assert (
        shown(formspresenter.folder_label(Path("/f"), formstore.ORIGIN_USER))
        == "Forms folder: /f (selected folder)"
    )
    assert (
        shown(formspresenter.folder_label(Path("/f"), formstore.ORIGIN_DEFAULT))
        == "Forms folder: /f (default location)"
    )
    assert shown(formspresenter.summary_text(loaded, False, 5)) == (
        "Using 4 of 5 forms. The more forms you use, the longer the analysis takes. "
        'Documents of forms with "Use" unchecked are not redacted automatically on this PC.'
    )
    one = formstore.Loaded(None, forms=[spec["nta-hoken-r8"]])
    assert shown(formspresenter.summary_text(one, False, 1)).startswith(
        "Using 1 of 1 form. "
    )
    assert shown(formspresenter.ready_status(None, True)) == ("✓ Ready", tones.GOOD)
    assert shown(formspresenter.ready_status("E", False))[0] == "✕ Preparation failed"
    assert (
        shown(formspresenter.status_message(None, False, "OSError: x"))
        == "Preparation failed. OSError: x"
    )
    assert (
        shown(formspresenter.status_message(None, True, None))
        == "Reading the forms folder…"
    )
    assert i18n.render(formspresenter.done_with_warnings("Saved", ["a", "b"])) == (
        "Saved. However, the following could not be done:\n- a\n- b"
    )
    text = shown(
        formspresenter.unclear_text(
            "扶養控除等申告書", "令和9年分 扶養", ("扶養", "令和9年分")
        )
    )
    assert text.endswith(
        'Delete the lines "扶養", "令和9年分", because they also appear in the title of the sample image of '
        '"扶養控除等申告書". Save anyway?'
    )
    assert (
        '"If the title contains the following words, the page is identified as this form" box'
        in text
    )
    two = shown(formspresenter.similar_text((spec["nta-fuyou-r9"], spec["u-aaaa"])))
    assert two == (
        'The selected page is similar to the sample image of the registered form "扶養控除等申告書". '
        'It is also similar to the sample image of the form "医療費控除の明細書".'
    )
    three = shown(
        formspresenter.similar_text(
            (spec["nta-fuyou-r9"], spec["u-aaaa"], spec["nta-hoken-r8"])
        )
    )
    assert three.endswith(
        'the sample images of the forms "医療費控除の明細書", "保険料控除申告書".'
    )
    assert (
        shown(formspresenter.save_problem("様式不明", [], True))
        == '"様式不明" cannot be used as a form name.'
    )
    assert shown(formspresenter.page_warnings(True, ["本人"], 100.4)) == [
        'The areas "本人" seem to have entries.',
        (
            "The paper on this page appears to be distorted in the image. If a distorted image is used as the "
            "sample image, the areas may be off the fields on scanned pages."
        ),
        "The resolution of the original page is 100 dpi. Use a scan of 150 dpi or higher for the sample image.",
    ]
    assert shown(formspresenter.save_warnings([], 443)) == [
        (
            "This form has little text and few lines, so there seem to be few cues for alignment (443 points). "
            'Depending on the condition of the scan, pages may become "Unknown form".'
        )
    ]


def test_folder_switch_texts():
    """様式のフォルダを替えるときの、コピーを尋ねる文（変更・既定の場所に戻す）、新しいフォルダの様式を使う文、
    「既定の場所に戻す」の説明、コピーの失敗の文。英語は様式の数で単数と複数を分ける"""
    old, new = Path("/前"), Path("/新")
    assert shown(formspresenter.copy_question(False, old, new, 3)) == (
        "前のフォルダの様式を、選んだフォルダにコピーしますか？",
        (
            "選んだフォルダ（/新）には様式がありません。前のフォルダ（/前）の様式3件をコピーできます。"
            "前のフォルダの様式は消えません。"
        ),
        ("コピーする", "コピーしない", "変更しない"),
    )
    assert shown(formspresenter.copy_question(True, old, new, 2)) == (
        "様式のフォルダを既定の場所に戻しますか？",
        (
            "既定の場所（/新）には様式がありません。今のフォルダ（/前）の様式2件を、既定の場所にコピーできます。"
            "今のフォルダの様式は消えません。"
        ),
        ("コピーして戻す", "コピーせずに戻す", "戻さない"),
    )
    assert shown(formspresenter.switched_text(old, new, 4)) == (
        "選んだフォルダの様式を使います。",
        (
            "選んだフォルダ（/新）には様式が4件あります。前のフォルダ（/前）の様式は消えませんが、この PC では"
            "使わなくなります。"
        ),
    )
    assert shown(formspresenter.reset_info(new, old, 3)) == (
        "既定の場所（/新）の様式3件を使います。今のフォルダ（/前）の様式は消えませんが、この PC では使わなく"
        "なります。"
    )
    assert shown(formspresenter.reset_info(new, old, 0)) == (
        "既定の場所：/新。今のフォルダ（/前）の様式は消えませんが、この PC では使わなくなります。"
    )
    i18n.set_language(i18n.EN)
    text, info, buttons = shown(formspresenter.copy_question(False, old, new, 1))
    assert text == "Copy the forms in the previous folder to the selected folder?"
    assert info == (
        "The selected folder (/新) has no forms. You can copy the 1 form in the previous folder (/前). "
        "The form in the previous folder is not deleted."
    )
    assert buttons == ("Copy", "Don't copy", "Keep current folder")
    text, info, buttons = shown(formspresenter.copy_question(True, old, new, 2))
    assert text == "Use the default location for the forms folder?"
    assert info.startswith(
        "The default location (/新) has no forms. You can copy the 2 forms"
    )
    assert buttons == (
        "Copy and use default",
        "Use default without copying",
        "Keep current folder",
    )
    assert shown(formspresenter.switched_text(old, new, 3)) == (
        "The forms in the selected folder will be used.",
        (
            "The selected folder (/新) has 3 forms. The forms in the previous folder (/前) are not deleted, but "
            "they will no longer be used on this PC."
        ),
    )
    assert shown(formspresenter.reset_info(new, old, 1)).startswith(
        "The 1 form in the default location (/新) will be used."
    )
    assert shown(texts.Forms.COPY_FAILED) == (
        "Could not copy the forms. The forms folder is still the previous folder. Remove the cause, and then "
        "try again."
    )
    assert shown(texts.Forms.COPYING) == "Copying the forms…"


def test_launcher_and_forms_window_texts(tmp_path):
    """起動の画面と様式の画面の、値を入れる文と条件で選ぶ文：様式のフォルダで作業しているときの一覧の下の文、
    自分だけの導入もあるときのお知らせ、「使う」のチェックを外すときの確認（読めない様式は、読めた名前かファイルの
    名前）、まだファイルを開けないときの文、予期しない例外、用紙をどこから開くかの問い、ファイルを選ぶダイアログの
    題名、類似した様式を開くボタン、用紙のラベル、ページの一覧、解析できなかったときの文"""
    install_bundled(tmp_path)
    good = formstore.load(FolderChoice(tmp_path, formstore.ORIGIN_USER))
    fuyou = bundled("nta-fuyou-r9")
    unnamed = formstore.Problem("u-broken.json", "", "読めません")
    named = formstore.Problem("u-named.json", "医療費", "読めません")
    checking = texts.Forms.CHECKING
    assert shown(formspresenter.status_message(good, True, "理由", checking)) == (
        "様式のフォルダを確かめています…"
    )
    assert shown(formspresenter.mixed_notice(Path("自分"))) == (
        "このアカウントには、自分だけの墨消しスタジオもあります（自分）。",
        shown(texts.Forms.MIXED_INFO),
    )
    question, info = shown(formspresenter.unuse_question(fuyou, None))
    assert question == "「使う」のチェックを外しますか？"
    assert info.startswith("「扶養控除等申告書」のチェックを外すと、この PC では、")
    assert formspresenter.form_name(None, unnamed) == "u-broken.json"
    assert formspresenter.form_name(None, named) == "医療費"
    reason = formspresenter.status_message(good, True, None)
    assert shown(formspresenter.not_ready_text(reason)) == (
        "まだファイルを開けません。様式のフォルダを読んでいます…"
    )
    assert shown(formspresenter.unexpected_error_text(ValueError, ValueError("x"))) == (
        "予期しないエラーが起きました。\nValueError: x"
    )
    not_found = imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf"))
    assert shown(formspresenter.unexpected_error_text(type(not_found), not_found)) == (
        "予期しないエラーが起きました。\nInputError: ファイルが見つかりません: a.pdf"
    )
    # 入れたことの文と、できなかったことの前置きの間の句点は1つ
    assert shown(formspresenter.samples_added_text(Path("様式"), ["a"])) == (
        "様式のフォルダ（様式）に、サンプルの様式を入れました。"
        "ただし、次のことができませんでした。\n・a"
    )
    assert shown(formspresenter.source_question(True)) == (
        "様式にする用紙を、どこから開きますか？"
    )
    assert shown(formspresenter.source_question(False)) == (
        "新しい用紙を、どこから開きますか？"
    )
    assert shown(formspresenter.pick_title(True)) == (
        "様式にする用紙の PDF・画像を選んでください"
    )
    assert shown(formspresenter.pick_title(False)) == (
        "新しい用紙の PDF・画像を選んでください"
    )
    assert shown(formspresenter.open_similar_text(fuyou)) == (
        "様式『扶養控除等申告書』を開く"
    )
    clipboard = formspresenter.clipboard_label(640, 480)
    assert shown(formspresenter.source_text(clipboard)) == (
        "用紙：クリップボードの画像（640×480画素）"
    )
    assert shown(formspresenter.source_text("a.pdf")) == "用紙：a.pdf"
    assert shown(formspresenter.page_items(2)) == ["1ページ", "2ページ"]
    not_found = imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf"))
    assert shown(formspresenter.analysis_failed_texts(not_found)) == (
        "このページを解析できませんでした。ファイルが見つかりません: a.pdf",
        "このページを解析できませんでした。\nファイルが見つかりません: a.pdf",
    )
    assert shown(formspresenter.analysis_failed_texts(KeyError("x")))[0] == (
        "このページを解析できませんでした。想定していないエラーが起きました（KeyError）。"
    )
    i18n.set_language(i18n.EN)
    try:
        assert shown(formspresenter.unuse_question(None, named))[1].startswith(
            'If you uncheck "医療費",'
        )
        assert shown(formspresenter.page_items(1)) == ["Page 1"]
        assert shown(formspresenter.samples_added_text(Path("forms"), ["a"])) == (
            "Added the sample forms to the forms folder (forms). "
            "However, the following could not be done:\n- a"
        )
    finally:
        i18n.set_language(i18n.JA)


def test_form_list_texts(tmp_path):
    """様式の一覧の、値を入れる文と条件で選ぶ文：版の列の説明、様式のフォルダを読めていないときの理由、削除の問いと
    結果、見本の画像を読めないとき（様式のファイルの誤りは、その文のまま）、用紙の置き換えの状態の行の初めの値、
    置き換えを続けるかの問い"""
    install_bundled(tmp_path)
    good = formstore.load(FolderChoice(tmp_path, formstore.ORIGIN_USER))
    fuyou = bundled("nta-fuyou-r9")
    named = formstore.Problem("u-named.json", "医療費", "読めません")
    assert shown(formspresenter.saved_with_tip(None)) == ""
    assert (
        shown(formspresenter.saved_with_tip(dataclasses.replace(fuyou, saved_with="")))
        == ""
    )
    saved = dataclasses.replace(fuyou, saved_with="0.3.0")
    assert shown(formspresenter.saved_with_tip(saved)) == "保存したバージョン：0.3.0"
    assert (
        shown(formspresenter.folder_problem(None)) == "様式のフォルダを読んでいます。"
    )
    broken = formstore.Loaded(error="様式のフォルダを読めません。")
    assert (
        shown(formspresenter.folder_problem(broken)) == "様式のフォルダを読めません。"
    )
    assert shown(formspresenter.folder_problem(formstore.Loaded())) == (
        "様式のフォルダがありません。"
    )
    assert shown(formspresenter.folder_problem(good)) == ""
    assert shown(formspresenter.delete_question(None, named)).startswith(
        "様式「医療費」を削除しますか？\n"
    )
    denied = PermissionError(13, "Permission denied", "a.json")
    assert shown(formspresenter.delete_failed_text(denied)) == (
        "削除できませんでした。PermissionError: [Errno 13] Permission denied: 'a.json'"
    )
    assert shown(formspresenter.deleted_text(["a"])) == (
        "削除しました。ただし、次のことができませんでした。\n・a"
    )
    assert shown(formspresenter.template_failed_text(OSError("x"))) == (
        "見本の画像を読めません。想定していないエラーが起きました（OSError）。"
    )
    unreadable = texts.Forms.TEMPLATE_IMAGE_UNREADABLE(name="住宅", path="p.png")
    assert shown(
        formspresenter.template_failed_text(formstore.FormError(unreadable))
    ) == ("様式「住宅」の見本の画像を読めません。（p.png）")
    not_moved = shown(texts.Forms.NOT_MOVED)
    assert shown(formspresenter.replacing_notice(fuyou, None, None)) == not_moved
    assert shown(formspresenter.replacing_notice(fuyou, None, KeyError("x"))) == (
        not_moved + "（想定していないエラーが起きました（KeyError）。）"
    )
    framed = [dataclasses.replace(f, frame=("top", "bottom")) for f in fuyou.fields]
    spec = dataclasses.replace(fuyou, fields=tuple(framed))
    moved = shown(texts.Forms.MOVED)
    assert shown(formspresenter.replacing_notice(spec, (framed, []), None)) == moved
    lost = [framed[0], dataclasses.replace(framed[1], frame=()), *framed[2:]]
    assert shown(formspresenter.replacing_notice(spec, (lost, []), None)) == (
        moved
        + f"新しいページで、次の範囲の枠の線が見つかりませんでした：{framed[1].name}。"
        "「枠の線」の列を確かめてください。"
    )
    question = shown(formspresenter.replace_question([texts.Forms.DISTORTED]))
    assert question == (
        shown(texts.Forms.DISTORTED) + "\n" + shown(texts.Forms.REPLACE_QUESTION)
    )


def test_editor_texts():
    """範囲を描く画面の、値を入れる文と条件で選ぶ文：題名、登録のときの状態の行の初めの値、範囲の名前と種類、題名を
    読めなかったとき・読めたとき、保存の前の確認・保存の結果、範囲を描く画面を開く前の警告と問い"""
    fuyou = bundled("nta-fuyou-r9")
    assert shown(formspresenter.editor_title(None, False)) == "様式を登録"
    assert shown(formspresenter.editor_title(fuyou, False)) == (
        "様式の編集：扶養控除等申告書"
    )
    assert shown(formspresenter.editor_title(fuyou, True)) == (
        "様式の編集：扶養控除等申告書（新しい用紙への置き換え）"
    )
    assert shown(formspresenter.register_notice(True)) == ""
    assert shown(formspresenter.register_notice(False)) == (
        "ほかの様式の罫線と比べられなかったので、罫線の一致度の下限を "
        f"{formstore.LINE_MATCH_MIN:.2f} にしています"
    )
    assert shown(formspresenter.range_name(False, 2)) == "範囲2"
    assert shown(formspresenter.range_name(True, 1)) == "消す範囲1"
    assert shown(formspresenter.range_kind_text(True)) == "見本から消す"
    assert shown(formspresenter.range_kind_text(False)) == "墨消しする"
    unexpected = "想定していないエラーが起きました（RuntimeError）。"
    assert shown(formspresenter.title_failed_text(RuntimeError("x"))) == (
        "題名を読めませんでした。" + unexpected
    )
    assert shown(formspresenter.title_read_text()).startswith(
        "読めた題名を、「題名に次の語があれば、この様式と判別します」の欄の最後の行に入れました。"
    )
    assert shown(formspresenter.check_failed_text(RuntimeError("x"))) == (
        "保存の前に確かめることができませんでした。" + unexpected
    )
    assert shown(formspresenter.folder_failed_text(RuntimeError("x"))) == (
        "様式のフォルダを読めません。" + unexpected
    )
    assert shown(formspresenter.save_failed_text(OSError("書けない"))) == (
        "保存できませんでした。OSError: 書けない"
    )
    name_error = formsave.SaveError(texts.Forms.IMAGE_NAME_FAILED(name="u-r2.png"))
    assert shown(formspresenter.save_failed_text(name_error)) == (
        "保存できませんでした。見本の画像の名前を決められませんでした（u-r2.png など）"
    )
    assert shown(formspresenter.save_done_text(["a"])) == (
        "保存しました。ただし、次のことができませんでした。\n・a"
    )
    check = SimpleNamespace(distorted=True, written=())
    assert shown(formspresenter.page_check_warnings(check, None, None)) == [
        shown(texts.Forms.DISTORTED)
    ]
    assert shown(formspresenter.register_question([])) == shown(
        texts.Forms.REGISTER_QUESTION
    )
    assert shown(formspresenter.save_question([texts.Forms.DISTORTED])) == (
        shown(texts.Forms.DISTORTED) + "\n" + shown(texts.Forms.SAVE_QUESTION)
    )
    i18n.set_language(i18n.EN)
    try:
        assert shown(formspresenter.editor_title(fuyou, False)).startswith(
            "Edit form: "
        )
        assert shown(formspresenter.range_name(True, 3)) == "Erase area 3"
        assert shown(formspresenter.range_kind_text(False)) == "Redact"
    finally:
        i18n.set_language(i18n.JA)
