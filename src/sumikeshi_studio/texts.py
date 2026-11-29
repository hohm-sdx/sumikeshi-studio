# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""画面とコマンドラインに出す文の定義（日本語と英語）

文言は、すべてここに置く（文の名前と、各言語の文を1か所で定義する）。文は、場面ごとのクラスに分け、「場面.名前」の
定数で指す（例：texts.Punctuation.LIST）。どの言語も同じ形で並べる。単数と複数で分ける文は (単数, 複数) の組にし、
値 count で選ぶ。文にするのは i18n.render。

名前の後ろに付ける語の目安：問いは _QUESTION、ラベルは _LABEL、ボタンは _BUTTON、メニューは _MENU、題名は _TITLE、
失敗の文は _FAILED。

文は、値がなくても差し込みの形として読む（{name} は値を差し込む所）。波括弧をそのまま出すときは、{{ }} と書く。
"""

from collections.abc import Iterable

from .message import Join, Msg, TextError


class Punctuation:
    """言語で変わる並べ方：語の区切り・文のつなぎ方・語と語の間の空き・箇条の印・名前を囲む括弧"""

    LIST = Msg(ja="、", en=", ")  # 語を並べる区切り
    SENTENCE = Msg(ja="", en=" ")  # 文を続けるときの間（日本語は間を空けない）
    # 語と語の間の空き（一覧の行のラベルの間、ページの上の帯の見出しの後など）
    GAP = Msg(ja="　", en="  ")
    BULLET = Msg(ja="・{item}", en="- {item}")  # 箇条の1行
    # 名前を囲む括弧と、囲んだ名前を並べる区切り（日本語は「a」「b」と続け、英語は "a", "b"）
    QUOTE = Msg(ja="「{name}」", en='"{name}"')
    TITLE_QUOTE = Msg(ja="『{name}』", en='"{name}"')  # 様式の名前など
    QUOTED_SEP = Msg(ja="", en=", ")
    PAGE_RANGE = Msg(ja="{start}〜{end}", en="{start}–{end}")  # 続くページの番号の範囲


class Common:
    """2つ以上の場面に出す文"""

    # ツールの名前（ウィンドウの題名・メッセージの題名・起動の画面の見出し・コマンドラインの最初の行）
    APP_NAME = Msg(ja="墨消しスタジオ", en="Sumikeshi Studio")
    # 起動の画面の上に出すバージョン（開発用の環境は、version.txt がないとき）
    VERSION_LABEL = Msg(ja="バージョン {version}", en="Version {version}")
    VERSION_DEV_LABEL = Msg(
        ja="バージョン {version}（開発用の環境）",
        en="Version {version} (development environment)",
    )
    # 起動の準備に失敗したとき。起動の画面の準備の状態のラベルだけ句点を付けないので、句点を付けずに置く
    PRELOAD_FAILED = Msg(ja="起動の準備ができませんでした", en="Preparation failed")
    PREPARING = Msg(ja="準備しています…", en="Preparing…")  # 起動の準備をしているあいだ
    # ページのラベル（墨消しの画面の一覧と、コマンドラインから出力したときの確かめるべきページ）
    REVIEW_LABEL = Msg(ja="⚠ 要確認", en="⚠ Review")
    ORIENTATION_LABEL = Msg(ja="⚠ 向き", en="⚠ Orientation")
    FAILED_LABEL = Msg(ja="✕ 処理できません", en="✕ Failed")
    # 墨消しする範囲（オンの範囲）が1つもないページのラベル（注意の色。⚠ は要確認と向きに使っているので付けない）
    NO_MASK_LABEL = Msg(ja="墨消しなし", en="No redaction")
    # 失敗の文と、その理由（起動の準備の失敗など）
    FAILED_REASON = Msg(ja="{failed}。{error}", en="{failed}. {error}")
    # 失敗の文と、その理由を次の行に（起動の準備の失敗のメッセージ）
    FAILED_REASON_LINES = Msg(ja="{failed}。\n{error}", en="{failed}.\n{error}")
    # ページの番号（墨消しの画面の一覧のページの行と、様式の画面の用紙のページの一覧）
    PAGE_NUMBER = Msg(ja="{number}ページ", en="Page {number}")
    # 起動の画面・墨消しの画面・様式の画面
    FORMS_READING = Msg(
        ja="様式のフォルダを読んでいます…", en="Reading the forms folder…"
    )
    # 予期しない例外が起きたときのメッセージ（どの画面を開いていても出る）
    UNEXPECTED_ERROR = Msg(
        ja="予期しないエラーが起きました。\n{kind}: {value}",
        en="An unexpected error occurred.\n{kind}: {value}",
    )
    # 想定していない例外（文を持たない例外）で失敗したときの理由（kind は例外の型の名前）。理由は「このページを処理
    # できませんでした。」などの後に続けて出るので、「できませんでした」を重ねずに、起きたことを述べる
    UNEXPECTED_REASON = Msg(
        ja="想定していないエラーが起きました（{kind}）。",
        en="An unexpected error occurred ({kind}).",
    )
    # 例外の型の名前と文（ファイルの操作の失敗と、起動の準備の失敗の理由。OS やライブラリの文が手がかりになる所）
    ERROR_WITH_KIND = Msg(ja="{kind}: {error}", en="{kind}: {error}")
    # 解析のプロセスが途中で終わったとき・起動できなかったとき（ページの解析、出力、起動の準備、様式の画面の処理）
    ANALYSIS_CRASHED = Msg(
        ja="解析のプロセスが途中で終了しました。",
        en="The analysis process ended unexpectedly.",
    )
    ANALYSIS_NOT_STARTED = Msg(
        ja="解析のプロセスを起動できませんでした。",
        en="Could not start the analysis process.",
    )
    # 起動の準備の失敗が、アプリケーション制御に止められたものだったとき（blocked は止められたことの説明、error は
    # 例外の型の名前と文）
    PRELOAD_BLOCKED = Msg(ja="{blocked}\n（{error}）", en="{blocked}\n({error})")
    # 導入のとき（nativecheck）と起動のときに、止められた部品を読み込み直す前に出す文（count は止められた部品の数、
    # attempt は読み込み直す回の番号）
    PARTS_RETRYING = Msg(
        ja="Windows に止められた部品（{count}個）を、読み込み直しています（{attempt}回目）…",
        en=(
            "Retrying {count} component blocked by Windows (attempt {attempt})…",
            "Retrying {count} components blocked by Windows (attempt {attempt})…",
        ),
    )
    # 起動のときに、止められた部品を上限まで読み込み直しても止められたときの文（RESTART_LATER・START_BLOCKED・
    # Install.TELL の順に出す。names は部品の名前の並び、count はその数）
    RESTART_LATER = Msg(
        ja="少し待ってから、ツールを起動し直してください。",
        en="Wait a moment, and then start the tool again.",
    )
    START_BLOCKED = Msg(
        ja="Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、ツールの部品（{names}）を止めました。",
        en=(
            "Windows Smart App Control (or your organization's application control) blocked a component of the tool ({names}).",
            "Windows Smart App Control (or your organization's application control) blocked components of the tool ({names}).",
        ),
    )
    # 範囲を墨消しするかの操作（墨消しの画面の右クリックのメニュー）。MASK は、範囲を描く画面の範囲の種類にも使う
    MASK = Msg(ja="墨消しする", en="Redact")
    UNMASK = Msg(ja="墨消ししない", en="Do not redact")
    # 起動の画面のボタンと、墨消しの画面の操作（ボタンの名前は「…」を付けない）。OPEN_FOLDER は、フォルダを選ぶ
    # ダイアログの題名にも使う
    OPEN_FILES = Msg(ja="ファイルを開く", en="Open files")
    OPEN_FOLDER = Msg(ja="フォルダを開く", en="Open folder")
    # ファイルを選ぶダイアログの題名と、深さを選ぶダイアログのボタン
    OPEN = Msg(ja="開く", en="Open")
    # ファイルを選ぶダイアログの、開ける形式（patterns は拡張子の並び）
    FILE_FILTER = Msg(
        ja="PDF・画像 ({patterns})", en="PDF and image files ({patterns})"
    )
    # ページを解析しているあいだの、墨消しの画面と様式の画面のページの表示
    ANALYZING = Msg(ja="解析しています…", en="Analyzing…")
    # ダイアログのボタン（Qt の標準のボタンは、Qt の翻訳を読み込んでいないので、ツールが文を付ける）
    CANCEL = Msg(ja="やめる", en="Cancel")
    YES = Msg(ja="はい", en="Yes")
    NO = Msg(ja="いいえ", en="No")
    CLOSE = Msg(ja="閉じる", en="Close")
    # 元に戻す・やり直すの操作（墨消しの画面と範囲を描く画面）と、元に戻す履歴の操作の名前
    UNDO = Msg(ja="元に戻す", en="Undo")
    REDO = Msg(ja="やり直す", en="Redo")
    TOGGLE_COMMAND = Msg(ja="墨消しする・しないの切り替え", en="toggle redaction")
    ADD_COMMAND = Msg(ja="範囲の追加", en="add area")
    DELETE_COMMAND = Msg(ja="範囲の削除", en="delete area")
    MOVE_COMMAND = Msg(ja="範囲の移動・大きさの変更", en="move or resize area")
    # 判別できなかった様式の名前（formstore.UNKNOWN の値は、この日本語の文のまま持つ）。墨消しの画面の一覧・画面の下の
    # 帳票の名前・コマンドラインの確かめるべきページのラベル
    UNKNOWN_FORM = Msg(ja="様式不明", en="Unknown form")
    # OCR のモデルのファイルがないとき（ocr.ModelError。起動の準備の失敗として出る）
    OCR_MODEL_MISSING = Msg(
        ja="OCR のモデルのファイルがありません（{path}）。ツールをインストールし直してください。",
        en="The OCR model file is missing ({path}). Reinstall the tool.",
    )
    # サンプルの様式の名前と年分（起動の画面と導入のときの問いで、入れる様式を並べる）
    SAMPLE_ITEM = Msg(ja="{name}（令和{year}年分）", en="{name} (Reiwa {year})")
    # 手で追加した範囲の名前（boxes.KIND_MANUAL の値は、この日本語の文のまま持つ）。墨消しの画面の凡例にも出す
    KIND_MANUAL = Msg(ja="手で追加した範囲", en="Manually added area")


class Review:
    """墨消しの画面"""

    # 画面の下の「帳票：」の後に出す、様式の名前と版（保存の記録があれば、保存した日と人も）
    FORM_DETAIL = Msg(ja="{name}（第{revision}版）", en="{name} (revision {revision})")
    FORM_DETAIL_SAVED = Msg(
        ja="{name}（第{revision}版、{date} {user}）",
        en="{name} (revision {revision}, {date} {user})",
    )
    # 開いたファイルがないときの、ページの表示の欄
    EMPTY = Msg(
        ja="「ファイルを開く」「フォルダを開く」で PDF・画像を開いてください。\nPDF・画像のファイルやフォルダを、この画面にドラッグしても開けます。",
        en='Open PDF or image files with "Open files" or "Open folder".\nYou can also open PDF and image files or folders by dragging them onto this window.',
    )
    # 手放したページの作業画像を描き直しているときの、ページの表示の欄
    VIEW_PREPARING = Msg(
        ja="表示の準備をしています…", en="Preparing the page for display…"
    )
    # 左の一覧の欄・ツールバー・凡例の、部品の題名（ツールバーを右クリックしたときのメニューなどに出る）
    FILES_TITLE = Msg(ja="ファイルとページ", en="Files and pages")
    TOOLBAR_TITLE = Msg(ja="操作", en="Actions")
    LEGEND_TITLE = Msg(ja="凡例", en="Legend")
    # ツールバーの操作と、その説明
    PREV_PAGE = Msg(ja="前のページ", en="Previous page")
    NEXT_PAGE = Msg(ja="次のページ", en="Next page")
    ROTATE_LEFT = Msg(ja="左に90度回す", en="Rotate left 90°")
    ROTATE_RIGHT = Msg(ja="右に90度回す", en="Rotate right 90°")
    UNDO_TIP = Msg(ja="元に戻す（Ctrl+Z）", en="Undo (Ctrl+Z)")
    REDO_TIP = Msg(ja="やり直す（Ctrl+Y）", en="Redo (Ctrl+Y)")
    # 凡例（手で追加した範囲は Common.KIND_MANUAL）
    LEGEND_FORM = Msg(ja="様式で決めた欄", en="Fields defined in the form")
    LEGEND_OFF = Msg(
        ja="墨消ししない（解除した欄）", en="Not redacted (fields turned off)"
    )
    # 解除・追加した範囲のあるページを回す前の問い
    ROTATE_QUESTION = Msg(
        ja="このページで解除・追加した内容は消え、墨消しする欄を決め直します。回しますか？",
        en="The fields you turned off and the areas you added on this page will be lost, and the fields to redact will be determined again. Rotate the page?",
    )
    # 元に戻す履歴の、ページの削除と、その取り消しの操作の名前
    PAGE_DELETE_COMMAND = Msg(ja="ページの削除", en="delete page")
    PAGE_RESTORE_COMMAND = Msg(ja="ページの削除の取り消し", en="restore page")

    # 墨消し済みのPDF を除いたときの、画面の下のラベルと、マウスを重ねたときの説明
    SKIPPED_LABEL = Msg(
        ja="墨消し済みのPDFを{count}件除きました",
        en=(
            "Skipped {count} already redacted PDF",
            "Skipped {count} already redacted PDFs",
        ),
    )
    SKIPPED_TIP = Msg(
        ja="名前の末尾が「_redacted」か「_redacted_数字」のファイルは、墨消し済みのPDFとみなして開きません（「ファイルを開く」で選べば開けます）。",
        en='Files whose names end with "_redacted" or "_redacted_<number>" are treated as already redacted PDFs and are not opened. To open one, select it with "Open files".',
    )
    MORE = Msg(ja="ほか {count}件", en="{count} more")
    # 一覧のファイルの行のラベル
    ALL_DELETED_LABEL = Msg(
        ja="全ページ削除（出力しない）", en="All pages deleted (not exported)"
    )
    HAS_FAILED_LABEL = Msg(ja="✕ 処理できないページあり", en="✕ Has failed pages")
    ANALYZING_LABEL = Msg(ja="解析中…", en="Analyzing…")
    VIEWED_LABEL = Msg(ja="確認 {viewed}／{total}", en="Viewed {viewed}/{total}")
    DELETED_COUNT_LABEL = Msg(ja="削除 {count}", en="Deleted {count}")
    HAS_REVIEW_LABEL = Msg(ja="⚠ 要確認あり", en="⚠ Needs review")
    EXPORTED_LABEL = Msg(ja="✓ 出力済み", en="✓ Exported")
    # 一覧のページの行のラベル
    DELETED_PAGE_LABEL = Msg(ja="削除（出力しない）", en="Deleted (not exported)")
    FIELDS_OFF_LABEL = Msg(ja="欄 {auto}（解除 {off}）", en="Fields {auto} (off {off})")
    FIELDS_LABEL = Msg(ja="欄 {auto}", en="Fields {auto}")
    ADDED_LABEL = Msg(ja="追加 {count}", en="Added {count}")
    NOT_VIEWED_LABEL = Msg(ja="未表示", en="Not viewed")
    # 画面の下のラベルと、マウスを重ねたときの説明
    POSITION_LABEL = Msg(
        ja="{doc}／{docs}ファイル・{page}／{pages}ページ",
        en="File {doc}/{docs}, page {page}/{pages}",
    )
    FORM_LABEL = Msg(ja="帳票：{form}", en="Form: {form}")
    WAITING_LABEL = Msg(
        ja="解析中：残り {count}ページ",
        en=("Analyzing: {count} page left", "Analyzing: {count} pages left"),
    )
    FAILED_PAGES_LABEL = Msg(
        ja="✕ 処理できなかったページ：{count}", en="✕ Failed pages: {count}"
    )
    FAILED_PAGES_TIP = Msg(
        ja="そのページを削除しないと、そのファイルは出力しません",
        en="The file is not exported unless you delete those pages",
    )
    UNVIEWED_LABEL = Msg(
        ja="まだ表示していないページ：{count}", en="Pages not viewed: {count}"
    )
    UNVIEWED_TIP = Msg(
        ja="このまま出力すると、出力の前に警告が出ます",
        en="If you export now, a warning appears before exporting",
    )
    EXPORTED_FILES_LABEL = Msg(
        ja="出力済み：{done}／{count}ファイル", en="Exported: {done}/{count} files"
    )
    FORMS_IN_USE_LABEL = Msg(ja="使う様式：{count}", en="Forms in use: {count}")
    FORMS_OFF_LABEL = Msg(
        ja="✕ この PC で使わない様式：{count}",
        en="✕ Forms not used on this PC: {count}",
    )
    FORMS_OFF_TIP = Msg(
        ja="起動の画面で「使う」のチェックを外した様式です。その帳票のページは、自動で墨消しされません",
        en='Forms with "Use" unchecked on the start screen. Pages of those documents are not redacted automatically',
    )
    PRELOADING_LABEL = Msg(ja="起動の準備をしています…", en="Preparing…")
    PRELOADING_TIP = Msg(
        ja="OCR などを読み込んでいます", en="Loading OCR and other components"
    )
    PRELOADING_PENDING_TIP = Msg(
        ja="OCR などを読み込んでいます。選んだファイルは、準備が終わりしだい開きます",
        en="Loading OCR and other components. The selected files open when preparation is finished",
    )
    # 画面の下のラベルと、開く途中の進み具合の初めの文
    OPENING_LABEL = Msg(ja="ファイルを開いています…", en="Opening files…")
    OPENING_TIP = Msg(
        ja="開き終わりしだい、今のファイルは閉じます。そのため、今のファイルは編集できません",
        en="The current file is closed as soon as opening finishes. You cannot edit the current file until then",
    )
    FORMS_READING_TIP = Msg(
        ja="読み終わりしだい選んだファイルを開き、今のファイルは閉じます。そのため、今のファイルは編集できません",
        en="The selected files open as soon as reading finishes, and the current file is closed. You cannot edit the current file until then",
    )
    # ページの上の帯の文
    DELETED_PAGE_MESSAGE = Msg(
        ja="削除したページ\u3000墨消しPDFに入れません。削除を取り消すと元に戻ります",
        en='Deleted page: not included in the redacted PDF. Click "Restore page" to include it again',
    )
    ORIENTATION_MESSAGE = Msg(
        ja="⚠ 向き\u3000向きが正しくないおそれがあります",
        en="⚠ Orientation: the orientation may be wrong",
    )
    REVIEW_MESSAGE = Msg(ja="⚠ 要確認\u3000{note}", en="⚠ Review: {note}")
    NO_MASK_MESSAGE = Msg(
        ja="{label}\u3000墨消しする範囲がありません",
        en="{label}: there are no redaction areas",
    )
    # 「墨消しPDFを出力」の操作とボタンの文（出力できるファイルの数を付ける前と、付けた文）
    EXPORT_LABEL = Msg(ja="墨消しPDFを出力", en="Export redacted PDF")
    EXPORT_COUNT = Msg(
        ja="{label}（{count}件）",
        en=("{label} ({count} file)", "{label} ({count} files)"),
    )
    # 「操作の説明」のメッセージ：見出しと、操作とすることの行
    HELP_TITLE = Msg(ja="操作の説明", en="How to use")
    HELP_ROW = Msg(ja="{key}：{what}", en="{key}: {what}")
    HELP_CLICK_KEY = Msg(ja="欄・範囲をクリック", en="Click a field or area")
    HELP_CLICK = Msg(ja="墨消しする・しないを切り替える", en="Turn redaction on or off")
    HELP_DRAG_EMPTY_KEY = Msg(ja="何もない所をドラッグ", en="Drag on an empty spot")
    HELP_DRAG_EMPTY = Msg(ja="範囲を追加する", en="Add an area")
    HELP_DRAG_CORNER_KEY = Msg(ja="枠の角をドラッグ", en="Drag a corner of a frame")
    HELP_DRAG_CORNER = Msg(ja="その角だけを動かす", en="Move only that corner")
    HELP_RESIZE_KEY = Msg(
        ja="Shift+枠の角をドラッグ", en="Shift+drag a corner of a frame"
    )
    HELP_RESIZE = Msg(ja="長方形として大きさを変える", en="Resize as a rectangle")
    HELP_MOVE_KEY = Msg(ja="枠の中をドラッグ", en="Drag inside a frame")
    HELP_MOVE = Msg(ja="動かす", en="Move")
    HELP_DELETE_AREA_KEY = Msg(
        ja="手で追加した範囲を右クリック", en="Right-click a manually added area"
    )
    HELP_DELETE_AREA = Msg(ja="削除する", en="Delete")
    HELP_SCROLL_KEY = Msg(
        ja="右のボタンを押しながらドラッグ",
        en="Drag with the right mouse button held down",
    )
    HELP_SCROLL = Msg(ja="ページをスクロールする", en="Scroll the page")
    HELP_DELETE_PAGE_KEY = Msg(
        ja="左の一覧でページを選んで Delete",
        en="Select a page in the list on the left and press Delete",
    )
    HELP_DELETE_PAGE = Msg(
        ja="ページを削除する（墨消しPDFに入れない）",
        en="Delete the page (not included in the redacted PDF)",
    )
    HELP_PAGES_KEY = Msg(
        ja="PgUp・PgDown、一覧で上下の矢印キー",
        en="PgUp, PgDown, or the up and down arrow keys in the list",
    )
    HELP_PAGES = Msg(ja="前・次のページに移る", en="Go to the previous or next page")
    HELP_UNDO_KEY = Msg(ja="Ctrl+Z・Ctrl+Y", en="Ctrl+Z, Ctrl+Y")
    HELP_UNDO = Msg(ja="元に戻す・やり直す", en="Undo, redo")
    HELP_ZOOM_KEY = Msg(
        ja="Ctrl+0・Ctrl++・Ctrl+-・Ctrl+ホイール",
        en="Ctrl+0, Ctrl++, Ctrl+-, Ctrl+wheel",
    )
    HELP_ZOOM = Msg(ja="全体を表示・拡大・縮小", en="Fit to window, zoom in, zoom out")
    # 深さを選ぶダイアログ：問い・選択肢・選択肢の件数（深さは、開いたフォルダを 0 として数える）
    DEPTH_QUESTION = Msg(
        ja="選んだフォルダにはサブフォルダがあります。どのフォルダまでのファイルを開きますか？",
        en="The selected folder contains subfolders. How far down do you want to open files?",
    )
    DEPTH_0 = Msg(ja="直下だけ", en="This folder only")
    DEPTH_1 = Msg(ja="1つ下のフォルダまで", en="Down to 1 subfolder level")
    DEPTH_2 = Msg(ja="2つ下まで", en="Down to 2 levels")
    DEPTH_3 = Msg(ja="3つ下まで", en="Down to 3 levels")
    DEPTH_ALL = Msg(ja="すべて", en="All levels")
    DEPTH_COUNT = Msg(
        ja="{label}：{number}件",
        en=("{label}: {number} file", "{label}: {number} files"),
    )
    DEPTH_COUNT_MORE = Msg(
        ja="{label}：{number}件以上", en="{label}: {number} or more files"
    )
    DEPTH_COUNTING = Msg(ja="{label}：数えています…", en="{label}: counting…")
    # ファイルを開く途中の文（フォルダをたどる途中と、開く途中）
    FOLDER_READING = Msg(
        ja="フォルダを読んでいます（{number}件）…",
        en=(
            "Reading folders ({number} file found)…",
            "Reading folders ({number} files found)…",
        ),
    )
    OPENING_PROGRESS = Msg(
        ja="開いています（{done}／{total}件）", en="Opening ({done}/{total} files)"
    )

    # ページの削除の操作の名前（ツールバーと一覧の右クリック）と、ツールバーの説明。削除したページでは「削除を取り消す」
    PAGE_DELETE = Msg(ja="このページを削除", en="Delete page")
    PAGE_UNDELETE = Msg(ja="削除を取り消す", en="Restore page")
    PAGE_DELETE_TIP = Msg(
        ja="表示しているページを削除する（左の一覧でページを選んで Delete キーを押しても削除できます）",
        en="Delete the page shown (you can also select a page in the list on the left and press the Delete key)",
    )
    DELETE_QUESTION = Msg(
        ja="{file} の {number}ページを削除しますか？\n削除したページは、墨消しPDFに入れません（削除は取り消せます）。",
        en="Delete page {number} of {file}?\nDeleted pages are not included in the redacted PDF (you can restore them).",
    )
    # 処理できないページの表示の文と、その後に添える説明（削除したか）
    FAILED_PAGE_TEXT = Msg(
        ja="このページを処理できませんでした。\n{error}\n\n{hint}",
        en="This page could not be processed.\n{error}\n\n{hint}",
    )
    FAILED_PAGE_HINT = Msg(
        ja="このページを削除すると、このファイルのほかのページを出力できます。",
        en="If you delete this page, the other pages of this file can be exported.",
    )
    FAILED_PAGE_DELETED_HINT = Msg(
        ja="削除したので、このファイルのほかのページを出力できます。",
        en="Because this page is deleted, the other pages of this file can be exported.",
    )
    # 手放したページの作業画像を描き直せなかったときの、ページの表示
    NOT_DRAWN = Msg(
        ja="このページを表示できませんでした。\n{error}",
        en="This page could not be displayed.\n{error}",
    )
    DISCARD_QUESTION = Msg(
        ja="墨消しPDFをまだ出力していないファイルが{count}件あります。作業を破棄しますか？",
        en=(
            "{count} file has not been exported as a redacted PDF yet. Discard your work?",
            "{count} files have not been exported as redacted PDFs yet. Discard your work?",
        ),
    )


class Page:
    """ページの表示の部品（墨消しの画面・範囲を描く画面・様式の画面のページの表示）"""

    # 範囲にマウスを重ねたときの説明（kind は範囲の名前）
    ERASE_TIP = Msg(
        ja="{kind}：見本の画像から消す範囲（墨消しには使わない）",
        en="{kind}: erase area of the sample image (not used for redaction)",
    )
    DELETED_TIP = Msg(ja="{kind}：{banner}", en="{kind}: {banner}")
    DELETED_BANNER = Msg(
        ja="削除したページ（墨消しPDFに入れません）",
        en="Deleted page (not included in the redacted PDF)",
    )
    TOGGLE_TIP = Msg(
        ja="{kind}：{state}（クリックで切り替え）",
        en="{kind}: {state} (click to switch)",
    )
    # 範囲の状態（英語は、操作の Common.MASK・UNMASK と分ける）
    MASKED = Msg(ja="墨消しする", en="redacted")
    UNMASKED = Msg(ja="墨消ししない", en="not redacted")
    # 範囲の右クリックのメニューの、範囲を削除する項目
    DELETE_BOX_MENU = Msg(ja="この範囲を削除", en="Delete this area")
    # 全体を表示・拡大・縮小のボタンと、ボタンの説明（操作の名前と、そのキー）
    FIT = Msg(ja="全体を表示", en="Fit to window")
    ZOOM_IN = Msg(ja="拡大", en="Zoom in")
    ZOOM_OUT = Msg(ja="縮小", en="Zoom out")
    KEY_TIP = Msg(ja="{text}（{key}）", en="{text} ({key})")


class Open:
    """ファイルを開くとき"""

    NO_FILES = Msg(
        ja="開ける PDF・画像のファイルがありませんでした。",
        en="There were no PDF or image files that could be opened.",
    )
    # 墨消し済みのPDF を除いたときの、メッセージに添える文
    SKIPPED_NOTE = Msg(
        ja="墨消し済みのPDFを{count}件除きました。",
        en=(
            "Skipped {count} already redacted PDF.",
            "Skipped {count} already redacted PDFs.",
        ),
    )
    # 開けなかったファイルの一覧の見出し（ほかに開いたファイルがあるときと、ないとき）
    FAILED_SOME = Msg(
        ja="次のファイルは開けませんでした。ほかのファイルは開きます。",
        en="The following files could not be opened. The other files will be opened.",
    )
    FAILED_ALL = Msg(
        ja="次のファイルは開けませんでした。",
        en="The following files could not be opened.",
    )
    # 入力のファイルを読めない理由（imaging.InputError。name はファイルの名前）。ファイルを開くときと、ページを解析・
    # 出力するときに出る
    INPUT_PERMISSION = Msg(
        ja="ファイルを読めません（ほかのソフトが使っているか、読む権限がありません）: {name}",
        en="Cannot read the file (another program is using it, or you do not have permission to read it): {name}",
    )
    INPUT_NOT_FOUND = Msg(
        ja="ファイルが見つかりません: {name}", en="File not found: {name}"
    )
    INPUT_UNSUPPORTED = Msg(
        ja="この種類のファイルは開けません: {name}",
        en="This type of file cannot be opened: {name}",
    )
    INPUT_NO_PAGES = Msg(
        ja="ページがありません: {name}", en="The file has no pages: {name}"
    )
    IMAGE_BROKEN = Msg(
        ja="画像を開けません: {name}", en="Cannot open the image: {name}"
    )
    IMAGE_TOO_LARGE = Msg(
        ja="画像が大きすぎます（{width}×{height}画素）",
        en="The image is too large ({width} × {height} pixels)",
    )
    PDF_BROKEN = Msg(
        ja="PDFを開けません（壊れている可能性があります）: {name}",
        en="Cannot open the PDF (it may be broken): {name}",
    )
    PDF_PASSWORD = Msg(
        ja="パスワード付きのPDFは開けません: {name}",
        en="Password-protected PDFs cannot be opened: {name}",
    )
    PDF_PAGE_UNREADABLE = Msg(
        ja="PDF の{page}ページ目を読めません: {name}",
        en="Cannot read page {page} of the PDF: {name}",
    )
    # 開けなかったファイルの理由（ファイルを読めない、フォルダを読めない）。name はファイル・フォルダの名前
    FILE_UNREADABLE = Msg(
        ja="ファイルを読めません: {name}", en="Cannot read the file: {name}"
    )
    FOLDER_UNREADABLE = Msg(
        ja="フォルダを読めません（{error}）: {name}",
        en="Cannot read the folder ({error}): {name}",
    )


class Notes:
    """解析の結果の注記（notes.NoteKind ごと）。何を確かめるかや操作の案内は書かない（ラベルが「要確認」で、起きて
    いるおそれのあることだけを書く）。注記は句点のない文で、SEPARATOR でつなぐ"""

    SEPARATOR = Msg(ja="。", en=". ")
    UNKNOWN_FORM = Msg(
        ja="様式を判別できず、墨消ししていません",
        en="The form could not be identified, so this page is not redacted",
    )
    SIMILAR_TWO_FORMS = Msg(
        ja="様式『{first}』か『{second}』か決められず、『{first}』で墨消ししました",
        en=(
            'The form could not be determined between "{first}" and "{second}", '
            'so the page was redacted with "{first}"'
        ),
    )
    SIMILAR_FORMS = Msg(
        ja="様式{names}のどれか決められず、『{first}』で墨消ししました",
        en=(
            "The form could not be determined among {names}, "
            'so the page was redacted with "{first}"'
        ),
    )
    PAPERS = Msg(
        ja="帳票が{count}枚写っています（{names}）",
        en=(
            "{count} document is in the image ({names})",
            "{count} documents are in the image ({names})",
        ),
    )
    MANY_PAPERS = Msg(
        ja="用紙が多いため、{count}枚を超える分は墨消ししていません",
        en="Many sheets are in the image, so the sheets beyond {count} are not redacted",
    )
    OTHER_PAPER = Msg(
        ja="様式を判別できない用紙も写っていて、その用紙は墨消ししていません",
        en=(
            "Another sheet whose form could not be identified is also in the image, "
            "and that sheet is not redacted"
        ),
    )
    VARIANT = Msg(
        ja="『{name}』のバリエーションのため、範囲がずれているおそれがあります",
        en=(
            'This sheet is a variation of the form "{name}", '
            "so the redaction areas may be misaligned"
        ),
    )
    FIELDS = Msg(
        ja="{names}の欄の範囲が、欄に合っていないおそれがあります",
        en=(
            "The redaction area of the field {names} may not match the field",
            "The redaction areas of the fields {names} may not match the fields",
        ),
    )
    ALL_FIELDS = Msg(
        ja="すべての欄の範囲が、欄に合っていないおそれがあります",
        en="The redaction areas of all fields may not match the fields",
    )


class Export:
    """出力"""

    NO_OVERWRITE = Msg(
        ja="元のファイルには上書きできません。別のフォルダを選んでください。",
        en="The original files cannot be overwritten. Select a different folder.",
    )
    # 1ファイルを出力できなかったときの行（墨消しの画面の結果と、コマンドラインの出力）
    FAILED = Msg(
        ja="✗ {name}：出力できませんでした。{error}",
        en="✗ {name}: could not be exported. {error}",
    )
    # 作業ログに書けなかったときの1行（墨消しの画面の出力の結果と、コマンドラインからの出力）と、作業ログの場所の行
    LOG_FAILED = Msg(
        ja="\u3000\u3000作業ログに書けませんでした（{error}）。{file} を開いているソフトがあれば閉じてください。",
        en="    Could not write to the work log ({error}). If a program has {file} open, close it.",
    )
    LOG_PATH = Msg(ja="作業ログ：{file}", en="Work log: {file}")
    # 出力できなかった理由（export.ExportError）
    INPUT_CHANGED = Msg(
        ja="開いた後に、入力ファイルが変わっています（大きさか更新日時が違います）。開き直して確かめてから出力してください。",
        en="The input file has changed since it was opened (its size or modification time is different). Open it again and check it before exporting.",
    )
    REPLACE_FAILED = Msg(
        ja="出力先の同じ名前のファイルを、ほかのソフトが開いている可能性があります（{error}）",
        en="Another program may have the file with the same name in the output folder open ({error})",
    )
    OUTPUT_FOLDER_FAILED = Msg(
        ja="出力先のフォルダを作れませんでした（{error}）: {folder}",
        en="Could not create the output folder ({error}): {folder}",
    )
    # 置き換えない形で、正式な名前にするときに同じ名前のファイルがあったとき
    OUTPUT_EXISTS = Msg(
        ja="出力先に同じ名前のファイルがあります（{name}）",
        en="A file with the same name exists in the output folder ({name})",
    )
    BOX_INVALID = Msg(
        ja="墨消しする範囲の大きさが正しくありません（{kind}）",
        en="Invalid size of a redaction area ({kind})",
    )
    COMPRESS_FAILED = Msg(
        ja="画像の圧縮に失敗しました", en="Could not compress the image"
    )
    # 出力の前の警告：表示していないページがあるとき
    UNVIEWED_HEAD = Msg(
        ja="次のファイルには、表示していないページがあります。",
        en="The following files have pages that you have not viewed.",
    )
    UNVIEWED_EXPLAIN = Msg(
        ja="表示していないページは、墨消しの範囲が確認されないまま出力されます。",
        en="Pages not viewed are exported without their redaction areas being checked.",
    )
    # 警告の説明のうち、そのページがどれかのファイルにあるときだけ出すもの
    UNVIEWED_REVIEW_EXPLAIN = Msg(
        ja="「⚠ 要確認」のページには、墨消しの範囲が欄に合っていないおそれがある欄か、様式を判別できずに墨消ししていない用紙があります。",
        en='"⚠ Review" pages have fields whose redaction areas may not match the fields, or sheets that are not redacted because their forms could not be identified.',
    )
    UNVIEWED_TURN_EXPLAIN = Msg(
        ja="「⚠ 向き」のページは、向きを自動で判定できず、確かめていません。",
        en='The orientation of "⚠ Orientation" pages could not be determined automatically and has not been checked.',
    )
    UNVIEWED_LABEL_EXPLAIN = Msg(
        ja="「{label}」のページは、墨消しする範囲がないまま出力されます。",
        en='"{label}" pages are exported without any redaction areas.',
    )
    # 警告の、ファイルごとの表示していないページの行
    UNVIEWED_PAGES = Msg(
        ja="\u3000\u3000表示していないページ：{pages}",
        en="    Pages not viewed: {pages}",
    )
    UNVIEWED_REVIEW_PAGES = Msg(
        ja="\u3000\u3000表示していない「⚠ 要確認」のページ：{pages}",
        en='    "⚠ Review" pages not viewed: {pages}',
    )
    UNVIEWED_TURN_PAGES = Msg(
        ja="\u3000\u3000表示していない「⚠ 向き」のページ：{pages}",
        en='    "⚠ Orientation" pages not viewed: {pages}',
    )
    UNVIEWED_LABEL_PAGES = Msg(
        ja="\u3000\u3000表示していない「{label}」のページ：{pages}",
        en='    "{label}" pages not viewed: {pages}',
    )
    UNVIEWED_QUESTION = Msg(
        ja="表示していないページを確かめずに出力しますか？",
        en="Export without checking the pages not viewed?",
    )
    # 出力先のパスが長すぎるとき（すべてのファイルがそうなら出力できない。一部なら、除いてよいかを尋ねる）
    TOO_LONG_REFUSAL = Msg(
        ja="出力先のパスが長すぎるため、出力できません。",
        en="The files cannot be exported, because the output paths are too long.",
    )
    TOO_LONG_QUESTION = Msg(
        ja="次のファイルは、出力先のパスが長すぎるため出力しません。ほかのファイルを出力しますか？",
        en="The following files are not exported because their output paths are too long. Export the other files?",
    )
    SHALLOW_FOLDER = Msg(
        ja="出力先のフォルダを浅い場所（ドライブのすぐ下など）にすると出力できます。",
        en="They can be exported if you choose an output folder near the top of the drive (for example, directly under the drive).",
    )
    # 出力の前の確認：処理できないページがあるファイルを除くこと
    SKIPPED_QUESTION = Msg(
        ja="次のファイルは、処理できないページがあるため出力しません。ほかのファイルを出力しますか？",
        en="The following files are not exported because they have pages that failed. Export the other files?",
    )
    SKIPPED_TIP = Msg(
        ja="処理できないページを削除すると、そのファイルも出力できます。",
        en="If you delete the pages that failed, those files can also be exported.",
    )
    OVERWRITE_QUESTION = Msg(
        ja="出力先に、同じ名前のファイルがすでにあります。上書きしますか？",
        en="Files with the same names already exist in the output folder. Overwrite them?",
    )
    # 出力の結果の、1ファイルの行と、その下の行
    RESULT_LINE = Msg(
        ja="{mark} {name} → {out}\u3000墨消しした範囲：{count}か所",
        en=(
            "{mark} {name} → {out}  {count} area redacted",
            "{mark} {name} → {out}  {count} areas redacted",
        ),
    )
    RESULT_DELETED_PAGES = Msg(
        ja="\u3000\u3000削除したページ：{pages}", en="    Deleted pages: {pages}"
    )
    RESULT_UNVIEWED_PAGES = Msg(
        ja="\u3000\u3000表示していないページ：{pages}（確かめずに出力しました）",
        en="    Pages not viewed: {pages} (exported without being checked)",
    )
    RESULT_NO_MASK_PAGES = Msg(
        ja="\u3000\u3000墨消しする範囲のないページ：{pages}",
        en="    Pages without redaction areas: {pages}",
    )
    RESULT_REVIEW_PAGES = Msg(
        ja="\u3000\u3000要確認のページ：{pages}（墨消しの範囲が欄に合っていないおそれがある欄か、様式を判別できずに墨消ししていない用紙があるページ）",
        en="    Pages to review: {pages} (pages with fields whose redaction areas may not match the fields, or with sheets that are not redacted because their forms could not be identified)",
    )
    # 出力の結果の、出力しなかったファイルの行
    ALL_DELETED = Msg(
        ja="{name}：全ページを削除したため、出力しませんでした。",
        en="{name}: not exported, because all pages were deleted.",
    )
    SKIPPED_RESULT = Msg(
        ja="✗ {name}：処理できないページがあるため、出力しませんでした。そのページを削除すると、出力できます。",
        en="✗ {name}: not exported, because it has pages that failed. If you delete those pages, it can be exported.",
    )
    TOO_LONG_RESULT = Msg(
        ja="✗ {name}：出力先のパスが長すぎるため、出力しませんでした。",
        en="✗ {name}: not exported, because the output path is too long.",
    )
    # 出力の結果の画面の、始めの行・終わりの行・フォルダを開くボタン。_WHAT は、開けなかったときのメッセージに入れる語句
    OUTPUT_FOLDER_LINE = Msg(ja="出力先：{folder}", en="Output folder: {folder}")
    CHECK_MARKED = Msg(
        ja="⚠ や ✗ の付いたファイルを確かめてください。",
        en='Check the files marked "⚠" or "✗".',
    )
    OPEN_OUTPUT_BUTTON = Msg(ja="出力先のフォルダを開く", en="Open output folder")
    OUTPUT_FOLDER_WHAT = Msg(ja="出力先のフォルダ", en="the output folder")
    OPEN_LOG_BUTTON = Msg(ja="作業ログのフォルダを開く", en="Open work log folder")
    LOG_FOLDER_WHAT = Msg(ja="作業ログのフォルダ", en="the work log folder")
    # 出力の進み具合（1ファイルの中のページ。画面では、前にファイルの番号と名前の行（PROGRESS_FILE。改行で終わる）を置く）
    PAGE_MASKING = Msg(ja="1ページ目を墨消ししています", en="Redacting page 1")
    PAGE_MASKED = Msg(
        ja="{number}ページ目を墨消ししました", en="Redacted page {number}"
    )
    FILE_EXPORTED = Msg(ja="出力しました", en="Exported")
    PROGRESS_FILE = Msg(
        ja="{index}／{total}ファイル目（{name}）\n",
        en="File {index}/{total} ({name})\n",
    )
    # 結果のダイアログで、フォルダを開けなかったとき（what は OUTPUT_FOLDER_WHAT か LOG_FOLDER_WHAT）
    FOLDER_OPEN_FAILED = Msg(
        ja="{what}を開けませんでした（{folder}）。共有フォルダにつながっているか確かめてください。",
        en="Could not open {what} ({folder}). Check that you are connected to the shared folder.",
    )
    # 出力の進み具合のダイアログと、出力先のフォルダを選ぶダイアログの題名
    EXPORTING = Msg(ja="出力しています…", en="Exporting…")
    PICK_FOLDER_TITLE = Msg(
        ja="墨消しPDFの出力先のフォルダを選ぶ",
        en="Select output folder for redacted PDFs",
    )


class Cli:
    """コマンドラインからの出力"""

    # 使い方と、引数の誤り（UsageError の文）
    HELP = Msg(
        ja="使い方：sumikeshi-cli.bat <入力のファイル・フォルダ> … --out <出力のフォルダ> [--depth <数> | --recursive] [--overwrite] [--forms <様式のフォルダ>] [--language ja|en]\nスキャンした帳票の PDF・画像を、画面を出さずに解析し、様式で決めた欄を墨消しした PDF（元の名前_redacted.pdf）を出力します。\n　　<入力のファイル・フォルダ>　PDF・画像のファイルか、フォルダ（フォルダは、直下の PDF・画像を開きます）\n　　--out <フォルダ>、-o <フォルダ>　出力先のフォルダ（あるフォルダを指定します）\n　　--depth <数>　フォルダのサブフォルダの中も、その深さまで開きます（0 は直下だけ、1 は1つ下のフォルダまで）。出力先には、フォルダからの相対パスのフォルダを作ります\n　　--recursive　フォルダのサブフォルダの中も、すべての深さまで開きます（--depth と一緒には使えません）\n　　--overwrite　出力先に同じ名前のファイルがあっても上書きします\n　　--forms <フォルダ>　使う様式のフォルダ（省くと、起動の画面で選んだ様式のフォルダ）\n　　--language ja|en　文の言語（省くと、画面と同じ言語）\n　　--help、-h　この使い方を出します\n確かめるべきページ（⚠ 要確認・⚠ 向き・様式不明・墨消しなし・✕ 処理できません）のあるファイルも出力し、そのページを知らせます。出力した後に、そのページを確かめてください。\n終了の番号：0 すべてのファイルを出力した、1 出力しなかったファイルがある、2 処理を始められなかった、3 途中で止めた",
        en="Usage: sumikeshi-cli.bat <input files or folders> ... --out <output folder> [--depth <number> | --recursive] [--overwrite] [--forms <forms folder>] [--language ja|en]\nAnalyzes scanned PDF and image files of documents without the screen, and exports PDFs in which the fields defined in the forms are redacted (original name_redacted.pdf).\n    <input files or folders>  PDF or image files, or folders (for a folder, the PDF and image files directly in it are opened)\n    --out <folder>, -o <folder>  Output folder (an existing folder)\n    --depth <number>  Also open the subfolders of the folders, down to this depth (0 is the folder only, 1 is down to 1 subfolder level). In the output folder, folders are created with the paths relative to the opened folders\n    --recursive  Also open the subfolders of the folders, at all depths (cannot be used with --depth)\n    --overwrite  Overwrite a file with the same name in the output folder\n    --forms <folder>  Forms folder to use (if omitted, the forms folder selected on the start screen)\n    --language ja|en  Language of the messages (if omitted, the same language as the screen)\n    --help, -h  Show this usage\nFiles with pages to check (⚠ Review, ⚠ Orientation, Unknown form, No redaction, ✕ Failed) are also exported, and those pages are listed. Check those pages after the export.\nExit codes: 0 all files were exported, 1 some files were not exported, 2 processing could not start, 3 stopped partway",
    )
    USAGE = Msg(
        ja="使い方を見るには --help を付けてください。", en="For usage, add --help."
    )
    NEED_INPUT = Msg(
        ja="入力のファイルかフォルダを指定してください。",
        en="Specify input files or folders.",
    )
    NEED_OUT = Msg(
        ja="出力先のフォルダを --out で指定してください。",
        en="Specify the output folder with --out.",
    )
    OUT_MISSING = Msg(
        ja="出力先のフォルダがありません：{folder}",
        en="The output folder does not exist: {folder}",
    )
    NEED_VALUE = Msg(
        ja="{option} の後に値を指定してください。", en="Specify a value after {option}."
    )
    BAD_LANGUAGE = Msg(
        ja="--language には ja か en を指定してください。",
        en="Specify ja or en for --language.",
    )
    BAD_DEPTH = Msg(
        ja="--depth には 0 以上の数を指定してください。",
        en="Specify a number of 0 or more for --depth.",
    )
    DEPTH_AND_RECURSIVE = Msg(
        ja="--depth と --recursive は、一緒には使えません。",
        en="--depth and --recursive cannot be used together.",
    )
    UNKNOWN_OPTION = Msg(ja="知らない引数です：{arg}", en="Unknown argument: {arg}")
    # 処理を始める前の文（name はツールの名前、pages は3桁ごとに区切ったページの数）
    START = Msg(
        ja="{name} {version}：{count}件のファイル（全{pages}ページ）を処理します。",
        en=(
            "{name} {version}: processing {count} file (total pages: {pages}).",
            "{name} {version}: processing {count} files (total pages: {pages}).",
        ),
    )
    FORMS_LINE = Msg(
        ja="様式のフォルダ：{folder}（使う様式 {count}件）",
        en=(
            "Forms folder: {folder} ({count} form in use)",
            "Forms folder: {folder} ({count} forms in use)",
        ),
    )
    NO_FORMS = Msg(
        ja="使う様式が1つもないため、どのファイルも処理しません（様式のフォルダ：{folder}）。",
        en="No files are processed because there are no forms to use (forms folder: {folder}).",
    )
    # ファイルごとの進み具合と結果（行の初めの空白は、日本語は全角、英語は半角）
    FILE_HEAD = Msg(
        ja="[{index}／{total}] {name}（{count}ページ）",
        en=(
            "[{index}/{total}] {name} ({count} page)",
            "[{index}/{total}] {name} ({count} pages)",
        ),
    )
    ANALYZED = Msg(
        ja="　　{number}ページ目を解析しました（{done}／{pages}）",
        en="    Analyzed page {number} ({done}/{pages})",
    )
    NOT_ANALYZED = Msg(
        ja="　　{number}ページ目は処理できません（{done}／{pages}）",
        en="    Page {number} failed ({done}/{pages})",
    )
    EXPORTED = Msg(
        ja="　　✓ {out}　墨消しした範囲：{count}か所",
        en=(
            "    ✓ {out}  {count} area redacted",
            "    ✓ {out}  {count} areas redacted",
        ),
    )
    CHECK_HEAD = Msg(ja="　　確かめるべきページ：", en="    Pages to check:")
    CHECK_LINE = Msg(ja="　　　　{label}：{pages}", en="        {label}: {pages}")
    FAILED_LINE = Msg(
        ja="　　　　{label}（墨消しせずに出力しました）：{pages}",
        en="        {label} (exported without redaction): {pages}",
    )
    PAGE_FAILED_REASON = Msg(
        ja="　　　　　　{number}ページ目：{error}",
        en="            Page {number}: {error}",
    )
    PROGRESS = Msg(ja="　　{message}", en="    {message}")
    # 出力しなかったファイルと、その理由
    NOT_EXPORTED = Msg(
        ja="　　✗ {name}：出力しませんでした。{reason}",
        en="    ✗ {name}: Not exported. {reason}",
    )
    CRASHED_PAGES = Msg(
        ja="{pages}ページ目の解析で、解析のプロセスが途中で終了しました。",
        en="Pages on which the analysis process ended unexpectedly: {pages}.",
    )
    EXISTS = Msg(
        ja="出力先に同じ名前のファイルがあります（{out}）。上書きするときは --overwrite を付けてください。",
        en="A file with the same name exists in the output folder ({out}). To overwrite it, add --overwrite.",
    )
    # 出力しなかった理由（出力先のパスが長すぎる）
    TOO_LONG = Msg(
        ja="出力先のパスが長すぎます（{out}）。出力先のフォルダを浅い場所（ドライブのすぐ下など）にすると出力できます。",
        en="The output path is too long ({out}). It can be exported if you choose an output folder near the top of the drive (for example, directly under the drive).",
    )
    # 終わりの文
    SUMMARY = Msg(
        ja="出力したファイル：{done}件、出力しなかったファイル：{failed}件、確かめるべきページのあるファイル：{check}件",
        en="Exported files: {done}, files not exported: {failed}, files with pages to check: {check}",
    )
    STOPPED = Msg(
        ja="途中で止めました。残りの{count}件のファイルは処理していません。",
        en=(
            "Stopped. The remaining {count} file was not processed.",
            "Stopped. The remaining {count} files were not processed.",
        ),
    )


class Install:
    """導入のときに動く処理（サンプルの様式を入れる・止められた部品を確かめる）の文"""

    # 導入のときに、サンプルの様式を入れるかを尋ねる文と、その結果（forminstall）
    SAMPLES_QUESTION = Msg(
        ja="様式のフォルダ（{folder}）に様式がありません。サンプルとして、国税庁の様式（{names}）を入れますか？ 入れるときは Y、入れないときは N を入力して Enter を押してください（何も入力せずに Enter を押すと入れます）。[Y/n]",
        en="The forms folder ({folder}) has no forms. Add the National Tax Agency forms ({names}) as samples? Type Y to add them or N not to add them, and then press Enter (press Enter without typing anything to add them). [Y/n]",
    )
    SAMPLES_ADDED = Msg(
        ja="様式のフォルダ（{folder}）に、サンプルの様式を入れました：{names}",
        en="Added the sample forms to the forms folder ({folder}): {names}",
    )
    SAMPLES_NOT_ADDED = Msg(
        ja="サンプルの様式は入れませんでした。あとで入れるときは、様式のフォルダに様式がない状態で、起動の画面の「サンプルの様式を入れる」を押してください。",
        en='The sample forms were not added. To add them later, click "Add sample forms" on the start screen while the forms folder has no forms.',
    )
    HAS_FORMS = Msg(
        ja="様式のフォルダ（{folder}）に様式があるため、サンプルの様式は入れません。",
        en="The sample forms are not added because the forms folder ({folder}) already has forms.",
    )
    FORMS_APPEARED = Msg(
        ja="尋ねているあいだに様式のフォルダ（{folder}）に様式が保存されたため、サンプルの様式は入れませんでした。",
        en="The sample forms were not added because forms were saved to the forms folder ({folder}) while you were being asked.",
    )
    UNREACHABLE_CHOSEN = Msg(
        ja="起動の画面で選んだ様式のフォルダ（{folder}）に届かないため、サンプルの様式は入れませんでした（{error}）。インストールは続けます。そのフォルダにつながる状態で様式がなければ、起動の画面の「サンプルの様式を入れる」で入れられます。",
        en='The sample forms were not added because the forms folder selected on the start screen ({folder}) could not be reached ({error}). Setup continues. When the folder can be reached and has no forms, you can add them with "Add sample forms" on the start screen.',
    )
    UNREACHABLE_DEFAULT = Msg(
        ja="既定の様式のフォルダ（{folder}）を読めないため、サンプルの様式は入れませんでした（{error}）。インストールは続けます。",
        en="The sample forms were not added because the default forms folder ({folder}) could not be read ({error}). Setup continues.",
    )
    SAMPLES_FAILED = Msg(
        ja="サンプルの様式を入れられませんでした（{error}）。途中まで入れた様式は削除しました。インストールは続けます。",
        en="Could not add the sample forms ({error}). The forms that had been added were deleted. Setup continues.",
    )
    BAD_ARGUMENTS = Msg(
        ja="引数（{arguments}）が決まりに合わないため、サンプルの様式は入れませんでした。--samples は y か n にしてください。",
        en="The sample forms were not added because the arguments ({arguments}) are not valid. Use y or n for --samples.",
    )
    # 導入のときに、アプリケーション制御に止められた部品を確かめる文（nativecheck）。PART_LABEL は部品の名前
    PART_LABEL = Msg(ja="{library}：{file}", en="{library}: {file}")
    USED_BLOCKED = Msg(
        ja="Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、ツールが使う次の部品を止めました。このままでは、ツールは起動しないか、途中で止まります。",
        en="Windows Smart App Control (or your organization's application control) blocked the following components that the tool uses. As it is, the tool will not start or will stop partway.",
    )
    # 部品が止められて中止したときに、前の導入があれば、USED_BLOCKED の後に足す文
    PREVIOUS_KEPT = Msg(
        ja="前のインストールは、そのままです。",
        en="The previous installation is unchanged.",
    )
    # 上限まで読み込み直しても止められたときに、USED_BLOCKED（と PREVIOUS_KEPT）の後に足す文
    RETRY_LATER = Msg(
        ja="しばらく待ってから install.bat をもう一度実行すると、インストールできることがあります。",
        en="If you wait a while and run install.bat again, setup may succeed.",
    )
    TELL = Msg(
        ja="この画面のスクリーンショットを撮っておくと、原因の調査に役立つ場合があります。",
        en="A screenshot of this window may help investigate the cause.",
    )
    NOT_WINDOWS = Msg(
        ja="Windows ではないため、確かめません",
        en="Not checked, because this is not Windows",
    )
    ALL_LOADED = Msg(
        ja="ツールの部品は、すべて読み込めました。",
        en="All components of the tool could be loaded.",
    )
    # 止められた部品を読み込み直して、すべて読み込めたとき（count は読み込み直した回数、seconds は確認にかかった秒数
    # （ABOUT_SECONDS））
    LOADED_AFTER_RETRY = Msg(
        ja="止められた部品を{count}回読み込み直して、ツールの部品をすべて読み込めました（{seconds}）。",
        en=(
            "All components of the tool were loaded after {count} retry ({seconds}).",
            "All components of the tool were loaded after {count} retries ({seconds}).",
        ),
    )
    ABOUT_SECONDS = Msg(
        ja="約{count}秒", en=("about {count} second", "about {count} seconds")
    )
    # 起動の準備がアプリケーション制御に止められたときの文（name は止められた部品）
    POLICY_NAMED = Msg(
        ja="Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、ツールの部品（{name}）を止めました。配布用パッケージの ZIP を展開して install.bat を実行すると、止められた部品の名前が出ます。",
        en="Windows Smart App Control (or your organization's application control) blocked a component of the tool ({name}). Extract the ZIP of the package and run install.bat to see the names of the blocked components.",
    )
    POLICY = Msg(
        ja="Windows のスマート アプリ コントロール（または会社のアプリケーション制御）が、ツールの部品を止めました。配布用パッケージの ZIP を展開して install.bat を実行すると、止められた部品の名前が出ます。",
        en="Windows Smart App Control (or your organization's application control) blocked a component of the tool. Extract the ZIP of the package and run install.bat to see the names of the blocked components.",
    )


class Start:
    """起動の画面"""

    # 前回、閉じる操作をせずに終わったときに、起動のときに出す文（path は異常終了の記録）
    ABNORMAL_EXIT = Msg(
        ja="前回の起動で、ツールが閉じる操作をしないまま終わりました（ウィンドウが急に消えた場合など）。\n記録：{path}\nこの記録は、原因の調査に役立つ場合があります。",
        en="The last time the tool was started, it ended without being closed (for example, the window suddenly disappeared).\nLog: {path}\nThis record may help investigate the cause.",
    )
    # 墨消しのまとまりの題名と説明、ドラッグで開けることの説明
    REDACT_TITLE = Msg(ja="帳票を墨消しする", en="Redact documents")
    REDACT_NOTE = Msg(
        ja="スキャンした帳票の PDF・画像を開き、様式で決めた欄を墨消しします。",
        en="Open scanned PDF or image files of documents, and redact the fields defined in the forms.",
    )
    DROP_NOTE = Msg(
        ja="PDF・画像のファイルやフォルダを、この画面にドラッグしても開けます",
        en="You can also open PDF and image files or folders by dragging them onto this window",
    )
    # 様式のフォルダを読み書きしているあいだに閉じようとしたとき
    BUSY_CLOSE = Msg(
        ja="様式のフォルダを読み書きしています。終わってから閉じてください。",
        en="The forms folder is being read or written. Close the window after it finishes.",
    )
    # 様式の編集の画面を開いているときに、ほかから届いたファイル
    OPEN_IN_REVIEW = Msg(
        ja="ファイルは墨消しの画面で開いてください。様式の編集の画面を閉じてから、起動の画面の「ファイルを開く」で開くか、起動の画面にドラッグしてください。",
        en='Open files on the redaction screen. Close the forms screen, and then open the files with "Open files" on the start screen, or drag them onto the start screen.',
    )


class Forms:
    """様式の操作"""

    # 様式の保存・削除などはできたが、その後の処理でできなかったことがあるとき（起動の画面と、導入のときに様式を
    # 入れる処理）。この後に、できなかったことを箇条で並べる
    DONE_BUT = Msg(
        ja="{done}。ただし、次のことができませんでした。",
        en="{done}. However, the following could not be done:",
    )
    # 「題名での判別」のまとまりの見出し
    WORDS_HEADING = Msg(
        ja="題名に次の語があれば、この様式と判別します",
        en="If the title contains the following words, the page is identified as this form",
    )
    EXCLUDES_HEADING = Msg(
        ja="ただし、題名に次の語があれば、この様式と判別しません",
        en="However, if the title contains the following words, the page is not identified as this form",
    )
    # 様式のフォルダの出どころ（formstore.ORIGIN_USER・ORIGIN_DEFAULT）と、様式のフォルダのラベル
    ORIGIN_USER = Msg(ja="選んだフォルダ", en="selected folder")
    ORIGIN_DEFAULT = Msg(ja="既定の場所", en="default location")
    FOLDER_LABEL = Msg(
        ja="様式のフォルダ：{path}（{origin}）", en="Forms folder: {path} ({origin})"
    )
    # 様式の一覧の状態のラベルと、行の文
    LOAD_FAILED = Msg(
        ja="様式を読めませんでした。{error}", en="Could not read the forms. {error}"
    )
    # 様式を読めないため、ファイルを開かないときの文（起動の画面の一覧の下・墨消しの画面・コマンドライン）
    FOLDER_UNREADABLE = Msg(
        ja="様式のフォルダを読めないため、ファイルを開けません。\n{folder}\n共有フォルダにつながっているか確かめてください。様式のフォルダは、起動の画面の「変更」で選び直せます。",
        en='Files cannot be opened because the forms folder cannot be read.\n{folder}\nCheck that you are connected to the shared folder. You can select the forms folder again with "Change" on the start screen.',
    )
    LOAD_BLOCKED = Msg(
        ja="様式を読めないため、ファイルを開けません。\n{error}",
        en="Files cannot be opened because the forms cannot be read.\n{error}",
    )
    BLOCKED_HEAD = Msg(
        ja="次の様式を読めないため、ファイルを開けません。",
        en="Files cannot be opened because the following forms cannot be read.",
    )
    BLOCKED_PROBLEM = Msg(
        ja="{name}（{file}）：{reason}", en="{name} ({file}): {reason}"
    )
    BLOCKED_FOLDER = Msg(ja="様式のフォルダ：{folder}", en="Forms folder: {folder}")
    BLOCKED_HINT = Msg(
        ja="起動の画面で「様式を編集」を押し、その様式を削除してください（様式のファイルの誤りを修正してもかまいません）。起動の画面で、その様式の「使う」のチェックを外しても、ファイルを開けます。",
        en='On the start screen, click "Edit forms" and delete those forms (you may also fix the errors in the form files). You can also open files by unchecking "Use" for those forms on the start screen.',
    )
    # 新しいバージョンのツールで保存された様式を、様式の一覧で選んだとき
    NEWER_FORM = Msg(
        ja="新しいバージョンのツールで保存された様式です。編集するには、ツールを新しいバージョンに更新してください。",
        en="This form was saved with a newer version of the tool. To edit it, update the tool to the newer version.",
    )
    # 保存の直前に読み直した版が、ほかの人の保存で変わっていたとき（読めなければ、保存した人と日時を出さない）
    CONFLICT_CHANGED = Msg(
        ja="この様式のファイルが、ほかの人によって変えられています。上書きしますか？",
        en="The file of this form has been changed by another user. Overwrite it?",
    )
    CONFLICT_SAVED = Msg(
        ja="{user}さんが（{when}）に保存しています。上書きしますか？",
        en="{user} saved this form ({when}). Overwrite it?",
    )
    UNREADABLE_STATUS = Msg(
        ja="✕ 読めません（{reason}）", en="✕ Cannot read ({reason})"
    )
    OFF_STATUS = Msg(ja="✕ この PC では使わない", en="✕ Not used on this PC")
    NEWER_STATUS = Msg(
        ja="✓ 使える（新しいバージョンで保存。このバージョンでは編集できません）",
        en="✓ Usable (saved with a newer version; cannot be edited with this version)",
    )
    OK_STATUS = Msg(ja="✓ 問題なし", en="✓ OK")
    SAVED_BY = Msg(ja="{when} {user} が保存", en="Saved by {user} on {when}")
    REVISION = Msg(ja="第{revision}版", en="Revision {revision}")
    # 起動の画面の一覧の下の文
    NO_FORMS = Msg(
        ja="様式のフォルダに様式がありません。このままファイルを開くと、どのページも「様式不明」になり、墨消しする欄が自動では決まりません。「サンプルの様式を入れる」で、国税庁の様式を入れられます。ほかの帳票は、「様式を編集」の「新しい様式を登録」で登録できます。",
        en='The forms folder has no forms. If you open files now, every page becomes "Unknown form", and the fields to redact are not set automatically. You can add the NTA forms with "Add sample forms". You can register other documents with "Register new form" in "Edit forms".',
    )
    SUMMARY = Msg(
        ja="{count}件のうち{used}件を使います。",
        en=("Using {used} of {count} form.", "Using {used} of {count} forms."),
    )
    TIME_NOTE = Msg(
        ja="使う様式が多いほど、解析に時間がかかります。",
        en="The more forms you use, the longer the analysis takes.",
    )
    SUMMARY_NOTE = Msg(
        ja="「使う」のチェックを外した様式の帳票は、この PC では自動で墨消しされません。",
        en='Documents of forms with "Use" unchecked are not redacted automatically on this PC.',
    )
    # 起動の準備の状態のラベル
    READY = Msg(ja="✓ 準備ができました", en="✓ Ready")
    # サンプルの様式を入れる（起動の画面）
    ADD_SAMPLES = Msg(ja="サンプルの様式を入れる", en="Add sample forms")
    SAMPLES_QUESTION = Msg(
        ja="様式のフォルダ（{folder}）に様式がありません。サンプルとして、次の国税庁の様式を入れますか？",
        en="The forms folder ({folder}) has no forms. Add the following National Tax Agency forms as samples?",
    )
    SAMPLES_ADDING = Msg(
        ja="サンプルの様式を入れています…", en="Adding the sample forms…"
    )
    SAMPLES_FAILED = Msg(
        ja="サンプルの様式を入れられませんでした。途中まで入れた様式は削除しました。",
        en="Could not add the sample forms. The forms that had been added were deleted.",
    )
    # できなかったことがあるときだけ、DONE_BUT の {done} に入れて出す。DONE_BUT が句点を付けるので、終わりに付けない
    SAMPLES_ADDED = Msg(
        ja="様式のフォルダ（{folder}）に、サンプルの様式を入れました",
        en="Added the sample forms to the forms folder ({folder})",
    )
    # すべてのユーザー向けの導入を起動したときに、この利用者の自分だけの導入もあるときのお知らせ
    MIXED_NOTICE = Msg(
        ja="このアカウントには、自分だけの墨消しスタジオもあります（{folder}）。",
        en="Sumikeshi Studio is also installed just for this account ({folder}).",
    )
    MIXED_INFO = Msg(
        ja="すべてのユーザー向けのものと2つあると、どちらで起動したかで、使うバージョンが違うことがあります。使わないほうを、「インストールされているアプリ」からアンインストールしてください。",
        en='With two installations, the version you use can differ depending on which one you start. Uninstall the one you do not use from "Installed apps".',
    )
    # 起動の画面で様式のフォルダを替えたとき
    COPYING = Msg(ja="様式をコピーしています…", en="Copying the forms…")
    COPY_FAILED = Msg(
        ja="様式をコピーできませんでした。様式のフォルダは前のフォルダのままです。原因を取り除いてから、もう一度お試しください。",
        en="Could not copy the forms. The forms folder is still the previous folder. Remove the cause, and then try again.",
    )
    COPY_QUESTION = Msg(
        ja="前のフォルダの様式を、選んだフォルダにコピーしますか？",
        en="Copy the forms in the previous folder to the selected folder?",
    )
    COPY_INFO = Msg(
        ja="選んだフォルダ（{new}）には様式がありません。前のフォルダ（{old}）の様式{count}件をコピーできます。前のフォルダの様式は消えません。",
        en=(
            "The selected folder ({new}) has no forms. You can copy the {count} form in the previous folder ({old}). The form in the previous folder is not deleted.",
            "The selected folder ({new}) has no forms. You can copy the {count} forms in the previous folder ({old}). The forms in the previous folder are not deleted.",
        ),
    )
    COPY = Msg(ja="コピーする", en="Copy")
    DONT_COPY = Msg(ja="コピーしない", en="Don't copy")
    DONT_CHANGE = Msg(ja="変更しない", en="Keep current folder")
    # 「既定の場所に戻す」の確認のメッセージ
    RESET_QUESTION = Msg(
        ja="様式のフォルダを既定の場所に戻しますか？",
        en="Use the default location for the forms folder?",
    )
    RESET_COPY_INFO = Msg(
        ja="既定の場所（{default}）には様式がありません。今のフォルダ（{current}）の様式{count}件を、既定の場所にコピーできます。今のフォルダの様式は消えません。",
        en=(
            "The default location ({default}) has no forms. You can copy the {count} form in the current folder ({current}) to the default location. The form in the current folder is not deleted.",
            "The default location ({default}) has no forms. You can copy the {count} forms in the current folder ({current}) to the default location. The forms in the current folder are not deleted.",
        ),
    )
    COPY_BACK = Msg(ja="コピーして戻す", en="Copy and use default")
    RESET_WITHOUT_COPY = Msg(ja="コピーせずに戻す", en="Use default without copying")
    DONT_RESET = Msg(ja="戻さない", en="Keep current folder")
    RESET_USE_INFO = Msg(
        ja="既定の場所（{default}）の様式{count}件を使います。今のフォルダ（{current}）の様式は消えませんが、この PC では使わなくなります。",
        en=(
            "The {count} form in the default location ({default}) will be used. The forms in the current folder ({current}) are not deleted, but they will no longer be used on this PC.",
            "The {count} forms in the default location ({default}) will be used. The forms in the current folder ({current}) are not deleted, but they will no longer be used on this PC.",
        ),
    )
    RESET_INFO = Msg(
        ja="既定の場所：{default}。今のフォルダ（{current}）の様式は消えませんが、この PC では使わなくなります。",
        en="Default location: {default}. The forms in the current folder ({current}) are not deleted, but they will no longer be used on this PC.",
    )
    SWITCHED = Msg(
        ja="選んだフォルダの様式を使います。",
        en="The forms in the selected folder will be used.",
    )
    SWITCHED_INFO = Msg(
        ja="選んだフォルダ（{new}）には様式が{count}件あります。前のフォルダ（{old}）の様式は消えませんが、この PC では使わなくなります。",
        en=(
            "The selected folder ({new}) has {count} form. The forms in the previous folder ({old}) are not deleted, but they will no longer be used on this PC.",
            "The selected folder ({new}) has {count} forms. The forms in the previous folder ({old}) are not deleted, but they will no longer be used on this PC.",
        ),
    )
    # 様式の編集の画面の下の文
    PICK_ANALYZING = Msg(
        ja="ページを解析しています（向きと傾きを直しています）…",
        en="Analyzing the page (correcting orientation and skew)…",
    )
    PICK_REGISTER = Msg(
        ja="様式にするページを選び、「このページを使う」を押してください",
        en='Select the page to use for the form and click "Use this page"',
    )
    PICK_REPLACE = Msg(
        ja="新しい用紙にするページを選び、「このページを使う」を押してください",
        en='Select the page to use as the new sample image and click "Use this page"',
    )
    # 登録・置き換えで選んだページが、ほかの様式の見本に類似していたとき
    SIMILAR = Msg(
        ja="選んだページは、登録済みの様式『{name}』の見本に類似しています。",
        en='The selected page is similar to the sample image of the registered form "{name}".',
    )
    SIMILAR_OTHERS = Msg(
        ja="様式{names}の見本にも類似しています。",
        en=(
            "It is also similar to the sample image of the form {names}.",
            "It is also similar to the sample images of the forms {names}.",
        ),
    )
    REPLACE_SIMILAR = Msg(
        ja="選んだページは、置き換える様式『{name}』よりも、様式『{other}』の見本に類似しています。置き換える様式が『{name}』で正しいか確かめてください。",
        en='The selected page is more similar to the sample image of the form "{other}" than to the form being replaced, "{name}". Check that "{name}" is the right form to replace.',
    )
    # 保存の直前に、類似した様式と題名で見分けられないとき
    UNCLEAR_SAME = Msg(
        ja="この様式の見本は、様式『{name}』の見本に類似していて、2つの見本の題名からは見分けられませんでした。同じ帳票なら、新しく登録せずに、様式『{name}』を編集してください。",
        en='The sample image of this form is similar to the sample image of the form "{name}", and the two cannot be told apart by their titles. If they are the same document, edit the form "{name}" instead of registering a new one.',
    )
    UNCLEAR = Msg(
        ja="この様式の見本は、様式『{name}』の見本に類似しています。類似した様式どうしは、題名でどちらの様式かを決めます。「{heading}」の欄に、年分と帳票の名前をスペースで区切った1行（案：{line}）を入れてください。",
        en='The sample image of this form is similar to the sample image of the form "{name}". Similar forms are told apart by their titles. In the "{heading}" box, enter one line with the year and the document name separated by a space (suggestion: {line}).',
    )
    UNCLEAR_DELETE = Msg(
        ja="{rows}の行は、『{name}』の見本の題名にもあるので消してください。",
        en='Delete the lines {rows}, because they also appear in the title of the sample image of "{name}".',
    )
    SAVE_QUESTION = Msg(ja="保存しますか？", en="Save anyway?")
    # 範囲を描く画面で、保存できない理由
    NAME_EMPTY = Msg(ja="様式の名前を入れてください。", en="Enter a name for the form.")
    NAME_RESERVED = Msg(
        ja="「{name}」は様式の名前に使えません。",
        en='"{name}" cannot be used as a form name.',
    )
    NAME_CONTROL = Msg(
        ja="様式の名前に使えない文字（制御文字）があります。",
        en="The form name contains characters that cannot be used (control characters).",
    )
    NAME_TAKEN = Msg(
        ja="「{name}」という名前の様式がすでにあります。別の名前にしてください。",
        en='A form named "{name}" already exists. Use a different name.',
    )
    NO_FIELDS = Msg(
        ja="墨消しする範囲を1つ以上描いてください。",
        en="Draw at least one redaction area.",
    )
    # 保存の前の確認で、見本の画像と元の画像を位置合わせできなかったとき
    NOT_ALIGNED_SIZE = Msg(
        ja="この画像では、元の画像と位置合わせした大きさが合いません（元の画像と整合した特徴点：{inliers}点）。保存しません。消す範囲を狭くするか、別のページから登録してください。",
        en="When this image is aligned with the original image, the sizes do not match ({inliers} feature points matched the original image). The form is not saved. Make the erase areas smaller, or register the form from another page.",
    )
    NOT_ALIGNED = Msg(
        ja="この画像では位置合わせの手がかりが足りません（元の画像と整合した特徴点：{inliers}点。{needed}点以上が要ります）。保存しません。消す範囲を狭くするか、別のページから登録してください。",
        en="This image does not have enough features for alignment ({inliers} feature points matched the original image; {needed} or more are needed). The form is not saved. Make the erase areas smaller, or register the form from another page.",
    )
    # 登録で、罫線の一致度の下限の初めの値を、ほかの様式の罫線と比べて求められなかったときの、範囲を描く画面の状態の行（limit は小数2桁）
    LIMIT_NOT_COMPARED = Msg(
        ja="ほかの様式の罫線と比べられなかったので、罫線の一致度の下限を {limit} にしています",
        en="The ruled lines could not be compared with other forms, so the minimum line match is set to {limit}.",
    )
    # 登録・置き換えで範囲を描く画面を開く前に、続けるかを尋ねる文の最後（警告がなくても出す）
    REGISTER_QUESTION = Msg(
        ja="見本の画像は、墨消しする範囲の外がそのまま様式のフォルダに保存されます。記入のない帳票のスキャンから登録してください。\n登録を続けますか？",
        en="Everything outside the redaction areas of the sample image is saved as is in the forms folder. Register the form from a scan of a document without entries.\nContinue registering?",
    )
    REPLACE_QUESTION = Msg(
        ja="見本の画像は、墨消しする範囲の外がそのまま様式のフォルダに保存されます。記入のない帳票のスキャンに置き換えてください。\n置き換えを続けますか？",
        en="Everything outside the redaction areas of the sample image is saved as is in the forms folder. Replace it with a scan of a document without entries.\nContinue replacing?",
    )
    # 登録・置き換え・保存の前に確かめてもらう警告
    WRITTEN = Msg(
        ja="範囲{names}に記入があるようです。",
        en="The areas {names} seem to have entries.",
    )
    DISTORTED = Msg(
        ja="このページは、用紙が歪んで写っているようです。歪んだ画像を見本にすると、スキャンしたページで範囲が欄からずれることがあります。",
        en="The paper on this page appears to be distorted in the image. If a distorted image is used as the sample image, the areas may be off the fields on scanned pages.",
    )
    LOW_DPI = Msg(
        ja="元のページの解像度は {dpi}dpi です。見本には {min_dpi}dpi 以上のスキャンを使ってください。",
        en="The resolution of the original page is {dpi} dpi. Use a scan of {min_dpi} dpi or higher for the sample image.",
    )
    FEW_POINTS = Msg(
        ja="この様式は、文字や線が少なく、位置合わせの手がかりが少ないようです（{inliers}点）。スキャンの状態によっては、様式不明になることがあります。",
        en='This form has little text and few lines, so there seem to be few cues for alignment ({inliers} points). Depending on the condition of the scan, pages may become "Unknown form".',
    )
    # 保存の直前に読み直した版が、編集を始めたときと違うとき（様式が外されていた）
    REMOVED_QUESTION = Msg(
        ja="この様式は、ほかの人が様式のフォルダから外しています（削除の操作など）。保存し直しますか？",
        en="Another user has removed this form from the forms folder (for example, by deleting it). Save it again?",
    )

    # 様式のフォルダを確かめているあいだ（起動の画面の一覧の下と、範囲を描く画面の状態の行）
    CHECKING = Msg(
        ja="様式のフォルダを確かめています…", en="Checking the forms folder…"
    )
    # 起動の画面：「使う」のチェックを外すときの確認と、まだファイルを開けないときの文（reason は一覧の下の文）
    UNUSE_QUESTION = Msg(ja="「使う」のチェックを外しますか？", en='Uncheck "Use"?')
    UNUSE_INFO = Msg(
        ja="「{name}」のチェックを外すと、この PC では、その帳票のページの欄が自動で墨消しされなくなります。その帳票のページは「様式不明」になり、「⚠ 要確認」が付きます。",
        en='If you uncheck "{name}", the fields on pages of that document will no longer be redacted automatically on this PC. Those pages will become "Unknown form" and be marked "⚠ Review".',
    )
    NOT_READY = Msg(
        ja="まだファイルを開けません。{reason}",
        en="Files cannot be opened yet. {reason}",
    )
    # 様式の一覧：版の列の説明、様式のフォルダを読めていないときの文、削除
    SAVED_WITH = Msg(ja="保存したツール：{version}", en="Saved with: {version}")
    LIST_READING = Msg(
        ja="様式のフォルダを読んでいます。", en="Reading the forms folder."
    )
    NO_FOLDER = Msg(ja="様式のフォルダがありません。", en="There is no forms folder.")
    DELETE_QUESTION = Msg(
        ja="様式「{name}」を削除しますか？\n様式のファイルは、様式のフォルダの「history」に移します。様式のフォルダを使う全員の PC で、この様式を使わなくなります。",
        en='Delete the form "{name}"?\nThe form files will be moved to "history" in the forms folder. The form will no longer be used on any PC that uses the forms folder.',
    )
    DELETE_FAILED = Msg(
        ja="削除できませんでした。{error}", en="Could not delete the form. {error}"
    )
    DELETED = Msg(ja="削除しました", en="Deleted the form")
    TEMPLATE_FAILED = Msg(
        ja="見本の画像を読めません。{error}", en="Cannot read the sample image. {error}"
    )
    # 保存の前に、見本の画像を PNG にできなかったとき（formcheck.TemplateError）
    TEMPLATE_PNG_FAILED = Msg(
        ja="見本の画像を PNG にできませんでした",
        en="Could not convert the sample image to PNG",
    )
    # 保存で、見本の画像の名前を決められなかったとき（formsave.SaveError）
    IMAGE_NAME_FAILED = Msg(
        ja="見本の画像の名前を決められませんでした（{name} など）",
        en="Could not decide the file name of the sample image ({name}, etc.)",
    )
    # 様式の保存・削除の後の処理でできなかったこと（error は例外の型の名前と文）
    HISTORY_MOVE_FAILED = Msg(
        ja="前の版を「history」に移せませんでした（{error}）",
        en='Could not move the previous revision to "history" ({error})',
    )
    IMAGE_HISTORY_FAILED = Msg(
        ja="見本の画像を「history」に移せませんでした（{error}）",
        en='Could not move the sample image to "history" ({error})',
    )
    CHANGE_LOG_FAILED = Msg(
        ja="様式の変更の記録（changes.csv）に書けませんでした（{error}）",
        en="Could not write to the form change log (changes.csv) ({error})",
    )
    # 用紙の置き換えで、今の範囲を新しいページに移したか（範囲を描く画面の状態の行の初めの値）
    MOVED = Msg(
        ja="今の見本と位置合わせできたので、今の範囲を新しいページの上に移しました。位置を確かめてください。",
        en="The new page was aligned with the current sample image, so the current areas were moved onto the new page. Check their positions.",
    )
    FRAMES_LOST = Msg(
        ja="新しいページで、次の範囲の枠の線が見つかりませんでした：{names}。「枠の線」の列を確かめてください。",
        en=(
            'The frame lines of the following area could not be found on the new page: {names}. Check the "Frame lines" column.',
            'The frame lines of the following areas could not be found on the new page: {names}. Check the "Frame lines" column.',
        ),
    )
    NOT_MOVED = Msg(
        ja="今の見本と位置合わせできなかったので、今の範囲の座標をそのまま置きました。範囲の位置を確かめ、ずれていれば動かしてください。",
        en="The new page could not be aligned with the current sample image, so the current areas were placed at the same coordinates. Check the positions of the areas, and move them if they are off.",
    )
    NOT_MOVED_REASON = Msg(ja="（{error}）", en=" ({error})")
    # 様式の画面：用紙をどこから開くかの問い、ファイルを選ぶダイアログの題名、類似した様式を開くボタン、用紙の名前
    SOURCE_QUESTION = Msg(
        ja="様式にする用紙を、どこから開きますか？",
        en="Where do you want to open the sheet for the form from?",
    )
    REPLACE_SOURCE_QUESTION = Msg(
        ja="新しい用紙を、どこから開きますか？",
        en="Where do you want to open the new sheet from?",
    )
    PICK_TITLE = Msg(
        ja="様式にする用紙の PDF・画像を選んでください",
        en="Select a PDF or image of the sheet for the form",
    )
    REPLACE_PICK_TITLE = Msg(
        ja="新しい用紙の PDF・画像を選んでください",
        en="Select a PDF or image of the new sheet",
    )
    OPEN_SIMILAR = Msg(ja="様式『{name}』を開く", en='Open the form "{name}"')
    CLIPBOARD_LABEL = Msg(
        ja="クリップボードの画像（{width}×{height}画素）",
        en="Clipboard image ({width}×{height} pixels)",
    )
    SOURCE_LABEL = Msg(ja="用紙：{name}", en="Sheet: {name}")
    # 用紙のページを解析できなかったとき（メッセージと、ページの表示の欄）
    ANALYSIS_FAILED = Msg(
        ja="このページを解析できませんでした。{error}",
        en="This page could not be analyzed. {error}",
    )
    ANALYSIS_FAILED_LINES = Msg(
        ja="このページを解析できませんでした。\n{error}",
        en="This page could not be analyzed.\n{error}",
    )
    # 範囲を描く画面の題名
    REGISTER_TITLE = Msg(ja="様式を登録", en="Register form")
    EDIT_TITLE = Msg(ja="様式の編集：{name}", en="Edit form: {name}")
    REPLACE_TITLE = Msg(
        ja="様式の編集：{name}（新しい用紙への置き換え）",
        en="Edit form: {name} (replacing the sample image)",
    )
    # 描いた範囲の名前の初めの値と、範囲の表の種類（墨消しする範囲の種類は Common.MASK）
    RANGE_NAME = Msg(ja="範囲{number}", en="Area {number}")
    ERASE_RANGE_NAME = Msg(ja="消す範囲{number}", en="Erase area {number}")
    ERASE_KIND = Msg(ja="見本から消す", en="Erase")
    # 範囲を描く画面の、題名の読み取り・保存の前の確認・保存の結果
    TITLE_FAILED_REASON = Msg(
        ja="題名を読めませんでした。{error}", en="Could not read the title. {error}"
    )
    TITLE_READ = Msg(
        ja="読めた題名を、「{heading}」の欄の最後の行に入れました。年分と帳票の名前の語だけをスペースで区切って残し（例：令和8年分　扶養控除等）、ほかの語は消してください。",
        en='The title that was read was added as the last line of the "{heading}" box. Keep only the words for the year and the document name, separated by spaces (example: 2026 Withholding), and delete the other words.',
    )
    CHECK_FAILED = Msg(
        ja="保存の前に確かめることができませんでした。{error}",
        en="Could not check before saving. {error}",
    )
    FOLDER_FAILED = Msg(
        ja="様式のフォルダを読めません。{error}",
        en="Cannot read the forms folder. {error}",
    )
    SAVE_FAILED = Msg(ja="保存できませんでした。{error}", en="Could not save. {error}")
    SAVED = Msg(ja="保存しました", en="Saved")
    PAGE_CHECK_FAILED = Msg(
        ja="記入と歪みを確かめられませんでした。{error}",
        en="Could not check for entries and distortion. {error}",
    )

    # 起動の画面の、様式のまとまりの題名・様式のフォルダのボタン・一覧の列
    USED_TITLE = Msg(ja="墨消しに使う様式", en="Forms used for redaction")
    FOLDER_BUTTONS_LABEL = Msg(ja="フォルダを", en="Folder:")
    CHANGE_FOLDER = Msg(ja="変更", en="Change")
    RESET_FOLDER = Msg(ja="既定の場所に戻す", en="Use default location")
    RELOAD = Msg(ja="読み直す", en="Reload")
    EDIT_FORMS = Msg(ja="様式を編集", en="Edit forms")
    FORM = Msg(ja="様式", en="Form")
    STATUS_COLUMN = Msg(ja="状態", en="Status")
    USE_COLUMN = Msg(ja="使う", en="Use")
    # 様式のフォルダを選ぶダイアログの題名と、確認のメッセージのボタン
    PICK_FOLDER_TITLE = Msg(ja="様式のフォルダを選ぶ", en="Select forms folder")
    ADD = Msg(ja="入れる", en="Add")
    DONT_ADD = Msg(ja="入れない", en="Don't add")
    UNCHECK = Msg(ja="チェックを外す", en="Uncheck")
    KEEP_CHECKED = Msg(ja="チェックを外さない", en="Keep checked")
    # 様式の一覧の題名・ボタン・列・処理の途中の文
    LIST_TITLE = Msg(ja="様式", en="Forms")
    EDIT = Msg(ja="編集", en="Edit")
    REPLACE_IMAGE = Msg(ja="用紙を置き換える", en="Replace sample image")
    DELETE = Msg(ja="削除", en="Delete")
    REGISTER = Msg(ja="新しい様式を登録", en="Register new form")
    NAME_COLUMN = Msg(ja="名前", en="Name")
    REVISION_COLUMN = Msg(ja="版", en="Revision")
    SAVED_AT_COLUMN = Msg(ja="保存した日時", en="Saved at")
    SAVED_BY_COLUMN = Msg(ja="保存した人", en="Saved by")
    FIELDS_COLUMN = Msg(ja="墨消しする範囲", en="Redaction areas")
    ERASE_COLUMN = Msg(ja="見本から消す範囲", en="Erase areas")
    WORDS_COLUMN = Msg(ja="題名の語", en="Title words")
    TEMPLATE_READING = Msg(
        ja="見本の画像を読んでいます…", en="Reading the sample image…"
    )
    ALIGNING = Msg(
        ja="新しいページを、今の見本と位置合わせしています…",
        en="Aligning the new page with the current sample image…",
    )
    PAGE_CHECKING = Msg(ja="新しいページを確かめています…", en="Checking the new page…")
    DELETING = Msg(ja="削除しています…", en="Deleting…")
    # 様式の画面の題名・用紙をどこから開くかのボタン・ページの表示・用紙のラベル・操作
    WINDOW_TITLE = Msg(ja="様式の編集", en="Edit forms")
    FILE_BUTTON = Msg(ja="PDF・画像のファイルを選ぶ", en="Select a PDF or image file")
    PASTE_BUTTON = Msg(
        ja="クリップボードの画像を貼り付ける", en="Paste the clipboard image"
    )
    CONTINUE_REGISTER = Msg(
        ja="新しい様式として登録を続ける", en="Continue registering as a new form"
    )
    PICK_EMPTY = Msg(
        ja="「新しい様式を登録」「用紙を置き換える」で、用紙の PDF・画像のファイルを選ぶか、\nクリップボードの画像を貼り付けてください（Ctrl+V でも貼り付けられます）",
        en='Select a PDF or image file of the sheet with "Register new form" or "Replace sample image", or\npaste the clipboard image (you can also paste with Ctrl+V)',
    )
    NO_SOURCE = Msg(ja="用紙：まだ開いていません", en="Sheet: not opened yet")
    USE_PAGE = Msg(ja="このページを使う", en="Use this page")
    PASTE_ACTION = Msg(
        ja="クリップボードの画像から新しい様式を登録する",
        en="Register a new form from the clipboard image",
    )
    NO_CLIPBOARD_IMAGE = Msg(
        ja="クリップボードに画像がありません。用紙の画像をコピーしてから、もう一度貼り付けてください。",
        en="There is no image on the clipboard. Copy an image of the sheet, and then paste it again.",
    )
    REPLACE = Msg(ja="置き換える", en="Replace")
    # 範囲を描く画面の、描く範囲の選び方とマウスの操作の説明
    DRAW_MASK = Msg(ja="墨消しする範囲を描く", en="Draw redaction areas")
    DRAW_ERASE = Msg(
        ja="見本から消す範囲を描く", en="Draw erase areas of the sample image"
    )
    MOUSE_HELP = Msg(
        ja="何もない所をドラッグ：範囲を描く　角をドラッグ：大きさを変える　中をドラッグ：動かす　右クリック：削除　右のボタンでドラッグ：スクロール　Ctrl+Z：元に戻す",
        en="Drag on an empty spot: draw an area  Drag a corner: resize  Drag inside: move  Right-click: delete  Drag with the right button: scroll  Ctrl+Z: undo",
    )
    # 範囲を描く画面の右の欄のまとまりの題名・ボタン・表の見出し
    NAME_TITLE = Msg(ja="様式の名前", en="Form name")
    READ_TITLE = Msg(ja="題名を読む", en="Read title")
    WORDS_TITLE = Msg(ja="題名での判別", en="Identifying by title")
    RANGES_TITLE = Msg(ja="範囲", en="Areas")
    AREA_COLUMN = Msg(ja="範囲", en="Area")
    AREA_NAME_COLUMN = Msg(
        ja="名前（枠の説明に出る）", en="Name (shown in the frame tooltip)"
    )
    FRAME_COLUMN = Msg(ja="枠の線", en="Frame lines")
    # 範囲の表の「枠の線」の選び方
    FRAME_BOTH = Msg(ja="上下・左右", en="Top and bottom, left and right")
    FRAME_TOP_BOTTOM = Msg(ja="上下", en="Top and bottom")
    FRAME_LEFT_RIGHT = Msg(ja="左右", en="Left and right")
    FRAME_NONE = Msg(ja="なし", en="None")
    # 「題名での判別」のまとまりの説明
    TITLE_USE = Msg(
        ja="見本に類似した様式が2つ以上あるページで、どの様式かを題名から判別するのに使います。",
        en="Used to identify the form from the title on pages that are similar to the sample images of two or more forms.",
    )
    TITLE_RULE_LINES = Msg(
        ja="・行ごとに、別々の条件になります。どれか1行に当てはまれば十分です。",
        en="- Each line is a separate condition. It is enough for the title to match any one line.",
    )
    TITLE_RULE_WORDS = Msg(
        ja="・1行の中をスペースで区切ると、区切った語がすべて題名にあるときだけ、その行に当てはまります。例：「令和8年分　扶養控除等」は、「令和8年分」と「扶養控除等」の両方がある題名にだけ当てはまります。",
        en='- If you separate a line with spaces, the title matches the line only when it contains all of the words. Example: "2026 Withholding" matches only titles that contain both "2026" and "Withholding".',
    )
    # 「範囲」のまとまりのチェックと説明
    FIT_LABEL = Msg(
        ja="範囲を自動で枠の線に合わせる", en="Fit areas to frame lines automatically"
    )
    FRAME_NOTE = Msg(
        ja="枠の線：印刷された枠の線に合わせて墨消しする辺です。「なし」の範囲は、描いたとおりに墨消しされ、写真など、帳票が見本と違う大きさで写っているページでだけ「⚠ 要確認」が付きます。",
        en='Frame lines: the sides fitted to the printed frame lines for redaction. Areas with "None" are redacted as drawn, and marked "⚠ Review" only when the document appears at a different size from the sample image, as in photos.',
    )
    FIT_NOTE = Msg(
        ja="チェックがあると、墨消しする範囲を描いたときと大きさを変えたときに、線が見つかった辺を線の中心に合わせます。動かしたときは合わせません。",
        en="When checked, drawing or resizing a redaction area moves the sides with lines found to the line center. Moving an area does not.",
    )
    # 「この様式のバリエーションの判別」のまとまりの文
    LINES_TITLE = Msg(ja="この様式のバリエーションの判別", en="Variations of this form")
    LINES_USE_NOTE = Msg(
        ja="この様式と同じ帳票で、欄の追加などのカスタマイズによりレイアウトが少し違う用紙（この様式のバリエーション）を、罫線の並び方から判別します。",
        en="Sheets of the same document as this form whose layout differs slightly because of customization such as added fields (variations of this form) are identified by the order of their ruled lines.",
    )
    LINES_CHECK = Msg(
        ja="この様式の判別に罫線の並び方を使う",
        en="Use the order of ruled lines to identify this form",
    )
    LINES_LIMIT = Msg(ja="罫線の一致度の下限", en="Minimum line match")
    LINES_RAISE = Msg(
        ja="・別の帳票がこの様式と判別されるときは、上げてください。",
        en="- Raise it if other documents are identified as this form.",
    )
    LINES_LOWER = Msg(
        ja="・この様式の用紙が様式不明になるときは、下げてください。",
        en='- Lower it if sheets of this form become "Unknown form".',
    )
    LINES_OFF = Msg(
        ja="・上げても別の帳票が判別されるときは、上のチェックを外してください。",
        en="- If other documents are still identified after you raise it, uncheck the box above.",
    )
    # 範囲を描く画面の上の注意の帯
    EDITOR_NOTE = Msg(
        ja="墨消しする範囲と、見本から消す範囲の外は、見本の画像として、そのまま様式のフォルダに保存されます。記入のない帳票のスキャンから登録してください。",
        en="Everything outside the redaction areas and the erase areas is saved as is in the forms folder as the sample image. Register the form from a scan of a document without entries.",
    )
    # 範囲を描く画面のボタンと、処理の途中の文
    SAVE = Msg(ja="保存", en="Save")
    TITLE_READING = Msg(ja="題名を読んでいます…", en="Reading the title…")
    TITLE_FAILED = Msg(ja="題名を読めませんでした。", en="Could not read the title.")
    SAVE_CHECKING = Msg(
        ja="保存の前に確かめています（見本の画像、ほかの様式との位置合わせ、類似した様式の題名）…",
        en="Checking before saving (sample image, alignment with other forms, titles of similar forms)…",
    )
    SAVING = Msg(ja="保存しています…", en="Saving…")
    SAVE_BUTTON = Msg(ja="保存する", en="Save")
    DONT_SAVE = Msg(ja="保存しない", en="Do not save")

    # 様式のファイルを読めない理由（formstore.SpecError。様式の一覧の状態と、ファイルを開けない理由に出る）
    SPEC_IMAGE_NAME = Msg(
        ja="見本の画像のファイル名（image）が正しくありません",
        en="Invalid sample image file name (image)",
    )
    SPEC_FORMAT = Msg(
        ja="フォーマットの番号（format・usable_from_format）が正しくありません",
        en="Invalid format number (format, usable_from_format)",
    )
    SPEC_ID = Msg(
        ja="識別子（id）がファイル名と合いません",
        en="The ID (id) does not match the file name",
    )
    SPEC_NO_NAME = Msg(ja="名前（name）がありません", en="The name (name) is missing")
    SPEC_NAME_CONTROL = Msg(
        ja="名前（name）に使えない文字（制御文字）があります",
        en="The name (name) contains characters that cannot be used (control characters)",
    )
    SPEC_NAME_RESERVED = Msg(
        ja="「{name}」は様式の名前に使えません",
        en='"{name}" cannot be used as a form name',
    )
    SPEC_REVISION = Msg(
        ja="版（revision）が正しくありません", en="Invalid revision (revision)"
    )
    SPEC_SIZE = Msg(
        ja="作業画像の大きさ（size）が正しくありません",
        en="Invalid work image size (size)",
    )
    SPEC_SAVED = Msg(
        ja="保存の記録（updated_at・updated_by）が正しくありません",
        en="Invalid save date/time or user (updated_at, updated_by)",
    )
    SPEC_FIELDS = Msg(ja="範囲（{key}）が正しくありません", en="Invalid areas ({key})")
    SPEC_FIELD_OUTSIDE = Msg(
        ja="範囲（{key}）が用紙の外にあります（{name}）",
        en="An area ({key}) is outside the paper ({name})",
    )
    SPEC_LINE_MATCH = Msg(
        ja="罫線の一致度の下限（line_match）が正しくありません",
        en="Invalid minimum line match (line_match)",
    )
    SPEC_LINES = Msg(
        ja="見本の罫線（lines）が正しくありません",
        en="Invalid ruled lines of the sample image (lines)",
    )
    SPEC_LINES_OUTSIDE = Msg(
        ja="見本の罫線（lines）が用紙の外にあるか、正しくありません",
        en="Ruled lines of the sample image (lines) are outside the paper or invalid",
    )
    SPEC_FRAME = Msg(
        ja="範囲（{key}）の枠の線（frame）が正しくありません",
        en="Invalid frame lines (frame) of the areas ({key})",
    )
    SPEC_WORDS = Msg(
        ja="題名の語（{key}）が正しくありません", en="Invalid title words ({key})"
    )
    SPEC_IMAGE_UNREADABLE = Msg(
        ja="見本の画像（{file}）を読めません",
        en="Cannot read the sample image ({file})",
    )
    SPEC_IMAGE_TOO_LARGE = Msg(
        ja="見本の画像が大きすぎます（ファイルの上限は{limit}MB）",
        en="The sample image is too large (the file size limit is {limit} MB)",
    )
    SPEC_IMAGE_PROBLEM = Msg(
        ja="見本の画像（{file}）が{problem}", en="The sample image ({file}) {problem}"
    )
    SPEC_IMAGE_SIZE = Msg(
        ja="見本の画像の大きさが、様式の情報（size）と合いません",
        en="The size of the sample image does not match the form information (size)",
    )
    SPEC_TOO_LARGE = Msg(
        ja="ファイルが大きすぎます（上限は{limit}MB）",
        en="The file is too large (the limit is {limit} MB)",
    )
    SPEC_UNREADABLE = Msg(
        ja="ファイルを読めません（{error}）", en="Cannot read the file ({error})"
    )
    SPEC_NOT_FORM = Msg(
        ja="ファイルの中身が様式の形になっていません",
        en="The file contents are not in the form format",
    )
    SPEC_NEWER = Msg(
        ja="新しいバージョンのツールで保存された様式です（フォーマットの番号 {format}）。ツールを新しいバージョンに更新してください。",
        en="This form was saved with a newer version of the tool (format number {format}). Update the tool to the newer version.",
    )
    # 見本の画像が PNG として読めない理由（formstore.PngError。SPEC_IMAGE_PROBLEM の {problem} に入る）
    PNG_NOT_PNG = Msg(ja="PNG の画像ではありません", en="is not a PNG image")
    PNG_TOO_LARGE = Msg(
        ja="大きすぎます（縦横の上限は{limit}画素）",
        en="is too large (the limit is {limit} pixels per side)",
    )
    PNG_CRC = Msg(ja="壊れています（CRC が合いません）", en="is broken (CRC mismatch)")
    PNG_DATA_SIZE = Msg(
        ja="壊れています（画像のデータの大きさが合いません）",
        en="is broken (the size of the image data does not match)",
    )
    PNG_DECOMPRESS = Msg(
        ja="壊れています（画像のデータを展開できません）",
        en="is broken (the image data cannot be decompressed)",
    )
    PNG_TRUNCATED = Msg(
        ja="途中で切れているか、壊れています", en="is cut off or broken"
    )
    # 解析と保存の途中で、様式の見本の画像を読めない理由（formstore.FormError。name は様式の名前）
    TEMPLATE_IMAGE_TOO_LARGE = Msg(
        ja="様式「{name}」の見本の画像が大きすぎます。（{path}）",
        en='The sample image of the form "{name}" is too large. ({path})',
    )
    TEMPLATE_IMAGE_UNREADABLE = Msg(
        ja="様式「{name}」の見本の画像を読めません。（{path}）",
        en='Cannot read the sample image of the form "{name}". ({path})',
    )
    TEMPLATE_IMAGE_NOT_IMAGE = Msg(
        ja="様式「{name}」の見本の画像を、画像として読めません。（{path}）",
        en='The sample image of the form "{name}" cannot be read as an image. ({path})',
    )


def names(items: Iterable[object]) -> Join:
    """語を並べる（日本語は「、」、英語は「, 」で区切る）"""
    return Join(Punctuation.LIST, tuple(items))


def quoted(items: Iterable[object], title: bool = False) -> Join:
    """名前を括弧で囲んで並べる（日本語は「a」「b」、title なら『a』『b』。英語は "a", "b"）"""
    quote = Punctuation.TITLE_QUOTE if title else Punctuation.QUOTE
    return Join(Punctuation.QUOTED_SEP, tuple(quote(name=x) for x in items))


def bullets(items: Iterable[object]) -> Join:
    """箇条の行を並べる（日本語は行頭に「・」、英語は「- 」）"""
    return Join("\n", tuple(Punctuation.BULLET(item=x) for x in items))


def sentences(*parts: object) -> Join:
    """文を続ける（日本語は間を空けず、英語は空白を1つ挟む）。None と空の文字列は除く"""
    return Join(Punctuation.SENTENCE, tuple(p for p in parts if p not in (None, "")))


def row(*parts: object) -> Join:
    """語と語の間を空けて並べる（日本語は全角の空白、英語は空白2つ）"""
    return Join(Punctuation.GAP, parts)


def error_reason(error: BaseException) -> Msg | Join:
    """失敗の理由に添える、例外の文：文を持つ例外は、その文（型の名前は付けない）。ほかの例外（想定外の例外）は、型の
    名前だけを入れた汎用の文（UNEXPECTED_REASON。元の例外の文は、記録に残す）"""
    if isinstance(error, TextError):
        return error.text
    return Common.UNEXPECTED_REASON(kind=type(error).__name__)


def error_with_kind(error: BaseException) -> Msg:
    """例外の型の名前と文（ERROR_WITH_KIND。起動の準備の失敗の理由。問い合わせのために、文を持つ例外にも型の名前を
    付ける）。文を持つ例外は、その文の型を値にする（例外の str() は、記録のための文の型の repr のため）"""
    text = error.text if isinstance(error, TextError) else str(error)
    return Common.ERROR_WITH_KIND(kind=type(error).__name__, error=text)


def file_error_reason(error: BaseException) -> Msg | Join:
    """ファイルの操作の失敗（様式の保存・削除と、その後の処理、作業ログ、様式のフォルダのコピー）の理由：文を持つ例外は、
    その文（利用者に向けて作った文なので、型の名前を付けない）。ほかの例外は、型の名前と文（OS の文が手がかりになる
    ため）"""
    if isinstance(error, TextError):
        return error.text
    return error_with_kind(error)
