# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""アプリの部品を Windows が読み込めるかの確認（nativecheck.py）のテスト。Windows の関数は呼ばず、読み込む関数と、
待つ関数・時計を置き換えて確かめる。部品の台帳でアプリが使わないとした部品を、アプリの処理が読み込まないことは、
test_parts_loaded.py で確かめる"""

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import shown

from sumikeshi_studio import i18n, nativecheck, texts

BLOCKED_TEXT = "アプリケーション制御ポリシーによってこのファイルがブロックされました。"


def make_python(root: Path) -> Path:
    python = root / "python"
    site = python / "Lib" / "site-packages"
    for rel in (
        "python314.dll",
        "_ctypes.pyd",
        "python.exe",  # .exe は確かめない
        "Lib/site-packages/numpy/_core/_multiarray_umath.cp314-win_amd64.pyd",
        "Lib/site-packages/numpy/random/mtrand.cp314-win_amd64.pyd",
        "Lib/site-packages/numpy.libs/libscipy_openblas64_-ed4f.dll",
        "Lib/site-packages/google/_upb/_message.pyd",
        "Lib/site-packages/numpy/__init__.py",
    ):
        p = python / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
    assert site.is_dir()
    return python


def tool_parts(python: Path) -> list[Path]:
    """make_python のうち、アプリが使う部品（確認に渡す部品の並び）"""
    site = python / "Lib" / "site-packages"
    return sorted(
        [
            python / "_ctypes.pyd",
            python / "python314.dll",
            site / "numpy/_core/_multiarray_umath.cp314-win_amd64.pyd",
            site / "numpy.libs/libscipy_openblas64_-ed4f.dll",
        ]
    )


def test_parts_the_tool_does_not_use():
    """部品の台帳で used を no にした部品は、アプリが使わない部品とする。Linux の拡張モジュール（.so）も、同じ名前の
    Windows の部品と同じに分ける（部品の名前は、画面には出さず、異常終了の記録に site-packages からの位置で書く）"""
    assert not nativecheck.used_name("google/_upb/_message.pyd")
    assert not nativecheck.used_name("google/_upb/_message.abi3.so")
    assert not nativecheck.used_name(
        "numpy/random/_mt19937.cpython-314-x86_64-linux-gnu.so"
    )
    assert nativecheck.used_name("numpy/_core/_multiarray_umath.cp314-win_amd64.pyd")
    assert nativecheck.used_name(
        "numpy/_core/_multiarray_umath.cpython-314-x86_64-linux-gnu.so"
    )
    assert nativecheck.used_name("cv2/cv2.abi3.so")


@pytest.mark.parametrize(
    ("rel", "key"),
    [
        ("numpy/random/mtrand.cp314-win_amd64.pyd", "numpy/random/mtrand"),
        ("numpy/random/mtrand.cpython-314-x86_64-linux-gnu.so", "numpy/random/mtrand"),
        ("cv2/cv2.pyd", "cv2/cv2"),
        ("pypdfium2_raw/pdfium.dll", "pypdfium2_raw/pdfium"),
        # *.libs の DLL は、作るたびに変わる中身の印（名前の後ろの「-<16進>」）を除く
        (
            "numpy.libs/libscipy_openblas64_-ed4f167a5330424524f45258e7ca2c8d.dll",
            "numpy.libs/libscipy_openblas64_",
        ),
        ("pillow.libs/libjpeg-8a13c6e0.so.62.4.0", "pillow.libs/libjpeg"),
        ("numpy.libs/libgfortran-83c28eba-468e71e5.so.5.0.0", "numpy.libs/libgfortran"),
        (
            "numpy.libs/msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll",
            "numpy.libs/msvcp140",
        ),
        # *.libs でないフォルダの「-」は残す
        ("a/b-0123abcd.pyd", "a/b-0123abcd"),
    ],
)
def test_part_key(rel, key):
    """部品を見分ける名前は、フォルダと、ファイルの名前の最初の「.」の前"""
    assert nativecheck.part_key(rel) == key


def test_read_parts_rejects_wrong_ledger(tmp_path):
    """部品の台帳の1行目（列の名前）と used の値が決まりと違えば、読まずに止める"""
    ledger = tmp_path / "parts.tsv"
    head = "\t".join(nativecheck.PARTS_HEADER)
    row = (
        "python/python.exe\tPython 3.14.10\tPython Software Foundation\t{}\t" + "0" * 64
    )
    ledger.write_text(f"{head}\n{row.format('yes')}\n", "utf-8")
    assert nativecheck.read_parts(ledger)[0].used is True
    ledger.write_text(f"{head}\n{row.format('maybe')}\n", "utf-8")
    with pytest.raises(ValueError, match="used"):
        nativecheck.read_parts(ledger)
    ledger.write_text(f"path\tlibrary\n{row.format('yes')}\n", "utf-8")
    with pytest.raises(ValueError, match="header"):
        nativecheck.read_parts(ledger)


def test_unsigned_and_not_used_parts_come_from_ledger():
    """署名のない部品と、アプリが使わない部品は、部品の台帳から作る（配布用パッケージを作るときに、台帳を実際の部品と比べる）"""
    parts = nativecheck.read_parts()
    unsigned = {
        p.path.removeprefix(nativecheck.SITE_PREFIX)
        for p in parts
        if p.signer == nativecheck.NO_SIGNER
    }
    assert nativecheck.UNSIGNED_FILES == unsigned and len(unsigned) == 38
    assert all(
        p.path.startswith(nativecheck.SITE_PREFIX)
        for p in parts
        if p.signer == nativecheck.NO_SIGNER
    )
    assert len(nativecheck.NOT_USED_KEYS) == sum(not p.used for p in parts) == 24


class FakeWindows:
    """読み込む関数と、待つ関数・時計の見込み。部品ごとに、止める回数（BLOCKED_FOREVER なら止め続ける）を決める。
    止められた読み込みは BLOCKED_SECONDS 秒、通る読み込みは 0.01 秒かかるとして、時計を進める"""

    BLOCKED_SECONDS = 5.0

    def __init__(self, blocks: dict[str, float]):
        self.blocks = dict(blocks)
        self.now = 1000.0
        self.loads: list[tuple[float, str, float]] = []  # 始めた時刻・部品・終えた時刻
        self.waits: list[float] = []
        self.said: list[str] = []

    def load(self, path):
        start = self.now
        code = self._load(path)
        self.loads.append((start, path.name, self.now))
        return code

    def _load(self, path):
        if path.name == "_ctypes.pyd":
            self.now += 0.01
            return 126  # ほかの理由で読み込めない（ここでは扱わない）
        left = self.blocks.get(path.name, 0)
        if left > 0:
            self.blocks[path.name] = left - 1
            self.now += self.BLOCKED_SECONDS
            return nativecheck.POLICY_BLOCKED
        self.now += 0.01
        return 0

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += seconds

    def clock(self):
        return self.now

    def check(self, paths, limit):
        return nativecheck.check(
            paths,
            self.load,
            limit,
            wait=self.wait,
            clock=self.clock,
            say=lambda text: self.said.append(shown(text)),
        )


def test_check_retries_only_blocked_parts(tmp_path):
    """止められた部品だけを読み込み直す。1回目は待たずに、2回目からは前の読み込み直しが終わってから10秒待つ。通ったら
    やめる。読み込み直す前に、止められた部品の数と回の番号を出す"""
    python = make_python(tmp_path)
    fake = FakeWindows({"libscipy_openblas64_-ed4f.dll": 3, "python314.dll": 1})
    outcome = fake.check(tool_parts(python), nativecheck.FIRST_START_LIMIT)
    assert outcome.blocked == [] and outcome.retries == 3
    first = [name for _, name, _ in fake.loads[:4]]
    assert sorted(first) == sorted(p.name for p in tool_parts(python))
    assert [name for _, name, _ in fake.loads[4:]] == [
        "libscipy_openblas64_-ed4f.dll",
        "python314.dll",
        "libscipy_openblas64_-ed4f.dll",
        "libscipy_openblas64_-ed4f.dll",
    ]
    assert fake.waits == [nativecheck.RETRY_INTERVAL] * 2 == [10, 10]
    # 1回目の読み込み直しは、すべての部品を1回読み込んだ直後に始める
    assert fake.loads[4][0] == fake.loads[3][2]
    # 確かめていることを示す文は、1回目の読み込み直しの前に1回だけ渡す
    assert fake.said == ["Windows がアプリの部品を確かめています…"]
    # 秒数は、確認を始めてから（1回目の読み込みの前から）数える：1回目の読み込み（止められた2つの10秒と、ほかの2つ）と、
    # 読み込み直し（止められた読み込み2回の10秒・待つ20秒・通る読み込み2回）
    assert outcome.seconds == pytest.approx(
        (5 * 2 + 0.01 * 2) + (5 * 2 + 10 * 2 + 0.01 * 2)
    )


def test_check_without_blocked_parts_does_not_retry(tmp_path):
    """止められた部品がなければ、読み込み直さず、待たない"""
    python = make_python(tmp_path)
    fake = FakeWindows({})
    outcome = fake.check(tool_parts(python), nativecheck.FIRST_START_LIMIT)
    assert (outcome.blocked, outcome.retries, fake.waits, fake.said) == ([], 0, [], [])


@pytest.mark.parametrize("limit", [nativecheck.FIRST_START_LIMIT, 30])
def test_check_stops_retrying_at_limit(tmp_path, limit):
    """2回目からの読み込み直しは、待った後に始める時刻が、確認を始めてから（1回目の読み込みの前から）上限を過ぎるなら、
    待たずにやめる。上限は引数で渡す（起動のときは、今のインストールの部品の確認を通る前は5分、通った後は1分）"""
    python = make_python(tmp_path)
    fake = FakeWindows({"libscipy_openblas64_-ed4f.dll": float("inf")})
    outcome = fake.check(tool_parts(python), limit)
    assert [p.name for p in outcome.blocked] == ["libscipy_openblas64_-ed4f.dll"]
    start = fake.loads[0][0]
    starts = [t - start for t, _, _ in fake.loads[4:]]
    # 1回目の読み込み直しは、1回目の読み込みの直後に、待たずに始める
    assert starts[0] == pytest.approx(fake.loads[3][2] - start)
    assert all(t <= limit for t in starts)
    # 最後の読み込み直しが終わった時刻に10秒を足すと、上限を過ぎる
    assert starts[-1] + FakeWindows.BLOCKED_SECONDS + 10 > limit
    assert outcome.retries == len(starts) and fake.said == [
        "Windows がアプリの部品を確かめています…"
    ]
    assert fake.waits == [10] * (outcome.retries - 1)


def test_check_retries_once_even_when_first_loads_pass_limit(tmp_path):
    """1回目の読み込みが上限を過ぎても、止められた部品があれば、1回目の読み込み直しは待たずに行う。2回目からは行わない"""
    python = make_python(tmp_path)
    fake = FakeWindows({"libscipy_openblas64_-ed4f.dll": float("inf")})
    outcome = fake.check(tool_parts(python), 3)
    assert fake.loads[3][2] - fake.loads[0][0] > 3
    assert (outcome.retries, fake.waits, len(fake.loads)) == (1, [], 5)
    assert [p.name for p in outcome.blocked] == ["libscipy_openblas64_-ed4f.dll"]


def make_site(root: Path) -> Path:
    """配布用パッケージの署名のない部品（UNSIGNED_FILES）を、空のファイルで置いた site-packages"""
    site = root / "site-packages"
    for rel in nativecheck.UNSIGNED_FILES:
        p = site / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
    return site


def test_start_parts_are_unsigned_parts_the_tool_uses(tmp_path):
    """起動のときに確かめる部品は、部品の台帳の署名のない部品（配布用パッケージを作るときに署名を検証して台帳と比べる）の
    うち、アプリが使う14個"""
    site = make_site(tmp_path)
    found = nativecheck.start_parts(site)
    rels = [p.relative_to(site).as_posix() for p in found]
    assert len(found) == 14 and set(rels) <= nativecheck.UNSIGNED_FILES
    assert all(nativecheck.used_name(r) for r in rels)
    assert "cv2/cv2.pyd" in rels and "pypdfium2_raw/pdfium.dll" in rels


def check_at_start(fake, site):
    return nativecheck.check_at_start(
        lambda text: fake.said.append(shown(text)),
        fake.load,
        wait=fake.wait,
        clock=fake.clock,
        site=site,
    )


def test_check_at_start_retries_blocked_parts(tmp_path):
    """起動のときも、止められた部品だけを、1回目は待たずに、2回目からは10秒ごとに読み込み直す。通れば文を返さない"""
    site = make_site(tmp_path)
    fake = FakeWindows({"cv2.pyd": 2})
    assert check_at_start(fake, site) is None
    assert len(fake.loads) == 14 + 2
    assert fake.waits == [10]
    assert fake.said == [
        "Windows がアプリの部品を確かめています…",
    ]


def test_check_at_start_stops_when_asked(tmp_path):
    """stop が真になったら（コマンドラインの Ctrl+C）、残りの部品を読み込まず、待たず、読み込み直さずにやめ、止められた
    部品があっても文を返さない（止めたことは呼んだ側が示す）"""
    site = make_site(tmp_path)
    # 1回目の読み込みの途中（3つ目の部品を読み込んだ後）で止める
    fake = FakeWindows({"cv2.pyd": float("inf")})
    result = nativecheck.check_at_start(
        lambda text: fake.said.append(shown(text)),
        fake.load,
        wait=fake.wait,
        clock=fake.clock,
        site=site,
        stop=lambda: len(fake.loads) >= 3,
    )
    assert result is None
    assert (len(fake.loads), fake.waits, fake.said) == (3, [], [])
    # 1回目の読み込み直しの後、待つ前に止める
    fake = FakeWindows({"cv2.pyd": float("inf")})
    result = nativecheck.check_at_start(
        lambda text: fake.said.append(shown(text)),
        fake.load,
        wait=fake.wait,
        clock=fake.clock,
        site=site,
        stop=lambda: len(fake.loads) > 14,
    )
    assert result is None
    assert (len(fake.loads), fake.waits) == (15, [])
    assert fake.said == ["Windows がアプリの部品を確かめています…"]
    # 待っているあいだに止める（コマンドラインが渡す wait は、止められたら待つのをやめる）
    fake = FakeWindows({"cv2.pyd": float("inf")})
    asked = []

    def wait(seconds):
        fake.wait(seconds)
        asked.append(1)

    outcome = nativecheck.check(
        nativecheck.start_parts(site),
        fake.load,
        nativecheck.STARTUP_LIMIT,
        wait=wait,
        clock=fake.clock,
        stop=lambda: bool(asked),
    )
    assert (outcome.retries, len(fake.loads), fake.waits) == (1, 15, [10])


def test_check_at_start_records_other_errors(tmp_path):
    """起動のときに 4551 のほかのエラーの番号（ない部品の 126 など）で読み込めなかった部品は、止められたものとせずに
    通ったとみなし（文を返さず、読み込み直さない）、部品と番号を異常終了の記録に1行ずつ書く"""
    site = make_site(tmp_path)
    parts = nativecheck.start_parts(site)
    missing = {parts[0].name: 126, parts[1].name: 1114}
    loads, records = [], []

    def load(path):
        loads.append(path.name)
        return missing.get(path.name, 0)

    assert (
        nativecheck.check_at_start(
            lambda text: pytest.fail("読み込み直した"),
            load,
            wait=lambda s: pytest.fail("待った"),
            site=site,
            record=records.append,
        )
        is None
    )
    assert len(loads) == 14
    names = [p.relative_to(site).as_posix() for p in parts[:2]]
    assert records == [
        f"part check: {names[0]} could not be loaded (Windows error 126); not counted as blocked",
        f"part check: {names[1]} could not be loaded (Windows error 1114); not counted as blocked",
    ]
    outcome = nativecheck.check(parts, load, 60, wait=lambda s: None)
    assert outcome.blocked == [] and outcome.retries == 0
    assert outcome.failed == ((parts[0], 126), (parts[1], 1114))


def test_backend_records_other_errors_in_crash_log(monkeypatch):
    """画面とコマンドラインの起動のときの確認（backend.check_at_start）は、4551 のほかの番号で読み込めなかった部品の
    行を、異常終了の記録（crashlog.write）に書く"""
    from sumikeshi_studio import backend, crashlog

    got = {}

    def check(say, **kwargs):
        got.update(kwargs)

    monkeypatch.setattr(nativecheck, "check_at_start", check)
    assert backend.check_at_start(lambda text: None) is None
    assert got == {"record": crashlog.write}


def test_check_at_start_records_blocked_parts_before_each_retry(tmp_path):
    """読み込み直す回の前に、止められたままの部品を、前の回と変わったときだけ、異常終了の記録に1行で書く（別のプロセスが
    上限に余裕を足した秒で止められても、止められた部品の名前が記録に残るように。記録は1行ごとにファイルに書く）"""
    site = make_site(tmp_path)
    fake = FakeWindows({"cv2.pyd": 3, "lib.cp314-win_amd64.pyd": 1})
    records = []
    result = nativecheck.check_at_start(
        lambda text: fake.said.append(shown(text)),
        fake.load,
        wait=fake.wait,
        clock=fake.clock,
        site=site,
        record=records.append,
    )
    assert result is None
    # 1回目の読み込み（止められた2つで10秒）の後と、2回目の読み込み直しの前（1回目の読み込み直しで止められた cv2 の5秒と、
    # 待つ10秒の後）。2回目の読み込み直しの後も cv2 が止められたままなので、3回目の前には書かない
    assert records == [
        "part check: still blocked before retry 1 (10 s, limit 60 s): cv2/cv2.pyd, shapely/lib.cp314-win_amd64.pyd",
        "part check: still blocked before retry 2 (25 s, limit 60 s): cv2/cv2.pyd",
    ]


def test_check_at_start_stops_at_one_minute(tmp_path):
    """起動のときの上限は、確認を始めてから（すべての部品を初めて読み込む前から）1分（一度通った後の起動）。上限まで
    止められたら、少し待ってから起動し直すよう伝える文を返す（止められた部品の名前と、スクリーンショットの文は入れない）"""
    assert nativecheck.STARTUP_LIMIT == 60
    site = make_site(tmp_path)
    blocked = {"cv2.pyd": float("inf"), "lib.cp314-win_amd64.pyd": float("inf")}
    fake = FakeWindows(blocked)
    text = shown(check_at_start(fake, site))
    assert text == (
        "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）により、部品の読み込みが止められ"
        "ました。少し待ってから、墨消しスタジオを起動し直してください。"
    )
    start = fake.loads[0][0]
    # 読み込み直す回ごとに、止められた2つを読み込む。回の始めの時刻（確認を始めてから）
    starts = [t - start for t, _, _ in fake.loads[14::2]]
    # 1回目の読み込みは、止められた2つで10秒、ほかの12個で0.12秒かかる。止められた読み込み2回で10秒かかるので、
    # 読み込み直しは20秒ごとになる（約10・30・50秒。次は約70秒で、1分を過ぎる）
    assert starts == pytest.approx([10.12, 30.12, 50.12])
    assert fake.said == ["Windows がアプリの部品を確かめています…"]
    i18n.set_language(i18n.EN)
    fake = FakeWindows({"cv2.pyd": float("inf")})
    assert shown(check_at_start(fake, site)) == (
        "Windows Smart App Control (or your organization's application control) blocked the loading of components "
        "of Sumikeshi Studio. Wait a moment, and then start the app again."
    )
    i18n.set_language(i18n.JA)


def test_check_at_start_uses_given_limit_and_tells_when_passed(tmp_path):
    """起動のときの上限は、渡された limit 秒（最初の起動の FIRST_START_LIMIT は5分、通った後の STARTUP_LIMIT は1分）。
    止められた部品がなくなったら（読み込み直して通ったときも）passed を呼ぶ。上限まで止められたら passed を呼ばず、
    止められた部品（site-packages からの位置）と、読み込み直した回数・秒数・上限を、異常終了の記録に1行で書く"""
    assert (nativecheck.FIRST_START_LIMIT, nativecheck.STARTUP_LIMIT) == (300, 60)
    site = make_site(tmp_path)
    blocked_before_retry = (
        "part check: still blocked before retry 1 (5 s, limit 300 s): cv2/cv2.pyd"
    )
    for blocked, limit, passed_count, expected in (
        ({}, 300, 1, []),
        # 読み込み直して通ったときは、終わりの行を書かない（読み込み直す前の行だけ）
        ({"cv2.pyd": 2}, 300, 1, [blocked_before_retry]),
    ):
        fake = FakeWindows(blocked)
        passed, records = [], []
        assert (
            nativecheck.check_at_start(
                lambda text: None,
                fake.load,
                wait=fake.wait,
                clock=fake.clock,
                site=site,
                record=records.append,
                limit=limit,
                passed=lambda calls=passed: calls.append(1),
            )
            is None
        )
        assert (len(passed), records) == (passed_count, expected)
    fake = FakeWindows({"cv2.pyd": float("inf")})
    passed, records = [], []
    result = nativecheck.check_at_start(
        lambda text: fake.said.append(shown(text)),
        fake.load,
        wait=fake.wait,
        clock=fake.clock,
        site=site,
        record=records.append,
        limit=nativecheck.FIRST_START_LIMIT,
        passed=lambda: passed.append(1),
    )
    assert result is not None and passed == []
    # 止められた読み込み1回に5秒かかるので、読み込み直しは15秒ごと（約5・20・…・290秒。次は305秒で、5分を過ぎる）
    assert fake.said == ["Windows がアプリの部品を確かめています…"]
    assert shown(result) == shown(
        nativecheck.blocked_text(nativecheck.FIRST_START_LIMIT)
    )
    assert "数分たってから墨消しスタジオを起動し直すと" in shown(result)
    # 止められたままの部品が変わらないので、読み込み直す前の行は1回目の前だけ。終わりに、まとめの行を書く
    before, record = records
    assert before == blocked_before_retry
    cv2 = next(p for p in nativecheck.start_parts(site) if p.name == "cv2.pyd")
    assert record.startswith(
        "part check: blocked by application control after 20 retries ("
    ) and record.endswith(f" s, limit 300 s): {cv2.relative_to(site).as_posix()}")
    # 止めたとき（コマンドラインの Ctrl+C）は、passed を呼ばず、記録もしない
    fake = FakeWindows({})
    passed, records = [], []
    assert (
        nativecheck.check_at_start(
            lambda text: None,
            fake.load,
            site=site,
            record=records.append,
            stop=lambda: True,
            passed=lambda: passed.append(1),
        )
        is None
    )
    assert (passed, records) == ([], [])


def test_check_at_start_outside_windows(tmp_path):
    """Windows でないときは、起動のときに確かめない。ない部品（開発の環境）は、止められたものとしない"""
    assert nativecheck.check_at_start(lambda text: None) is None
    fake = FakeWindows({})
    missing = tmp_path / "空の site-packages"
    missing.mkdir()
    loads = []
    assert (
        nativecheck.check_at_start(
            lambda text: None, lambda p: loads.append(p) or 126, site=missing
        )
        is None
    )
    assert len(loads) == 14 and fake.said == []


def test_retry_interval():
    """読み込み直す間隔は10秒"""
    assert nativecheck.RETRY_INTERVAL == 10


@pytest.mark.parametrize("kind", [None, "per_user", "all_users", "packaged"])
def test_policy_message(monkeypatch, kind):
    """起動の準備の失敗が、アプリケーション制御に止められたものなら、導入の種類によらず、起動のときの部品の確認で止められた
    ときと同じ文を返す（最初の起動なら数分たってから、そうでなければ少し待ってから起動し直すよう伝える。部品の名前と、
    失敗の文は入れない）。install.bat は案内しない"""
    from sumikeshi_studio import datadir

    monkeypatch.setattr(datadir, "install_kind", lambda: kind)
    error = f"ImportError: DLL load failed while importing _multiarray_umath: {BLOCKED_TEXT}"
    assert nativecheck.policy_message(error) == texts.Common.PARTS_BLOCKED_AGAIN
    assert (
        nativecheck.policy_message(error, nativecheck.FIRST_START_LIMIT)
        == texts.Common.PARTS_BLOCKED_FIRST
    )
    assert shown(
        nativecheck.policy_message(f"OSError: [WinError 4551] {BLOCKED_TEXT}")
    ) == (
        "Windows のスマート アプリ コントロール（または会社のアプリケーション制御）により、部品の読み込みが止められ"
        "ました。少し待ってから、墨消しスタジオを起動し直してください。"
    )
    assert nativecheck.policy_message("ImportError: No module named 'numpy'") is None
    assert nativecheck.is_blocked(texts.Common.PARTS_BLOCKED_FIRST)
    assert not nativecheck.is_blocked(texts.Common.PRELOAD_FAILED)
    assert not nativecheck.is_blocked(None)


def test_texts_in_english(tmp_path):
    """英語の画面とコマンドラインでは、読み込み直す文と、止められたときの文を英語にする"""
    python = make_python(tmp_path)
    i18n.set_language(i18n.EN)
    try:
        fake = FakeWindows({"python314.dll": 2, "libscipy_openblas64_-ed4f.dll": 1})
        fake.check(tool_parts(python), nativecheck.FIRST_START_LIMIT)
        assert fake.said == ["Windows is checking the components of Sumikeshi Studio…"]
        assert shown(nativecheck.wait_text(nativecheck.FIRST_START_LIMIT)) == (
            "Please wait until it finishes (up to 5 minutes)."
        )
        assert shown(nativecheck.wait_text(nativecheck.STARTUP_LIMIT)) == (
            "Please wait until it finishes (up to 1 minute)."
        )
        assert shown(
            nativecheck.policy_message(f"OSError: [WinError 4551] {BLOCKED_TEXT}")
        ) == (
            "Windows Smart App Control (or your organization's application control) blocked the loading of "
            "components of Sumikeshi Studio. Wait a moment, and then start the app again."
        )
    finally:
        i18n.set_language(i18n.JA)


class FakeKernel32:
    """kernel32 の代わり。エラーのモードと部品の読み込みの呼び出しを、順に記録する"""

    def __init__(self, mode=0, handle=None):
        self.calls = []
        self.mode = mode
        self.handle = handle

        def get_error_mode():
            self.calls.append(("GetErrorMode",))
            return self.mode

        def set_error_mode(mode):
            self.calls.append(("SetErrorMode", mode))
            previous, self.mode = self.mode, mode
            return previous

        def load(path, file, flags):
            self.calls.append(("LoadLibraryExW", path, file, flags))
            return self.handle

        def free(handle):
            self.calls.append(("FreeLibrary", handle))
            return 1

        # ctypes の関数と同じく、restype・argtypes を付けられる関数にする
        self.GetErrorMode = get_error_mode
        self.SetErrorMode = set_error_mode
        self.LoadLibraryExW = load
        self.FreeLibrary = free


@pytest.mark.parametrize(("handle", "expected"), [(None, 4551), (0x7FF0, 0)])
def test_windows_load_turns_off_error_dialogs_before_loading(
    monkeypatch, tmp_path, handle, expected
):
    """windows_load は、部品を読み込む前に、プロセスのエラーのモードに SEM_FAILCRITICALERRORS を足す（ほかの値は残す）。
    エクスプローラーから起動したプロセスは、ダイアログを出すモードで始まり、止められた部品で「正しくないイメージ」の
    ダイアログが出て、OK を押すまで読み込みが返らないため。止められたら、放す処理を呼ばずに、エラーの番号を返す"""
    k = FakeKernel32(mode=0x8000, handle=handle)
    monkeypatch.setattr(nativecheck.sys, "platform", "win32")
    monkeypatch.setattr(nativecheck, "windows_kernel32", lambda: k)
    monkeypatch.setattr(
        nativecheck.ctypes, "get_last_error", lambda: 4551, raising=False
    )
    part = tmp_path / "_multiarray_umath.cp314-win_amd64.pyd"
    assert nativecheck.windows_load(part) == expected
    loaded = [
        ("GetErrorMode",),
        ("SetErrorMode", 0x8001),
        ("LoadLibraryExW", str(part), None, nativecheck.DONT_RESOLVE_DLL_REFERENCES),
    ]
    assert k.calls == loaded + ([("FreeLibrary", handle)] if handle else [])
    assert k.mode == 0x8000 | nativecheck.SEM_FAILCRITICALERRORS


def test_no_error_dialogs_keeps_mode_and_skips_other_systems(monkeypatch):
    """no_error_dialogs は、すでに SEM_FAILCRITICALERRORS があっても、ほかの値とともに残す。Windows のほかでは、
    kernel32 を呼ばない"""
    k = FakeKernel32(mode=0x8001)
    monkeypatch.setattr(nativecheck.sys, "platform", "win32")
    nativecheck.no_error_dialogs(k)
    assert k.calls == [("GetErrorMode",), ("SetErrorMode", 0x8001)]
    monkeypatch.setattr(nativecheck.sys, "platform", "linux")
    monkeypatch.setattr(nativecheck, "windows_kernel32", lambda: pytest.fail("呼んだ"))
    nativecheck.no_error_dialogs()


@pytest.mark.parametrize(
    ("module", "call"),
    [
        ("launcher", "nativecheck.no_error_dialogs"),
        ("cli", "nativecheck.no_error_dialogs"),
        ("nativecheck", "no_error_dialogs"),
    ],
)
def test_entries_turn_off_error_dialogs_first(module, call):
    """部品を読み込むプロセスの入口（画面・コマンドライン・画面から起動したときの別のプロセスの部品の確認）は、
    main の始め（スレッドを作り、部品を読み込む前）に、エラーのダイアログを出さないモードにする。解析のプロセスは、
    親のプロセス（画面かコマンドライン）のモードを受け継ぐ"""
    import ast

    source = (Path(nativecheck.__file__).parent / f"{module}.py").read_text("utf-8")
    main = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    body = main.body
    if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # 説明の文
    first = body[0]
    assert isinstance(first, ast.Expr) and isinstance(first.value, ast.Call)
    assert ast.unparse(first.value) == f"{call}()"


def test_child_command_uses_console_python_next_to_screen_python(tmp_path):
    """画面から起動したときの別のプロセスの部品の確認は、画面の Python（pythonw.exe）と同じフォルダの python.exe で、
    -I -m sumikeshi_studio.nativecheck に上限の秒を渡して動かす。-X utf8 で、出力（Python の経過など）を UTF-8 で書かせる
    （画面のプロセスは UTF-8 として読む。付けないと、Windows ではパイプに ANSI のコード ページで書く）"""
    screen = tmp_path / "python" / "pythonw.exe"
    assert nativecheck.child_command(300, str(screen)) == [
        str(tmp_path / "python" / "python.exe"),
        "-I",
        "-X",
        "utf8",
        "-m",
        "sumikeshi_studio.nativecheck",
        "--limit",
        "300",
    ]
    assert nativecheck.child_command(60.5, sys.executable)[0] == sys.executable
    assert nativecheck.child_command(60.5, sys.executable)[-1] == "60.5"


@pytest.mark.parametrize("argv", [[], ["--limit"], ["--limit", "x"]])
def test_child_main_rejects_bad_arguments(argv):
    """別のプロセスの部品の確認の入口は、上限の秒がなければ 2 で終わる（画面の側は、画面のプロセスで確かめ直す）"""
    assert nativecheck.main(argv) == 2


def run_child(tmp_path, args, code=None):
    """別のプロセスの部品の確認の入口を、データのフォルダを tmp_path にして動かす（code を渡すと、-c で code を動かす）"""
    import os

    env = {
        **os.environ,
        "LOCALAPPDATA": str(tmp_path),
        "APPDATA": str(tmp_path / "roaming"),
    }
    command = [sys.executable, "-I"] + (
        ["-c", code] if code else ["-m", "sumikeshi_studio.nativecheck"]
    )
    out = subprocess.run(
        command + args,
        check=False,
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
        cwd=tmp_path,
    )
    log = tmp_path / "SumikeshiStudio" / "crash.log"
    return out, (log.read_text("utf-8") if log.exists() else "")


CHILD_CODE = """
import sys
from sumikeshi_studio import nativecheck, texts

def check(say, *, record, limit, **_):
    say(texts.Common.PARTS_CHECKING)
    if sys.argv[1] == "blocked":
        record(f"part check: blocked by application control after 30 retries (300 s, limit {limit:.0f} s): cv2/cv2.pyd")
        return nativecheck.blocked_text(limit)
    return None

nativecheck.check_at_start = check
sys.exit(nativecheck.main(["--limit", "123"]))
"""


@pytest.mark.parametrize(("case", "code"), [("passed", 0), ("blocked", 20)])
def test_child_main_writes_retrying_line_and_exit_code(tmp_path, case, code):
    """別のプロセスの部品の確認は、読み込み直す前に決まった行（CHILD_RETRYING）だけを標準出力に書き、通ったら 0、上限まで
    止められたら 20 で終わる。止められた部品の名前と結果は、異常終了の記録（役目 part-check）に書く。確認には、--limit
    で受け取った上限の秒を渡す（置き換えた確認は、受け取った上限を記録に書く。123 は、どの既定の上限とも違う値）"""
    out, log = run_child(tmp_path, [case], CHILD_CODE)
    assert out.returncode == code, out.stderr
    assert out.stdout.splitlines() == [nativecheck.CHILD_RETRYING]
    assert "role: part-check" in log
    assert f"part check in a separate process: {case} (exit code {code})" in log
    assert ("cv2/cv2.pyd" in log) == (case == "blocked")
    assert ("limit 123 s" in log) == (case == "blocked")


def test_child_main_runs_as_module(tmp_path):
    """別のプロセスの部品の確認は、python -I -m sumikeshi_studio.nativecheck --limit <秒> で動く（Windows でなければ
    部品を読み込まずに通る）"""
    out, log = run_child(tmp_path, ["--limit", "60"])
    assert out.returncode == 0, out.stderr
    assert out.stdout == ""
    assert (
        "role: part-check" in log and "part check in a separate process: passed" in log
    )
