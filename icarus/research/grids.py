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


def build_filter_ablation_grid(
    tp1_range: Sequence[float],
    sl_ratio_range: Sequence[float],
    tp2_ratio_range: Sequence[float],
    threshold_range: Sequence[float],
    confluence_range: Sequence[int],
    ranging_score_max_range: Sequence[float],
    choppiness_max_range: Sequence[float],
    enable_hour_filter_range: Sequence[bool],
    volume_surge_threshold_range: Sequence[float],
) -> list[dict]:
    """Croise un balayage TP/SL avec les filtres de sécurité à mettre à l'épreuve.

    Les filtres (ranging, choppiness, heures creuses, volume surge) étaient
    jusqu'ici soit codés en dur, soit jamais variés dans une grille — donc
    jamais confrontés aux données.  Une valeur « neutralisée » par dimension
    (ranging_score_max=1.01, choppiness_max=100.0, enable_hour_filter=False)
    permet de voir si un filtre étouffe la fréquence sans contrepartie d'edge.
    """
    grid: list[dict] = []
    tp_sl_grid = build_grid(tp1_range, sl_ratio_range, tp2_ratio_range,
                             threshold_range, confluence_range)
    for base in tp_sl_grid:
        for ranging_max, chop_max, hour_filter, vol_surge in product(
            ranging_score_max_range, choppiness_max_range,
            enable_hour_filter_range, volume_surge_threshold_range,
        ):
            grid.append({
                **base,
                "ranging_score_max": float(ranging_max),
                "choppiness_max": float(chop_max),
                "enable_hour_filter": bool(hour_filter),
                "volume_surge_threshold": float(vol_surge),
            })
    return grid


#: Grille d'ablation des filtres — Phase 2 : tester chaque filtre au lieu de
#: le supposer utile.  TP/SL plus grossier que WIDE_GRID pour garder un
#: nombre de combinaisons du même ordre malgré les quatre dimensions ajoutées.
FILTER_GRID = build_filter_ablation_grid(
    tp1_range=(0.004, 0.006, 0.008),
    sl_ratio_range=(0.5, 0.75, 1.0),
    tp2_ratio_range=(1.5, 2.0),
    threshold_range=(60.0, 70.0),
    confluence_range=(3,),
    ranging_score_max_range=(0.75, 0.90, 1.01),
    choppiness_max_range=(61.8, 75.0, 100.0),
    enable_hour_filter_range=(True, False),
    volume_surge_threshold_range=(1.8, 1.4, 1.2),
)

GRIDS = {"default": DEFAULT_GRID, "wide": WIDE_GRID, "filters": FILTER_GRID}
