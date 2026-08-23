"""Tests unitaires pour icarus.signal.indicators — fonctions pures."""

import numpy as np
import pytest

from icarus.signal.indicators import (
    compute_rsi,
    rsi_continuous,
    compute_atr,
    compute_volume_surge,
    volume_surge_quality,
    compute_choppiness,
    compute_bollinger,
    bollinger_continuous,
    detect_engulfing,
    engulfing_quality,
)


# ═══════════════════════════════════════════════════════════════════════════
# RSI
# ═══════════════════════════════════════════════════════════════════════════

def test_rsi_all_gains_returns_100():
    closes = np.array([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0])
    assert compute_rsi(closes, period=7) == 100.0


def test_rsi_all_losses_returns_0():
    closes = np.array([100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0])
    assert compute_rsi(closes, period=7) == 0.0


def test_rsi_insufficient_data_returns_50():
    assert compute_rsi(np.array([100.0, 101.0]), period=7) == 50.0


def test_rsi_continuous_oversold_gives_long_score():
    # Prix qui descendent fortement → RSI bas → long_score > 0
    closes = np.linspace(100, 90, 20)
    result = rsi_continuous(closes, period=7, rsi_oversold=35.0, rsi_overbought=65.0)
    assert result["long_score"] > 0.0
    assert result["short_score"] == 0.0


def test_rsi_continuous_overbought_gives_short_score():
    closes = np.linspace(100, 110, 20)
    result = rsi_continuous(closes, period=7, rsi_oversold=35.0, rsi_overbought=65.0)
    assert result["short_score"] > 0.0
    assert result["long_score"] == 0.0


# ═══════════════════════════════════════════════════════════════════════════
# ATR
# ═══════════════════════════════════════════════════════════════════════════

def test_atr_constant_price_returns_zero():
    n = 15
    prices = np.full(n, 100.0)
    atr = compute_atr(prices, prices, prices, period=10)
    assert atr == 0.0


def test_atr_with_volatility():
    np.random.seed(42)
    closes = 100 + np.cumsum(np.random.randn(20) * 0.5)
    highs = closes + np.abs(np.random.randn(20) * 0.3)
    lows = closes - np.abs(np.random.randn(20) * 0.3)
    atr = compute_atr(highs, lows, closes, period=10)
    assert atr > 0.0


def test_atr_insufficient_data():
    assert compute_atr(np.array([100.0]), np.array([99.0]), np.array([99.5]), period=10) == 0.0


# ═══════════════════════════════════════════════════════════════════════════
# Volume Surge
# ═══════════════════════════════════════════════════════════════════════════

def test_volume_surge_normal_volume():
    # Tous les volumes égaux → ratio = 1.0
    vols = np.full(25, 500.0)
    assert compute_volume_surge(vols, period=20) == pytest.approx(1.0)


def test_volume_surge_spike():
    vols = np.full(25, 500.0)
    vols[-1] = 1500.0  # 3x surge
    assert compute_volume_surge(vols, period=20) == pytest.approx(3.0)


def test_volume_surge_quality_maxed():
    vols = np.full(25, 500.0)
    vols[-1] = 2000.0  # 4x
    q = volume_surge_quality(vols, threshold=1.8, period=20)
    assert q == 1.0


def test_volume_surge_quality_zero():
    vols = np.full(25, 500.0)
    q = volume_surge_quality(vols, threshold=1.8, period=20)
    assert q == 0.0


# ═══════════════════════════════════════════════════════════════════════════
# Bollinger Bands
# ═══════════════════════════════════════════════════════════════════════════

def test_bollinger_constant_price():
    closes = np.full(20, 100.0)
    bb = compute_bollinger(closes, period=15)
    assert bb["upper"] == 100.0
    assert bb["lower"] == 100.0
    assert bb["percent_b"] == 0.5


def test_bollinger_touch_lower_band():
    closes = np.full(15, 100.0)
    closes[-1] = 98.0  # prix en dessous de la moyenne = vers la bande basse
    bb = bollinger_continuous(closes, period=15, nb_std=2.0)
    # Le prix est sous la moyenne → percent_b < 0.5
    assert bb["percent_b"] < 0.5
    assert bb["long_score"] > 0.0  # signal long quand près de la bande basse


def test_bollinger_touch_upper_band():
    closes = np.full(15, 100.0)
    closes[-1] = 102.0
    bb = bollinger_continuous(closes, period=15, nb_std=2.0)
    assert bb["percent_b"] > 0.5
    assert bb["short_score"] > 0.0


# ═══════════════════════════════════════════════════════════════════════════
# Choppiness
# ═══════════════════════════════════════════════════════════════════════════

def test_choppiness_trending():
    # Prix qui montent clairement → faible choppiness
    closes = np.linspace(100, 110, 20)
    highs = closes + 0.5
    lows = closes - 0.5
    chop = compute_choppiness(highs, lows, closes, period=14)
    assert chop < 50.0


def test_choppiness_insufficient_data():
    assert compute_choppiness(np.array([100.0]), np.array([99.0]), np.array([99.5]), period=14) == 50.0


# ═══════════════════════════════════════════════════════════════════════════
# Engulfing
# ═══════════════════════════════════════════════════════════════════════════

def test_bullish_engulfing():
    opens = np.array([102.0, 99.0])   # prev: bearish (close < open), cur: bullish
    closes = np.array([100.0, 103.0])  # prev body: -2, cur body engulfs
    assert detect_engulfing(opens, closes) == 1


def test_bearish_engulfing():
    # prev: bullish (open=98, close=102), cur: bearish (open=104, close=97)
    # curr_open > prev_close AND curr_close < prev_open → bearish engulfing
    opens = np.array([98.0, 104.0])
    closes = np.array([102.0, 97.0])
    assert detect_engulfing(opens, closes) == -1


def test_no_engulfing():
    opens = np.array([100.0, 101.0])
    closes = np.array([102.0, 103.0])
    assert detect_engulfing(opens, closes) == 0


def test_engulfing_quality():
    opens = np.array([102.0, 99.0])
    closes = np.array([100.0, 103.0])
    result = engulfing_quality(opens, closes, atr_val=2.0)
    assert result["direction"] == 1
    # body = 4, atr = 2, ratio = 2 > 1.5 → quality = 1.0
    assert result["quality"] == 1.0


def test_engulfing_quality_zero_for_no_pattern():
    opens = np.array([100.0, 101.0])
    closes = np.array([102.0, 103.0])
    result = engulfing_quality(opens, closes, atr_val=2.0)
    assert result["quality"] == 0.0
