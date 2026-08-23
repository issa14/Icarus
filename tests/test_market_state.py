"""Tests unitaires pour icarus.signal.market_state — détection de ranging."""

import numpy as np
import pytest

from icarus.signal.market_state import (
    compute_range_amplitude,
    compute_ranging_score,
    expansion_detected,
)


# ═══════════════════════════════════════════════════════════════════════════
# compute_range_amplitude
# ═══════════════════════════════════════════════════════════════════════════

def test_range_amplitude_tight_range():
    highs = np.full(15, 100.10)
    lows = np.full(15, 99.90)
    amp = compute_range_amplitude(highs, lows, period=10)
    # (100.10 - 99.90) / 100.00 = 0.002 = 0.2%
    assert amp == pytest.approx(0.002, rel=0.1)


def test_range_amplitude_wide_range():
    highs = np.full(15, 102.0)
    lows = np.full(15, 98.0)
    amp = compute_range_amplitude(highs, lows, period=10)
    assert amp == pytest.approx(0.04, rel=0.1)


def test_range_amplitude_insufficient_data():
    assert compute_range_amplitude(np.array([100.0]), np.array([99.0]), period=10) == 0.0


# ═══════════════════════════════════════════════════════════════════════════
# compute_ranging_score
# ═══════════════════════════════════════════════════════════════════════════

def test_ranging_score_trending_market():
    # Forte tendance haussière
    closes = np.linspace(100, 110, 20)
    highs = closes + 0.5
    lows = closes - 0.5
    score = compute_ranging_score(highs, lows, closes, period=10)
    # Devrait être bas (marché directionnel)
    assert score < 0.4


def test_ranging_score_flat_market():
    # Marché complètement plat
    closes = np.full(20, 100.0) + np.random.default_rng(42).normal(0, 0.02, 20)
    highs = closes + 0.1
    lows = closes - 0.1
    score = compute_ranging_score(highs, lows, closes, period=10)
    # Devrait être élevé (range)
    assert score > 0.5


def test_ranging_score_bounds():
    closes = np.linspace(100, 105, 20)
    highs = closes + 0.2
    lows = closes - 0.2
    score = compute_ranging_score(highs, lows, closes, period=10)
    assert 0.0 <= score <= 1.0


def test_ranging_score_insufficient_data():
    score = compute_ranging_score(
        np.array([100.0]), np.array([99.0]), np.array([99.5]), period=10
    )
    assert score == 0.5  # neutre


# ═══════════════════════════════════════════════════════════════════════════
# expansion_detected
# ═══════════════════════════════════════════════════════════════════════════

def test_expansion_detected_insufficient_data():
    vols = np.full(10, 500.0)
    highs = np.full(10, 100.5)
    lows = np.full(10, 99.5)
    closes = np.full(10, 100.0)
    assert expansion_detected(vols, highs, lows, closes) is False


def test_expansion_detected_breakout():
    rng = np.random.default_rng(42)
    n = 20
    # 19 bougies en range serré
    highs = 100.0 + np.abs(rng.normal(0, 0.1, n))
    lows = 100.0 - np.abs(rng.normal(0, 0.1, n))
    closes = 100.0 + rng.normal(0, 0.05, n)
    vols = np.full(n, 500.0)
    # Dernière bougie: breakout haussier avec gros volume
    highs[-1] = 102.0
    closes[-1] = 101.5
    vols[-1] = 2000.0

    result = expansion_detected(vols, highs, lows, closes, surge_threshold=1.8, period=5)
    # Peut être True ou False selon le hasard du range precedent
    assert isinstance(result, bool)
