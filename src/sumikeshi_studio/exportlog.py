# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""作業ログの1行：出力した1ファイルについて、作業ログ（worklog.csv）に書く値を作って書く

墨消しの画面とコマンドラインの両方が使う。値は画面の言語によらない（ページの番号・数・様式の名前と版・OCR の名前）。
重いライブラリを読み込むモジュール（export）は、型の注釈でだけ読み込む。
"""

from pathlib import Path
from typing import TYPE_CHECKING

from . import crashlog, texts, worklog
from .message import Msg
from .review import (
    Document,
    count_boxes,
    deleted_pages,
    failed_pages,
    no_mask_pages,
    orientation_pages,
    review_pages,
    unviewed_pages,
)

if TYPE_CHECKING:
    from . import export
    from .formstore import FormSpec


def worklog_record(doc: Document, out: Path, report: export.ExportReport) -> dict:
    """作業ログの1行（日時と担当者は worklog.append が足す）。ページの番号は「, 」でつなぐ"""
    counts = count_boxes(doc.kept)  # 墨消しPDFに入れたページの分
    return {
        worklog.INPUT_FILE: str(doc.path),
        worklog.OUTPUT_FILE: str(out),
        worklog.PAGES: report.pages,
        worklog.FORM_FIELDS: counts.auto,
        worklog.FIELDS_OFF: counts.off,
        worklog.MANUAL_AREAS: counts.manual,
        worklog.PAGES_TO_REVIEW: page_list(review_pages(doc.pages)),
        worklog.PAGES_ORIENTATION: page_list(orientation_pages(doc.pages)),
        worklog.PAGES_NO_REDACTION: page_list(no_mask_pages(doc)),
        worklog.PAGES_NOT_ANALYZED: page_list(failed_pages(doc)),
        worklog.PAGES_NOT_VIEWED: page_list(unviewed_pages(doc)),
        worklog.DELETED_PAGES: page_list(deleted_pages(doc)),
        worklog.REDACTED_AREAS: report.masked,
        worklog.OCR: doc.engine_label,
        worklog.FORMS_USED: used_forms_text(doc),
        worklog.ALIGNMENT_POINTS: points_text(doc),
        worklog.LINE_MATCH: line_match_text(doc),
        worklog.LINE_BELOW: line_below_text(doc),
    }


def write_worklog(doc: Document, out: Path, report: export.ExportReport) -> Msg | None:
    """作業ログに1行書く。書けなければ理由の文（ファイルの操作の失敗の理由。texts.file_error_reason）を返す（書けたら
    None）

    作業ログのファイルを Excel で開いているなどで書けなくても、出力の結果は必ず知らせるため、例外を外へ出さない。
    """
    try:
        worklog.append(worklog_record(doc, out, report))
    except Exception as e:  # noqa: BLE001  どんな理由でも、結果の文に入れて知らせる
        crashlog.report_unexpected(e)
        return texts.file_error_reason(e)
    return None


def page_list(nums: list[int]) -> str:
    """作業ログに書くページの番号（1つずつ「, 」でつなぐ。続く番号もまとめない。「3〜5」とまとめると、4ページ目の
    番号を文字で探しても見つからないため）"""
    return ", ".join(str(n) for n in nums)


def used_forms_text(doc: Document) -> str:
    """作業ログの「使った様式」の列：墨消しPDFに入れたページで、範囲を使った様式"""
    used: dict[tuple, FormSpec] = {}
    for st in doc.kept:
        for spec in st.result.used if st.result else ():
            used.setdefault((spec.id, spec.revision), spec)
    return ", ".join(spec.log_label() for spec in used.values())


def points_text(doc: Document) -> str:
    """作業ログの「Alignment points」の列：墨消しPDFに入れたページのうち、見本との位置合わせで判別したページの、
    位置合わせの1段目の整合した点の数。「ページの番号: 点」を「, 」でつなぐ。帳票が2枚以上写ったページは、見つけた
    順の点を「/」でつなぐ"""
    return ", ".join(
        f"{st.number + 1}: {'/'.join(str(n) for n in st.result.points)}"
        for st in doc.kept
        if st.result is not None and st.result.points
    )


def line_match_text(doc: Document) -> str:
    """作業ログの「Line match」の列：墨消しPDFに入れたページのうち、バリエーションと決めたページの、罫線の一致度
    （見本の側の割合とページの側の割合を、この順に「/」でつなぐ。小数2桁）。「ページの番号: 値」を「, 」でつなぐ。
    見本と位置合わせできて、罫線の対応で置き直したページは、「Alignment points」の列にも値がある"""
    return ", ".join(
        f"{st.number + 1}: {'/'.join(f'{v:.2f}' for v in st.result.line_match)}"
        for st in doc.kept
        if st.result is not None and st.result.line_match is not None
    )


def line_below_text(doc: Document) -> str:
    """作業ログの「Line match below limit」の列：墨消しPDFに入れたページのうち、様式不明のままになり、罫線の一致度が
    下限に届かなかった候補があるページの、一致度と下限。「ページの番号: 見本の側の割合/ページの側の割合 < 下限
    (様式の識別子 r版)」を「, 」でつなぐ（小数2桁。例：「4: 0.41/0.55 < 0.70 (nta-fuyou-r9 r1)」）。その様式の用紙が
    様式不明になるときに、下限をどこまで下げれば判別されるかがわかる"""
    out = []
    for st in doc.kept:
        below = st.result.line_below if st.result is not None else None
        if below is not None:
            out.append(
                f"{st.number + 1}: {below.template:.2f}/{below.page:.2f} < "
                f"{below.limit:.2f} ({below.form_id} r{below.revision})"
            )
    return ", ".join(out)
