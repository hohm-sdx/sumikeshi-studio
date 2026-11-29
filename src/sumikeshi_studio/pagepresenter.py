# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""ページの表示の部品（pageview）の表示の判断：範囲の説明・範囲の右クリックの項目・ボタンの説明

文にはしない。返すのは文の型（message.Msg）で、ページの表示の部品が表示する直前に文にする（i18n.render）。ページの
表示の部品は、墨消しの画面・範囲を描く画面・様式の画面の3つが使う。
"""

from . import boxes
from .boxes import Box
from .message import Msg
from .texts import Common, Page


def box_tip(box: Box, deleted: bool) -> Msg:
    """範囲にマウスを重ねたときの説明：見本から消す範囲（範囲を描く画面）、削除したページの範囲、墨消しするかの状態
    （クリックで切り替えられる）。deleted は、範囲のあるページを削除したか"""
    kind = boxes.kind_text(box.kind)
    if box.source == boxes.Source.ERASE:
        return Page.ERASE_TIP(kind=kind)
    if deleted:
        return Page.DELETED_TIP(kind=kind, banner=Page.DELETED_BANNER)
    state = Page.MASKED if box.active else Page.UNMASKED
    return Page.TOGGLE_TIP(kind=kind, state=state)


def toggle_menu_text(active: bool) -> Msg:
    """範囲の右クリックのメニューの、墨消しするかを切り替える項目（今オンの範囲なら「墨消ししない」）"""
    return Common.UNMASK if active else Common.MASK


def key_tip(text: Msg, key: str) -> Msg:
    """ボタンの説明（操作の名前と、そのキー）"""
    return Page.KEY_TIP(text=text, key=key)
