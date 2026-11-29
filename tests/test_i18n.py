# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""画面の言語と、文の型を文にする関数のテスト"""

import ast
import pickle
import sys
from pathlib import Path

import pytest

from sumikeshi_studio import (
    backend,
    export,
    formcheck,
    formsave,
    formstore,
    i18n,
    imaging,
    ocr,
    texts,
)
from sumikeshi_studio.message import Join, Msg, TextError

SRC = Path(__file__).resolve().parents[1] / "src" / "sumikeshi_studio"


def test_set_language_rejects_unknown():
    with pytest.raises(ValueError):
        i18n.set_language("fr")
    assert i18n.language() == i18n.JA


def test_field_names():
    """{ } の名前を出てくる順に返す（{{ }} は文字なので数えない）"""
    assert i18n.field_names("{a}と{b:>3}と{a}と{{c}}") == ["a", "b", "a"]
    assert i18n.field_names("値のない文") == []


def test_choose_language(monkeypatch):
    """環境変数、設定に選んだ言語、Windows の表示の言語の順に決める。知らない値は使わない"""
    monkeypatch.setattr(i18n, "system_language", lambda: i18n.EN)
    monkeypatch.setenv(i18n.LANGUAGE_ENV, "ja")
    assert i18n.choose_language("en") == i18n.JA
    monkeypatch.delenv(i18n.LANGUAGE_ENV)
    assert i18n.choose_language("ja") == i18n.JA
    assert i18n.choose_language(None) == i18n.EN
    monkeypatch.setenv(i18n.LANGUAGE_ENV, "fr")
    assert i18n.choose_language("de") == i18n.EN


@pytest.mark.parametrize(
    ("language_id", "expected"),
    [(0x0411, i18n.JA), (0x0409, i18n.EN), (0x0809, i18n.EN), (0x0004, i18n.EN)],
)
def test_system_language_on_windows(monkeypatch, language_id, expected):
    """Windows では、表示の言語の番号の主な言語（下の10ビット）が日本語（0x11）なら日本語"""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(i18n, "_ui_language_id", lambda: language_id)
    assert i18n.system_language() == expected


def test_system_language_on_windows_without_function(monkeypatch):
    """Windows の言語を読めなければ英語"""

    def fail():
        raise OSError("no function")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(i18n, "_ui_language_id", fail)
    assert i18n.system_language() == i18n.EN


def test_system_language_elsewhere(monkeypatch):
    """Windows 以外では、LC_ALL・LC_MESSAGES・LANG の最初にあるもので決める"""
    monkeypatch.setattr(sys, "platform", "linux")
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    assert i18n.system_language() == i18n.EN
    monkeypatch.setenv("LANG", "ja_JP.UTF-8")
    assert i18n.system_language() == i18n.JA
    monkeypatch.setenv("LC_MESSAGES", "C")
    assert i18n.system_language() == i18n.EN
    monkeypatch.setenv("LC_ALL", "ja_JP.UTF-8")
    assert i18n.system_language() == i18n.JA


# ---------------------------------------------------------------- 文の型（message）と、文にする関数（render）

DELETE = Msg(ja="様式「{name}」を削除しますか？", en='Delete the form "{name}"?')
PAGES = Msg(ja="{count}ページ", en=("{count} page", "{count} pages"))
FAILED = Msg(ja="✗ {name}：{reason}", en="✗ {name}: {reason}")


def test_render_uses_language_values_and_plural():
    """render は、今の言語の文に値を差し込む。単数と複数の組は count で選ぶ（1なら単数）。値を持たない文はそのまま。
    Msg に値を差し込んで呼ぶと、値を持った Msg を返し、元の定義は変わらない"""
    open_files = Msg(ja="ファイルを開く", en="Open files")
    assert i18n.render(open_files) == "ファイルを開く"
    assert i18n.render(DELETE(name="源泉")) == "様式「源泉」を削除しますか？"
    assert i18n.render(PAGES(count=1)) == "1ページ"
    i18n.set_language(i18n.EN)
    assert i18n.render(open_files) == "Open files"
    assert i18n.render(DELETE(name="源泉")) == 'Delete the form "源泉"?'
    assert [i18n.render(PAGES(count=n)) for n in (0, 1, 2)] == [
        "0 pages",
        "1 page",
        "2 pages",
    ]
    assert DELETE.values == () and DELETE(name="a").values == (("name", "a"),)


def test_render_nests_messages_and_joins():
    """値に入れた Msg と Join も、同じ言語で文にしてから差し込む。Join は、区切り（Msg か文字列）で部分をつなぎ、
    None の部分は除く。数とパスは文字にする。書式の指定（{count:,}）は、数のまま使う"""
    reason = Msg(ja="パスが長すぎます", en="the path is too long")
    names = Join(texts.Punctuation.LIST, ("a", None, "b"))
    lines = Join("\n", (FAILED(name=names, reason=reason), PAGES(count=2)))
    assert i18n.render(lines) == "✗ a、b：パスが長すぎます\n2ページ"
    assert i18n.render(Msg(ja="{n:,}件", en="{n:,} files")(n=1234)) == "1,234件"
    assert i18n.render(Path("a") / "b.pdf") == str(Path("a") / "b.pdf")
    i18n.set_language(i18n.EN)
    assert i18n.render(lines) == "✗ a, b: the path is too long\n2 pages"


def test_render_fails_when_value_is_missing():
    """差し込む値が足りないときは、文にする時点で、文と足りない値の名前を示す例外を出す"""
    with pytest.raises(i18n.MissingValue, match="name"):
        i18n.render(DELETE)
    with pytest.raises(i18n.MissingValue, match="reason"):
        i18n.render(FAILED(name="a"))


def test_message_and_join_refuse_to_become_text_without_render():
    """文にし忘れた Msg と Join を、文字列として使おうとすると（str()・f 文字列・% の書式）、例外を出す"""
    for text in (DELETE(name="a"), Join(texts.Punctuation.LIST, ("a", "b"))):
        with pytest.raises(TypeError, match="render"):
            str(text)
        with pytest.raises(TypeError, match="render"):
            _ = f"{text}"
        with pytest.raises(TypeError, match="render"):
            _ = "%s" % (text,)  # noqa: UP031  % の書式でも文にしない


def test_arrangement_helpers_build_language_dependent_joins():
    """語の並べ方の組み立て（texts.names・quoted・bullets・sentences・row）は、言語によらない Join を作り、文にする
    ときに言語ごとの区切りと括弧になる（区切りと括弧の文は texts.Punctuation）"""
    parts = [
        texts.names(["a", "b"]),
        texts.quoted(["扶養", "令和9年分"]),
        texts.quoted(["扶養"], title=True),
        texts.bullets(["一", "二"]),
        texts.sentences("一。", None, "二。"),
        texts.row("1ページ", "扶養"),
    ]
    assert [i18n.render(p) for p in parts] == [
        "a、b",
        "「扶養」「令和9年分」",
        "『扶養』",
        "・一\n・二",
        "一。二。",
        "1ページ\u3000扶養",
    ]
    i18n.set_language(i18n.EN)
    assert [i18n.render(p) for p in parts] == [
        "a, b",
        '"扶養", "令和9年分"',
        '"扶養"',
        "- 一\n- 二",
        "一。 二。",
        "1ページ  扶養",
    ]


# 文を持つ例外（message.TextError のサブクラス）ごとの例。クラスを足したら、ここにも足す
TEXT_ERRORS = {
    "InputError": lambda: imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf")),
    "FormError": lambda: formstore.FormError(
        texts.Forms.TEMPLATE_IMAGE_UNREADABLE(name="住宅", path="a.png")
    ),
    "SpecError": lambda: formstore.SpecError(texts.Forms.SPEC_NO_NAME, "住宅", True),
    "PngError": lambda: formstore.PngError(texts.Forms.PNG_NOT_PNG),
    "ModelError": lambda: ocr.ModelError(texts.Common.OCR_MODEL_MISSING(path="m.onnx")),
    "ExportError": lambda: export.ExportError(texts.Export.OUTPUT_EXISTS(name="a.pdf")),
    "TemplateError": lambda: formcheck.TemplateError(texts.Forms.TEMPLATE_PNG_FAILED),
    "SaveError": lambda: formsave.SaveError(
        texts.Forms.IMAGE_NAME_FAILED(name="a-r2.png")
    ),
    "AnalysisError": lambda: backend.AnalysisError(texts.Common.ANALYSIS_CRASHED),
}


def text_error_classes(src: Path) -> set[str]:
    """src の、TextError のサブクラス（サブクラスのサブクラスも）の名前（構文木で見つける）"""
    classes = [
        n
        for p in src.glob("*.py")
        for n in ast.walk(ast.parse(p.read_text("utf-8")))
        if isinstance(n, ast.ClassDef)
    ]
    found = {"TextError"}
    while True:
        more = {
            c.name
            for c in classes
            if any(
                (b.id if isinstance(b, ast.Name) else getattr(b, "attr", "")) in found
                for b in c.bases
            )
        }
        if more <= found:
            return found - {"TextError"}
        found |= more


def test_text_errors_survive_pickle():
    """文を持つ例外は、解析のプロセスから画面のプロセスへ渡すときと同じく pickle に通しても、同じクラスと文になる。
    str() は、文の型の repr（言語によらない）"""
    assert set(TEXT_ERRORS) == text_error_classes(SRC)
    for name, make in TEXT_ERRORS.items():
        error = make()
        back = pickle.loads(pickle.dumps(error))
        assert type(back) is type(error) and back.args == error.args, name
        assert isinstance(back.text, (Msg, Join)) and back.text == error.text, name
        assert str(back) == repr(error.text)
    assert issubclass(imaging.InputError, TextError)
    # 様式のファイルを読めない例外は、読めた名前と、新しいバージョンの様式かも作り直す
    back = pickle.loads(pickle.dumps(TEXT_ERRORS["SpecError"]()))
    assert (back.name, back.newer) == ("住宅", True)


def test_unexpected_error_reason_is_generic_text():
    """失敗の理由に添える例外の文：文を持たない例外（想定外の例外）は、型の名前だけを入れた汎用の文（日本語と英語）。
    文を持つ例外は、その文"""
    unexpected = texts.error_reason(KeyError("内部の値"))
    expected = imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf"))
    assert i18n.render(unexpected) == "想定していないエラーが起きました（KeyError）。"
    assert (
        i18n.render(texts.error_reason(expected)) == "ファイルが見つかりません: a.pdf"
    )
    i18n.set_language(i18n.EN)
    try:
        assert i18n.render(unexpected) == "An unexpected error occurred (KeyError)."
        assert i18n.render(texts.error_reason(expected)) == "File not found: a.pdf"
    finally:
        i18n.set_language(i18n.JA)


def test_error_with_kind_uses_text_of_text_error():
    """例外の型の名前と文（ファイルの操作の失敗と、起動の準備の失敗の理由）：文を持つ例外は、その文を入れる（記録の
    ための repr にしない）"""
    plain = texts.error_with_kind(OSError("ディスクがいっぱい"))
    with_text = texts.error_with_kind(
        imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf"))
    )
    assert i18n.render(plain) == "OSError: ディスクがいっぱい"
    assert i18n.render(with_text) == "InputError: ファイルが見つかりません: a.pdf"
    i18n.set_language(i18n.EN)
    try:
        assert i18n.render(with_text) == "InputError: File not found: a.pdf"
    finally:
        i18n.set_language(i18n.JA)


def test_file_error_reason_has_kind_only_for_errors_without_text():
    """ファイルの操作の失敗の理由：文を持たない例外は、型の名前と文。文を持つ例外は、型の名前を付けずにその文"""
    denied = PermissionError(13, "Permission denied", "a.json")
    assert i18n.render(texts.file_error_reason(denied)) == (
        "PermissionError: [Errno 13] Permission denied: 'a.json'"
    )
    name_error = formsave.SaveError(texts.Forms.IMAGE_NAME_FAILED(name="u-r2.png"))
    assert i18n.render(texts.file_error_reason(name_error)) == (
        "見本の画像の名前を決められませんでした（u-r2.png など）"
    )


def test_error_value_is_rendered_as_its_text_or_generic_text():
    """例外を文の値に入れたときは、文を持つ例外なら例外の文（今の言語の文）、ほかの例外なら汎用の文にする（例外の
    str() は出さない。文を持つ例外の str() は、記録のための repr）。texts.error_reason と同じ決め方"""
    error = imaging.InputError(texts.Open.INPUT_NOT_FOUND(name="a.pdf"))
    failed = texts.Forms.ANALYSIS_FAILED(error=error)
    unexpected = texts.Forms.ANALYSIS_FAILED(error=KeyError("内部の値"))
    assert (
        i18n.render(failed)
        == "このページを解析できませんでした。ファイルが見つかりません: a.pdf"
    )
    assert i18n.render(unexpected) == (
        "このページを解析できませんでした。想定していないエラーが起きました（KeyError）。"
    )
    assert i18n.render(unexpected) == i18n.render(
        texts.Forms.ANALYSIS_FAILED(error=texts.error_reason(KeyError("内部の値")))
    )
    i18n.set_language(i18n.EN)
    try:
        assert (
            i18n.render(failed)
            == "This page could not be analyzed. File not found: a.pdf"
        )
        assert i18n.render(unexpected) == (
            "This page could not be analyzed. An unexpected error occurred (KeyError)."
        )
    finally:
        i18n.set_language(i18n.JA)
