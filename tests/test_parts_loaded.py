# Copyright (C) 2026 Hideki Ohmura
# SPDX-License-Identifier: AGPL-3.0-only
"""アプリのすべてのプロセスが読み込んだ部品を記録し、部品の台帳でアプリが使わないとした部品を読み込まないことを確かめる。
Linux の /proc/<プロセス>/maps で調べる。

動かすプロセス：コマンドライン（本物の解析のプロセスを2つ使う）と、その子のプロセスすべて、画面のプロセスの代わり（画面の
モジュールを読み込み、解析の準備と、ページの解析と出力をする）、別のプロセスの部品の確認（nativecheck の入口）。各プロセスは、
終わるときに、読み込んだファイルの一覧をファイルに書く（PYTHONPATH に置いた sitecustomize が、atexit で /proc/self/maps を
読む。PYTHONPATH を使うため、-I を付けずに起動する）。読み込んだ site-packages のファイルを、部品の名前（nativecheck.part_key）
で台帳の部品に対応させる。拡張モジュールの名前は Windows と同じになるが、psutil・PDFium・*.libs の DLL などは、Linux では
名前が違うので対応しない。

時間がかかるので、コミットごとのテストでは流さない（部品の台帳かライブラリのバージョンを変えたときは、テストの範囲が全件に
なるので流れる）。"""

import os
import subprocess
import sys
import sysconfig
import time
from pathlib import Path, PurePosixPath

import pytest
from PIL import Image
from scan import page_image
from userforms import install_bundled

from sumikeshi_studio import nativecheck
from sumikeshi_studio.backend import ENV_PROCESSES

pytestmark = pytest.mark.skipif(
    not Path("/proc/self/maps").exists(),
    reason="/proc/self/maps がない（Linux で確かめる）",
)

MAPS_ENV = "SUMIKESHI_TEST_MAPS"
# 各プロセスが終わるときに、読み込んだファイル（/proc/self/maps の、ファイルに対応する行）を、<プロセスの番号>.txt に書く。
# 1行目は sys.argv
HOOK = """
import atexit, os, sys


def _write_maps():
    names = set()
    with open("/proc/self/maps", encoding="utf-8", errors="replace") as f:
        for line in f:
            fields = line.split(maxsplit=5)
            if len(fields) == 6 and fields[5].startswith("/"):
                names.add(fields[5].rstrip("\\n"))
    path = os.path.join(os.environ["SUMIKESHI_TEST_MAPS"], f"{os.getpid()}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\\n".join([repr(sys.argv), *sorted(names)]))


atexit.register(_write_maps)
"""

# 画面のプロセスの代わり：画面のモジュールを読み込み、解析の準備（OCR と見本）を行い、ページを解析・出力する
SCREEN = """
import sys
from pathlib import Path
import sumikeshi_studio.launcher
from sumikeshi_studio import analysis, backend, export, formstore, imaging, pipeline
backend.process_count()
analysis.prepare()
forms = tuple(formstore.read_spec(p) for p in formstore.BUNDLED_DIR.glob("*.json"))
out = Path(sys.argv[1])
for i, src in enumerate(sys.argv[2:]):
    page = imaging.open_pages(Path(src))[0]
    export.export([(page, pipeline.analyze(page, formset=forms))], out / f"{i}.pdf")
"""


def run_watched(cmd: list[str], env: dict[str, str], timeout: float = 600) -> set[int]:
    """cmd を動かし、終わるまで子のプロセスを見張る。動かしたプロセスと、見えた子のプロセスの番号を返す"""
    import psutil

    proc = subprocess.Popen(
        cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    pids = {proc.pid}
    end = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            assert time.monotonic() < end, f"終わらなかった：{cmd}"
            try:
                pids |= {
                    c.pid for c in psutil.Process(proc.pid).children(recursive=True)
                }
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.05)
        out = proc.stdout.read()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
    assert proc.returncode == 0, out
    return pids


def wait_until_gone(pids: set[int], timeout: float = 30) -> None:
    """pids のプロセスが、すべて終わるまで待つ（multiprocessing の resource tracker は、コマンドラインが終わった後に
    終わるので、一覧を書き終えるのを待つ）"""
    import psutil

    def running(pid: int) -> bool:
        try:
            return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False

    end = time.monotonic() + timeout
    while left := [pid for pid in pids if running(pid)]:
        assert time.monotonic() < end, f"終わらなかったプロセス：{left}"
        time.sleep(0.1)


def read_maps(maps: Path) -> dict[int, tuple[str, list[str]]]:
    """各プロセスが書いた一覧：プロセスの番号 → (sys.argv, 読み込んだ site-packages のファイル（site-packages からの位置）)"""
    site = Path(sysconfig.get_paths()["platlib"]).resolve()
    found = {}
    for path in maps.glob("*.txt"):
        argv, *names = path.read_text("utf-8").splitlines()
        places = sorted(
            {
                p.relative_to(site).as_posix()
                for p in (Path(n.removesuffix(" (deleted)")).resolve() for n in names)
                if p.is_relative_to(site)
            }
        )
        found[int(path.stem)] = (argv, places)
    return found


def test_tool_processes_do_not_load_not_used_parts(scan, tmp_path):
    """アプリのすべてのプロセス（コマンドラインと解析のプロセス、画面のプロセスの代わり、別のプロセスの部品の確認）が、
    部品の台帳でアプリが使わないとした部品を読み込まない

    入力は、見本のある帳票の PDF・見本のないページ（OCR で向きを判定する）と、TIFF・BMP の画像（Pillow は、開く形式の
    読み方が読み込まれていないと、すべての読み方を読み込み、PIL._webp・PIL._avif を読み込む）。各プロセスが
    一覧を書いたこと（途中で殺されていないこと）も確かめる。
    """
    pytest.importorskip(
        "PySide6.QtWidgets", reason="画面の部品を読み込めない", exc_type=ImportError
    )
    hook = tmp_path / "hook"
    hook.mkdir()
    (hook / "sitecustomize.py").write_text(HOOK, "utf-8")
    maps = tmp_path / "maps"
    maps.mkdir()
    forms = tmp_path / "forms"
    install_bundled(forms)
    image = Image.fromarray(page_image("2027bun_01", filled=True))
    images = [tmp_path / "scan.tif", tmp_path / "scan.bmp"]
    for path, kind in zip(images, ("TIFF", "BMP"), strict=True):
        image.save(path, format=kind, dpi=(200, 200))
    pages = [
        str(p) for p in (scan("2027bun_01", filled=True), scan("2026bun_08"), *images)
    ]
    env = os.environ | {
        "PYTHONPATH": str(hook),
        MAPS_ENV: str(maps),
        "LOCALAPPDATA": str(tmp_path / "appdata"),
        "APPDATA": str(tmp_path / "roaming"),
        ENV_PROCESSES: "2",
        "QT_QPA_PLATFORM": "offscreen",
    }
    outs = [tmp_path / name for name in ("cli", "screen")]
    for out in outs:
        out.mkdir()
    cli = [sys.executable, "-m", "sumikeshi_studio.cli", *pages, "--out", str(outs[0]),
           "--forms", str(forms), "--language", "ja"]  # fmt: skip
    pids = run_watched(cli, env)
    pids |= run_watched([sys.executable, "-c", SCREEN, str(outs[1]), *pages], env)
    pids |= run_watched(
        [sys.executable, "-m", "sumikeshi_studio.nativecheck", "--limit", "1"], env
    )
    wait_until_gone(pids)
    found = read_maps(maps)
    # どのプロセスも、終わるときに一覧を書いた（途中で殺されていない）
    assert pids <= set(found)
    # コマンドラインと、その解析のプロセス2つ（spawn の子のプロセスは、親の sys.argv を受け継ぐ）
    cli_runs = [argv for argv, _ in found.values() if "cli.py" in argv]
    assert len(cli_runs) >= 3, cli_runs
    assert len(list(outs[0].iterdir())) == len(pages)
    assert len(list(outs[1].iterdir())) == len(pages)
    loaded = {}
    for argv, places in found.values():
        for rel in places:
            loaded.setdefault(rel, set()).add(argv)
    # 解析と出力の部品を読み込んだこと（調べ方が働いていること）
    tops = {PurePosixPath(rel).parts[0] for rel in loaded}
    assert {"onnxruntime", "cv2", "pypdfium2_raw", "PySide6"} <= tops
    assert {
        rel: sorted(argv)
        for rel, argv in loaded.items()
        if not nativecheck.used_name(rel)
    } == {}
