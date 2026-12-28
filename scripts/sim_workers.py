"""Memory-safe forked workers for the trade simulator.

A gate or verdict worker on the all-on grid grows to several gigabytes. Starting
one worker per CPU exhausted a 15.7 GB cgroup and the kernel killed a child.
The parent then waited on pipes in fork order, so the dead worker looked like a
hung run. These helpers cap the worker count from the cgroup limit and fail as
soon as any worker exits.
"""
from __future__ import annotations

import os
import selectors
import signal

# Measured on the 8-symbol, 31,420-Set all-on gate pass: one worker passed 6 GB
# by hour 28 and was still growing. Two such workers crossed the 15 GB cgroup.
WORKER_BYTES = 8 * 1024 ** 3
PARENT_RESERVE_BYTES = 3 * 1024 ** 3
# With the C kernels a stage walk leaves nothing behind in Python: on 6 symbols x 5,798 Sets a worker settled at 1.15 GB beside a 0.84 GB parent (its
# inherited pages counted in full), so the parent's own size is the measure.
NATIVE_WORKER_BYTES = 2 * 1024 ** 3


def worker_bytes() -> int:
    """What one forked worker may grow to: measured per engine (C kernels loaded or Python only)."""
    try:
        import fastcore
    except ImportError:
        return WORKER_BYTES
    return min(WORKER_BYTES, max(NATIVE_WORKER_BYTES, int(1.5 * resident_bytes()))) if fastcore.lib is not None else WORKER_BYTES


def _read_int(path: str) -> int | None:
    try:
        raw = open(path, encoding="ascii").read().strip()
    except OSError:
        return None
    if not raw or raw == "max":
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def memory_limit_bytes() -> int:
    """The tightest finite memory limit that applies to this process."""
    limits = []
    for path in (
        "/sys/fs/cgroup/memory.max",
        "/sys/fs/cgroup/memory/memory.limit_in_bytes",
    ):
        value = _read_int(path)
        if value is not None and value < 1 << 60:
            limits.append(value)
    try:
        with open("/proc/self/cgroup", encoding="ascii") as stream:
            for line in stream:
                parts = line.strip().split(":")
                if len(parts) == 3 and parts[0] == "0":
                    value = _read_int("/sys/fs/cgroup" + parts[2] + "/memory.max")
                    if value is not None and value < 1 << 60:
                        limits.append(value)
    except OSError:
        pass
    if limits:
        return min(limits)
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        return int(pages) * int(size)
    except (ValueError, OSError):
        return 8 * 1024 ** 3


def resident_bytes() -> int:
    try:
        with open("/proc/self/statm", encoding="ascii") as stream:
            return int(stream.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def safe_worker_count(requested: int, *, per_worker: int = 0) -> int:
    """Workers that fit in the memory limit beside this process, at least 1."""
    requested = max(1, int(requested))
    limit = memory_limit_bytes()
    used = max(resident_bytes(), PARENT_RESERVE_BYTES)
    room = max(0, limit - used - 512 * 1024 ** 2)
    fit = max(1, room // max(1, per_worker or worker_bytes()))
    cpus = os.cpu_count() or 1
    return max(1, min(requested, fit, cpus))


def worker_cache_mb(workers: int) -> int:
    """History-cache budget for one worker, in MiB."""
    workers = max(1, int(workers))
    limit = memory_limit_bytes()
    # The bound compares process RSS with this number. A worker's tapes already
    # occupy several GB, so the budget has to sit above that footprint.
    share = int((limit / workers) * 0.55 / (1024 ** 2))
    return max(2500, min(9000, share))


def wait_forks(pipes, label: str):
    """Wait for every forked worker. A dead worker stops the rest immediately.

    pipes: list of (pid, read_fd). Returns list of (pid, status, data) in the
    same order. Raises RuntimeError if any worker exits non-zero or writes nothing.
    """
    pending = {pid: fd for pid, fd in pipes}
    owner = {fd: pid for pid, fd in pipes}
    parts = {pid: [] for pid in pending}
    finished = {}
    reader = selectors.DefaultSelector()
    for fd in owner:
        reader.register(fd, selectors.EVENT_READ)
    try:
        # A pipe holds 64 KB: a worker with a larger result ends only once somebody reads it, so every pipe is drained while the workers run.
        while pending:
            for key, _ in reader.select():
                fd, pid = key.fd, owner[key.fd]
                chunk = os.read(fd, 1 << 20)
                if chunk:
                    parts[pid].append(chunk)
                    continue
                reader.unregister(fd)
                _, status = os.waitpid(pid, 0)
                pending.pop(pid)
                os.close(fd)
                data = b"".join(parts.pop(pid))
                finished[pid] = (status, data)
                if status or not data:
                    code = os.waitstatus_to_exitcode(status) if status else "empty"
                    raise RuntimeError(f"{label} worker {pid} failed (exit {code})")
    except BaseException:
        _stop(pending)
        raise
    finally:
        reader.close()
    return [(pid, finished[pid][0], finished[pid][1]) for pid, _fd in pipes]


def _stop(pending) -> None:
    for pid, fd in list(pending.items()):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
    pending.clear()
