"""Reproduce the CTS-G paper report with verified Binance monthly USD-M data."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from postbase_study import ROOT, SYMBOLS


def fetch(job):
    folder, symbol, month, digest = job
    path = folder / f"{symbol}-1m-{month}.zip"
    url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/1m/{path.name}"
    if path.exists():
        data = path.read_bytes()
    else:
        with urlopen(url, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{path.name} differs from the original study")
    if not path.exists():
        path.write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "tmp/postbase")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    hashes = json.loads((ROOT / "presets/postbase-archives.json").read_text())
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                fetch,
                [
                    (args.data, s + "USDT", m, hashes[f"{s}USDT-1m-{m}.zip"])
                    for s in SYMBOLS
                    for m in ("2026-05", "2026-06", "2026-07", "2026-08", "2026-09")
                ],
            )
        )
    with tempfile.TemporaryDirectory() as work:
        paths = []
        for i, flags in enumerate(([], ["--june"], ["--july"])):
            paths.append(Path(work) / f"{i}.json")
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    ROOT / "scripts/postbase_study.py",
                    "--data",
                    args.data,
                    "--out",
                    paths[-1],
                    *flags,
                ],
                check=True,
            )
        for month in ("2026-08", "2026-09"):
            paths.append(Path(work) / f"{month}.json")
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    ROOT / "scripts/coordination_study.py",
                    "--month",
                    month,
                    "--data",
                    args.data,
                    "--out",
                    paths[-1],
                ],
                check=True,
            )
        subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/render_postbase.py", "--data", args.data, *paths], check=True
        )


if __name__ == "__main__":
    main()
