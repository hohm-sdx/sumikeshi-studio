# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""起動の画面

起動すると、まずこの画面を出す。「ファイルを開く」「フォルダを開く」（またはこの画面へのドラッグ）で
墨消しの画面を開き、「様式を編集」で様式の編集の画面を開く。様式を確定してから墨消しする運用なので、
墨消しの画面からは様式を編集できないようにした（墨消しの途中で誤って様式を変えないため）。
- 上に、ツールの名前・バージョンと、起動の準備の状態を出す。
- 様式の一覧と、それぞれをこの PC で使うかどうかを出し、変えられる（利用者ごとの設定に覚える）。「使う」の
  チェックを外すときと、様式のフォルダを既定の場所に戻すときは、確認のメッセージを出す。
- 様式のフォルダもこの画面で指定する（なければ既定の場所）。
- 起動の準備（解析のプロセスの立ち上げ）は、この画面を出した直後から裏で行う。墨消しの画面と様式の編集の画面の
  両方で使う。
- 墨消しの画面・様式の編集の画面を閉じたら、この画面に戻り、一覧を読み直す。この画面を閉じたら、ツールを終える。
"""

import multiprocessing
import os
import sys
import traceback
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import (
    __version__,
    appicon,
    crashlog,
    datadir,
    filetypes,
    forminstall,
    formsave,
    formspresenter,
    formstore,
    guigc,
    i18n,
    instance,
    nativecheck,
    prefs,
    reviewpresenter,
    texts,
    version,
    widgets,
    winjob,
)
from .app import MainWindow
from .backend import Session
from .i18n import render
from .message import Join, Msg
from .prefs import (
    FORMS_FOLDER_KEY,
    OPEN_FOLDER_KEY,
    forms_choice,
    forms_off,
    remembered_folder,
    save_language,
    set_forms_off,
    set_value,
)
from .widgets import Tone
from .workers import screen_owner

COLUMNS = [texts.Forms.FORM, texts.Forms.STATUS_COLUMN, texts.Forms.USE_COLUMN]
USE_COLUMN = 2
# 言語を選ぶ欄。ラベルは、言語によらず両方の語を出す（読めない言語で起動した人も、欄を見つけられるように）。
# 言語の名前は、その言語の語で出す
LANGUAGE_LABEL = "言語 / Language"
LANGUAGE_NAMES = ((i18n.JA, "日本語"), (i18n.EN, "English"))
# 後から起動したツールから届いたファイルを、ダイアログが閉じるまで開かずに待つときに、確かめ直す間隔（ミリ秒）
MESSAGE_RETRY_MS = 200
# 入力の焦点がこれらの部品にあるときは、Enter キーで主なボタンを押さない
INPUT_WIDGETS = (
    QAbstractButton,
    QAbstractItemView,
    QLineEdit,
    QTextEdit,
    QPlainTextEdit,
    QAbstractSpinBox,
    QComboBox,
)


class LauncherWindow(QMainWindow):
    """起動の画面"""

    def __init__(self, session: Session | None = None):
        super().__init__()
        self.setObjectName("launcher")
        self.setWindowTitle(render(texts.Common.APP_NAME))
        self.resize(900, 640)
        self.setAcceptDrops(True)
        self.session = session or Session(screen_owner())
        self.session.ready_changed.connect(self.preload_done)
        self.session.preparing_changed.connect(self.preparing_changed)
        self.loaded: formstore.Loaded | None = None
        self.loading = False
        # 様式のフォルダを替えるときに、裏のスレッドで様式を数えている・コピーしているあいだの状態の文。そのあいだは
        # 起動の画面のボタンを押せない
        self.folder_task: Msg | None = None
        # 様式の読み込みの番号。最後に頼んだ読み込みの結果だけを使う（古い読み込みの結果を使うと、外した
        # 「使う」のチェックが入った表示に戻るため）
        self.load_id = 0
        self.rows: list[
            tuple[str, formstore.FormSpec | None, formstore.Problem | None]
        ] = []
        # 行ごとの、名前・種類・状態のラベル（一覧のセルに置く部品）
        self.row_labels: list[tuple[QLabel, QLabel, widgets.StatusLabel]] = []
        self.child: QWidget | None = (
            None  # 開いている画面（墨消しの画面・様式の編集の画面）
        )
        self.first_load_done = False  # 起動して最初の様式の読み込みが終わった（after_first_load を1回だけ動かす）

        self._build_all()
        self.update_state()
        QTimer.singleShot(
            0, self.start
        )  # 画面が描かれてから、裏で準備と読み込みを始める

    def _build_all(self):
        """部品を今の言語で作り、ウィンドウの本体にする（言語を切り替えたときも、作り直すために呼ぶ）"""
        title_row = self._build_title()
        blackout = self._build_blackout()
        forms = self._build_forms()
        self._build_body(title_row, blackout, forms)
        # 自動の確認（Windows の UI オートメーション。pywinauto）で部品を見分けるための、言語によらない名前。Qt はこの名前
        # から UI オートメーションの AutomationId を作る（表示の文は画面の言語で変わり、名前がないと同じ種類の部品が
        # 同じ AutomationId になるため）
        for widget, name in (
            (self.ready_label, "ready_status"),
            (self.language_box, "language"),
            (self.version_label, "version"),
            (blackout, "blackout"),
            (self.open_button, "open_files"),
            (self.open_folder_button, "open_folder"),
            (forms, "forms"),
            (self.folder_label, "forms_folder"),
            (self.choose_button, "change_folder"),
            (self.default_button, "default_folder"),
            (self.reload_button, "reload_forms"),
            (self.samples_button, "add_samples"),
            (self.forms_button, "edit_forms"),
            (self.table, "forms_table"),
            (self.summary_label, "forms_summary"),
            (self.status, "forms_status"),
        ):
            widget.setObjectName(name)

    def _build_title(self) -> QHBoxLayout:
        """上の行（ツールの名前と起動の準備の状態、言語を選ぶ欄）とバージョンの文を作る。上の行を返す"""
        # 上：ツールの名前・バージョンと、起動の準備の状態
        self.ready_label = widgets.StatusLabel(
            render(texts.Common.PREPARING), Tone.NEUTRAL
        )
        # 言語を選ぶ欄は、上の行の右端に置く
        self.language_box = QComboBox()
        for lang, name in LANGUAGE_NAMES:
            self.language_box.addItem(name, lang)
        self.language_box.setCurrentIndex(self.language_box.findData(i18n.language()))
        self.language_box.currentIndexChanged.connect(self.change_language)
        language_label = QLabel(LANGUAGE_LABEL)
        language_label.setBuddy(self.language_box)
        title_row = QHBoxLayout()
        title_row.addWidget(widgets.heading(render(texts.Common.APP_NAME)))
        title_row.addStretch()
        title_row.addWidget(self.ready_label)
        title_row.addSpacing(16)
        title_row.addWidget(language_label)
        title_row.addWidget(self.language_box)
        self.version_label = widgets.note(render(version.version_label()))
        return title_row

    def _build_blackout(self) -> QGroupBox:
        """「帳票を墨消しする」の枠（ファイルを開く・フォルダを開く）を作る"""
        # 帳票を墨消しする（ボタンの名前は「…」を付けない）
        self.open_button = widgets.make_primary(
            QPushButton(render(texts.Common.OPEN_FILES))
        )
        self.open_folder_button = QPushButton(render(texts.Common.OPEN_FOLDER))
        self.open_button.clicked.connect(self.open_files)
        self.open_folder_button.clicked.connect(self.open_folder)
        open_row = QHBoxLayout()
        open_row.addWidget(self.open_button)
        side = QVBoxLayout()
        side.addWidget(self.open_folder_button, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(widgets.note(render(texts.Start.DROP_NOTE)))
        open_row.addLayout(side, 1)
        blackout = QGroupBox(render(texts.Start.REDACT_TITLE))
        blackout_layout = QVBoxLayout(blackout)
        blackout_layout.addWidget(QLabel(render(texts.Start.REDACT_NOTE)))
        blackout_layout.addLayout(open_row)
        return blackout

    def _build_forms(self) -> QGroupBox:
        """「墨消しに使う様式」の枠（様式のフォルダとそのボタン、様式の一覧、件数と状態の文）を作る"""
        # 墨消しに使う様式。様式のフォルダのパスの行の右に「フォルダを」と3つのボタン、その下の行の右端に
        # 「様式を編集」を置く
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        self.folder_buttons_label = QLabel(render(texts.Forms.FOLDER_BUTTONS_LABEL))
        self.choose_button = QPushButton(render(texts.Forms.CHANGE_FOLDER))
        self.default_button = QPushButton(render(texts.Forms.RESET_FOLDER))
        self.reload_button = QPushButton(render(texts.Forms.RELOAD))
        self.forms_button = QPushButton(render(texts.Forms.EDIT_FORMS))
        # 様式がないときだけ出す（update_state）
        self.samples_button = QPushButton(render(texts.Forms.ADD_SAMPLES))
        self.samples_button.clicked.connect(self.add_samples)
        self.choose_button.clicked.connect(self.choose_folder)
        self.default_button.clicked.connect(self.reset_folder)
        self.reload_button.clicked.connect(self.reload)
        self.forms_button.clicked.connect(self.open_forms)
        folder_buttons = QHBoxLayout()
        folder_buttons.addWidget(self.folder_buttons_label)
        for b in (self.choose_button, self.default_button, self.reload_button):
            folder_buttons.addWidget(b)
        forms_head = QHBoxLayout()
        forms_head.addWidget(self.folder_label, 1)
        # パスが2行に折り返しても、ボタンはパスの1行目にそろえる
        forms_head.addLayout(folder_buttons)
        forms_head.setAlignment(folder_buttons, Qt.AlignmentFlag.AlignTop)
        edit_row = QHBoxLayout()
        edit_row.addStretch()
        edit_row.addWidget(self.samples_button)
        edit_row.addWidget(self.forms_button)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([render(c) for c in COLUMNS])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().setVisible(False)
        # 「使う」のチェックは、列の中央に描く
        self.table.setItemDelegateForColumn(
            USE_COLUMN, widgets.CenteredCheckDelegate(self.table)
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self.use_changed)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        forms = QGroupBox(render(texts.Forms.USED_TITLE))
        forms_layout = QVBoxLayout(forms)
        forms_layout.addLayout(forms_head)
        forms_layout.addLayout(edit_row)
        forms_layout.addWidget(self.table, 1)
        forms_layout.addWidget(self.summary_label)
        forms_layout.addWidget(self.status)
        return forms

    def _build_body(
        self, title_row: QHBoxLayout, blackout: QGroupBox, forms: QGroupBox
    ):
        """部品を並べてウィンドウの本体にし、焦点の決まり・Enter で押すボタン・Tab の順を決める"""
        layout = QVBoxLayout()
        layout.addLayout(title_row)
        layout.addWidget(self.version_label)
        layout.addSpacing(8)
        layout.addWidget(blackout)
        layout.addSpacing(16)
        layout.addWidget(forms, 1)
        body = QWidget()
        body.setLayout(layout)
        # 起動した直後は、どの部品にも入力の焦点を置かない（主なボタンは、様式を読み終わるまで押せないため。
        # 押せるようになったら主なボタンに焦点を移す。update_state）
        body.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCentralWidget(body)
        # Enter キーで、焦点のあるボタンを押す（QMainWindow の中のボタンは、そのままでは Enter で押されない）。
        # Tab キーで焦点が移る順は、画面の上から（隠れている「サンプルの様式を入れる」は、Qt が Tab で飛ばす）
        order = (
            self.open_button,
            self.open_folder_button,
            self.choose_button,
            self.default_button,
            self.reload_button,
            self.samples_button,
            self.forms_button,
        )
        for b in order:
            b.setAutoDefault(True)
        for a, b in pairwise((self.language_box, *order, self.table)):
            QWidget.setTabOrder(a, b)
        body.setFocus()

    def start(self):
        self.session.start()
        self.reload()

    # 様式の一覧

    def reload(self):
        """様式のフォルダを裏のスレッドで読む（共有フォルダにつながらないと、数十秒かかることがある）"""
        self.loading = True
        self.load_id += 1
        self.update_state()
        self.session.background.run(
            formstore.load,
            forms_choice(),
            forms_off(),
            callback=lambda loaded, error, n=self.load_id: self.loaded_forms(
                loaded, error, n
            ),
        )

    def loaded_forms(self, loaded: formstore.Loaded | None, error, load_id=None):
        """様式の読み込みの結果を受け取って、様式の一覧と画面の状態を更新する。後から頼んだ読み込みがあれば、この
        結果は使わない。この PC で使うかどうかは、読み始めたときではなく、今の設定から決める"""
        if load_id is not None and load_id != self.load_id:
            return
        self.loading = False
        if error is not None:
            loaded = formspresenter.load_failed(error, forms_choice())
        loaded = replace(loaded, off=forms_off())
        self.loaded = loaded
        self.rows = formspresenter.form_rows(loaded)
        self._fill_table()
        self.update_rows()
        self.update_state()
        if not self.first_load_done:
            self.first_load_done = True
            QTimer.singleShot(0, self.after_first_load)

    def _fill_table(self) -> None:
        """様式の一覧の表を、読んだ行（self.rows）と、この PC で使わない様式（self.loaded.off）で作り直す"""
        loaded = self.loaded
        self.row_labels = []
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for r, (form_id, spec, problem) in enumerate(self.rows):
            name = QLabel(formspresenter.form_name(spec, problem))
            cell = QWidget()
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(6, 2, 6, 2)
            cell_layout.setSpacing(0)
            cell_layout.addWidget(name)
            saved_text = formspresenter.saved_text(spec)
            saved = widgets.note(render(saved_text) if saved_text is not None else "")
            if saved_text is not None:  # 読めない様式などは、保存の情報の行を出さない
                cell_layout.addWidget(saved)
            state = widgets.StatusLabel()
            state_cell = QWidget()
            state_layout = QHBoxLayout(state_cell)
            state_layout.setContentsMargins(6, 2, 6, 2)
            state_layout.addWidget(state)
            state_layout.addStretch()
            self.row_labels.append((name, saved, state))
            self.table.setItem(r, 0, QTableWidgetItem(""))
            self.table.setCellWidget(r, 0, cell)
            self.table.setItem(r, 1, QTableWidgetItem(""))
            self.table.setCellWidget(r, 1, state_cell)
            use = QTableWidgetItem("")
            use.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            use.setCheckState(
                Qt.CheckState.Unchecked
                if form_id in loaded.off
                else Qt.CheckState.Checked
            )
            self.table.setItem(r, USE_COLUMN, use)
        self.table.blockSignals(False)
        self.table.resizeRowsToContents()

    def after_first_load(self):
        """すべてのユーザー向けの導入から起動したときだけ、最初の様式の読み込みの後に行う：この利用者の自分だけの
        導入もあれば知らせ、この利用者の最初の起動なら、様式がなければサンプルの様式を入れるかを尋ねる（導入は
        管理者のアカウントで動くことがあり、利用者ごとの準備を導入のときにできないため）"""
        if datadir.install_kind() != datadir.ALL_USERS:
            return
        if folder := datadir.per_user_install():
            text, info = formspresenter.mixed_notice(folder)
            widgets.message(
                self, render(texts.Common.APP_NAME), render(text), render(info)
            )
        if prefs.samples_offered() or self.loaded is None or self.loaded.error:
            return  # 様式のフォルダを読めなければ、次の起動で尋ねる
        prefs.set_samples_offered()
        if formspresenter.no_forms(self.loaded):
            self.add_samples()

    def update_rows(self):
        """一覧の状態のラベル（「使う」のチェックで変わる）"""
        off = self.loaded.off if self.loaded is not None else frozenset()
        for (form_id, spec, problem), (_, _, state) in zip(self.rows, self.row_labels):
            text, tone = formspresenter.form_status(spec, problem, form_id in off)
            state.set_status(render(text), Tone(tone))
        # 状態の列の幅は、セルに置いたラベルの幅に合わせる（列の中身から決める幅は、セルの部品の文を見ない）
        widths = [
            self.table.cellWidget(r, 1).sizeHint().width()
            for r in range(len(self.rows))
        ]
        header = self.table.horizontalHeader().sectionSizeFromContents(1).width()
        self.table.setColumnWidth(1, max([header, *widths]))
        self.table.resizeRowsToContents()

    def row_texts(self, row: int) -> tuple[str, str, str]:
        """一覧の行の、名前・保存の情報・状態の文（テストで使う）"""
        name, saved, state = self.row_labels[row]
        return name.text(), saved.text(), state.text()

    def use_changed(self, item: QTableWidgetItem):
        """「使う」を変えた。利用者ごとの設定に覚える。チェックを外すときは、確認のメッセージを出す"""
        if item.column() != USE_COLUMN or self.loaded is None:
            return
        form_id, spec, problem = self.rows[item.row()]
        off = set(forms_off())
        if item.checkState() == Qt.CheckState.Checked:
            off.discard(form_id)
        else:
            text, info = formspresenter.unuse_question(spec, problem)
            if not widgets.confirm(
                self,
                render(texts.Common.APP_NAME),
                render(text),
                render(info),
                render(texts.Forms.UNCHECK),
                render(texts.Forms.KEEP_CHECKED),
            ):
                self.table.blockSignals(True)
                item.setCheckState(Qt.CheckState.Checked)
                self.table.blockSignals(False)
                return
            off.add(form_id)
        set_forms_off(off)
        self.loaded = replace(self.loaded, off=frozenset(off))
        self.update_rows()
        self.update_state()

    def can_blackout(self) -> bool:
        """墨消しの画面を開ける：様式を読み終わり、この PC で使う様式をすべて読めた"""
        return formspresenter.can_blackout(
            self.loaded, self.loading or bool(self.folder_task)
        )

    def status_message(self) -> Msg | Join | str | None:
        """一覧の下に出す文（様式のフォルダを確かめている・様式をコピーしている・様式を読んでいる・読めない・起動の
        準備ができなかった）"""
        return formspresenter.status_message(
            self.loaded, self.loading, self.session.error, self.folder_task
        )

    def summary_text(self) -> str:
        """一覧の下の、使う件数と説明（様式を読む前と、読んでいるあいだは空）"""
        text = formspresenter.summary_text(self.loaded, self.loading, len(self.rows))
        return render(text) if text is not None else ""

    def update_state(self):
        choice = forms_choice()
        self.folder_label.setText(
            render(formspresenter.folder_label(choice.path, choice.origin))
        )
        busy = self.loading or bool(self.folder_task)
        self.choose_button.setEnabled(not self.folder_task)
        self.default_button.setEnabled(
            choice.origin == formstore.ORIGIN_USER and not self.folder_task
        )
        self.forms_button.setEnabled(not self.folder_task)
        self.samples_button.setVisible(formspresenter.no_forms(self.loaded))
        self.samples_button.setEnabled(not busy)
        status = self.status_message()
        self.status.setText(render(status) if status is not None else "")
        self.summary_label.setText(self.summary_text())
        text, tone = formspresenter.ready_status(
            self.session.error, self.session.ready, self.session.preparing
        )
        self.ready_label.set_status(render(text), Tone(tone))
        can = self.can_blackout()
        # 押せなくする主なボタンに焦点があれば、先に本体に移す。そのままだと、Qt が焦点を Tab の順で次の押せる
        # 「変更」に移し、読み終えた後も「変更」に残って、Enter で「変更」が押されてしまうため（墨消しの画面から
        # 戻って様式を読み直したときなど）
        if not can and self.focusWidget() in (
            self.open_button,
            self.open_folder_button,
        ):
            self.centralWidget().setFocus()
        self.open_button.setEnabled(can)
        self.open_folder_button.setEnabled(can)
        self.reload_button.setEnabled(not busy)
        self.table.setEnabled(not busy)  # 読んでいるあいだは、チェックを変えない
        # 言語を選ぶ欄は、ほかの画面を開いているあいだと、様式のフォルダを読んでいるあいだは押せない（開いている
        # 画面と言語が食い違わないように。読んでいるあいだに作り直さないように）
        self.language_box.setEnabled(self.child is None and not busy)
        # 焦点は、このウィンドウの中で焦点を持つ部品で調べる（QApplication.focusWidget は、ウィンドウが非アクティブだと None に
        # なり、使う人が置いた焦点も主なボタンに動かしてしまう）
        focus = self.focusWidget()
        if can and (focus is None or focus is self.centralWidget()):
            self.open_button.setFocus()

    def preload_done(self, error: Msg | Join | None):
        if error is not None:
            QMessageBox.critical(
                self,
                render(texts.Common.APP_NAME),
                render(reviewpresenter.preload_failed_text(error)),
            )
        self.update_state()

    def preparing_changed(self, text: Msg | None):
        """起動の準備で、止められた部品を読み込み直している：準備の状態のラベルに、その文を出す（部品が通ったら
        None。「準備しています…」に戻す）"""
        self.update_state()

    # 画面の言語

    def change_language(self, index: int):
        """言語を選んだ：設定に覚え、その場で起動の画面をその言語で作り直し、様式のフォルダを読み直す（様式の一覧の
        理由の文もその言語にするため）

        ウィンドウは作り直さないので、位置と大きさは変わらない。「使う」は設定から読むので変わらない。焦点は、
        読み終えたら「ファイルを開く」に移る（update_state）。ほかの画面を開いているあいだと、様式のフォルダを
        読んでいるあいだは選べない（選ぶ欄を押せなくしているが、そのときに届いたら元の言語に戻す）。
        """
        lang = self.language_box.itemData(index)
        if lang == i18n.language():
            return
        if self.child is not None or self.loading or self.folder_task:
            self.language_box.blockSignals(True)
            self.language_box.setCurrentIndex(
                self.language_box.findData(i18n.language())
            )
            self.language_box.blockSignals(False)
            return
        save_language(lang)
        i18n.set_language(lang)
        self.setWindowTitle(render(texts.Common.APP_NAME))
        # 前の部品は、QMainWindow が後で消す（この関数は前の選ぶ欄の合図の中で動くので、すぐには消さない）
        self._build_all()
        # 読み直すまで一覧が空にならないように、今の様式を出しておく
        if self.loaded is not None:
            self.loaded_forms(self.loaded, None)
        self.reload()

    # Enter キー

    def keyPressEvent(self, event):
        """焦点のある部品が受け取らなかった Enter キー。焦点がボタンや入力の部品にないときだけ、主なボタンを押す
        （ボタンに焦点があれば、そのボタンが Enter で押される。setAutoDefault）"""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focus = QApplication.focusWidget()
            if not isinstance(focus, INPUT_WIDGETS) and self.open_button.isEnabled():
                self.open_button.click()
                return
        super().keyPressEvent(event)

    # ファイルを開く

    def open_files(self):
        """この画面の上でファイルを選ぶダイアログを出し、選んだら墨消しの画面で開く（キャンセルなら、この画面のまま）"""
        if not self.can_blackout():
            return
        with widgets.dialog():
            names, _ = QFileDialog.getOpenFileNames(
                self,
                render(texts.Common.OPEN),
                remembered_folder(OPEN_FOLDER_KEY),
                render(filetypes.file_filter()),
            )
        if names:
            self.open_blackout([Path(n) for n in names])

    def open_folder(self):
        if not self.can_blackout():
            return
        with widgets.dialog():
            name = QFileDialog.getExistingDirectory(
                self,
                render(texts.Common.OPEN_FOLDER),
                remembered_folder(OPEN_FOLDER_KEY),
            )
        if name:
            self.open_blackout([Path(name)])

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        """PDF・画像・フォルダをドラッグした：墨消しの画面で開く。まだ開けなければ、理由を示す"""
        paths = [
            Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()
        ]
        if not paths or self.child is not None:
            return
        if not self.can_blackout():
            QMessageBox.information(
                self,
                render(texts.Common.APP_NAME),
                render(formspresenter.not_ready_text(self.status_message())),
            )
            return
        self.open_blackout(paths)

    # 様式のフォルダ

    def choose_folder(self):
        """様式のフォルダを選んで替える（今のフォルダと同じなら何もしない）"""
        if self.folder_task:
            return
        old = forms_choice().path
        with widgets.dialog():
            name = QFileDialog.getExistingDirectory(
                self, render(texts.Forms.PICK_FOLDER_TITLE), str(old)
            )
        if name and not datadir.same_path(name, str(old)):
            self.switch_folder(old, Path(name), reset=False)

    def reset_folder(self):
        """起動の画面で指定したフォルダを消し、既定の場所に戻す（確認のメッセージを出す）"""
        if not self.folder_task:
            self.switch_folder(forms_choice().path, formstore.default_folder(), True)

    def switch_folder(self, old: Path, new: Path, reset: bool):
        """様式のフォルダを old から new に替える。reset なら「既定の場所に戻す」（new は既定の場所）

        2つのフォルダの様式のファイルを裏のスレッドで数えてから（共有フォルダでは時間がかかるため）、new に様式が
        なく old に様式があれば、old の様式をコピーするかを1回尋ねる。new に様式があれば、new の様式を使うことを
        示す。一方のフォルダがもう一方の中にあるときは、コピーする元と先が重なるので尋ねない。
        """
        self.folder_task = texts.Forms.CHECKING
        self.update_state()
        self.session.background.run(
            count_both,
            old,
            new,
            callback=lambda counts, error: self.folders_counted(
                old, new, reset, counts, error
            ),
        )

    def folders_counted(self, old: Path, new: Path, reset: bool, counts, error):
        self.folder_task = None
        self.update_state()
        old_count, new_count, overlap = (0, 0, True) if error is not None else counts
        title = render(texts.Common.APP_NAME)
        if new_count:  # 新しいフォルダの様式を使う
            if not reset:
                self.use_folder(new, reset)
                text, info = formspresenter.switched_text(old, new, new_count)
                widgets.message(self, title, render(text), render(info))
                return
            info = formspresenter.reset_info(new, old, new_count)
        elif old_count and not overlap:  # 前のフォルダの様式をコピーするかを尋ねる
            text, info, choices = formspresenter.copy_question(
                reset, old, new, old_count
            )
            answer = widgets.choose(
                self,
                title,
                render(text),
                render(info),
                tuple(render(c) for c in choices),
            )
            if answer == 0:
                self.copy_forms(old, new, reset)
            elif answer == 1:
                self.use_folder(new, reset)
            return
        elif not reset:  # 前のフォルダに様式がない・読めない
            self.use_folder(new, reset)
            return
        else:
            info = formspresenter.reset_info(new, old, 0)
        if widgets.confirm(
            self,
            title,
            render(texts.Forms.RESET_QUESTION),
            render(info),
            render(texts.Forms.RESET_FOLDER),
            render(texts.Forms.DONT_RESET),
        ):
            self.use_folder(new, reset)

    def copy_forms(self, old: Path, new: Path, reset: bool):
        """前のフォルダの様式を、裏のスレッドで新しいフォルダにコピーし、できたら新しいフォルダに替える。できなければ
        理由を示し、前のフォルダのままにする"""
        self.folder_task = texts.Forms.COPYING
        self.update_state()
        self.session.background.run(
            formsave.copy_forms,
            old,
            new,
            callback=lambda _result, error: self.forms_copied(new, reset, error),
        )

    def forms_copied(self, new: Path, reset: bool, error):
        self.folder_task = None
        if error is None:
            self.use_folder(new, reset)
            return
        self.update_state()
        widgets.message(
            self,
            render(texts.Common.APP_NAME),
            render(texts.Forms.COPY_FAILED),
            render(texts.file_error_reason(error)),
            warning=True,
        )

    def add_samples(self):
        """サンプルの様式を入れるかを尋ね（入れる様式の名前と年分を示す。既定は「入れる」）、入れるなら裏のスレッドで
        入れて読み直す"""
        if self.loading or self.folder_task:
            return
        folder = forms_choice().path
        text, info = formspresenter.samples_question(folder, forminstall.sample_items())
        if not widgets.confirm(
            self,
            render(texts.Common.APP_NAME),
            render(text),
            render(info),
            render(texts.Forms.ADD),
            render(texts.Forms.DONT_ADD),
            True,
        ):
            return
        self.folder_task = texts.Forms.SAMPLES_ADDING
        self.update_state()
        self.session.background.run(
            forminstall.add_samples,
            folder,
            callback=lambda result, error: self.samples_added(folder, result, error),
        )

    def samples_added(self, folder: Path, result, error):
        self.folder_task = None
        if error is not None:
            self.update_state()
            widgets.message(
                self,
                render(texts.Common.APP_NAME),
                render(texts.Forms.SAMPLES_FAILED),
                render(forminstall.error_text(error)),
                warning=True,
            )
            return
        # 入れなかった（ほかの PC が先に様式を保存した）ときも、読み直してその様式を出す
        _saved, warnings = result
        if warnings:
            widgets.message(
                self,
                render(texts.Common.APP_NAME),
                render(formspresenter.samples_added_text(folder, warnings)),
                "",
                warning=True,
            )
        self.reload()

    def use_folder(self, new: Path, reset: bool):
        """設定の様式のフォルダを替えて、読み直す"""
        set_value(FORMS_FOLDER_KEY, None if reset else str(new))
        self.reload()

    # 画面を開く

    def open_blackout(self, paths: list[Path] | None = None):
        """墨消しの画面を開く（閉じたら、この画面に戻る）。paths があれば、そのファイルを開く"""
        win = MainWindow(self.session)
        win.closed.connect(self.child_closed)
        self.child = win
        self.update_state()  # 言語を選ぶ欄を押せなくする
        win.show()
        self.hide()
        if paths:
            win.open_paths(paths)

    def open_forms(self):
        """様式の編集の画面を開く（閉じたら、この画面に戻り、一覧を読み直す）"""
        from .formswin import FormsWindow

        win = FormsWindow(self.session)
        win.closed.connect(self.child_closed)
        self.child = win
        self.update_state()  # 言語を選ぶ欄を押せなくする
        win.show()
        self.hide()

    def child_closed(self):
        self.child = None
        self.show()
        self.reload()

    def handle_message(self, files: list[str]):
        """後から起動したツールから通知が届いた：今出ている画面を前に出す。ファイルがあれば墨消しの画面で開く

        墨消しの画面なら、そこで開く（「作業を破棄しますか？」の確認は今のまま）。起動の画面なら、墨消しの画面を
        開いてから開く。様式の編集の画面なら、前に出すだけにして、墨消しの画面で開くよう知らせる。
        """
        win = self.child or self
        win.showNormal()
        win.raise_()
        win.activateWindow()
        paths = [Path(f) for f in files]
        if paths:
            self.open_message_files(paths)

    def open_message_files(self, paths: list[Path]):
        """後から起動したツールから届いたファイルを開く。確認のメッセージ・ファイルを選ぶダイアログ・右クリックの
        メニューが開いているあいだと、墨消しの画面がファイルを開いている途中・出力の途中は、終わるまで待つ
        （ダイアログを出しているあいだに開き直すと、確認の後の操作が別のファイルに効き、墨消しの画面が2つ開くことも
        あるため）"""
        child = self.child
        busy = isinstance(child, MainWindow) and (
            child.opening is not None or child.exporting
        )
        if widgets.dialog_open() or busy:
            QTimer.singleShot(MESSAGE_RETRY_MS, lambda: self.open_message_files(paths))
            return
        win = child or self
        if isinstance(self.child, MainWindow):
            if self.child.confirm_discard():
                self.child.open_paths(paths)
        elif self.child is None:
            self.open_blackout(paths)
        else:
            QMessageBox.information(
                win,
                render(texts.Common.APP_NAME),
                render(texts.Start.OPEN_IN_REVIEW),
            )

    def closeEvent(self, event):
        """ツールを終える（解析のプロセスを終える）

        様式を保存している途中は閉じない（後始末を飛ばして終えると、様式のフォルダのファイルが中途半端な状態で
        残るおそれがあるため）。起動の準備（解析のプロセスの立ち上げなど）が終わる前に閉じたときは、ジョブに
        入っていれば、ウィンドウを消して、終える前に書くものを書き終えてから、後始末を飛ばして終える
        （fast_exit）。動いている QThread を手放す後始末を通らないので、abort しない。子と孫のプロセスは、
        Windows がジョブごと終わらせる。ジョブに入れなかったときは、裏のスレッドが終わるのを待ってから終える。
        """
        if self.child is not None:
            event.ignore()
            return
        if self.session.background.running:
            QMessageBox.information(
                self,
                render(texts.Common.APP_NAME),
                render(texts.Start.BUSY_CLOSE),
            )
            event.ignore()
            return
        if self.session.preloading and winjob.active():
            self.hide()
            fast_exit()
            return
        self.session.shutdown()
        event.accept()


# ツールを終える前に書くもの（後始末を飛ばして終えるときも、ふつうに終えるときも、この順に行う）。
# 終えるときの処理を足すときは、ここに足す（後始末を飛ばして終えるときに、黙って飛ばされないように）
BEFORE_EXIT = (
    crashlog.clear_running,  # 「動いている」マーカーを消し、異常終了の記録に「終了」を書く
    crashlog.flush,  # 異常終了の記録を書き終える
)


def finish_before_exit() -> None:
    for step in BEFORE_EXIT:
        step()


def fast_exit() -> None:
    """終える前に書くものを書き終えてから、後始末を飛ばしてプロセスを終える（ジョブに入っているときだけ使う）"""
    finish_before_exit()
    os._exit(0)


def count_both(old: Path, new: Path) -> tuple[int, int, bool]:
    """前のフォルダと新しいフォルダの様式のファイルの数と、一方がもう一方の中にあるか（裏のスレッドで呼ぶ）"""
    return (
        formstore.count_forms(old),
        formstore.count_forms(new),
        formstore.overlaps(old, new),
    )


def main():
    """画面のプロセスを起動して、起動の画面を閉じるまで動かす"""
    nativecheck.no_error_dialogs()
    multiprocessing.freeze_support()  # exe にまとめたときに、解析のプロセスを動かすため
    # 画面の言語。起動の画面で選んだ言語、なければ Windows の表示の言語。前回の異常な終了の警告のメッセージを
    # 出す前に決める
    i18n.set_language(i18n.choose_language(prefs.saved_language()))
    # 異常終了の記録。pythonw.exe で起動しても、強制終了したときの理由が残るようにする
    log = crashlog.setup(crashlog.ROLE_SCREEN)
    crashlog.install_qt_handler()
    # タスク バーでツールのウィンドウを見分ける名前は、ウィンドウを作る前に付ける
    appicon.set_app_id()
    app = QApplication(sys.argv)
    app.setWindowIcon(appicon.app_icon())
    # Qt のアプリケーションの名前は、言語によらない内部の名前にする（画面に出す名前は render(texts.Common.APP_NAME)）。
    # 表示の名前（setApplicationDisplayName）は決めない。決めると、Qt がウィンドウの題名の後にその名前を
    # 足すことがあり、今の題名が変わるおそれがあるため（推測。Windows で確かめていない）
    app.setApplicationName(prefs.SETTINGS_NAME)
    app.setApplicationVersion(__version__)
    # 画面のプロセスのガベージコレクションは、画面のスレッドで行う（裏のスレッドで始まり、Qt の部品をそのスレッドで
    # 消さないため）。解析のプロセスは別の Python なので、自動のまま
    collector = guigc.start(app)  # noqa: F841  終わるまで持つ
    # 一度に1つだけ起動する。先に起動しているツールがあれば、前に出ることと開くファイルを伝えて
    # 終える（解析のプロセスを立ち上げる前に調べる）。ファイルのパスは、作業のフォルダが違うため絶対パスで渡す
    files = [str(Path(a).resolve()) for a in sys.argv[1:]]
    if instance.forward(files):
        crashlog.write(
            "forwarded the files to the running instance; this process exits"
        )
        crashlog.flush()
        return
    # 前のバージョンの設定のファイルの値を、新しい設定のファイルに移す（一度に1つだけ起動する確かめの後に、1つの画面だけが
    # 書くようにする）
    prefs.migrate()
    server = instance.Server()
    if not server.listen():
        crashlog.write("could not start listening for later launches")
    abnormal = crashlog.previous_abnormal()
    crashlog.mark_running()
    # 解析のプロセスなど、ツールが立ち上げるプロセスを、閉じたら終わるジョブに入れる（Windows）
    if reason := winjob.enter():
        crashlog.write(
            f"job: {reason} (on closing, wait for the background work before exiting)"
        )

    def excepthook(kind, value, tb):
        crashlog.write_exception("unhandled exception", kind, value, tb)
        if not crashlog.stderr_redirected():
            traceback.print_exception(kind, value, tb)
        QMessageBox.critical(
            None,
            render(texts.Common.APP_NAME),
            render(formspresenter.unexpected_error_text(kind, value)),
        )

    sys.excepthook = excepthook
    launcher = LauncherWindow()
    server.message.connect(launcher.handle_message)
    launcher.show()
    if abnormal and log is not None:
        QTimer.singleShot(
            0,
            lambda: QMessageBox.warning(
                launcher,
                render(texts.Common.APP_NAME),
                render(crashlog.abnormal_text(log)),
            ),
        )
    if files:  # 起動の引数のファイルは、墨消しの画面で開く
        launcher.open_blackout([Path(f) for f in files])
    code = app.exec()
    finish_before_exit()  # 閉じる操作で終わった
    sys.exit(code)
