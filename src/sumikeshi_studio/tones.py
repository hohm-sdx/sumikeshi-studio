# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""状態のラベルの種類（画面の表示の判断が返す値）

画面の文を作るモジュール（reviewpresenter・formspresenter）が、ラベルの文と組にして返す。値は widgets.Tone の値と
同じ文字で、画面の部品（widgets）が色に替える。このモジュールは画面の部品を読み込まないので、文字で持つ。
"""

GOOD, WARN, ERROR, NEUTRAL = "good", "warn", "error", "neutral"
