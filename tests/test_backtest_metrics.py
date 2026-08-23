"""Tests unitaires pour icarus.backtest.metrics — compute_metrics."""

import pytest

from icarus.backtest.metrics import compute_metrics


def test_compute_metrics_without_losses_handles_zero_division() -> None:
    trades = [
        {"pnl_usd": 1.25, "is_winner": True, "entry_time": 1_000}
    ]
    metrics = compute_metrics(trades, initial_balance=100.0)

    assert metrics["total_trades"] == 1
    assert metrics["wins"] == 1
    assert metrics["losses"] == 0
    assert metrics["win_rate"] == 100.0
    assert metrics["final_balance"] == 101.25
    assert metrics["kelly_optimal"] >= 0.0


def test_empty_trades_returns_zero_metrics():
    metrics = compute_metrics([], initial_balance=100.0)
    assert metrics["total_trades"] == 0
    assert metrics["total_return_pct"] == 0.0
    assert metrics["final_balance"] == 100.0


def test_all_losses():
    trades = [
        {"pnl_usd": -0.5, "is_winner": False, "entry_time": 1_000},
        {"pnl_usd": -0.3, "is_winner": False, "entry_time": 2_000},
        {"pnl_usd": -0.7, "is_winner": False, "entry_time": 3_000},
    ]
    metrics = compute_metrics(trades, initial_balance=100.0)
    assert metrics["win_rate"] == 0.0
    assert metrics["total_return_pct"] == -1.5
    assert metrics["profit_factor"] == 0.0
    assert metrics["final_balance"] == 98.5


def test_mixed_trades():
    trades = [
        {"pnl_usd": 1.0, "is_winner": True, "entry_time": 1_000},
        {"pnl_usd": -0.5, "is_winner": False, "entry_time": 2_000},
        {"pnl_usd": 0.8, "is_winner": True, "entry_time": 3_000},
        {"pnl_usd": -0.3, "is_winner": False, "entry_time": 4_000},
        {"pnl_usd": 1.2, "is_winner": True, "entry_time": 5_000},
    ]
    metrics = compute_metrics(trades, initial_balance=100.0)
    assert metrics["total_trades"] == 5
    assert metrics["wins"] == 3
    assert metrics["losses"] == 2
    assert metrics["win_rate"] == 60.0
    assert metrics["total_return_pct"] == 2.2
    assert metrics["final_balance"] == 102.2
    assert metrics["profit_factor"] > 1.0


def test_max_drawdown():
    trades = [
        {"pnl_usd": 1.0, "is_winner": True, "entry_time": 1_000},
        {"pnl_usd": -3.0, "is_winner": False, "entry_time": 2_000},  # -2 from peak
        {"pnl_usd": -2.0, "is_winner": False, "entry_time": 3_000},  # -4 from peak
        {"pnl_usd": 5.0, "is_winner": True, "entry_time": 4_000},
    ]
    metrics = compute_metrics(trades, initial_balance=100.0)
    # max_drawdown_pct is negative (drawdown from peak), abs should be > 0
    assert abs(metrics["max_drawdown_pct"]) > 0.0
    assert metrics["max_drawdown_pct"] < 10.0  # should be ~4%


def test_sharpe_positive_for_profitable():
    trades = []
    for i in range(20):
        trades.append({"pnl_usd": 0.5, "is_winner": True, "entry_time": float(i * 3600)})
    metrics = compute_metrics(trades, initial_balance=100.0)
    assert metrics["sharpe_ratio"] > 0.0


def test_consecutive_stats():
    trades = [
        {"pnl_usd": 1.0, "is_winner": True, "entry_time": 1_000},
        {"pnl_usd": 1.0, "is_winner": True, "entry_time": 2_000},
        {"pnl_usd": 1.0, "is_winner": True, "entry_time": 3_000},
        {"pnl_usd": -1.0, "is_winner": False, "entry_time": 4_000},
        {"pnl_usd": -1.0, "is_winner": False, "entry_time": 5_000},
    ]
    metrics = compute_metrics(trades, initial_balance=100.0)
    assert metrics["max_consec_wins"] == 3
    assert metrics["max_consec_losses"] == 2

