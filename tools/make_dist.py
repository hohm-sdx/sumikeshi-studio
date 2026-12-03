# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""配布用パッケージ（Windows 64ビット用、インターネットなしで導入できるもの）を ZIP で作る

Linux でも Windows でも作れる。作るときはインターネットに接続する（Python とライブラリを取得する）。
1. Windows 用の Python（python.org の embeddable package。Python Software Foundation の署名付き）を取得し、
   ここに書いた SHA-256 と照合して展開する。python314._pth に Lib\\site-packages を足す
2. uv.lock でバージョンを固定したライブラリの Windows 用の配布物を、SHA-256 を照合して python\\Lib\\site-packages に入れる。
   pypdfium2 は、wheels/ の配布物（pypdfium2 5.14.0 のソースと pdfium-binaries 8138 の PDFium で作ったもの）が入る。
   入れた pdfium.dll の SHA-256 も照合する
3. アプリ本体を同じ場所に入れ、使わない部分（ライブラリのアプリ・テスト、作った環境のパスを書いたスクリプトと記録）を除く。
   導入で入れる3様式と、アプリのアイコンのファイルが、リポジトリと同じ中身で入ったかを確かめる。
   ライブラリが読み込む Visual C++ のランタイムのうち、同梱されていないものを python フォルダにコピーする。
   site-packages の .py を、同梱の Python と同じ版の Python で .pyc（unchecked-hash）にする（インストールでは、展開した
   実行ファイルを起動しないので、.pyc はここで作る）
4. すべての .exe・.dll・.pyd の署名を osslsigncode で検証し、部品の台帳（src/sumikeshi_studio/parts.tsv。位置・ライブラリ・
   署名した組織・SHA-256）と比べ、違えば止める。署名した証明書の失効は、署名の中の証明書の CRL の配布先から make_dist が
   CRL を取って確かめる
5. packaging/zip/ の導入用のファイルを、表（ZIP_PLACES）のとおり、本体（導入先のフォルダになるもの）と外（アプリの利用者が
   展開して install.bat を動かすもの）に、フォルダの配置のまま加え（入口の .bat は一番上、PowerShell のスクリプトは
   scripts\\）、使い方の説明（packaging/ の USAGE-ja.txt・USAGE-en.txt）と、version.txt（バージョン・作った日・元のコミット・
   公開のソースの場所・Python と PDFium のバージョン。--public のときは元のコミットを書かない）と licenses\\ を、本体と外の
   両方に入れる
6. 本体を app\\app.zip にまとめ（中のパスは導入先のフォルダからの相対パス）、その大きさ・SHA-256・ファイルの数とバージョンを
   app\\app.json に書き、外を dist/sumikeshi-studio-<バージョン>-win64.zip にまとめる（app.zip は圧縮済みなので、
   圧縮せずに入れる。同じ名前の ZIP があれば、作らずに止める。作った日は、名前でなく version.txt の Built の行で示す）。install.ps1 が、app.json で app.zip を確かめてから、導入先に展開する

使い方（リポジトリの直下で。osslsigncode が PATH にないときは、環境変数 OSSLSIGNCODE で場所を渡す）:
    uv run python tools/make_dist.py [--public | --write-parts]
--public：公開用のパッケージにする。version.txt に元のコミット（Commit の行）を書かず、公開のソースの場所（Source の行）
だけを書く。コミットしていない変更があるとき・元のコミットが分からないときは作らない。元のコミットは、最後の出力に出す。
--write-parts：4. まで作り、部品の台帳を、作った部品の値で書き直して止める（ライブラリのバージョンを上げたとき。アプリが
使うか（used）は台帳の値を残し、台帳になかった部品は yes にする）。
"""

import argparse
import base64
import csv
import email
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from sumikeshi_studio import __version__
from sumikeshi_studio.nativecheck import (
    NO_SIGNER,
    PARTS,
    PARTS_FILE,
    SITE_PREFIX,
    Part,
    format_parts,
)
from sumikeshi_studio.version import MADE_PREFIX, VERSION_FILE

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "dist"
BUNDLED_FORMS = (
    ROOT / "src" / "sumikeshi_studio" / "bundled_forms"
)  # 導入で様式のフォルダに入れる3様式
# アプリのアイコン（ショートカットとアプリの一覧が指すアイコンのファイルと、画面に付ける PNG。tools/make_icons.py が作る）
ICONS = ROOT / "src" / "sumikeshi_studio" / "icons"
PYTHON_VERSION = "3.14.10"
PYTHON_FILE = f"python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_FILE}"
# python.org の配布の一覧（https://www.python.org/api/v2/downloads/release_file/?release=1171）にある SHA-256。
# バージョンを上げるときは、配布の一覧の値に書き直す
PYTHON_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
# Python が読み込む場所を決めるファイル。ここに書いた場所だけを読み込み、PYTHONPATH などの環境変数とレジストリを
# 使わない。embeddable package のものに、ライブラリの場所の1行を足す
PYTHON_PTH = "python314._pth"
SITE_LINE = "Lib\\site-packages"
# 画面のライブラリ（PySide6）のうち、配布用パッケージに残すもの（PySide6 のフォルダからの位置。ほかは除く。Visual C++ の
# ランタイムは VC_RUNTIME_FILES で別に残す）。アプリが使うモジュール（QT_MODULES）と、それらが動くのに要る DLL と
# プラグインだけにする。使わないモジュールの DLL には、ほかの第三者の部品と、GPL でしか使えないもの（Qt Quick
# Timeline など）があり、許諾文を調べて入れる手間と配布用パッケージの大きさが増えるため。DLL は、4つの .pyd から、インポート表と
# 遅延読み込みの表をたどれるものだけにする（残した DLL が除いた DLL を読み込むなら、prune_pyside が止める）。
# プラグインは、Qt が実行中に名前で探して読み込むので、インポート表に出ない。ウィンドウを出す qwindows と、既定の
# 見た目の qmodernwindowsstyle だけを残す（アプリは、画像の読み書き・SVG・TLS・翻訳・OpenGL を Qt で行わない。
# アイコンは書体の記号から描き、クリップボードの画像は qwindows が PNG・DIB を QtGui の組み込みの処理で読む）
# QtNetwork は、一度に1つだけ起動する仕組み（instance.py の QLocalServer・QLocalSocket）で使う
QT_MODULES = ("QtCore", "QtGui", "QtWidgets", "QtNetwork")
PYSIDE_KEEP = [
    "__init__.py",
    "_config.py",
    "_git_pyside_version.py",
    "py.typed",
    "PySide6_Essentials.json",
    "support/*.py",
    "pyside6.abi3.dll",
    *(f"{m}.pyd" for m in QT_MODULES),
    *(f"{m}.pyi" for m in QT_MODULES),
    *(f"Qt6{m[2:]}.dll" for m in QT_MODULES),
    "plugins/platforms/qwindows.dll",
    "plugins/styles/qmodernwindowsstyle.dll",
]
# shiboken6 のうち、C++ で拡張を作るためのもの（ヘッダー・CMake の設定・リンク用の .lib）。アプリは使わない
SHIBOKEN_UNUSED = ["include", "lib", "*.lib"]
# ZIP の中の先頭のフォルダの名前。エクスプローラーの「すべて展開」は ZIP と同じ名前のフォルダの中に
# 展開するため、ここを短くしてパスを短くする。バージョンと日付は ZIP の名前と version.txt に残す
FOLDER = "sumikeshi-studio"
NAME = "sumikeshi-studio"  # ZIP の名前の始まり
# 本体の ZIP（導入先のフォルダの中身）と、その値（大きさ・SHA-256・ファイルの数・バージョン）を書くファイル。外の FOLDER の
# 下の APP_DIR に置く
APP_DIR = "app"
APP_ZIP = "app.zip"
# 同梱の Python の標準ライブラリ（embeddable package の中。中身は .pyc）
STDLIB_ZIP = "python/python314.zip"
# site-packages の .pyc に埋め込むソースのパス（導入先のフォルダからの相対パス）。作った場所を埋め込むと、作るたびに中身が
# 変わる（読み込むときは、Python が実際のソースのパスに直す）
PYC_SOURCE_DIR = "python/Lib/site-packages"
APP_JSON = "app.json"
OUTER, APP = "outer", "app"  # ZIP_PLACES の、入れる場所
# ZIP の配布用パッケージの導入用のファイルを置くフォルダ
ZIP_FILES = ROOT / "packaging" / "zip"
# インストールの形によらない使い方の説明（packaging/ の直下）。展開したときにもインストールした後にも読めるように、外と
# 本体の両方に入れる
USAGE_DIR = ROOT / "packaging"
USAGE_FILES = ("USAGE-ja.txt", "USAGE-en.txt")
# packaging/zip/ の導入用のファイル（packaging/zip/ からの相対パス）を入れる場所：外（配布用パッケージの一番上。アプリの利用者が展開して
# install.bat を動かす）と本体（app.zip。導入先のフォルダになる）。README は、展開したときにもインストールした後にも読める
# ように、両方に入れる。packaging/zip/ のファイルは、どれもこの表に書く（書いていないファイルがあれば、作らずに止める）
ZIP_PLACES = {
    "install.bat": (OUTER,),
    "scripts/install.ps1": (OUTER,),
    # install.bat と uninstall.bat が PowerShell を探す共通の .bat
    "scripts/find_powershell.bat": (OUTER, APP),
    # install.ps1 と uninstall.ps1 が読み込む共通の処理
    "scripts/common.ps1": (OUTER, APP),
    "README-ja.txt": (OUTER, APP),
    "README-en.txt": (OUTER, APP),
    "uninstall.bat": (APP,),
    "scripts/uninstall.ps1": (APP,),
    "start.bat": (APP,),
    "sumikeshi-cli.bat": (APP,),
}
PRODUCT = (
    "Sumikeshi Studio"  # version.txt の1行目に書くアプリの名前（言語によらない名前）
)
# ライブラリのうち、アプリの動作中に読み込まれない部分（モデルを変換するツールと、ライブラリ自身のテスト）。
# パスが長いため除く
# RapidOCR の推論の部分のうち、onnxruntime のほかのもの（PyTorch・Paddle など）も、アプリは使わない
# （その種類を選んだときだけ読み込む作り）。PyTorch の部分は、.pyc に変換するときに
# SyntaxWarning（"\d" is an invalid escape sequence）を出す（配布物の .py の中で唯一）
RAPIDOCR_ENGINES = "rapidocr/inference_engine"
SITE_UNUSED_DIRS = [
    "onnxruntime/tools",
    *(
        f"{RAPIDOCR_ENGINES}/{name}"
        for name in ("pytorch", "paddle", "openvino", "tensorrt", "mnn")
    ),
]
SITE_UNUSED_NAMES = {"tests", "test"}
# ライブラリのうち、アプリが使わないファイル。OpenCV の動画の部品は FFmpeg（LGPL-2.1）を含み、アプリは動画の機能を
# 使わない。PyYAML の C の部品（_yaml）は、なければ PyYAML が同じ配布物の Python の実装を使う（RapidOCR の設定を読む
# omegaconf は CSafeLoader の代わりに SafeLoader を使う）。どちらも署名がなく、スマート アプリ コントロールに止められる
# ことがあるため除く
SITE_UNUSED_FILES = ["cv2/opencv_videoio_ffmpeg*.dll", "yaml/_yaml.*.pyd"]
# Python だけの配布物（py3-none-any）を入れるライブラリ。uv export の一覧の SHA-256 を、uv.lock にあるその配布物のもの
# だけにして入れる（--require-hashes で、その配布物だけが入る）。Windows 用の配布物の .pyd は署名がなく、スマート アプリ
# コントロールに止められることがあるため。Windows 用の配布物の .py は、改行のほかは同じ
PURE_PACKAGES = ("charset-normalizer",)
# site-packages の直下の、アプリが使わないもの。bin は uv pip install --target が作るコマンドのスクリプトで、1行目に作った
# 環境のパスが書かれ、Windows では動かない。.lock は uv の作業用のロックファイル
SITE_UNUSED_TOP = ["bin", ".lock", "README.txt"]
# 作ったときのパス（file:///tmp/…）を書いた記録。アプリは読まない
BUILD_RECORDS = "direct_url.json"
# 配布用パッケージに入れてはいけないライブラリ（GNU AGPL の PyMuPDF。アプリは pypdfium2 を使う）。入っていたら、作るのを止める
FORBIDDEN = re.compile(
    r"^(pymupdf|fitz|pymupdf_layout|pymupdf4llm)([-_.].*)?$", re.IGNORECASE
)
# Visual C++ のランタイム（Windows に含まれず、端末に入っているとは限らない DLL）
VC_RUNTIME = re.compile(
    r"^(msvcp140(_\d+)?|vcruntime140(_\d+)?|concrt140|vcomp140)\.dll$", re.IGNORECASE
)
# 配布用パッケージの中の Visual C++ のランタイムの名前。読み込む部品のない vccorlib140・vcamp140・msvcp140_codecvt_ids と、
# numpy・shapely が名前に「-」と16進の文字を付けて同梱するものも含める。バージョンを上げたときに見慣れない名前のランタイムが
# 入っても、Microsoft の条件の文の対象から漏れないよう、始まりだけで決める
VC_RUNTIME_FILES = re.compile(
    r"^(msvcp140|vcruntime140|concrt140|vcomp140|vccorlib140|vcamp140).*\.dll$",
    re.IGNORECASE,
)
# 配布用パッケージの直下の licenses フォルダ。make_dist が、リポジトリの licenses/ の全文（依存先が自分では持っていないもの）、
# 依存先の配布物にあるライセンスのファイル（配布物の名前のフォルダにコピーする）、一覧（LICENSE_INDEX）を入れる。配布物に
# ある全文をリポジトリにコピーしないのは、バージョンを上げるたびに古くなるため。リポジトリの licenses/ の対応表
# （LICENSE_TARGETS）に、全文ごとの対象を書く
LICENSE_DIR = "licenses"
LICENSE_TARGETS = "targets.tsv"
LICENSE_INDEX = "index.txt"
# 原文のまま置き、SHA-256 を照合する全文（gnu.org の gpl-3.0.txt・lgpl-3.0.txt、apache.org の LICENSE-2.0.txt）
LICENSE_TEXTS = {
    "GPL-3.0.txt": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
    "LGPL-3.0.txt": "e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118",
    "Apache-2.0.txt": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
}
# 配布物の中のライセンスのファイル：RECORD にあるファイルのうち、dist-info の licenses フォルダ（PEP 639）の中の
# ものと、名前がこれに当たるもの（パッケージのフォルダに置く onnxruntime・cv2 と、dist-info の直下に置く配布物がある）
LICENSE_FILE_NAME = re.compile(
    r"^(licen[cs]e|copying|notice|thirdpartynotices|third[-_]party|authors)",
    re.IGNORECASE,
)
# アプリ自身のライセンス（AGPL-3.0-only）の全文と、AGPL-3.0 の第7条の追加の許可。リポジトリの直下に置き、
# pyproject.toml の license-files で配布物の dist-info に入る。全文は gnu.org の agpl-3.0.txt の原文のまま置き、
# SHA-256 を照合する
PROJECT = "sumikeshi-studio"
PROJECT_LICENSE = "LICENSE"
PROJECT_LICENSE_SHA256 = (
    "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"
)
PROJECT_LICENSE_EXCEPTION = "LICENSE-EXCEPTION.txt"

# 配布用パッケージに入れる pdfium.dll の SHA-256（pdfium-binaries の chromium/8138 の pdfium-win-x64.tgz の bin/pdfium.dll）。
# pypdfium2 は wheels/ の配布物を uv.lock の SHA-256 で入れるが、PyPI の同じバージョンの配布物（中の PDFium は 156.0.8076）と
# 取り違えないよう、入れた後に照合する。PDFium のバージョンを上げるときは書き直す
PDFIUM_DLL_SHA256 = "71a3e63e6ab8f5746a0fc9de9bc3d0c0dc07eb60990dfd37d9db7fc891821943"

# ---- 署名の決まり
# 署名の確認で使う CRL。CDP_LINE は、osslsigncode verify -ignore-cdp
# の出力の、取らなかった CRL の配布先の行。CRL_ROUNDS は、配布先を集めるために部品を流す回数の上限
# （新しい配布先が出続けるときに止めるため）。CRL_TIMEOUT は、CRL を取るときに待つ秒数
CDP_LINE = re.compile(
    r"^Ignored (?:TSA's )?CRL distribution point: (\S+)\s*$", re.MULTILINE
)
CRL_ROUNDS = 5
CRL_TIMEOUT = 60
PEM_CRL_BEGIN = b"-----BEGIN X509 CRL-----"
PEM_CRL_END = b"-----END X509 CRL-----"
# 配布用パッケージの中の .exe・.dll・.pyd は、部品の台帳（nativecheck.PARTS）のとおりであること（署名のあるものは、検証が
# 通ること）。台帳の署名のない部品は、アプリの起動のときにも確かめる。外れたら配布用パッケージを作るのを止める
PE_SUFFIXES = (".exe", ".dll", ".pyd")
UNKNOWN_LIBRARY = "?"


def pure_hashes(lock_text: str, names=PURE_PACKAGES) -> dict[str, str]:
    """uv.lock の中の、names のライブラリの Python だけの配布物（-py3-none-any.whl）の SHA-256（"sha256:…"）。
    1つでなければ止める"""
    packages = tomllib.loads(lock_text)["package"]
    found = {}
    for name in names:
        wheels = [
            w
            for p in packages
            if p["name"] == name
            for w in p.get("wheels", [])
            if w["url"].endswith("-py3-none-any.whl")
        ]
        if len(wheels) != 1:
            sys.exit(
                f"uv.lock に、{name} の Python だけの配布物（py3-none-any）が1つではありません（{len(wheels)}個）"
            )
        found[name] = wheels[0]["hash"]
    return found


def keep_pure_hashes(requirements: str, hashes: dict[str, str]) -> str:
    """uv export の一覧（requirements.txt の形）で、hashes の名前の項目の --hash の行を、その SHA-256 の1行だけにする。
    項目がなければ止める"""
    out: list[str] = []
    current = None
    done = set()
    for line in requirements.splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            name = re.split(r"[\s=<>!~;\[\\]", line, maxsplit=1)[0].lower()
            current = name if name in hashes else None
            if current is not None:
                out += [line, f"    --hash={hashes[current]}"]
                done.add(current)
                continue
        if current is not None and line.lstrip().startswith("--hash="):
            continue
        out.append(line)
    if missing := sorted(set(hashes) - done):
        sys.exit(f"uv export の一覧に、{'、'.join(missing)} がありません")
    return "\n".join(out) + "\n"


def uv(*args: str) -> None:
    subprocess.run([shutil.which("uv") or "uv", *args], check=True, cwd=ROOT)


def download(url: str, dest: Path) -> Path:
    # 標準の名乗り（Python-urllib）は、配布元が 403 で断ることがあるため、名乗りを替える
    req = urllib.request.Request(
        url, headers={"User-Agent": "sumikeshi-studio-make-dist"}
    )
    with urllib.request.urlopen(req) as r, dest.open("wb") as f:
        shutil.copyfileobj(r, f)
    return dest


def fetch_python(work: Path) -> Path:
    """Windows 用の Python（embeddable package）を取得して照合し、展開したフォルダを返す。python314._pth に
    ライブラリの場所を足し、その場所を作る"""
    archive = download(PYTHON_URL, work / PYTHON_FILE)
    actual = sha256(archive)
    if actual != PYTHON_SHA256:
        sys.exit(
            f"Python の SHA-256 が、python.org の配布の一覧の値と合いません: {actual}"
        )
    python = work / "python"
    with zipfile.ZipFile(archive) as z:
        z.extractall(python)
    add_site_line(python / PYTHON_PTH)
    (python / "Lib" / "site-packages").mkdir(parents=True)
    return python


def add_site_line(pth: Path) -> None:
    """python314._pth に、ライブラリの場所（Lib\\site-packages）の行を足す。import site の行は足さない（site の処理と
    ユーザーの site-packages を使わない）"""
    lines = pth.read_text("utf-8").splitlines()
    if SITE_LINE not in lines:
        at = next((i for i, line in enumerate(lines) if not line.strip()), len(lines))
        lines.insert(at, SITE_LINE)
    pth.write_text("\r\n".join(lines) + "\r\n", "utf-8")


def remove_build_leftovers(site: Path) -> list[str]:
    """アプリが使わない、作った環境のパスを書いたスクリプトと記録を除く。除いたものの site-packages からのパスを返す"""
    removed = []
    for name in SITE_UNUSED_TOP:
        p = site / name
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
        else:
            continue
        removed.append(name)
    for p in sorted(site.glob(f"*.dist-info/{BUILD_RECORDS}")):
        p.unlink()
        removed.append(p.relative_to(site).as_posix())
    return removed


def parse_verify(text: str) -> tuple[str | None, bool]:
    """osslsigncode verify の出力から、署名者の組織（証明書の O）と、検証が通ったかを読む。署名がなければ (None, False)。
    組織を読めなければ ""（2.9-2 と 2.16 は、署名の後に書き換えたファイルでは署名者の節を出さずに終わる）"""
    if "No signature found" in text:
        return None, False
    # 2.9-2 と 2.16 は「Signer's certificate:」と「Signer #0:」のあいだに「------------------」の行を出す（2.5-4 は
    # 出さない）。ほかの行を飛び越えないよう、区切りの行だけを許す（タイムスタンプの署名者の Subject を拾わないため）
    signer = re.search(
        r"Signer's certificate:\s*(?:-+\s*)?Signer #0:\s*Subject: (.*)", text
    )
    org = subject_org(signer[1]) if signer else None
    ok = "Signature verification: ok" in text and text.rstrip().endswith("Succeeded")
    return (org or ""), ok


def subject_org(subject: str) -> str | None:
    """証明書の Subject の値から、組織（O）を読む。読めなければ None。2.9-2 は「/C=…/O=…/CN=…」の形で出し、2.16 は
    RFC 2253 の形（「CN=…,O=…,C=…」。値の中の「,」などは、前に「\\」を付ける）で出す"""
    if subject.startswith("/"):
        org = re.search(r"/O=([^/\n]+)", subject)
        return org[1].strip() if org else None
    for part in split_unescaped(subject, ","):
        key, *value = split_unescaped(part, "=")
        if value and key.strip() == "O":
            return re.sub(r"\\(.)", r"\1", "=".join(value)).strip()
    return None


def split_unescaped(text: str, sep: str) -> list[str]:
    """text を、前に「\\」の付いていない sep で分ける（「\\」の印は残す）"""
    parts, start, i = [], 0, 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == sep:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return parts


def verify_output(path: Path, tool: str, roots: str, crls: Path | None) -> str:
    """ファイルの署名を、Microsoft の Trusted Root Program のルート証明書（roots）で検証した osslsigncode の出力
    （タイムスタンプも）。CRL は配布先から取らず（-ignore-cdp）、crls（PEM の束）があれば渡す。
    make_dist は、osslsigncode verify を部品ごとに起動する。osslsigncode は、取った CRL を残さない。CRL の取得を
    osslsigncode に任せると、同じ CRL を部品ごとに取ることになる。そのため、CRL は make_dist が配布先ごとに1回だけ
    取って渡す"""
    args = [tool, "verify", "-in", str(path), "-CAfile", roots, "-TSA-CAfile", roots]
    args.append("-ignore-cdp")
    if crls is not None:
        args += ["-CRLfile", str(crls), "-TSA-CRLfile", str(crls)]
    r = subprocess.run(
        args,
        check=False,  # 署名がないと 1 で終わる。結果は出力から読む
        capture_output=True,
        text=True,
        errors="replace",
    )
    return r.stdout + r.stderr


def crl_urls(text: str) -> list[str]:
    """osslsigncode verify -ignore-cdp の出力から、取らなかった CRL の配布先の URL（署名とタイムスタンプ）を読む"""
    return CDP_LINE.findall(text)


def crl_pem(url: str, data: bytes) -> bytes:
    """取った CRL を PEM にする。DER（先頭が SEQUENCE で、DER の長さが大きさと合う）か PEM の CRL でなければ止める。
    CRL の署名と期限は osslsigncode が確かめる"""
    if data.lstrip().startswith(PEM_CRL_BEGIN) and PEM_CRL_END in data:
        return data.strip() + b"\n"
    if len(data) > 2 and data[0] == 0x30:
        if data[1] < 0x80:
            length = 2 + data[1]
        else:
            n = data[1] & 0x7F
            length = 2 + n + int.from_bytes(data[2 : 2 + n]) if 0 < n <= 4 else -1
        if length == len(data):
            b64 = base64.b64encode(data)
            lines = [b64[i : i + 64] for i in range(0, len(b64), 64)]
            return b"\n".join([PEM_CRL_BEGIN, *lines, PEM_CRL_END]) + b"\n"
    sys.exit(f"CRL の配布先から、CRL ではないものが返りました：{url}")


def fetch_crl(url: str) -> bytes:
    """CRL を取る（通信の失敗は OSError。collect_crls が URL と理由を出して止める）"""
    req = urllib.request.Request(
        url, headers={"User-Agent": "sumikeshi-studio-make-dist"}
    )
    with urllib.request.urlopen(req, timeout=CRL_TIMEOUT) as r:
        return r.read()


def pe_files(bundle: Path) -> list[Path]:
    """配布用パッケージ（bundle の下）のすべての .exe・.dll・.pyd"""
    return [
        p
        for p in sorted(bundle.rglob("*"))
        if p.suffix.lower() in PE_SUFFIXES and p.is_file()
    ]


def collect_crls(
    bundle: Path,
    verify: Callable[[Path, Path | None], str],
    fetch: Callable[[str], bytes],
    crls: Path,
    limit: int = CRL_ROUNDS,
) -> tuple[list[str], int]:
    """配布用パッケージの部品を流して CRL の配布先の URL を集め、取った CRL を crls（PEM の束）にまとめる。
    verify(部品, 束) は osslsigncode の出力を返す。束がまだ空の1回目は、束を渡さない（None）。
    新しい URL を出した部品だけを流し直し、新しい URL が出なくなるまでくり返す（流すのは limit 回まで）。
    Python の部品は、タイムスタンプの CRL がないとタイムスタンプの検証が通らず、署名の CRL の配布先まで進まない
    ため、1回では集まらない。取った URL と、流した回数を返す。ここでの結果は合否に使わない（check_bundle）"""
    urls: list[str] = []
    pending = pe_files(bundle)
    for count in range(1, limit + 1):
        found: dict[str, list[Path]] = {}
        for p in pending:
            for url in crl_urls(verify(p, crls if urls else None)):
                if url not in urls:
                    found.setdefault(url, []).append(p)
        if not found:
            return urls, count
        if count == limit:
            break
        for url in sorted(found):
            if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
                sys.exit(f"CRL の配布先が http・https ではありません：{url}")
            try:
                data = fetch(url)
            except (OSError, ValueError) as e:
                sys.exit(f"CRL を取れませんでした：{url}（{e}）")
            with crls.open("ab") as f:
                f.write(crl_pem(url, data))
            urls.append(url)
        pending = sorted({p for ps in found.values() for p in ps})
    lines = [
        f"CRL の配布先を、{limit}回流しても集め終わりませんでした。残った URL と部品："
    ]
    for url, ps in sorted(found.items()):
        names = "、".join(p.relative_to(bundle).as_posix() for p in ps)
        lines.append(f"{url}：{names}")
    sys.exit("\n".join(lines))


def check_bundle(
    bundle: Path,
    verify: Callable[[Path, Path | None], str],
    fetch: Callable[[str], bytes],
    crls: Path,
    libraries: dict[str, str],
    parts: Sequence[Part],
) -> tuple[Counter, list[str], list[str], int, list[Part]]:
    """CRL を集めてから、集め終わった束を渡して全部の部品を流し直し、部品を台帳と比べる。
    合否を、束を渡さない1回目や集める途中の回の結果に左右させないため（1回目は CRL を確かめないので、
    CRL の配布先を持たない証明書の部品は、束を渡さなければ通ってしまう）。
    発行先ごとの数、台帳から外れたものの文、取った CRL の URL、集めるのに流した回数、作った部品の台帳を返す"""
    urls, count = collect_crls(bundle, verify, fetch, crls)
    final = crls if urls else None
    counts, problems, found = check_signatures(
        bundle, lambda p: parse_verify(verify(p, final)), libraries, parts
    )
    return counts, problems, urls, count, found


def check_signatures(
    bundle: Path,
    verify: Callable[[Path], tuple[str | None, bool]],
    libraries: dict[str, str],
    parts: Sequence[Part],
) -> tuple[Counter, list[str], list[Part]]:
    """配布用パッケージ（bundle の下の FOLDER）のすべての .exe・.dll・.pyd を、部品の台帳 parts と比べる（位置・ライブラリ・
    署名した組織・SHA-256）。署名のあるものは、検証が通ること。署名がなくアプリが使うものは、site-packages の中にあること。
    libraries は、部品（FOLDER からの位置）→ 入れたライブラリ。発行先ごとの数と、外れたものの文の一覧と、作った部品の台帳（アプリが使うかは、台帳の値。台帳にない部品は使うとする）を返す"""
    listed = {p.path: p for p in parts}
    counts: Counter = Counter()
    problems = []
    found = []
    for p in pe_files(bundle):
        rel = p.relative_to(bundle).as_posix().removeprefix(f"{FOLDER}/")
        org, ok = verify(p)
        signer = NO_SIGNER if org is None else org
        shown = signer or "（読めない）"
        old = listed.pop(rel, None)
        now = Part(
            rel,
            libraries.get(rel, UNKNOWN_LIBRARY),
            signer,
            old.used if old else True,
            sha256(p),
        )
        found.append(now)
        if org is not None and not ok:
            # 署名の後に書き換えたファイルなど
            problems.append(
                f"署名の検証が通らない（{org or '発行先を読めない'}）：{rel}"
            )
        if old is None:
            problems.append(f"台帳にない部品（{now.library}。署名 {shown}）：{rel}")
            continue
        for label, want, have in (
            ("ライブラリ", old.library, now.library),
            ("署名した組織", old.signer, signer),
            ("SHA-256", old.sha256, now.sha256),
        ):
            if want != have:
                problems.append(
                    f"台帳と違う（{label}：台帳は {want}、実際は {have or '（読めない）'}）：{rel}"
                )
        if signer == NO_SIGNER and now.used and not rel.startswith(SITE_PREFIX):
            # 起動のときの部品の確認は、site-packages の下の部品だけを確かめる（nativecheck.start_parts）
            problems.append(
                f"署名のない部品が site-packages の外にある（起動のときの部品の確認で確かめられない）：{rel}"
            )
        if org is None:
            counts["署名なし"] += 1
        elif org and ok:
            counts[org] += 1
    for rel in sorted(listed):
        problems.append(f"台帳にある部品が見つからない：{rel}")
    return counts, problems, found


def part_libraries(base: Path, copied: dict[Path, Path]) -> dict[str, str]:
    """本体のフォルダ base の .exe・.dll・.pyd（base からの位置）→ 入れたライブラリとバージョン。site-packages の部品は
    配布物の RECORD で、python フォルダにコピーした Visual C++ のランタイム（copied）はコピー元で決め、ほかの python フォルダの
    部品は同梱の Python とする。決まらない部品は入れない"""
    site = base / SITE_PREFIX
    owner = {
        f"{SITE_PREFIX}{rel}": f"{d['name']} {d['version']}"
        for d in read_dists(site)
        for rel in d["record"]
    }
    for dst, src in copied.items():
        if (lib := owner.get(src.relative_to(base).as_posix())) is not None:
            owner[dst.relative_to(base).as_posix()] = lib
    libraries = {}
    for p in pe_files(base):
        rel = p.relative_to(base).as_posix()
        if rel in owner:
            libraries[rel] = owner[rel]
        elif rel.startswith("python/") and not rel.startswith(SITE_PREFIX):
            libraries[rel] = f"Python {PYTHON_VERSION}"
    return libraries


def signature_tool() -> tuple[str, str]:
    """osslsigncode の場所と、Microsoft の Trusted Root Program のルート証明書のファイル（mscerts）"""
    tool = os.environ.get("OSSLSIGNCODE") or shutil.which("osslsigncode")
    if not tool:
        sys.exit(
            "osslsigncode が見つかりません。入れるか（上流の GitHub のリリース "
            "https://github.com/mtrojnar/osslsigncode/releases のビルド済みのバイナリ）、"
            "環境変数 OSSLSIGNCODE で場所を渡してください"
        )
    import mscerts

    return tool, mscerts.where()


def dll_imports(data: bytes, delayed: bool = False) -> list[str]:
    """Windows の実行ファイル（64ビットの .dll・.pyd）が読み込む DLL の名前を、インポート表から返す。delayed なら、
    遅延読み込みの表の DLL も足す"""
    if data[:2] != b"MZ":
        return []
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe : pe + 4] != b"PE\0\0":
        return []
    nsec = struct.unpack_from("<H", data, pe + 6)[0]
    optsize = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    if struct.unpack_from("<H", data, opt)[0] != 0x20B:  # 64ビット（PE32+）だけを扱う
        return []
    imp_rva = struct.unpack_from("<I", data, opt + 120)[0]
    sections = []
    for i in range(nsec):
        vsize, va, rawsize, rawptr = struct.unpack_from(
            "<IIII", data, opt + optsize + 40 * i + 8
        )
        sections.append((va, max(vsize, rawsize), rawptr))

    def offset(rva: int) -> int | None:
        for va, size, raw in sections:
            if va <= rva < va + size:
                return rva - va + raw
        return None

    def read(table_rva: int, size: int, name_at: int) -> list[str]:
        """表（1項目 size バイト。DLL の名前の位置は項目の name_at バイト目）の DLL の名前"""
        names, p = [], offset(table_rva) if table_rva else None
        while p is not None:
            name_rva = struct.unpack_from("<I", data, p + name_at)[0]
            q = offset(name_rva) if name_rva else None
            if q is None:
                break
            names.append(data[q : data.index(b"\0", q)].decode("ascii"))
            p += size
        return names

    names = read(imp_rva, 20, 12)
    if delayed:
        names += read(struct.unpack_from("<I", data, opt + 216)[0], 32, 4)
    return names


def prune_pyside(site: Path) -> list[tuple[str, int]]:
    """PySide6 のうち、PYSIDE_KEEP と Visual C++ のランタイムのほかを除き、shiboken6 から SHIBOKEN_UNUSED を除く。
    除いたファイルの site-packages からの位置と大きさを返す。残した .pyd・.dll が、除いた DLL を読み込む
    （インポート表か遅延読み込みの表にある）なら止める"""
    pyside = site / "PySide6"
    keep = {p for pattern in PYSIDE_KEEP for p in pyside.glob(pattern)}
    keep |= {p for p in pyside.iterdir() if VC_RUNTIME_FILES.match(p.name)}
    targets = [p for p in pyside.rglob("*") if p.is_file() and p not in keep]
    for pattern in SHIBOKEN_UNUSED:
        for p in (site / "shiboken6").glob(pattern):
            targets += [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
    removed = sorted(
        (p.relative_to(site).as_posix(), p.stat().st_size) for p in targets
    )
    gone = {p.name.lower() for p in targets}
    for p in targets:
        p.unlink()
    # 空になったフォルダを、深いものから消す
    for root in (pyside, site / "shiboken6"):
        for d in sorted(root.rglob("*"), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    left = [
        p for root in (pyside, site / "shiboken6") for p in root.rglob("*")
        if p.suffix.lower() in (".dll", ".pyd") and p.is_file()
    ]  # fmt: skip
    gone -= {p.name.lower() for p in left}
    problems = [
        f"{p.relative_to(site).as_posix()} が {name} を読み込みます"
        for p in left
        for name in dll_imports(p.read_bytes(), delayed=True)
        if name.lower() in gone
    ]
    if problems:
        sys.exit(
            "\n".join(["PySide6 から、残した部品が使う DLL を除きました：", *problems])
        )
    return removed


def provide_vc_runtime(python: Path, site: Path) -> dict[Path, Path]:
    """ライブラリが名前どおりに読み込む Visual C++ のランタイムのうち、同じフォルダにも python フォルダにも
    無いものを、PySide6 が同梱しているものから python フォルダ（pythonw.exe の隣）にコピーする。コピー先 → コピー元を返す

    onnxruntime・pyclipper は MSVCP140.dll などを同梱せず、PC に入っているものを使う。
    画面のプロセスでは PySide6 が先に読み込むため見つかるが、解析のプロセス（PySide6 を読み込まない）では、
    Visual C++ のランタイムが入っていない PC で見つからず、起動の準備に失敗するため。
    python フォルダは、そこから起動したすべてのプロセスが DLL を探す場所である。
    """
    listing: dict[Path, set[str]] = {}

    def has(folder: Path, name: str) -> bool:
        if folder not in listing:
            listing[folder] = {f.name.lower() for f in folder.iterdir()}
        return name.lower() in listing[folder]

    needed = set()
    for f in site.rglob("*"):
        if f.suffix.lower() not in (".dll", ".pyd") or not f.is_file():
            continue
        for name in dll_imports(f.read_bytes()):
            if (
                VC_RUNTIME.match(name)
                and not has(f.parent, name)
                and not has(python, name)
            ):
                needed.add(name.lower())
    copies = {}
    for name in sorted(needed):
        src = site / "PySide6" / name
        if not src.is_file():
            sys.exit(
                f"Visual C++ のランタイム {name} を同梱できません（PySide6 にもありません）"
            )
        shutil.copy2(src, python / name)
        copies[python / name] = src
    return copies


def file_version(data: bytes) -> str | None:
    """Windows の .dll・.exe のバージョンの情報（VS_FIXEDFILEINFO）にある、ファイルのバージョン。見つからなければ None"""
    i = data.find(struct.pack("<I", 0xFEEF04BD))
    if i < 0 or i + 16 > len(data):
        return None
    ms, ls = struct.unpack_from("<II", data, i + 8)
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"


def vc_runtime_versions(base: Path) -> dict[str, str | None]:
    """配布用パッケージの中の Visual C++ のランタイムの、配布用パッケージの直下からの位置とバージョン"""
    return {
        p.relative_to(base).as_posix(): file_version(p.read_bytes())
        for p in sorted(base.rglob("*"))
        if p.is_file() and VC_RUNTIME_FILES.match(p.name)
    }


def dist_key(name: str) -> str:
    """配布物の名前を比べる形にする（PEP 503 の正規化）"""
    return re.sub(r"[-_.]+", "-", name).lower()


def license_name(meta) -> str:
    """配布物の情報（METADATA）のライセンス。License-Expression、License の1行目、分類（Classifier）の順に探す"""
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    line = (meta.get("License") or "").strip().split("\n")[0].strip()
    if line and len(line) <= 80:
        return line
    found = [
        c.split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    return " / ".join(found) or "(not given)"


def read_dists(site: Path) -> list[dict]:
    """site-packages の配布物：名前・バージョン・ライセンス・dist-info の名前・ライセンスのファイル・RECORD のファイル"""
    dists = []
    for info in sorted(site.glob("*.dist-info")):
        meta = email.message_from_bytes((info / "METADATA").read_bytes())
        record = [
            row[0]
            for row in csv.reader((info / "RECORD").read_text("utf-8").splitlines())
            if row and not row[0].startswith("..")
        ]
        files = sorted(
            {
                r
                for r in record
                if (site / r).is_file()
                and (
                    r.startswith(f"{info.name}/licenses/")
                    or LICENSE_FILE_NAME.match(PurePosixPath(r).name)
                )
            }
        )
        dists.append(
            {
                "name": meta["Name"],
                "key": dist_key(meta["Name"]),
                "version": meta["Version"],
                "license": license_name(meta),
                "info": info.name,
                "files": files,
                "record": set(record),
            }
        )
    return dists


def read_targets(src: Path) -> list[tuple[str, str]]:
    """対応表（LICENSE_TARGETS）の行：(全文のファイルの licenses/ からの位置, 対象)。# で始まる行と空の行は飛ばす"""
    rows = []
    for line in (src / LICENSE_TARGETS).read_text("utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            text, target = line.split("\t")
            rows.append((text, target))
    return rows


def make_licenses(
    base: Path,
    site: Path,
    src: Path = ROOT / "licenses",
    copies: dict[str, str] | None = None,
) -> str:
    """配布用パッケージの licenses フォルダを作り、一覧（LICENSE_INDEX）の文を返す

    リポジトリの licenses/ の全文をコピーし、配布物ごとのライセンスのファイルを、配布物の名前のフォルダにコピーする。
    全文の対象は、対応表に、配布物の名前か、配布用パッケージの中のファイルの型（配布用パッケージのフォルダからの位置。/ を含むもの）で書く。
    一覧の最後に、配布用パッケージの中の Visual C++ のランタイムのファイルごとに、場所と、どの配布物から来たかを書く。copies は、
    make_dist がコピーしたファイルの、コピー先 → コピー元（どちらも配布用パッケージのフォルダからの位置）で、コピー元も書く。
    次のときは止める：対応表に行のない全文、対応表にあって licenses/ にない全文、全文の対象が配布用パッケージに1つもない（余計）、
    ライセンスのファイルも対応表の行もない配布物（足りない）、LICENSE_TEXTS の全文の SHA-256 が違う、
    リポジトリの直下の LICENSE（PROJECT_LICENSE）が AGPL-3.0 の原文と違う、追加の許可（PROJECT_LICENSE_EXCEPTION）がない、
    アプリ自身の配布物にその2つのファイルがない、
    Visual C++ のランタイムが対応表のファイルの型のどれにも当てはまらないか、どの配布物から来たかわからない"""
    copies = copies or {}
    rows = read_targets(src)
    texts = sorted(
        p.relative_to(src).as_posix()
        for p in src.rglob("*")
        if p.is_file() and p.name != LICENSE_TARGETS
    )
    named = {text for text, _ in rows}
    problems = [f"対応表に行がない全文：{t}" for t in texts if t not in named]
    problems += [
        f"対応表にあって licenses/ にない全文：{t}" for t in sorted(named - set(texts))
    ]
    dists = read_dists(site)
    by_key = {d["key"]: d for d in dists}
    site_rel = site.relative_to(base).as_posix() + "/"
    owner = {f"{site_rel}{r}": d["key"] for d in dists for r in d["record"]}
    python = "python"  # 一覧の Python の項目の鍵（python フォルダのうち、site-packages の外のファイル）

    def origin(rel: str) -> str | None:
        """配布用パッケージの中のファイルが来た配布物の鍵（コピーしたものはコピー元の）。わからなければ None"""
        rel = copies.get(rel, rel)
        if rel in owner:
            return owner[rel]
        if rel.startswith("python/") and not rel.startswith(site_rel):
            return python
        return None

    runtime = sorted(
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file() and VC_RUNTIME_FILES.match(p.name)
    )
    # 配布用パッケージの中のファイル → それを対象にする全文
    covered: dict[str, list[str]] = {}
    attached: dict[str, list[str]] = {}
    for text in texts:
        hits = set()
        for _, target in (r for r in rows if r[0] == text):
            if "/" in target:
                for p in base.glob(target):
                    rel = p.relative_to(base).as_posix()
                    covered.setdefault(rel, []).append(text)
                    hits.add(origin(rel) or rel)
            elif dist_key(target) in by_key:
                hits.add(dist_key(target))
        if not hits:
            targets = "、".join(t for x, t in rows if x == text)
            problems.append(
                f"余計な全文（対象が配布用パッケージに1つもない）：{text}（対象：{targets}）"
            )
        for key in hits:
            attached.setdefault(key, []).append(text)
    problems += [
        f"足りない：{d['name']} {d['version']}（配布物にライセンスのファイルがなく、対応表の行もない）"
        for d in dists
        if not d["files"] and d["key"] not in attached
    ]
    problems += [
        f"対応表のファイルの型のどれにも当てはまらない Visual C++ のランタイム：{r}"
        for r in runtime
        if r not in covered
    ]
    problems += [
        f"どの配布物から来たかわからない Visual C++ のランタイム：{r}"
        for r in runtime
        if origin(r) is None
    ]
    for name, digest in LICENSE_TEXTS.items():
        if (src / name).is_file() and sha256(src / name) != digest:
            problems.append(
                f"licenses/{name} の SHA-256 が記録と違います（原文から変わっていないか確かめてください）"
            )
    project_license = src.parent / PROJECT_LICENSE
    if (
        not project_license.is_file()
        or sha256(project_license) != PROJECT_LICENSE_SHA256
    ):
        problems.append(
            f"リポジトリの直下の {PROJECT_LICENSE} が、AGPL-3.0 の原文（gnu.org の agpl-3.0.txt）ではありません"
        )
    if not (src.parent / PROJECT_LICENSE_EXCEPTION).is_file():
        problems.append(
            f"リポジトリの直下に、AGPL-3.0 の追加の許可のファイル {PROJECT_LICENSE_EXCEPTION} がありません"
        )
    own = {
        PurePosixPath(f).name
        for d in dists
        if d["key"] == dist_key(PROJECT)
        for f in d["files"]
    }
    if missing := sorted({PROJECT_LICENSE, PROJECT_LICENSE_EXCEPTION} - own):
        problems.append(
            f"アプリ自身の配布物（{PROJECT}）に、{'・'.join(missing)} がありません（pyproject.toml の license-files）"
        )
    if problems:
        sys.exit("\n".join(["配布用パッケージの licenses を作れません：", *problems]))
    dest = base / LICENSE_DIR
    dest.mkdir()
    for text in texts:
        (dest / text).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / text, dest / text)
    win = PurePosixPath(LICENSE_DIR)
    lines = [
        "Licenses of the components included in this package",
        "(made by tools/make_dist.py when this package was built)",
        "",
        f"Python {PYTHON_VERSION} (python.org)",
        "  License: PSF-2.0",
        "  python\\LICENSE.txt",
        *(f"  {win / t}".replace("/", "\\") for t in sorted(attached.get(python, []))),
    ]
    for d in dists:
        copied = []
        for r in d["files"]:
            for prefix in (f"{d['info']}/licenses/", f"{d['info']}/"):
                if r.startswith(prefix):
                    r_in = r[len(prefix) :]
                    break
            else:
                r_in = r
            to = dest / d["name"] / r_in
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(site / r, to)
            copied.append(to.relative_to(base).as_posix())
        places = sorted(set(copied)) + [
            str(win / t) for t in sorted(attached.get(d["key"], []))
        ]
        lines += [
            "",
            f"{d['name']} {d['version']}",
            f"  License: {d['license']}",
            *(f"  {p}".replace("/", "\\") for p in places),
        ]
    if runtime:
        names = {d["key"]: f"{d['name']} {d['version']}" for d in dists}
        names[python] = f"Python {PYTHON_VERSION} (python.org)"
        terms = sorted({t for r in runtime for t in covered[r]})
        lines += [
            "",
            "Microsoft Visual C++ Runtime files in this package",
            *(f"  Terms: {win / t}".replace("/", "\\") for t in terms),
        ]
        for r in runtime:
            lines += [
                f"  {r}".replace("/", "\\"),
                f"    from: {names[origin(r)]}",
            ]
            if r in copies:
                lines.append(f"    copied from: {copies[r]}".replace("/", "\\"))
    index = "\r\n".join(lines) + "\r\n"
    (dest / LICENSE_INDEX).write_bytes(index.encode("utf-8-sig"))
    return index


def pdfium_line(site: Path) -> str:
    """version.txt に書く PDFium の行（入れた pypdfium2_raw/version.json と pypdfium2/version.json から読む）"""
    v = json.loads((site / "pypdfium2_raw" / "version.json").read_text("utf-8"))
    p = json.loads((site / "pypdfium2" / "version.json").read_text("utf-8"))
    return (
        f"PDFium: {v['major']}.{v['minor']}.{v['build']}.{v['patch']}"
        f" ({v['origin']}; built from the source of pypdfium2 {p['major']}.{p['minor']}.{p['patch']})"
    )


COMMIT_PREFIX = "Commit: "  # version.txt の、元のコミットの行の始まり
# 公開のリポジトリ。version.txt と配布の README に、この配布用パッケージに対応するソースの場所として書く（配布用パッケージを受け取った人が、
# 同じバージョンのソースを入手できるように）
PUBLIC_REPOSITORY = "https://github.com/hohm-sdx/sumikeshi-studio"
SOURCE_PREFIX = "Source: "  # version.txt の、公開のソースの場所の行の始まり


def source_commit(root: Path = ROOT) -> str:
    """配布用パッケージの元のコミット（version.txt の Commit の行の値）。40桁のハッシュで、追跡しているファイルにコミットして
    いない変更があれば「 (uncommitted changes)」を付ける。git がない・リポジトリでないときは「unknown」。
    配布用パッケージを作るのは止めない"""
    git = shutil.which("git")
    if not git:
        return "unknown"
    try:
        head = subprocess.run(
            [git, "-C", str(root), "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if head.returncode != 0 or not re.fullmatch(
            r"[0-9a-f]{40}", head.stdout.strip()
        ):
            return "unknown"
        status = subprocess.run(
            [git, "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "unknown"
    # 変更があるか確かめられなかったときも、変更ありとして書く（変更がないと誤って書かないため）
    dirty = status.returncode != 0 or status.stdout.strip()
    return head.stdout.strip() + (" (uncommitted changes)" if dirty else "")


def public_commit_problem(commit: str) -> str | None:
    """公開用のパッケージを作れない理由（作れるなら None）。公開用のパッケージの version.txt には元のコミットを書かないので、
    コミットしていない変更から作ると、後から気づけないため"""
    if re.fullmatch(r"[0-9a-f]{40}", commit):
        return None
    if commit.endswith(" (uncommitted changes)"):
        return "コミットしていない変更があるので、公開用のパッケージを作りません（コミットしてから作る）"
    return "元のコミットが分からないので、公開用のパッケージを作りません（git のリポジトリの中で作る）"


def version_file_text(stamp: datetime, site: Path, commit: str | None) -> str:
    """配布用パッケージの version.txt の中身（中身は英語。作った日の行は、version.made_at が MADE_PREFIX で探す。
    日付は、作り始めたときの stamp から決め、時刻は書かない）。
    commit が None（公開用のパッケージ）なら、Commit の行を書かない"""
    return (
        f"{PRODUCT} {__version__}\r\n{MADE_PREFIX}{stamp:%Y-%m-%d}\r\n"
        + (f"{COMMIT_PREFIX}{commit}\r\n" if commit is not None else "")
        + f"{SOURCE_PREFIX}{PUBLIC_REPOSITORY} (tag v{__version__})\r\n"
        f"Python: {PYTHON_FILE} (python.org)\r\n{pdfium_line(site)}\r\n"
    )


README_FILES = (
    "README-ja.txt",
    "README-en.txt",
)  # 配布の README（外と本体の両方に入れる）


def place_zip_files(src: Path, app: Path, outer: Path) -> None:
    """packaging/zip/（src）の導入用のファイルを、ZIP_PLACES のとおり、本体（app）と外（outer）に、フォルダの配置のまま
    コピーする。表に書いていないファイルか、表にあって packaging/zip/ にないファイルがあれば止める"""
    have = {p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file()}
    if have != set(ZIP_PLACES):
        sys.exit(
            "packaging/zip/ のファイルと、入れる場所の表（ZIP_PLACES）が合いません："
            f"表にない {sorted(have - set(ZIP_PLACES))}、packaging/zip/ にない {sorted(set(ZIP_PLACES) - have)}"
        )
    for rel, places in ZIP_PLACES.items():
        for place in places:
            dest = (app if place == APP else outer) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, dest)


def place_usage_files(src: Path, app: Path, outer: Path) -> None:
    """使い方の説明（src の USAGE_FILES）を、本体（app）と外（outer）の一番上にコピーする"""
    for name in USAGE_FILES:
        for dest in (app, outer):
            shutil.copy2(src / name, dest / name)


def unsafe_names(names: list[str]) -> list[str]:
    """ZIP の中の名前のうち、展開先の外を指しうるもの（絶対パス・ドライブの指定・.. の段・\\ の区切り）"""
    return [
        n
        for n in names
        if n.startswith("/")
        or "\\" in n
        or re.match(r"^[A-Za-z]:", n)
        or ".." in n.rstrip("/").split("/")
    ]


def write_app_zip(src: Path, dest: Path) -> dict:
    """本体（導入先のフォルダの中身）src を、dest の ZIP にする。中のパスは src からの相対パス（区切りは /）で、中身のない
    フォルダは、フォルダの項目として入れる。展開先の外を指しうる名前があれば止める。app.json に書く値（ファイルの数・
    大きさ・SHA-256）を返す"""
    paths = sorted(src.rglob("*"))
    files = [p for p in paths if p.is_file()]
    empty = [p for p in paths if p.is_dir() and not any(p.iterdir())]
    names = [p.relative_to(src).as_posix() for p in files]
    folders = [p.relative_to(src).as_posix() + "/" for p in empty]
    if bad := unsafe_names(names + folders):
        sys.exit(f"本体の ZIP に、展開先の外を指しうる名前があります：{bad}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for name in folders:
            z.writestr(name, b"")
        for p, name in zip(files, names, strict=True):
            z.write(p, name)
    return {
        "files": len(names),
        "bytes": dest.stat().st_size,
        "sha256": sha256(dest),
    }


def sha256(path: Path) -> str:
    """ファイルの SHA-256（16進数）。大きなファイルも、少しずつ読んで求める"""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def app_manifest(values: dict) -> str:
    """app.json の文（バージョンと、本体の ZIP の名前・ファイルの数・大きさ・SHA-256。ASCII だけ）"""
    return (
        json.dumps({"version": __version__, "zip": APP_ZIP, **values}, indent=2) + "\n"
    )


def write_package_zip(top: Path, dest: Path) -> None:
    """外の配布用パッケージ（top。名前は FOLDER）を、dest の ZIP にする。フォルダの項目も入れる。本体の ZIP は圧縮済みなので、
    圧縮せずに入れる"""
    app_zip = top / APP_DIR / APP_ZIP
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(top, top.name)
        for p in sorted(top.rglob("*")):
            stored = zipfile.ZIP_STORED if p == app_zip else zipfile.ZIP_DEFLATED
            z.write(p, p.relative_to(top.parent).as_posix(), compress_type=stored)


def check_pdfium_dll(site: Path) -> None:
    """入れた pdfium.dll が、決めたもの（PDFIUM_DLL_SHA256）かを確かめる"""
    dll = sha256(site / "pypdfium2_raw" / "pdfium.dll")
    if dll != PDFIUM_DLL_SHA256:
        sys.exit(f"pdfium.dll の SHA-256 が、決めたものと違います：{dll}")


def check_icons(site: Path, src: Path = ICONS) -> None:
    """配布用パッケージに、アプリのアイコンのファイル（.ico と PNG）が、リポジトリの icons/ と同じ中身で入っているかを
    確かめる（導入のスクリプトのショートカットとアプリの一覧が、パッケージの中のアイコンのファイルを指すため）"""
    dst = site / "sumikeshi_studio" / "icons"
    want = sorted(p.name for p in src.iterdir() if p.suffix in (".ico", ".png"))
    if "sumikeshi-studio.ico" not in want:
        sys.exit(f"リポジトリの {src} に、アイコンのファイルがありません")
    if any(
        not (dst / n).is_file() or (src / n).read_bytes() != (dst / n).read_bytes()
        for n in want
    ):
        sys.exit(
            f"配布用パッケージに、アプリのアイコンが入っていないか、中身がリポジトリのものと違います（{dst}）"
        )


def check_parts_file(site: Path, src: Path = PARTS_FILE) -> None:
    """配布用パッケージに、部品の台帳が、リポジトリと同じ中身で入っているかを確かめる（アプリが起動のときに読むため。
    なければ、アプリは起動できない）"""
    dst = site / "sumikeshi_studio" / src.name
    if not dst.is_file() or dst.read_bytes() != src.read_bytes():
        sys.exit(
            f"配布用パッケージに、部品の台帳が入っていないか、中身がリポジトリのものと違います（{dst}）"
        )


def check_bundled_forms(site: Path, src: Path = BUNDLED_FORMS) -> None:
    """配布用パッケージに、導入で入れる3様式（.json と見本の画像）が、リポジトリの bundled_forms/ と同じ中身で入っているかを
    確かめる"""
    dst = site / "sumikeshi_studio" / "bundled_forms"
    want = sorted(p.name for p in src.iterdir() if p.is_file())
    have = sorted(p.name for p in dst.iterdir() if p.is_file()) if dst.is_dir() else []
    if sum(n.endswith(".json") for n in want) != 3:
        sys.exit(f"リポジトリの {src} に、様式の .json が3つありません")
    if want != have or any(
        (src / n).read_bytes() != (dst / n).read_bytes() for n in want
    ):
        sys.exit(
            f"配布用パッケージに、導入で入れる3様式が入っていないか、中身がリポジトリのものと違います（{dst}）"
        )


@dataclass
class Bundle:
    """作った本体のフォルダ（base。導入先のフォルダの中身になる）と外のフォルダ（outer。アプリの利用者が展開する）、
    最後に出す値"""

    base: Path
    outer: Path
    # python フォルダにコピーした Visual C++ のランタイム（コピー先 → 元）
    copied: dict[Path, Path]
    runtimes: dict[str, str | None]
    removed: list[str]
    pruned: list[tuple[str, int]]
    counts: Counter
    crl_list: list[str]
    crl_rounds: int
    license_count: int
    # .pyc にできなかった .py（本体のフォルダからの位置）
    uncompiled: list[str] = field(default_factory=list)


def check_pyc_magic(base: Path) -> None:
    """.pyc を作る Python が、同梱の Python と同じ版でなければ止める（pyc_magic_problem。違うと、同梱の Python は作った
    .pyc を使わない）"""
    if problem := pyc_magic_problem(base):
        sys.exit(problem)


def version_commit(commit: str, public: bool) -> str | None:
    """version.txt の Commit の行に書く元のコミット。公開用のパッケージは書かない（None。公開のリポジトリにない開発の
    コミットの番号を載せないため）"""
    return None if public else commit


def finish_parts(found: list[Part], problems: list[str], write_parts: bool) -> None:
    """部品を台帳と比べた結果（found は見つかった部品、problems は台帳と違った点）で、続けるか止めるかを決める。
    write_parts なら台帳を書き直して止める。台帳と違った点があれば止める（台帳にない署名のない部品は、起動のときの部品の
    確認の対象にならないため）。どちらでもなければ、何もせずに返す"""
    if write_parts:
        PARTS_FILE.write_text(format_parts(found), "utf-8", newline="")
        sys.exit(
            "\n".join(
                [
                    f"部品の台帳を書き直しました（{PARTS_FILE}）。git diff で違いを確かめてください。",
                    "台帳になかった部品は used を yes にしました。アプリが読み込まない部品なら no にしてから、作り直してください。",
                    "前の台帳と違った点：",
                    *problems,
                ]
            )
        )
    if problems:
        sys.exit("\n".join(["部品が、台帳と違いました：", *problems]))


def build_bundle(
    work: Path, stamp: datetime, commit: str, public: bool, write_parts: bool = False
) -> Bundle:
    """手順 1〜5：work の下に、本体のフォルダと外のフォルダを作る。write_parts なら、4. の後に部品の台帳を書き直して止める"""
    base = work / "bundle" / FOLDER
    base.mkdir(parents=True)
    # 作り始める前に、署名を確かめるツールがあるかを見る
    tool, roots = signature_tool()
    python = shutil.move(fetch_python(work), base / "python")
    site = Path(python) / "Lib" / "site-packages"
    req = work / "requirements.txt"
    uv("export", "-q", "--frozen", "--no-dev", "--no-emit-project",
       "--format", "requirements-txt", "-o", str(req))  # fmt: skip
    req.write_text(
        keep_pure_hashes(
            req.read_text("utf-8"),
            pure_hashes((ROOT / "uv.lock").read_text("utf-8")),
        ),
        "utf-8",
    )
    target = ["--target", str(site), "--python-platform", "x86_64-pc-windows-msvc",
              "--python-version", "3.14"]  # fmt: skip
    uv("pip", "install", "-q", *target, "--only-binary", ":all:",
       "--require-hashes", "-r", str(req))  # fmt: skip
    check_pdfium_dll(site)
    uv("build", "--wheel", "-q", "-o", str(work / "wheel"))
    wheel = next((work / "wheel").glob("sumikeshi_studio-*.whl"))
    uv("pip", "install", "-q", *target, "--no-deps", str(wheel))
    pruned = prune_pyside(site)
    if found := sorted(p.name for p in site.iterdir() if FORBIDDEN.match(p.name)):
        sys.exit(
            f"配布用パッケージに入れてはいけないライブラリが入りました：{'、'.join(found)}"
        )
    for rel in SITE_UNUSED_DIRS:
        shutil.rmtree(site / rel)
    for pattern in SITE_UNUSED_FILES:
        for p in site.glob(pattern):
            pruned.append((p.relative_to(site).as_posix(), p.stat().st_size))
            p.unlink()
    copied = provide_vc_runtime(Path(python), site)
    for p in sorted(site.rglob("*"), reverse=True):  # 深いものから
        if p.is_dir() and p.name in SITE_UNUSED_NAMES and p.parent != site:
            shutil.rmtree(p)
    for cache in base.rglob("__pycache__"):
        shutil.rmtree(cache)
    removed = remove_build_leftovers(site)
    check_bundled_forms(site)
    check_icons(site)
    check_parts_file(site)
    check_pyc_magic(base)
    uncompiled = [f"{PYC_SOURCE_DIR}/{rel}" for rel in compile_pyc(site)]
    counts, problems, crl_list, crl_rounds, found = check_bundle(
        base.parent,
        lambda p, crls: verify_output(p, tool, roots, crls),
        fetch_crl,
        work / "crls.pem",
        part_libraries(base, copied),
        PARTS,
    )
    finish_parts(found, problems, write_parts)
    # packaging/zip/ の導入用のファイルを、本体（base。導入先のフォルダになる）と外（outer。アプリの利用者が展開する）に入れる
    outer = work / "outer" / FOLDER
    place_zip_files(ZIP_FILES, base, outer)
    place_usage_files(USAGE_DIR, base, outer)
    make_licenses(
        base,
        site,
        copies={
            dst.relative_to(base).as_posix(): src.relative_to(base).as_posix()
            for dst, src in copied.items()
        },
    )
    license_count = sum(1 for p in (base / LICENSE_DIR).rglob("*") if p.is_file())
    runtimes = vc_runtime_versions(base)
    (base / VERSION_FILE).write_bytes(
        version_file_text(stamp, site, version_commit(commit, public)).encode(
            "utf-8-sig"
        )
    )
    # licenses と version.txt は、インストールの前にも読めるように、外にも同じものを入れる
    shutil.copytree(base / LICENSE_DIR, outer / LICENSE_DIR)
    shutil.copy2(base / VERSION_FILE, outer / VERSION_FILE)
    return Bundle(
        base=base,
        outer=outer,
        copied=copied,
        runtimes=runtimes,
        removed=removed,
        pruned=pruned,
        counts=counts,
        crl_list=crl_list,
        crl_rounds=crl_rounds,
        license_count=license_count,
        uncompiled=uncompiled,
    )


def pyc_magic_problem(base: Path) -> str | None:
    """同梱の Python の標準ライブラリの .pyc の magic が、.pyc を作る Python と違えば理由（違うと、同梱の Python は作った
    .pyc を使わない）"""
    with zipfile.ZipFile(base / STDLIB_ZIP) as z:
        name = next(n for n in z.namelist() if n.endswith(".pyc"))
        magic = z.read(name)[:4]
    if magic != importlib.util.MAGIC_NUMBER:
        return (
            f"同梱の Python と、.pyc を作る Python の版が合いません（{magic.hex()} と "
            f"{importlib.util.MAGIC_NUMBER.hex()}）"
        )
    return None


def compile_pyc(site: Path) -> list[str]:
    """site の下の .py を、unchecked-hash の .pyc にする（ソースの日時を見ないので、ZIP の日時に左右されない。インストールは
    導入先のフォルダごと入れ替えるので、.py と .pyc はずれない）。埋め込むソースのパスは PYC_SOURCE_DIR にする。
    コンパイルできなかったファイル（site からの位置）を返す（そのファイルは、アプリの動作中に読み込まれない。読み込まれれば、
    インストールした後も同じく失敗する）。1つのプロセスで作る（-j 1）。並べて作ると、どのファイルをどのプロセスが作るかが
    回ごとに変わり、marshal が参照の印を付けるかが、同じプロセスで先に作ったファイルで変わるので、同じソースから違う .pyc が
    できることがある"""
    result = subprocess.run(
        [sys.executable, "-W", "ignore::SyntaxWarning", "-m", "compileall", "-q", "-j", "1",
         "-d", PYC_SOURCE_DIR, "--invalidation-mode", "unchecked-hash", str(site)],
        check=False, capture_output=True, text=True,
    )  # fmt: skip
    failed = re.findall(r"\*\*\* Error compiling '([^']+)'", result.stdout)
    if result.returncode and not failed:
        sys.exit(f".pyc を作れませんでした：\n{result.stdout}{result.stderr}")
    return sorted(Path(f).relative_to(site).as_posix() for f in failed)


def write_distribution(bundle: Bundle, dest: Path) -> tuple[dict, int]:
    """手順 6：本体を app.zip にまとめ、外を dest の ZIP にまとめる。(app.json の値, 外の ZIP の中の最長のパスの文字数)"""
    outer = bundle.outer
    (outer / APP_DIR).mkdir()
    # 外の ZIP の最長のパスを測る（本体の ZIP と app.json の名前も数える。最後の出力に出す）
    longest = max(
        len(p.relative_to(outer.parent).as_posix())
        for p in [
            *outer.rglob("*"),
            outer / APP_DIR / APP_ZIP,
            outer / APP_DIR / APP_JSON,
        ]
    )
    app = write_app_zip(bundle.base, outer / APP_DIR / APP_ZIP)
    (outer / APP_DIR / APP_JSON).write_text(app_manifest(app), "ascii", newline="\r\n")
    dest.parent.mkdir(exist_ok=True)
    write_package_zip(outer, dest)
    return app, longest


def report(
    bundle: Bundle, zip_path: Path, app: dict, longest: int, commit: str, public: bool
) -> None:
    """作った配布用パッケージの値を出す"""
    size = zip_path.stat().st_size / 1024 / 1024
    print(f"{zip_path}（{size:.0f}MB、ZIP の中の最長のパス {longest}文字）")
    print(
        f"本体の ZIP：{FOLDER}/{APP_DIR}/{APP_ZIP}（{app['bytes'] / 1024 / 1024:.0f}MB、ファイル {app['files']}個、"
        f"SHA-256 {app['sha256']}）"
    )
    runtimes = bundle.runtimes
    print(
        "python フォルダにコピーした Visual C++ のランタイム："
        + (
            "、".join(
                f"{p.name}（{runtimes.get('python/' + p.name)}）" for p in bundle.copied
            )
            or "なし"
        )
    )
    versions = sorted(
        {v for v in runtimes.values() if v}, key=lambda v: tuple(map(int, v.split(".")))
    )
    print(
        f"配布用パッケージの中の Visual C++ のランタイム：{len(runtimes)}個、バージョン {versions[0]}〜{versions[-1]}"
        if versions
        else f"配布用パッケージの中の Visual C++ のランタイム：{len(runtimes)}個（バージョンを読めませんでした）"
    )
    print(
        f"除いた、作った環境のスクリプトと記録：{'、'.join(bundle.removed) or 'なし'}"
    )
    print(f"コンパイルできなかった .py：{'、'.join(bundle.uncompiled) or 'なし'}")
    print(
        f"配布用パッケージの licenses：ファイル {bundle.license_count}個（一覧は {LICENSE_DIR}/{LICENSE_INDEX}）"
    )
    print(
        f"除いた、アプリが使わない PySide6・shiboken6・OpenCV・PyYAML の部品：{len(bundle.pruned)}個、"
        f"{sum(size for _, size in bundle.pruned):,}バイト"
    )
    counts = bundle.counts
    signed = "・".join(
        f"{who} {n}個" for who, n in counts.most_common() if who != "署名なし"
    )
    print(
        f"部品の確認：台帳の{len(PARTS)}個と同じ（署名 {signed}、署名なし {counts['署名なし']}個）"
    )
    print(
        f"署名の確認で使った CRL：{len(bundle.crl_list)}個（配布先を集めるのに部品を{bundle.crl_rounds}回流した）"
    )
    for url in bundle.crl_list:
        print(f"  {url}")
    print(
        f"{COMMIT_PREFIX}{commit}"
        + (
            "（公開用のパッケージなので version.txt には書いていない元のコミット）"
            if public
            else "（version.txt に書いた元のコミット）"
        )
    )


def add_public_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--public",
        action="store_true",
        help="公開用のパッケージにする（version.txt に元のコミットを書かない）",
    )


def stray_package_files(root: Path = ROOT) -> list[str]:
    """src/ の下の、git が追跡していないファイル（無視されたファイルも含む。__pycache__ の中のほか）。root からの位置。
    uv build は、追跡していないファイルもアプリの配布物に入れるため。git がないときは空"""
    git = shutil.which("git")
    if not git:
        return []
    status = subprocess.run(
        [git, "-C", str(root), "status", "--porcelain", "--ignored", "--untracked-files=all", "--", "src/"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    found = []
    for line in status.stdout.splitlines():
        if line[:2] in ("??", "!!") and "/__pycache__/" not in line:
            found.append(line[3:].strip('"'))
    return sorted(found)


def start(public: bool) -> tuple[datetime, str]:
    """作り始める日時と、元のコミット（作り始める前の作業ツリーの状態で決める）。公開用で元のコミットが決まらないとき、
    src/ に追跡していないファイルがあるときは止める（公開用のパッケージの version.txt には元のコミットを書かないので、
    後から気づけないため）"""
    stamp = datetime.now()
    commit = source_commit()
    if public and (problem := public_commit_problem(commit)):
        sys.exit(problem)
    if public and (stray := stray_package_files(ROOT)):
        sys.exit(
            "src/ に git が追跡していないファイルがあるので、公開用のパッケージを作りません（消すか、コミットしてから作る）："
            + "、".join(stray)
        )
    return stamp, commit


def refuse_existing(*paths: Path) -> None:
    """同じ名前の出力が dist/ にあれば、作らずに止める。名前に日付を入れないので、作り直すと、前に配ったものや確認に
    使ったものと同じ名前の、中身の違うファイルになるため"""
    found = [p.name for p in paths if p.exists()]
    if found:
        sys.exit(
            f"dist/ に同じ名前のファイルがあるので、作りません：{'、'.join(found)}。"
            "前のファイルを移すか消してから、もう一度作ってください。"
        )


def package_name() -> str:
    """配布用パッケージのファイルの名前（拡張子なし）。同じバージョンなら同じ名前にする（Releases のページの名前を、
    作った日で変えないため）"""
    return f"{NAME}-{__version__}-win64"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="配布用パッケージを作る")
    group = parser.add_mutually_exclusive_group()
    add_public_option(group)
    group.add_argument(
        "--write-parts",
        action="store_true",
        help="部品の台帳を、作った部品の値で書き直して止める（ライブラリのバージョンを上げたとき）",
    )
    args = parser.parse_args(argv)
    public = args.public
    zip_path = OUT_DIR / f"{package_name()}.zip"
    # 部品の台帳を書き直すだけのときは、ZIP を書かずに止まるので、前の ZIP があってもよい
    if not args.write_parts:
        refuse_existing(zip_path)
    stamp, commit = start(public)
    with tempfile.TemporaryDirectory() as tmp:
        bundle = build_bundle(Path(tmp), stamp, commit, public, args.write_parts)
        app, longest = write_distribution(bundle, zip_path)
        report(bundle, zip_path, app, longest, commit, public)


if __name__ == "__main__":
    main()
