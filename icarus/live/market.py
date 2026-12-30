"""icarus.live.market — Données de marché publiques (REST, sans clé).

Les bougies viennent toujours du marché **réel**, même en papier ou en démo : les
volumes et les prix du bac à sable de Binance ne sont pas ceux sur lesquels la
stratégie a été validée.
"""

from __future__ import annotations

import gzip
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Sequence

import pandas as pd

from icarus.strategy.core import Panel, build_panel

BASE = "https://fapi.binance.com/fapi/v1"


@dataclass(frozen=True)
class Tick:
    """Prix de marque et prochain funding d'une paire."""

    mark: float
    funding_rate: float
    next_funding_ms: int


@dataclass(frozen=True)
class MarketRules:
    """Contraintes d'ordre propres à la paire."""

    step: float
    min_qty: float
    min_notional: float
    tick: float


class MarketData:
    """Client REST minimal.  Synchrone : le moteur l'appelle dans un thread."""

    def __init__(self, base: str = BASE, retries: int = 3):
        self._base = base
        self._retries = retries

    def _get(self, path: str, **params):
        url = f"{self._base}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        for attempt in range(self._retries):
            try:
                req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    body = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    return json.loads(body)
            except OSError:
                if attempt == self._retries - 1:
                    raise
                time.sleep(2 ** attempt)

    def ticks(self) -> dict[str, Tick]:
        return {
            r["symbol"]: Tick(float(r["markPrice"]), float(r["lastFundingRate"] or 0),
                              int(r["nextFundingTime"]))
            for r in self._get("premiumIndex")
        }

    def rules(self, symbols: Sequence[str]) -> dict[str, MarketRules]:
        out = {}
        wanted = set(symbols)
        for m in self._get("exchangeInfo")["symbols"]:
            if m["symbol"] not in wanted or m["status"] != "TRADING":
                continue
            f = {x["filterType"]: x for x in m["filters"]}
            lot = f.get("MARKET_LOT_SIZE", f["LOT_SIZE"])
            out[m["symbol"]] = MarketRules(
                step=max(float(lot["stepSize"]), float(f["LOT_SIZE"]["stepSize"])),
                min_qty=max(float(lot["minQty"]), float(f["LOT_SIZE"]["minQty"])),
                min_notional=float(f["MIN_NOTIONAL"]["notional"]),
                tick=float(f["PRICE_FILTER"]["tickSize"]),
            )
        return out

    def panel(self, symbols: Sequence[str], bar: str, days: int) -> Panel:
        """Historique récent, au format exact de la recherche, bougies closes seulement."""
        now_h = int(time.time() // 3600 * 3600 * 1000)
        start = now_h - days * 86_400_000
        candles, funding = {}, {}
        for s in symbols:
            rows, cursor = [], start
            while cursor < now_h:
                chunk = self._get("klines", symbol=s, interval="1h", startTime=cursor,
                                  endTime=now_h - 1, limit=1500)
                if not chunk:
                    break
                rows += [[float(x) for x in k[:6]] for k in chunk]
                cursor = int(chunk[-1][0]) + 3_600_000
            if not rows:
                raise RuntimeError(f"Aucune bougie reçue pour {s}")
            df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"])
            df.index = pd.to_datetime(df.pop("t"), unit="ms")
            candles[s] = df
            fr = self._get("fundingRate", symbol=s, startTime=start, limit=1000)
            funding[s] = pd.Series(
                [float(r["fundingRate"]) for r in fr],
                pd.to_datetime([r["fundingTime"] for r in fr], unit="ms").round("1h"),
                dtype=float)
        return build_panel(candles, funding, bar)
