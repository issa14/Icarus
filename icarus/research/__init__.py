"""icarus.research — Harnais de recherche de stratégie (walk-forward).

Ce paquet ne sert **qu'**à la recherche hors ligne : il ne doit jamais être
importé par le chemin live.  Il répond à une seule question — « cette
configuration a-t-elle un edge, ou a-t-elle été ajustée au passé ? » — et
répond en rejouant la stratégie sur des données jamais vues à l'optimisation.
"""

from icarus.research.criteria import AcceptanceCriteria, Verdict, judge
from icarus.research.grids import DEFAULT_GRID, GRIDS, WIDE_GRID, build_grid
from icarus.research.walkforward import (
    WalkForwardSpec,
    WindowResult,
    WalkForwardReport,
    build_report,
    entry_pnls,
    generate_windows,
    pooled_report,
    run_walkforward,
    selection_score,
)

__all__ = [
    "AcceptanceCriteria",
    "Verdict",
    "judge",
    "WalkForwardSpec",
    "WindowResult",
    "WalkForwardReport",
    "build_report",
    "entry_pnls",
    "generate_windows",
    "pooled_report",
    "run_walkforward",
    "selection_score",
    "build_grid",
    "DEFAULT_GRID",
    "WIDE_GRID",
    "GRIDS",
]
