# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""テストの補助（conftest.py）が作る、テストの環境のテスト"""

import importlib
import multiprocessing
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_temporary_local_app_data_is_removed_after_tests(tmp_path):
    """テストで作業ログなどを書かせる一時的なフォルダ（LOCALAPPDATA）は、テストが終わると残らない"""
    temp = tmp_path / "temp"
    temp.mkdir()
    # このテストを pytest-xdist のワーカーで流すときの環境変数は、中で流す pytest に渡さない
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(TMPDIR=str(temp), TEMP=str(temp), TMP=str(temp))
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            __file__,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert sorted(p.name for p in temp.glob("sumikeshi-studio-test-*")) == []


def local_app_data_in_child() -> str:
    """子のプロセスで conftest.py を読み込み、LOCALAPPDATA を返す"""
    importlib.import_module("conftest")
    return os.environ["LOCALAPPDATA"]


def test_child_process_keeps_local_app_data_of_parent(tmp_path, monkeypatch):
    """テストのファイルの関数を multiprocessing の子のプロセスで動かすと、子のプロセスも conftest.py を読み込む。
    子のプロセスは、親から引き継いだ LOCALAPPDATA を使い、一時的なフォルダを作らない（子のプロセスはテストの終わりの
    処理を通らないので、作ると残る）"""
    temp = tmp_path / "temp"
    temp.mkdir()
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(name, str(temp))
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(1, mp_context=context) as pool:
        got = pool.submit(local_app_data_in_child).result(timeout=120)
    assert got == os.environ["LOCALAPPDATA"]
    assert sorted(p.name for p in temp.glob("sumikeshi-studio-test-*")) == []
