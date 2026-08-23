"""Vérifie que les indicateurs précalculés sont *identiques* à la référence.

Ce test est le garde-fou du chemin rapide du backtest.  ``precompute.py``
n'existe que pour aller vite ; s'il diverge de ``_compute_indicators``, le
backtest cesse de mesurer la stratégie qui tourne en live — exactement le
défaut corrigé en Phase 0.  Toute divergence doit donc casser la CI.
"""

from __future__ import annotations

from dataclasses import fields

import numpy as np
import pytest

from icarus.config.models import ScalpingConfig
from icarus.core.types import Candle, MicroStructure
from icarus.signal.engine import ScalpingSignalEngine
from icarus.signal.indicators import compute_macd
from icarus.signal.precompute import (
    WINDOW,
    IndicatorSeries,
    seeded_ema_matrix,
    wilder_taps,
)

N_CANDLES = 900
N_SAMPLES = 60


def _config() -> ScalpingConfig:
    # Les défauts du modèle ne satisfont pas ``fixed_sl < tp1`` : on les fixe.
    return ScalpingConfig(
        symbols=["SOL/USDT"],
        tp1_percent=0.008,
        tp2_percent=0.014,
        fixed_sl_percent=0.004,
    )


def _synthetic_series(seed: int = 7, n: int = N_CANDLES):
    """Marche aléatoire avec volatilité et volumes variables.

    Des données synthétiques suffisent — et sont préférables à un CSV, absent
    de la CI.  Le bruit est assez fort pour parcourir tous les régimes
    (ranging, tendance, volume surge) et donc tous les branchements.
    """
    rng = np.random.default_rng(seed)
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.002, n)))
    spread = np.abs(rng.normal(0.0, 0.0015, n)) * closes
    opens = closes + rng.normal(0.0, 0.001, n) * closes
    highs = np.maximum(opens, closes) + spread
    lows = np.minimum(opens, closes) - spread
    volumes = np.abs(rng.lognormal(3.0, 0.8, n))
    return opens, highs, lows, closes, volumes


def _candles(opens, highs, lows, closes, volumes) -> list[Candle]:
    return [
        Candle(
            timestamp_ms=(1_700_000_000 + i * 300) * 1000,
            open=float(opens[i]), high=float(highs[i]), low=float(lows[i]),
            close=float(closes[i]), volume=float(volumes[i]),
        )
        for i in range(len(closes))
    ]


def _micro(mid: float, ts: float) -> MicroStructure:
    return MicroStructure(
        bid_price=mid, ask_price=mid, bid_volume=1000.0, ask_volume=1000.0,
        mid_price=mid, spread=0.0002, imbalance=0.5, last_update=ts,
    )


# ═══════════════════════════════════════════════════════════════════════════
# Le test central : équivalence champ par champ
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("seed", [7, 13, 42])
def test_suite_identique_a_la_reference(seed):
    """``IndicatorSeries.suite_at(i)`` == ``_compute_indicators`` sur la fenêtre de 200."""
    opens, highs, lows, closes, volumes = _synthetic_series(seed)
    candles = _candles(opens, highs, lows, closes, volumes)
    config = _config()

    engine = ScalpingSignalEngine(config)
    series = IndicatorSeries(opens, highs, lows, closes, volumes, config)

    rng = np.random.default_rng(seed)
    indices = rng.choice(np.arange(WINDOW - 1, len(closes)), size=N_SAMPLES, replace=False)

    for i in sorted(int(x) for x in indices):
        window = tuple(candles[i - WINDOW + 1:i + 1])
        micro = _micro(float(closes[i]), candles[i].timestamp)
        expected = engine._compute_indicators(engine._candles_to_arrays(window), micro)
        got = series.suite_at(i)

        for field in fields(expected):
            a = getattr(expected, field.name)
            b = getattr(got, field.name)
            if isinstance(a, float):
                assert a == pytest.approx(b, rel=1e-9, abs=1e-12), f"{field.name} à i={i}"
            else:
                assert a == b, f"{field.name} à i={i}: {a} != {b}"


def test_domaine_de_validite():
    """En deçà d'une fenêtre pleine, la sémantique diffère : l'accès doit échouer."""
    opens, highs, lows, closes, volumes = _synthetic_series()
    series = IndicatorSeries(opens, highs, lows, closes, volumes, _config())

    assert series.first_valid_index == WINDOW - 1
    with pytest.raises(IndexError):
        series.suite_at(WINDOW - 2)
    with pytest.raises(IndexError):
        series.suite_at(len(closes))


def test_serie_trop_courte_rejetee():
    opens, highs, lows, closes, volumes = _synthetic_series(n=WINDOW - 1)
    with pytest.raises(ValueError, match="trop courte"):
        IndicatorSeries(opens, highs, lows, closes, volumes, _config())


# ═══════════════════════════════════════════════════════════════════════════
# Les briques linéaires, isolément
# ═══════════════════════════════════════════════════════════════════════════

def test_seeded_ema_matrix_reproduit_la_recurrence():
    """La matrice de taps doit reproduire l'EMA amorcée, terme à terme."""
    rng = np.random.default_rng(3)
    x = rng.normal(50.0, 5.0, 200)
    period = 21

    alpha = 2.0 / (period + 1)
    expected = np.empty_like(x)
    expected[0] = x[0]
    for i in range(1, len(x)):
        expected[i] = alpha * x[i] + (1 - alpha) * expected[i - 1]

    got = seeded_ema_matrix(period, len(x)) @ x
    np.testing.assert_allclose(got, expected, rtol=1e-12, atol=1e-12)


def test_wilder_taps_reproduit_le_lissage():
    """Les taps de Wilder doivent reproduire l'amorçage par moyenne puis l'EMA."""
    rng = np.random.default_rng(5)
    arr = np.abs(rng.normal(1.0, 0.3, 200))
    arr[0] = 0.0
    period = 14

    alpha = 1.0 / period
    expected = float(np.mean(arr[1:period + 1]))
    for i in range(period + 1, len(arr)):
        expected = alpha * float(arr[i]) + (1 - alpha) * expected

    got = float(wilder_taps(period, len(arr)) @ arr)
    assert got == pytest.approx(expected, rel=1e-12)


def test_macd_est_bien_lineaire():
    """Le MACD doit être linéaire : c'est ce qui autorise la réduction en taps.

    Si une non-linéarité (clamp, seuil) était introduite dans ``compute_macd``,
    la réduction en filtre à taps fixes deviendrait fausse — et ce test le dirait.
    """
    rng = np.random.default_rng(11)
    x = rng.normal(100.0, 3.0, WINDOW)
    y = rng.normal(100.0, 3.0, WINDOW)

    hx = compute_macd(x)["histogram"]
    hy = compute_macd(y)["histogram"]
    hxy = compute_macd(2.5 * x - 0.7 * y)["histogram"]

    assert hxy == pytest.approx(2.5 * hx - 0.7 * hy, rel=1e-9, abs=1e-12)
