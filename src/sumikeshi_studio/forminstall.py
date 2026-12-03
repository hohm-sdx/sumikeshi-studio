# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""国税庁の公開様式から作った3様式（サンプルの様式）を、様式のフォルダに入れる

起動の画面が使う：最初の起動の問いと「サンプルの様式を入れる」の確認に示す、入れる様式の名前と年分（sample_items）、
入れる処理（add_samples。起動の画面の裏のスレッドで呼ぶ）、失敗した理由の文（error_text）。様式が1つでもあれば（読めない
.json も数える。formstore.has_forms）、入れない。保存は画面からの保存と同じ formsave.save で行う（版は1、変更の記録の操作は
setup）。
"""

import json

from . import formsave, formstore
from .message import Join, Msg, TextError
from .texts import Common


def bundled_forms() -> list[formstore.FormSpec]:
    """入れる3様式（formstore.BUNDLED_DIR の .json）。様式のフォルダで読んだときと同じ、名前の順"""
    specs = [formstore.read_spec(p) for p in formstore.BUNDLED_DIR.glob("*.json")]
    return sorted(specs, key=lambda s: (s.name, s.id))


def sample_items() -> list[Msg | str]:
    """入れる様式の名前と年分の文。配布用パッケージの3様式の .json の name と year から読む（見本の画像や墨消しする
    欄は示さない）。並びは bundled_forms と同じ（名前の順）。year がなければ名前だけ"""
    found = []
    for path in formstore.BUNDLED_DIR.glob("*.json"):
        data = json.loads(path.read_text("utf-8"))
        found.append((data["name"], data.get("id", path.stem), data.get("year")))
    return [
        Common.SAMPLE_ITEM(name=name, year=year) if year else name
        for name, _, year in sorted(found)
    ]


def error_text(e: BaseException) -> Msg | Join | str:
    """失敗した理由：文を持つ例外（配布用パッケージの様式を読めないなど）は、その文。ほかは、例外の種類と、Windows
    の文（OSError なら strerror。パスは文の中に別に出すので入れない）"""
    if isinstance(e, TextError):
        return e.text
    detail = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
    return f"{type(e).__name__}: {detail}" if detail else type(e).__name__


def save_samples(
    folder, specs: list[formstore.FormSpec], user: str | None, warnings: list[Msg]
) -> list[formstore.FormSpec]:
    """サンプルの様式を1つずつ formsave.save で保存する（変更の記録の操作は setup）。途中で失敗したら、入れた分の
    .json を消してから例外を伝える。保存した後にできなかったこと（変更の記録など）は warnings に足す"""
    saved: list[formstore.FormSpec] = []
    try:
        for spec in specs:
            png = spec.image_path().read_bytes()
            saved.append(
                formsave.save(folder, spec, png, formsave.OP_SETUP, user, warnings)
            )
    except Exception:
        # .json を消せば様式のない状態に戻る（見本の画像は、.json が指さなければ使われない）。
        # 変更の記録の行は、ほかの PC が同じときに書いた行を壊さないよう、消さない
        for spec in saved:
            try:
                (folder / f"{spec.id}.json").unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return saved


def add_samples(
    folder, user: str | None = None
) -> tuple[list[formstore.FormSpec] | None, list[str]]:
    """様式のフォルダに様式がなければ、サンプルの様式を入れる（起動の画面から、裏のスレッドで呼ぶ）。尋ねている
    あいだにほかの PC が様式を保存していれば、入れずに (None, [])。入れたら (入れた様式, できなかったこと)。
    途中で失敗したら、入れた分を消して例外を伝える"""
    if formstore.has_forms(folder):
        return None, []
    warnings: list[Msg] = []
    return save_samples(folder, bundled_forms(), user, warnings), warnings
