#!/usr/bin/env python3
"""run_optimizer_oos.py — In-Sample / Out-of-Sample optimization pipeline (Futures).

┌─────────────────────────────────────────────────────────────────────────────┐
│                            PIPELINE OVERVIEW                                  │
│                                                                               │
│   CSV 30j  ──►  Split temporel (70% IS / 30% OOS)                             │
│                                                                               │
│   Phase 1 ──►  GRID SEARCH sur IS (threshold, TP1, Kelly, leverage)           │
│                → 1080 combinaisons, scorées Sharpe × Return × Drawdown        │
│                                                                               │
│   Phase 2 ──►  TOP-5 validés sur OOS (données jamais vues)                    │
│                → chaque combo rejoué sur les 30% restants                      │
│                                                                               │
│   Phase 3 ──►  RAPPORT : IS vs OOS + flag anti-overfitting                    │
│                → Dégradation Sharpe > 20% = ❌ overfit                         │
│                → Sharpe OOS ≤ 0 = ❌❌ inutilisable                             │
│                → Min 5 trades OOS requis pour validation                       │
│                                                                               │
│ Usage:                                                                        │
│   python run_optimizer_oos.py                                                 │
│   python run_optimizer_oos.py --symbol HYPE/USDT --days 60 --is-ratio 0.7     │
│   python run_optimizer_oos.py --leverage 3,5,10 --top-n 10                     │
│   python run_optimizer_oos.py --csv icarus/cache/SOL_USDT_1m_30d.csv           │
│                                                                               │
└─────────────────────────────────────────────────────────────────────────────┘
"""

from __future__ import annotations

import argparse
import copy
import csv
import logging
import os
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import List, Optional

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("optimizer_oos")

# Suppress verbose signal engine logs during grid search (tens of thousands of lines)
for _name in ("icarus.signal.engine", "icarus.signal.indicators", "icarus.signal.scoring"):
    logging.getLogger(_name).setLevel(logging.WARNING)

# ── Imports Icarus ───────────────────────────────────────────────────────
from icarus.config.loader import load_config
from icarus.backtest.futures_engine import FuturesBacktestEngine
from icarus.backtest.metrics import compute_metrics
from icarus.backtest.optimizer import (
    grid_search_futures,
    grid_search_futures_parallel,
    optimizer_score_futures,
    run_oos_validation_parallel,
)

# ── Chemins ──────────────────────────────────────────────────────────────
CACHE_DIR = Path("icarus/cache")
OUTPUT_CSV = Path("icarus/backtest/optimizer_oos_results.csv")

# ── Symboles par défaut ──────────────────────────────────────────────────
KNOWN_SYMBOLS = ["SOL/USDT", "HYPE/USDT", "DOGE/USDT"]
DEFAULT_DAYS = 30
DEFAULT_IS_RATIO = 0.7
DEFAULT_TOP_N = 5
DEFAULT_LEVERAGE = "5"


# ═══════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════

def ensure_data(symbol: str, days: int, timeframe: str = "5m") -> Path:
    """Ensure CSV data exists for the given symbol/days. Download if missing."""
    safe_name = symbol.replace("/", "_")
    data_file = CACHE_DIR / f"{safe_name}_{timeframe}_{days}d.csv"

    if data_file.exists():
        logger.info(f"✓ Found data: {data_file}")
        return data_file

    logger.info(f"⏳ Downloading {days}d of {symbol} data...")
    result = subprocess.run(
        [sys.executable, "scripts/download_data.py", "--symbols", symbol, "--days", str(days), "--timeframe", timeframe],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.error(f"Download failed:\n{result.stderr}")
        sys.exit(1)
    if not data_file.exists():
        logger.error(f"Download completed but file missing: {data_file}")
        sys.exit(1)

    logger.info(f"✓ Data downloaded: {data_file}")
    return data_file


def detect_csv(days: int = DEFAULT_DAYS, timeframe: str = "5m") -> Optional[tuple[Path, str]]:
    """Auto-detect the first available CSV in cache."""
    for sym in KNOWN_SYMBOLS:
        safe = sym.replace("/", "_")
        candidate = CACHE_DIR / f"{safe}_{timeframe}_{days}d.csv"
        if candidate.exists():
            return candidate, sym
    # Fallback: try 1m
    for sym in KNOWN_SYMBOLS:
        safe = sym.replace("/", "_")
        candidate = CACHE_DIR / f"{safe}_1m_{days}d.csv"
        if candidate.exists():
            return candidate, sym
    return None, None


def split_csv_temporal(
    csv_path: Path,
    is_ratio: float = DEFAULT_IS_RATIO,
) -> tuple[Path, Path, int, int]:
    """Split a CSV into IS (earlier) and OOS (later) by timestamp.

    Preserves the original column layout so the backtest engines can read
    the split files directly.

    Returns
    -------
    (is_path, oos_path, n_is_rows, n_oos_rows)
    """
    logger.info(f"Loading {csv_path.name} for temporal split...")
    df = pd.read_csv(csv_path)

    if "timestamp_ms" not in df.columns:
        logger.error(f"CSV missing 'timestamp_ms' column. Columns found: {list(df.columns)}")
        sys.exit(1)

    # Sort just in case
    df = df.sort_values("timestamp_ms").reset_index(drop=True)

    # Compute split timestamp (duration-based, not row-count)
    t_min = df["timestamp_ms"].min()
    t_max = df["timestamp_ms"].max()
    split_ts = t_min + int((t_max - t_min) * is_ratio)

    is_df = df[df["timestamp_ms"] <= split_ts].copy()
    oos_df = df[df["timestamp_ms"] > split_ts].copy()

    n_is = len(is_df)
    n_oos = len(oos_df)

    if n_is < 500:
        logger.error(
            f"IS split only has {n_is} candles (need ≥ 500 for meaningful backtest). "
            f"Use more data (--days) or adjust --is-ratio."
        )
        sys.exit(1)
    if n_oos < 500:
        logger.error(
            f"OOS split only has {n_oos} candles (need ≥ 500 for meaningful validation). "
            f"Use more data (--days) or adjust --is-ratio."
        )
        sys.exit(1)

    # Write split CSVs (preserve original columns only)
    is_path = CACHE_DIR / f"{csv_path.stem}_IS.csv"
    oos_path = CACHE_DIR / f"{csv_path.stem}_OOS.csv"

    # Keep only the original OHLCV columns (backtest engines expect these)
    keep_cols = [c for c in df.columns if c != "timestamp"]
    is_df[keep_cols].to_csv(is_path, index=False)
    oos_df[keep_cols].to_csv(oos_path, index=False)

    is_start = pd.to_datetime(is_df["timestamp_ms"].min(), unit="ms")
    is_end = pd.to_datetime(is_df["timestamp_ms"].max(), unit="ms")
    oos_start = pd.to_datetime(oos_df["timestamp_ms"].min(), unit="ms")
    oos_end = pd.to_datetime(oos_df["timestamp_ms"].max(), unit="ms")

    logger.info(f"  IS:  {n_is:>6} candles  |  {is_start} → {is_end}")
    logger.info(f"  OOS: {n_oos:>6} candles  |  {oos_start} → {oos_end}")
    logger.info(f"  IS/OOS ratio: {n_is / (n_is + n_oos) * 100:.0f}% / {n_oos / (n_is + n_oos) * 100:.0f}%")

    return is_path, oos_path, n_is, n_oos


def load_default_config() -> "ScalpingConfig":
    """Load scalping config from config.yaml or build a safe fallback."""
    try:
        cfg = load_config("config.yaml")
        return cfg.scalping
    except Exception:
        logger.warning("config.yaml not found, using defaults")
        from icarus.config.models import ScalpingConfig
        return ScalpingConfig(symbols=["SOL/USDT"])


# ═══════════════════════════════════════════════════════════════════════════
# OOS Validation
# ═══════════════════════════════════════════════════════════════════════════

def run_oos_validation(
    top_params: List[dict],
    oos_csv: Path,
    symbol: str,
    base_config: "ScalpingConfig",
) -> List[dict]:
    """Re-run each top-N parameter set on the OOS CSV and compute metrics.

    Parameters
    ----------
    top_params : list[dict]
        Results from grid_search_futures(), sorted best-first.
    oos_csv : Path
        Path to the OOS-only CSV.
    symbol : str
        Trading pair name.
    base_config : ScalpingConfig
        Base configuration (defaults overridden by each param set).

    Returns
    -------
    list[dict] — enriched with ``score_oos``, ``sharpe_oos``, etc.
    """
    results: list[dict] = []
    n = len(top_params)

    for i, params in enumerate(top_params):
        config = copy.deepcopy(base_config)
        config.threshold_base = float(params["threshold_base"])
        config.tp1_percent = float(params["tp1_percent"])
        config.fixed_sl_percent = float(params["fixed_sl_percent"])
        config.kelly_fraction = float(params["kelly_fraction"])
        config.leverage = int(params.get("leverage", 1))
        config.min_confluences = int(params.get("min_confluences", 2))

        conf_str = f" Conf={config.min_confluences}" if "min_confluences" in params else ""
        logger.info(
            f"  [{i + 1}/{n}] OOS run — Th={config.threshold_base:.0f} "
            f"TP1={config.tp1_percent:.4f} SL={config.fixed_sl_percent:.4f} Kelly={config.kelly_fraction:.2f} "
            f"Lev={config.leverage}x{conf_str}"
        )

        try:
            engine = FuturesBacktestEngine(config)
            result = engine.run(oos_csv, symbol, initial_balance=100.0)
            metrics = result.metrics
            score_oos = optimizer_score_futures(metrics)

            results.append({
                **params,
                "score_oos": score_oos,
                "sharpe_oos": metrics.get("sharpe_ratio", 0.0),
                "return_oos_pct": metrics.get("total_return_pct", 0.0),
                "dd_oos_pct": metrics.get("max_drawdown_pct", 0.0),
                "trades_oos": metrics.get("total_trades", 0),
                "win_rate_oos": metrics.get("win_rate", 0.0),
                "profit_factor_oos": metrics.get("profit_factor", 0.0),
                "liquidations_oos": metrics.get("total_liquidations", 0),
            })
            logger.info(
                f"       OOS Score={score_oos:.1f} | Sharpe={metrics['sharpe_ratio']:.2f} | "
                f"Return={metrics['total_return_pct']:+.2f}% | Trades={metrics['total_trades']} | "
                f"Liq={metrics.get('total_liquidations', 0)}"
            )

        except Exception as e:
            logger.warning(f"  ⚠️  OOS run failed for combo #{i + 1}: {e}")
            results.append({
                **params,
                "score_oos": float("-inf"),
                "sharpe_oos": 0.0,
                "return_oos_pct": 0.0,
                "dd_oos_pct": 0.0,
                "trades_oos": 0,
                "win_rate_oos": 0.0,
                "profit_factor_oos": 0.0,
                "liquidations_oos": 0,
            })

    return results


# ═══════════════════════════════════════════════════════════════════════════
# Report
# ═══════════════════════════════════════════════════════════════════════════

def print_header(title: str, width: int = 80) -> None:
    print(f"\n{'═' * width}")
    print(f"  {title}")
    print(f"{'═' * width}")


def print_oos_report(
    is_results: List[dict],
    oos_results: List[dict],
    top_n: int,
) -> None:
    """Print the final IS vs OOS comparison table."""
    print_header("IS vs OOS COMPARISON — TOP {0}".format(min(top_n, len(oos_results))))

    if not oos_results:
        print("  ❌ No OOS results available.")
        return

    valid_count = 0

    for i, oos in enumerate(oos_results):
        is_score = oos.get("score", 0.0)
        oos_score = oos.get("score_oos", 0.0)
        sharpe_is = oos.get("sharpe_ratio", 0.0)
        sharpe_oos = oos.get("sharpe_oos", 0.0)
        return_oos = oos.get("return_oos_pct", 0.0)
        trades_oos = oos.get("trades_oos", 0)

        # ── Anti-overfitting flags ──
        flags: list[str] = []

        if trades_oos < 5:
            flags.append("⚠️ <5 trades OOS (non significatif)")
        else:
            if sharpe_is is not None and sharpe_oos is not None and sharpe_is > 0.01:
                drop_pct = (sharpe_is - sharpe_oos) / sharpe_is * 100
                if drop_pct > 50:
                    flags.append(f"❌❌ OVERFIT SÉVÈRE (Sharpe −{drop_pct:.0f}%)")
                elif drop_pct > 20:
                    flags.append(f"❌ OVERFIT (Sharpe −{drop_pct:.0f}%)")
                else:
                    flags.append(f"✅ ROBUSTE (Sharpe −{drop_pct:.0f}%)")

            if sharpe_oos is not None and sharpe_oos <= 0:
                flags.append("❌ Sharpe OOS ≤ 0")
            if return_oos <= 0:
                flags.append("❌ Return OOS ≤ 0%")

            if not any("❌" in f for f in flags):
                valid_count += 1

        flag_str = " | ".join(flags) if flags else "✅ OK"

        conf_str = f"  Conf={oos.get('min_confluences', '?')}" if 'min_confluences' in oos else ""
        print(f"\n  #{i + 1}  Score IS={is_score:.1f}  →  Score OOS={oos_score:.1f}")
        print(f"       Th={oos['threshold_base']:.0f}  TP1={oos['tp1_percent']:.4f}  "
              f"SL={oos['fixed_sl_percent']:.4f}  Kelly={oos['kelly_fraction']:.2f}  "
              f"Lev={oos.get('leverage', '?')}x{conf_str}")
        print(f"       IS:  Sharpe={sharpe_is:.2f}  Return={oos.get('total_return_pct', 0):+.2f}%  "
              f"DD={oos.get('max_drawdown_pct', 0):.1f}%  Trades={oos.get('trades', 0)}")
        print(f"       OOS: Sharpe={sharpe_oos:.2f}  Return={return_oos:+.2f}%  "
              f"DD={oos.get('dd_oos_pct', 0):.1f}%  Trades={trades_oos}  "
              f"Liq={oos.get('liquidations_oos', 0)}")
        print(f"       → {flag_str}")

    # Summary line
    print(f"\n{'─' * 80}")
    if valid_count == 0:
        print("  ❌ Aucune combinaison robuste trouvée — TOUS les candidats sont overfit.")
        print("     → Élargir l'espace de recherche ou revoir la stratégie.")
    else:
        print(f"  ✅ {valid_count}/{len(oos_results)} combinaisons passent les tests anti-overfitting.")
    print(f"{'─' * 80}")


def save_oos_results(oos_results: List[dict], output_path: Path) -> None:
    """Save OOS validation results to CSV."""
    if not oos_results:
        logger.warning("No OOS results to save.")
        return

    sorted_results = sorted(oos_results, key=lambda r: r.get("score_oos", float("-inf")), reverse=True)

    fieldnames = [
        "threshold_base", "tp1_percent", "fixed_sl_percent", "kelly_fraction",
        "leverage", "min_confluences",
        "score", "score_oos",
        "sharpe_ratio", "sharpe_oos",
        "total_return_pct", "return_oos_pct",
        "max_drawdown_pct", "dd_oos_pct",
        "trades", "trades_oos",
        "win_rate", "win_rate_oos",
        "profit_factor", "profit_factor_oos",
        "liquidations", "liquidations_oos",
    ]

    with open(output_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(sorted_results)

    logger.info(f"📄 OOS results saved → {output_path}")


# ═══════════════════════════════════════════════════════════════════════════
# Main
# ═══════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Icarus IS/OOS Optimizer — Grid search with anti-overfitting validation",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_optimizer_oos.py
  python run_optimizer_oos.py --symbol HYPE/USDT --days 60
  python run_optimizer_oos.py --leverage 5,10,15 --top-n 10
  python run_optimizer_oos.py --is-ratio 0.8
        """,
    )
    parser.add_argument(
        "--symbol", type=str, default=None,
        help=f"Trading pair (auto-detect from cache if omitted). Known: {KNOWN_SYMBOLS}",
    )
    parser.add_argument(
        "--days", type=int, default=DEFAULT_DAYS,
        help=f"Days of historical data (default: {DEFAULT_DAYS})",
    )
    parser.add_argument(
        "--timeframe", type=str, default="5m",
        help="Candle timeframe (default: 5m)",
    )
    parser.add_argument(
        "--is-ratio", type=float, default=DEFAULT_IS_RATIO,
        help=f"Fraction of data used for In-Sample training (default: {DEFAULT_IS_RATIO})",
    )
    parser.add_argument(
        "--leverage", type=str, default=DEFAULT_LEVERAGE,
        help=f"Comma-separated leverage values to test (default: '{DEFAULT_LEVERAGE}')",
    )
    parser.add_argument(
        "--top-n", type=int, default=DEFAULT_TOP_N,
        help=f"Number of top IS combinations to validate on OOS (default: {DEFAULT_TOP_N})",
    )
    parser.add_argument(
        "--csv", type=str, default=None,
        help="Path to CSV data file (auto-detect from cache if omitted)",
    )
    parser.add_argument(
        "--no-download", action="store_true",
        help="Skip data download even if CSV is missing",
    )
    parser.add_argument(
        "--workers", type=int, default=os.cpu_count(),
        help=f"Number of parallel workers (default: os.cpu_count() = {os.cpu_count()}). "
             "Use --workers 1 for serial mode.",
    )
    args = parser.parse_args()

    # ── Validate args ──
    if not (0.5 <= args.is_ratio <= 0.9):
        logger.error("--is-ratio must be between 0.5 and 0.9")
        sys.exit(1)
    if args.top_n < 1 or args.top_n > 50:
        logger.error("--top-n must be between 1 and 50")
        sys.exit(1)

    leverage_values = [int(x.strip()) for x in args.leverage.split(",") if x.strip()]
    if not leverage_values:
        logger.error("--leverage must contain at least one value")
        sys.exit(1)
    for lev in leverage_values:
        if lev < 1 or lev > 125:
            logger.error(f"Invalid leverage value: {lev} (must be 1-125)")
            sys.exit(1)

    # ── Find / download data ──
    csv_path = args.csv
    symbol = args.symbol
    if csv_path is None:
        csv_path, detected_sym = detect_csv(args.days, args.timeframe)
        if csv_path:
            csv_path = Path(csv_path)
            symbol = symbol or detected_sym
        elif symbol is not None:
            csv_path = ensure_data(symbol, args.days, args.timeframe)
        else:
            logger.error("No CSV found and --symbol not specified. Run scripts/download_data.py first.")
            sys.exit(1)
    else:
        csv_path = Path(args.csv)
        if not csv_path.exists():
            logger.error(f"CSV not found: {csv_path}")
            sys.exit(1)
        if symbol is None:
            # Try to guess symbol from filename
            fname = csv_path.stem
            for sym in KNOWN_SYMBOLS:
                safe = sym.replace("/", "_")
                if fname.startswith(safe):
                    symbol = sym
                    break
            if symbol is None:
                logger.error("Cannot guess symbol from filename, use --symbol")
                sys.exit(1)

    # ── If still no data, download ──
    if not csv_path.exists():
        if args.no_download:
            logger.error(f"CSV not found: {csv_path} (download skipped)")
            sys.exit(1)
        csv_path = ensure_data(symbol, args.days, args.timeframe)

    print_header(f"ICARUS IS/OOS OPTIMIZER — {symbol}")
    print(f"  Data:      {csv_path}")
    print(f"  IS Ratio:  {args.is_ratio * 100:.0f}%")
    print(f"  Leverage:  {leverage_values}")
    print(f"  Top-N:     {args.top_n}")

    # ═════════════════════════════════════════════════════════════════════
    # Phase 1: Temporal Split
    # ═════════════════════════════════════════════════════════════════════
    print_header("PHASE 1 — Temporal Split (IS / OOS)")
    t0 = time.time()

    is_csv, oos_csv, n_is, n_oos = split_csv_temporal(csv_path, args.is_ratio)

    # ═════════════════════════════════════════════════════════════════════
    # Phase 2: Grid Search on IS
    # ═════════════════════════════════════════════════════════════════════
    print_header(f"PHASE 2 — Grid Search on IS ({n_is} candles)")
    t1 = time.time()

    base_config = load_default_config()
    logger.info(f"Grid search space: threshold=[60-75], TP1=[0.5%-1.0%], SL=[0.3%-0.6%] (indep.), Kelly=[0.10-0.20], Leverage={leverage_values}")
    logger.info(f"Estimated combinations: {4 * 4 * 4 * 3 * len(leverage_values) * 2}")

    if args.workers > 1:
        is_results = grid_search_futures_parallel(
            csv_path=is_csv,
            symbol=symbol,
            base_config=base_config,
            leverage_range=leverage_values,
            max_workers=args.workers,
        )
    else:
        is_results = grid_search_futures(
            csv_path=is_csv,
            symbol=symbol,
            base_config=base_config,
            leverage_range=leverage_values,
        )

    t2 = time.time()
    logger.info(f"Phase 2 done in {t2 - t1:.0f}s — {len(is_results)} combinations tested")

    if not is_results:
        logger.error("No IS results produced — check your data and config.")
        sys.exit(1)

    # Sort by score IS (descending) and take top-N
    is_sorted = sorted(is_results, key=lambda r: r["score"], reverse=True)
    top_is = is_sorted[: args.top_n]

    print(f"\n  Top-{args.top_n} IS combinations:")
    for i, r in enumerate(top_is):
        print(
            f"  #{i + 1}  Score={r['score']:.1f}  "
            f"Th={r['threshold_base']:.0f}  TP1={r['tp1_percent']:.4f}  "
            f"SL={r['fixed_sl_percent']:.4f}  Kelly={r['kelly_fraction']:.2f}  "
            f"Lev={r.get('leverage', '?')}x  "
            f"Return={r['total_return_pct']:+.2f}%  Sharpe={r['sharpe_ratio']:.2f}"
        )

    # ═════════════════════════════════════════════════════════════════════
    # Phase 3: OOS Validation
    # ═════════════════════════════════════════════════════════════════════
    print_header(f"PHASE 3 — OOS Validation ({n_oos} candles)")
    t3 = time.time()

    if args.workers > 1:
        oos_results = run_oos_validation_parallel(
            top_is, oos_csv, symbol, base_config, max_workers=args.workers
        )
    else:
        oos_results = run_oos_validation(top_is, oos_csv, symbol, base_config)

    t4 = time.time()
    logger.info(f"Phase 3 done in {t4 - t3:.0f}s")

    # ═════════════════════════════════════════════════════════════════════
    # Phase 4: Report
    # ═════════════════════════════════════════════════════════════════════
    print_oos_report(is_results, oos_results, args.top_n)
    save_oos_results(oos_results, OUTPUT_CSV)

    total_elapsed = time.time() - t0
    print(f"\n⏱️  Total elapsed: {total_elapsed:.0f}s ({total_elapsed / 60:.1f} min)")
    print(f"{'═' * 80}\n")

    # ── Cleanup temp files? Keep them for inspection ──
    logger.info(f"IS  CSV kept at: {is_csv}")
    logger.info(f"OOS CSV kept at: {oos_csv}")


if __name__ == "__main__":
    main()