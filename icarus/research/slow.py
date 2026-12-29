"""icarus.research.slow — Recherche d'edge à horizon lent, en portefeuille.

Le signal 5m d'origine paie ~0,08 % d'aller-retour pour viser 0,4 à 1 % : les
coûts mangent toute information faible.  Ce module teste des familles connues de
la littérature à un horizon (jours) où le coût devient petit devant le mouvement.

Protocole, **fixé avant de regarder le moindre résultat** :

- *Recherche* : 2021-01 → 2025-08.  On y compare familles et paramètres.
- *Réserve* : 2025-09 → aujourd'hui.  Lue une seule fois, pour la stratégie retenue.
- Une décision prise à la clôture de ``t`` ne gagne que le rendement de ``t+1``.
- Coûts : taker + glissement sur chaque variation de poids, et funding réel.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd

from icarus.strategy.core import Panel, build_panel

CACHE = Path(__file__).resolve().parent.parent / "cache" / "long"
HOLDOUT_START = pd.Timestamp("2025-09-01")
COST_PER_TURNOVER = 0.0004 + 0.0003
"""Taker 0,04 % + glissement 0,03 % sur chaque dollar échangé."""


def load_panel(symbols: Sequence[str] | None = None, bar: str = "4h",
               cache: Path = CACHE) -> Panel:
    """Charge le cache 1h produit par ``scripts/download_history.py``."""
    if symbols is None:
        symbols = sorted(p.name[:-len("_funding.csv")] for p in cache.glob("*_funding.csv"))
    candles, funding = {}, {}
    for s in symbols:
        df = pd.read_csv(cache / f"{s}_1h.csv").drop_duplicates("timestamp_ms")
        df.index = pd.to_datetime(df.pop("timestamp_ms"), unit="ms")
        candles[s] = df.sort_index()
        fr = pd.read_csv(cache / f"{s}_funding.csv")
        # Le funding tombe à l'ouverture d'une bougie : c'est la position détenue
        # juste avant (décidée à la clôture précédente) qui le paie.
        funding[s] = pd.Series(fr["rate"].astype(float).to_numpy(),
                               pd.to_datetime(fr["timestamp_ms"], unit="ms").dt.round("1h"))
    return build_panel(candles, funding, bar)


# ═══════════════════════════════════════════════════════════════════════════
# Simulation
# ═══════════════════════════════════════════════════════════════════════════

def simulate(weights: pd.DataFrame, p: Panel, cost: float = COST_PER_TURNOVER) -> pd.DataFrame:
    """PnL net par paire et par bougie, en fraction du capital (non composé)."""
    held = weights.shift(1).fillna(0.0)
    ret = p.close.pct_change(fill_method=None).fillna(0.0)
    turnover = held.diff().abs().fillna(held.abs())
    return held * ret - held * p.funding - turnover * cost


def trades(weights: pd.DataFrame, pnl: pd.DataFrame) -> pd.DataFrame:
    """Un trade = une plage continue de même signe sur une paire."""
    held = np.sign(weights.shift(1).fillna(0.0))
    rows = []
    for s in weights.columns:
        side = held[s]
        run = (side != side.shift()).cumsum()
        g = pd.DataFrame({"side": side, "pnl": pnl[s], "run": run,
                          "t": side.index}).groupby("run")
        agg = g.agg(side=("side", "first"), pnl=("pnl", "sum"),
                    entry=("t", "first"), exit=("t", "last"))
        # Le coût de sortie tombe sur la bougie suivante (poids déjà nul) : on le
        # rattache au trade qu'il solde.
        agg["pnl"] += agg["pnl"].shift(-1).where(agg["side"].shift(-1) == 0, 0.0).fillna(0.0)
        agg["symbol"] = s
        rows.append(agg[agg["side"] != 0])
    return pd.concat(rows, ignore_index=True).sort_values("entry", ignore_index=True)


def _pf(x: pd.Series) -> float:
    loss = -x[x < 0].sum()
    return float(x[x > 0].sum() / loss) if loss > 0 else float("inf")


def evaluate(weights: pd.DataFrame, p: Panel, cost: float = COST_PER_TURNOVER,
             window_days: int = 90) -> dict:
    """Récapitulatif au format attendu par ``criteria.judge``."""
    pnl = simulate(weights, p, cost)
    daily = pnl.sum(axis=1).resample("1D").sum()
    eq = 1.0 + daily.cumsum()
    dd = float((eq - eq.cummax()).min())  # capital constant : perte rapportée à la mise
    tr = trades(weights, pnl)
    longs, shorts = tr[tr.side > 0].pnl, tr[tr.side < 0].pnl
    win = daily.groupby((np.arange(len(daily)) // window_days)).sum()
    years = len(daily) / 365
    sd = daily.std()
    return {
        "entries_total": len(tr),
        "entries_per_day": len(tr) / max(len(daily), 1),
        "win_rate_per_entry": float((tr.pnl > 0).mean() * 100) if len(tr) else 0.0,
        "profit_factor_per_entry": _pf(tr.pnl),
        "annual_return_pct": float(daily.sum() / years * 100),
        "sharpe_ratio": float(daily.mean() / sd * np.sqrt(365)) if sd > 0 else 0.0,
        "max_drawdown_pct": dd * 100,
        "long_entries": len(longs), "long_profit_factor": _pf(longs),
        "long_pnl_pct": float(longs.sum() * 100),
        "short_entries": len(shorts), "short_profit_factor": _pf(shorts),
        "short_pnl_pct": float(shorts.sum() * 100),
        "positive_window_ratio": float((win > 0).mean()),
        "turnover_per_year": float(weights.diff().abs().sum().sum() / years),
        "cost_pct_per_year": float(weights.diff().abs().sum().sum() / years * cost * 100),
    }
