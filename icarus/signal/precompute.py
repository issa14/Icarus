"""icarus.signal.precompute — Calcul vectorisé des indicateurs sur toute une série.

╔══════════════════════════════════════════════════════════════════════════════╗
║  CONTRAT : produit exactement les mêmes ``IndicatorSuite`` que               ║
║  ``ScalpingSignalEngine._compute_indicators`` appliqué à la fenêtre          ║
║  glissante des ``window`` dernières bougies — mais en O(n) au lieu de        ║
║  O(n × window).  Toute divergence est un bug : voir tests/test_precompute.py ║
╚══════════════════════════════════════════════════════════════════════════════╝

Pourquoi ce module existe
─────────────────────────
Le moteur de backtest rejoue ``generate()`` bougie par bougie, et ``generate()``
recalcule tous les indicateurs *à partir de zéro* sur les 200 dernières bougies.
Sur un an de 5m (105 000 bougies) cela coûte ~140 s par backtest, ce qui rend le
walk-forward — des milliers de backtests — impraticable.

Comment l'exactitude est préservée
──────────────────────────────────
La sémantique du live est une **fenêtre de 200 bougies** (``CandleBuffer`` a
``maxlen=200``).  On ne peut donc pas se contenter d'indicateurs « à mémoire
infinie » : ils donneraient d'autres valeurs que le live, et on retomberait
exactement dans le travers corrigé en Phase 0 (backtest ≠ live).

Chaque indicateur se décompose en :

1. une **transformation locale** (2 à 21 bougies) — reproduite par fenêtres
   glissantes, exacte par construction ;
2. un **filtre linéaire à taps fixes** sur la fenêtre de 200 — car les EMA
   amorcées au début de la fenêtre (EMA trend, MACD, lissage de Wilder de
   l'ADX) sont des fonctions *linéaires* de la fenêtre.  Leur réponse
   impulsionnelle ne dépend donc que de la position dans la fenêtre, jamais du
   contenu : on la calcule une fois, puis on corrèle.
3. une **recombinaison non linéaire** finale (divisions, seuils, clamps),
   appliquée terme à terme.

C'est exact au bit près, pas approché.
"""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from icarus.config.models import ScalpingConfig
from icarus.core.types import IndicatorSuite, MarketRegime

WINDOW = 200

# Périodes — doivent rester alignées sur ``_compute_indicators``.
BB_PERIOD = 15
BB_NB_STD = 2.0
RSI_PERIOD = 7
ATR_PERIOD = 10
VOL_PERIOD = 20
CHOP_PERIOD = 14
RANGING_PERIOD = 10
EMA_FAST, EMA_SLOW = 9, 21
ADX_PERIOD = 14
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9


# ═══════════════════════════════════════════════════════════════════════════
# Filtres linéaires : réponse impulsionnelle des EMA amorcées en début de fenêtre
# ═══════════════════════════════════════════════════════════════════════════

def seeded_ema_matrix(period: int, n: int) -> np.ndarray:
    """Matrice ``M`` telle que ``M @ x`` == EMA amorcée de ``x`` (longueur ``n``).

    Reproduit la récurrence utilisée partout dans ``indicators.py`` ::

        ema[0] = x[0]
        ema[j] = alpha * x[j] + (1 - alpha) * ema[j-1]

    ``M`` est triangulaire inférieure ; ``M[j]`` est le jeu de taps donnant la
    valeur de l'EMA à la position ``j`` de la fenêtre.  L'amorçage sur ``x[0]``
    est ce qui rend l'EMA dépendante du *début* de la fenêtre — et donc ce qui
    interdit d'utiliser une EMA à mémoire infinie à la place.
    """
    alpha = 2.0 / (period + 1)
    beta = 1.0 - alpha
    m = np.zeros((n, n), dtype=np.float64)
    m[0, 0] = 1.0
    for j in range(1, n):
        m[j] = beta * m[j - 1]
        m[j, j] += alpha
    return m


def wilder_taps(period: int, n: int) -> np.ndarray:
    """Taps du lissage de Wilder tel qu'implémenté dans ``compute_adx``.

    La référence amorce sur la moyenne de ``arr[1:period+1]`` (la position 0 est
    ignorée car elle vaut 0 par construction), puis applique ``alpha = 1/period``
    de ``period+1`` jusqu'à la fin ::

        smoothed = mean(arr[1:period+1])
        for i in range(period+1, n):
            smoothed = alpha * arr[i] + (1 - alpha) * smoothed
    """
    alpha = 1.0 / period
    beta = 1.0 - alpha
    taps = np.zeros(n, dtype=np.float64)
    taps[1:period + 1] = 1.0 / period          # l'amorçage : moyenne
    for i in range(period + 1, n):
        taps *= beta
        taps[i] += alpha
    return taps


def _apply_taps(x: np.ndarray, taps: np.ndarray) -> np.ndarray:
    """Applique un filtre à taps fixes sur la fenêtre glissante.

    ``taps[p]`` pèse la position ``p`` de la fenêtre (``p=0`` = la plus ancienne).
    Le résultat d'indice ``k`` correspond à la fenêtre finissant à ``t = k + n - 1``.
    """
    return np.correlate(x, taps, mode="valid")


# ═══════════════════════════════════════════════════════════════════════════
# Série d'indicateurs
# ═══════════════════════════════════════════════════════════════════════════

class IndicatorSeries:
    """Indicateurs précalculés pour toute une série de bougies.

    ``suite_at(i)`` retourne l'``IndicatorSuite`` de la bougie d'indice ``i``,
    identique à ce que produirait le moteur de signal sur ``candles[i-199:i+1]``.

    Seuls les indices ``i >= WINDOW - 1`` sont valides : en deçà, la fenêtre est
    tronquée et la sémantique diffère.  Les appelants doivent prévoir un
    préchauffage de 200 bougies.
    """

    def __init__(
        self,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
        config: ScalpingConfig,
    ) -> None:
        n = len(closes)
        if n < WINDOW:
            raise ValueError(f"Série trop courte : {n} bougies pour une fenêtre de {WINDOW}")

        self._n = n
        self._offset = WINDOW - 1          # indice global du premier résultat
        self._config = config

        self._compute(opens, highs, lows, closes, volumes, config)

    # ── Accès ────────────────────────────────────────────────────────────

    @property
    def first_valid_index(self) -> int:
        """Premier indice global pour lequel ``suite_at`` est défini."""
        return self._offset

    def suite_at(self, i: int) -> IndicatorSuite:
        """``IndicatorSuite`` de la bougie ``i`` (indice global dans la série)."""
        if i < self._offset or i >= self._n:
            raise IndexError(
                f"indice {i} hors du domaine valide [{self._offset}, {self._n - 1}]"
            )
        k = i - self._offset
        return IndicatorSuite(
            rsi=float(self.rsi[k]),
            percent_b=float(self.percent_b[k]),
            atr=float(self.atr[k]),
            atr_percent=float(self.atr_percent[k]),
            volume_surge=float(self.volume_surge[k]),
            choppiness=float(self.choppiness[k]),
            engulfing=int(self.engulfing[k]),
            engulfing_quality=float(self.engulfing_quality[k]),
            rsi_long_score=float(self.rsi_long_score[k]),
            rsi_short_score=float(self.rsi_short_score[k]),
            bollinger_long_score=float(self.bollinger_long_score[k]),
            bollinger_short_score=float(self.bollinger_short_score[k]),
            volume_surge_quality=float(self.volume_surge_quality[k]),
            ready=bool(self.ready[k]),
            regime=self._regimes[int(self.regime_code[k])],
            ranging_score=float(self.ranging_score[k]),
            ema_trend=int(self.ema_trend[k]),
            adx=float(self.adx[k]),
            macd_histogram=float(self.macd_histogram[k]),
            macd_direction=int(self.macd_direction[k]),
        )

    # ═════════════════════════════════════════════════════════════════════
    # Calcul
    # ═════════════════════════════════════════════════════════════════════

    def _compute(self, opens, highs, lows, closes, volumes, config: ScalpingConfig) -> None:
        off = self._offset

        def tail(arr: np.ndarray, length: int) -> np.ndarray:
            """Fenêtres glissantes des ``length`` dernières valeurs, alignées sur ``off``."""
            return sliding_window_view(arr, length)[off - length + 1:]

        # ── Bollinger (15 derniers closes) ──
        w = tail(closes, BB_PERIOD)
        sma = w.mean(axis=1)
        std = w.std(axis=1)                      # ddof=0, comme la référence
        upper, lower = sma + BB_NB_STD * std, sma - BB_NB_STD * std
        width = upper - lower
        last_close = closes[off:]
        percent_b = np.where(width != 0, (last_close - lower) / np.where(width != 0, width, 1.0), 0.5)
        self.percent_b = np.clip(percent_b, 0.0, 1.0)
        self.bollinger_long_score = np.clip(1.0 - self.percent_b / 0.2, 0.0, 1.0)
        self.bollinger_short_score = np.clip((self.percent_b - 0.8) / 0.2, 0.0, 1.0)

        # ── RSI (moyenne *conditionnelle* : somme / nombre de deltas du signe) ──
        w = tail(closes, RSI_PERIOD + 1)
        deltas = np.diff(w, axis=1)
        pos, neg = deltas > 0, deltas < 0
        n_pos, n_neg = pos.sum(axis=1), neg.sum(axis=1)
        avg_gain = np.where(n_pos > 0, np.where(pos, deltas, 0.0).sum(axis=1) / np.maximum(n_pos, 1), 0.0)
        avg_loss = np.where(n_neg > 0, -np.where(neg, deltas, 0.0).sum(axis=1) / np.maximum(n_neg, 1), 0.0)
        rs = avg_gain / np.where(avg_loss == 0, 1.0, avg_loss)
        self.rsi = np.where(avg_loss == 0, 100.0, 100.0 - 100.0 / (1.0 + rs))

        oversold, overbought = float(config.rsi_oversold), float(config.rsi_overbought)
        self.rsi_long_score = np.where(
            self.rsi < oversold, np.maximum(0.0, (oversold - self.rsi) / oversold), 0.0
        )
        denom = 100.0 - overbought
        self.rsi_short_score = (
            np.where(self.rsi > overbought, np.maximum(0.0, (self.rsi - overbought) / denom), 0.0)
            if denom > 0 else np.zeros_like(self.rsi)
        )

        # ── ATR (10 dernières bougies, close décalé d'un cran) ──
        h, l = tail(highs, ATR_PERIOD), tail(lows, ATR_PERIOD)
        prev_c = tail(closes, ATR_PERIOD + 1)[:, :-1]
        tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
        self.atr = tr.mean(axis=1)
        # En backtest, ``micro.mid_price`` vaut le close de la bougie courante.
        mid = closes[off:]
        self.atr_percent = np.where(mid > 0, self.atr / np.where(mid > 0, mid, 1.0), 0.0)

        # ── Volume surge (moyenne des 20 précédentes, bougie courante exclue) ──
        w = tail(volumes, VOL_PERIOD + 1)
        avg_vol = w[:, :-1].mean(axis=1)
        cur_vol = w[:, -1]
        self.volume_surge = np.where(avg_vol == 0, 1.0, cur_vol / np.where(avg_vol == 0, 1.0, avg_vol))
        self.volume_surge_quality = np.clip(
            (self.volume_surge - 1.0) / max(config.volume_surge_threshold - 1.0, 1e-9), 0.0, 1.0
        )

        # ── Choppiness (14 bougies) ──
        h, l = tail(highs, CHOP_PERIOD), tail(lows, CHOP_PERIOD)
        prev_c = tail(closes, CHOP_PERIOD + 1)[:, :-1]
        tr_c = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
        sum_tr = tr_c.sum(axis=1)
        rng = h.max(axis=1) - l.min(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            chop = 100.0 * np.log10(sum_tr / np.where(rng == 0, 1.0, rng)) / np.log10(CHOP_PERIOD)
        self.choppiness = np.where(rng == 0, 50.0, np.clip(chop, 0.0, 100.0))

        # ── Engulfing (2 dernières bougies) ──
        po, pc = opens[off - 1:-1], closes[off - 1:-1]
        co, cc = opens[off:], closes[off:]
        bull = (pc < po) & (cc > co) & (co < pc) & (cc > po)
        bear = (pc > po) & (cc < co) & (co > pc) & (cc < po)
        self.engulfing = np.where(bull, 1, np.where(bear, -1, 0)).astype(np.int64)
        ratio = np.where(self.atr > 0, np.abs(cc - co) / np.where(self.atr > 0, self.atr, 1.0), 0.0)
        quality = np.clip((ratio - 0.5) / 1.0, 0.0, 1.0)
        self.engulfing_quality = np.where((self.engulfing != 0) & (self.atr > 0), quality, 0.0)

        # ── Ranging score ──
        self.ranging_score = self._ranging_score(highs, lows, closes)

        # ── EMA trend / MACD / ADX : filtres linéaires sur la fenêtre de 200 ──
        self._linear_filters(highs, lows, closes)

        # ── Régime et disponibilité ──
        self.ready = self.atr > 0            # len(closes) >= 50 est acquis (fenêtre = 200)
        self.regime_code = self._classify_regime(self.choppiness, self.atr_percent)

    # ── Ranging score (market_state.compute_ranging_score) ───────────────

    def _ranging_score(self, highs, lows, closes) -> np.ndarray:
        off, p = self._offset, RANGING_PERIOD

        wh = sliding_window_view(highs, p)[off - p + 1:]
        wl = sliding_window_view(lows, p)[off - p + 1:]
        max_h, min_l = wh.max(axis=1), wl.min(axis=1)
        # La référence prend la médiane de la *somme* terme à terme, divisée par 2.
        median_p = np.median(wh + wl, axis=1) / 2.0
        amplitude = np.where(median_p > 0, (max_h - min_l) / np.where(median_p > 0, median_p, 1.0), 0.0)

        amplitude_score = np.clip(1.0 - (amplitude - 0.0015) / (0.0050 - 0.0015), 0.0, 1.0)

        # Oscillation : changements de signe des deltas de close.
        signs = np.sign(np.diff(closes))                    # delta à l'indice g → closes[g]-closes[g-1]
        changes = (np.diff(signs) != 0).astype(np.float64)  # comparaison g vs g-1
        # Fenêtre : deltas g ∈ [t-p+1, t] → p-1 comparaisons g ∈ [t-p+2, t].
        osc_windows = sliding_window_view(changes, p - 1)[off - p:]
        sign_changes = osc_windows.sum(axis=1)
        oscillation_score = sign_changes / (p - 1) if p > 1 else np.full(len(max_h), 0.5)

        total_move = np.abs(closes[off:] - closes[off - p:len(closes) - p])
        max_range = max_h - min_l
        direction_ratio = np.where(max_range > 0, total_move / np.where(max_range > 0, max_range, 1.0), 0.0)
        direction_score = 1.0 - np.minimum(1.0, direction_ratio / 0.7)

        ranging = 0.60 * amplitude_score + 0.25 * oscillation_score + 0.15 * direction_score
        return np.clip(ranging, 0.0, 1.0)

    # ── EMA trend, MACD, ADX ─────────────────────────────────────────────

    def _linear_filters(self, highs, lows, closes) -> None:
        n = WINDOW

        # EMA trend : deux EMA amorcées au début de la fenêtre.
        ema_fast = _apply_taps(closes, seeded_ema_matrix(EMA_FAST, n)[-1])
        ema_slow = _apply_taps(closes, seeded_ema_matrix(EMA_SLOW, n)[-1])
        self.ema_trend = np.where(
            ema_fast > ema_slow * 1.001, 1, np.where(ema_fast < ema_slow * 0.999, -1, 0)
        ).astype(np.int64)

        # MACD : (EMA12 - EMA26), puis EMA9 de cette différence — tout est linéaire,
        # donc l'ensemble se réduit à deux jeux de taps (valeur courante et précédente).
        m_macd = seeded_ema_matrix(MACD_FAST, n) - seeded_ema_matrix(MACD_SLOW, n)
        m_hist = m_macd - seeded_ema_matrix(MACD_SIGNAL, n) @ m_macd
        hist = _apply_taps(closes, m_hist[-1])
        prev_hist = _apply_taps(closes, m_hist[-2])   # position 198 de la *même* fenêtre
        self.macd_histogram = hist
        self.macd_direction = np.where(
            (hist > 0) & (prev_hist <= 0), 1,
            np.where((hist < 0) & (prev_hist >= 0), -1,
                     np.where(hist > prev_hist, 1, np.where(hist < prev_hist, -1, 0))),
        ).astype(np.int64)

        # ADX : True Range et Directional Movement sont locaux (2 bougies), le
        # lissage de Wilder est linéaire par-dessus.
        prev_c = np.concatenate(([closes[0]], closes[:-1]))
        tr = np.maximum(highs - lows, np.maximum(np.abs(highs - prev_c), np.abs(lows - prev_c)))
        up = np.concatenate(([0.0], np.diff(highs)))
        down = np.concatenate(([0.0], -np.diff(lows)))
        plus_dm = np.where((up > down) & (up > 0), up, 0.0)
        minus_dm = np.where((down > up) & (down > 0), down, 0.0)

        taps = wilder_taps(ADX_PERIOD, n)
        atr_s = _apply_taps(tr, taps)
        plus_s = _apply_taps(plus_dm, taps)
        minus_s = _apply_taps(minus_dm, taps)

        safe = np.where(atr_s > 0, atr_s, 1.0)
        plus_di = np.where(atr_s > 0, plus_s / safe * 100.0, 0.0)
        minus_di = np.where(atr_s > 0, minus_s / safe * 100.0, 0.0)
        den = plus_di + minus_di
        dx = np.where(den > 0, np.abs(plus_di - minus_di) / np.where(den > 0, den, 1.0) * 100.0, 0.0)
        self.adx = np.minimum(100.0, dx)

    # ── Régime ───────────────────────────────────────────────────────────

    _regimes = (MarketRegime.RANGE, MarketRegime.TREND_UP, MarketRegime.VOLATILE)

    @staticmethod
    def _classify_regime(chop: np.ndarray, atr_pct: np.ndarray) -> np.ndarray:
        """Code de régime, aligné sur ``ScalpingSignalEngine._classify_regime``."""
        code = np.zeros(len(chop), dtype=np.int64)              # 0 = RANGE
        code[(chop < 38.2) & (atr_pct > 0.004)] = 1             # 1 = TREND_UP
        code[(chop >= 38.2) & (chop <= 61.8) & (atr_pct > 0.006)] = 2   # 2 = VOLATILE
        return code
