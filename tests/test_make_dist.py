# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""配布用パッケージを作るスクリプト（tools/make_dist.py）のうち、署名の確認と配布用パッケージの中身を整える処理のテスト。
配布用パッケージそのものは作らない"""

import base64
import hashlib
import importlib.util
import io
import json
import marshal
import re
import shutil
import struct
import sys
import tomllib
import urllib.error
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path, PurePosixPath

import pytest

from sumikeshi_studio import __version__, nativecheck, texts, version
from sumikeshi_studio.nativecheck import PARTS_FILE, SITE_PREFIX, Part

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "make_dist", ROOT / "tools" / "make_dist.py"
)
make_dist = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_dist)
# ZIP の配布用パッケージの導入用のファイル
ZIP_FILES = ROOT / "packaging" / "zip"


@pytest.fixture(autouse=True)
def separate_out_dir(tmp_path, monkeypatch):
    """どのテストも、出力先（OUT_DIR）を一時のフォルダにする。main は、dist/ に同じ名前の ZIP があると作り始める前に止まるので、
    手元の dist/ に今のバージョンの ZIP があると、ほかの理由で止まることを確かめるテストが、その理由まで進まないため"""
    monkeypatch.setattr(make_dist, "OUT_DIR", tmp_path / "dist")


SIGNED = """Signer's certificate:
\tSigner #0:
\t\tSubject: /C=US/ST=Oregon/L=Beaverton/O=Python Software Foundation/CN=Python Software Foundation
\t\tIssuer : /C=US/O=Microsoft Corporation/CN=Microsoft ID Verified CS EOC CA 04

Timestamp Server Signature verification: ok
Signature verification: ok

Number of verified signatures: 1
Succeeded
"""


# osslsigncode 2.9-2 の出力（開発用の devcontainer で実物からコピーして縮めたもの）。
# 「Signer's certificate:」と「Signer #0:」のあいだに区切りの行が入り、タイムスタンプの署名者の節が先に出る
SIGNED_29 = """Signature Index: 0  (Primary Signature)

Signer's certificate:
\t------------------
\tSigner #0:
\t\tSubject: /jurisdictionC=FI/businessCategory=Private Organization/serialNumber=2637805-2/C=FI/ST=Uusimaa/L=Espoo/O=The QT Company Oy/CN=The QT Company Oy
\t\tIssuer : /C=US/O=DigiCert, Inc./CN=DigiCert Trusted G4 Code Signing RSA4096 SHA384 2021 CA1

Countersignatures:
\tTimestamp time: Oct  5 14:23:50 2026 GMT

Timestamp Server Signature certificate:
\t------------------
\tSigner #0:
\t\tSubject: /C=US/O=DigiCert, Inc./CN=DigiCert SHA256 RSA4096 Timestamp Responder 2026 1

Ignored TSA's CRL distribution point: http://crl3.digicert.com/TS.crl
Timestamp Server Signature CRL verification: ok
Timestamp Server Signature verification: ok
Signature verification time: Oct  5 14:23:50 2026 GMT
Ignored CRL distribution point: http://crl3.digicert.com/CS.crl
Signature CRL verification: ok
Signature verification: ok

Number of verified signatures: 1
Succeeded
"""
# CRL を渡さずに流したとき（集める1回目）。配布先の行が出て、検証は通らない
NO_CRL_29 = """Signer's certificate:
\t------------------
\tSigner #0:
\t\tSubject: /C=US/ST=Oregon/L=Beaverton/O=Python Software Foundation/CN=Python Software Foundation

Ignored TSA's CRL distribution point: http://www.microsoft.com/pkiops/crl/Microsoft%20Public%20RSA%20Timestamping%20CA%202020.crl
Use the "-TSA-CRLfile" option to add one or more Time-Stamp Authority CRLs in PEM format.
Timestamp Server Signature verification: failed
Signature verification: failed

Number of verified signatures: 1
Failed
"""
UNSIGNED_29 = "PE checksum   : 00000000\n\nNo signature found\n\nFailed\n"
# 署名の後に中身の1バイトを書き換えたもの。署名者の節を出さずに終わる
TAMPERED_29 = """Signature verification: failed

Current PE checksum   : 00062DA4
Calculated PE checksum: 00062CBD
Warning: invalid PE checksum

Signature Index: 0  (Primary Signature)

Message digest algorithm  : SHA256
Current message digest    : B871
Calculated message digest : 42B1     MISMATCH!!!

Number of verified signatures: 1
Failed
"""


# osslsigncode 2.16 の出力（上流の Linux 用のビルド済みのバイナリで、実物からコピーして縮めたもの）。Subject と Issuer は
# RFC 2253 の形（CN が先で、値の中の「,」の前に「\」）。ほかの行の形は 2.9-2 と同じ
SIGNED_216 = """Signature Index: 0  (Primary Signature)

Signer's certificate:
\t------------------
\tSigner #0:
\t\tSubject: CN=The QT Company Oy,O=The QT Company Oy,L=Espoo,ST=Uusimaa,C=FI,serialNumber=2637805-2,businessCategory=Private Organization,jurisdictionC=FI
\t\tIssuer : CN=DigiCert Trusted G4 Code Signing RSA4096 SHA384 2021 CA1,O=DigiCert\\, Inc.,C=US

Countersignatures:
\tTimestamp time: Oct  5 13:34:21 2026 GMT
\tIssuer: CN=DigiCert Trusted G4 TimeStamping RSA4096 SHA256 2025 CA1,O=DigiCert\\, Inc.,C=US

Timestamp verified using:
\t------------------
\tSigner #0:
\t\tSubject: CN=DigiCert SHA256 RSA4096 Timestamp Responder 2026 1,O=DigiCert\\, Inc.,C=US

Ignored TSA's CRL distribution point: http://crl3.digicert.com/TS.crl
Timestamp Server Signature CRL verification: ok
Timestamp Server Signature verification: ok
Ignored CRL distribution point: http://crl3.digicert.com/CS.crl
Signature CRL verification: ok
Signature verification: ok

Number of verified signatures: 1
Succeeded
"""
UNSIGNED_216 = "Current PE checksum   : 00000000\nNo signature found\nUnable to extract existing signature\nFailed\n"


def test_parse_verify_216():
    """osslsigncode 2.16 の出力（Subject が RFC 2253 の形）でも、署名者の組織を読む。署名がなければ (None, False)"""
    assert make_dist.parse_verify(SIGNED_216) == ("The QT Company Oy", True)
    assert make_dist.parse_verify(UNSIGNED_216) == (None, False)
    assert make_dist.crl_urls(SIGNED_216) == [
        "http://crl3.digicert.com/TS.crl",
        "http://crl3.digicert.com/CS.crl",
    ]


def test_subject_org_reads_both_forms():
    """Subject の組織（O）を、2.9-2 の形（/…/O=…/…）と RFC 2253 の形（…,O=…,…）の両方から読む。RFC 2253 の形では、値の中の
    「\\,」などの印を外し、印の付いた「,」で分けない。O がなければ None"""
    org = make_dist.subject_org
    assert org("/C=US/O=DigiCert, Inc./CN=DigiCert Trusted G4") == "DigiCert, Inc."
    assert org("CN=DigiCert Trusted G4,O=DigiCert\\, Inc.,C=US") == "DigiCert, Inc."
    assert (
        org("CN=x,OU=Unit,O=Python Software Foundation") == "Python Software Foundation"
    )
    assert (
        org("CN=a\\\\,O=b\\=c") == "b=c"
    )  # 「\\\\」は「\\」の文字で、その後の「,」は区切り
    assert org("CN=Only") is None and org("/C=US/CN=Only") is None


def test_parse_verify():
    """osslsigncode verify の出力から、署名者の組織と、検証が通ったかを読む"""
    assert make_dist.parse_verify(SIGNED) == ("Python Software Foundation", True)
    unsigned = "Current PE checksum   : 00000000\n\nNo signature found\n\nFailed\n"
    assert make_dist.parse_verify(unsigned) == (None, False)
    broken = SIGNED.replace(
        "Signature verification: ok", "Signature verification: failed"
    )
    assert make_dist.parse_verify(broken.replace("Succeeded", "Failed")) == (
        "Python Software Foundation",
        False,
    )


def test_parse_verify_29():
    """osslsigncode 2.9-2 の出力（区切りの行あり）でも、署名者の組織を読む。タイムスタンプの署名者は拾わない"""
    assert make_dist.parse_verify(SIGNED_29) == ("The QT Company Oy", True)
    assert make_dist.parse_verify(NO_CRL_29) == ("Python Software Foundation", False)
    assert make_dist.parse_verify(UNSIGNED_29) == (None, False)
    # 書き換えたものは組織を読めない（check_signatures が「発行先を読めない」と出す）
    assert make_dist.parse_verify(TAMPERED_29) == ("", False)
    # 区切りの行のほかの行は飛び越えない
    other = SIGNED_29.replace(
        "\t------------------\n\tSigner #0:", "\tOther line\n\tSigner #0:", 1
    )
    assert make_dist.parse_verify(other) == ("", True)


def test_crl_urls():
    """取らなかった CRL の配布先を、署名とタイムスタンプの両方から読む"""
    assert make_dist.crl_urls(SIGNED_29) == [
        "http://crl3.digicert.com/TS.crl",
        "http://crl3.digicert.com/CS.crl",
    ]
    assert make_dist.crl_urls(UNSIGNED_29) == []
    assert make_dist.crl_urls(TAMPERED_29) == []


def der_crl(size: int) -> bytes:
    """DER の形（SEQUENCE と長さ）だけを持つ、仮の CRL"""
    body = b"\x00" * size
    if size < 0x80:
        return b"\x30" + bytes([size]) + body
    n = (size.bit_length() + 7) // 8
    return b"\x30" + bytes([0x80 | n]) + size.to_bytes(n) + body


@pytest.mark.parametrize("size", [10, 200, 70000])
def test_crl_pem_from_der(size):
    """DER の CRL を PEM にする（長さの書き方が1バイト・2バイト・3バイトのもの）"""
    data = der_crl(size)
    pem = make_dist.crl_pem("http://x/a.crl", data)
    lines = pem.decode().splitlines()
    assert (
        lines[0] == "-----BEGIN X509 CRL-----" and lines[-1] == "-----END X509 CRL-----"
    )
    assert all(len(line) <= 64 for line in lines[1:-1])
    assert base64.b64decode("".join(lines[1:-1])) == data


def test_crl_pem_keeps_pem_and_rejects_others():
    pem = b"-----BEGIN X509 CRL-----\nAAAA\n-----END X509 CRL-----\n"
    assert make_dist.crl_pem("http://x/a.crl", pem) == pem
    for bad in (b"<html>not found</html>", der_crl(10)[:-1], b"\x30"):
        with pytest.raises(SystemExit, match="CRL ではないもの.*http://x/a.crl"):
            make_dist.crl_pem("http://x/a.crl", bad)


def crl_runner(tmp_path, needs, crl_free=()):
    """仮のパッケージと、差し替える verify・fetch。needs は部品ごとに、要る CRL の URL を、出る順に並べたもの
    （1つ目が束にないと1つ目だけを出す。Python の部品のように、前の CRL がないと次の配布先まで進まない形）。
    crl_free の部品は、束を渡さなければ通り、束を渡すと「unable to get certificate CRL」で通らない"""
    bundle = tmp_path / "bundle"
    for rel in [*needs, *crl_free]:
        (bundle / rel).parent.mkdir(parents=True, exist_ok=True)
        (bundle / rel).write_bytes(b"MZ")
    calls = []
    fetched = []

    def verify(p, crls):
        rel = p.relative_to(bundle).as_posix()
        have = crls.read_text() if crls else ""
        calls.append((rel, crls is not None))
        head = "Signer's certificate:\n\t------------------\n\tSigner #0:\n\t\tSubject: /O=Org/CN=x\n"
        if rel in crl_free:
            tail = (
                "unable to get certificate CRL\nFailed\n"
                if crls
                else "Signature verification: ok\nSucceeded\n"
            )
            return head + tail
        for url in needs[rel]:
            if url not in have:
                return head + f"Ignored CRL distribution point: {url}\nFailed\n"
        return head + "Signature verification: ok\nSucceeded\n"

    def fetch(url):
        fetched.append(url)
        return f"-----BEGIN X509 CRL-----\n{url}\n-----END X509 CRL-----\n".encode()

    return bundle, verify, fetch, calls, fetched


def test_collect_crls_in_rounds(tmp_path):
    """URL が2回に分けて出るとき、新しい URL を出した部品だけを流し直し、出なくなるまでくり返す"""
    needs = {
        "a/python.exe": ["http://ms/ts.crl", "http://ms/eoc.crl"],
        "a/qt.dll": ["http://dc/cs.crl"],
        "a/plain.pyd": [],
    }
    bundle, verify, fetch, calls, fetched = crl_runner(tmp_path, needs)
    urls, count = make_dist.collect_crls(bundle, verify, fetch, tmp_path / "crls.pem")
    assert count == 3
    assert urls == ["http://dc/cs.crl", "http://ms/ts.crl", "http://ms/eoc.crl"]
    assert fetched == urls
    # 1回目は束を渡さない。2回目からは、新しい URL を出した部品だけ
    assert calls == [
        ("a/plain.pyd", False), ("a/python.exe", False), ("a/qt.dll", False),
        ("a/python.exe", True), ("a/qt.dll", True),
        ("a/python.exe", True),
    ]  # fmt: skip


def test_collect_crls_stops_at_limit(tmp_path):
    """上限の回数を流しても新しい URL が出るなら、残った URL と部品の名前を出して止める"""
    needs = {"a/python.exe": [f"http://ms/{i}.crl" for i in range(5)]}
    bundle, verify, fetch, _, _ = crl_runner(tmp_path, needs)
    with pytest.raises(
        SystemExit, match=r"5回流しても(.|\n)*http://ms/4.crl：a/python.exe"
    ):
        make_dist.collect_crls(bundle, verify, fetch, tmp_path / "crls.pem")


def test_collect_crls_stops_when_fetch_fails(tmp_path):
    """CRL を取れなければ、URL と理由を出して止める"""
    bundle, verify, _, _, _ = crl_runner(tmp_path, {"a/qt.dll": ["http://dc/cs.crl"]})

    def fetch(url):
        raise urllib.error.URLError("connection refused")

    with pytest.raises(
        SystemExit, match="CRL を取れませんでした：http://dc/cs.crl.*connection refused"
    ):
        make_dist.collect_crls(bundle, verify, fetch, tmp_path / "crls.pem")


@pytest.mark.parametrize("url", ["ldap://dc/cs.crl", "file:///etc/passwd"])
def test_collect_crls_accepts_only_http(tmp_path, url):
    bundle, verify, fetch, _, fetched = crl_runner(tmp_path, {"a/qt.dll": [url]})
    with pytest.raises(SystemExit, match="http・https ではありません"):
        make_dist.collect_crls(bundle, verify, fetch, tmp_path / "crls.pem")
    assert fetched == []


def test_collect_crls_stops_when_not_crl(tmp_path):
    bundle, verify, _, _, _ = crl_runner(tmp_path, {"a/qt.dll": ["http://dc/cs.crl"]})
    with pytest.raises(SystemExit, match="CRL ではないもの"):
        make_dist.collect_crls(
            bundle, verify, lambda url: b"<html>", tmp_path / "crls.pem"
        )


def test_check_bundle_decides_with_final_crls(tmp_path, monkeypatch):
    """合否は、集め終わった束を渡して全部の部品を流し直した結果で決める。束を渡さない1回目に通った部品
    （CRL の配布先を持たない証明書の部品）でも、束を渡して通らなければ止まる"""
    needs = {"a/qt.dll": ["http://dc/cs.crl"]}
    bundle, verify, fetch, calls, _ = crl_runner(
        tmp_path, needs, crl_free=["a/nocdp.dll"]
    )
    mz = hashlib.sha256(b"MZ").hexdigest()
    parts = [Part(rel, "L 1.0", "Org", True, mz) for rel in ("a/nocdp.dll", "a/qt.dll")]
    libraries = {part.path: part.library for part in parts}
    counts, problems, urls, count, found = make_dist.check_bundle(
        bundle, verify, fetch, tmp_path / "crls.pem", libraries, parts
    )
    assert urls == ["http://dc/cs.crl"] and count == 2
    assert found == parts
    assert problems == ["署名の検証が通らない（Org）：a/nocdp.dll"]
    assert counts == {"Org": 1}
    # 最後の確認では、全部の部品に束を渡す
    assert calls[-2:] == [("a/nocdp.dll", True), ("a/qt.dll", True)]


# 仮のパッケージの部品：本体のフォルダからの位置 → (ライブラリ, 署名した組織, アプリが使うか)
FAKE_PARTS = {
    "python/python.exe": ("Python 3.14.10", "Python Software Foundation", True),
    "python/python314.dll": ("Python 3.14.10", "Python Software Foundation", True),
    "python/_ctypes.pyd": ("Python 3.14.10", "Python Software Foundation", True),
    "python/vcruntime140.dll": ("Python 3.14.10", "Microsoft Corporation", True),
    "python/msvcp140.dll": ("PySide6_Essentials 6.12.0", "The QT Company Oy", True),
    f"{SITE_PREFIX}PySide6/Qt6Core.dll": (
        "PySide6_Essentials 6.12.0",
        "The QT Company Oy",
        True,
    ),
    f"{SITE_PREFIX}numpy.libs/msvcp140-0123.dll": (
        "numpy 2.5.4",
        "Microsoft Corporation",
        True,
    ),
    f"{SITE_PREFIX}numpy/_core/_multiarray_umath.cp314-win_amd64.pyd": (
        "numpy 2.5.4",
        "-",
        True,
    ),
    f"{SITE_PREFIX}numpy/random/mtrand.cp314-win_amd64.pyd": (
        "numpy 2.5.4",
        "-",
        False,
    ),
    f"{SITE_PREFIX}cv2/cv2.pyd": ("opencv-python-headless 5.0.0.93", "-", True),
    f"{SITE_PREFIX}pypdfium2_raw/pdfium.dll": ("pypdfium2 5.14.0", "-", True),
}


def make_bundle(root: Path):
    """台帳どおりの仮のパッケージ（ファイルの中身は位置ごとに違う）。ファイルごとの署名（組織, 検証が通ったか）と、台帳と、
    部品のライブラリを返す"""
    folder = make_dist.FOLDER
    signs, parts = {}, []
    for rel, (library, signer, used) in FAKE_PARTS.items():
        p = root / folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"MZ" + rel.encode())
        signs[f"{folder}/{rel}"] = (None, False) if signer == "-" else (signer, True)
        parts.append(Part(rel, library, signer, used, make_dist.sha256(p)))
    (root / folder / SITE_PREFIX / "numpy" / "__init__.py").write_text(
        ""
    )  # .py は確かめない
    return signs, parts, {rel: lib for rel, (lib, _, _) in FAKE_PARTS.items()}


def test_check_signatures_accepts_bundle_following_ledger(tmp_path):
    """部品が台帳のとおりなら、外れたものはなく、作った部品の台帳は、台帳と同じになる"""
    signs, parts, libraries = make_bundle(tmp_path)
    counts, problems, found = make_dist.check_signatures(
        tmp_path, lambda p: signs[p.relative_to(tmp_path).as_posix()], libraries, parts
    )
    assert problems == []
    assert set(found) == set(parts) and len(found) == len(parts)
    assert counts == {
        "Python Software Foundation": 3,
        "Microsoft Corporation": 2,
        "The QT Company Oy": 2,
        "署名なし": 4,
    }


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        # 台帳にない部品が増えた（ライブラリのバージョンを上げたなど）
        (
            (
                "add",
                f"{SITE_PREFIX}numpy/_core/_new.cp314-win_amd64.pyd",
                (None, False),
            ),
            "台帳にない部品（numpy 2.5.4。署名 -）：",
        ),
        # Python の部品の署名がない
        (
            ("set", "python/python.exe", (None, False)),
            "台帳と違う（署名した組織：台帳は Python Software Foundation、実際は -）：",
        ),
        # 発行先が違う
        (
            ("set", "python/python314.dll", ("The QT Company Oy", True)),
            "台帳と違う（署名した組織：台帳は Python Software Foundation、実際は The QT Company Oy）：",
        ),
        # 検証が通らない
        (
            ("set", "python/_ctypes.pyd", ("Python Software Foundation", False)),
            "署名の検証が通らない（Python Software Foundation）：",
        ),
        # 署名の後に書き換えた（2.9-2 は組織を出さない）
        (
            ("set", "python/_ctypes.pyd", ("", False)),
            "署名の検証が通らない（発行先を読めない）：",
        ),
        # 組織を読めないのに検証は通った（照合は甘くしない）
        (
            ("set", "python/_ctypes.pyd", ("", True)),
            "台帳と違う（署名した組織：台帳は Python Software Foundation、実際は （読めない））：",
        ),
        # 台帳の部品がなくなった（ライブラリのバージョンが変わったなど）
        (
            ("remove", f"{SITE_PREFIX}pypdfium2_raw/pdfium.dll", None),
            "台帳にある部品が見つからない：",
        ),
        # 署名のない部品のはずのファイルに、署名がある
        (
            ("set", f"{SITE_PREFIX}cv2/cv2.pyd", ("OpenCV", True)),
            "台帳と違う（署名した組織：台帳は -、実際は OpenCV）：",
        ),
        # 中身が変わった（同じ名前で作り直したライブラリなど）
        (
            ("write", f"{SITE_PREFIX}pypdfium2_raw/pdfium.dll", None),
            "台帳と違う（SHA-256：",
        ),
        # 入れたライブラリが変わった
        (
            ("library", f"{SITE_PREFIX}cv2/cv2.pyd", "opencv-python-headless 5.0.1"),
            "台帳と違う（ライブラリ：台帳は opencv-python-headless 5.0.0.93、実際は opencv-python-headless 5.0.1）：",
        ),
    ],
)
def test_check_signatures_reports_parts_off_ledger(tmp_path, change, expected):
    """台帳から外れたら、その部品の位置と理由を返す（make_dist は配布用パッケージを作るのを止める）"""
    signs, parts, libraries = make_bundle(tmp_path)
    kind, rel, value = change
    key = f"{make_dist.FOLDER}/{rel}"
    target = tmp_path / key
    if kind == "add":
        target.write_bytes(b"MZ new")
        signs[key] = value
        libraries[rel] = "numpy 2.5.4"
    elif kind == "set":
        signs[key] = value
    elif kind == "write":
        target.write_bytes(b"MZ changed")
    elif kind == "library":
        libraries[rel] = value
    else:
        target.unlink()
    _, problems, found = make_dist.check_signatures(
        tmp_path, lambda p: signs[p.relative_to(tmp_path).as_posix()], libraries, parts
    )
    assert problems and problems[0].startswith(expected)
    assert all(problem.endswith(rel) for problem in problems)
    if kind == "add":
        # 台帳になかった部品は、アプリが使う部品として、作った部品の台帳に入れる（--write-parts で書く）
        assert next(part for part in found if part.path == rel).used


@pytest.mark.parametrize("used", [True, False])
def test_check_signatures_stops_unsigned_used_part_outside_site_packages(
    tmp_path, used
):
    """署名のない部品のうちアプリが使うものは、site-packages の中にあること（起動のときの部品の確認は、site-packages の
    下の部品だけを確かめるので、外の部品は、台帳に書いてあっても確かめられない）。アプリが使わない部品は、外にあってよい"""
    signs, parts, libraries = make_bundle(tmp_path)
    rel = "python/_example.pyd"
    p = tmp_path / make_dist.FOLDER / rel
    p.write_bytes(b"MZ example")
    signs[f"{make_dist.FOLDER}/{rel}"] = (None, False)
    parts.append(Part(rel, "Python 3.14.10", "-", used, make_dist.sha256(p)))
    libraries[rel] = "Python 3.14.10"
    _, problems, _ = make_dist.check_signatures(
        tmp_path, lambda p: signs[p.relative_to(tmp_path).as_posix()], libraries, parts
    )
    expected = f"署名のない部品が site-packages の外にある（起動のときの部品の確認で確かめられない）：{rel}"
    assert problems == ([expected] if used else [])


def test_found_parts_keep_used_of_ledger(tmp_path):
    """作った部品の台帳は、アプリが使うか（used）を台帳の値のまま残す（--write-parts で書き直しても変わらない）"""
    signs, parts, libraries = make_bundle(tmp_path)
    (tmp_path / make_dist.FOLDER / SITE_PREFIX / "cv2" / "cv2.pyd").write_bytes(b"MZ 2")
    _, _, found = make_dist.check_signatures(
        tmp_path, lambda p: signs[p.relative_to(tmp_path).as_posix()], libraries, parts
    )
    used = {part.path: part.used for part in found}
    assert used == {part.path: part.used for part in parts}
    assert used[f"{SITE_PREFIX}numpy/random/mtrand.cp314-win_amd64.pyd"] is False


def test_part_libraries(tmp_path):
    """部品のライブラリ：site-packages の部品は配布物の RECORD、python フォルダにコピーしたランタイムはコピー元、ほかの
    python フォルダの部品は同梱の Python。どれでもない部品は入れない"""
    base = tmp_path / make_dist.FOLDER
    site = base / SITE_PREFIX
    for rel in ("python/python.exe", "python/msvcp140.dll", f"{SITE_PREFIX}PySide6/msvcp140.dll",
                f"{SITE_PREFIX}cv2/cv2.pyd", f"{SITE_PREFIX}stray/x.pyd"):  # fmt: skip
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_bytes(b"MZ")
    for name, release, files in (
        ("PySide6_Essentials", "6.12.0", ["PySide6/msvcp140.dll"]),
        ("opencv-python-headless", "5.0.0.93", ["cv2/cv2.pyd", "cv2/__init__.py"]),
    ):
        info = site / f"{name}-{release}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Name: {name}\nVersion: {release}\n")
        (info / "RECORD").write_text("".join(f"{f},,\n" for f in files))
    copied = {base / "python/msvcp140.dll": site / "PySide6/msvcp140.dll"}
    assert make_dist.part_libraries(base, copied) == {
        "python/python.exe": f"Python {make_dist.PYTHON_VERSION}",
        "python/msvcp140.dll": "PySide6_Essentials 6.12.0",
        f"{SITE_PREFIX}PySide6/msvcp140.dll": "PySide6_Essentials 6.12.0",
        f"{SITE_PREFIX}cv2/cv2.pyd": "opencv-python-headless 5.0.0.93",
    }


def test_check_parts_file(tmp_path):
    """配布用パッケージに、部品の台帳が、リポジトリと同じ中身で入っていなければ止める（アプリが起動のときに読む）"""
    site = tmp_path / "site"
    dst = site / "sumikeshi_studio" / PARTS_FILE.name
    with pytest.raises(SystemExit, match="部品の台帳"):
        make_dist.check_parts_file(site)
    dst.parent.mkdir(parents=True)
    dst.write_bytes(PARTS_FILE.read_bytes() + b"x")
    with pytest.raises(SystemExit, match="部品の台帳"):
        make_dist.check_parts_file(site)
    shutil.copy(PARTS_FILE, dst)
    make_dist.check_parts_file(site)


def test_write_parts_and_public_are_exclusive():
    """--write-parts（台帳を書き直して止める）と --public（公開用のパッケージ）は、いっしょに指定できない"""
    with pytest.raises(SystemExit) as e:
        make_dist.main(["--public", "--write-parts"])
    assert e.value.code == 2


def test_bundle_writes_parts_only_after_checking():
    """build_bundle は、部品を台帳と比べた後に、その結果で続けるか止めるかを決め（finish_parts）、その後に ZIP の材料を
    置く"""
    text = (ROOT / "tools" / "make_dist.py").read_text("utf-8")
    body = text[text.index("def build_bundle(") : text.index("def pyc_magic_problem(")]
    order = [
        "check_parts_file(site)",
        "check_pyc_magic(base)",
        "compile_pyc(site)",
        "check_bundle(",
        "finish_parts(found, problems, write_parts)",
        "place_zip_files(",
        "version_commit(commit, public)",
    ]
    assert [body.index(s) for s in order] == sorted(body.index(s) for s in order)


def test_finish_parts_stops_when_parts_differ(tmp_path, monkeypatch):
    """部品が台帳と違えば、違った点を出して止める（台帳にない署名のない部品は、起動のときの部品の確認の対象にならない
    ため）。--write-parts なら、見つかった部品で台帳を書き直し、違った点を出して止める（ZIP は作らない）。どちらでも
    なければ、何もせずに返す"""
    found = [Part("python/a.dll", "lib", "-", True, "0" * 64)]
    make_dist.finish_parts(found, [], False)
    with pytest.raises(SystemExit) as stopped:
        make_dist.finish_parts(found, ["python/a.dll：台帳にない"], False)
    assert str(stopped.value) == "部品が、台帳と違いました：\npython/a.dll：台帳にない"
    ledger = tmp_path / "parts.tsv"
    monkeypatch.setattr(make_dist, "PARTS_FILE", ledger)
    with pytest.raises(SystemExit) as stopped:
        make_dist.finish_parts(found, ["python/a.dll：台帳にない"], True)
    assert ledger.read_text("utf-8") == make_dist.format_parts(found)
    assert str(stopped.value).startswith(f"部品の台帳を書き直しました（{ledger}）。")
    assert str(stopped.value).endswith("前の台帳と違った点：\npython/a.dll：台帳にない")
    with pytest.raises(SystemExit):
        make_dist.finish_parts(found, [], True)


def test_add_site_line(tmp_path):
    """python314._pth に Lib\\site-packages の行を足す（import site の行は足さない。何度呼んでも1行）"""
    pth = tmp_path / "python314._pth"
    pth.write_text(
        "python314.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n"
    )
    make_dist.add_site_line(pth)
    make_dist.add_site_line(pth)
    assert pth.read_bytes().decode().split("\r\n") == [
        "python314.zip",
        ".",
        "Lib\\site-packages",
        "",
        "# Uncomment to run site.main() automatically",
        "#import site",
        "",
    ]


def test_compile_pyc_makes_unchecked_hash_pyc_with_fixed_source_path(tmp_path):
    """site-packages の .py を、unchecked-hash の .pyc にする（頭は .pyc を作った Python の magic と、ハッシュで確かめる印だけの
    flags 0b01）。埋め込むソースのパスは PYC_SOURCE_DIR からのパスなので、別の場所で作っても同じ中身になる。コンパイルできない
    .py は、site からの位置を返す（止めない）"""
    made = []
    for name in ("a", "b"):
        site = tmp_path / name / make_dist.PYC_SOURCE_DIR
        (site / "pkg").mkdir(parents=True)
        (site / "pkg" / "__init__.py").write_text("X = 1\n")
        (site / "pkg" / "bad.py").write_text("def (:\n")
        assert make_dist.compile_pyc(site) == ["pkg/bad.py"]
        made.append(
            next((site / "pkg" / "__pycache__").glob("__init__.*.pyc")).read_bytes()
        )
    assert made[0] == made[1]
    pyc = made[0]
    assert pyc[:4] == importlib.util.MAGIC_NUMBER
    assert struct.unpack("<I", pyc[4:8])[0] == 0b01
    code = marshal.loads(pyc[16:])
    assert code.co_filename.replace("\\", "/") == (
        f"{make_dist.PYC_SOURCE_DIR}/pkg/__init__.py"
    )


def test_compile_pyc_stops_when_compileall_fails_without_named_file(
    tmp_path, monkeypatch
):
    """compileall が失敗の番号で終わり、コンパイルできなかったファイルの名前を出さないとき（compileall そのものが動かない
    など）は、.pyc のない配布用パッケージを作らないように止める"""

    def run(args, **_):
        return make_dist.subprocess.CompletedProcess(args, 1, "", "No module named x")

    monkeypatch.setattr(make_dist.subprocess, "run", run)
    with pytest.raises(SystemExit, match=".pyc を作れませんでした"):
        make_dist.compile_pyc(tmp_path)


def test_check_pyc_magic_stops_on_other_python(tmp_path):
    """.pyc を作る Python の magic が、同梱の標準ライブラリの .pyc と違えば止める（同梱の Python は、作った .pyc を使わない）"""
    (tmp_path / "python").mkdir()
    with zipfile.ZipFile(tmp_path / make_dist.STDLIB_ZIP, "w") as z:
        z.writestr("os.pyc", importlib.util.MAGIC_NUMBER + b"\0" * 12)
    make_dist.check_pyc_magic(tmp_path)
    with zipfile.ZipFile(tmp_path / make_dist.STDLIB_ZIP, "w") as z:
        z.writestr("os.pyc", b"\0\0\r\n" + b"\0" * 12)
    with pytest.raises(SystemExit):
        make_dist.check_pyc_magic(tmp_path)


def test_compile_pyc_uses_one_process(tmp_path, monkeypatch):
    """.pyc は1つのプロセスで作る（-j 1）。並べて作ると、同じソースから違う .pyc ができることがあり、作るたびに配布用パッケージ
    の中身が変わるため"""
    seen = []

    def run(args, **_):
        seen.append(args)
        return make_dist.subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(make_dist.subprocess, "run", run)
    assert make_dist.compile_pyc(tmp_path) == []
    args = seen[0]
    assert args[args.index("-j") + 1] == "1"


def test_pyc_is_made_by_python_of_the_bundled_version(tmp_path):
    """.pyc を作る Python は、同梱の Python と同じ版（3.14）にする。同梱の標準ライブラリの .pyc の magic と違えば、作るのを
    止める（違うと、同梱の Python は作った .pyc を使わない）"""
    major, minor = make_dist.PYTHON_VERSION.split(".")[:2]
    assert (sys.version_info.major, sys.version_info.minor) == (int(major), int(minor))
    assert make_dist.STDLIB_ZIP == f"python/python{major}{minor}.zip"
    (tmp_path / "python").mkdir()
    with zipfile.ZipFile(tmp_path / make_dist.STDLIB_ZIP, "w") as z:
        z.writestr("os.pyc", importlib.util.MAGIC_NUMBER + b"\0" * 12)
    assert make_dist.pyc_magic_problem(tmp_path) is None
    with zipfile.ZipFile(tmp_path / make_dist.STDLIB_ZIP, "w") as z:
        z.writestr("os.pyc", b"\x00\x00\r\n" + b"\0" * 12)
    assert "版が合いません" in make_dist.pyc_magic_problem(tmp_path)


def test_bundle_step_compiles_pyc_after_cleaning():
    """本体を作る段（build_bundle）は、__pycache__ と作った環境の残りを消し、様式とアイコンを確かめた後に、版を確かめてから
    .pyc を作る。署名の確認より前に作る（.pyc は署名の対象でない）"""
    text = (ROOT / "tools" / "make_dist.py").read_text("utf-8")
    body = text[text.index("def build_bundle(") : text.index("def pyc_magic_problem(")]
    order = [
        'for cache in base.rglob("__pycache__"):',
        "removed = remove_build_leftovers(site)",
        "check_icons(site)",
        "check_pyc_magic(base)",
        "compile_pyc(site)",
        "check_bundle(",
    ]
    assert [body.index(s) for s in order] == sorted(body.index(s) for s in order)


def test_remove_build_leftovers(tmp_path):
    """作った環境のパスを書いたスクリプト（bin）と記録（direct_url.json）、uv のロックファイルを除く"""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "sumikeshi-studio").write_text(
        "#!/workspaces/.venv/bin/python\n"
    )
    (tmp_path / ".lock").write_text("")
    for dist in ("sumikeshi_studio-0.1.0.dist-info", "numpy-2.5.4.dist-info"):
        (tmp_path / dist).mkdir()
        (tmp_path / dist / "METADATA").write_text("")
    (tmp_path / "sumikeshi_studio-0.1.0.dist-info" / "direct_url.json").write_text("{}")
    removed = make_dist.remove_build_leftovers(tmp_path)
    assert removed == [
        "bin",
        ".lock",
        "sumikeshi_studio-0.1.0.dist-info/direct_url.json",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "numpy-2.5.4.dist-info",
        "sumikeshi_studio-0.1.0.dist-info",
    ]
    assert (tmp_path / "sumikeshi_studio-0.1.0.dist-info" / "METADATA").exists()


def test_pdfium_line_and_dll_check(tmp_path):
    """version.txt の PDFium の行は、入れた pypdfium2 のバージョンの情報から作る。pdfium.dll は、決めた SHA-256 と照合し、
    違えば止める（PyPI の同じバージョンの配布物と取り違えないようにする）"""
    raw = tmp_path / "pypdfium2_raw"
    raw.mkdir()
    (tmp_path / "pypdfium2").mkdir()
    (raw / "version.json").write_text(
        '{"major": 158, "minor": 0, "build": 8125, "patch": 0, "origin": "pdfium-binaries", "flags": []}'
    )
    (tmp_path / "pypdfium2" / "version.json").write_text(
        '{"major": 5, "minor": 14, "patch": 0, "data_source": "record"}'
    )
    assert make_dist.pdfium_line(tmp_path) == (
        "PDFium: 158.0.8125.0 (pdfium-binaries; built from the source of pypdfium2 5.14.0)"
    )
    # version.txt の中身（作った日の行は、アプリが version.MADE_PREFIX で探す。時刻は書かない）
    stamp = datetime(2026, 11, 11, 9, 5)
    text = make_dist.version_file_text(stamp, tmp_path, "a" * 40)
    assert text.split("\r\n") == [
        f"Sumikeshi Studio {__version__}",
        "Built: 2026-11-11",
        "Commit: " + "a" * 40,
        f"Source: https://github.com/hohm-sdx/sumikeshi-studio (tag v{__version__})",
        f"Python: {make_dist.PYTHON_FILE} (python.org)",
        "PDFium: 158.0.8125.0 (pdfium-binaries; built from the source of pypdfium2 5.14.0)",
        "",
    ]
    assert any(s.startswith(version.MADE_PREFIX) for s in text.splitlines())
    (raw / "pdfium.dll").write_bytes(b"other")
    with pytest.raises(SystemExit):
        make_dist.check_pdfium_dll(tmp_path)


def test_icons_check(tmp_path):
    """配布用パッケージの site-packages に、アプリのアイコンのファイル（.ico と PNG）がリポジトリと同じ中身で入っていれば
    通り、ないもの・違うものがあれば止める"""
    site = tmp_path / "site"
    dst = site / "sumikeshi_studio" / "icons"
    shutil.copytree(make_dist.ICONS, dst)
    make_dist.check_icons(site)
    (dst / "icon-16.png").write_bytes(b"other")
    with pytest.raises(SystemExit):
        make_dist.check_icons(site)
    shutil.copy(make_dist.ICONS / "icon-16.png", dst)
    (dst / "sumikeshi-studio.ico").unlink()
    with pytest.raises(SystemExit):
        make_dist.check_icons(site)


def test_bundled_forms_check(tmp_path):
    """配布用パッケージの site-packages に、導入で入れる3様式（.json と見本の画像）がリポジトリと同じ中身で入っていれば通り、
    ないもの・違うもの・余分なものがあれば止める"""
    site = tmp_path / "site"
    dst = site / "sumikeshi_studio" / "bundled_forms"
    shutil.copytree(make_dist.BUNDLED_FORMS, dst)
    make_dist.check_bundled_forms(site)
    assert sorted(p.name for p in dst.iterdir()) == [
        f"{form_id}.{ext}"
        for form_id in ("nta-fuyou-r9", "nta-hoken-r8", "nta-kihai-r8")
        for ext in ("json", "png")
    ]
    (dst / "nta-hoken-r8.png").write_bytes(b"other")
    with pytest.raises(SystemExit):
        make_dist.check_bundled_forms(site)
    shutil.copy(make_dist.BUNDLED_FORMS / "nta-hoken-r8.png", dst)
    (dst / "nta-kihai-r8.json").unlink()
    with pytest.raises(SystemExit):
        make_dist.check_bundled_forms(site)
    with pytest.raises(SystemExit):
        make_dist.check_bundled_forms(tmp_path / "空")


def test_parts_ledger_is_well_formed():
    """部品の台帳は、位置の順で、位置が重ならず、SHA-256 が64桁の16進である。アプリが使う部品と使わない部品は、名前
    （nativecheck.part_key。Linux の拡張モジュールとも同じになる名前）でも重ならない（重なると、テストと試験用のパッケージで、
    読み込んだ部品を見分けられない）"""
    text = PARTS_FILE.read_text("utf-8")
    parts = nativecheck.read_parts()
    assert nativecheck.format_parts(parts) == text
    assert len({p.path for p in parts}) == len(parts)
    assert all(re.fullmatch(r"[0-9a-f]{64}", p.sha256) for p in parts)
    assert all(p.path.lower().endswith(make_dist.PE_SUFFIXES) for p in parts)
    keys = {
        used: {nativecheck.part_key(p.path) for p in parts if p.used == used}
        for used in (True, False)
    }
    assert keys[True] & keys[False] == set()
    # アプリが使わないとした部品は、site-packages の部品だけ（python フォルダの部品は、Python が読み込む）
    assert all(p.path.startswith(SITE_PREFIX) for p in parts if not p.used)
    # 署名がなくアプリが使う部品も、site-packages の部品だけ（起動のときの部品の確認は、site-packages の下だけを確かめる）
    assert all(
        p.path.startswith(SITE_PREFIX) for p in parts if p.used and p.signer == "-"
    )


def test_repo_licenses_and_targets_agree():
    """リポジトリの licenses/ の全文には、どれも対応表の行があり、対応表の全文はどれもある。原文のまま置く全文の
    SHA-256 は記録と同じ。リポジトリの直下の LICENSE は AGPL-3.0 の原文で、pyproject.toml がアプリのライセンスを
    AGPL-3.0-only とし、LICENSE と追加の許可（第7条）のファイルを配布物に入れる。配布の README（日本語版・英語版）は、
    GPL・LGPL の全文の場所を書いている"""
    src = make_dist.ROOT / "licenses"
    rows = make_dist.read_targets(src)
    texts = {
        p.relative_to(src).as_posix()
        for p in src.rglob("*")
        if p.is_file() and p.name != make_dist.LICENSE_TARGETS
    }
    assert {t for t, _ in rows} == texts
    for name, digest in make_dist.LICENSE_TEXTS.items():
        assert hashlib.sha256((src / name).read_bytes()).hexdigest() == digest
    project_license = make_dist.ROOT / make_dist.PROJECT_LICENSE
    assert (
        hashlib.sha256(project_license.read_bytes()).hexdigest()
        == make_dist.PROJECT_LICENSE_SHA256
    )
    project = tomllib.loads((make_dist.ROOT / "pyproject.toml").read_text("utf-8"))
    assert project["project"]["license"] == "AGPL-3.0-only"
    assert project["project"]["license-files"] == [
        make_dist.PROJECT_LICENSE,
        make_dist.PROJECT_LICENSE_EXCEPTION,
    ]
    exception = (make_dist.ROOT / make_dist.PROJECT_LICENSE_EXCEPTION).read_text(
        "utf-8"
    )
    assert "Additional permission under GNU AGPL version 3 section 7" in exception
    for readme_name in make_dist.README_FILES:
        readme = (make_dist.ZIP_FILES / readme_name).read_text("utf-8-sig")
        for name in ("GPL-3.0.txt", "LGPL-3.0.txt"):
            assert f"{make_dist.LICENSE_DIR}\\{name}" in readme


def fake_dist(site: Path, name: str, version: str, meta: str, files=(), extra=()):
    """仮の配布物（dist-info の METADATA と RECORD）。files はライセンスのファイル、extra はほかのファイル
    （どちらも site-packages からの位置）"""
    info = site / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n{meta}\n"
    )
    for rel in (*files, *extra):
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_text(f"text of {rel}")
    record = [f"{info.name}/METADATA,,", *(f"{r},," for r in (*files, *extra))]
    (info / "RECORD").write_text("\n".join(record) + "\n")


def license_setup(tmp_path: Path, rows: list[str], texts=("qt/x.txt", "vc.txt")):
    """仮のパッケージ（python フォルダと site-packages の配布物）と、仮のリポジトリの licenses/"""
    base = tmp_path / make_dist.FOLDER
    site = base / "python" / "Lib" / "site-packages"
    (base / "python").mkdir(parents=True)
    (base / "python" / "LICENSE.txt").write_text("PSF")
    (base / "python" / "vcruntime140.dll").write_bytes(b"MZ")
    fake_dist(
        site,
        "alpha",
        "1.0",
        "License-Expression: MIT",
        ["alpha-1.0.dist-info/licenses/LICENSE"],
    )
    fake_dist(
        site,
        "beta",
        "2.0",
        "Classifier: License :: OSI Approved :: Apache Software License",
    )
    fake_dist(
        site,
        "gamma",
        "3.0",
        "License: BSD",
        ["gamma/LICENSE.txt", "gamma-3.0.dist-info/COPYING"],
        ["gamma/core.dll", "gamma/__init__.py"],
    )
    fake_dist(
        site,
        "sumikeshi-studio",
        "0.1.0",
        "License-Expression: AGPL-3.0-only",
        [
            "sumikeshi_studio-0.1.0.dist-info/licenses/LICENSE",
            "sumikeshi_studio-0.1.0.dist-info/licenses/LICENSE-EXCEPTION.txt",
        ],
    )
    for name in (make_dist.PROJECT_LICENSE, make_dist.PROJECT_LICENSE_EXCEPTION):
        shutil.copy2(make_dist.ROOT / name, tmp_path / name)
    src = tmp_path / "licenses"
    src.mkdir()
    shutil.copy2(make_dist.ROOT / "licenses" / "Apache-2.0.txt", src / "Apache-2.0.txt")
    for name in texts:
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_text(f"text {name}")
    (src / make_dist.LICENSE_TARGETS).write_text("# 説明\n" + "\n".join(rows) + "\n")
    return base, site, src


ROWS = [
    "Apache-2.0.txt\tbeta",
    "qt/x.txt\tpython/Lib/site-packages/gamma/core.dll",
    "vc.txt\tpython/vcruntime140*.dll",
]


def test_make_licenses_copies_texts_and_writes_index(tmp_path):
    """リポジトリの全文と、配布物ごとのライセンスのファイル（配布物の名前のフォルダ）をコピーし、配布物ごとのバージョン・
    ライセンス・全文の場所の一覧を書く。ファイルの型の対象は、そのファイルを持つ配布物（python フォルダなら Python）に
    付ける。アプリ自身の配布物も、ほかの配布物と同じに一覧に入れる"""
    base, site, src = license_setup(tmp_path, ROWS)
    index = make_dist.make_licenses(base, site, src)
    dest = base / make_dist.LICENSE_DIR
    assert sorted(
        p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()
    ) == [
        "Apache-2.0.txt",
        "alpha/LICENSE",
        "gamma/COPYING",
        "gamma/gamma/LICENSE.txt",
        "index.txt",
        "qt/x.txt",
        "sumikeshi-studio/LICENSE",
        "sumikeshi-studio/LICENSE-EXCEPTION.txt",
        "vc.txt",
    ]
    assert (dest / "gamma/gamma/LICENSE.txt").read_text() == "text of gamma/LICENSE.txt"
    assert index.split("\r\n") == [
        "Licenses of the components included in this package",
        "(made by tools/make_dist.py when this package was built)",
        "",
        f"Python {make_dist.PYTHON_VERSION} (python.org)",
        "  License: PSF-2.0",
        "  python\\LICENSE.txt",
        "  licenses\\vc.txt",
        "",
        "alpha 1.0",
        "  License: MIT",
        "  licenses\\alpha\\LICENSE",
        "",
        "beta 2.0",
        "  License: Apache Software License",
        "  licenses\\Apache-2.0.txt",
        "",
        "gamma 3.0",
        "  License: BSD",
        "  licenses\\gamma\\COPYING",
        "  licenses\\gamma\\gamma\\LICENSE.txt",
        "  licenses\\qt\\x.txt",
        "",
        "sumikeshi-studio 0.1.0",
        "  License: AGPL-3.0-only",
        "  licenses\\sumikeshi-studio\\LICENSE",
        "  licenses\\sumikeshi-studio\\LICENSE-EXCEPTION.txt",
        "",
        "Microsoft Visual C++ Runtime files in this package",
        "  Terms: licenses\\vc.txt",
        "  python\\vcruntime140.dll",
        f"    from: Python {make_dist.PYTHON_VERSION} (python.org)",
        "",
    ]
    assert (dest / "index.txt").read_bytes() == index.encode("utf-8-sig")


def test_make_licenses_lists_vc_runtime_files(tmp_path):
    """一覧の最後に、配布用パッケージの中の Visual C++ のランタイムのファイルを全部（名前に「-」と16進の文字を付けたものも）、
    場所と、どの配布物から来たかを付けて書く。make_dist がコピーしたものは、コピー元の配布物と、コピー元の場所を書く"""
    rows = [
        *ROWS,
        "vc.txt\tpython/msvcp140*.dll",
        "vc.txt\tpython/Lib/site-packages/delta/*140*.dll",
        "vc.txt\tpython/Lib/site-packages/delta.libs/msvcp140-*.dll",
    ]
    base, site, src = license_setup(tmp_path, rows)
    fake_dist(
        site,
        "delta",
        "4.0",
        "License: BSD",
        ["delta/LICENSE"],
        [
            "delta/msvcp140.dll",
            "delta/vcomp140.dll",
            "delta/core.pyd",
            "delta.libs/msvcp140-0123abcd.dll",
        ],
    )
    shutil.copy2(site / "delta" / "msvcp140.dll", base / "python" / "msvcp140.dll")
    index = make_dist.make_licenses(
        base,
        site,
        src,
        copies={"python/msvcp140.dll": "python/Lib/site-packages/delta/msvcp140.dll"},
    )
    lines = index.split("\r\n")
    assert lines[lines.index("delta 4.0") :] == [
        "delta 4.0",
        "  License: BSD",
        "  licenses\\delta\\delta\\LICENSE",
        "  licenses\\vc.txt",
        "",
        "gamma 3.0",
        "  License: BSD",
        "  licenses\\gamma\\COPYING",
        "  licenses\\gamma\\gamma\\LICENSE.txt",
        "  licenses\\qt\\x.txt",
        "",
        "sumikeshi-studio 0.1.0",
        "  License: AGPL-3.0-only",
        "  licenses\\sumikeshi-studio\\LICENSE",
        "  licenses\\sumikeshi-studio\\LICENSE-EXCEPTION.txt",
        "",
        "Microsoft Visual C++ Runtime files in this package",
        "  Terms: licenses\\vc.txt",
        "  python\\Lib\\site-packages\\delta.libs\\msvcp140-0123abcd.dll",
        "    from: delta 4.0",
        "  python\\Lib\\site-packages\\delta\\msvcp140.dll",
        "    from: delta 4.0",
        "  python\\Lib\\site-packages\\delta\\vcomp140.dll",
        "    from: delta 4.0",
        "  python\\msvcp140.dll",
        "    from: delta 4.0",
        "    copied from: python\\Lib\\site-packages\\delta\\msvcp140.dll",
        "  python\\vcruntime140.dll",
        f"    from: Python {make_dist.PYTHON_VERSION} (python.org)",
        "",
    ]


@pytest.mark.parametrize(
    ("row", "add", "in_record", "expected"),
    [
        # 対応表の型のどれにも当てはまらない（gamma の配布物にある concrt140.dll）
        (
            None,
            "gamma/concrt140.dll",
            True,
            (
                "対応表のファイルの型のどれにも当てはまらない Visual C++ のランタイム："
                "python/Lib/site-packages/gamma/concrt140.dll"
            ),
        ),
        # 型には当てはまるが、どの配布物の RECORD にもない
        (
            "vc.txt\tpython/Lib/site-packages/stray/*.dll",
            "stray/vcruntime140.dll",
            False,
            (
                "どの配布物から来たかわからない Visual C++ のランタイム："
                "python/Lib/site-packages/stray/vcruntime140.dll"
            ),
        ),
    ],
)
def test_make_licenses_stops_on_unlisted_vc_runtime(
    tmp_path, row, add, in_record, expected
):
    base, site, src = license_setup(tmp_path, [*ROWS, *([row] if row else [])])
    (site / add).parent.mkdir(parents=True, exist_ok=True)
    (site / add).write_bytes(b"MZ")
    if in_record:
        with (site / "gamma-3.0.dist-info" / "RECORD").open("a") as f:
            f.write(f"{add},,\n")
    with pytest.raises(SystemExit, match=re.escape(expected)):
        make_dist.make_licenses(base, site, src)
    assert not (base / make_dist.LICENSE_DIR).exists()


@pytest.mark.parametrize(
    ("rows", "texts", "expected"),
    [
        # 足りない：ライセンスのファイルも対応表の行もない配布物（beta）
        (
            ROWS[1:],
            ("qt/x.txt", "vc.txt"),
            "足りない：beta 2.0（配布物にライセンスのファイルがなく",
        ),
        # 余計：対象が配布用パッケージに1つもない全文
        (
            [
                *ROWS[:2],
                "vc.txt\tpython/Lib/site-packages/nothere.dll",
                "vc.txt\tdelta",
            ],
            ("qt/x.txt", "vc.txt"),
            "余計な全文（対象が配布用パッケージに1つもない）：vc.txt（対象：python/Lib/site-packages/nothere.dll、delta）",
        ),
        # 対応表に行のない全文
        (ROWS, ("qt/x.txt", "vc.txt", "extra.txt"), "対応表に行がない全文：extra.txt"),
        # 対応表にあって licenses/ にない全文
        (
            [*ROWS, "gone.txt\tbeta"],
            ("qt/x.txt", "vc.txt"),
            "対応表にあって licenses/ にない全文：gone.txt",
        ),
    ],
)
def test_make_licenses_stops_on_missing_or_extra(tmp_path, rows, texts, expected):
    base, site, src = license_setup(tmp_path, rows, texts)
    with pytest.raises(SystemExit, match=re.escape(expected)):
        make_dist.make_licenses(base, site, src)
    assert not (base / make_dist.LICENSE_DIR).exists()


def test_make_licenses_checks_original_texts(tmp_path):
    """原文のまま置く全文（GPL・LGPL・Apache-2.0）の SHA-256 が記録と違えば止める"""
    base, site, src = license_setup(tmp_path, ROWS)
    (src / "Apache-2.0.txt").write_text("changed")
    with pytest.raises(
        SystemExit, match="licenses/Apache-2.0.txt の SHA-256 が記録と違います"
    ):
        make_dist.make_licenses(base, site, src)


@pytest.mark.parametrize(
    ("name", "change", "expected"),
    [
        ("LICENSE", "changed", "リポジトリの直下の LICENSE が、AGPL-3.0 の原文"),
        ("LICENSE", None, "リポジトリの直下の LICENSE が、AGPL-3.0 の原文"),
        (
            "LICENSE-EXCEPTION.txt",
            None,
            "リポジトリの直下に、AGPL-3.0 の追加の許可のファイル LICENSE-EXCEPTION.txt がありません",
        ),
    ],
)
def test_make_licenses_checks_project_license(tmp_path, name, change, expected):
    """リポジトリの直下の LICENSE（アプリのライセンス）が AGPL-3.0 の原文と違うか、ないとき、追加の許可のファイルが
    ないときは止める"""
    base, site, src = license_setup(tmp_path, ROWS)
    if change is None:
        (tmp_path / name).unlink()
    else:
        (tmp_path / name).write_text(change)
    with pytest.raises(SystemExit, match=re.escape(expected)):
        make_dist.make_licenses(base, site, src)
    assert not (base / make_dist.LICENSE_DIR).exists()


def test_make_licenses_needs_project_license_files_in_bundle(tmp_path):
    """配布用パッケージに入るアプリ自身の配布物に、LICENSE と追加の許可のファイルがなければ止める（pyproject.toml の
    license-files から外れたとき）"""
    base, site, src = license_setup(tmp_path, ROWS)
    record = site / "sumikeshi_studio-0.1.0.dist-info" / "RECORD"
    record.write_text(
        "".join(
            line
            for line in record.read_text().splitlines(keepends=True)
            if "LICENSE-EXCEPTION" not in line
        )
    )
    with pytest.raises(
        SystemExit,
        match=re.escape(
            "アプリ自身の配布物（sumikeshi-studio）に、LICENSE-EXCEPTION.txt がありません"
        ),
    ):
        make_dist.make_licenses(base, site, src)


def test_vc_runtime_versions(tmp_path):
    """配布用パッケージの中の Visual C++ のランタイム（numpy・shapely が名前を変えて同梱するものを含む）の、バージョンの情報のファイルの
    バージョンを読む（バージョンを上げるときに、Microsoft の修正と比べるため）"""

    def dll(version: tuple[int, int, int, int]) -> bytes:
        a, b, c, d = version
        info = struct.pack("<IIII", 0xFEEF04BD, 0x10000, (a << 16) | b, (c << 16) | d)
        return b"MZ" + bytes(100) + info + bytes(40)

    assert make_dist.file_version(dll((14, 44, 35211, 0))) == "14.44.35211.0"
    assert make_dist.file_version(b"MZ" + bytes(200)) is None
    (tmp_path / "python" / "Lib" / "site-packages" / "shapely.libs").mkdir(parents=True)
    (tmp_path / "python" / "vcruntime140.dll").write_bytes(dll((14, 51, 36247, 0)))
    libs = tmp_path / "python" / "Lib" / "site-packages" / "shapely.libs"
    (libs / "msvcp140-0fa7eb792d3fbcf2233e4ea47e9144b9.dll").write_bytes(
        dll((14, 44, 35229, 0))
    )
    (libs / "geos-abc.dll").write_bytes(dll((3, 14, 1, 0)))  # ランタイムではない
    assert make_dist.vc_runtime_versions(tmp_path) == {
        "python/Lib/site-packages/shapely.libs/msvcp140-0fa7eb792d3fbcf2233e4ea47e9144b9.dll": "14.44.35229.0",
        "python/vcruntime140.dll": "14.51.36247.0",
    }


def test_names_of_bundle():
    """配布用パッケージの名前：ZIP は sumikeshi-studio-<バージョン>-win64.zip（日付は入れない）、中の先頭のフォルダは sumikeshi-studio、
    本体の ZIP は app/app.zip、その値は app/app.json。中のファイルとフォルダの名前は英語。packaging/zip/ の配置のまま入れるので、
    一番上にはダブルクリックする .bat と README だけを置き、PowerShell のスクリプトは scripts/ に置く"""
    assert (make_dist.NAME, make_dist.FOLDER) == (
        "sumikeshi-studio",
        "sumikeshi-studio",
    )
    assert make_dist.package_name() == f"sumikeshi-studio-{__version__}-win64"
    assert (make_dist.APP_DIR, make_dist.APP_ZIP, make_dist.APP_JSON) == (
        "app",
        "app.zip",
        "app.json",
    )
    assert (make_dist.LICENSE_DIR, version.VERSION_FILE) == ("licenses", "version.txt")
    assert make_dist.README_FILES == ("README-ja.txt", "README-en.txt")
    assert make_dist.ZIP_FILES == ZIP_FILES
    names = [p.relative_to(ZIP_FILES).as_posix() for p in ZIP_FILES.rglob("*")]
    assert sorted(names) == [
        "README-en.txt",
        "README-ja.txt",
        "install.bat",
        "scripts",
        "scripts/common.ps1",
        "scripts/find_powershell.bat",
        "scripts/install.ps1",
        "scripts/uninstall.ps1",
        "start.bat",
        "sumikeshi-cli.bat",
        "uninstall.bat",
    ]


def test_zip_files_are_placed_in_outer_or_app(tmp_path):
    """packaging/zip/ のファイルは、表（ZIP_PLACES）のとおり、外（アプリの利用者が展開して install.bat を動かすもの）と本体
    （導入先のフォルダになる app.zip）に入れる：導入のスクリプトは外だけ、アンインストールと起動の .bat は本体だけ、README と、
    導入とアンインストールのスクリプトが読み込む common.ps1 と、install.bat と uninstall.bat が呼ぶ find_powershell.bat は
    両方。表に書いていないファイルが packaging/zip/ にあるか、表のファイルが packaging/zip/ になければ、作らずに止める"""
    files = {
        p.relative_to(ZIP_FILES).as_posix() for p in ZIP_FILES.rglob("*") if p.is_file()
    }
    places = make_dist.ZIP_PLACES
    assert set(places) == files
    outer, app = make_dist.OUTER, make_dist.APP
    assert {f for f, where in places.items() if where == (outer,)} == {
        "install.bat",
        "scripts/install.ps1",
    }
    assert {f for f, where in places.items() if where == (app,)} == {
        "uninstall.bat",
        "scripts/uninstall.ps1",
        "start.bat",
        "sumikeshi-cli.bat",
    }
    assert {f for f, where in places.items() if set(where) == {outer, app}} == {
        *make_dist.README_FILES,
        "scripts/common.ps1",
        "scripts/find_powershell.bat",
    }
    make_dist.place_zip_files(ZIP_FILES, tmp_path / "app", tmp_path / "outer")
    got = {
        place: sorted(
            p.relative_to(tmp_path / place).as_posix()
            for p in (tmp_path / place).rglob("*")
            if p.is_file()
        )
        for place in ("outer", "app")
    }
    assert got == {
        "outer": sorted(f for f, where in places.items() if outer in where),
        "app": sorted(f for f, where in places.items() if app in where),
    }
    assert (tmp_path / "outer" / "scripts" / "install.ps1").read_bytes() == (
        ZIP_FILES / "scripts" / "install.ps1"
    ).read_bytes()
    extra = tmp_path / "zip"
    shutil.copytree(ZIP_FILES, extra)
    (extra / "extra.bat").write_text("@echo off")
    with pytest.raises(SystemExit, match="extra.bat"):
        make_dist.place_zip_files(extra, tmp_path / "a2", tmp_path / "o2")


@pytest.mark.parametrize(
    ("name", "unsafe"),
    [
        ("python/python.exe", False),
        ("licenses/qt/a..b.txt", False),
        ("empty/", False),
        ("../outside.txt", True),
        ("a/../../b.txt", True),
        ("/abs.txt", True),
        ("C:/x.txt", True),
        ("c:x.txt", True),
        ("a\\..\\b.txt", True),
        ("../", True),
    ],
)
def test_unsafe_names_in_app_zip(name, unsafe):
    """本体の ZIP の中の名前のうち、展開先の外を指しうるもの（.. の段・絶対パス・ドライブの指定・\\ の区切り）を見つける"""
    assert (make_dist.unsafe_names([name]) == [name]) is unsafe


def test_write_app_zip_holds_install_folder_and_values(tmp_path):
    """本体の ZIP の中のパスは、導入先のフォルダ（本体）からの相対パスで、先頭のフォルダを付けない。中身のないフォルダは、
    フォルダの項目として入れる。app.json に書く値（バージョン・ZIP の名前・ファイルの数・大きさ・SHA-256）は、作った ZIP の
    ものと同じで、文は ASCII だけ。展開先の外を指しうる名前のファイルがあれば、作らずに止める"""
    src = tmp_path / "bundle"
    (src / "python" / "Lib").mkdir(parents=True)
    (src / "python" / "python.exe").write_bytes(b"MZ")
    (src / "scripts").mkdir()
    (src / "scripts" / "uninstall.ps1").write_text("x")
    (src / "version.txt").write_text("v")
    (src / "empty").mkdir()
    dest = tmp_path / "out" / "app" / "app.zip"
    values = make_dist.write_app_zip(src, dest)
    with zipfile.ZipFile(dest) as z:
        names = sorted(z.namelist())
    assert names == [
        "empty/",
        "python/Lib/",
        "python/python.exe",
        "scripts/uninstall.ps1",
        "version.txt",
    ]
    assert values == {
        "files": 3,
        "bytes": dest.stat().st_size,
        "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
    }
    text = make_dist.app_manifest(values)
    assert text.isascii() and json.loads(text) == {
        "version": __version__,
        "zip": "app.zip",
        **values,
    }
    (src / "a\\b.txt").write_text(
        "x"
    )  # Windows では区切りとして読まれる名前（Linux ではファイルの名前に使える）
    with pytest.raises(SystemExit, match="展開先の外を指しうる名前"):
        make_dist.write_app_zip(src, tmp_path / "bad.zip")


def test_write_package_zip_stores_app_zip_without_compressing(tmp_path):
    """外の配布用パッケージの ZIP には、先頭のフォルダ（sumikeshi-studio）とその下のフォルダの項目も入れる。本体の ZIP は
    圧縮済みなので圧縮せずに入れ、ほかのファイルは圧縮して入れる"""
    top = tmp_path / make_dist.FOLDER
    (top / "app").mkdir(parents=True)
    (top / "app" / "app.zip").write_bytes(b"PK" + bytes(100))
    (top / "app" / "app.json").write_text("{}")
    (top / "install.bat").write_text("@echo off\r\n" * 20)
    dest = tmp_path / "pkg.zip"
    make_dist.write_package_zip(top, dest)
    with zipfile.ZipFile(dest) as z:
        infos = {i.filename: i.compress_type for i in z.infolist()}
    assert infos == {
        "sumikeshi-studio/": zipfile.ZIP_STORED,
        "sumikeshi-studio/app/": zipfile.ZIP_STORED,
        "sumikeshi-studio/app/app.json": zipfile.ZIP_DEFLATED,
        "sumikeshi-studio/app/app.zip": zipfile.ZIP_STORED,
        "sumikeshi-studio/install.bat": zipfile.ZIP_DEFLATED,
    }


def test_version_is_the_same_everywhere():
    """アプリのバージョンは、pyproject.toml の version と __version__ と uv.lock の sumikeshi-studio の version で
    同じ。バージョンを上げるときに、どれかを書き換え忘れないため"""
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = [p["version"] for p in lock["package"] if p["name"] == "sumikeshi-studio"]
    assert project["project"]["version"] == __version__
    assert locked == [__version__]


def run_git(cwd: Path, *args: str) -> str:
    """利用者の設定を読まずに git を動かす"""
    import os
    import subprocess

    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    r = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True
    )
    return r.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """コミットが1つある一時のリポジトリ（ROOT の外。source_commit が上のフォルダのリポジトリを見ないように、
    GIT_CEILING_DIRECTORIES で探す範囲を限る）"""
    if not make_dist.shutil.which("git"):
        pytest.skip("git がない")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    root = tmp_path / "repo"
    root.mkdir()
    run_git(root, "init", "-q")
    (root / "a.txt").write_text("a")
    run_git(root, "add", "a.txt")
    run_git(root, "commit", "-q", "-m", "a")
    return root


def test_source_commit_without_changes(repo):
    """version.txt の Commit の行の値：変更がなければ 40桁のハッシュだけ"""
    head = run_git(repo, "rev-parse", "HEAD")
    (repo / "untracked.txt").write_text("x")  # 追跡していないファイルは数えない
    assert make_dist.source_commit(repo) == head


def test_source_commit_with_uncommitted_changes(repo):
    head = run_git(repo, "rev-parse", "HEAD")
    (repo / "a.txt").write_text("changed")
    assert make_dist.source_commit(repo) == f"{head} (uncommitted changes)"


def test_public_package_stops_on_untracked_files_in_src(repo, monkeypatch):
    """公開用のパッケージは、src/ に git が追跡していないファイル（無視されたファイルも含む。__pycache__ の中のほか）があれば、
    作り始める前に止める（uv build がそのファイルをアプリの配布物に入れ、公開のリポジトリの同じタグにないファイルが入る
    ため）。公開用でない配布用パッケージは止めない"""
    package = repo / "src" / "sumikeshi_studio"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (repo / ".gitignore").write_text("core.*\n__pycache__/\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "src")
    (package / "__pycache__").mkdir()
    (package / "__pycache__" / "x.cpython-314.pyc").write_bytes(b"")
    monkeypatch.setattr(make_dist, "ROOT", repo)
    monkeypatch.setattr(make_dist, "source_commit", lambda: "c" * 40)
    assert make_dist.start(True)[1] == "c" * 40
    (package / "stray.txt").write_text("x")
    (package / "core.12345").write_bytes(b"")
    with pytest.raises(SystemExit) as stopped:
        make_dist.start(True)
    assert str(stopped.value) == (
        "src/ に git が追跡していないファイルがあるので、公開用のパッケージを作りません（消すか、コミットしてから作る）："
        "src/sumikeshi_studio/core.12345、src/sumikeshi_studio/stray.txt"
    )
    assert make_dist.start(False)[1] == "c" * 40


def test_source_commit_outside_repository(tmp_path, monkeypatch):
    """git のリポジトリでない・git がないときは unknown（配布用パッケージを作るのは止めない）"""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    plain = tmp_path / "plain"
    plain.mkdir()
    assert make_dist.source_commit(plain) == "unknown"
    monkeypatch.setattr(make_dist.shutil, "which", lambda name: None)
    assert make_dist.source_commit(ROOT) == "unknown"


def test_commit_line_does_not_change_build_time(monkeypatch, tmp_path):
    """version.txt に Commit の行があっても、作った日（version.made_at）は Built の行を読む"""
    monkeypatch.setattr(make_dist, "pdfium_line", lambda site: "PDFium: x")
    text = make_dist.version_file_text(
        datetime(2026, 11, 13, 9, 30), tmp_path, "b" * 40 + " (uncommitted changes)"
    )
    assert "\r\nCommit: " + "b" * 40 + " (uncommitted changes)\r\n" in text
    monkeypatch.setattr(version, "_version_file", lambda: text)
    assert version.made_at() == "2026-11-13"
    assert version.version_text() == f"{__version__} (built 2026-11-13)"


def test_public_package_writes_source_without_commit(monkeypatch, tmp_path):
    """公開用のパッケージ（commit が None）の version.txt は、Commit の行を書かず、Source の行を書く"""
    monkeypatch.setattr(make_dist, "pdfium_line", lambda site: "PDFium: x")
    text = make_dist.version_file_text(datetime(2026, 11, 17, 9, 0), tmp_path, None)
    assert text.split("\r\n") == [
        f"Sumikeshi Studio {__version__}",
        "Built: 2026-11-17",
        f"Source: https://github.com/hohm-sdx/sumikeshi-studio (tag v{__version__})",
        f"Python: {make_dist.PYTHON_FILE} (python.org)",
        "PDFium: x",
        "",
    ]


def test_public_package_does_not_write_commit(monkeypatch, tmp_path):
    """--public は、build_bundle に公開用であることを渡し、公開用のパッケージの version.txt には元のコミットを書かない
    （version_commit。公開用でなければ書く）"""
    monkeypatch.setattr(make_dist, "OUT_DIR", tmp_path / "dist")
    monkeypatch.setattr(
        make_dist, "start", lambda public: (datetime(2026, 12, 2), "c" * 40)
    )
    seen = []

    def build(work, stamp, commit, public, write_parts):
        seen.append((commit, public, make_dist.version_commit(commit, public)))
        raise SystemExit("試験のため止める")

    monkeypatch.setattr(make_dist, "build_bundle", build)
    for argv, public in (([], False), (["--public"], True)):
        with pytest.raises(SystemExit, match="試験のため止める"):
            make_dist.main(argv)
    assert seen == [("c" * 40, False, "c" * 40), ("c" * 40, True, None)]


def test_public_package_needs_committed_tree(monkeypatch, tmp_path):
    """公開用のパッケージは、コミットしていない変更があるときと、元のコミットが分からないときは、作り始める前に止める
    （dist/ に同じ名前の ZIP がないときの理由。出力先は、手元の dist/ でなく一時のフォルダにする）"""
    assert make_dist.public_commit_problem("c" * 40) is None
    assert "コミットしていない変更" in make_dist.public_commit_problem(
        "c" * 40 + " (uncommitted changes)"
    )
    assert "元のコミットが分からない" in make_dist.public_commit_problem("unknown")
    monkeypatch.setattr(
        make_dist, "source_commit", lambda: "c" * 40 + " (uncommitted changes)"
    )
    monkeypatch.setattr(make_dist, "signature_tool", lambda: pytest.fail("作り始めた"))
    assert make_dist.OUT_DIR == tmp_path / "dist"
    with pytest.raises(SystemExit, match="コミットしていない変更"):
        make_dist.main(["--public"])


def test_sha256_reads_large_files_in_parts(tmp_path):
    """ファイルの SHA-256 は、少しずつ読んでも、全体を一度に読んだときと同じ（読む単位の 1MB を超えるファイルと空のファイル）"""
    data = bytes(range(256)) * 9000  # 約 2.2MB
    path = tmp_path / "a.bin"
    path.write_bytes(data)
    assert make_dist.sha256(path) == hashlib.sha256(data).hexdigest()
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    assert make_dist.sha256(empty) == hashlib.sha256(b"").hexdigest()


def test_main_builds_bundle_then_writes_zip(tmp_path, monkeypatch, capsys):
    """main は、本体と外のフォルダを作り（build_bundle）、本体を app/app.zip に、外を配布用パッケージの ZIP にまとめ
    （write_distribution）、値を出す（report）。app.json は app.zip の大きさ・SHA-256・ファイルの数を書く"""
    monkeypatch.setattr(make_dist, "OUT_DIR", tmp_path / "dist")
    monkeypatch.setattr(
        make_dist, "start", lambda public: (datetime(2026, 11, 29, 12, 0), "c" * 40)
    )

    def build(work, stamp, commit, public, write_parts):
        assert write_parts is False
        base = work / "bundle" / make_dist.FOLDER
        outer = work / "outer" / make_dist.FOLDER
        (base / "python").mkdir(parents=True)
        (base / "python" / "python.exe").write_bytes(b"MZ")
        outer.mkdir(parents=True)
        (outer / "install.bat").write_bytes(b"@echo off\r\n")
        return make_dist.Bundle(
            base=base,
            outer=outer,
            copied={},
            runtimes={},
            removed=[],
            pruned=[],
            counts=Counter(),
            crl_list=[],
            crl_rounds=1,
            license_count=0,
        )

    monkeypatch.setattr(make_dist, "build_bundle", build)
    make_dist.main([])
    zip_path = tmp_path / "dist" / f"{make_dist.NAME}-{__version__}-win64.zip"
    with zipfile.ZipFile(zip_path) as z:
        files = sorted(n for n in z.namelist() if not n.endswith("/"))
        app_zip = z.read(f"{make_dist.FOLDER}/app/app.zip")
        app_json = json.loads(z.read(f"{make_dist.FOLDER}/app/app.json"))
    assert files == [
        f"{make_dist.FOLDER}/app/app.json",
        f"{make_dist.FOLDER}/app/app.zip",
        f"{make_dist.FOLDER}/install.bat",
    ]
    assert app_json["sha256"] == hashlib.sha256(app_zip).hexdigest()
    assert app_json["files"] == 1 and app_json["bytes"] == len(app_zip)
    assert zipfile.ZipFile(io.BytesIO(app_zip)).namelist() == ["python/python.exe"]
    out = capsys.readouterr().out
    assert str(zip_path) in out and "コンパイルできなかった .py：なし" in out


def test_main_refuses_existing_zip(tmp_path, monkeypatch):
    """main は、dist/ に同じ名前の ZIP があれば、作り始める前に止める（名前に日付を入れないので、作り直すと、前に配ったものと
    同じ名前の、中身の違うファイルになるため）。部品の台帳を書き直すだけのとき（ZIP を書かない）は止めない"""
    monkeypatch.setattr(make_dist, "OUT_DIR", tmp_path / "dist")
    (tmp_path / "dist").mkdir()
    zip_path = tmp_path / "dist" / f"{make_dist.NAME}-{__version__}-win64.zip"
    zip_path.write_bytes(b"old")
    monkeypatch.setattr(make_dist, "start", lambda public: pytest.fail("作り始めた"))
    with pytest.raises(SystemExit) as stopped:
        make_dist.main([])
    assert f"同じ名前のファイルがあるので、作りません：{zip_path.name}" in str(
        stopped.value
    )
    assert "移すか消してから" in str(stopped.value)
    assert zip_path.read_bytes() == b"old"
    started = []
    monkeypatch.setattr(
        make_dist,
        "start",
        lambda public: started.append(public) or (datetime(2026, 11, 29), "c" * 40),
    )
    monkeypatch.setattr(
        make_dist, "build_bundle", lambda *a: sys.exit("台帳を書き直しました")
    )
    with pytest.raises(SystemExit, match="台帳を書き直しました"):
        make_dist.main(["--write-parts"])
    assert started == [False]


# ---- 配布用パッケージに入れる PySide6 の部品


def pe_with_imports(imports=(), delayed=()) -> bytes:
    """インポート表と遅延読み込みの表だけを持つ、64ビットの PE（動かない。dll_imports が読む所だけを持つ）"""
    va, raw = 0x1000, 0x200
    dly = 20 * (len(imports) + 1)  # 表の終わりの、0 の項目を含む
    names_at = dly + 32 * (len(delayed) + 1)
    body = bytearray(names_at)
    names = b""
    rvas = {}
    for name in (*imports, *delayed):
        rvas[name] = va + names_at + len(names)
        names += name.encode("ascii") + b"\0"
    for i, name in enumerate(imports):
        struct.pack_into("<5I", body, 20 * i, 0, 0, 0, rvas[name], 0)
    for i, name in enumerate(delayed):
        struct.pack_into("<8I", body, dly + 32 * i, 1, rvas[name], 0, 0, 0, 0, 0, 0)
    body += names
    pe, opt = 0x80, 0x80 + 24
    head = bytearray(raw)
    head[0:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, pe)
    head[pe : pe + 4] = b"PE\0\0"
    struct.pack_into("<HH", head, pe + 4, 0x8664, 1)  # 64ビットの CPU、セクションは1つ
    struct.pack_into("<H", head, pe + 20, 240)  # オプションのヘッダーの大きさ
    struct.pack_into("<H", head, opt, 0x20B)  # PE32+
    if imports:
        struct.pack_into("<II", head, opt + 112 + 8 * 1, va, dly)
    if delayed:
        struct.pack_into("<II", head, opt + 112 + 8 * 13, va + dly, names_at - dly)
    struct.pack_into(
        "<8sIIII", head, opt + 240, b".idata", len(body), va, len(body), raw
    )
    return bytes(head) + bytes(body)


def test_provide_vc_runtime_copies_missing_runtime_from_pyside6(tmp_path):
    """ライブラリが読み込む Visual C++ のランタイムのうち、同じフォルダにも python フォルダにもないものだけを、
    PySide6 が同梱しているものから python フォルダにコピーする。PySide6 にもなければ止まる"""
    python = tmp_path / "python"
    site = python / "Lib" / "site-packages"
    files = {
        "onnxruntime/capi/state.pyd": pe_with_imports(
            ["KERNEL32.dll", "MSVCP140.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll"]
        ),
        "cv2/cv2.pyd": pe_with_imports(["MSVCP140.dll"]),
        "cv2/msvcp140.dll": b"opencv",  # 同じフォルダにある
        "PySide6/msvcp140.dll": b"pyside msvcp140",
        "PySide6/vcruntime140_1.dll": b"pyside vcruntime140_1",
    }
    for rel, data in files.items():
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_bytes(data)
    (python / "vcruntime140.dll").write_bytes(b"python")  # python フォルダにある
    copies = make_dist.provide_vc_runtime(python, site)
    assert copies == {
        python / "msvcp140.dll": site / "PySide6" / "msvcp140.dll",
        python / "vcruntime140_1.dll": site / "PySide6" / "vcruntime140_1.dll",
    }
    assert (python / "msvcp140.dll").read_bytes() == b"pyside msvcp140"
    # あるものはコピーしない
    assert (python / "vcruntime140.dll").read_bytes() == b"python"
    (site / "onnxruntime" / "capi" / "omp.pyd").write_bytes(
        pe_with_imports(["VCOMP140.dll"])
    )
    with pytest.raises(SystemExit, match="vcomp140.dll"):
        make_dist.provide_vc_runtime(python, site)


def test_dll_imports_reads_delay_load_table():
    """インポート表の DLL を返し、delayed なら遅延読み込みの表の DLL も足す"""
    data = pe_with_imports(["KERNEL32.dll", "Qt6Core.dll"], ["Qt6Network.dll"])
    assert make_dist.dll_imports(data) == ["KERNEL32.dll", "Qt6Core.dll"]
    assert make_dist.dll_imports(data, delayed=True) == [
        "KERNEL32.dll",
        "Qt6Core.dll",
        "Qt6Network.dll",
    ]


def make_qt(site: Path, extra: dict[str, bytes] | None = None) -> None:
    """仮の PySide6・shiboken6（残すもの・除くもの）"""
    files = {
        "PySide6/__init__.py": b"",
        "PySide6/support/__init__.py": b"",
        "PySide6/QtCore.pyd": pe_with_imports(["Qt6Core.dll", "pyside6.abi3.dll"]),
        "PySide6/QtCore.pyi": b"",
        "PySide6/QtNetwork.pyd": pe_with_imports(["Qt6Network.dll"]),
        "PySide6/Qt6Core.dll": pe_with_imports(["KERNEL32.dll", "MSVCP140.dll"]),
        "PySide6/Qt6Network.dll": pe_with_imports(["Qt6Core.dll"], ["DNSAPI.dll"]),
        "PySide6/pyside6.abi3.dll": pe_with_imports(["shiboken6.abi3.dll"]),
        "PySide6/msvcp140.dll": pe_with_imports(),
        "PySide6/vcomp140.dll": pe_with_imports(),  # 読み込む部品のないランタイムも残す
        "PySide6/plugins/platforms/qwindows.dll": pe_with_imports(["Qt6Core.dll"]),
        "PySide6/plugins/platforms/qminimal.dll": b"MZ",
        "PySide6/plugins/imageformats/qjpeg.dll": b"MZ",
        "PySide6/Qt6Qml.dll": b"MZ",
        "PySide6/QtQml.pyd": b"MZ",
        "PySide6/QtQml.pyi": b"",
        "PySide6/opengl32sw.dll": b"MZ",
        "PySide6/translations/qtbase_ja.qm": b"",
        "PySide6/resources/icudtl.dat": b"",
        "shiboken6/Shiboken.pyd": pe_with_imports(["shiboken6.abi3.dll"]),
        "shiboken6/shiboken6.abi3.dll": pe_with_imports(["MSVCP140.dll"]),
        "shiboken6/msvcp140.dll": pe_with_imports(),
        "shiboken6/shiboken6.abi3.lib": b"",
        "shiboken6/include/sbkpython.h": b"",
        "shiboken6/lib/cmake/Shiboken6/Shiboken6Config.cmake": b"",
    } | (extra or {})
    for rel, data in files.items():
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_bytes(data)


def test_prune_pyside_keeps_used_modules_and_their_dlls(tmp_path):
    """使うモジュールと、それらが読み込む DLL・2つのプラグイン・ランタイム・.py を残し、ほかを除いて、空になった
    フォルダも消す。除いたファイルの位置と大きさを返す"""
    make_qt(tmp_path)
    removed = make_dist.prune_pyside(tmp_path)
    assert [rel for rel, _ in removed] == [
        "PySide6/Qt6Qml.dll",
        "PySide6/QtQml.pyd",
        "PySide6/QtQml.pyi",
        "PySide6/opengl32sw.dll",
        "PySide6/plugins/imageformats/qjpeg.dll",
        "PySide6/plugins/platforms/qminimal.dll",
        "PySide6/resources/icudtl.dat",
        "PySide6/translations/qtbase_ja.qm",
        "shiboken6/include/sbkpython.h",
        "shiboken6/lib/cmake/Shiboken6/Shiboken6Config.cmake",
        "shiboken6/shiboken6.abi3.lib",
    ]
    assert dict(removed)["PySide6/Qt6Qml.dll"] == 2
    left = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    assert left == [
        "PySide6",
        "PySide6/Qt6Core.dll",
        "PySide6/Qt6Network.dll",
        "PySide6/QtCore.pyd",
        "PySide6/QtCore.pyi",
        "PySide6/QtNetwork.pyd",
        "PySide6/__init__.py",
        "PySide6/msvcp140.dll",
        "PySide6/plugins",
        "PySide6/plugins/platforms",
        "PySide6/plugins/platforms/qwindows.dll",
        "PySide6/pyside6.abi3.dll",
        "PySide6/support",
        "PySide6/support/__init__.py",
        "PySide6/vcomp140.dll",
        "shiboken6",
        "shiboken6/Shiboken.pyd",
        "shiboken6/msvcp140.dll",
        "shiboken6/shiboken6.abi3.dll",
    ]


def test_prune_pyside_stops_when_kept_dll_needs_removed_one(tmp_path):
    """残した DLL が、除いた DLL をインポート表か遅延読み込みの表で読み込むなら止める"""
    make_qt(
        tmp_path,
        {
            "PySide6/Qt6Widgets.dll": pe_with_imports(
                ["Qt6Core.dll"], ["Qt6OpenGL.dll"]
            ),
            "PySide6/Qt6OpenGL.dll": b"MZ",
        },
    )
    with pytest.raises(
        SystemExit, match="PySide6/Qt6Widgets.dll が Qt6OpenGL.dll を読み込みます"
    ):
        make_dist.prune_pyside(tmp_path)


def test_ffmpeg_of_opencv_is_left_out():
    """OpenCV の動画の部品（FFmpeg を含む）は配布用パッケージから除くので、署名のない部品の一覧にも、アプリが使わない部品の
    一覧にも書かない"""
    name = PurePosixPath("cv2/opencv_videoio_ffmpeg500_64.dll")
    assert any(name.full_match(p) for p in make_dist.SITE_UNUSED_FILES)
    assert not any(
        PurePosixPath(f).full_match(p)
        for f in nativecheck.UNSIGNED_FILES
        for p in make_dist.SITE_UNUSED_FILES
    )
    assert nativecheck.part_key(str(name)) not in nativecheck.NOT_USED_KEYS


def test_pure_python_packages_and_yaml_c_part_are_left_out():
    """charset-normalizer は Python だけの配布物を入れ、PyYAML の C の部品（_yaml）は除くので、どちらの .pyd も署名の
    ない部品の一覧に書かない（署名がなく、スマート アプリ コントロールに止められると導入が止まるため）"""
    assert make_dist.PURE_PACKAGES == ("charset-normalizer",)
    name = PurePosixPath("yaml/_yaml.cp314-win_amd64.pyd")
    assert any(name.full_match(p) for p in make_dist.SITE_UNUSED_FILES)
    assert not [
        f
        for f in nativecheck.UNSIGNED_FILES
        if f.startswith(("charset_normalizer/", "yaml/"))
    ]
    assert not [
        f
        for f in ("charset_normalizer/md.cp314-win_amd64.pyd", str(name))
        if nativecheck.part_key(f) in nativecheck.NOT_USED_KEYS
    ]


def test_pure_hashes_come_from_lock():
    """Python だけの配布物の SHA-256 は、uv.lock のその配布物（-py3-none-any.whl）のもの。なければ止める"""
    lock = (make_dist.ROOT / "uv.lock").read_text("utf-8")
    hashes = make_dist.pure_hashes(lock)
    assert hashes == {
        "charset-normalizer": "sha256:b6b751274acb69d77b3323d6b7dbaa3c7fdfc1eb829b7eb61d262f32e1af9685"
    }
    with pytest.raises(SystemExit, match="pyyaml の Python だけの配布物"):
        make_dist.pure_hashes(lock, ("pyyaml",))


def test_keep_pure_hashes_rewrites_only_the_package():
    """uv export の一覧で、指定したライブラリの --hash の行だけを、その SHA-256 の1行にする（ほかの項目と、via の
    注釈は変えない）。項目がなければ止める"""
    requirements = (
        "# This file was autogenerated by uv\n"
        "certifi==2026.10.5 \\\n"
        "    --hash=sha256:aaa \\\n"
        "    --hash=sha256:bbb\n"
        "    # via requests\n"
        "charset-normalizer==3.5.2 ; sys_platform == 'linux' or sys_platform == 'win32' \\\n"
        "    --hash=sha256:ccc \\\n"
        "    --hash=sha256:ddd \\\n"
        "    --hash=sha256:eee\n"
        "    # via requests\n"
        "colorama==0.4.6 ; sys_platform == 'win32' \\\n"
        "    --hash=sha256:fff\n"
    )
    got = make_dist.keep_pure_hashes(
        requirements, {"charset-normalizer": "sha256:pure"}
    )
    assert got == (
        "# This file was autogenerated by uv\n"
        "certifi==2026.10.5 \\\n"
        "    --hash=sha256:aaa \\\n"
        "    --hash=sha256:bbb\n"
        "    # via requests\n"
        "charset-normalizer==3.5.2 ; sys_platform == 'linux' or sys_platform == 'win32' \\\n"
        "    --hash=sha256:pure\n"
        "    # via requests\n"
        "colorama==0.4.6 ; sys_platform == 'win32' \\\n"
        "    --hash=sha256:fff\n"
    )
    with pytest.raises(SystemExit, match="pyyaml がありません"):
        make_dist.keep_pure_hashes(requirements, {"pyyaml": "sha256:x"})


def test_usage_files_are_placed_in_both(tmp_path):
    """インストールの形によらない使い方の説明（packaging/ の USAGE-ja.txt・USAGE-en.txt）は、外と本体の両方の一番上に入れる。
    配布の README は、先頭（最初の見出しより前）で使い方の説明のファイルを示す。見出しが同じ節は、中身を分けた2つ（起動と、
    Windows に止められたとき）だけにする（同じ説明を2か所に書かないため）"""
    assert make_dist.USAGE_DIR == ROOT / "packaging"
    assert make_dist.USAGE_FILES == ("USAGE-ja.txt", "USAGE-en.txt")
    app, outer = tmp_path / "app", tmp_path / "outer"
    app.mkdir()
    outer.mkdir()
    make_dist.place_usage_files(make_dist.USAGE_DIR, app, outer)
    for name in make_dist.USAGE_FILES:
        data = (make_dist.USAGE_DIR / name).read_bytes()
        assert (app / name).read_bytes() == data == (outer / name).read_bytes()
        assert data.startswith(b"\xef\xbb\xbf") and b"\r\n" not in data
    titles = {
        "USAGE-ja.txt": f"{texts.Common.APP_NAME.ja}（Sumikeshi Studio）使い方",
        "USAGE-en.txt": f"Sumikeshi Studio ({texts.Common.APP_NAME.ja}) user guide",
    }
    marks = {"README-ja.txt": "■ ", "README-en.txt": "== "}
    shared = {
        "README-ja.txt": {"起動", "Windows にアプリを止められたとき"},
        "README-en.txt": {"Starting the app", "When Windows blocks the app"},
    }
    for readme, usage in zip(
        make_dist.README_FILES, make_dist.USAGE_FILES, strict=True
    ):
        usage_text = (make_dist.USAGE_DIR / usage).read_text("utf-8-sig")
        readme_text = (ZIP_FILES / readme).read_text("utf-8-sig")
        assert usage_text.startswith(titles[usage]), usage
        mark = marks[readme]
        assert usage in readme_text.split("\n" + mark, 1)[0], readme

        def heads(text, mark=mark):
            return {
                line[len(mark) :] for line in text.splitlines() if line.startswith(mark)
            }

        assert heads(readme_text) & heads(usage_text) == shared[readme]


def test_readmes_point_to_public_source():
    """配布の README（日本語版・英語版）は、題名にアプリの名前を日本語と英語で書き、この配布用パッケージに対応するソースの
    場所として、公開のリポジトリと、version.txt の Source の行（公開のリポジトリの同じバージョンのタグ）を示す"""
    dist = ZIP_FILES
    titles = {
        "README-ja.txt": f"{texts.Common.APP_NAME.ja}（Sumikeshi Studio）配布用パッケージ",
        "README-en.txt": f"Sumikeshi Studio ({texts.Common.APP_NAME.ja}) distribution package",
    }
    for name in make_dist.README_FILES:
        text = (dist / name).read_text("utf-8-sig")
        assert text.startswith(titles[name]), name
        assert make_dist.PUBLIC_REPOSITORY in text, name
        assert "Source" in text and "version.txt" in text, name


def test_pdfium_build_of_wheels_matches_build_script():
    """wheels/ の pypdfium2 の配布物（Windows 用と Linux 用）に入っている PDFium の build の番号が、
    tools/build_pypdfium2.py の PDFIUM_VERSION と同じ（PDFium のバージョンを上げるときに、片方だけ直すのを防ぐ）"""
    spec = importlib.util.spec_from_file_location(
        "build_pypdfium2", make_dist.ROOT / "tools" / "build_pypdfium2.py"
    )
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    wheels = sorted((make_dist.ROOT / "wheels").glob("pypdfium2-*.whl"))
    assert len(wheels) == 2
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as z:
            raw = json.loads(z.read("pypdfium2_raw/version.json"))
        assert (raw["build"], raw["origin"]) == (
            build.PDFIUM_VERSION,
            "pdfium-binaries",
        ), wheel.name
