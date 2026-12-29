#!/usr/bin/env python3
"""run_holdout.py — Lecture de la réserve pour la stratégie gelée.

    python run_holdout.py              # période de recherche seulement
    python run_holdout.py --holdout    # + la réserve (à ne lire qu'une fois)

La réserve ne vaut que si elle n'influence aucun choix.  Toute modification de la
stratégie après l'avoir lue la transforme en données d'entraînement : il faut alors
attendre de nouveaux mois de marché.
"""

from __future__ import annotations

import argparse
import json

import numpy as np

from icarus.research.criteria import judge
from icarus.research.slow import HOLDOUT_START, evaluate, load_panel, simulate
from icarus.strategy.core import FAMILIES, Sizing, to_weights

FROZEN = {"strategy": "trois_primes", "bar": "4h",
          "sizing": Sizing(target_vol=0.15, vol_days=30, max_gross=2.0,
                           rebalance_hours=24, band=0.25)}


def alpha(pnl, market) -> dict:
    """Régression sur le marché équipondéré : ce que la stratégie gagne sans lui."""
    x, m = pnl.to_numpy(), market.to_numpy()
    design = np.c_[np.ones(len(x)), m]
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    resid = x - design @ coef
    se = np.sqrt(resid.var(ddof=2) * np.linalg.inv(design.T @ design)[0, 0])
    return {"beta": float(coef[1]), "alpha_annual_pct": float(coef[0] * 365 * 100),
            "alpha_t": float(coef[0] / se)}


def report(label: str, start, end) -> dict:
    full = load_panel(bar=FROZEN["bar"])
    # Poids calculés sur tout l'historique passé (préchauffage), jugés sur [start, end[.
    weights = to_weights(FAMILIES[FROZEN["strategy"]](full), full, FROZEN["sizing"])
    part = full.between(start, end)
    w = weights.loc[part.close.index]
    r = evaluate(w, part)
    daily = simulate(w, part).sum(axis=1).resample("1D").sum()
    market = part.close.pct_change(fill_method=None).mean(axis=1).resample("1D").sum()
    r |= alpha(daily, market)
    r["market_return_pct"] = float((part.close.iloc[-1] / part.close.iloc[0] - 1).mean() * 100)
    r["days"] = len(daily)
    monthly = daily.resample("MS").sum() * 100
    print(f"\n═══ {label} : {part.close.index[0]:%Y-%m-%d} → {part.close.index[-1]:%Y-%m-%d} ═══")
    for k, v in r.items():
        print(f"  {k:26s} {v:10.2f}")
    print("  mois (%) :", " ".join(f"{x:+.1f}" for x in monthly.tail(18)))
    print(judge(r).render())
    r["monthly_pct"] = [round(float(x), 2) for x in monthly]
    return r


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--holdout", action="store_true")
    ap.add_argument("--json")
    args = ap.parse_args()
    out = {"recherche": report("RECHERCHE", None, HOLDOUT_START)}
    if args.holdout:
        out["reserve"] = report("RÉSERVE", HOLDOUT_START, None)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(out, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
