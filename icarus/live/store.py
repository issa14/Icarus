"""icarus.live.store — État persistant du moteur (SQLite).

Tout ce qui doit survivre à un redémarrage passe par ici : drapeaux de pause et
d'arrêt, dernière bougie décidée, pic d'équité, exécutions, courbe d'équité, journal.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS equity (ts REAL PRIMARY KEY, equity REAL NOT NULL);
CREATE TABLE IF NOT EXISTS fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, symbol TEXT NOT NULL,
    side TEXT NOT NULL, qty REAL NOT NULL, price REAL NOT NULL, fee REAL NOT NULL,
    realized_pnl REAL NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, level TEXT NOT NULL,
    message TEXT NOT NULL);
"""


class Store:
    """Accès sérialisé : le moteur et l'API partagent la même connexion."""

    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_SCHEMA)

    def _write(self, sql: str, args: tuple) -> None:
        with self._lock, self._db:
            self._db.execute(sql, args)

    def _read(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    # ── État ──
    def get(self, key: str, default: Any = None) -> Any:
        rows = self._read("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def set(self, key: str, value: Any) -> None:
        self._write("INSERT INTO kv VALUES (?,?) ON CONFLICT(key) DO UPDATE "
                    "SET value=excluded.value", (key, json.dumps(value)))

    # ── Séries ──
    def add_equity(self, equity: float, ts: float | None = None) -> None:
        self._write("INSERT OR REPLACE INTO equity VALUES (?,?)", (ts or time.time(), equity))

    def equity_curve(self, since: float, max_points: int = 500) -> list[dict]:
        rows = self._read("SELECT ts, equity FROM equity WHERE ts>=? ORDER BY ts", (since,))
        if len(rows) <= max_points:
            return rows
        step = -(-len(rows) // max_points)
        kept = rows[::step]
        return kept if kept[-1] is rows[-1] else kept + [rows[-1]]

    def equity_points(self) -> list[tuple[float, float]]:
        """Toute la courbe, sans échantillonnage : un creux sauté fausserait le drawdown."""
        return [(r["ts"], r["equity"]) for r in self._read("SELECT ts, equity FROM equity ORDER BY ts")]

    def equity_at(self, ts: float) -> float | None:
        """Dernière équité connue à l'instant ``ts``, à défaut la première après."""
        rows = (self._read("SELECT equity FROM equity WHERE ts<=? ORDER BY ts DESC LIMIT 1", (ts,))
                or self._read("SELECT equity FROM equity ORDER BY ts LIMIT 1"))
        return rows[0]["equity"] if rows else None

    def add_fill(self, symbol: str, side: str, qty: float, price: float, fee: float,
                 realized_pnl: float, reason: str) -> None:
        self._write("INSERT INTO fills (ts,symbol,side,qty,price,fee,realized_pnl,reason) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (time.time(), symbol, side, qty, price, fee, realized_pnl, reason))

    def fills(self, limit: int = 100, before_id: int | None = None,
              symbol: str | None = None) -> list[dict]:
        """Les plus récentes d'abord ; ``before_id`` donne la page suivante."""
        return self._read("SELECT * FROM fills WHERE (? IS NULL OR id<?) AND (? IS NULL OR symbol=?) "
                          "ORDER BY id DESC LIMIT ?", (before_id, before_id, symbol, symbol, limit))

    def fills_by_symbol(self) -> list[dict]:
        return self._read("SELECT symbol, SUM(realized_pnl) AS realized_pnl, SUM(fee) AS fees, "
                          "SUM(qty*price) AS volume, COUNT(*) AS fills FROM fills GROUP BY symbol")

    def realized_total(self) -> float:
        return self._read("SELECT COALESCE(SUM(realized_pnl),0) AS s FROM fills")[0]["s"]

    def add_event(self, level: str, message: str) -> None:
        self._write("INSERT INTO events (ts,level,message) VALUES (?,?,?)",
                    (time.time(), level, message))

    def events(self, limit: int = 100, after_id: int = 0,
               before_id: int | None = None) -> list[dict]:
        return self._read("SELECT * FROM events WHERE id>? AND (? IS NULL OR id<?) "
                          "ORDER BY id DESC LIMIT ?", (after_id, before_id, before_id, limit))

    def close(self) -> None:
        with self._lock:
            self._db.close()
