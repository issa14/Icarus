"""icarus.live.engine — Boucle live du portefeuille.

Toutes les ``poll_seconds`` :

1. lire le compte (équité et positions **de l'exchange**, seule source de vérité) ;
2. contrôler le risque — une limite franchie ferme tout et arrête le bot ;
3. si une bougie de décision vient de se clôturer, calculer les poids cibles avec le
   code de la recherche et rapprocher les positions de la cible.

Le rapprochement est idempotent : il part des positions réelles, donc le relancer
après une panne ou un ordre partiel termine le travail au lieu de le doubler.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable

import numpy as np
import pandas as pd

from icarus.config.models import PortfolioConfig
from icarus.live.broker import Account, Broker, round_step
from icarus.live.market import MarketData, MarketRules, Tick
from icarus.live.stats import summary
from icarus.live.store import Store
from icarus.strategy.core import (
    FAMILIES,
    Panel,
    Sizing,
    is_due,
    rebalance_step,
    target_weights,
)

logger = logging.getLogger(__name__)

VERSION = "4.1"

HISTORY_DAYS = 100
"""Couvre le plus long signal (56 j) et la volatilité (30 j), avec de la marge."""

EQUITY_EVERY = 300
CLOSE_GRACE = 20
"""Secondes d'attente après une clôture, le temps que l'API publie la bougie."""


def decide(panel: Panel, cfg: PortfolioConfig) -> tuple[pd.Timestamp, pd.Series]:
    """Dernière bougie de décision et poids cibles associés."""
    sizing = Sizing(cfg.target_vol, cfg.vol_days, cfg.max_gross, cfg.rebalance_hours, cfg.band)
    weights = target_weights(FAMILIES[cfg.strategy](panel), panel, sizing)
    due = weights.index[is_due(weights.index, cfg.rebalance_hours)]
    if len(due) == 0:
        raise RuntimeError("Aucune bougie de décision dans l'historique")
    return due[-1], weights.loc[due[-1]]


class LiveEngine:
    """Moteur live.  L'API et Telegram n'agissent que par ses méthodes publiques."""

    def __init__(self, cfg: PortfolioConfig, broker: Broker, market: MarketData, store: Store,
                 notify: Callable[[str], None] | None = None):
        self._cfg = cfg
        self._broker = broker
        self._market = market
        self._store = store
        self._notify = notify or (lambda _msg: None)
        self._rules: dict[str, MarketRules] = {}
        self._ticks: dict[str, Tick] = {}
        self._account: Account | None = None
        self._lock = asyncio.Lock()  # un seul acteur à la fois touche aux ordres
        self._stop = asyncio.Event()
        self._started = time.time()
        self._last_equity_ts = 0.0
        self._last_ok = 0.0
        self._last_error: str | None = None
        self._bar = pd.Timedelta(cfg.bar)

    # ═════════════════════════════════════════════════════════════════════
    # Cycle de vie
    # ═════════════════════════════════════════════════════════════════════

    async def run(self) -> None:
        if not await self._prepare():
            return
        self._event("info", f"Démarrage — broker {self._broker.name}, stratégie "
                            f"{self._cfg.strategy}, {len(self._cfg.symbols)} paires")
        while not self._stop.is_set():
            try:
                await self.tick()
                self._last_ok, self._last_error = time.time(), None
            except Exception as e:  # une panne réseau ne doit jamais tuer la boucle
                message = f"{type(e).__name__}: {e}"
                if message != self._last_error:
                    logger.exception("Itération en échec")
                    self._event("error", message[:300])
                self._last_error = message
            await self._wait(self._cfg.poll_seconds)
        self._event("info", "Arrêt du moteur — positions conservées, stops exchange en place")

    async def _wait(self, seconds: float) -> None:
        """Dort, mais se réveille aussitôt si l'arrêt est demandé."""
        try:
            await asyncio.wait_for(self._stop.wait(), seconds)
        except TimeoutError:
            pass

    async def _prepare(self) -> bool:
        """Insiste jusqu'à y arriver : au boot d'un VPS, le réseau peut manquer.

        Faux si l'arrêt a été demandé entre-temps.
        """
        delay = 5
        while not self._stop.is_set():
            try:
                self._rules = await asyncio.to_thread(self._market.rules, self._cfg.symbols)
                missing = set(self._cfg.symbols) - set(self._rules)
                if missing:
                    raise ValueError(f"Paires non négociables : {', '.join(sorted(missing))}")
                for warning in await asyncio.to_thread(
                        self._broker.prepare, self._cfg.symbols, self._rules):
                    self._event("warning", warning)
                return True
            except ValueError:
                raise
            except Exception as e:
                if "AuthenticationError" in type(e).__name__:
                    raise
                logger.warning("Préparation impossible (%s), nouvel essai dans %ss", e, delay)
                self._last_error = f"{type(e).__name__}: {e}"[:300]
                await self._wait(delay)
                delay = min(delay * 2, 120)
        return False

    def stop(self) -> None:
        self._stop.set()

    # ═════════════════════════════════════════════════════════════════════
    # Itération
    # ═════════════════════════════════════════════════════════════════════

    async def tick(self) -> None:
        async with self._lock:
            await self._refresh()
            self._detect_external_changes()
            if await self._risk_stop():
                return
            if self.paused or self.halted:
                return
            if self._decision_pending():
                await self._rebalance()

    async def _refresh(self) -> None:
        self._ticks = await asyncio.to_thread(self._market.ticks)
        self._account = await asyncio.to_thread(self._broker.account, self._ticks)
        now, eq = time.time(), self._account.equity
        self._last_ok = now
        self._store.set("peak", max(self._store.get("peak", eq), eq))
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if (self._store.get("day") or {}).get("date") != day:
            self._store.set("day", {"date": day, "equity": eq})
        if now - self._last_equity_ts >= EQUITY_EVERY:
            self._store.add_equity(eq, now)
            self._last_equity_ts = now

    def _detect_external_changes(self) -> None:
        """Signale ce que l'exchange a fait sans nous (stop déclenché, action manuelle)."""
        known = self._store.get("known_positions")
        actual = {s: p.qty for s, p in self._account.positions.items()}
        if known is not None:
            for s in set(known) | set(actual):
                before, now = known.get(s, 0.0), actual.get(s, 0.0)
                if abs(before - now) > self._rules[s].step / 2:
                    self._event("warning", f"{s} : position modifiée hors du bot "
                                           f"({before:g} → {now:g})")
        self._store.set("known_positions", actual)

    async def _risk_stop(self) -> bool:
        """Coupe tout si une limite est franchie."""
        if self.halted or not self._account:
            return False
        eq = self._account.equity
        day, peak = self._store.get("day")["equity"], self._store.get("peak")
        reason = None
        if day > 0 and eq / day - 1 <= -self._cfg.max_daily_loss:
            reason = f"perte du jour {eq / day - 1:.1%}"
        elif peak > 0 and eq / peak - 1 <= -self._cfg.max_drawdown:
            reason = f"drawdown {eq / peak - 1:.1%}"
        if reason is None:
            return False
        # Le drapeau d'abord : si une clôture échoue, on ne rouvrira rien.
        self._store.set("halted", reason)
        self._event("critical", f"ARRÊT DE SÉCURITÉ — {reason}. Fermeture de toutes les positions.")
        await self._flatten("arrêt de sécurité")
        return True

    def _last_due(self) -> pd.Timestamp:
        """Ouverture de la dernière bougie de décision déjà clôturée."""
        now = pd.Timestamp(time.time() - CLOSE_GRACE, unit="s")
        last_open = now.floor(self._bar) - self._bar
        hours = int(last_open.timestamp() // 3600)
        # Le multiple de rebalance_hours est bien une ouverture de bougie dès que la
        # période de rebalancement est un multiple de la bougie.
        return pd.Timestamp((hours - hours % self._cfg.rebalance_hours) * 3600, unit="s")

    def _decision_pending(self) -> bool:
        """Une bougie de décision s'est-elle clôturée depuis la dernière décision ?"""
        done = self._store.get("last_decision")
        return done is None or pd.Timestamp(done) < self._last_due()

    def _next_decision_at(self) -> float:
        """Prochaine échéance ; l'instant présent si une décision est en attente."""
        if self._decision_pending():
            return time.time()
        following = self._last_due() + pd.Timedelta(hours=self._cfg.rebalance_hours) + self._bar
        return following.timestamp() + CLOSE_GRACE

    # ═════════════════════════════════════════════════════════════════════
    # Ordres
    # ═════════════════════════════════════════════════════════════════════

    async def _rebalance(self) -> None:
        panel = await asyncio.to_thread(
            self._market.panel, self._cfg.symbols, self._cfg.bar, HISTORY_DAYS)
        when, target = decide(panel, self._cfg)
        if not np.isfinite(target.to_numpy()).all():
            raise RuntimeError("Poids cibles non finis — aucun ordre envoyé")

        eq = self._account.equity
        current = np.array([
            self._account.positions[s].notional / eq if s in self._account.positions else 0.0
            for s in target.index])
        goal = rebalance_step(target.to_numpy(), current, self._cfg.band)

        # Les réductions d'abord : elles libèrent la marge des ouvertures.
        moves = sorted(zip(target.index, current, goal), key=lambda m: abs(m[2]) - abs(m[1]))
        failures, skipped = [], []
        for s, cur, new in moves:
            if new == cur:
                continue
            if self.paused:
                # Pause ou fermeture demandée en cours de route : on rend la main tout
                # de suite, la décision reste à reprendre.
                await self._sync_stops()
                return
            try:
                if not await self._move(s, new * eq):
                    skipped.append(s)
            except Exception as e:
                logger.exception("Ordre refusé sur %s", s)
                failures.append(f"{s} ({e})")

        await self._sync_stops()
        self._store.set("targets", {s: float(w) for s, w in target.items()})
        if failures:
            # Décision non validée : le prochain passage reprendra ce qui manque.
            self._event("error", f"Rebalancement incomplet : {'; '.join(failures)[:250]}")
            return
        self._store.set("last_decision", when.isoformat())
        self._store.set("last_decision_at", time.time())
        gross = sum(abs(p.notional) for p in self._account.positions.values()) / eq
        note = f", {len(skipped)} sous le minimum d'ordre ({', '.join(skipped)})" if skipped else ""
        self._event("info", f"Rebalancement {when:%d/%m %Hh} : {len(self._account.positions)} "
                            f"positions, exposition {gross:.0%}{note}")

    async def _move(self, symbol: str, target_notional: float) -> bool:
        """Amène une paire à son exposition cible.  Faux si l'ordre est trop petit."""
        rule, mark = self._rules[symbol], self._ticks[symbol].mark
        pos = self._account.positions.get(symbol)
        have = pos.qty if pos else 0.0
        want = round_step(target_notional / mark, rule.step)
        if abs(want) < rule.min_qty or abs(want) * mark < rule.min_notional:
            want = 0.0
        if have and have * want < 0:
            # Un renversement se fait en deux ordres : fermer (reduceOnly) puis ouvrir.
            await self._order(symbol, -have, True, "renversement")
            have = 0.0
        delta = round_step(want - have, rule.step)
        if not delta:
            return bool(want) or not target_notional
        reducing = have * delta < 0
        if not reducing and abs(delta) * mark < rule.min_notional:
            return False
        await self._order(symbol, delta, reducing, "rebalancement")
        return True

    async def _order(self, symbol: str, qty: float, reduce_only: bool, reason: str,
                     refresh: bool = True) -> None:
        before = self._account.positions.get(symbol)
        fill = await asyncio.to_thread(
            self._broker.market_order, symbol, qty, reduce_only, self._ticks)
        realized = -fill.fee
        if before and before.qty * fill.qty < 0:
            closed = min(abs(fill.qty), abs(before.qty))
            realized += math.copysign(closed, before.qty) * (fill.price - before.entry)
        if fill.qty:
            self._store.add_fill(symbol, "buy" if fill.qty > 0 else "sell", abs(fill.qty),
                                 fill.price, fill.fee, realized, reason)
        self._last_ok = time.time()
        if refresh:
            await self._reload_account()
        if abs(fill.qty) < abs(qty) - self._rules[symbol].step / 2:
            raise RuntimeError(f"exécution partielle {fill.qty:g}/{qty:g}")

    async def _reload_account(self) -> None:
        self._account = await asyncio.to_thread(self._broker.account, self._ticks)
        self._store.set("known_positions",
                        {s: p.qty for s, p in self._account.positions.items()})

    async def _sync_stops(self) -> None:
        d = self._cfg.disaster_stop
        stops = {s: p.entry * (1 - d if p.qty > 0 else 1 + d)
                 for s, p in self._account.positions.items()}
        try:
            placed = await asyncio.to_thread(self._broker.set_stops, stops, self._account)
            self._store.set("stops", placed)
        except Exception as e:
            self._store.set("stops", {})  # l'app ne doit pas promettre une protection absente
            logger.exception("Pose des stops en échec")
            self._event("critical", f"Stops de secours NON posés : {e}"[:300])

    async def _flatten(self, reason: str) -> None:
        errors = []
        for s, p in list(self._account.positions.items()):
            try:
                # Sans relire le compte à chaque ordre : ici, chaque seconde compte.
                await self._order(s, -p.qty, True, reason, refresh=False)
            except Exception as e:
                logger.exception("Clôture en échec sur %s", s)
                errors.append(f"{s} ({e})")
        await self._reload_account()
        await self._sync_stops()
        if errors:
            self._event("critical", f"POSITIONS ENCORE OUVERTES : {'; '.join(errors)[:250]}")

    # ═════════════════════════════════════════════════════════════════════
    # Commandes (API, Telegram)
    # ═════════════════════════════════════════════════════════════════════

    @property
    def paused(self) -> bool:
        return bool(self._store.get("paused", False))

    @property
    def halted(self) -> str | None:
        return self._store.get("halted")

    def pause(self) -> None:
        self._store.set("paused", True)
        self._event("info", "Pause — plus aucun rebalancement, positions conservées")

    async def resume(self) -> None:
        """Reprend.  Après un arrêt de sécurité, repart d'un nouveau pic et d'un
        nouveau jour : sinon la même limite recouperait à la seconde suivante."""
        async with self._lock:
            if self.halted:
                await self._refresh()
                eq = self._account.equity
                self._store.set("peak", eq)
                self._store.set("day", {**self._store.get("day"), "equity": eq})
                self._store.set("halted", None)
                self._store.set("last_decision", None)
            self._store.set("paused", False)
        self._event("info", "Reprise")

    async def flatten(self) -> None:
        """Ferme tout et met en pause."""
        # Avant le verrou : interrompt un rebalancement en cours au lieu de l'attendre.
        self._store.set("paused", True)
        async with self._lock:
            await self._refresh()
            await self._flatten("fermeture manuelle")
            # À la reprise, on reconstruit le portefeuille sans attendre demain.
            self._store.set("last_decision", None)
            left = len(self._account.positions)
        self._event("warning" if left else "info",
                    f"Fermeture manuelle — {left} position(s) restante(s), bot en pause")
        if left:
            raise RuntimeError(f"{left} position(s) n'ont pas pu être fermées")

    # ═════════════════════════════════════════════════════════════════════
    # Lecture
    # ═════════════════════════════════════════════════════════════════════

    def _event(self, level: str, message: str) -> None:
        getattr(logger, level)(message)
        self._store.add_event(level, message)
        self._notify(message)

    def status(self) -> dict:
        acc, now = self._account, time.time()
        eq = acc.equity if acc else None
        day, peak = self._store.get("day"), self._store.get("peak")
        stale = now - self._last_ok > max(120, 4 * self._cfg.poll_seconds)
        if self.halted:
            state = "halted"
        elif stale:
            state = "starting" if now - self._started < 180 and not self._last_ok else "error"
        else:
            state = "paused" if self.paused else "running"
        return {
            "state": state,
            "reason": self.halted or self._last_error,
            "mode": self._broker.name,
            "strategy": self._cfg.strategy,
            "equity": eq,
            "unrealized_pnl": sum(p.unrealized for p in acc.positions.values()) if acc else 0.0,
            "daily_pnl": eq - day["equity"] if eq is not None and day else 0.0,
            "daily_pnl_pct": (eq / day["equity"] - 1) * 100 if eq is not None and day and day["equity"] else 0.0,
            "drawdown_pct": (eq / peak - 1) * 100 if eq is not None and peak else 0.0,
            "gross_exposure": (sum(abs(p.notional) for p in acc.positions.values()) / eq) if acc and eq else 0.0,
            "open_positions": len(acc.positions) if acc else 0,
            "limits": {"daily_loss_pct": self._cfg.max_daily_loss * 100,
                       "drawdown_pct": self._cfg.max_drawdown * 100},
            "last_decision_at": self._store.get("last_decision_at"),
            "next_decision_at": self._next_decision_at(),
            "uptime_seconds": now - self._started,
            "updated_at": self._last_ok or None,
        }

    def positions(self) -> list[dict]:
        if not self._account:
            return []
        targets, eq = self._store.get("targets", {}), self._account.equity
        stops = self._store.get("stops", {})
        return sorted(({
            "symbol": s, "side": "long" if p.qty > 0 else "short", "qty": abs(p.qty),
            "entry": p.entry, "mark": p.mark, "notional": abs(p.notional),
            "unrealized_pnl": p.unrealized,
            "unrealized_pct": (p.mark / p.entry - 1) * 100 * (1 if p.qty > 0 else -1),
            "weight": p.notional / eq if eq else 0.0, "target_weight": targets.get(s, 0.0),
            "stop": stops.get(s),
        } for s, p in self._account.positions.items()), key=lambda d: -d["notional"])

    def targets(self) -> list[dict]:
        """Cible de la dernière décision, paire par paire, et ce qui empêche de la tenir."""
        acc, targets = self._account, self._store.get("targets", {})
        if not acc:
            return []
        out = []
        for s, w in targets.items():
            rule, tick, pos = self._rules.get(s), self._ticks.get(s), acc.positions.get(s)
            minimum = max(rule.min_notional, rule.min_qty * tick.mark) if rule and tick else None
            wanted = abs(w) * acc.equity
            out.append({
                "symbol": s, "target_weight": w, "weight": pos.notional / acc.equity if pos else 0.0,
                "target_notional": wanted, "min_notional": minimum,
                "below_minimum": bool(w) and pos is None and minimum is not None and wanted < minimum,
            })
        return sorted(out, key=lambda t: -abs(t["target_weight"]))

    def stats(self) -> dict | None:
        """Nul tant que le compte n'a pas été lu : sans équité du moment, la
        décomposition du résultat serait fausse."""
        acc = self._account
        if acc is None:
            return None
        return summary(self._store, acc.equity, {s: p.unrealized for s, p in acc.positions.items()})

    def settings(self) -> dict:
        """Réglages en vigueur.  Liste explicite : aucune clé ne peut s'y glisser."""
        c = self._cfg
        return {
            "version": VERSION, "mode": self._broker.name, "strategy": c.strategy,
            "capital": self._broker.capital,
            "symbols": list(c.symbols), "bar": c.bar, "rebalance_hours": c.rebalance_hours,
            "target_vol_pct": c.target_vol * 100, "max_gross": c.max_gross, "leverage": c.leverage,
            "band_pct": c.band * 100, "max_daily_loss_pct": c.max_daily_loss * 100,
            "max_drawdown_pct": c.max_drawdown * 100, "disaster_stop_pct": c.disaster_stop * 100,
        }
