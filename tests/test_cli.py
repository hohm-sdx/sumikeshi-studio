# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""コマンドラインからの出力（cli.py）のテスト

解析は、画面のテストと同じく、解析のプロセスの代わりにスレッドで行う（gui_env）。本物の解析のプロセスでの動きと、
画面の部品（QtWidgets）を読み込まないことは、最後のテストで、別のプロセスで確かめる。
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pdfcheck
import pytest
from conftest import BreakingPool, cached_analyze, shown
from gui import log_rows
from PIL import Image
from scan import page_image
from test_english_screens import japanese_left
from test_review import auto, make_doc, report, result
from test_variants import warped
from userforms import install_bundled

from sumikeshi_studio import (
    align,
    analysis,
    backend,
    cli,
    cliflow,
    datadir,
    export,
    formstore,
    i18n,
    imaging,
    nativecheck,
    pipeline,
    prefs,
    review,
    texts,
    version,
    worklog,
)


@pytest.fixture
def forms(tmp_path):
    """配布用パッケージの3様式を入れた様式のフォルダ"""
    folder = tmp_path / "forms"
    install_bundled(folder)
    return folder


@pytest.fixture
def named(files, tmp_path):
    """記入した扶養控除等申告書と、記入なしの保険料控除申告書を、別々の名前にコピーしたもの（試験画像はどれも scan.pdf
    なので、出力の名前に「_2」が付かないように）"""
    folder = tmp_path / "in"
    folder.mkdir()
    copies = (folder / "fuyou.pdf", folder / "hoken.pdf")
    for src, dst in zip(files, copies):
        shutil.copy(src, dst)
    return copies


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def run(capsys, *args, language="ja") -> tuple[int, list[str], list[str]]:
    """cli.run を呼び、終了の番号と、標準出力・標準エラー出力の行を返す"""
    code = cli.run(["--language", language] + [str(a) for a in args])
    captured = capsys.readouterr()
    return code, captured.out.splitlines(), captured.err.splitlines()


def test_usage_errors(gui_env, out, tmp_path, monkeypatch, capsys):
    """引数の誤りは、理由と「--help」の案内を標準エラー出力に出して番号 2 で終える。--help は使い方を出して 0"""
    usage = "使い方を見るには --help を付けてください。"
    for args, reason in [
        ((), "入力のファイルかフォルダを指定してください。"),
        (("a.pdf",), "出力先のフォルダを --out で指定してください。"),
        (
            ("a.pdf", "--out", tmp_path / "ない"),
            f"出力先のフォルダがありません：{tmp_path / 'ない'}",
        ),
        (("a.pdf", "--out", out, "--bogus"), "知らない引数です：--bogus"),
        (("a.pdf", "--forms"), "--forms の後に値を指定してください。"),
        (("a.pdf", "--out="), "--out の後に値を指定してください。"),
        (("a.pdf", "--depth"), "--depth の後に値を指定してください。"),
        (("a.pdf", "--depth", "-1"), "--depth には 0 以上の数を指定してください。"),
        (("a.pdf", "--depth=x"), "--depth には 0 以上の数を指定してください。"),
        (("a.pdf", "--depth=１"), "--depth には 0 以上の数を指定してください。"),
        (
            ("a.pdf", "--depth", "1", "--recursive"),
            "--depth と --recursive は、一緒には使えません。",
        ),
    ]:
        assert run(capsys, *args) == (2, [], [reason, usage]), args
    code, lines, err = run(capsys, "--help")
    assert code == 0 and err == []
    assert lines[0].startswith(
        "使い方：sumikeshi-cli.bat <入力のファイル・フォルダ> … --out <出力のフォルダ>"
    )
    assert lines[-1].startswith("終了の番号：0 すべてのファイルを出力した")
    # 言語の指定は、引数の誤りの文にも効く。知らない言語は、ほかの誤りより先に知らせない（画面と同じ言語で出す）
    assert run(capsys, language="en") == (
        2,
        [],
        ["Specify input files or folders.", "For usage, add --help."],
    )
    monkeypatch.setenv(i18n.LANGUAGE_ENV, i18n.JA)
    assert cli.run(["a.pdf", "--out", str(out), "--language", "fr"]) == 2
    assert (
        capsys.readouterr().err.splitlines()[0]
        == "--language には ja か en を指定してください。"
    )


def test_no_arguments_show_usage(gui_env, monkeypatch, capsys):
    """引数なしで動かすと、--help と同じ使い方を標準エラー出力に出して、番号 2 で終える（入力の渡し忘れ）。
    使い方の1行目は、配布用パッケージで動かす .bat の名前で始まる（開発の環境で python -m で動かしたときも同じ文）。
    パッケージのアプリでは、実行の別名の名前（sumikeshi-cli）で始まる"""
    monkeypatch.setenv(i18n.LANGUAGE_ENV, i18n.JA)
    assert cli.run([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert (
        captured.err.splitlines()
        == shown(texts.Cli.HELP(program=cliflow.PROGRAM)).splitlines()
    )
    monkeypatch.setenv(i18n.LANGUAGE_ENV, i18n.EN)
    assert cli.run([]) == 2
    err = capsys.readouterr().err.splitlines()
    assert err[0].startswith(
        "Usage: sumikeshi-cli.bat <input files or folders> ... --out <output folder>"
    )
    assert err[-1].startswith("Exit codes: 0 ")
    # --help は、同じ文を標準出力に出して 0
    assert cli.run(["--help"]) == 0
    captured = capsys.readouterr()
    assert (captured.out.splitlines(), captured.err) == (err, "")
    # パッケージのアプリでは、実行の別名の名前を出す
    monkeypatch.setattr(datadir, "install_kind", lambda: datadir.PACKAGED)
    assert cli.run(["--help"]) == 0
    assert capsys.readouterr().out.startswith(
        "Usage: sumikeshi-cli <input files or folders> ... --out <output folder>"
    )


def test_exports_named_and_writes_work_log(
    gui_env, named, forms, out, tmp_path, capsys
):
    """開いたファイルを1つずつ解析して出力し、作業ログに書く。出力は画像だけの PDF で、範囲が黒い"""
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert (code, err) == (0, [])
    names = [f.stem + "_redacted.pdf" for f in named]
    assert sorted(p.name for p in out.iterdir()) == sorted(names)
    for f, name in zip(named, names):
        page = imaging.open_pages(f)[0]
        job = export.PageJob.of(page, cached_analyze(page))
        assert pdfcheck.problems(out / name, [job]) == []
    assert lines[0].startswith("墨消しスタジオ ") and lines[0].endswith(
        "：2件のファイル（全2ページ）を処理します。"
    )
    assert lines[1] == f"様式のフォルダ：{forms}（使う様式 3件）"
    assert lines[2] == "準備しています…"
    assert lines[3] == f"[1／2] {named[0].name}（1ページ）"
    assert lines[4:9] == [
        "　　1ページ目を解析しました（1／1）",
        "　　1ページ目を墨消ししています",
        "　　1ページ目を墨消ししました",
        "　　出力しました",
        f"　　✓ {names[0]}　墨消しした範囲：10か所",
    ]
    assert (
        lines[-2]
        == "出力したファイル：2件、出力しなかったファイル：0件、確かめるべきページのあるファイル：0件"
    )
    assert lines[-1].startswith("作業ログ：") and lines[-1].endswith("worklog.csv")
    rows = log_rows(tmp_path)
    assert [Path(r["Input file"]).name for r in rows] == [f.name for f in named]
    assert rows[0]["Pages not viewed"] == "1" and rows[0]["Redacted areas"] == "10"


def test_relative_paths_are_made_absolute(
    gui_env, named, forms, out, tmp_path, monkeypatch, capsys
):
    """相対パスで渡しても、絶対パスにしてから使い、作業ログの入力と出力のファイルと、標準出力に絶対パスで書く"""
    monkeypatch.chdir(named[0].parent)
    code, lines, err = run(capsys, ".", "--out", "../out", "--forms", "../forms")
    assert (code, err) == (0, [])
    assert lines[1] == f"様式のフォルダ：{forms.resolve()}（使う様式 3件）"
    rows = log_rows(tmp_path)
    assert sorted(r["Input file"] for r in rows) == sorted(
        str(f.resolve()) for f in named
    )
    assert sorted(r["Output file"] for r in rows) == sorted(
        str(out.resolve() / f"{f.stem}_redacted.pdf") for f in named
    )


def test_previous_outputs_in_folder_are_skipped_and_listed(
    gui_env, scan, forms, out, tmp_path, capsys
):
    """フォルダの中の墨消し済みのPDF は開かず、始めの行の次に、件数と相対パスをすべて出す。開けるファイルが
    なければ番号 1"""
    folder = tmp_path / "in"
    folder.mkdir()
    for name in ("a_redacted.pdf", "a_redacted_2.pdf"):
        shutil.copy(scan("2026bun_04"), folder / name)
    code, lines, err = run(capsys, folder, "--out", out, "--forms", forms)
    assert (code, err) == (1, [])
    assert lines[0].endswith("：0件のファイル（全0ページ）を処理します。")
    assert lines[1:4] == [
        "墨消し済みのPDFを2件除きました。",
        "　　a_redacted.pdf",
        "　　a_redacted_2.pdf",
    ]
    assert lines[4] == f"様式のフォルダ：{forms}（使う様式 3件）"
    assert lines[5] == "開ける PDF・画像のファイルがありませんでした。"
    assert list(out.iterdir()) == []


def test_two_folders_and_long_paths(
    gui_env, named, forms, out, tmp_path, monkeypatch, capsys
):
    """2つ以上のフォルダを渡すと、出力先の下に、渡したフォルダの名前のフォルダを作って出力する。長いパスを使えない
    PC で出力先のパスが長すぎるファイルは、出力せずに理由を出し、番号 1 で終える"""
    second = tmp_path / "second" / "in"
    second.mkdir(parents=True)
    shutil.copy(named[1], second / "x.pdf")
    first = named[0].parent
    (first / named[1].name).unlink()
    code, lines, err = run(capsys, first, second, "--out", out, "--forms", forms)
    assert (code, err) == (0, [])
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*.pdf")) == [
        f"in/{named[0].stem}_redacted.pdf",
        "in_2/x_redacted.pdf",
    ]
    monkeypatch.setattr(cli.exportplan, "long_paths", lambda: False)
    deep = tmp_path / ("o" * (259 - len(str(tmp_path)) - 1))
    deep.mkdir()
    code, lines, _ = run(capsys, named[0], "--out", deep, "--forms", forms)
    assert code == 1 and list(deep.iterdir()) == []
    target = deep / f"{named[0].stem}_redacted.pdf"
    assert (
        f"　　✗ {named[0].name}：出力しませんでした。出力先のパスが長すぎます（{target}）。"
        "出力先のフォルダを浅い場所（ドライブのすぐ下など）にすると出力できます。"
    ) in lines


def test_depth_and_recursive_open_subfolders(
    gui_env, named, forms, out, tmp_path, capsys
):
    """--depth はその深さまで、--recursive はすべての深さまでサブフォルダの中も開き、出力先に相対パスのフォルダを作る。
    どちらもなければ直下だけ。ファイルごとの見出しは、開いたフォルダからの相対パス"""
    root = tmp_path / "root"
    (root / "A" / "B").mkdir(parents=True)
    shutil.copy(named[0], root / "1.pdf")
    shutil.copy(named[1], root / "A" / "B" / "2.pdf")

    def outputs():
        found = sorted(p.relative_to(out).as_posix() for p in out.rglob("*.pdf"))
        for p in out.rglob("*.pdf"):
            p.unlink()
        return found

    code, lines, _ = run(capsys, root, "--out", out, "--forms", forms)
    assert code == 0 and outputs() == ["1_redacted.pdf"]
    assert lines[0].endswith("：1件のファイル（全1ページ）を処理します。")
    code, _, _ = run(capsys, root, "--out", out, "--forms", forms, "--depth", "1")
    assert code == 0 and outputs() == ["1_redacted.pdf"]
    code, lines, _ = run(capsys, root, "--out", out, "--forms", forms, "--depth=2")
    assert code == 0 and outputs() == ["1_redacted.pdf", "A/B/2_redacted.pdf"]
    nested = Path("A", "B", "2.pdf")
    assert f"[2／2] {nested}（1ページ）" in lines
    # 出力したファイルは、出力先のフォルダからの相対パス
    done = f"　　✓ {Path('A', 'B', '2_redacted.pdf')}　"
    assert any(line.startswith(done) for line in lines)
    code, lines, _ = run(capsys, root, "--out", out, "--forms", forms, "--recursive")
    assert code == 0 and outputs() == ["1_redacted.pdf", "A/B/2_redacted.pdf"]
    assert lines[0].endswith("：2件のファイル（全2ページ）を処理します。")


def test_pages_to_check_are_listed(gui_env, scan, forms, out, tmp_path, capsys):
    """確かめるべきページ（ここでは様式不明のページ）のあるファイルも出力し、種類ごとにページを出す。終了の番号は 0"""
    unknown = scan("2026bun_08")  # どの様式の見本にも類似しない用紙
    code, lines, _ = run(capsys, unknown, "--out", out, "--forms", forms)
    assert code == 0 and (out / f"{unknown.stem}_redacted.pdf").exists()
    assert lines[lines.index("　　確かめるべきページ：") + 1 :][:3] == [
        "　　　　⚠ 要確認：1",
        "　　　　様式不明：1",
        "　　　　墨消しなし：1",
    ]
    assert lines[-2].endswith("確かめるべきページのあるファイル：1件")
    [row] = log_rows(tmp_path)
    assert (row["Pages to review"], row["Pages without redaction areas"]) == ("1", "1")


def test_match_columns_and_variant_page(
    gui_env, named, forms, out, tmp_path, monkeypatch, capsys
):
    """見本との位置合わせで判別したページは、作業ログの「Alignment points」に1段目の点の数を書く。バリエーションと
    決めたページは、範囲を置いて墨消しし、確かめるべきページの「⚠ 要確認」に挙げ（終了の番号は 0）、「Line match」に
    罫線の一致度を書く。見本と位置合わせできて、罫線の対応で置き直したページは、両方の列に書き、「⚠ 要確認」に挙げる"""
    code, _, _ = run(capsys, named[0], "--out", out, "--forms", forms)
    assert code == 0
    [row] = log_rows(tmp_path)
    head, points = row["Alignment points"].split(": ")
    assert head == "1" and int(points) >= align.MIN_INLIERS and row["Line match"] == ""
    img, _ = warped("2026bun_04", "nta-hoken-r8")
    replaced = tmp_path / "in" / "replaced.png"
    Image.fromarray(img).save(replaced, dpi=(200, 200))
    # 字の形が見本と同じで、行の高さと列の幅だけが違う用紙：位置合わせが成り立ち、罫線の対応で置き直す
    code, lines, _ = run(capsys, replaced, "--out", out, "--forms", forms)
    assert code == 0 and (out / "replaced_redacted.pdf").exists()
    assert lines[lines.index("　　確かめるべきページ：") + 1] == "　　　　⚠ 要確認：1"
    row = log_rows(tmp_path)[-1]
    head, points = row["Alignment points"].split(": ")
    assert head == "1" and int(points) >= align.MIN_INLIERS
    assert re.fullmatch(r"1: 0\.\d\d/0\.\d\d", row["Line match"])
    path = tmp_path / "in" / "variant.png"
    Image.fromarray(img).save(path, dpi=(200, 200))
    # 字の形が違って位置合わせが成り立たない用紙（様式のバリエーション）に見立てる
    monkeypatch.setattr(align, "upright_group", lambda *a, **k: None)
    code, lines, _ = run(capsys, path, "--out", out, "--forms", forms)
    assert code == 0 and (out / "variant_redacted.pdf").exists()
    assert lines[lines.index("　　確かめるべきページ：") + 1] == "　　　　⚠ 要確認：1"
    row = log_rows(tmp_path)[-1]
    assert row["Alignment points"] == "" and re.fullmatch(
        r"1: 0\.\d\d/0\.\d\d", row["Line match"]
    )
    assert row["Line match below limit"] == ""
    # 表の作りが扶養控除等申告書に似た別の帳票（公的年金等の受給者の扶養親族等申告書）：様式不明のままになり、
    # 下限に届かなかった一致度と下限を「Line match below limit」に書く
    other = tmp_path / "in" / "nenkin.png"
    Image.fromarray(page_image("2027bun_09")).save(other, dpi=(200, 200))
    code, lines, _ = run(capsys, other, "--out", out, "--forms", forms)
    row = log_rows(tmp_path)[-1]
    assert row["Line match"] == "" and re.fullmatch(
        r"1: 0\.\d\d/0\.\d\d < 0\.65 \(nta-fuyou-r9 r0\)",
        row["Line match below limit"],
    )


def test_named_not_opened_or_already_exported(
    gui_env, named, forms, out, tmp_path, capsys
):
    """開けないファイルと、出力先に同じ名前があるファイルは出力せず（番号 1）、ほかのファイルは出力する。
    --overwrite を付けると上書きする"""
    broken = tmp_path / "壊れた.pdf"
    broken.write_bytes(b"x")
    existing = out / f"{named[1].stem}_redacted.pdf"
    existing.write_bytes(b"old")
    code, lines, _ = run(
        capsys, named[0], named[1], broken, "--out", out, "--forms", forms
    )
    assert code == 1 and existing.read_bytes() == b"old"
    assert (out / f"{named[0].stem}_redacted.pdf").exists()
    assert "次のファイルは開けませんでした。ほかのファイルは開きます。" in lines
    assert (
        f"　　✗ {named[1].name}：出力しませんでした。出力先に同じ名前のファイルがあります（{existing}）。"
        "上書きするときは --overwrite を付けてください。"
    ) in lines
    assert (
        lines[-2]
        == "出力したファイル：1件、出力しなかったファイル：2件、確かめるべきページのあるファイル：0件"
    )
    code, _, _ = run(capsys, named[1], "--out", out, "--forms", forms, "--overwrite")
    assert code == 0 and existing.read_bytes().startswith(b"%PDF")


def test_forms_problems_stop_before_any_file(gui_env, files, out, tmp_path, capsys):
    """様式のフォルダを読めない、使う様式に読めないものがある、使う様式がないときは、どのファイルも処理せずに番号 2"""
    code, lines, err = run(capsys, files[0], "--out", out, "--forms", tmp_path / "ない")
    assert (code, lines) == (2, []) and err[
        0
    ] == "様式のフォルダを読めないため、ファイルを開けません。"
    broken = tmp_path / "broken"
    install_bundled(broken)
    (broken / "u-broken.json").write_text("{", encoding="utf-8")
    code, lines, err = run(capsys, files[0], "--out", out, "--forms", broken)
    assert (code, lines) == (2, []) and err[
        0
    ] == "次の様式を読めないため、ファイルを開けません。"
    empty = tmp_path / "empty"
    empty.mkdir()
    code, lines, err = run(capsys, files[0], "--out", out, "--forms", empty)
    assert (code, lines) == (2, [])
    assert err == [
        f"使う様式が1つもないため、どのファイルも処理しません（様式のフォルダ：{empty}）。"
    ]
    assert list(out.iterdir()) == []


def test_failed_page_is_exported_without_redaction(
    gui_env, two_pages, forms, out, tmp_path, monkeypatch, capsys
):
    """解析が失敗したページは、墨消しせずに出力し、確かめるべきページとして理由と一緒に出す（番号 0）。想定外の
    例外の理由は、型の名前だけを入れた汎用の文にし、元の例外の経過は、エラーの出力に1回だけ出す"""

    def analyze(page, *args, **kwargs):
        if page.index == 1:
            raise RuntimeError("試験用の失敗")
        return cached_analyze(page, *args, **kwargs)

    monkeypatch.setattr(pipeline, "analyze", analyze)
    code, lines, err = run(capsys, two_pages, "--out", out, "--forms", forms)
    assert code == 0
    i = lines.index("　　確かめるべきページ：")
    assert lines[i + 1 :][-4:-2] == [
        "　　　　✕ 処理できません（墨消しせずに出力しました）：2",
        "　　　　　　2ページ目：想定していないエラーが起きました（RuntimeError）。",
    ]
    assert err.count("RuntimeError: 試験用の失敗") == 1
    assert sum(line.startswith("Traceback") for line in err) == 1
    output = out / f"{two_pages.stem}_redacted.pdf"
    assert pdfcheck.text_left_in(output) == []
    with imaging.PDF_LOCK, imaging.open_pdf(output) as pdf:
        assert len(pdf) == 2
    [row] = log_rows(tmp_path)
    assert row["Pages not analyzed"] == "2" and row["Pages"] == "2"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            imaging.InputError(
                texts.Open.PDF_PAGE_UNREADABLE(page=2, name="二ページ.pdf")
            ),
            "PDF の2ページ目を読めません: 二ページ.pdf",
        ),
        (
            formstore.FormError(
                texts.Forms.TEMPLATE_IMAGE_UNREADABLE(name="住宅", path="パス")
            ),
            "様式「住宅」の見本の画像を読めません。（パス）",
        ),
    ],
)
def test_reason_of_page_not_analyzed_is_told_without_class_name(
    error, reason, gui_env, two_pages, forms, out, monkeypatch, capsys
):
    """解析で、入力のファイルを読めない（imaging.InputError）ページと、様式の見本の画像を読めない（formstore.FormError）
    ページの理由は、例外の型の名前を付けずに、その文だけを出す"""

    def analyze(page, *args, **kwargs):
        if page.index == 1:
            raise error
        return cached_analyze(page, *args, **kwargs)

    monkeypatch.setattr(pipeline, "analyze", analyze)
    code, lines, _ = run(capsys, two_pages, "--out", out, "--forms", forms)
    assert code == 0
    assert f"　　　　　　2ページ目：{reason}" in lines
    assert not any(type(error).__name__ in line for line in lines)


def test_file_with_page_ending_analysis_process_is_not_exported(
    gui_env, two_pages, forms, out, monkeypatch, capsys
):
    """解析中に解析のプロセスが異常終了したページのあるファイルは、出力を試さずに、出力しなかったファイルにする（墨消しせずに
    入れるためにページを描くと、また終了するため。番号 1）。処理できなかったページは「解析しました」と出さない"""
    from concurrent.futures.process import BrokenProcessPool

    def analyze(page, *args, **kwargs):
        if page.index == 1:
            raise BrokenProcessPool("解析のプロセスが終わった")
        return cached_analyze(page, *args, **kwargs)

    drawn = []
    monkeypatch.setattr(pipeline, "analyze", analyze)
    monkeypatch.setattr(export, "mask_page", drawn.append)
    code, lines, _ = run(capsys, two_pages, "--out", out, "--forms", forms)
    assert code == 1 and drawn == [] and list(out.iterdir()) == []
    assert "　　1ページ目を解析しました（1／2）" in lines
    assert "　　2ページ目は処理できません（2／2）" in lines
    assert not any("2ページ目を解析しました" in line for line in lines)
    assert (
        f"　　✗ {two_pages.name}：出力しませんでした。2ページ目の解析中に、解析のプロセスが異常終了しました。"
        in lines
    )


def test_file_with_page_ending_analysis_process_in_english(
    gui_env, two_pages, forms, out, monkeypatch, capsys
):
    """解析中に解析のプロセスが異常終了したページのあるファイルの英語の文は、ページの範囲を見出しの形で示す（ほかの、ページの
    範囲を示す文と同じく、ページの数で単数と複数を分けない）"""
    from concurrent.futures.process import BrokenProcessPool

    def analyze(page, *args, **kwargs):
        raise BrokenProcessPool("解析のプロセスが終わった")

    monkeypatch.setattr(pipeline, "analyze", analyze)
    code, lines, _ = run(
        capsys, two_pages, "--out", out, "--forms", forms, language="en"
    )
    assert code == 1
    assert (
        f"    ✗ {two_pages.name}: Not exported. Pages on which the analysis process ended unexpectedly: 1–2."
        in lines
    )


def test_export_continues_in_restarted_process_when_analysis_process_ends(
    gui_env, named, forms, out, monkeypatch, capsys
):
    """出力の墨消しで解析のプロセスが終わったファイルは出力せず（番号 1）、解析のプロセスを起動し直して、次のファイルを
    起動し直した解析のプロセスで墨消しして出力する（コマンドラインのプロセスでは墨消ししない）"""
    from concurrent.futures.process import BrokenProcessPool

    real = export.mask_page
    threads = []

    def mask_page(job):
        if job.source.path == named[0]:
            raise BrokenProcessPool("解析のプロセスが終わった")
        threads.append(threading.current_thread().name)
        return real(job)

    monkeypatch.setattr(export, "mask_page", mask_page)
    code, lines, _ = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 1
    assert [p.name for p in out.iterdir()] == ["hoken_redacted.pdf"]
    assert (
        f"　　✗ {named[0].name}：出力できませんでした。{shown(texts.Common.ANALYSIS_CRASHED)}"
        in lines
    )
    assert threads and all(name.startswith("ThreadPoolExecutor") for name in threads)


def test_export_stops_when_analysis_process_cannot_be_restarted(
    gui_env, named, forms, out, monkeypatch, capsys
):
    """出力の墨消しで解析のプロセスが終わり、解析のプロセスを起動し直せないときは、残りのファイルを出力せず、その理由
    （解析のプロセスを起動できなかったこと）を示す（番号 1）"""
    from concurrent.futures.process import BrokenProcessPool

    made = []

    def pool(n):
        made.append(n)
        if len(made) > 1:
            raise RuntimeError("起動できない")
        return BreakingPool(n)

    def mask_page(job):
        raise BrokenProcessPool("解析のプロセスが終わった")

    monkeypatch.setattr(backend, "new_executor", pool)
    monkeypatch.setattr(backend, "RESTART_WAIT", 0.3)
    monkeypatch.setattr(export, "mask_page", mask_page)
    code, lines, _ = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 1 and list(out.iterdir()) == []
    assert len(made) >= 2  # 起動し直そうとして、できなかった
    assert (
        f"　　✗ {named[0].name}：出力できませんでした。{shown(texts.Common.ANALYSIS_CRASHED)}"
        in lines
    )
    assert (
        f"　　✗ {named[1].name}：出力できませんでした。{shown(texts.Common.ANALYSIS_NOT_STARTED)}"
        in lines
    )


def test_preparation_failure_stops_before_any_file(
    gui_env, named, forms, out, monkeypatch, capsys
):
    """起動の準備（解析のプロセスの立ち上げ）に失敗したら、どのファイルも処理せず、理由を標準エラー出力の最後の行に
    出す（番号 2。その前に、例外の記録も標準エラー出力に出る）。結果のまとめは出さない"""

    def fail():
        raise RuntimeError("試験の失敗")

    monkeypatch.setattr(analysis, "prepare", fail)
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 2 and list(out.iterdir()) == []
    assert err[-1] == "起動の準備ができませんでした。RuntimeError: 試験の失敗"
    assert not any(line.startswith("出力したファイル：") for line in lines)


def test_first_start_waits_longer_until_parts_pass(
    gui_env, named, forms, out, monkeypatch, capsys
):
    """コマンドラインの部品の確認も、この利用者が今のインストール（version.install_stamp）の部品の確認を通る前は5分、
    通った後は1分まで読み込み直す。通ったことは、設定のファイルから読むだけで、確認を通っても書かない（設定のファイルは
    画面のプロセスだけが書く。同じときに書くと、片方が書いた項目が消えるため）"""
    stamp = "0.4.2 (built 2026-12-01); version.txt created 1"
    monkeypatch.setattr(version, "install_stamp", lambda: stamp)
    limits = []

    def check(say, *, limit, passed, **_):
        limits.append(limit)
        passed()

    monkeypatch.setattr(nativecheck, "check_at_start", check)

    def settings() -> bytes | None:
        return prefs.path().read_bytes() if prefs.path().exists() else None

    def run_twice() -> None:
        before = settings()
        for _ in range(2):
            code, _lines, _err = run(
                capsys, *named, "--out", out, "--forms", forms, "--overwrite"
            )
            assert code == 0
        assert settings() == before

    run_twice()
    assert limits == [nativecheck.FIRST_START_LIMIT] * 2
    assert prefs.parts_checked() is None
    # 画面のプロセスが、確認を通ったインストールを覚えた後
    prefs.set_parts_checked(stamp)
    limits.clear()
    run_twice()
    assert limits == [nativecheck.STARTUP_LIMIT] * 2


def test_parts_blocked_at_start_stop_before_any_file(
    gui_env, named, forms, out, monkeypatch, capsys, tmp_path
):
    """起動のときの部品の確認（nativecheck.check_at_start）で、止められた部品を読み込み直すあいだは、その文を標準
    エラー出力に1行ずつ出す。上限まで止められたら、どのファイルも処理せず、理由を標準エラー出力の最後の行に出す（番号 2）"""
    site = tmp_path / "site-packages"
    now = [0.0]

    def load(path):
        if path.name != "cv2.pyd":
            return 0
        now[0] += 5
        return nativecheck.POLICY_BLOCKED

    def wait(seconds):
        now[0] += seconds

    real = nativecheck.check_at_start
    monkeypatch.setattr(
        nativecheck,
        "check_at_start",
        lambda say, **_: real(say, load, wait=wait, clock=lambda: now[0], site=site),
    )
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 2 and list(out.iterdir()) == []
    # 止められた読み込み1回に5秒かかるので、読み込み直しは15秒ごと（確認を始めてから5・20・35・50秒。次は65秒で、
    # 1分を過ぎる）
    # 読み込み直しを始めるときに、起動の画面の枠と同じ見出しと、待つ時間の上限を1行で出す（最初の起動なので5分。
    # 置き換えた確認は上限を受け取らず、既定の1分で止める）
    assert [line for line in err if "確かめています" in line] == [
        "Windows がアプリの部品を確かめています…終わるまで、そのままお待ちください（最長5分）。"
    ]
    # 上限まで止められたら、起動の画面と同じ文を出す（止められた部品の名前と、スクリーンショットの文は出さない）
    assert err[-1] == (
        "起動の準備ができませんでした。Windows のスマート アプリ コントロール（または会社のアプリケーション制御）に"
        "より、部品の読み込みが止められました。少し待ってから、墨消しスタジオを起動し直してください。"
    )
    assert not any("cv2" in line for line in err)
    assert not any("確かめています" in line for line in lines)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            ImportError(
                "DLL load failed while importing cv2: "
                "アプリケーション制御ポリシーによってこのファイルがブロックされました。"
            ),
            (
                "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）により、部品の読み込みが"
                "止められました。数分たってから墨消しスタジオを起動し直すと、読み込めるようになる場合があります。"
            ),
        ),
        (OSError("試験の読み込みの失敗"), "OSError: 試験の読み込みの失敗"),
    ],
)
def test_loading_failure_after_part_check_stops_before_any_file(
    gui_env, named, forms, out, monkeypatch, capsys, error, reason
):
    """部品の確認が通った後に、ファイルを開く処理が重いライブラリ（numpy・OpenCV・Pillow・PDFium）を読み込めないときは、
    画面の起動の準備の失敗と同じく、理由を標準エラー出力の最後の行に出し、どのファイルも処理せずに番号 2 で終える
    （Python の経過を出して番号 1 で終えると、一部を出力しなかったと読まれるため）。アプリケーション制御に止められた
    ときは、止められたときの文にする（この利用者がまだ部品の確認を通っていない起動なので、上限5分のときの文）"""
    monkeypatch.setattr(nativecheck, "check_at_start", lambda say, **_: None)

    def open_inputs(*_a, **_k):
        raise error

    monkeypatch.setattr(review, "open_inputs", open_inputs)
    code, _lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 2 and list(out.iterdir()) == []
    assert err[-1] == f"起動の準備ができませんでした。{reason}"


def test_output_that_would_overwrite_input_stops_before_any_file(
    gui_env, named, forms, out, capsys
):
    """出力先が、開いたファイルのどれかと同じファイルになるときは、どのファイルも処理せず、理由を標準エラー出力に出す
    （番号 2）"""
    redacted = out / f"{named[1].stem}_redacted.pdf"
    shutil.copy(named[0], redacted)
    code, lines, err = run(capsys, named[1], redacted, "--out", out, "--forms", forms)
    assert code == 2 and lines == []
    assert err == ["元のファイルには上書きできません。別のフォルダを選んでください。"]
    assert [p.name for p in out.iterdir()] == [redacted.name]


def test_work_log_failure_is_told_after_result(gui_env, named, forms, out, capsys):
    """作業ログに書けなくても出力し（番号 0）、そのファイルの結果の行の後に、書けなかった理由を示す"""
    log = worklog.log_dir() / worklog.LOG_NAME
    log.mkdir(parents=True)  # 作業ログのファイルの場所にフォルダがあり、書けない
    code, lines, _ = run(capsys, named[0], "--out", out, "--forms", forms)
    assert code == 0
    assert (out / f"{named[0].stem}_redacted.pdf").read_bytes().startswith(b"%PDF")
    result = lines.index(f"　　✓ {named[0].stem}_redacted.pdf　墨消しした範囲：10か所")
    assert re.fullmatch(
        "　　作業ログに書けませんでした（[A-Za-z]+Error: .+）。"
        "worklog.csv を開いているソフトがあれば閉じてください。",
        lines[result + 1],
    )


@pytest.mark.parametrize("overwrite", [False, True])
def test_file_made_during_export_is_replaced_only_with_overwrite(
    overwrite, gui_env, named, forms, out, monkeypatch, capsys
):
    """出力の途中で出力先にできた同じ名前のファイルは、--overwrite がなければ置き換えず、そのファイルは出力できなかった
    とする（番号 1）。--overwrite があれば置き換える"""
    late = out / f"{named[0].stem}_redacted.pdf"
    real = export.export

    def made_late(pages, path, *args, **kwargs):
        if path == late:
            late.write_bytes(b"other")
        return real(pages, path, *args, **kwargs)

    monkeypatch.setattr(export, "export", made_late)
    args = [*named, "--out", out, "--forms", forms] + (
        ["--overwrite"] if overwrite else []
    )
    code, lines, _ = run(capsys, *args)
    if overwrite:
        assert code == 0 and late.read_bytes().startswith(b"%PDF")
    else:
        assert code == 1 and late.read_bytes() == b"other"
        assert (
            f"　　✗ {named[0].name}：出力できませんでした。出力先に同じ名前のファイルがあります（{late.name}）"
            in lines
        )
    assert (out / f"{named[1].stem}_redacted.pdf").read_bytes().startswith(b"%PDF")


def test_page_that_cannot_be_rendered_stops_the_file(
    gui_env, files, forms, out, monkeypatch, capsys
):
    """ページを画像にできなければ、そのファイルは出力しない（一時的なファイルも残さない。番号 1）。想定外の例外の
    理由は、型の名前だけを入れた汎用の文"""

    def broken(job):
        raise OSError("読めない")

    monkeypatch.setattr(export, "mask_page", broken)
    code, lines, _ = run(capsys, files[0], "--out", out, "--forms", forms)
    assert code == 1 and list(out.iterdir()) == []
    assert (
        f"　　✗ {files[0].name}：出力できませんでした。"
        "想定していないエラーが起きました（OSError）。"
    ) in lines


def test_unreadable_page_in_export_is_told_without_class_name(
    gui_env, files, forms, out, monkeypatch, capsys
):
    """出力でページを描けない理由が、入力のファイルを読めない理由（imaging.InputError）なら、例外のクラスの名前を
    付けずに文だけを出す"""

    def unreadable(job):
        raise imaging.InputError("PDF の1ページ目を読めません: scan.pdf")

    monkeypatch.setattr(export, "mask_page", unreadable)
    code, lines, _ = run(capsys, files[0], "--out", out, "--forms", forms)
    assert code == 1
    assert (
        f"　　✗ {files[0].name}：出力できませんでした。PDF の1ページ目を読めません: scan.pdf"
        in lines
    )


def test_results_keep_no_work_image(
    gui_env, two_pages, forms, out, monkeypatch, capsys
):
    """1つのファイルのページの解析の結果は、作業画像を持たずに、高さ・幅だけを持って出力まで待つ（ページが多くても
    メモリが増え続けないように）。出力は高さ・幅で範囲を換算するので、作業画像がなくても墨消しする"""
    kept = []
    real_export = export.export

    def record_then_export(pages, *args, **kwargs):
        kept.extend(res for _, res in pages)
        return real_export(pages, *args, **kwargs)

    monkeypatch.setattr(export, "export", record_then_export)
    code, _, err = run(capsys, two_pages, "--out", out, "--forms", forms)
    assert (code, err) == (0, [])
    assert len(kept) == 2
    for res, page in zip(kept, imaging.open_pages(two_pages)):
        assert res.work is None
        assert res.work_shape == cached_analyze(page).work.shape
    (pdf,) = out.iterdir()
    jobs = [
        export.PageJob.of(p, r) for p, r in zip(imaging.open_pages(two_pages), kept)
    ]
    assert pdfcheck.problems(pdf, jobs) == []


@pytest.fixture
def late_sigint():
    """コマンドラインが受け取らなかった SIGINT（Ctrl+C）の一覧。テストのあいだ、SIGINT の受け手をこのテストのものに
    する（コマンドラインは、動いているあいだだけ自分の受け手に替え、終わると戻す。戻した後に届いた SIGINT で、
    pytest を止めないため）"""
    late = []
    previous = signal.signal(signal.SIGINT, lambda *_: late.append(1))
    yield late
    signal.signal(signal.SIGINT, previous)


def test_stops_after_current_file_on_ctrl_c(
    gui_env, named, forms, out, monkeypatch, capsys, late_sigint
):
    """Ctrl+C を受け取ると、今のファイルの出力が終わってから止め、残りのファイルは処理しない（番号 3）"""
    real_export = export.export
    pressed = []

    def ctrl_c_then_export(*args, **kwargs):
        if not pressed:
            # 1つ目のファイルの出力の途中で Ctrl+C を押す
            pressed.append(1)
            signal.raise_signal(signal.SIGINT)
        return real_export(*args, **kwargs)

    monkeypatch.setattr(export, "export", ctrl_c_then_export)
    code, lines, _ = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 3
    assert [p.name for p in out.iterdir()] == [f"{named[0].stem}_redacted.pdf"]
    assert "途中で止めました。残りの1件のファイルは処理していません。" in lines
    assert late_sigint == []


def test_stops_during_analysis_without_exporting(
    gui_env, two_pages, forms, out, monkeypatch, capsys, late_sigint
):
    """解析中に Ctrl+C を受け取ると、そのファイルは出力せずに止める（番号 3）"""
    real_analyze = pipeline.analyze
    pressed = []

    def ctrl_c_then_analyze(*args, **kwargs):
        if not pressed:
            pressed.append(1)
            signal.raise_signal(signal.SIGINT)  # 1ページ目の解析の途中で Ctrl+C を押す
        return real_analyze(*args, **kwargs)

    monkeypatch.setattr(pipeline, "analyze", ctrl_c_then_analyze)
    code, lines, _ = run(capsys, two_pages, "--out", out, "--forms", forms)
    assert code == 3 and list(out.iterdir()) == []
    assert "途中で止めました。残りの1件のファイルは処理していません。" in lines
    assert late_sigint == []


STOPPED_BEFORE_START = [
    "途中で止めました。残りの2件のファイルは処理していません。",
    "出力したファイル：0件、出力しなかったファイル：0件、確かめるべきページのあるファイル：0件",
]


def test_stops_while_reading_forms(
    gui_env, named, forms, out, monkeypatch, capsys, late_sigint
):
    """様式を読むあいだに Ctrl+C を受け取ると、部品を確かめず、ファイルを開かずに止める（番号 3。残りは開くファイルの数）"""
    real = backend.load_forms

    def ctrl_c_then_load(*args, **kwargs):
        signal.raise_signal(signal.SIGINT)
        return real(*args, **kwargs)

    monkeypatch.setattr(backend, "load_forms", ctrl_c_then_load)
    checked = []
    monkeypatch.setattr(backend, "check_parts", lambda *a, **k: checked.append(1))
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 3 and list(out.iterdir()) == [] and checked == []
    assert lines[:2] == STOPPED_BEFORE_START and len(lines) == 3
    assert lines[2].startswith("作業ログ：") and err == []
    assert late_sigint == []


def test_stops_while_retrying_parts_without_waiting(
    gui_env, named, forms, out, monkeypatch, capsys, tmp_path, late_sigint
):
    """部品の確認で、読み込み直しの間を待っているときに Ctrl+C を受け取ると、待つのをやめ、ファイルを開かずに止める
    （番号 3）。上限まで止められたときの文は出さない"""
    site = tmp_path / "site-packages"

    def load(path):
        return nativecheck.POLICY_BLOCKED if path.name == "cv2.pyd" else 0

    real = nativecheck.check_at_start
    monkeypatch.setattr(
        nativecheck,
        "check_at_start",
        lambda say, **options: real(say, load, site=site, **options),
    )
    opened = []
    monkeypatch.setattr(review, "open_inputs", lambda *a, **k: opened.append(1))
    # 1回目の読み込み直しは待たずに行い、2回目の前の10秒の待ちの途中で、別のスレッドから Ctrl+C を送る
    real_wait = cli.stoppable_wait
    waited = []

    def ctrl_c_while_waiting(stop):
        wait = real_wait(stop)

        def timed(seconds):
            timer = threading.Timer(0.3, signal.raise_signal, (signal.SIGINT,))
            began = time.monotonic()
            timer.start()
            try:
                wait(seconds)
            finally:
                timer.cancel()
            waited.append((seconds, time.monotonic() - began))

        return timed

    monkeypatch.setattr(cli, "stoppable_wait", ctrl_c_while_waiting)
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    ((seconds, took),) = waited
    assert seconds == nativecheck.RETRY_INTERVAL and took < 5
    assert code == 3 and opened == [] and list(out.iterdir()) == []
    assert err == [
        "Windows がアプリの部品を確かめています…終わるまで、そのままお待ちください（最長5分）。"
    ]
    assert lines[:2] == STOPPED_BEFORE_START
    assert late_sigint == []


def test_stops_while_opening_files(
    gui_env, named, forms, out, monkeypatch, capsys, late_sigint
):
    """ファイルを開くあいだに Ctrl+C を受け取ると、残りのファイルを開かずに止める（番号 3。開くファイルは数えない）"""
    real = imaging.open_pages
    calls = []

    def ctrl_c_then_open(*args, **kwargs):
        calls.append(1)
        signal.raise_signal(signal.SIGINT)
        return real(*args, **kwargs)

    monkeypatch.setattr(imaging, "open_pages", ctrl_c_then_open)
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 3 and calls == [1] and list(out.iterdir()) == []
    assert lines[:2] == STOPPED_BEFORE_START and err == []
    assert late_sigint == []


def test_stops_while_preparing_without_waiting(
    gui_env, named, forms, out, monkeypatch, capsys, late_sigint
):
    """解析のプロセスの準備のあいだに Ctrl+C を受け取ると、準備の終わりを待たずに止めたことを示す（番号 3。残りは処理する
    すべてのファイル）。どのファイルも解析しない"""
    real = analysis.prepare
    analyzed = []
    monkeypatch.setattr(pipeline, "analyze", lambda *a, **k: analyzed.append(1))

    raised = []

    def ctrl_c_while_preparing():
        if not raised:  # 解析のプロセスの数だけ呼ばれるので、Ctrl+C は1回だけ送る
            raised.append(1)
            signal.raise_signal(signal.SIGINT)
        time.sleep(1)
        return real()

    monkeypatch.setattr(analysis, "prepare", ctrl_c_while_preparing)
    code, lines, err = run(capsys, *named, "--out", out, "--forms", forms)
    assert code == 3 and analyzed == [] and list(out.iterdir()) == []
    stopped = lines.index("途中で止めました。残りの2件のファイルは処理していません。")
    assert lines[stopped + 1] == STOPPED_BEFORE_START[1]
    assert not any("ページ目を解析しました" in line for line in lines)
    assert err == [] and late_sigint == []


def test_stoppable_wait_returns_when_stopped():
    """部品の確認の待ち（cli.stoppable_wait）は、Ctrl+C を受け取っていなければ秒数だけ待ち、受け取っていれば待たない"""
    stop = threading.Event()
    wait = cli.stoppable_wait(stop)
    began = time.monotonic()
    wait(0.3)
    assert time.monotonic() - began >= 0.3
    stop.set()
    began = time.monotonic()
    wait(30)
    assert time.monotonic() - began < 1


# ---------------------------------------------------------------- 主スレッドの小さいループ（cli.Loop）


def test_loop_runs_posted_functions_on_main_thread_in_order():
    """ループは、どのスレッドから頼まれた関数も、主スレッドで、頼まれた順に動かし、quit で終わる。頼まれた関数の中で
    頼んだ関数は、その関数が終わってから動かす"""
    loop = cli.Loop()
    ran = []

    def first():
        ran.append(("first", threading.get_ident()))
        loop.owner.post(lambda: ran.append(("inner", threading.get_ident())))
        ran.append(("first end", threading.get_ident()))

    def post_from_thread():
        loop.owner.post(first)
        loop.owner.post(loop.quit)

    t = threading.Thread(target=post_from_thread)
    t.start()
    t.join(30)
    loop.run(lambda: None)
    me = threading.get_ident()
    assert ran == [("first", me), ("first end", me)]  # quit を inner より先に頼んだ
    assert loop.owner.thread == me


def test_loop_checks_regularly_and_keeps_going_after_errors(monkeypatch):
    """ループは、頼まれた関数が続いても、待っていても、STOP_CHECK 秒ごとに check を呼ぶ（Ctrl+C を確かめるため）。
    頼まれた関数と check が例外を出したときは、例外を知らせて（sys.excepthook）続ける"""
    monkeypatch.setattr(cli, "STOP_CHECK", 0.02)
    reported = []
    monkeypatch.setattr(sys, "excepthook", lambda *info: reported.append(info[0]))
    loop = cli.Loop()
    checks = []

    def busy():  # 頼まれた関数が続くとき
        time.sleep(0.03)
        if len(checks) < 3:
            loop.owner.post(busy)

    def broken():
        raise KeyError("試験")

    def check():
        checks.append(time.monotonic())
        if len(checks) == 3:
            loop.owner.post(broken)
        if len(checks) == 4:
            raise ValueError("check の試験")
        if len(checks) == 6:  # 待っているときも呼ぶ
            loop.quit()

    loop.owner.post(busy)
    loop.run(check)
    assert len(checks) == 6 and sorted(e.__name__ for e in reported) == [
        "KeyError",
        "ValueError",
    ]


def test_loop_quit_before_run_returns_at_once():
    """run の前に quit を呼んでいれば、run はすぐに終わる（解析を始める前に終えたとき）"""
    loop = cli.Loop()
    loop.quit()
    loop.run(lambda: pytest.fail("check を呼んだ"))


# ---------------------------------------------------------------- 進め方（cliflow.Flow）を、ループなしで


class FakePort:
    """Flow が頼んだ操作を記録する（Session の部品で行う cli.Runner の代わり）。文は、cli.Runner と同じく文にして出す"""

    def __init__(self):
        self.calls = []

    def say(self, text):
        print(shown(text), flush=True)

    def complain(self, text):
        print(shown(text), file=sys.stderr, flush=True)

    def submit(self, token, jobs):
        self.calls.append(("解析", token, [j.index for j in jobs]))

    def clear(self):
        self.calls.append(("取り消し",))

    def export(self, doc, out, replace):
        self.calls.append(("出力", doc.label, out.name, [p.name for p in replace]))

    def quit(self):
        self.calls.append(("終わり",))


def new_flow(tmp_path, pages=(2, 1), overwrite=False):
    """2つのファイル（a.pdf・b.pdf。ページの数は pages）を処理する Flow と、頼んだ操作を記録する FakePort"""
    (tmp_path / "out").mkdir()
    docs = [
        make_doc(tmp_path / f"{name}.pdf", count, i)
        for i, (name, count) in enumerate(zip("ab", pages))
    ]
    names = {d: tmp_path / "out" / f"{d.path.stem}_redacted.pdf" for d in docs}
    port = FakePort()
    return cliflow.Flow(port, (), docs, names, overwrite, 0), port, docs, names


def test_flow_analyzes_and_exports_files_in_order_without_event_loop(
    tmp_path, monkeypatch, capsys
):
    """進め方（cliflow.Flow）は、Qt のイベントループなしで動かせる。準備ができたら1つ目のファイルの全ページの解析を頼み、
    全ページの結果が届いたら出力を頼み、出力が終わったら結果を手放して次のファイルに進む。ほかの番号の結果は無視する。
    Ctrl+C を受け取ると、解析中のファイルの依頼を取り消して止める（番号 3）"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    flow, port, (a, _), names = new_flow(tmp_path)
    flow.prepared(None)
    ((_, token, indexes),) = port.calls
    assert indexes == [0, 1]
    flow.page_done(object(), 0, result([auto()]), None)  # 前のファイルの番号の結果
    flow.page_done(token, 0, result([auto()]), None)
    assert len(port.calls) == 1  # まだ全ページの結果が届いていない
    flow.page_done(token, 1, result([auto()]), None)
    assert port.calls[-1] == ("出力", "a.pdf", "a_redacted.pdf", [])
    flow.file_done(a, names[a], report(masked=2), None)
    flow.release(a)
    assert all(st.result is None for st in a.pages)
    (_, token_b, indexes_b) = port.calls[-1]
    assert indexes_b == [0] and token_b is not token
    flow.request_stop()
    flow.check_stop()
    assert port.calls[-2:] == [("取り消し",), ("終わり",)]
    assert flow.code == cliflow.EXIT_STOPPED
    assert capsys.readouterr().out.splitlines() == [
        "[1／2] a.pdf（2ページ）",
        "　　1ページ目を解析しました（1／2）",
        "　　2ページ目を解析しました（2／2）",
        "　　✓ a_redacted.pdf　墨消しした範囲：2か所",
        "[2／2] b.pdf（1ページ）",
        "途中で止めました。残りの1件のファイルは処理していません。",
        "出力したファイル：1件、出力しなかったファイル：0件、確かめるべきページのあるファイル：0件",
        f"作業ログ：{worklog.log_dir() / worklog.LOG_NAME}",
    ]


def test_flow_stops_when_preparation_fails(tmp_path, capsys):
    """起動の準備に失敗したら、解析を頼まずに終える（番号 2）。理由は標準エラー出力に出し、結果のまとめは出さない"""
    flow, port, _, _ = new_flow(tmp_path)
    flow.prepared("RuntimeError: x")
    assert port.calls == [("終わり",)] and flow.code == cliflow.EXIT_NOT_STARTED
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.splitlines() == [
        "起動の準備ができませんでした。RuntimeError: x"
    ]


def test_flow_stops_during_preparation(tmp_path, monkeypatch, capsys):
    """解析のプロセスの準備のあいだに Ctrl+C を受け取ると、準備の終わりを待たずに止める（番号 3。残りはすべてのファイル）。
    準備の失敗が後から届いても（Ctrl+C は解析のプロセスにも届く）、止めたことを示したまま変えない"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    flow, port, _, _ = new_flow(tmp_path)
    flow.check_stop()
    assert port.calls == [] and flow.code is None  # Ctrl+C を受け取っていない
    flow.request_stop()
    flow.check_stop()
    assert port.calls == [("終わり",)] and flow.code == cliflow.EXIT_STOPPED
    flow.prepared("RuntimeError: x")
    assert port.calls == [("終わり",)] and flow.code == cliflow.EXIT_STOPPED
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "途中で止めました。残りの2件のファイルは処理していません。",
        "出力したファイル：0件、出力しなかったファイル：0件、確かめるべきページのあるファイル：0件",
        f"作業ログ：{worklog.log_dir() / worklog.LOG_NAME}",
    ]
    assert captured.err == ""
    # 準備の終わりが、check_stop より先に届いたとき：準備に失敗していても、止めたことを示す
    (tmp_path / "2").mkdir()
    flow, port, _, _ = new_flow(tmp_path / "2")
    flow.request_stop()
    flow.prepared("RuntimeError: x")
    assert port.calls == [("終わり",)] and flow.code == cliflow.EXIT_STOPPED
    captured = capsys.readouterr()
    assert captured.out.splitlines()[0] == (
        "途中で止めました。残りの2件のファイルは処理していません。"
    )
    assert captured.err == ""


def test_stopped_lines_match_flow_stopped(tmp_path, monkeypatch, capsys):
    """解析のプロセスを準備する前に止めたときの行（cliflow.stopped_lines）は、Flow が止めたときと同じ並び"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    flow, _, _, _ = new_flow(tmp_path)
    flow.request_stop()
    flow.check_stop()
    assert [shown(line) for line in cliflow.stopped_lines(2)] == (
        capsys.readouterr().out.splitlines()
    )


@pytest.mark.parametrize("overwrite", [False, True])
def test_flow_skips_file_with_crashed_page_and_existing_output(
    overwrite, tmp_path, monkeypatch, capsys
):
    """解析中に解析のプロセスが異常終了したページのあるファイルは、出力を頼まずに次のファイルに進む。解析のあいだに出力先に
    同じ名前のファイルができたら、--overwrite がなければ出力を頼まずに終え（番号 1）、あれば、置き換えてよい出力先
    として出力を頼む"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    flow, port, (_, b), names = new_flow(tmp_path, (1, 1), overwrite)
    names[b].write_bytes(b"other")
    flow.prepared(None)
    crashed = review.Failure(
        review.FailureKind.CRASHED, shown(texts.Common.ANALYSIS_CRASHED)
    )
    flow.page_done(port.calls[-1][1], 0, None, crashed)
    flow.page_done(port.calls[-1][1], 0, result([auto()]), None)
    lines = capsys.readouterr().out.splitlines()
    assert (
        "　　✗ a.pdf：出力しませんでした。1ページ目の解析中に、解析のプロセスが異常終了しました。"
        in lines
    )
    exists = (
        f"　　✗ b.pdf：出力しませんでした。出力先に同じ名前のファイルがあります（{names[b]}）。"
        "上書きするときは --overwrite を付けてください。"
    )
    if overwrite:
        assert port.calls[-1] == ("出力", "b.pdf", "b_redacted.pdf", ["b_redacted.pdf"])
        assert flow.code is None and exists not in lines
    else:
        assert port.calls[-1] == ("終わり",) and flow.code == cliflow.EXIT_NOT_EXPORTED
        assert exists in lines


def test_english_output_has_no_japanese(gui_env, scan, named, forms, out, capsys):
    """英語の指定では、出力の文に日本語が残らない（ファイルの名前・様式の名前・パスを除く）"""
    unknown = scan("2026bun_08")
    code, lines, _ = run(
        capsys, named[0], unknown, "--out", out, "--forms", forms, language="en"
    )
    assert code == 0 and lines[2] == "Preparing…" and "    Pages to check:" in lines
    names = [named[0].name, unknown.name, str(forms), str(out)]
    names += [str(out / f"{f.stem}_redacted.pdf") for f in (named[0], unknown)]
    found = [("cli", "line", line) for line in lines]
    assert japanese_left(found, names + [str(Path(os.environ["LOCALAPPDATA"]))]) == []


def test_command_line_in_its_own_process(scan, tmp_path):
    """別のプロセスで、本物の解析のプロセスを使って出力する。Qt（PySide6・shiboken6）は読み込まない。新しい設定のファイルが
    なく、前のバージョンの設定のファイルがあっても、設定のファイルを書かない（移すのは画面の起動のとき）"""
    forms = tmp_path / "forms"
    install_bundled(forms)
    ini = tmp_path / "roaming" / "SumikeshiStudio" / "SumikeshiStudio.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[ui]\nlanguage=en\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    script = tmp_path / "run_cli.py"
    script.write_text(
        "import sys\n"
        "from sumikeshi_studio import cli\n"
        "if __name__ == '__main__':\n"
        "    code = cli.run(sys.argv[1:])\n"
        "    qt = sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'shiboken6'))\n"
        "    print('Qt loaded:', qt)\n"
        "    sys.exit(code)\n",
        encoding="utf-8",
    )
    page = scan("2027bun_01", filled=True)
    env = os.environ | {
        "LOCALAPPDATA": str(tmp_path / "appdata"),
        "APPDATA": str(tmp_path / "roaming"),
        "SUMIKESHI_STUDIO_ANALYSIS_PROCESSES": "1",
    }
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            str(script),
            str(page),
            "--out",
            str(out),
            "--forms",
            str(forms),
            "--language",
            "ja",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=600,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert lines[-1] == "Qt loaded: []"
    assert [p.name for p in ini.parent.iterdir()] == [ini.name]
    assert f"　　✓ {page.stem}_redacted.pdf　墨消しした範囲：10か所" in lines
    assert (out / f"{page.stem}_redacted.pdf").exists()


# 別のプロセスで、起動のときの部品の確認（nativecheck.check_at_start）を置き換えてコマンドラインを動かす。確認を呼んだ
# ときに、確認する部品（アプリが使う、署名のない14個）に当たるモジュールのうち、読み込み済みのものを書き、どの部品も
# 上限まで止められたとして返す。部品に当たるモジュールは、部品の site-packages からのパスの最初の段（numpy・PIL・cv2・
# shapely・pyclipper・psutil・pypdfium2_raw）で見分ける
START_ORDER = """
import json, sys
from pathlib import Path, PurePosixPath
from sumikeshi_studio import cli, nativecheck
packages = {PurePosixPath(p).parts[0].removesuffix(".libs")
            for p in nativecheck.UNSIGNED_FILES if nativecheck.used_name(p)}
seen = []
real = nativecheck.check_at_start
now = [0.0]

def clock():
    now[0] += 30
    return now[0]

def check(say, **_):
    seen.append(sorted(m for m in sys.modules if m.split(".")[0] in packages))
    return real(say, lambda path: nativecheck.POLICY_BLOCKED, wait=lambda s: None,
                clock=clock, site=Path(sys.argv[1]))

nativecheck.check_at_start = check
sys.argv = ["sumikeshi-cli", *sys.argv[2:]]
try:
    cli.main()
except SystemExit as e:
    code = e.code
print(json.dumps({"code": code, "seen": seen}))
"""


def test_command_line_checks_parts_before_loading_them(named, forms, out, tmp_path):
    """コマンドラインは、起動のときの部品の確認を、入力（PDF と画像）を開くより前に行い、そのときまでに確認する部品に
    当たるモジュールを読み込まない（開く処理は、numpy・OpenCV・Pillow・PDFium を読み込む）。上限まで止められたら、
    どのファイルも開かずに、起動の準備の失敗の文を標準エラー出力に出し、番号 2 で終える"""
    image = tmp_path / "in" / "scan.png"
    Image.new("L", (200, 300), 255).save(image)
    env = os.environ | {
        "LOCALAPPDATA": str(tmp_path / "appdata"),
        "APPDATA": str(tmp_path / "roaming"),
    }
    done = subprocess.run(
        [sys.executable, "-I", "-c", START_ORDER, str(tmp_path / "site"), *map(str, named),
         str(image), "--out", str(out), "--forms", str(forms), "--language", "ja"],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=300,
        check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    got = json.loads(done.stdout.splitlines()[-1])
    assert got == {"code": cliflow.EXIT_NOT_STARTED, "seen": [[]]}, done.stderr
    err = done.stderr.splitlines()
    assert err[-1] == (
        "起動の準備ができませんでした。Windows のスマート アプリ コントロール（または会社のアプリケーション制御）に"
        "より、部品の読み込みが止められました。少し待ってから、墨消しスタジオを起動し直してください。"
    )
    assert (
        "Windows がアプリの部品を確かめています…終わるまで、そのままお待ちください（最長5分）。"
        in err
    )
    assert done.stdout.splitlines()[:-1] == [] and list(out.iterdir()) == []


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows のコンソールの Ctrl+C は、試験用の仮想マシンで確かめる",
)
def test_ctrl_c_in_its_own_process_ends_with_3_and_leaves_no_process(scan, tmp_path):
    """別のプロセスで、本物の解析のプロセスを使って出力している途中（1つ目のファイルの解析中）に SIGINT（Ctrl+C）を
    送ると、そのファイルを出力せずに番号 3 で終わる。解析のプロセスは残らず、出力先には何も書かない"""
    import psutil

    forms = tmp_path / "forms"
    install_bundled(forms)
    out = tmp_path / "out"
    out.mkdir()
    pages = [scan("2027bun_01", filled=True), scan("2026bun_04"), scan("2026bun_06")]
    env = os.environ | {
        "LOCALAPPDATA": str(tmp_path / "appdata"),
        "APPDATA": str(tmp_path / "roaming"),
        "SUMIKESHI_STUDIO_ANALYSIS_PROCESSES": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-m", "sumikeshi_studio.cli", *map(str, pages),
         "--out", str(out), "--forms", str(forms), "--language", "ja"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        env=env,
    )  # fmt: skip
    children: set[int] = set()
    lines = []
    try:
        for line in proc.stdout:
            lines.append(line.rstrip("\n"))
            if line.startswith("[1／3]"):  # 1つ目のファイルの解析を頼んだ
                children = {
                    c.pid for c in psutil.Process(proc.pid).children(recursive=True)
                }
                proc.send_signal(signal.SIGINT)
                break
        rest, err = proc.communicate(timeout=300)
    finally:
        if proc.poll() is None:
            proc.kill()
    lines += rest.splitlines()
    assert proc.returncode == 3, "\n".join(lines) + err
    assert "途中で止めました。残りの3件のファイルは処理していません。" in lines
    assert children  # 解析のプロセスが動いていた
    end = time.time() + 30
    while left := [pid for pid in children if psutil.pid_exists(pid)]:
        if all(psutil.Process(pid).status() == psutil.STATUS_ZOMBIE for pid in left):
            break
        assert time.time() < end, f"解析のプロセスが残った：{left}"
        time.sleep(0.1)
    assert list(out.iterdir()) == []


def test_module_entry_point_reports_not_exported(scan, tmp_path):
    """python -m sumikeshi_studio.cli で起動できる（配布用パッケージの sumikeshi-cli.bat と同じ呼び方）。出力先に同じ名前の
    ファイルがあるファイルだけなら、解析せずに何も出力しないで、番号 1 で終える"""
    forms = tmp_path / "forms"
    install_bundled(forms)
    out = tmp_path / "out"
    out.mkdir()
    page = scan("2027bun_01")
    existing = out / f"{page.stem}_redacted.pdf"
    existing.write_bytes(b"old")
    env = os.environ | {
        "LOCALAPPDATA": str(tmp_path / "appdata"),
        "APPDATA": str(tmp_path / "roaming"),
        "SUMIKESHI_STUDIO_ANALYSIS_PROCESSES": "1",
    }
    done = subprocess.run(
        [sys.executable, "-I", "-m", "sumikeshi_studio.cli", str(page), "--out",
         str(out), "--forms", str(forms), "--language", "ja"],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=600,
        check=False,
    )  # fmt: skip
    assert done.returncode == cliflow.EXIT_NOT_EXPORTED == 1, done.stdout + done.stderr
    assert existing.read_bytes() == b"old"
    assert "出力先に同じ名前のファイルがあります" in done.stdout


SELF_DRAWING = Path(__file__).parent / "data" / "試験_自分自身を描くページ.pdf"
# 自分自身を描くページを PDFium が読むと、メモリを取れなくなるまで部品を展開するので、別のプロセスのデータの領域の
# 上限（RLIMIT_DATA。spawn で起動する解析のプロセスにも引き継がれる）で、取れなくなるまでの量を限る。アプリと解析の
# プロセスがふつうの PDF を処理できる大きさ。データの領域はスレッドのスタックも数え、
# スレッドの数は論理 CPU の数で増える（OCR・OpenCV・NumPy）ので、8 を超える CPU 1つにつき 32MB を足す（CPU 1つで増える
# スレッドのスタックの分を、上限に含めるため）。アドレス空間の上限（RLIMIT_AS）は、予約しただけの領域も数え、
# ふつうのページでも 3GB を超えて失敗するため使わない
DATA_LIMIT = 3 * 1024**3 + 32 * 1024**2 * max(0, (os.cpu_count() or 8) - 8)


@pytest.mark.skipif(
    sys.platform != "linux", reason="RLIMIT_DATA で限れる Linux で確かめる"
)
def test_self_drawing_page_fails_only_that_page(forms, out, tmp_path):
    """自分自身を描くページのある PDF を開いても、コマンドラインのプロセスは異常終了しない（開く処理はページの中身を
    読まない）。そのページ（2ページ目）を読む解析のプロセスだけが異常終了し、そのページは処理できないページになる。
    1ページ目は解析できる。そのファイルは、出力を試さずに出力しなかったファイルになる（墨消しせずに入れるためにページを
    描くと、また異常終了するため）"""
    import resource

    def limit():
        resource.setrlimit(resource.RLIMIT_DATA, (DATA_LIMIT, DATA_LIMIT))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    env = os.environ | {
        "LOCALAPPDATA": str(tmp_path / "appdata"),
        "APPDATA": str(tmp_path / "roaming"),
        "SUMIKESHI_STUDIO_ANALYSIS_PROCESSES": "1",
    }
    done = subprocess.run(
        [sys.executable, "-I", "-m", "sumikeshi_studio.cli", str(SELF_DRAWING), "--out",
         str(out), "--forms", str(forms), "--language", "ja"],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=600,
        check=False, preexec_fn=limit,
    )  # fmt: skip
    text = done.stdout + done.stderr
    assert done.returncode == cliflow.EXIT_NOT_EXPORTED, (
        text
    )  # シグナルで終わっていない
    lines = done.stdout.splitlines()
    assert "（2ページ）" in text, text
    assert "　　1ページ目を解析しました（1／2）" in lines, text
    assert "　　2ページ目は処理できません（2／2）" in lines, text
    assert (
        f"　　✗ {SELF_DRAWING.name}：出力しませんでした。2ページ目の解析中に、解析のプロセスが異常終了しました。"
        in lines
    ), text
    assert list(out.iterdir()) == []
