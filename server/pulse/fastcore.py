"""Loads the native kernels (native/ctsfast.c): the replay's hottest loops in C with the same bits as the Python they stand in for.

`lib` is the loaded module or None; every caller keeps its Python path and takes it when `lib` is None or a kernel answers None (inputs it does not cover).
The module is compiled once per source, interpreter and machine type with the system's C compiler into a private cache folder and is used only after its
arithmetic passed a self-test in this process. CTSG_NATIVE=0 switches it off; no compiler, a failed build or a failed self-test leave it off."""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import math
import os
import platform
import random
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from contextlib import contextmanager
from typing import Any, Iterator, Optional

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "native", "ctsfast.c")
FLAGS = ("-O2", "-fPIC", "-shared", "-ffp-contract=off", "-fno-fast-math")
lib: Any = None
why = "off"


def _folder() -> str:
    return os.environ.get("CTSG_NATIVE_DIR") or os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "cts-g-native")


def _build() -> str:
    """Path of the compiled module, built when it is not there yet."""
    with open(SOURCE, "rb") as f:
        tag = hashlib.sha256(f.read() + repr((FLAGS, sys.version, platform.machine())).encode()).hexdigest()[:20]
    folder = _folder()
    path = os.path.join(folder, f"ctsfast-{tag}.so")
    if os.path.isfile(path):
        return path
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        raise RuntimeError("no C compiler")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, part = tempfile.mkstemp(suffix=".so", dir=folder)
    os.close(fd)
    try:
        subprocess.run([cc, *FLAGS, "-I", sysconfig.get_paths()["include"], SOURCE, "-o", part, "-lm"], check=True, capture_output=True, timeout=120)
        os.replace(part, path)                       # atomic: processes that build at the same time end on the same file
    finally:
        if os.path.exists(part):
            os.unlink(part)
    return path


def _self_test(m: Any) -> None:
    """Builtin sum() and float ** 2 differ between interpreters and C libraries: the kernels are used only where they agree."""
    rng = random.Random(7)
    for n in (0, 1, 2, 5, 21, 96):
        for scale in (1.0, 1e-6, 1e9):
            v = [rng.gauss(0, 1) * scale * 10 ** rng.randint(-6, 6) for _ in range(n)]
            if n and m.fsum(v) != sum(v):
                raise RuntimeError("summation differs")
            if m.exact_sum(v) != math.fsum(v) or any(m.round_to(x, d) != round(x, d) for x in v for d in (4, 12)):
                raise RuntimeError("exact arithmetic differs")
            if n:
                k, e, want = 2.0 / 10.0, v[0], []
                for x in v:
                    e = x * k + e * (1 - k)
                    want.append(e)
                if m.ema(v, 9) != want:
                    raise RuntimeError("arithmetic differs")
    c = [100 + rng.random() for _ in range(300)]
    k, ks = c[0], []
    for i, x in enumerate(c):
        if i >= 8:
            path = sum(abs(c[j] - c[j - 1]) for j in range(i - 7, i + 1))
            k = k + ((abs(x - c[i - 8]) / path * (2.0 / 3.0 - 2.0 / 31.0) + 2.0 / 31.0) ** 2) * (x - k)
        else:
            k = x
        ks.append(k)
        if i > 8 and m.kama(c[: i + 1], 8) != (ks[-1], ks[-3]):
            raise RuntimeError("power differs")


def _load() -> None:
    global lib, why
    if os.environ.get("CTSG_NATIVE", "1").strip().lower() in ("0", "off", "false", "no"):
        why = "switched off (CTSG_NATIVE)"
        return
    try:
        path = _build()
        if os.stat(path).st_uid != os.getuid():
            raise RuntimeError("the cached build belongs to another user")
        loader = importlib.machinery.ExtensionFileLoader("ctsfast", path)
        spec = importlib.util.spec_from_file_location("ctsfast", path, loader=loader)
        m = importlib.util.module_from_spec(spec)
        loader.exec_module(m)
        _self_test(m)
        lib, why = m, "native"
    except Exception as exc:                         # any trouble: the Python paths run, slower and with the same results
        lib, why = None, f"python ({type(exc).__name__}: {str(exc)[:120]})"


@contextmanager
def python_only() -> Iterator[None]:
    """The Python paths alone, for comparisons."""
    global lib
    was, lib = lib, None
    try:
        yield
    finally:
        lib = was


_load()
