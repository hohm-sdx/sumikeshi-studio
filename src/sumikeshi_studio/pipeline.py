# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""1ページの解析：向きの判定（見本との位置合わせか OCR）→ 傾きの補正 → 帳票の判別と、見本との位置合わせ →（様式不明なら）
罫線の並びで、様式のバリエーションかを調べる
"""

import dataclasses
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from . import align, formcheck, forms, imaging, ocr, orientation, variants
from .boxes import Box, Source
from .formstore import UNKNOWN, Field, FormSpec, spec_key
from .notes import Note


@dataclass(eq=False)
class PageResult:
    quarter_turns: int  # 反時計回りの90度回転の回数
    skew: float  # 傾きの補正の角度（度）
    orientation_confident: bool  # False のときは向きを画面で確かめてもらう
    # 補正後の作業画像（グレー、WORK_DPI）。作業画像を手放した結果（without_work）では None
    work: np.ndarray | None
    boxes: list[Box]
    # 判別した様式の名前（forms.Located）。どの様式にも決まらなければ formstore.UNKNOWN（様式不明）
    form: str
    # 画面で確かめてほしいこと（様式不明、類似した様式を決められない、枠の線、写真のほかの用紙など）。種類と値で持ち、
    # 画面が表示するときに文にする（wording.note_text）。空なら、様式どおりに墨消しできる
    notes: tuple[Note, ...] = ()
    engine: ocr.Engine = ocr.Engine.RAPIDOCR  # 題名を読んだ OCR
    # 墨消しする範囲を使った様式（forms.Located。作業ログの「使った様式」に書く）
    used: tuple[FormSpec, ...] = ()
    # 印刷された枠の線が見つからない辺がある範囲の名前（forms.Located）
    unframed: tuple[str, ...] = ()
    # 枠の線を越えて書かれた記入がある範囲の名前（forms.Located）
    crossed: tuple[str, ...] = ()
    # 1枚目の用紙の部分で見本に類似した様式（点の多い順）
    similar: tuple[FormSpec, ...] = ()
    # 作業画像を手放した後も持つ、作業画像の高さ・幅（出力で範囲を元の解像度に換算するため）
    shape: tuple[int, int] | None = None
    # 位置合わせの1段目の整合した点の数（位置合わせできた用紙ごと。forms.Located）、バリエーションとして範囲を置いたか、
    # その罫線の一致度（見本の側の割合, ページの側の割合。variants。作業ログに書く）
    points: tuple[int, ...] = ()
    variant: bool = False
    line_match: tuple[float, float] | None = None
    # 様式不明のままになったページで、罫線の一致度が下限に届かなかった候補（forms.BelowLimit。作業ログに書く）
    line_below: forms.BelowLimit | None = None
    # ページの解像度（imaging.resolve で決めたもの。PDF のページは、開いただけでは決まっていないので、画面と
    # コマンドラインは、これでページの解像度を埋める）
    dpi: float | None = None

    @property
    def work_shape(self) -> tuple[int, int]:
        """作業画像の高さ・幅"""
        if self.shape is not None:
            return self.shape
        h, w = self.work.shape[:2]
        return (h, w)

    def sharing(self, specs: Sequence[FormSpec]) -> PageResult:
        """used・similar の様式を、specs の中の同じ版の様式（formstore.spec_key）のオブジェクトに置き換えた結果

        解析のプロセスから受け取った結果は、ページごとに様式の写しを持つ。様式は見本の罫線を持ち、1つ0.1〜0.2MB に
        なるので、ページの多いファイルで、画面のプロセスのメモリが増えないようにする。
        """
        same = {spec_key(s): s for s in specs}

        def pick(s: FormSpec) -> FormSpec:
            return same.get(spec_key(s), s)

        return dataclasses.replace(
            self,
            used=tuple(pick(s) for s in self.used),
            similar=tuple(pick(s) for s in self.similar),
        )

    def without_work(self) -> PageResult:
        """作業画像を持たない結果（範囲・向き・傾き・様式と、作業画像の高さ・幅だけを持つ）"""
        return dataclasses.replace(self, work=None, shape=self.work_shape)


def analyze(
    page: imaging.SourcePage,
    quarter_turns: int | None = None,
    engine: ocr.Engine = ocr.Engine.RAPIDOCR,
    *,
    formset: Sequence[FormSpec],
) -> PageResult:
    """ページを解析する。quarter_turns を指定すると、向きの判定をせずにその回転を使う

    向きは、まず見本との位置合わせで決め（帳票のページ）、成り立たなければ OCR で判定する。見本と位置合わせできずに
    様式不明になったページは、罫線の並びで、様式のバリエーションかを調べ、決まればその様式の欄に範囲を置く（variants）。
    見本と位置合わせできたページも、枠の線が見つからない欄があれば、罫線の並びで範囲を置いてみて、見つからない欄が
    減るときは置き換える（_by_lines）。
    engine は題名を読む OCR。90度単位の向きの判定は、常に RapidOCR で行う。
    formset は使う様式（この PC で使わない様式を除いたもの）。空なら、どのページも様式不明になる。
    """
    page = imaging.resolve(page)
    gray = imaging.render(page, dpi=imaging.WORK_DPI, gray=True)
    # 回さないかもしれないページは、回さないときの傾きを、向きを決めるあいだに別のスレッドで求めておく（傾きの推定は
    # 1ページの解析の時間の半分ほどかかり、OpenCV の処理のあいだは GIL を手放すので、位置合わせと同時に進む）
    may_stay = quarter_turns is None or quarter_turns % 4 == 0
    upright_skew = _Background(imaging.estimate_skew, gray) if may_stay else None
    features = align.page_features(gray) if may_stay else None
    up = _upright(gray, quarter_turns, formset, features)
    skew, work = _corrected(gray, up.quarter_turns, upright_skew)
    # 回さず、傾きも直さない（imaging.correct が回さない）ページは、作業画像が gray と同じ画素なので、向きを決める
    # ときの特徴点と位置合わせを使い回す
    same = up.quarter_turns % 4 == 0 and abs(skew) < imaging.SKEW_MIN_DEG
    loc = _located(
        work,
        engine,
        formset,
        up,
        features if same else None,
        up.hint_found if same else None,
    )
    return _page_result(loc, up, skew, work, engine, page.dpi)


class _Upright(NamedTuple):
    """ページの向き（_upright の結果）"""

    quarter_turns: int  # 反時計回りの90度回転の回数
    confident: bool  # 向きに自信があるか
    hint: (
        FormSpec | None
    )  # 向きを決めるときに位置合わせが成り立った様式（範囲を求めるときに先に試す）
    hint_found: (
        tuple | None
    )  # hint の (変換, 点)（作業画像が gray と同じときだけ、範囲を求めるときに使い回す）
    group: tuple  # hint と同じ用紙の部分に成り立った様式と点（2つ以上なら題名で決める）
    no_form: bool  # 向きを決めるときに、どの様式とも位置合わせが成り立たなかった


def _upright(
    gray: np.ndarray,
    quarter_turns: int | None,
    formset: Sequence[FormSpec],
    features: tuple | None,
) -> _Upright:
    """ページの向きを決める。quarter_turns を指定すれば、その回転を使う（画面で回転を指定した）。見本と位置合わせ
    できたページは、その変換から向きを決め、OCR で向きを判定しない。できなければ OCR で判定する"""
    if quarter_turns is not None:  # 画面で回転を指定した
        return _Upright(quarter_turns, True, None, None, (), False)
    if (found := align.upright_group(gray, formset, features)) is not None:
        turns, best, group = found
        return _Upright(turns, True, best[0].spec, best[1:], group, False)
    o = orientation.detect(gray)
    # 自信がないときは回さずに、画面で確かめてもらう
    return _Upright(
        o.quarter_turns if o.confident else 0, o.confident, None, None, (), True
    )


def _corrected(
    gray: np.ndarray, quarter_turns: int, upright_skew: _Background | None
) -> tuple[float, np.ndarray]:
    """回して傾きを直した作業画像と、その傾き。回さないページは、別のスレッドで求めておいた傾き（upright_skew）を使う"""
    turned = imaging.correct(gray, quarter_turns, 0)
    skew = (
        upright_skew.result()
        if upright_skew is not None and quarter_turns % 4 == 0
        else imaging.estimate_skew(turned)
    )
    work = imaging.correct(turned, 0, skew)  # work_image と同じ手順
    return skew, work


def _located(
    work: np.ndarray,
    engine: ocr.Engine,
    formset: Sequence[FormSpec],
    up: _Upright,
    features: tuple | None,
    hint_found: tuple | None,
) -> forms.Located:
    """作業画像の様式を判別し、範囲を置く。features と hint_found は、作業画像が向きを決めた画像と同じ画素のときだけ
    渡す（使い回す）"""
    if up.no_form:
        # 回して傾きを直した画像で全部の様式と位置合わせし直しても、特徴点（ORB）は回転によらないので、ほとんどの場合は
        # 向きを決めるときと同じく成り立たないと見込む（回した画像では見つかる特徴点が少し変わるので、成り立つかどうかの
        # 境目の様式では成り立つこともあり得る）。位置合わせし直さずに様式不明にする
        loc = forms.unknown()
    else:
        loc = forms.locate(
            work, engine, formset, up.hint, up.group, features, hint_found
        )
    if loc.form == UNKNOWN and formset:
        # 見本と位置合わせできないページは、様式のバリエーション（行の高さ・列の幅の違う申告書）かを、罫線の並びで調べる
        variant, below = variants.judge(work, formset, features)
        if variant is not None:
            loc = forms.from_variant(variant)
        elif below is not None:
            loc = forms.below_limit(loc, below)
    else:
        loc = _by_lines(loc, work)
    return loc


def _page_result(
    loc: forms.Located,
    up: _Upright,
    skew: float,
    work: np.ndarray,
    engine: ocr.Engine,
    dpi: float | None,
) -> PageResult:
    """解析の結果：範囲は、判別した様式の欄を自動の範囲にしたもの"""
    boxes = [
        Box(f.x, f.y, f.w, f.h, f.name, Source.AUTO, corners=f.corners)
        for f in loc.fields
    ]
    return PageResult(
        quarter_turns=up.quarter_turns,
        skew=skew,
        orientation_confident=up.confident,
        work=work,
        boxes=boxes,
        form=loc.form,
        notes=loc.notes,
        engine=engine,
        used=loc.used,
        unframed=loc.unframed,
        crossed=loc.crossed,
        similar=loc.similar,
        points=loc.points,
        variant=loc.variant,
        line_match=loc.line_match,
        line_below=loc.line_below,
        dpi=dpi,
    )


# 枠の線がすべて見つかったページで、罫線の対応で置いた位置が、位置合わせの結果からこの画素を超えてずれていたら、
# 罫線の対応での置き直しを試す。行の高さを帯ごとに変えた試験画像で、欄が隣の行の線に合ったページは13〜65画素、
# 見本と同じ作りのスキャン・行と列を変えて正しく置けたページ（163ページ）は、154ページが6画素以内だった
LINES_SHIFT = 6.0


def _by_lines(loc: forms.Located, work: np.ndarray) -> forms.Located:
    """見本と位置合わせできたページの結果 loc を、その様式のバリエーションとして罫線の対応で置いた結果に置き換える
    （置き換えるのはページの全部の欄。置き換えないときは loc のまま）

    行の高さ・列の幅だけが見本と違う用紙は、字の形が見本と同じだと位置合わせが成り立ち、欄が枠の線からずれたまま
    残るため。試すのは、次のすべてに合うページ。
    - 位置合わせできた用紙が1枚で、用紙についての注記がない（罫線の対応は、ページ全体を1枚の表として読む。類似した
      様式を題名で決められないページは、様式が決まっていない）。注記が、様式を判別できない用紙も写っていること
      （notes.NoteKind.OTHER_PAPER）だけのページは試す（行の高さ・列の幅が見本と違う用紙では、位置合わせの変換で移した
      見本の四隅がページの一部しか覆わず、残りをほかの用紙とみて、この注記が付くことがある。置き換えたときは、見本の
      用紙の四隅を罫線の対応で移した四角の外を調べ直し、印字のある用紙が写っていればこの注記を残し、写っていなければ
      外す。罫線のほとんどない別の用紙（カードの写しなど）は罫線の対応に効かないので、置き換えても、その用紙は
      墨消しされないまま残るため。調べる四角は、写真と判定したページでは、その用紙の余白の印刷まで広げない）
    - 様式が、罫線の並びを判別に使う様式で、見本の罫線を持つ
    - 用紙が歪んで写っていない（罫線の対応は、線が平行に並んだページを前提にする。歪みの判定は、ほかの条件に合う
      ページでだけ行う）

    枠の線が見つからない欄があるページは、罫線の対応で置くと見つからない欄が減るときに置き換える。線の薄いスキャンや
    白黒2値では、罫線の対応で置いても見つからない欄が減らず、見本と同じ作りの用紙の範囲を動かさずに済む。

    枠の線がすべて見つかったページも、欄が、高さの近い隣の行の線に合っていることがある（要確認が付かないまま、
    記入が墨消しの外に出る）。そこで、罫線だけを読み、見本の罫線との対応で置いた位置が、位置合わせの結果から
    LINES_SHIFT を超えてずれているページでだけ、罫線の対応で置き、線がすべて見つかって、枠の線に合わせた後の範囲も
    LINES_SHIFT を超えて違うときに置き換える。写真と判定したページでは、罫線を読まない（歪みの判定で外れるため）。
    """
    if len(loc.points) != 1 or (loc.paper_notes and not loc.other_paper_only):
        return loc
    spec = loc.used[0]
    if not variants.usable(spec):
        return loc
    if loc.unframed:
        found = _fewer_unframed(loc, work, spec)
    else:
        found = _off_by_row(loc, work, spec)
    if found is None:
        return loc
    variant, lines = found
    other_paper = (
        _other_paper_after(loc, work, spec, lines) if loc.other_paper_only else False
    )
    return dataclasses.replace(
        forms.from_variant(variant, other_paper),
        points=loc.points,
        similar=loc.similar,
    )


def _fewer_unframed(
    loc: forms.Located, work: np.ndarray, spec: FormSpec
) -> tuple[variants.Variant, variants.Model] | None:
    """枠の線が見つからない欄があるページ loc を、罫線の対応で置き直した結果と、読んだ罫線。見つからない欄が減らなければ
    （歪んで写っている、罫線を読めないときも）None"""
    if formcheck.distorted(work):
        return None
    lines = variants.page_model(work)
    if lines is None:
        return None
    variant = variants.relocate(work, spec, lines)
    if variant is None or len(variant.unframed) >= len(loc.unframed):
        return None
    return variant, lines


def _off_by_row(
    loc: forms.Located, work: np.ndarray, spec: FormSpec
) -> tuple[variants.Variant, variants.Model] | None:
    """枠の線がすべて見つかったページ loc の欄が、高さの近い隣の行の線に合っているとみたときに、罫線の対応で置き直した
    結果と、読んだ罫線。そうでなければ（写真、歪んで写っている、置き直しても線が見つからない欄があるときも）None"""
    if loc.photo:
        return None
    lines = variants.page_model(work)
    if lines is None or variants.placed_shift(spec, lines, loc.fields) <= LINES_SHIFT:
        return None
    if formcheck.distorted(work):
        return None
    variant = variants.relocate(work, spec, lines)
    if variant is None or variant.unframed:
        return None
    if _edge_shift(variant.fields, loc.fields) <= LINES_SHIFT:
        return None
    return variant, lines


def _other_paper_after(
    loc: forms.Located, work: np.ndarray, spec: FormSpec, lines: variants.Model
) -> bool:
    """罫線の対応で置き直したページで、見本の用紙の四隅を罫線の対応で移した四角の外に、印字のある用紙が写っているか

    調べる四角は、その用紙自身の余白の印刷まで広げる。写真と判定したページでは広げない（広げる上限の前提の、作業
    画像が用紙の実際の大きさであることが、写真では成り立たないため）
    """
    plain = variants.page_quad(spec, lines)
    quad = plain if loc.photo else variants.page_quad(spec, lines, work)
    return forms.other_paper_beside(work, quad, plain)


def _edge_shift(a: Sequence[Field], b: Sequence[Field]) -> float:
    """同じ順の範囲 a・b の、辺の位置の差の最大（画素）"""
    return max(
        max(
            abs(f.x - g.x),
            abs(f.y - g.y),
            abs(f.x + f.w - g.x - g.w),
            abs(f.y + f.h - g.y - g.h),
        )
        for f, g in zip(a, b, strict=True)
    )


def work_image(page: imaging.SourcePage, quarter_turns: int, skew: float) -> np.ndarray:
    """解析の結果の向きと傾きで、作業画像を元のファイルから描き直す（analyze が作る作業画像と画素まで同じ）

    墨消しの画面が、手放したページの作業画像を、表示するときに解析のプロセスに頼んで描き直す。
    """
    gray = imaging.render(page, dpi=imaging.WORK_DPI, gray=True)
    return imaging.correct(imaging.correct(gray, quarter_turns, 0), 0, skew)


class _Background:
    """関数を別のスレッドで呼び、result で結果を返す（例外は result で出す）。結果を使わないときは待たない"""

    def __init__(self, fn, *args):
        self._value = None
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, args=(fn, args), daemon=True)
        self._thread.start()

    def _run(self, fn, args):
        try:
            self._value = fn(*args)
        except BaseException as e:  # noqa: BLE001  result で呼んだ側に出す
            self._error = e

    def result(self):
        self._thread.join()
        if self._error is not None:
            raise self._error
        return self._value
