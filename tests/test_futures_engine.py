"""Mécanique du moteur de backtest Futures — cas construits à la main.

Chaque test verrouille un bug qui a réellement faussé des mesures.
"""

from __future__ import annotations

import pytest

from icarus.backtest.futures_engine import FuturesBacktestEngine
from icarus.config.models import ScalpingConfig
from icarus.core.types import Candle, Direction, TradeAction, TradingSignal
from icarus.signal.scoring import calculate_levels


def _config(**kw) -> ScalpingConfig:
    base = dict(tp1_percent=0.01, tp2_percent=0.02, fixed_sl_percent=0.005,
                tp1_fraction=0.5, slippage_percent=0.0, fee_maker=0.0, fee_taker=0.0,
                entry_fill_penetration=0.0, leverage=5, risk_per_trade=0.01)
    return ScalpingConfig(**{**base, **kw})


class _UnSignal:
    """Émet un seul LONG à 100 $, puis WAIT."""

    def __init__(self):
        self.done = False

    def generate(self, snapshot):
        if self.done:
            action, direction = TradeAction.WAIT, None
        else:
            action, direction = TradeAction.BUY, Direction.LONG
        self.done = True
        return TradingSignal(action=action, direction=direction, score=80, entry=100.0,
                             sl=99.5, tp1=101.0, tp2=102.0, tp1_fraction=0.5,
                             reason="", timestamp=0.0)


def _run(bars, config=None):
    """``bars`` : (high, low) successifs après la bougie de signal."""
    ohlc = [(100.2, 100.1)] * 51 + list(bars) + [(100.2, 100.1)] * 12
    candles = [Candle(i * 300_000, (h + lo) / 2, h, lo, (h + lo) / 2, 1.0)
               for i, (h, lo) in enumerate(ohlc)]
    engine = FuturesBacktestEngine(config or _config())
    engine._signal_engine = _UnSignal()
    return engine.run(None, "X/USDT", candles=candles, start_index=50).trades


def test_sl_dans_la_bougie_d_entree_est_compte():
    trades = _run([(100.2, 99.0)])
    assert [t["exit_reason"] for t in trades] == ["SL"]
    assert trades[0]["pnl_usd"] == pytest.approx(-1.0, abs=1e-3)


def test_tp_dans_la_bougie_d_entree_n_est_pas_credite():
    trades = _run([(103.0, 99.9)])
    assert "TP1" not in [t["exit_reason"] for t in trades]


def test_sl_apres_tp1_ne_porte_que_sur_le_reste():
    trades = _run([(100.2, 99.9), (101.1, 100.0), (100.2, 99.0)])
    assert [t["exit_reason"] for t in trades] == ["TP1", "SL"]
    # 2 unités : +1 $ × 1 au TP1, −0,5 $ × 1 au SL (et non × 2).
    assert trades[0]["pnl_usd"] == pytest.approx(1.0, abs=1e-3)
    assert trades[1]["pnl_usd"] == pytest.approx(-0.5, abs=1e-3)


def test_les_niveaux_restent_distincts_sur_un_petit_prix():
    """DOGE à 0,09 $ : l'arrondi à 2 décimales confondait entrée et SL."""
    lv = calculate_levels(0.0923, Direction.LONG, fixed_sl=0.004, tp1=0.008, tp2=0.013)
    assert lv["sl"] < lv["entry"] < lv["tp1"] < lv["tp2"]
    assert 1 - lv["sl"] / lv["entry"] == pytest.approx(0.004)
