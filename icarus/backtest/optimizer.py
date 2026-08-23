#!/usr/bin/env python3
"""icarus.backtest.optimizer — Grid search for BacktestEngine (Spot + Futures).

Grid search on the most sensitive parameters:
  Spot:
    1. threshold_base   (55-80)
    2. tp1_percent      (0.003-0.010)
    3. kelly_fraction   (0.10-0.30)

  Futures (--futures flag):
    4. leverage         (1-20)

Scoring function:
  score = 0.4 * return_pct + 0.3 * sharpe_ratio * 5.0 - 0.3 * max_drawdown_pct
  Bonus: trade_count >= 20 (liquidations penalized in futures mode)

Usage:
    python -m icarus.backtest.optimizer                    # Spot
    python -m icarus.backtest.optimizer --futures          # Futures
    python -m icarus.backtest.optimizer --futures --leverage 5,10,15

═══════════════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import copy
import csv
import logging
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

import argparse

from icarus.backtest.engine import BacktestEngine
from icarus.backtest.futures_engine import FuturesBacktestEngine
from icarus.config.models import ScalpingConfig

logger = logging.getLogger(__name__)

# ── Search space ────────────────────────────────────────────────────────
THRESHOLD_RANGE = [60, 65, 70, 75]              # 4 values
TP1_RANGE = [0.005, 0.006, 0.008, 0.010]       # 4 values
FIXED_SL_RANGE = [0.003, 0.004, 0.005, 0.006]  # 4 values (SL indépendant du TP1)
KELLY_RANGE = [0.10, 0.15, 0.20]                # 3 values
LEVERAGE_RANGE = [1, 2, 3, 5]                   # 4 values
MIN_CONFLUENCES_RANGE = [2, 3]                  # 2 values
# Total max: 4*4*4*3*4*2 = 1536, minus invalid SL≥TP1 → ~1152 combos

# ── Cache & output dirs ──────────────────────────────────────────────────
CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "icarus" / "cache"
OUTPUT_CSV = Path(__file__).resolve().parent / "optimizer_results.csv"
OUTPUT_CSV_FUTURES = Path(__file__).resolve().parent / "optimizer_results_futures.csv"


def optimizer_score(metrics: dict, *, is_futures: bool = False) -> float:
    """Composite score: higher is better.

    Futures mode penalizes liquidations heavily.
    """
    return_pct = metrics.get("total_return_pct", 0.0)
    sharpe = metrics.get("sharpe_ratio", 0.0)
    drawdown = abs(metrics.get("max_drawdown_pct", 0.0))

    # Trade count bonus
    n_trades = metrics.get("total_trades", 0)
    trade_bonus = min(1.0, n_trades / 20.0)

    # Liquidation penalty (futures only)
    liq_penalty = 1.0
    if is_futures:
        liquidations = metrics.get("total_liquidations", 0)
        liq_penalty = max(0.3, 1.0 - liquidations * 0.35)  # -0.35 per liquidation

    score = (0.4 * return_pct + 0.3 * sharpe * 5.0 - 0.3 * drawdown) * trade_bonus * liq_penalty
    return round(score, 2)


def optimizer_score_futures(metrics: dict) -> float:
    """Score for futures backtests (includes liquidation penalty)."""
    return optimizer_score(metrics, is_futures=True)


def load_default_config() -> ScalpingConfig:
    """Load default config from config.yaml or build a fallback."""
    try:
        from icarus.config.loader import load_config

        cfg = load_config("config.yaml")
        return cfg.scalping
    except Exception:
        logger.warning("config.yaml not found, using default config")
        return ScalpingConfig(
            symbols=["SOL/USDT"],
            execution_loop_seconds=0,
            tp1_percent=0.006,
            tp2_percent=0.010,
            fixed_sl_percent=0.004,
            tp1_fraction=0.6,
            trailing_callback=0.003,
            trailing_activation=0.5,
            entry_timeout_seconds=15,
            rsi_oversold=35,
            rsi_overbought=65,
            volume_surge_threshold=1.8,
            threshold_base=65.0,
            min_atr_percent=0.0015,
            max_atr_percent=0.010,
            spread_max_percent=0.0005,
            risk_per_trade=0.0025,
            max_daily_loss_percent=0.02,
            max_positions=1,
            kelly_fraction=0.15,
            cooldown_seconds=180,
            fee_maker=0.0002,
            fee_taker=0.0004,
            leverage=5,
        )


def grid_search_spot(
    csv_path: Path,
    symbol: str,
    base_config: ScalpingConfig,
) -> List[dict]:
    """Grid search for Spot mode: threshold_base, tp1, kelly_fraction."""
    results: list[dict] = []
    total = len(THRESHOLD_RANGE) * len(TP1_RANGE) * len(KELLY_RANGE)
    count = 0

    logger.info(f"🔍 Spot Grid Search — {total} combinations on {symbol}")
    logger.info(f"   CSV: {csv_path.name}")
    t_start = time.time()

    for threshold in THRESHOLD_RANGE:
        for tp1 in TP1_RANGE:
            for kelly in KELLY_RANGE:
                count += 1

                config = copy.deepcopy(base_config)
                config.threshold_base = float(threshold)
                config.tp1_percent = tp1
                config.kelly_fraction = kelly
                config.leverage = 1  # Spot = no leverage
                config.fixed_sl_percent = round(tp1 / 1.5, 4)

                try:
                    engine = BacktestEngine(config)
                    result = engine.run(csv_path, symbol, initial_balance=100.0)
                    metrics = result.metrics
                    score = optimizer_score(metrics)

                    result_row = {
                        "threshold_base": threshold,
                        "tp1_percent": tp1,
                        "fixed_sl_percent": config.fixed_sl_percent,
                        "kelly_fraction": kelly,
                        "score": score,
                        "trades": metrics["total_trades"],
                        "win_rate": metrics["win_rate"],
                        "total_return_pct": metrics["total_return_pct"],
                        "sharpe_ratio": metrics["sharpe_ratio"],
                        "max_drawdown_pct": metrics["max_drawdown_pct"],
                        "expectancy_usd": metrics["expectancy_usd"],
                        "profit_factor": metrics["profit_factor"],
                        "final_balance": metrics["final_balance"],
                    }
                    results.append(result_row)

                    pct_done = count / total * 100
                    elapsed = time.time() - t_start
                    eta = (elapsed / count) * (total - count) if count > 0 else 0

                    if count % 20 == 0 or count == 1:
                        logger.info(
                            f"   [{count:3d}/{total}] {pct_done:4.0f}% | "
                            f"Th={threshold} TP1={tp1:.4f} Kelly={kelly:.2f} "
                            f"→ Score={score:.1f} | ETA={eta:.0f}s"
                        )

                except Exception as e:
                    logger.warning(f"   ⚠️  Failed Th={threshold} TP1={tp1}: {e}")

    elapsed = time.time() - t_start
    logger.info(f"   ✅ Done in {elapsed:.0f}s ({count}/{total} runs)")

    return results


def grid_search_futures(
    csv_path: Path,
    symbol: str,
    base_config: ScalpingConfig,
    leverage_range: Optional[List[int]] = None,
) -> List[dict]:
    """Grid search for Futures mode: threshold_base, tp1, fixed_sl, kelly, leverage, min_confluences.

    fixed_sl_percent is now INDEPENDENT from tp1 (no longer derived as tp1/1.5).
    """
    if leverage_range is None:
        leverage_range = LEVERAGE_RANGE

    results: list[dict] = []
    total = (
        len(THRESHOLD_RANGE) * len(TP1_RANGE) * len(FIXED_SL_RANGE)
        * len(KELLY_RANGE) * len(leverage_range) * len(MIN_CONFLUENCES_RANGE)
    )
    count = 0

    logger.info(f"🔍 Futures Grid Search — {total} combinations on {symbol}")
    logger.info(f"   CSV: {csv_path.name} | Leverage: {leverage_range} | MinConfluences: {MIN_CONFLUENCES_RANGE}")
    logger.info(f"   SL range: {FIXED_SL_RANGE} (independent from TP1)")
    t_start = time.time()

    for threshold in THRESHOLD_RANGE:
        for tp1 in TP1_RANGE:
            for fixed_sl in FIXED_SL_RANGE:
                # Skip invalid combos: SL must be < TP1 and SL > 0
                if fixed_sl >= tp1:
                    count += len(KELLY_RANGE) * len(leverage_range) * len(MIN_CONFLUENCES_RANGE)
                    continue
                for kelly in KELLY_RANGE:
                    for lev in leverage_range:
                        for min_conf in MIN_CONFLUENCES_RANGE:
                            count += 1

                            config = copy.deepcopy(base_config)
                            config.threshold_base = float(threshold)
                            config.tp1_percent = tp1
                            config.fixed_sl_percent = fixed_sl
                            config.kelly_fraction = kelly
                            config.leverage = lev
                            config.min_confluences = min_conf

                        try:
                            engine = FuturesBacktestEngine(config)
                            result = engine.run(csv_path, symbol, initial_balance=100.0)
                            metrics = result.metrics
                            score = optimizer_score_futures(metrics)

                            result_row = {
                                "threshold_base": threshold,
                                "tp1_percent": tp1,
                                "fixed_sl_percent": config.fixed_sl_percent,
                                "kelly_fraction": kelly,
                                "leverage": lev,
                                "min_confluences": min_conf,
                                "score": score,
                                "trades": metrics["total_trades"],
                                "liquidations": metrics.get("total_liquidations", 0),
                                "win_rate": metrics["win_rate"],
                                "total_return_pct": metrics["total_return_pct"],
                                "sharpe_ratio": metrics["sharpe_ratio"],
                                "max_drawdown_pct": metrics["max_drawdown_pct"],
                                "expectancy_usd": metrics["expectancy_usd"],
                                "profit_factor": metrics["profit_factor"],
                                "final_balance": metrics["final_balance"],
                            }
                            results.append(result_row)

                            pct_done = count / total * 100
                            elapsed = time.time() - t_start
                            eta = (elapsed / count) * (total - count) if count > 0 else 0

                            if count % 50 == 0 or count == 1:
                                logger.info(
                                    f"   [{count:4d}/{total}] {pct_done:4.0f}% | "
                                    f"Th={threshold} TP1={tp1:.4f} SL={fixed_sl:.4f} Kelly={kelly:.2f} Lev={lev}x "
                                    f"Conf={min_conf} → Score={score:.1f} | ETA={eta:.0f}s"
                                )

                        except Exception as e:
                            logger.warning(
                                f"   ⚠️  Failed Th={threshold} TP1={tp1} Lev={lev}x Conf={min_conf}: {e}"
                            )

    elapsed = time.time() - t_start
    logger.info(f"   ✅ Done in {elapsed:.0f}s ({count}/{total} runs)")

    return results


def save_results(results: List[dict], output_path: Path, *, is_futures: bool = False):
    """Save results to CSV sorted by score."""
    if not results:
        logger.warning("No results to save.")
        return

    sorted_results = sorted(results, key=lambda r: r["score"], reverse=True)

    fieldnames = list(sorted_results[0].keys())
    with open(output_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(sorted_results)

    logger.info(f"📄 Results saved to {output_path}")

    # Display top 5
    mode = "FUTURES" if is_futures else "LEGACY"
    print("\n" + "=" * 80)
    print(f"🏆 TOP 5 — BEST PARAMS ({mode})")
    print("=" * 80)
    for i, r in enumerate(sorted_results[:5], 1):
        lev_str = f"  Lev={r.get('leverage', '?')}x" if is_futures else ""
        liq_str = f"  Liq={r.get('liquidations', '?')}" if is_futures else ""
        conf_str = f"  Conf={r.get('min_confluences', '?')}" if is_futures and 'min_confluences' in r else ""
        print(
            f"  #{i}  Score={r['score']:>6.1f}  "
            f"Th={r['threshold_base']}  TP1={r['tp1_percent']:.4f}  "
            f"SL={r['fixed_sl_percent']:.4f}  Kelly={r['kelly_fraction']:.2f}"
            f"{lev_str}{conf_str}  "
            f"Return={r['total_return_pct']:>+5.1f}%  "
            f"Sharpe={r['sharpe_ratio']:.2f}  DD={r['max_drawdown_pct']:.1f}%  "
            f"Trades={r['trades']}{liq_str}"
        )
    print("=" * 80)


def detect_csv() -> tuple[Optional[Path], Optional[str]]:
    """Detect available CSV in cache dir."""
    for sym, fname in [
        ("SOL/USDT", "SOL_USDT_1m_30d.csv"),
        ("HYPE/USDT", "HYPE_USDT_1m_30d.csv"),
        ("DOGE/USDT", "DOGE_USDT_1m_30d.csv"),
    ]:
        candidate = CACHE_DIR / fname
        if candidate.exists():
            return candidate, sym
    return None, None


# ═══════════════════════════════════════════════════════════════════════════════
# Parallel workers (top‑level so multiprocessing can pickle them)
# ═══════════════════════════════════════════════════════════════════════════════


def _run_single_futures_backtest(args: tuple) -> dict:
    """Worker function for parallel futures grid search.

    Parameters
    ----------
    args : tuple
        (csv_path_str, symbol, threshold, tp1, fixed_sl, kelly, leverage, min_confluences, base_config_dict)

    Returns
    -------
    dict — result row with score, metrics, and params.
    """
    (csv_path_str, symbol, threshold, tp1, fixed_sl, kelly, lev, min_conf, base_config_dict) = args

    # Suppress noisy logs inside workers
    for _name in ("icarus.signal.engine", "icarus.signal.indicators", "icarus.signal.scoring"):
        logging.getLogger(_name).setLevel(logging.WARNING)

    config = ScalpingConfig(**base_config_dict)
    config.threshold_base = float(threshold)
    config.tp1_percent = tp1
    config.fixed_sl_percent = fixed_sl  # indépendant du TP1
    config.kelly_fraction = kelly
    config.leverage = lev
    config.min_confluences = min_conf

    try:
        engine = FuturesBacktestEngine(config)
        result = engine.run(Path(csv_path_str), symbol, initial_balance=100.0)
        metrics = result.metrics
        score = optimizer_score_futures(metrics)

        return {
            "threshold_base": threshold,
            "tp1_percent": tp1,
            "fixed_sl_percent": config.fixed_sl_percent,
            "kelly_fraction": kelly,
            "leverage": lev,
            "min_confluences": min_conf,
            "score": score,
            "trades": metrics["total_trades"],
            "liquidations": metrics.get("total_liquidations", 0),
            "win_rate": metrics["win_rate"],
            "total_return_pct": metrics["total_return_pct"],
            "sharpe_ratio": metrics["sharpe_ratio"],
            "max_drawdown_pct": metrics["max_drawdown_pct"],
            "expectancy_usd": metrics["expectancy_usd"],
            "profit_factor": metrics["profit_factor"],
            "final_balance": metrics["final_balance"],
        }
    except Exception as e:
        logger.warning(f"   ⚠️  Failed Th={threshold} TP1={tp1} SL={fixed_sl} Lev={lev}x Conf={min_conf}: {e}")
        return {
            "threshold_base": threshold,
            "tp1_percent": tp1,
            "fixed_sl_percent": fixed_sl,
            "kelly_fraction": kelly,
            "leverage": lev,
            "min_confluences": min_conf,
            "score": float("-inf"),
            "trades": 0,
            "liquidations": 0,
            "win_rate": 0.0,
            "total_return_pct": 0.0,
            "sharpe_ratio": 0.0,
            "max_drawdown_pct": 0.0,
            "expectancy_usd": 0.0,
            "profit_factor": 0.0,
            "final_balance": 0.0,
        }


def _run_single_oos_backtest(args: tuple) -> dict:
    """Worker function for parallel OOS validation.

    Parameters
    ----------
    args : tuple
        (csv_path_str, symbol, params_dict, base_config_dict)

    Returns
    -------
    dict — enriched with ``score_oos``, ``sharpe_oos``, etc.
    """
    (csv_path_str, symbol, params, base_config_dict) = args

    for _name in ("icarus.signal.engine", "icarus.signal.indicators", "icarus.signal.scoring"):
        logging.getLogger(_name).setLevel(logging.WARNING)

    config = ScalpingConfig(**base_config_dict)
    config.threshold_base = float(params["threshold_base"])
    config.tp1_percent = float(params["tp1_percent"])
    config.fixed_sl_percent = float(params["fixed_sl_percent"])
    config.kelly_fraction = float(params["kelly_fraction"])
    config.leverage = int(params.get("leverage", 1))
    config.min_confluences = int(params.get("min_confluences", 2))

    try:
        engine = FuturesBacktestEngine(config)
        result = engine.run(Path(csv_path_str), symbol, initial_balance=100.0)
        metrics = result.metrics
        score_oos = optimizer_score_futures(metrics)

        return {
            **params,
            "score_oos": score_oos,
            "sharpe_oos": metrics.get("sharpe_ratio", 0.0),
            "return_oos_pct": metrics.get("total_return_pct", 0.0),
            "dd_oos_pct": metrics.get("max_drawdown_pct", 0.0),
            "trades_oos": metrics.get("total_trades", 0),
            "win_rate_oos": metrics.get("win_rate", 0.0),
            "profit_factor_oos": metrics.get("profit_factor", 0.0),
            "liquidations_oos": metrics.get("total_liquidations", 0),
        }
    except Exception as e:
        logger.warning(f"   ⚠️  OOS run failed: {e}")
        return {
            **params,
            "score_oos": float("-inf"),
            "sharpe_oos": 0.0,
            "return_oos_pct": 0.0,
            "dd_oos_pct": 0.0,
            "trades_oos": 0,
            "win_rate_oos": 0.0,
            "profit_factor_oos": 0.0,
            "liquidations_oos": 0,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# Parallel grid search (public API)
# ═══════════════════════════════════════════════════════════════════════════════


def grid_search_futures_parallel(
    csv_path: Path,
    symbol: str,
    base_config: ScalpingConfig,
    leverage_range: Optional[List[int]] = None,
    max_workers: Optional[int] = None,
) -> List[dict]:
    """Grid search for Futures mode — parallelized across all combinations.

    Each combination runs in its own process via ``ProcessPoolExecutor``.

    Parameters
    ----------
    csv_path : Path
        Path to the CSV data file.
    symbol : str
        Trading pair (e.g. "SOL/USDT").
    base_config : ScalpingConfig
        Base configuration (defaults are overridden per combination).
    leverage_range : list[int] | None
        Leverage values to sweep.  Defaults to [1, 2, 3, 5, 10, 20].
    max_workers : int | None
        Number of parallel workers.  Defaults to ``os.cpu_count()``.

    Returns
    -------
    list[dict] — one result row per combination, unsorted.
    """
    if leverage_range is None:
        leverage_range = LEVERAGE_RANGE
    if max_workers is None:
        max_workers = os.cpu_count() or 4

    total = (
        len(THRESHOLD_RANGE) * len(TP1_RANGE) * len(FIXED_SL_RANGE)
        * len(KELLY_RANGE) * len(leverage_range) * len(MIN_CONFLUENCES_RANGE)
    )

    logger.info(f"🔍 Futures Grid Search (parallel) — {total} combinations on {symbol}")
    logger.info(f"   CSV: {csv_path.name} | Leverage: {leverage_range} | MinConfluences: {MIN_CONFLUENCES_RANGE} | Workers: {max_workers}")
    logger.info(f"   SL range: {FIXED_SL_RANGE} (independent from TP1)")
    t_start = time.time()

    # Serialize config once
    base_config_dict = _config_to_dict(base_config)
    csv_path_str = str(csv_path.resolve())

    # Build all combinations (skip invalid SL >= TP1)
    combinations = []
    for th in THRESHOLD_RANGE:
        for tp1 in TP1_RANGE:
            for fixed_sl in FIXED_SL_RANGE:
                if fixed_sl >= tp1:
                    continue  # SL must be tighter than TP1
                for kelly in KELLY_RANGE:
                    for lev in leverage_range:
                        for min_conf in MIN_CONFLUENCES_RANGE:
                            combinations.append(
                                (csv_path_str, symbol, th, tp1, fixed_sl, kelly, lev, min_conf, base_config_dict)
                            )

    total = len(combinations)
    logger.info(f"   Valid combinations: {total}")

    results: list[dict] = []
    failed = 0

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run_single_futures_backtest, c): c for c in combinations}
        done_count = 0

        for future in as_completed(futures):
            done_count += 1
            try:
                row = future.result()
                results.append(row)
            except Exception as e:
                logger.warning(f"   ⚠️  Worker crashed: {e}")
                failed += 1

            # Log progress periodically
            if done_count % 50 == 0 or done_count == 1:
                pct_done = done_count / total * 100
                elapsed = time.time() - t_start
                eta = (elapsed / done_count) * (total - done_count) if done_count > 0 else 0
                logger.info(
                    f"   [{done_count:4d}/{total}] {pct_done:4.0f}% | "
                    f"ETA={eta:.0f}s | {failed} errors"
                )

    elapsed = time.time() - t_start
    logger.info(f"   ✅ Done in {elapsed:.0f}s ({done_count}/{total} runs, {failed} failures)")

    return results


def run_oos_validation_parallel(
    top_params: List[dict],
    oos_csv: Path,
    symbol: str,
    base_config: "ScalpingConfig",
    max_workers: Optional[int] = None,
) -> List[dict]:
    """Re-run each top-N parameter set on the OOS CSV — parallelized.

    Parameters
    ----------
    top_params : list[dict]
        Results from grid search, sorted best-first.
    oos_csv : Path
        Path to the OOS-only CSV.
    symbol : str
        Trading pair name.
    base_config : ScalpingConfig
        Base configuration (defaults overridden by each param set).
    max_workers : int | None
        Number of parallel workers.  Defaults to ``os.cpu_count()``.

    Returns
    -------
    list[dict] — enriched with ``score_oos``, ``sharpe_oos``, etc.
    """
    if max_workers is None:
        max_workers = os.cpu_count() or 4

    n = len(top_params)
    base_config_dict = _config_to_dict(base_config)
    csv_path_str = str(oos_csv.resolve())

    logger.info(f"🔍 OOS Validation (parallel) — {n} combinations | Workers: {max_workers}")

    combinations = [
        (csv_path_str, symbol, params, base_config_dict)
        for params in top_params
    ]

    results: list[dict] = []

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run_single_oos_backtest, c): c for c in combinations}
        done_count = 0

        for future in as_completed(futures):
            done_count += 1
            try:
                row = future.result()
                results.append(row)
            except Exception as e:
                logger.warning(f"   ⚠️  OOS worker crashed: {e}")

            if done_count % 5 == 0 or done_count == 1:
                logger.info(f"   [{done_count:2d}/{n}] OOS runs completed")

    return results


def _config_to_dict(config: ScalpingConfig) -> dict:
    """Serialize a ScalpingConfig to a plain dict for multiprocessing pickling."""
    return {
        "symbols": config.symbols,
        "execution_loop_seconds": config.execution_loop_seconds,
        "tp1_percent": config.tp1_percent,
        "tp2_percent": config.tp2_percent,
        "fixed_sl_percent": config.fixed_sl_percent,
        "tp1_fraction": config.tp1_fraction,
        "trailing_callback": config.trailing_callback,
        "trailing_activation": config.trailing_activation,
        "entry_timeout_seconds": config.entry_timeout_seconds,
        "rsi_oversold": config.rsi_oversold,
        "rsi_overbought": config.rsi_overbought,
        "volume_surge_threshold": config.volume_surge_threshold,
        "threshold_base": config.threshold_base,
        "min_atr_percent": config.min_atr_percent,
        "max_atr_percent": config.max_atr_percent,
        "spread_max_percent": config.spread_max_percent,
        "risk_per_trade": config.risk_per_trade,
        "max_daily_loss_percent": config.max_daily_loss_percent,
        "max_positions": config.max_positions,
        "kelly_fraction": config.kelly_fraction,
        "cooldown_seconds": config.cooldown_seconds,
        "fee_maker": config.fee_maker,
        "fee_taker": config.fee_taker,
        "leverage": config.leverage,
        "margin_mode": config.margin_mode,
        "hedge_mode": config.hedge_mode,
        "min_confluences": config.min_confluences,
    }


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Icarus Backtest Optimizer — Grid search for Spot and Futures modes"
    )
    parser.add_argument(
        "--futures", action="store_true",
        help="Run in Futures mode (includes leverage sweep)",
    )
    parser.add_argument(
        "--leverage", type=str, default=None,
        help="Comma-separated leverage values to test (e.g. '2,5,10'). Default: 1,2,3,5,10,20",
    )
    parser.add_argument(
        "--csv", type=str, default=None,
        help="Path to CSV data file (auto-detect from cache if omitted)",
    )
    parser.add_argument(
        "--symbol", type=str, default=None,
        help="Symbol name e.g. SOL/USDT (auto-detect if omitted)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    # Detect CSV
    csv_path = args.csv
    symbol = args.symbol
    if csv_path is None:
        csv_path, symbol = detect_csv()
        csv_path = Path(csv_path) if csv_path else None

    if csv_path is None:
        logger.error(
            "No CSV found in icarus/cache/. Run first:\n"
            "   python scripts/download_data.py"
        )
        sys.exit(1)

    is_futures = args.futures

    logger.info(f"📊 Optimization on {symbol} ({csv_path.name}) | Mode: {'Futures' if is_futures else 'Spot'}")

    base_config = load_default_config()

    if is_futures:
        # Parse custom leverage range if provided
        lev_range = None
        if args.leverage:
            lev_range = [int(x.strip()) for x in args.leverage.split(",") if x.strip()]
            logger.info(f"   Custom leverage range: {lev_range}")
        results = grid_search_futures(csv_path, symbol, base_config, lev_range)
        save_results(results, OUTPUT_CSV_FUTURES, is_futures=True)
    else:
        results = grid_search_spot(csv_path, symbol, base_config)
        save_results(results, OUTPUT_CSV)


if __name__ == "__main__":
    main()