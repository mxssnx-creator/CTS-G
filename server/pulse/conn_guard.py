"""Pin each exchange connection to one BingX environment.

Live (x01) and virtual demo (x02, VST) can share one API key and secret. The environment is therefore chosen
only by the base URL. This module decides that URL from the connection name, refuses any stored or
environment setting that contradicts it, and derives the mode label from the URL.

A connection with no stored base URL gets its pinned URL, never the mainnet default.
"""
from __future__ import annotations

from typing import Tuple
from urllib.parse import urlparse

LIVE_MAINNET = "LIVE_MAINNET"
VST_DEMO = "VST_DEMO"
HOSTS = {"open-api.bingx.com": LIVE_MAINNET, "open-api-vst.bingx.com": VST_DEMO, "api.bybit.com": LIVE_MAINNET, "api-demo.bybit.com": VST_DEMO,
         "api.pionex.com": LIVE_MAINNET, "api.orangex.com": LIVE_MAINNET}
PINNED = {
    "bingx-x01": (LIVE_MAINNET, "https://open-api.bingx.com"),
    "bingx-x02": (VST_DEMO, "https://open-api-vst.bingx.com"),
    "bybit-x01": (LIVE_MAINNET, "https://api.bybit.com"),          # Bybit V5 mainnet
    "bybit-x02": (VST_DEMO, "https://api-demo.bybit.com"),         # Bybit demo trading (virtual funds)
    "pionex-x01": (LIVE_MAINNET, "https://api.pionex.com"),        # neither Pionex nor OrangeX has a demo host: both connections trade real money
    "orangex-x01": (LIVE_MAINNET, "https://api.orangex.com"),
}
TRUE_WORDS = ("1", "true", "yes")
FALSE_WORDS = ("0", "false", "no")
BINGX_PRICE_STREAMS = {
    "https://open-api.bingx.com": "wss://open-api-swap.bingx.com/swap-market",
    "https://open-api-vst.bingx.com": "wss://vst-open-api-ws.bingx.com/swap-market",
}


class ConnGuardError(RuntimeError):
    """Raised when a connection's stored or environment settings contradict its pinned environment."""


def _norm(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def resolve_bingx_price_stream(base: str, requested: str | None = None) -> str:
    """Keep market prices on the same environment as authenticated REST calls."""
    expected = BINGX_PRICE_STREAMS.get(_norm(base))
    if expected is None:
        raise ConnGuardError("BingX client requires a pinned REST endpoint")
    if requested and _norm(requested) != _norm(expected):
        raise ConnGuardError("BingX price stream contradicts its REST environment")
    return expected


def mode_of(base: str) -> str:
    """The environment label for a base URL. Raises for an unknown host (never a silent default)."""
    host = urlparse(_norm(base)).hostname or ""
    if host not in HOSTS:
        raise ConnGuardError(f"unrecognised exchange host {host!r}")
    return HOSTS[host]


def resolve_base(conn: str, redis_base: str = "", is_testnet: str = "", env_base: str = "") -> Tuple[str, str]:
    """Return (base_url, mode) for a connection, or raise ConnGuardError on any contradiction."""
    key = (conn or "").replace("connection:", "").strip()
    if key not in PINNED:
        raise ConnGuardError(f"unknown connection {key!r}: it has no pinned environment")
    mode, base = PINNED[key]
    for label, value in (("stored base_url", redis_base), ("PULSE_BASE", env_base)):
        if value and _norm(value) != _norm(base):
            raise ConnGuardError(f"{key} is pinned to {mode} ({base}) but {label} is {value!r}")
    flag = (is_testnet or "").strip().lower()
    if mode == VST_DEMO and flag in FALSE_WORDS:
        raise ConnGuardError(f"{key} is the VST demo connection but is_testnet is {flag!r}")
    if mode == LIVE_MAINNET and flag in TRUE_WORDS:
        raise ConnGuardError(f"{key} is the live mainnet connection but is_testnet is {flag!r}")
    if mode_of(base) != mode:  # the table itself must agree with the host table
        raise ConnGuardError(f"pinned table inconsistent for {key}")
    return base, mode


def account_problem(mode: str, dual: object, balance: object, demo_asset: str = "VST") -> Tuple[str, bool]:
    """(what is wrong with the account behind the key, whether both answers were readable). The demo keeps VST, mainnet never does; both must be in hedge mode (owner, 2026-12-25):
    in one-way mode a long and a short of ours, and another system's position, would net into one.
    `demo_asset` is what the venue's demo account keeps; where that is USDT too (Bybit), the wallet says nothing about the environment and only the pinned host does."""
    data = dual.get("data") if isinstance(dual, dict) and dual.get("code") in (0, "0", None) else None
    hedge = str((data or {}).get("dualSidePosition", "")).lower() if isinstance(data, dict) else ""
    data = balance.get("data") if isinstance(balance, dict) and balance.get("code") in (0, "0", None) else None
    data = data.get("balance", data) if isinstance(data, dict) else data
    rows = [r for r in (data if isinstance(data, list) else [data]) if isinstance(r, dict)]
    assets = {str(r.get("asset") or "").upper() for r in rows} - {""}
    if assets and mode == VST_DEMO and demo_asset not in assets or mode != VST_DEMO and "VST" in assets:
        return f"the account keeps {'/'.join(sorted(assets))}, but this connection is {mode}", True
    if hedge == "false":
        return "the account is in one-way mode; only hedge mode is traded", True
    return "", bool(assets) and hedge == "true"


def self_test():
    """Named checks for the regression suite: (name, passed, detail)."""
    out = []

    def expect_raise(name, fn):
        try:
            fn()
            out.append((name, False, "no error raised"))
        except ConnGuardError as exc:
            out.append((name, True, str(exc)[:90]))

    base, mode = resolve_base("bingx-x02")
    out.append(("guard.x02-no-config-is-vst", mode == VST_DEMO and "open-api-vst" in base, f"{mode} {base}"))
    base, mode = resolve_base("bingx-x02", "https://open-api-vst.bingx.com/", "1")
    out.append(("guard.x02-vst-config-accepted", mode == VST_DEMO, f"{mode} {base}"))
    base, mode = resolve_base("bingx-x01")
    out.append(("guard.x01-no-config-is-mainnet", mode == LIVE_MAINNET and base == "https://open-api.bingx.com", f"{mode} {base}"))
    expect_raise("guard.x02-mainnet-url-refused", lambda: resolve_base("bingx-x02", "https://open-api.bingx.com", "0"))
    expect_raise("guard.x02-testnet-false-refused", lambda: resolve_base("bingx-x02", "", "false"))
    expect_raise("guard.x01-vst-url-refused", lambda: resolve_base("bingx-x01", "https://open-api-vst.bingx.com", ""))
    expect_raise("guard.x01-testnet-true-refused", lambda: resolve_base("bingx-x01", "", "true"))
    expect_raise("guard.env-base-mismatch-refused", lambda: resolve_base("bingx-x02", "", "", "https://open-api.bingx.com"))
    expect_raise("guard.unknown-conn-refused", lambda: resolve_base("bingx-x09"))
    expect_raise("guard.unknown-host-refused", lambda: mode_of("https://example.com"))
    out.append(("guard.mode-of-vst", mode_of("https://open-api-vst.bingx.com") == VST_DEMO, ""))
    hedge, one_way = ({"code": 0, "data": {"dualSidePosition": x}} for x in ("true", "false"))
    vst, usdt = {"code": 0, "data": {"balance": {"asset": "VST"}}}, {"code": 0, "data": [{"asset": "USDT"}, {"asset": "USDC"}]}
    for name, args, want in (("demo-in-hedge-mode-accepted", (VST_DEMO, hedge, vst), ("", True)), ("mainnet-in-hedge-mode-accepted", (LIVE_MAINNET, hedge, usdt), ("", True)),
                             ("demo-key-on-mainnet-money-refused", (VST_DEMO, hedge, usdt), None), ("mainnet-connection-on-vst-refused", (LIVE_MAINNET, hedge, vst), None),
                             ("one-way-demo-refused", (VST_DEMO, one_way, vst), None), ("one-way-mainnet-refused", (LIVE_MAINNET, one_way, usdt), None),
                             ("no-answer-is-unknown", (VST_DEMO, {"code": -1, "error": True}, vst), ("", False))):
        got = account_problem(*args)
        out.append((f"guard.{name}", got == want if want else bool(got[0]) and got[1], str(got)))
    base, mode = resolve_base("bybit-x01")
    out.append(("guard.bybit-x01-is-mainnet", mode == LIVE_MAINNET and base == "https://api.bybit.com", f"{mode} {base}"))
    base, mode = resolve_base("bybit-x02")
    out.append(("guard.bybit-x02-is-demo", mode == VST_DEMO and base == "https://api-demo.bybit.com", f"{mode} {base}"))
    expect_raise("guard.bybit-x01-demo-url-refused", lambda: resolve_base("bybit-x01", "https://api-demo.bybit.com", ""))
    expect_raise("guard.bybit-x02-mainnet-url-refused", lambda: resolve_base("bybit-x02", "https://api.bybit.com", "0"))
    expect_raise("guard.bybit-url-on-a-bingx-connection-refused", lambda: resolve_base("bingx-x01", "https://api.bybit.com", ""))
    for conn, url in (("pionex-x01", "https://api.pionex.com"), ("orangex-x01", "https://api.orangex.com")):
        base, mode = resolve_base(conn)
        out.append((f"guard.{conn}-is-mainnet", mode == LIVE_MAINNET and base == url, f"{mode} {base}"))
        expect_raise(f"guard.{conn}-as-a-demo-refused", lambda c=conn: resolve_base(c, "", "1"))
        expect_raise(f"guard.{conn}-another-venue-refused", lambda c=conn: resolve_base(c, "https://open-api.bingx.com", ""))
    got = account_problem(VST_DEMO, hedge, usdt, "USDT")
    out.append(("guard.a-demo-that-keeps-usdt-accepted", got == ("", True), str(got)))
    out.append(("guard.mode-of-mainnet", mode_of("https://open-api.bingx.com/") == LIVE_MAINNET, ""))
    return out


if __name__ == "__main__":
    for name, ok, detail in self_test():
        print(("ok " if ok else "FAIL ") + name, detail)
