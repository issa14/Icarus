"""icarus.live.stats — Bilan du compte, calculé depuis la base du moteur.

Lecture seule : rien ici n'influence une décision.
"""

from __future__ import annotations

import math
import time

from icarus.live.store import Store

DAY = 86_400
MAX_GAP = 900
"""La courbe reçoit un point toutes les ~5 min : au-delà de 15 min, le bot ne tournait pas."""

SHARPE_MIN_DAYS = 30
"""En dessous, un ratio de Sharpe ne mesure que le hasard : on ne l'affiche pas."""


def daily_pnl(points: list[tuple[float, float]]) -> list[dict]:
    """PnL par jour UTC, de clôture en clôture ; le premier jour part du premier point."""
    if not points:
        return []
    closes: dict[int, float] = {}
    for ts, eq in points:
        closes[int(ts // DAY)] = eq
    previous, out = points[0][1], []
    for day, eq in closes.items():
        out.append({"ts": day * DAY, "pnl": eq - previous,
                    "pct": (eq / previous - 1) * 100 if previous > 0 else 0.0})
        previous = eq
    return out


def max_drawdown_pct(points: list[tuple[float, float]]) -> float:
    peak, worst = 0.0, 0.0
    for _, eq in points:
        peak = max(peak, eq)
        if peak > 0:
            worst = min(worst, eq / peak - 1)
    return worst * 100


def sharpe(daily: list[dict]) -> float | None:
    """Annualisé sur 365 jours.  Premier et dernier jours exclus : ils sont incomplets."""
    r = [d["pct"] for d in daily[1:-1]]
    if len(r) < SHARPE_MIN_DAYS:
        return None
    mean = sum(r) / len(r)
    var = sum((x - mean) ** 2 for x in r) / (len(r) - 1)
    return mean / math.sqrt(var) * math.sqrt(365) if var > 0 else None


def availability(points: list[tuple[float, float]], now: float, hours: float = 48) -> dict:
    """Part du temps où le bot tournait, sur une fenêtre glissante."""
    since = now - hours * 3600
    ts = [t for t, _ in points if t >= since]
    # Bot déjà en service avant la fenêtre : une panne à son tout début doit compter.
    if any(t < since for t, _ in points[:1]):
        ts.insert(0, since)
    if not ts:
        return {"hours": 0.0, "pct": None, "gaps": []}
    marks = ts + [now]
    gaps = [{"ts": a, "minutes": (b - a) / 60} for a, b in zip(marks, marks[1:]) if b - a > MAX_GAP]
    total = now - marks[0]
    down = sum(g["minutes"] * 60 for g in gaps)
    return {"hours": total / 3600, "pct": 100 * (1 - down / total) if total > 0 else 100.0,
            "gaps": gaps[-20:]}


def summary(store: Store, equity: float, unrealized: dict[str, float],
            now: float | None = None) -> dict:
    """Bilan complet depuis la création de la base."""
    now = now or time.time()
    points = store.equity_points()
    live = points + [(now, equity)]
    start = live[0][1]
    symbols = {r["symbol"]: r for r in store.fills_by_symbol()}
    for s in unrealized:
        symbols.setdefault(s, {"symbol": s, "realized_pnl": 0.0, "fees": 0.0,
                               "volume": 0.0, "fills": 0})
    rows = [{**r, "unrealized_pnl": unrealized.get(s, 0.0),
             "total_pnl": r["realized_pnl"] + unrealized.get(s, 0.0)} for s, r in symbols.items()]
    realized = sum(r["realized_pnl"] for r in rows)
    latent = sum(unrealized.values())
    pnl = equity - start
    daily = daily_pnl(live)
    return {
        "since": points[0][0] if points else None,
        "start_equity": start,
        "equity": equity,
        "pnl": pnl,
        "return_pct": (equity / start - 1) * 100 if start > 0 else 0.0,
        "max_drawdown_pct": max_drawdown_pct(live),
        "sharpe": sharpe(daily),
        "sharpe_min_days": SHARPE_MIN_DAYS,
        "realized_pnl": realized,
        "unrealized_pnl": latent,
        # Ce que les exécutions du bot n'expliquent pas : funding, stops déclenchés par
        # l'exchange, virements, positions étrangères au bot.
        "other_pnl": pnl - realized - latent,
        "fees": sum(r["fees"] for r in rows),
        "volume": sum(r["volume"] for r in rows),
        "fills": sum(r["fills"] for r in rows),
        "daily": daily[-90:],
        "symbols": sorted(rows, key=lambda r: -r["total_pnl"]),
        "availability": availability(points, now),
    }
