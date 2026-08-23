#!/usr/bin/env python3
"""run_walkforward.py — Validation walk-forward glissante (Futures).

Le pipeline de référence de la refonte v4.  Il remplace ``run_optimizer_oos.py``,
qui ne mesurait qu'un seul passage à l'aveugle sur une seule période de marché.

    ┌──────────────────────────────────────────────────────────────────────┐
    │  historique  ├─ train 60j ─┤─ test 30j ─┤                            │
    │                     ├─ train 60j ─┤─ test 30j ─┤                     │
    │                            ├─ train 60j ─┤─ test 30j ─┤              │
    │                                                                       │
    │  Sur chaque fenêtre : on optimise la grille sur le train, on retient  │
    │  la meilleure combinaison, on la rejoue UNE fois sur le test.          │
    │  Les tests, disjoints et chronologiques, forment une piste             │
    │  out-of-sample continue — c'est elle que jugent les critères du §3     │
    │  de docs/STRATEGIE.md.                                                 │
    └──────────────────────────────────────────────────────────────────────┘

Usage :
    python run_walkforward.py --symbols SOL/USDT,DOGE/USDT --workers 8
    python run_walkforward.py --grid wide --train-days 60 --test-days 30
    python run_walkforward.py --symbols SOL/USDT --timeframe 1m
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from icarus.backtest.optimizer import load_default_config
from icarus.research.criteria import AcceptanceCriteria
from icarus.research.grids import GRIDS
from icarus.research.walkforward import (
    WalkForwardSpec,
    pooled_report,
    run_walkforward,
)

CACHE_DIR = Path("icarus/cache")
DEFAULT_SYMBOLS = "SOL/USDT,DOGE/USDT,SUI/USDT,BTC/USDT,ETH/USDT,HYPE/USDT"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("walkforward")
for _n in ("icarus.signal.engine", "icarus.signal.scoring", "icarus.backtest.futures_engine"):
    logging.getLogger(_n).setLevel(logging.ERROR)


def csv_for(symbol: str, timeframe: str, days: int) -> Path:
    path = CACHE_DIR / f"{symbol.replace('/', '_')}_{timeframe}_{days}d.csv"
    if not path.exists():
        raise SystemExit(
            f"Données manquantes : {path}\n"
            f"  → python scripts/download_data.py --symbols {symbol} "
            f"--days {days} --timeframe {timeframe}"
        )
    return path


def render(report) -> str:
    """Rapport lisible : les fenêtres, puis la piste out-of-sample, puis le verdict."""
    m = report.summary
    lines = [
        "",
        "═" * 78,
        f"  {report.symbol} — walk-forward "
        f"{report.spec.train_days}j train / {report.spec.test_days}j test "
        f"/ pas {report.spec.step_days}j",
        "═" * 78,
        "",
        f"  {'Fenêtre':<8} {'Entrées':>8} {'PnL':>10}   Paramètres retenus",
        "  " + "─" * 74,
    ]
    for w in report.windows:
        p = w.best_params
        params = (f"TP1 {p['tp1_percent'] * 100:.2f}%  SL {p['fixed_sl_percent'] * 100:.2f}%  "
                  f"seuil {p['threshold_base']:.0f}  conf {p['min_confluences']}")
        lines.append(
            f"  {'#' + str(w.window.index):<8} {w.test_entries:>8} "
            f"{w.test_pnl:>+9.2f}$   {params}"
        )

    lines += [
        "",
        "  ── Piste out-of-sample recollée " + "─" * 42,
        f"     Entrées              {m.get('entries_total', 0)}"
        f"   ({m.get('entries_per_day', 0):.2f}/jour)",
        f"     Win rate par entrée  {m.get('win_rate_per_entry', 0):.1f} %",
        f"     Profit factor        {m.get('profit_factor_per_entry', 0):.2f}",
        f"     Payoff               {m.get('payoff_per_entry', 0):.2f}",
        f"     Rendement net        {m.get('total_return_pct', 0):+.2f} %",
        f"     Drawdown max         {m.get('max_drawdown_pct', 0):.2f} %",
        f"     Longs                {m.get('long_entries', 0)} entrées, "
        f"PF {m.get('long_profit_factor', 0):.2f}, WR {m.get('long_win_rate', 0):.1f} %",
        f"     Shorts               {m.get('short_entries', 0)} entrées, "
        f"PF {m.get('short_profit_factor', 0):.2f}, WR {m.get('short_win_rate', 0):.1f} %",
        f"     Fenêtres positives   {m.get('windows_positive', 0)}/{m.get('windows_traded', 0)}"
        f" ayant tradé   ({m.get('positive_window_ratio', 0) * 100:.0f} %)"
        + (f"   [{m.get('windows_total', 0) - m.get('windows_traded', 0)} sans aucune entrée]"
           if m.get('windows_total', 0) != m.get('windows_traded', 0) else ""),
        "",
        "  ── Critères d'acceptation " + "─" * 48,
    ]
    lines += ["  " + line for line in report.verdict.render().split("\n")]
    lines.append("═" * 78)
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Walk-forward glissant (Futures)")
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--timeframe", default="5m")
    ap.add_argument("--days", type=int, default=365, help="Historique en cache à utiliser")
    ap.add_argument("--train-days", type=int, default=60)
    ap.add_argument("--test-days", type=int, default=30)
    ap.add_argument("--step-days", type=int, default=None,
                    help="Défaut : test-days, pour que les tests soient disjoints")
    ap.add_argument("--grid", default="default", choices=sorted(GRIDS))
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--min-entries", type=int, default=AcceptanceCriteria.min_entries)
    ap.add_argument("--leverage", type=int, default=None)
    ap.add_argument("--json", type=Path, default=None, help="Écrit le récapitulatif en JSON")
    args = ap.parse_args()

    spec = WalkForwardSpec(
        train_days=args.train_days,
        test_days=args.test_days,
        step_days=args.step_days if args.step_days is not None else args.test_days,
    )
    criteria = AcceptanceCriteria(min_entries=args.min_entries)
    grid = GRIDS[args.grid]

    base = load_default_config()
    if args.leverage is not None:
        base.leverage = args.leverage

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    logger.info("Grille « %s » : %d combinaisons | %d symboles | %d workers",
                args.grid, len(grid), len(symbols), args.workers)

    reports = []
    for symbol in symbols:
        path = csv_for(symbol, args.timeframe, args.days)
        report = run_walkforward(
            csv_path=path,
            symbol=symbol,
            base_config=base,
            grid=grid,
            spec=spec,
            criteria=criteria,
            workers=args.workers,
        )
        reports.append(report)
        print(render(report))

    if len(reports) > 1:
        combined = pooled_report(reports, spec, criteria)
        print(render(combined))
        reports.append(combined)

    if args.json:
        args.json.write_text(json.dumps(
            [{
                "symbol": r.symbol,
                "summary": {k: v for k, v in r.summary.items() if not isinstance(v, (list, dict))},
                "passed": r.verdict.passed,
                "failures": [c.name for c in r.verdict.failures],
                "windows": [
                    {"index": w.window.index, "params": w.best_params,
                     "entries": w.test_entries, "pnl": w.test_pnl}
                    for w in r.windows
                ],
            } for r in reports
        ], indent=2, ensure_ascii=False))
        logger.info("Récapitulatif écrit dans %s", args.json)

    return 0 if reports and reports[-1].verdict.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
