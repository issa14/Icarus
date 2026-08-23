"""Tests unitaires pour icarus.risk.futures — FuturesRiskController."""

import time
import pytest

from icarus.config.models import ScalpingConfig
from icarus.core.types import (
    Direction,
    TradingSignal,
    TradeAction,
)
from icarus.risk.futures import FuturesRiskController


# ── Helpers ─────────────────────────────────────────────────────────────

def _make_config(**overrides) -> ScalpingConfig:
    defaults = {
        "symbols": ["SOL/USDT"],
        "execution_loop_seconds": 5,
        "tp1_percent": 0.006,
        "tp2_percent": 0.010,
        "fixed_sl_percent": 0.004,
        "tp1_fraction": 0.6,
        "trailing_callback": 0.003,
        "trailing_activation": 0.5,
        "entry_timeout_seconds": 15,
        "rsi_oversold": 35,
        "rsi_overbought": 65,
        "volume_surge_threshold": 1.8,
        "threshold_base": 65.0,
        "min_atr_percent": 0.0015,
        "max_atr_percent": 0.010,
        "spread_max_percent": 0.0005,
        "risk_per_trade": 0.0025,
        "max_daily_loss_percent": 0.02,
        "max_positions": 1,
        "kelly_fraction": 0.15,
        "leverage": 10,  # 10x pour que la marge passe avec $100
        "margin_mode": "isolated",
        "hedge_mode": False,
        "cooldown_seconds": 180,
        "fee_maker": 0.0002,
        "fee_taker": 0.0004,
        "min_confluences": 2,
    }
    defaults.update(overrides)
    return ScalpingConfig(**defaults)


def _make_signal(direction=Direction.LONG, entry=100.0, sl=99.6) -> TradingSignal:
    return TradingSignal(
        action=TradeAction.BUY if direction == Direction.LONG else TradeAction.SELL,
        direction=direction,
        score=72.0,
        entry=entry,
        sl=sl,
        tp1=entry * 1.006 if direction == Direction.LONG else entry * 0.994,
        tp2=entry * 1.010 if direction == Direction.LONG else entry * 0.990,
        tp1_fraction=0.6,
        reason="test signal",
        timestamp=time.time(),
    )


# ═══════════════════════════════════════════════════════════════════════════
# Tests
# ═══════════════════════════════════════════════════════════════════════════

class TestFuturesRiskController:
    def test_validate_long_signal(self):
        cfg = _make_config()
        risk = FuturesRiskController(cfg, db_path=":memory:")
        signal = _make_signal(Direction.LONG, entry=100.0, sl=99.6)

        result = risk.validate_and_size(signal, current_balance=100.0, open_positions=0)
        assert result.is_valid
        assert result.position.amount > 0.0
        assert result.position.risk_usd > 0.0

    def test_validate_short_signal(self):
        cfg = _make_config()
        risk = FuturesRiskController(cfg, db_path=":memory:")
        signal = _make_signal(Direction.SHORT, entry=100.0, sl=100.4)

        result = risk.validate_and_size(signal, current_balance=100.0, open_positions=0)
        assert result.is_valid

    def test_reject_max_positions(self):
        cfg = _make_config(max_positions=1)
        risk = FuturesRiskController(cfg, db_path=":memory:")
        signal = _make_signal()

        result = risk.validate_and_size(signal, current_balance=100.0, open_positions=1)
        assert not result.is_valid
        assert "Max positions" in result.reason

    def test_reject_wait_signal(self):
        cfg = _make_config()
        risk = FuturesRiskController(cfg, db_path=":memory:")
        signal = TradingSignal(
            action=TradeAction.WAIT,
            direction=None,
            score=0.0,
            entry=0.0, sl=0.0, tp1=0.0, tp2=0.0,
            tp1_fraction=0.6,
            reason="no signal",
            timestamp=time.time(),
        )

        result = risk.validate_and_size(signal, current_balance=100.0, open_positions=0)
        assert not result.is_valid

    def test_circuit_breaker_daily_loss(self):
        cfg = _make_config(max_daily_loss_percent=0.02)  # 2%
        risk = FuturesRiskController(cfg, db_path=":memory:")

        # First call sets day_start_balance
        risk.validate_and_size(_make_signal(), current_balance=100.0, open_positions=0)
        # Simulate daily loss exceeding 2%
        risk._daily_pnl = -3.0  # -$3 on $100 = 3% > 2%

        signal = _make_signal()
        result = risk.validate_and_size(signal, current_balance=97.0, open_positions=0)
        assert not result.is_valid
        assert "Circuit breaker" in result.reason

    def test_position_sizing_kelly(self):
        cfg = _make_config(risk_per_trade=0.0025, kelly_fraction=0.15, leverage=10)
        risk = FuturesRiskController(cfg, db_path=":memory:")
        signal = _make_signal(entry=100.0, sl=99.6)  # 0.4% SL

        result = risk.validate_and_size(signal, current_balance=100.0, open_positions=0)
        assert result.is_valid
        # risk_per_trade = 0.25% of $100 = $0.25, but Kelly overrides
        # position sizing should produce non-zero margin
        assert result.position.margin_usd > 0.0
        assert result.position.risk_usd > 0.0
