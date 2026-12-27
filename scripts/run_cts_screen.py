"""Reproduce the 15-symbol cross-project screening and independent forward checks."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from run_postbase import ROOT, SYMBOLS, fetch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "tmp/postbase")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    hashes = json.loads((ROOT / "presets/cts-crosscheck-archives.json").read_text())
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                fetch,
                [
                    (args.data, s + "USDT", m, hashes[f"{s}USDT-1m-{m}.zip"])
                    for s in SYMBOLS
                    for m in ("2026-10", "2026-11")
                ],
            )
        )
    src = ROOT / "scripts"

    def run(script, *params):
        subprocess.run([sys.executable, "-B", src / script, "--data", args.data, *params], check=True)

    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        library = tmp / "cts_screen.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O3",
                "-ffp-contract=off",
                "-shared",
                "-fPIC",
                src / "cts_screen.cpp",
                "-o",
                library,
            ],
            check=True,
        )
        for family in ("candidates", "shared"):
            for month in ("2026-10", "2026-11"):
                tape = tmp / (family + month)
                run(f"cts_{family}.py", "--month", month, "--out", tape)
                if month == "2026-10":
                    run("cts_fast.py", "--library", library, "--events", tape, "--out", tmp / family)
        run("cts_report.py", tmp / "candidates", tmp / "shared", tmp / "candidates2026-11", tmp / "shared2026-11")

    run("cts_forward.py")


if __name__ == "__main__":
    main()
