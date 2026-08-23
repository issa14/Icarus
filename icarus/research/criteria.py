"""icarus.research.criteria — Les critères d'acceptation, en juge automatique.

Transcrit le §3 de ``docs/STRATEGIE.md``.  Une stratégie n'est retenue que si
elle satisfait **tous** les critères ; un « en moyenne c'est positif » ne suffit
pas, parce qu'une moyenne portée par une seule fenêtre faste n'est pas un edge.

Le juge est ici, hors du code d'exécution, pour qu'on ne puisse pas déplacer la
barre sans que cela se voie dans un diff.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass(frozen=True)
class AcceptanceCriteria:
    """Seuils d'acceptation d'une stratégie.

    Les valeurs par défaut sont celles de ``docs/STRATEGIE.md`` §3.
    """

    min_entries: int = 300
    """En dessous, le résultat n'est pas interprétable statistiquement."""

    min_positive_window_ratio: float = 0.70
    """Part des fenêtres out-of-sample devant être profitables."""

    max_drawdown_pct: float = 15.0
    """Drawdown maximal toléré sur la courbe d'equity out-of-sample recollée."""

    min_profit_factor: float = 1.0
    """Rentabilité nette de frais, funding, slippage et réalisme des fills."""

    require_both_directions: bool = True
    """Longs et shorts doivent être profitables séparément : sinon c'est du bêta."""

    min_entries_per_direction: int = 30
    """En deçà, le PF directionnel est du bruit — on ne juge pas ce sens."""


@dataclass(frozen=True)
class Check:
    """Résultat d'un critère isolé."""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Verdict:
    """Verdict global : tous les critères, et le résultat d'ensemble."""

    passed: bool
    checks: List[Check] = field(default_factory=list)

    @property
    def failures(self) -> List[Check]:
        return [c for c in self.checks if not c.passed]

    def render(self) -> str:
        lines = [f"{'✅' if c.passed else '❌'} {c.name:<28} {c.detail}" for c in self.checks]
        verdict = "RETENUE" if self.passed else "REJETÉE"
        lines.append(f"\n{'✅' if self.passed else '❌'} Verdict : {verdict}")
        return "\n".join(lines)


def judge(summary: dict, criteria: AcceptanceCriteria | None = None) -> Verdict:
    """Confronte un récapitulatif out-of-sample aux critères d'acceptation.

    Parameters
    ----------
    summary : dict
        Doit porter ``entries_total``, ``profit_factor_per_entry``,
        ``max_drawdown_pct``, ``positive_window_ratio``, et les clés
        directionnelles ``long_entries`` / ``long_profit_factor`` (idem short).
    """
    c = criteria or AcceptanceCriteria()
    checks: list[Check] = []

    entries = int(summary.get("entries_total", 0))
    checks.append(Check(
        "Échantillon suffisant",
        entries >= c.min_entries,
        f"{entries} entrées (minimum {c.min_entries})",
    ))

    pf = float(summary.get("profit_factor_per_entry", 0.0))
    checks.append(Check(
        "Rentable net de frais",
        pf > c.min_profit_factor,
        f"PF {pf:.2f} (minimum > {c.min_profit_factor:.2f})",
    ))

    ratio = float(summary.get("positive_window_ratio", 0.0))
    checks.append(Check(
        "Robuste dans le temps",
        ratio >= c.min_positive_window_ratio,
        f"{ratio * 100:.0f} % de fenêtres positives (minimum {c.min_positive_window_ratio * 100:.0f} %)",
    ))

    dd = abs(float(summary.get("max_drawdown_pct", 0.0)))
    checks.append(Check(
        "Drawdown supportable",
        dd < c.max_drawdown_pct,
        f"{dd:.1f} % (maximum {c.max_drawdown_pct:.0f} %)",
    ))

    if c.require_both_directions:
        for label, key in (("Longs", "long"), ("Shorts", "short")):
            n = int(summary.get(f"{key}_entries", 0))
            side_pf = float(summary.get(f"{key}_profit_factor", 0.0))
            if n < c.min_entries_per_direction:
                checks.append(Check(
                    f"{label} profitables",
                    False,
                    f"{n} entrées seulement — non jugeable "
                    f"(minimum {c.min_entries_per_direction})",
                ))
            else:
                checks.append(Check(
                    f"{label} profitables",
                    side_pf > 1.0,
                    f"PF {side_pf:.2f} sur {n} entrées",
                ))

    return Verdict(passed=all(c_.passed for c_ in checks), checks=checks)
