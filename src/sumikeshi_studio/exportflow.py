# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""墨消しの画面の出力の流れ：出力先のフォルダを選ぶダイアログ、出力の前の確認、進み具合のダイアログと裏の出力、
作業ログ、結果の画面

出力の計画は exportplan.py、作業ログの1行は exportlog.py、出力の文は exportpresenter.py、墨消しした PDF を作る
処理は export.py（解析のプロセスで動かす）にある。
墨消しの画面とは、ExportHost に並べた属性を通して、開いたファイル・開き直したかを見分けるトークン・画面の状態の更新を共有する。
出力中か（exporting）と出力先（out_dir）は、このクラスが持つ。
"""

from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog, QWidget

from . import (
    exportlog,
    exportplan,
    exportpresenter,
    texts,
    widgets,
    wording,
    worklog,
)
from .i18n import render
from .prefs import OUTPUT_FOLDER_KEY, remembered_folder, set_value

if TYPE_CHECKING:
    from .review import Document


class ExportHost(Protocol):
    """出力の流れが使う、墨消しの画面の属性（墨消しの画面は、ダイアログの親にもなる QWidget）"""

    docs: list[Document]  # 開いたファイル
    token: object  # 開き直すたびに変わるトークン（ダイアログを出しているあいだに開き直していないかを確かめる）
    opening: Any  # 開くファイルとフォルダ（様式のフォルダを読み終わってから開き、開き終わるまで持つ）
    analyzer: Any  # 解析のプロセス（executor で墨消しを頼む）
    session: Any  # 画面どうしで共有する処理（keep で出力のスレッドを持たせる）

    def can_export(self) -> bool: ...

    def export_targets(self) -> list[Document]: ...

    def update_state(self) -> None: ...


class ExportFlow:
    """墨消しの画面の出力の流れ。window は墨消しの画面（ダイアログの親で、ExportHost の属性を持つ）"""

    def __init__(self, window: QWidget | ExportHost):
        self.window = window
        self.exporting = False
        self.out_dir: Path | None = None  # 出力先のフォルダ（結果の画面に示す）
        # 出力先のパスが長すぎて出力しなかったファイル（結果の画面に示す）
        self.too_long: list[Document] = []

    def export_dialog(self):
        if not self.window.can_export():
            return
        # 前に出力したフォルダ（なくなっていれば、出力するファイルのフォルダ）を最初に見せる
        start = remembered_folder(OUTPUT_FOLDER_KEY) or str(
            self.window.export_targets()[0].path.parent
        )
        token = self.window.token
        with widgets.dialog():
            name = QFileDialog.getExistingDirectory(
                self.window, render(texts.Export.PICK_FOLDER_TITLE), start
            )
        if (
            name and self.window.token is token
        ):  # ダイアログを出しているあいだに開き直していない
            self.export_to(Path(name))

    def export_to(self, folder: Path):
        """出力できるファイルを、folder の下に「元の名前_redacted.pdf」で出力する（開いたフォルダからの相対パスの
        フォルダを作る）

        出力の前に、exportpresenter.export_questions の文を、その順に1つずつ確かめる。
        """
        if self.exporting:
            return
        plan = exportplan.plan_export(self.window.docs, folder)
        if not plan.jobs:
            return
        if plan.refusal is not None:
            QMessageBox.warning(
                self.window,
                render(texts.Common.APP_NAME),
                render(exportpresenter.refusal_text(plan)),
            )
            return
        token = self.window.token
        for text in exportpresenter.export_questions(self.window.docs, plan):
            if not widgets.ask(
                self.window, render(texts.Common.APP_NAME), render(text)
            ):
                return
            # 確認のメッセージを出しているあいだに開き直していたら、出力しない
            if (
                self.window.token is not token
                or self.exporting
                or self.window.opening is not None
            ):
                return
        self.out_dir = folder
        self.too_long = [d for d, _ in plan.too_long]
        set_value(OUTPUT_FOLDER_KEY, str(folder))
        self.start_export(plan.jobs, plan.existing)

    def start_export(self, jobs: list[tuple[Document, Path]], replace: list[Path]):
        """jobs を出力する。replace は、上書きを確かめた出力先（計画のときにあったファイル。ほかの出力先は、出力の
        直前に同じ名前のファイルができていても置き換えない）"""
        # 出力するページ（削除したページを除く）の数
        total = sum(len(d.kept) for d, _ in jobs)
        dialog = QProgressDialog(
            render(texts.Export.EXPORTING), "", 0, total, self.window
        )
        dialog.setCancelButton(None)
        dialog.setWindowTitle(render(texts.Common.APP_NAME))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        results: list[str] = []
        problems: list[bool] = []
        th = self.window.session.exporter(
            jobs, replace
        )  # 墨消しする処理は解析のプロセスで

        def progress(done: int, _total: int, k: int, message) -> None:
            text = exportpresenter.progress_text(
                k + 1, len(jobs), jobs[k][0].label, message
            )
            dialog.setValue(done)
            dialog.setLabelText(render(text))

        th.progress.connect(progress)
        th.file_done.connect(
            lambda doc, out, rep, failure: self.file_exported(
                doc, out, rep, failure, results, problems
            )
        )
        th.all_done.connect(lambda: self.export_done(dialog, results, problems))
        self.exporting = True
        self.window.update_state()
        th.start()

    def file_exported(self, doc, out, report, failure, results, problems):
        """1ファイルの出力が終わったとき。作業ログを書き、結果の文を足す

        作業ログを書けなくても（作業ログのファイルを Excel で開いているなど）、結果の文は必ず足し、書けなかった理由を
        入れて「⚠」にする（例外を外へ出すと、そのファイルの結果の文が消えるため）。
        """
        if report is None:
            results.append(wording.failure_text(doc, failure.text))
            problems.append(True)
            return
        doc.exported = True
        log_error = exportlog.write_worklog(doc, out, report)
        results.append(exportpresenter.result_text(doc, out, report, log_error))
        problems.append(exportpresenter.result_warns(doc, log_error))

    def export_done(self, dialog, results, problems):
        dialog.close()
        self.exporting = False
        self.window.update_state()
        # 作業ログのフォルダは、パスを組み立てるだけでフォルダを作らないので、警告にしないときも求める
        r = exportpresenter.export_result(
            self.out_dir,
            results,
            problems,
            self.window.docs,
            worklog.shown_log_dir(),
            self.too_long,
        )
        result = widgets.ResultDialog(
            self.window,
            render(texts.Common.APP_NAME),
            render(r.text),
            r.warning,
            [(render(b), folder, render(failed)) for b, folder, failed in r.folders],
        )
        result.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        with widgets.dialog():
            result.exec()
