"""icarus.signal.scoring — Fonctions pures de scoring des signaux.

Extrait de signal_factory.py.  Logique IDENTIQUE à la production :
  • MEMES pondérations (WEIGHTS)
  • MEMES scores continus (RSI, Bollinger, Volume, Engulfing, Choppiness)
  • MEME seuil adaptatif basé sur l'ATR

V2: Pénalité de ranging (market_state.py) intégrée.

═══════════════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Dict, Optional, Tuple

from icarus.core.types import (
    Direction,
    IndicatorSuite,
    MicroStructure,
    TradingSignal,
    TradeAction,
)

logger = logging.getLogger(__name__)


# ── Pondérations de production (NE PAS MODIFIER sans recalibration complète) ──
WEIGHTS = {
    "rsi_extreme": 0.25,
    "bollinger_touch": 0.30,
    "engulfing": 0.20,
    "volume_surge": 0.15,
    "trend_confirmation": 0.10,
}
MAX_SCORE = 100.0


# ═══════════════════════════════════════════════════════════════════════════
# 1. SCORE LONG
# ═══════════════════════════════════════════════════════════════════════════

def score_long(indicators: IndicatorSuite, micro: MicroStructure) -> float:
    """Calcule le score de conviction pour un signal LONG (0-100)."""
    score = 0.0

    score += WEIGHTS["rsi_extreme"] * MAX_SCORE * indicators.rsi_long_score
    score += WEIGHTS["bollinger_touch"] * MAX_SCORE * indicators.bollinger_long_score

    if indicators.engulfing == 1:
        score += WEIGHTS["engulfing"] * MAX_SCORE * indicators.engulfing_quality

    score += WEIGHTS["volume_surge"] * MAX_SCORE * indicators.volume_surge_quality

    if indicators.choppiness < 38.2:
        score += WEIGHTS["trend_confirmation"] * MAX_SCORE

    if micro.imbalance > 0.6:
        score += 5.0

    return min(score, MAX_SCORE)


# ═══════════════════════════════════════════════════════════════════════════
# 2. SCORE SHORT
# ═══════════════════════════════════════════════════════════════════════════

def score_short(indicators: IndicatorSuite, micro: MicroStructure) -> float:
    """Calcule le score de conviction pour un signal SHORT (0-100)."""
    score = 0.0

    score += WEIGHTS["rsi_extreme"] * MAX_SCORE * indicators.rsi_short_score
    score += WEIGHTS["bollinger_touch"] * MAX_SCORE * indicators.bollinger_short_score

    if indicators.engulfing == -1:
        score += WEIGHTS["engulfing"] * MAX_SCORE * indicators.engulfing_quality

    score += WEIGHTS["volume_surge"] * MAX_SCORE * indicators.volume_surge_quality

    if indicators.choppiness < 38.2:
        score += WEIGHTS["trend_confirmation"] * MAX_SCORE

    if micro.imbalance < 0.4:
        score += 5.0

    return min(score, MAX_SCORE)


# ═══════════════════════════════════════════════════════════════════════════
# 3. SEUIL ADAPTATIF (volatilité)
# ═══════════════════════════════════════════════════════════════════════════

def adaptive_threshold(atr_percent: float, base_threshold: float) -> float:
    """Ajuste le seuil de déclenchement en fonction de l'ATR.

    - ATR bas (< 0.2%)  → seuil abaissé de 5 pts (plus permissif)
    - ATR haut (> 0.6%) → seuil relevé de 5 pts (plus strict)
    """
    if atr_percent < 0.002:
        return base_threshold - 5.0
    elif atr_percent > 0.006:
        return base_threshold + 5.0
    return base_threshold


# ═══════════════════════════════════════════════════════════════════════════
# 4. CALCUL DES NIVEAUX (Entry, SL, TP1, TP2)
# ═══════════════════════════════════════════════════════════════════════════

def calculate_levels(
    mid_price: float,
    direction: Direction,
    fixed_sl: float,
    tp1: float,
    tp2: float,
    atr_percent: float = 0.002,
) -> Dict[str, float]:
    """Calcule les prix opérationnels (entry limit, SL, TP1, TP2).

    L'entry offset est calibré pour donner une vraie marge d'entrée :
    ~15% de l'ATR, avec un minimum de 0.03% et un max de 0.15%.
    Cela évite les entrées trop proches du mid qui se font
    immédiatement stopper par le bruit.
    """
    entry_offset = min(0.0015, max(0.0003, atr_percent * 0.15))

    if direction == Direction.LONG:
        entry = mid_price * (1 - entry_offset)
        sl = entry * (1 - fixed_sl)
        tp1_price = entry * (1 + tp1)
        tp2_price = entry * (1 + tp2)
    else:
        entry = mid_price * (1 + entry_offset)
        sl = entry * (1 + fixed_sl)
        tp1_price = entry * (1 - tp1)
        tp2_price = entry * (1 - tp2)

    # Aucun arrondi ici : le pas de cotation dépend de la paire et n'est connu
    # que de l'exchange (appliqué à l'envoi de l'ordre).  Un ``round(x, 2)`` fixe
    # écrasait entrée et SL au même prix sur DOGE (~0,1 $) — d'où zéro trade en un
    # an — et déplaçait les niveaux de SUI de plusieurs dixièmes de pour cent.
    return {
        "entry": entry,
        "sl": sl,
        "tp1": tp1_price,
        "tp2": tp2_price,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 5. CONFLUENCES (nombre d'indicateurs alignés)
# ═══════════════════════════════════════════════════════════════════════════


def count_confluences(
    indicators: IndicatorSuite,
    direction: Direction,
) -> int:
    """Returns the number of indicators aligned with the given direction.

    Each indicator is binarized (0 or 1).  The total is 0-5.

    Indicators checked:
      1. RSI         — rsi_*_score > 0.5
      2. Bollinger   — bollinger_*_score > 0.5
      3. Engulfing   — engulfing direction matches
      4. Volume surge — volume_surge_quality > 0.5
      5. Trend       — choppiness < 38.2
    """
    count = 0

    if direction == Direction.LONG:
        if indicators.rsi_long_score > 0.5:
            count += 1
        if indicators.bollinger_long_score > 0.5:
            count += 1
        if indicators.engulfing == 1:
            count += 1
    else:
        if indicators.rsi_short_score > 0.5:
            count += 1
        if indicators.bollinger_short_score > 0.5:
            count += 1
        if indicators.engulfing == -1:
            count += 1

    if indicators.volume_surge_quality > 0.5:
        count += 1
    if indicators.choppiness < 38.2:
        count += 1

    return count


# ═══════════════════════════════════════════════════════════════════════════
# 6. FILTRES DE SÉCURITÉ (anti-slippage, anti-range)
# ═══════════════════════════════════════════════════════════════════════════

def safety_filters_ok(
    indicators: IndicatorSuite,
    micro: MicroStructure,
    min_atr: float,
    max_atr: float,
    max_spread: float,
    timestamp: Optional[float] = None,
    choppiness_max: float = 61.8,
    ranging_score_max: float = 0.75,
    enable_hour_filter: bool = True,
) -> Tuple[bool, str]:
    """Vérifie les filtres stricts avant d'accepter un signal.

    Parameters
    ----------
    timestamp : float, optional
        Horodatage Unix (secondes) du snapshot évalué.  Utilisé par le filtre
        horaire.  **Doit** être fourni : en backtest c'est l'horodatage de la
        bougie, en live celui du snapshot.  Sans lui le filtre horaire est
        désactivé, car se rabattre sur l'horloge système ferait dépendre le
        résultat d'un backtest de l'heure à laquelle on le lance.
    choppiness_max, ranging_score_max, enable_hour_filter : voir
        ``ScalpingConfig`` — exposés en paramètres (Phase 2) pour que le
        walk-forward puisse tester leur utilité au lieu de la supposer.
    """
    if not indicators.ready:
        return False, "Données insuffisantes"

    atr_pct = indicators.atr_percent
    if not (min_atr <= atr_pct <= max_atr):
        return False, f"ATR hors plage ({atr_pct:.4f})"

    if micro.spread > max_spread:
        return False, f"Spread trop large ({micro.spread:.5f})"

    if indicators.choppiness > choppiness_max:
        return False, f"Marché en range (Choppiness={indicators.choppiness:.1f})"

    # Filtre ranging avancé (market_state)
    if indicators.ranging_score >= ranging_score_max:
        return False, f"Marché trop rangeant (ranging={indicators.ranging_score:.2f})"

    if indicators.engulfing != 0 and atr_pct < 0.0008:
        return False, "Engulfing sur marché trop plat"

    # ── ADX filter: ignorer les marchés sans direction ──
    # (désactivé pour l'instant — trop restrictif sur certaines paires)
    # if indicators.adx > 0 and indicators.adx < 20:
    #     return False, f"ADX trop faible ({indicators.adx:.1f}), marché sans tendance"

    # ── Filtre horaire: éviter les heures creuses (00h-06h UTC) ──
    if enable_hour_filter and timestamp is not None:
        hour_utc = dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).hour
        if 0 <= hour_utc < 6:
            return False, f"Heures creuses (UTC {hour_utc}h), volatilité trop faible"

    return True, ""


# ═══════════════════════════════════════════════════════════════════════════
# 6. ASSEMBLAGE FINAL DU SIGNAL
# ═══════════════════════════════════════════════════════════════════════════

def build_signal(
    indicators: IndicatorSuite,
    micro: MicroStructure,
    base_threshold: float,
    fixed_sl: float,
    tp1: float,
    tp2: float,
    tp1_fraction: float = 0.6,
    min_confluences: int = 1,
) -> TradingSignal:
    """Point d'entrée unique : évalue les scores et retourne un TradingSignal.

    Parameters
    ----------
    min_confluences : int
        Minimum number of aligned indicators required to emit a signal (1-5).
    """
    threshold = adaptive_threshold(indicators.atr_percent, base_threshold)

    sl = score_long(indicators, micro)
    ss = score_short(indicators, micro)

    # Pénalité de ranging : si ranging_score > 0.7, on réduit le score
    # (le safety filter rejette déjà à >= 0.75, donc cette pénalité agit
    #  dans la zone grise 0.7-0.75)
    ranging_penalty = 1.0 - min(1.0, max(0.0, indicators.ranging_score - 0.7) / 0.3)
    sl *= ranging_penalty
    ss *= ranging_penalty

    # ── Pénalité de contre-tendance EMA ──
    # Si le signal va contre la tendance EMA9/21, on réduit le score de 20%
    ema_trend = getattr(indicators, 'ema_trend', 0)
    if ema_trend == 1:   # Tendance haussière → pénaliser les SHORT
        ss *= 0.8
    elif ema_trend == -1:  # Tendance baissière → pénaliser les LONG
        sl *= 0.8

    # ── Bonus MACD (momentum alignment) ──
    # +8 points si le MACD confirme la direction, pas de pénalité
    macd_dir = getattr(indicators, 'macd_direction', 0)
    if macd_dir == 1:     # MACD haussier
        sl += 8.0
    elif macd_dir == -1:  # MACD baissier
        ss += 8.0

    direction = None
    score = 0.0

    if sl >= threshold and sl > ss:
        direction = Direction.LONG
        score = sl
    elif ss >= threshold and ss > sl:
        direction = Direction.SHORT
        score = ss
    else:
        return TradingSignal(
            action=TradeAction.WAIT,
            direction=None,
            score=0.0,
            entry=0.0,
            sl=0.0,
            tp1=0.0,
            tp2=0.0,
            tp1_fraction=tp1_fraction,
            reason=f"Score insuffisant (L:{sl:.1f}, S:{ss:.1f}, seuil:{threshold:.1f})",
            timestamp=time.time(),
        )

    # ── Confluence gate ──
    if min_confluences > 1:
        conf = count_confluences(indicators, direction)
        if conf < min_confluences:
            logger.debug(
                f"Signal rejeté (confluences={conf}/{min_confluences}) "
                f"score={score:.1f}"
            )
            return TradingSignal(
                action=TradeAction.WAIT,
                direction=None,
                score=score,
                entry=0.0,
                sl=0.0,
                tp1=0.0,
                tp2=0.0,
                tp1_fraction=tp1_fraction,
                reason=f"Pas assez de confluences ({conf}/{min_confluences}) | score={score:.1f}",
                timestamp=time.time(),
            )

    levels = calculate_levels(
        mid_price=micro.mid_price,
        direction=direction,
        fixed_sl=fixed_sl,
        tp1=tp1,
        tp2=tp2,
        atr_percent=indicators.atr_percent,
    )

    return TradingSignal(
        action=TradeAction.BUY if direction == Direction.LONG else TradeAction.SELL,
        direction=direction,
        score=score,
        entry=levels["entry"],
        sl=levels["sl"],
        tp1=levels["tp1"],
        tp2=levels["tp2"],
        tp1_fraction=tp1_fraction,
        reason=f"{direction.value} signal | score={score:.1f} (≥{threshold:.1f}) | conf={count_confluences(indicators, direction)}/5",
        timestamp=time.time(),
    )
