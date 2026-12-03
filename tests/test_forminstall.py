# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""サンプルの様式を入れる処理（sumikeshi_studio.forminstall）のテスト

起動の画面の、最初の起動の問いと「サンプルの様式を入れる」が使う処理（add_samples・sample_items・error_text）を確かめる。
起動の画面からの問いと答えは、tests/test_launcher.py で確かめる。
"""

import csv
import json

import pytest
from conftest import shown
from userforms import write_form

from sumikeshi_studio import (
    forminstall,
    formsave,
    formspresenter,
    formstore,
    i18n,
    texts,
)

IDS = ["nta-hoken-r8", "nta-kihai-r8", "nta-fuyou-r9"]


def change_rows(folder):
    with (folder / formsave.CHANGE_LOG).open(encoding="utf-8-sig") as f:
        return list(csv.reader(f))[1:]


def test_empty_folder_gets_samples(tmp_path):
    """様式がなければ3様式を入れ、(入れた様式, できなかったこと) を返す。入れた様式は様式のフォルダから読めて状態が
    「問題なし」になり、版は1、変更の記録に setup の行が足される"""
    folder = tmp_path / "forms"
    folder.mkdir()
    saved, warnings = forminstall.add_samples(folder, user="yamada")
    assert [s.id for s in saved] == IDS and warnings == []
    loaded = formstore.load(formstore.FolderChoice(folder, formstore.ORIGIN_USER))
    assert loaded.problems == [] and [f.id for f in loaded.active] == IDS
    for spec in loaded.forms:
        assert shown(formspresenter.form_status(spec)) == ("✓ 問題なし", "good")
        assert (spec.revision, spec.updated_by, spec.image) == (
            1,
            "yamada",
            f"{spec.id}-r1.png",
        )
        assert spec.saved_with and spec.updated_at
    assert [r[1:] for r in change_rows(folder)] == [
        ["yamada", "setup", "保険料控除申告書", "1", "1"],
        ["yamada", "setup", "基・配・特・所の申告書", "1", "4"],
        ["yamada", "setup", "扶養控除等申告書", "1", "10"],
    ]
    # 配布用パッケージの .json の作り方の記録（source など）は、保存した .json に書かない
    data = json.loads((folder / "nta-fuyou-r9.json").read_text("utf-8"))
    assert "source" not in data and data["revision"] == 1


@pytest.mark.parametrize("name", ["u-aaaa.json", "nta-hoken-r8.json"])
def test_folder_with_forms_gets_nothing(name, tmp_path):
    """様式が1つでもあれば（読めない .json も数える。尋ねているあいだに、ほかの PC が保存した場合も）、何も入れずに
    (None, []) を返す"""
    (tmp_path / name).write_text("{ 読めない", encoding="utf-8")
    assert forminstall.add_samples(tmp_path) == (None, [])
    assert sorted(p.name for p in tmp_path.iterdir()) == [name]


def test_files_that_are_not_forms_do_not_count(tmp_path):
    """識別子の形に合わないファイル（x-….json）や、様式でないファイルだけなら、様式がないものとして入れる"""
    write_form(tmp_path, "x-fuyou", "扶養控除等申告書")
    (tmp_path / "メモ.json").write_text("{}", encoding="utf-8")
    saved, _ = forminstall.add_samples(tmp_path)
    assert [s.id for s in saved] == IDS


def test_failure_on_the_way_leaves_no_form(tmp_path, monkeypatch):
    """保存の途中で失敗したら、入れた分の .json を消して様式のない状態に戻し、例外を伝える。もう一度入れると、版を
    進めて入れる（消した様式の版の画像（-r1）が残っていても、上書きしない）"""
    real = formsave.save
    calls = []

    def fail_second(folder, spec, *args):
        calls.append(spec.id)
        if len(calls) == 2:
            raise PermissionError(13, "アクセスが拒否されました")
        return real(folder, spec, *args)

    monkeypatch.setattr(formsave, "save", fail_second)
    with pytest.raises(PermissionError):
        forminstall.add_samples(tmp_path)
    assert calls == IDS[:2] and not formstore.has_forms(tmp_path)
    monkeypatch.setattr(formsave, "save", real)
    saved, _ = forminstall.add_samples(tmp_path)
    assert {s.id: s.revision for s in saved} == {
        "nta-hoken-r8": 2,
        "nta-kihai-r8": 1,
        "nta-fuyou-r9": 1,
    }


def test_revision_follows_history(tmp_path):
    """history に同じ識別子の前の版があれば、版はその次にする（前に入れて削除したフォルダ）"""
    saved, _ = forminstall.add_samples(tmp_path, user="yamada")
    for spec in saved:
        formsave.move_to_history(tmp_path, spec.id, formsave.OP_DELETE, "yamada")
    assert not formstore.has_forms(tmp_path)
    saved, _ = forminstall.add_samples(tmp_path)
    assert [(s.revision, s.image) for s in saved] == [
        (2, f"{form_id}-r2.png") for form_id in IDS
    ]


def test_warnings_after_saving_are_returned(tmp_path, monkeypatch):
    """保存した後の処理（変更の記録に書く）ができなかったときは、入れた様式と一緒に、できなかったことを返す（起動の画面が、
    入れた文に添えて出す）"""

    def locked(*a, **k):
        raise PermissionError(13, "Permission denied", formsave.CHANGE_LOG)

    monkeypatch.setattr(formsave, "append_change", locked)
    saved, warnings = forminstall.add_samples(tmp_path)
    assert len(saved) == 3 and len(warnings) == 3
    assert all("changes.csv" in shown(w) for w in warnings)


def test_sample_items_are_names_and_years_from_bundled_json():
    """入れる様式は、配布用パッケージの3様式の .json の name と year から、名前と年分だけを示す（名前の順）"""
    assert shown(forminstall.sample_items()) == [
        "保険料控除申告書（令和8年分）",
        "基・配・特・所の申告書（令和8年分）",
        "扶養控除等申告書（令和9年分）",
    ]
    i18n.set_language(i18n.EN)
    try:
        assert shown(forminstall.sample_items())[2] == "扶養控除等申告書 (Reiwa 9)"
    finally:
        i18n.set_language(i18n.JA)


def test_error_text_shows_text_of_text_error():
    """失敗した理由：文を持つ例外（配布用パッケージの様式を読めないなど）は、その文。OSError は、種類と Windows の文"""
    error = formstore.SpecError(texts.Forms.SPEC_NO_NAME)
    assert shown(forminstall.error_text(error)) == "名前（name）がありません"
    assert forminstall.error_text(PermissionError(13, "Permission denied")) == (
        "PermissionError: Permission denied"
    )
