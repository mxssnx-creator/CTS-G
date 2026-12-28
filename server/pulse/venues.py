"""The connections besides BingX: what the trader, the HTTP sidecar and the desk call them, and the client that speaks to the venue. Hosts are pinned in conn_guard."""
from __future__ import annotations

import importlib
from typing import Any, NamedTuple


class Venue(NamedTuple):
    type: str          # the desk's connection type
    label: str
    tag: str           # client order ids start with it; no two connections share one
    module: str
    client: str

    def load(self) -> Any:
        return importlib.import_module(self.module)


VENUES = {
    "bybit-x01": Venue("bybit", "Bybit", "Gb01", "bybit_fast", "FastBybit"),
    "bybit-x02": Venue("bybit-demo", "Bybit demo", "Gb02", "bybit_fast", "FastBybit"),
    "pionex-x01": Venue("pionex", "Pionex", "Gp01", "pionex_fast", "FastPionex"),
    "orangex-x01": Venue("orangex", "OrangeX", "Go01", "orangex_fast", "FastOrangeX"),
}
