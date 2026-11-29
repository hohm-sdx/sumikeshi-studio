# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""ページの表示の部品に出す文（pagepresenter.py）のテスト（画面の部品は使わない）"""

from conftest import shown

from sumikeshi_studio import boxes, i18n, pagepresenter, texts
from sumikeshi_studio.boxes import Box, Source


def test_box_tip():
    """範囲の説明：見本から消す範囲は、ページを削除していても見本から消す範囲の説明。削除したページの範囲は、削除した
    ページであること。ほかは、墨消しするかの状態（手で追加した範囲は、画面の言語の名前）"""
    field = Box(0, 0, 10, 10, "本人の個人番号", Source.AUTO)
    manual = Box(0, 0, 10, 10, boxes.KIND_MANUAL, Source.MANUAL, active=False)
    erase = Box(0, 0, 10, 10, "消す範囲1", Source.ERASE)
    assert shown(pagepresenter.box_tip(field, False)) == (
        "本人の個人番号：墨消しする（クリックで切り替え）"
    )
    assert shown(pagepresenter.box_tip(manual, False)) == (
        "手で追加した範囲：墨消ししない（クリックで切り替え）"
    )
    assert shown(pagepresenter.box_tip(field, True)) == (
        "本人の個人番号：削除したページ（墨消しPDFに入れません）"
    )
    for deleted in (False, True):
        assert shown(pagepresenter.box_tip(erase, deleted)) == (
            "消す範囲1：見本の画像から消す範囲（墨消しには使わない）"
        )
    i18n.set_language(i18n.EN)
    try:
        assert shown(pagepresenter.box_tip(manual, False)) == (
            "Manually added area: not redacted (click to switch)"
        )
        assert shown(pagepresenter.box_tip(field, True)) == (
            "本人の個人番号: Deleted page (not included in the redacted PDF)"
        )
    finally:
        i18n.set_language(i18n.JA)


def test_toggle_menu_and_key_tip():
    """右クリックの項目は、今オンの範囲なら「墨消ししない」、オフなら「墨消しする」。ボタンの説明は、操作の名前とキー"""
    assert shown(pagepresenter.toggle_menu_text(True)) == "墨消ししない"
    assert shown(pagepresenter.toggle_menu_text(False)) == "墨消しする"
    assert (
        shown(pagepresenter.key_tip(texts.Page.ZOOM_IN, "Ctrl++")) == "拡大（Ctrl++）"
    )
    i18n.set_language(i18n.EN)
    try:
        assert shown(pagepresenter.toggle_menu_text(True)) == "Do not redact"
        assert shown(pagepresenter.key_tip(texts.Page.FIT, "Ctrl+0")) == (
            "Fit to window (Ctrl+0)"
        )
    finally:
        i18n.set_language(i18n.JA)
