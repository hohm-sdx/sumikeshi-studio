# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""ruff の検査と整形のテスト（数秒で終わるので、どの変更のときも流す）"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sumikeshi_studio"

# ruff の検査と整形を流すフォルダ（開発の決まりの「コードの整形と検査」と同じ）
RUFF_FOLDERS = ("src", "tests", "tools")


@pytest.mark.parametrize(
    "command", [("check",), ("format", "--check")], ids=["check", "format"]
)
def test_ruff_check_and_format_pass(command):
    """src・tests・tools は、ruff の検査（pyproject.toml の設定）に当たる所がなく、ruff の整形のとおりに書いてある"""
    out = subprocess.run(
        [sys.executable, "-m", "ruff", *command, *RUFF_FOLDERS],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        check=False,
    )  # fmt: skip
    assert out.returncode == 0, out.stdout + out.stderr


# 関数の複雑さの検査（ruff の規則。しきい値は ruff の既定のまま）
COMPLEXITY_RULES = ("C901", "PLR0912", "PLR0915")


def test_functions_in_src_are_not_too_complex():
    """src の関数は、ruff の複雑さの検査（分岐の多さ・枝の数・文の数）に当たらない。責務が1つで、手順や場合分けが
    多いだけの関数は、その関数の def の行で、理由を書いて検査から外す（# noqa。理由は
    test_complexity_exceptions_have_reasons が確かめる）。pyproject.toml の ruff の設定にも、この検査を入れてある（手で
    ruff check を流したときも当たる所が出るように）。テストと開発のスクリプトは、検査の対象にしない"""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    lint = config.get("tool", {}).get("ruff", {}).get("lint", {})
    assert set(COMPLEXITY_RULES) <= set(lint.get("extend-select", []))
    ignored = lint.get("per-file-ignores", {})
    assert all(
        set(COMPLEXITY_RULES) <= set(ignored.get(d, []))
        for d in ("tests/**", "tools/**")
    )
    out = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", ",".join(COMPLEXITY_RULES),
         "--output-format", "concise", str(SRC)],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )  # fmt: skip
    assert out.returncode == 0, out.stdout + out.stderr


# 検査を外す指示（noqa）の、規則の並びと、その後ろの文
NOQA = re.compile(r"#\s*noqa:\s*([A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)(.*)$")


def complexity_exceptions_without_reason(paths) -> list[str]:
    """複雑さの検査を外す noqa のうち、規則の並びの後ろに理由がないもの（「ファイル:行」の一覧）"""
    found = []
    for path in paths:
        for i, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            m = NOQA.search(line)
            if m is None:
                continue
            rules = {r.strip() for r in m.group(1).split(",")}
            if rules & set(COMPLEXITY_RULES) and not m.group(2).strip():
                found.append(f"{path.name}:{i}")
    return found


def test_complexity_exceptions_have_reasons():
    """src で複雑さの検査を外す所（# noqa）には、責務が1つで長い・複雑な理由を、規則の後ろに書いてある（関数の責務の
    点検で、分けずに残すと決めた理由を、その場で読めるようにするため）"""
    assert complexity_exceptions_without_reason(sorted(SRC.glob("*.py"))) == []


def test_complexity_exception_check_finds_missing_reason(tmp_path):
    """理由のない noqa を見つけ、理由のあるもの・複雑さでない規則だけのものは数えない"""
    path = tmp_path / "a.py"
    path.write_text(
        "def f():  # noqa: C901\n"
        "def g():  # noqa: C901, PLR0912  場合が7つある\n"
        "x = 1  # noqa: BLE001\n"
        "def h():  # noqa: PLR0915, BLE001\n",
        "utf-8",
    )
    assert complexity_exceptions_without_reason([path]) == ["a.py:1", "a.py:4"]
