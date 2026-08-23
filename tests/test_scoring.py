"""Tests unitaires pour icarus.signal.scoring — fonctions pures."""

import time

import pytest

from icarus.core.types import (
    Direction,
    IndicatorSuite,
    MarketRegime,
    MicroStructure,
    TradeAction,
)
from icarus.signal.scoring import (
    score_long,
    score_short,
    adaptive_threshold,
    calculate_levels,
    count_confluences,
    safety_filters_ok,
    build_signal,
    MAX_SCORE,
)


# ── Helpers ─────────────────────────────────────────────────────────────

def _make_indicators(**overrides) -> IndicatorSuite:
    """Build an IndicatorSuite with sensible defaults."""
    defaults = {
        "rsi": 50.0,
        "percent_b": 0.5,
        "atr": 1.0,
        "atr_percent": 0.003,
        "volume_surge": 1.0,
        "choppiness": 30.0,
        "engulfing": 0,
        "engulfing_quality": 0.0,
        "rsi_long_score": 0.0,
        "rsi_short_score": 0.0,
        "bollinger_long_score": 0.0,
        "bollinger_short_score": 0.0,
        "volume_surge_quality": 0.0,
        "ready": True,
        "regime": MarketRegime.TREND_UP,
        "ranging_score": 0.3,
    }
    defaults.update(overrides)
    return IndicatorSuite(**defaults)


def _make_micro(**overrides) -> MicroStructure:
    defaults = {
        "bid_price": 99.98,
        "ask_price": 100.02,
        "bid_volume": 500.0,
        "ask_volume": 500.0,
        "mid_price": 100.0,
        "spread": 0.0004,
        "imbalance": 0.5,
        "last_update": time.time(),
    }
    defaults.update(overrides)
    return MicroStructure(**defaults)


# ═══════════════════════════════════════════════════════════════════════════
# score_long / score_short
# ═══════════════════════════════════════════════════════════════════════════

def test_score_long_no_signals_returns_near_zero():
    ind = _make_indicators()
    micro = _make_micro()
    s = score_long(ind, micro)
    # With choppiness=30 (< 38.2), trend_confirmation adds 10 points
    assert s <= 15.0


def test_score_long_strong_bullish():
    ind = _make_indicators(
        rsi_long_score=1.0,
        bollinger_long_score=1.0,
        engulfing=1,
        engulfing_quality=1.0,
        volume_surge_quality=1.0,
        choppiness=30.0,
    )
    micro = _make_micro(imbalance=0.7)
    s = score_long(ind, micro)
    # RSI(0.25*100) + BB(0.30*100) + Engulf(0.20*100) + Vol(0.15*100) + Trend(0.10*100) + imbal(5) = 105 → capped at 100
    assert s == MAX_SCORE


def test_score_short_strong_bearish():
    ind = _make_indicators(
        rsi_short_score=1.0,
        bollinger_short_score=1.0,
        engulfing=-1,
        engulfing_quality=1.0,
        volume_surge_quality=1.0,
        choppiness=30.0,
    )
    micro = _make_micro(imbalance=0.3)
    s = score_short(ind, micro)
    assert s == MAX_SCORE


# ═══════════════════════════════════════════════════════════════════════════
# adaptive_threshold
# ═══════════════════════════════════════════════════════════════════════════

def test_adaptive_threshold_low_atr_lowers_threshold():
    assert adaptive_threshold(0.001, 65.0) == 60.0


def test_adaptive_threshold_high_atr_raises_threshold():
    assert adaptive_threshold(0.008, 65.0) == 70.0


def test_adaptive_threshold_normal_atr_unchanged():
    assert adaptive_threshold(0.004, 65.0) == 65.0


# ═══════════════════════════════════════════════════════════════════════════
# calculate_levels
# ═══════════════════════════════════════════════════════════════════════════

def test_calculate_levels_long():
    levels = calculate_levels(100.0, Direction.LONG, 0.004, 0.006, 0.010, 0.003)
    assert levels["entry"] < 100.0  # entry below mid
    assert levels["sl"] < levels["entry"]  # SL below entry
    assert levels["tp1"] > levels["entry"]  # TP above entry
    assert levels["tp2"] > levels["tp1"]  # TP2 above TP1


def test_calculate_levels_short():
    levels = calculate_levels(100.0, Direction.SHORT, 0.004, 0.006, 0.010, 0.003)
    assert levels["entry"] > 100.0  # entry above mid
    assert levels["sl"] > levels["entry"]  # SL above entry
    assert levels["tp1"] < levels["entry"]  # TP below entry
    assert levels["tp2"] < levels["tp1"]  # TP2 below TP1


# ═══════════════════════════════════════════════════════════════════════════
# count_confluences
# ═══════════════════════════════════════════════════════════════════════════

def test_count_confluences_all_aligned():
    ind = _make_indicators(
        rsi_long_score=0.8,
        bollinger_long_score=0.8,
        engulfing=1,
        volume_surge_quality=0.8,
        choppiness=30.0,
    )
    assert count_confluences(ind, Direction.LONG) == 5


def test_count_confluences_none_aligned():
    ind = _make_indicators(choppiness=70.0)
    assert count_confluences(ind, Direction.LONG) == 0


def test_count_confluences_short():
    ind = _make_indicators(
        rsi_short_score=0.8,
        bollinger_short_score=0.8,
        engulfing=-1,
        volume_surge_quality=0.0,
        choppiness=70.0,
    )
    assert count_confluences(ind, Direction.SHORT) == 3


# ═══════════════════════════════════════════════════════════════════════════
# safety_filters_ok
# ═══════════════════════════════════════════════════════════════════════════

def test_safety_filters_pass():
    ind = _make_indicators(atr_percent=0.003, choppiness=30.0, ranging_score=0.3)
    micro = _make_micro(spread=0.0003)
    ok, reason = safety_filters_ok(ind, micro, 0.0015, 0.010, 0.0005)
    assert ok


def test_safety_filters_reject_not_ready():
    ind = _make_indicators(ready=False)
    micro = _make_micro()
    ok, reason = safety_filters_ok(ind, micro, 0.0015, 0.010, 0.0005)
    assert not ok
    assert "insuffisantes" in reason.lower()


def test_safety_filters_reject_high_choppiness():
    ind = _make_indicators(choppiness=70.0)
    micro = _make_micro()
    ok, reason = safety_filters_ok(ind, micro, 0.0015, 0.010, 0.0005)
    assert not ok
    assert "range" in reason.lower()


def test_safety_filters_reject_high_ranging():
    ind = _make_indicators(ranging_score=0.85)
    micro = _make_micro()
    ok, reason = safety_filters_ok(ind, micro, 0.0015, 0.010, 0.0005)
    assert not ok


def test_safety_filters_reject_wide_spread():
    ind = _make_indicators()
    micro = _make_micro(spread=0.001)
    ok, reason = safety_filters_ok(ind, micro, 0.0015, 0.010, 0.0005)
    assert not ok


# ═══════════════════════════════════════════════════════════════════════════
# build_signal
# ═══════════════════════════════════════════════════════════════════════════

def test_build_signal_no_signal_below_threshold():
    ind = _make_indicators()  # scores near zero
    micro = _make_micro()
    signal = build_signal(ind, micro, 65.0, 0.004, 0.006, 0.010, min_confluences=1)
    assert signal.action == TradeAction.WAIT


def test_build_signal_long_when_strong():
    ind = _make_indicators(
        rsi_long_score=1.0,
        bollinger_long_score=1.0,
        engulfing=1,
        engulfing_quality=1.0,
        volume_surge_quality=1.0,
        choppiness=30.0,
    )
    micro = _make_micro()
    signal = build_signal(ind, micro, 55.0, 0.004, 0.006, 0.010, min_confluences=1)
    assert signal.action == TradeAction.BUY
    assert signal.direction == Direction.LONG
    assert signal.score > 50.0


def test_build_signal_short_when_strong():
    ind = _make_indicators(
        rsi_short_score=1.0,
        bollinger_short_score=1.0,
        engulfing=-1,
        engulfing_quality=1.0,
        volume_surge_quality=1.0,
        choppiness=30.0,
    )
    micro = _make_micro()
    signal = build_signal(ind, micro, 55.0, 0.004, 0.006, 0.010, min_confluences=1)
    assert signal.action == TradeAction.SELL


def test_build_signal_confluence_gate_blocks():
    ind = _make_indicators(
        rsi_long_score=1.0,
        bollinger_long_score=1.0,
        engulfing=1,
        engulfing_quality=1.0,
        volume_surge_quality=1.0,
        choppiness=30.0,
    )
    micro = _make_micro()
    # All 5 confluences, but we require 999 → blocked
    signal = build_signal(ind, micro, 55.0, 0.004, 0.006, 0.010, min_confluences=6)
    assert signal.action == TradeAction.WAIT
