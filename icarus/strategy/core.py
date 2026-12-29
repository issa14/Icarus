"""icarus.strategy.core — Le code de décision, partagé par la recherche et le live.

Une seule implémentation : la recherche balaie l'historique avec ces fonctions, le
moteur live les appelle à chaque clôture.  Les dupliquer rouvrirait la porte au
défaut qui a coûté le plus cher au projet — un backtest qui ne mesure pas ce qui
tourne réellement.

Convention : ``weights[t, s]`` est la fraction signée du capital exposée sur ``s``,
décidée à la clôture de la bougie ``t``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Panel:
    """Séries alignées, une colonne par paire ; NaN avant la cotation."""

    close: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    volume: pd.DataFrame
    funding: pd.DataFrame
    """Somme des taux de funding payés pendant la bougie."""

    @property
    def bars_per_day(self) -> int:
        step = self.close.index.to_series().diff().median()
        return int(round(pd.Timedelta(days=1) / step))

    def between(self, start=None, end=None) -> "Panel":
        """Tranche [start, end[."""
        idx = self.close.index
        m = np.ones(len(idx), bool)
        if start is not None:
            m &= idx >= start
        if end is not None:
            m &= idx < end
        return Panel(*(getattr(self, f)[m] for f in
                       ("close", "high", "low", "volume", "funding")))


def build_panel(candles: Mapping[str, pd.DataFrame], funding: Mapping[str, pd.Series],
                bar: str) -> Panel:
    """Aligne et agrège des bougies 1h (index temporel, ohlcv) en bougies ``bar``.

    La dernière bougie n'est gardée que si toutes ses heures sont là : décider sur
    une bougie en cours donnerait en live un signal que la recherche n'a jamais vu.
    """
    cols: dict[str, dict] = {k: {} for k in ("close", "high", "low", "volume", "funding")}
    for s, df in candles.items():
        g = df.resample(bar)
        cols["close"][s] = g["close"].last()
        cols["high"][s] = g["high"].max()
        cols["low"][s] = g["low"].min()
        cols["volume"][s] = (df["close"] * df["volume"]).resample(bar).sum()
        cols["funding"][s] = funding[s].resample(bar).sum()
    frames = {k: pd.DataFrame(v) for k, v in cols.items()}
    idx = frames["close"].index
    last_hour = max(df.index[-1] for df in candles.values())
    if last_hour + pd.Timedelta("1h") < idx[-1] + pd.Timedelta(bar):
        idx = idx[:-1]
    frames["funding"] = frames["funding"].reindex(idx).fillna(0.0)
    return Panel(**{k: v.reindex(idx) for k, v in frames.items()})


# ═══════════════════════════════════════════════════════════════════════════
# Familles de signaux — chacune rend un score signé, à peu près dans [-1, 1]
# ═══════════════════════════════════════════════════════════════════════════

def tsmom(p: Panel, days: Sequence[float]) -> pd.DataFrame:
    """Momentum temporel : moyenne des signes de rendement sur plusieurs horizons."""
    n = p.bars_per_day
    parts = [np.sign(p.close / p.close.shift(int(d * n)) - 1.0) for d in days]
    return sum(parts) / len(parts)


def donchian(p: Panel, days: float) -> pd.DataFrame:
    """Cassure de canal : long au plus haut de N jours, sortie au milieu du canal."""
    n = int(days * p.bars_per_day)
    hi, lo = p.high.rolling(n).max().shift(1), p.low.rolling(n).min().shift(1)
    mid = (hi + lo) / 2
    c, h, lw, m = (x.to_numpy() for x in (p.close, hi, lo, mid))
    out = np.zeros_like(c)
    pos = np.zeros(c.shape[1])
    for t in range(len(c)):
        pos = np.where((pos > 0) & (c[t] < m[t]), 0.0, pos)
        pos = np.where((pos < 0) & (c[t] > m[t]), 0.0, pos)
        pos = np.where(c[t] > h[t], 1.0, pos)
        pos = np.where(c[t] < lw[t], -1.0, pos)
        out[t] = pos
    return pd.DataFrame(out, p.close.index, p.close.columns)


def _rank_neutral(x: pd.DataFrame) -> pd.DataFrame:
    """Rang transversal centré, dans [-1, 1] : somme nulle, donc neutre au marché."""
    r = x.rank(axis=1)
    return (r.sub(r.mean(axis=1), axis=0)).div((r.count(axis=1) - 1) / 2, axis=0)


def xsmom(p: Panel, days: float) -> pd.DataFrame:
    """Momentum transversal : long les plus fortes, short les plus faibles."""
    return _rank_neutral(p.close.pct_change(int(days * p.bars_per_day), fill_method=None))


def reversal(p: Panel, days: float) -> pd.DataFrame:
    """Retour à la moyenne transversal court."""
    return -xsmom(p, days)


def carry(p: Panel, days: float) -> pd.DataFrame:
    """Portage : on encaisse le funding en vendant les paires où il est le plus cher."""
    f = p.funding.rolling(int(days * p.bars_per_day)).mean()
    return -_rank_neutral(f.where(p.close.notna()))


# ═══════════════════════════════════════════════════════════════════════════
# Du score aux poids
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Sizing:
    """Du score au poids."""

    target_vol: float = 0.15
    """Volatilité annualisée visée si les paires étaient parfaitement corrélées
    au sein de chaque direction — volontairement prudent."""

    vol_days: int = 30
    max_gross: float = 2.0
    rebalance_hours: int = 24
    band: float = 0.25
    """Ajustements inférieurs à cette fraction du poids : ignorés.  L'essentiel du
    coût d'une stratégie lente vient de retouches inutiles."""


def target_weights(score: pd.DataFrame, p: Panel, sizing: Sizing) -> pd.DataFrame:
    """Dimensionne à l'inverse de la volatilité et plafonne l'exposition brute."""
    n = p.bars_per_day
    vol = (p.close.pct_change(fill_method=None).rolling(sizing.vol_days * n).std()
           * np.sqrt(365 * n))
    count = p.close.notna().sum(axis=1).clip(lower=1)
    raw = (score * sizing.target_vol / vol).div(count, axis=0) * 2.0
    raw = raw.where(vol.notna()).fillna(0.0)
    gross = raw.abs().sum(axis=1)
    return raw.mul((sizing.max_gross / gross).clip(upper=1.0).fillna(1.0), axis=0)


def is_due(index: pd.DatetimeIndex, rebalance_hours: int) -> np.ndarray:
    """Bougies à la clôture desquelles on a le droit de rebalancer (temps absolu)."""
    hours = index.to_numpy().astype("datetime64[h]").astype(np.int64)
    return hours % rebalance_hours == 0


def rebalance_step(target: np.ndarray, current: np.ndarray, band: float) -> np.ndarray:
    """Nouveaux poids : la cible là où l'écart vaut le coût, l'actuel ailleurs."""
    ref = np.maximum(np.abs(target), np.abs(current))
    move = ((np.abs(target - current) > band * ref)
            | (np.sign(target) != np.sign(current)))
    return np.where(move, target, current)


def to_weights(score: pd.DataFrame, p: Panel, sizing: Sizing = Sizing()) -> pd.DataFrame:
    """Rejoue toute la série : cible, calendrier de rebalancement, bande morte."""
    raw = target_weights(score, p, sizing)
    due = is_due(raw.index, sizing.rebalance_hours)
    target, out = raw.to_numpy(), np.zeros(raw.shape)
    cur = np.zeros(raw.shape[1])
    for t in range(len(target)):
        if due[t]:
            cur = rebalance_step(target[t], cur, sizing.band)
        out[t] = cur
    return pd.DataFrame(out, raw.index, raw.columns)


def three_premia(p: Panel) -> pd.DataFrame:
    """Momentum temporel + momentum transversal + portage, à risque égal.

    Chaque famille moyenne **tous** ses paramètres pré-enregistrés : retenir le
    meilleur horizon de chacune aurait été choisir du bruit.  Les coefficients 4 et
    5 égalisent les volatilités : les deux familles neutres au marché en ont
    environ quatre à cinq fois moins que la directionnelle à score égal.
    """
    xs = sum(xsmom(p, d) for d in (7, 14, 28)) / 3
    ca = sum(carry(p, d) for d in (3, 7, 14)) / 3
    return (tsmom(p, (7, 14, 28, 56)) + 4.0 * xs + 5.0 * ca) / 3


Family = Callable[[Panel], pd.DataFrame]
FAMILIES: dict[str, Family] = {
    **{f"tsmom_{d}j": (lambda p, d=d: tsmom(p, [d])) for d in (3, 7, 14, 28, 56)},
    "tsmom_ens": lambda p: tsmom(p, (7, 14, 28, 56)),
    **{f"donchian_{d}j": (lambda p, d=d: donchian(p, d)) for d in (5, 10, 20, 40)},
    **{f"xsmom_{d}j": (lambda p, d=d: xsmom(p, d)) for d in (7, 14, 28)},
    **{f"reversal_{d}j": (lambda p, d=d: reversal(p, d)) for d in (0.5, 1, 3)},
    **{f"carry_{d}j": (lambda p, d=d: carry(p, d)) for d in (3, 7, 14)},
    # Ajoutée après lecture de la période de recherche, avant toute lecture de la réserve.
    "trois_primes": three_premia,
}
"""Familles et paramètres pré-enregistrés.  En ajouter après coup augmente le
risque de découverte fortuite : le noter dans STRATEGIE.md."""
