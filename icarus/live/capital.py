"""icarus.live.capital — Compte virtuel : le bot raisonne sur une part du compte.

Sur un compte partagé, plafonner le solde ne suffit pas : le funding et les clôtures
des positions étrangères au bot passeraient pour ses propres gains et pertes.

L'équité virtuelle est donc ::

    capital + réalisé des paires du bot, frais déduits + leur funding + leur latent

Réalisé et frais viennent des **exécutions** (``userTrades``), avec un contrôle : la
somme des quantités exécutées doit égaler la position ouverte.  Tant que ce n'est pas
le cas, il manque une exécution et l'équité serait fausse.

Le funding vient du registre (``income``), qui n'a pas ce contrôle et arrive avec
plusieurs minutes de retard (mesuré le 2026-12-30).  C'est sans danger pour ces petits
montants ; cela ne l'aurait pas été pour une clôture.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from icarus.live.store import Store

PAGE = 1000
HOUR_MS = 3_600_000
FUNDING_OVERLAP_MS = 12 * HOUR_MS
"""Fenêtre du registre relue à chaque fois, pour rattraper les lignes tardives."""

FIRST_TRADES_MS = 6 * 24 * HOUR_MS
"""Sans identifiant de départ, Binance ne rend que sept jours d'exécutions."""


class CapitalLedger:
    """Résultat des paires du bot depuis la mise en service, incrémental et persistant."""

    def __init__(self, store: Store, capital: float, symbols: Sequence[str]):
        self._store = store
        self.capital = capital
        self._symbols = list(symbols)
        self._s: dict | None = store.get("capital_ledger")

    @property
    def opened(self) -> bool:
        return self._s is not None

    def open(self, wallet: float, now_ms: int) -> None:
        """Point zéro.  Les paires du bot doivent être sans position."""
        if wallet < self.capital:
            raise ValueError(f"Solde de {wallet:.2f} USDT inférieur au capital alloué "
                             f"({self.capital:.2f} $)")
        self._save({"since": now_ms, "trades": {}, "funding": 0.0, "cursor": now_ms, "seen": {}})

    def _save(self, state: dict) -> None:
        # Écrit d'un bloc : un arrêt brutal ne peut pas compter une ligne deux fois.
        self._store.set("capital_ledger", state)
        self._s = state

    def mismatched(self, positions: Mapping[str, float]) -> list[str]:
        """Paires dont les exécutions connues n'expliquent pas la position ouverte."""
        trades = self._s["trades"]
        return [s for s in self._symbols
                if abs(positions.get(s, 0.0) - trades.get(s, {}).get("qty", 0.0)) > 1e-7]

    def add_trades(self, symbol: str, now_ms: int, fetch: Callable[[dict], list[dict]]) -> None:
        """Reprend les exécutions d'une paire après la dernière connue."""
        t = dict(self._s["trades"].get(symbol, {"qty": 0.0, "pnl": 0.0, "last_id": None}))
        while True:
            start = ({"fromId": t["last_id"] + 1} if t["last_id"] is not None else
                     {"startTime": max(self._s["since"], now_ms - FIRST_TRADES_MS)})
            rows = fetch({"symbol": symbol, "limit": PAGE, **start})
            for r in sorted(rows, key=lambda r: int(r["id"])):
                if t["last_id"] is not None and int(r["id"]) <= t["last_id"]:
                    continue
                t["last_id"] = int(r["id"])
                # Arrondi au pas le plus fin de Binance : pas de résidu binaire cumulé.
                t["qty"] = round(t["qty"] + float(r["qty"]) * (1 if r["side"] == "BUY" else -1), 8)
                t["pnl"] += float(r["realizedPnl"])
                if r["commissionAsset"] == "USDT":
                    t["pnl"] -= float(r["commission"])
            if len(rows) < PAGE:
                break
        if t["last_id"] is not None and t != self._s["trades"].get(symbol):
            self._save({**self._s, "trades": {**self._s["trades"], symbol: t}})

    def add_funding(self, fetch: Callable[[dict], list[dict]]) -> None:
        """Ajoute les lignes de funding des paires du bot, de la plus ancienne à la plus récente."""
        s = {**self._s, "seen": dict(self._s["seen"])}
        start = max(s["since"], s["cursor"] - FUNDING_OVERLAP_MS)
        while True:
            rows = fetch({"incomeType": "FUNDING_FEE", "startTime": start, "limit": PAGE})
            for r in rows:
                key = f"{r['tranId']}|{r['symbol']}"
                if r["symbol"] not in self._symbols or r["asset"] != "USDT" or key in s["seen"]:
                    continue
                s["seen"][key] = int(r["time"])
                s["funding"] += float(r["income"])
            if rows:
                s["cursor"] = max(s["cursor"], int(rows[-1]["time"]))
            if len(rows) < PAGE:
                break
            if int(rows[-1]["time"]) <= start:
                raise RuntimeError(f"Registre Binance : plus de {PAGE} lignes à la même milliseconde")
            start = int(rows[-1]["time"])
        s["seen"] = {k: t for k, t in s["seen"].items() if t >= s["cursor"] - FUNDING_OVERLAP_MS}
        if s != self._s:
            self._save(s)

    def equity(self, unrealized: float) -> float:
        return (self.capital + sum(t["pnl"] for t in self._s["trades"].values())
                + self._s["funding"] + unrealized)
