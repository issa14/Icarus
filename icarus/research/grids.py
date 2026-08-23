"""icarus.research.grids — Espaces de recherche pour le walk-forward.

Les grilles vivent ici, et pas dans le harnais, pour qu'on puisse élargir la
recherche sans toucher au code qui rend le verdict.

Une note sur le couple TP/SL
────────────────────────────
``PF = payoff × WR / (1 − WR)``.  La configuration héritée (TP1 0,80 % contre
SL 0,40 %) vise un payoff proche de 2, ce qui plafonne structurellement le win
rate autour de 40-50 %.  Les grilles balaient donc *les deux familles* — payoff
élevé / WR modéré, et payoff faible / WR élevé — au lieu de présupposer laquelle
est la bonne.  C'est aux données de trancher.
"""

from __future__ import annotations

from itertools import product
from typing import Sequence


def build_grid(
    tp1_range: Sequence[float],
    sl_ratio_range: Sequence[float],
    tp2_ratio_range: Sequence[float],
    threshold_range: Sequence[float],
    confluence_range: Sequence[int],
) -> list[dict]:
    """Produit le produit cartésien, SL et TP2 exprimés en ratio de TP1.

    Exprimer le SL en ratio de TP1 plutôt qu'en absolu fait balayer le *payoff*
    directement — c'est la grandeur qui pilote l'arbitrage PF/WR, donc la seule
    qu'il soit utile de faire varier orthogonalement.
    """
    grid: list[dict] = []
    for tp1, sl_ratio, tp2_ratio, threshold, confluences in product(
        tp1_range, sl_ratio_range, tp2_ratio_range, threshold_range, confluence_range
    ):
        sl = round(tp1 * sl_ratio, 6)
        tp2 = round(tp1 * tp2_ratio, 6)
        if not (0 < sl < tp1 < tp2):
            continue
        grid.append({
            "tp1_percent": round(tp1, 6),
            "tp2_percent": tp2,
            "fixed_sl_percent": sl,
            "threshold_base": float(threshold),
            "min_confluences": int(confluences),
        })
    return grid


#: Grille par défaut — de quoi valider le harnais sans y passer la nuit.
DEFAULT_GRID = build_grid(
    tp1_range=(0.004, 0.006, 0.008),
    sl_ratio_range=(0.5, 0.75, 1.0),      # payoff visé ≈ 2, 1,3 et 1
    tp2_ratio_range=(1.5, 2.0),
    threshold_range=(60.0, 65.0, 70.0),
    confluence_range=(2, 3),
)

#: Grille large — le balayage TP/SL de la Phase 2 (payoff 0,5 à 2,5).
WIDE_GRID = build_grid(
    tp1_range=(0.003, 0.004, 0.005, 0.006, 0.008, 0.010),
    sl_ratio_range=(0.4, 0.6, 0.8, 1.0, 1.5, 2.0),
    tp2_ratio_range=(1.3, 1.6, 2.0),
    threshold_range=(55.0, 60.0, 65.0, 70.0, 75.0),
    confluence_range=(1, 2, 3),
)

GRIDS = {"default": DEFAULT_GRID, "wide": WIDE_GRID}
