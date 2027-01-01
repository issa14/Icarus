"""icarus.live.broker — Exécution : papier (local) ou Binance USDS-M (démo / réel).

Le moteur ne voit que l'interface ``Broker``.  Règle absolue : une position n'est
considérée fermée que lorsque **l'exchange** le dit.  L'ancien moteur tenait sa
propre comptabilité et n'envoyait jamais les ordres de clôture.
"""

from __future__ import annotations

import logging
import math
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Mapping, Sequence

from icarus.config.models import ExchangeConfig
from icarus.live.capital import CapitalLedger
from icarus.live.market import MarketRules, Tick
from icarus.live.store import Store

logger = logging.getLogger(__name__)

FEE_TAKER = 0.0004
PAPER_SLIPPAGE = 0.0003

TRADE_WAITS = (0.3, 0.7, 1, 2, 4)
"""Secondes entre deux relectures, le temps que Binance publie une exécution."""

FUNDING_EVERY = 60
SWEEP_EVERY = 3600
"""Relecture de toutes les paires : un aller-retour entre deux relevés laisse la position
inchangée, donc invisible au contrôle des quantités."""


@dataclass(frozen=True)
class Position:
    symbol: str
    qty: float
    """Signée : négative pour un short."""
    entry: float
    mark: float

    @property
    def notional(self) -> float:
        return self.qty * self.mark

    @property
    def unrealized(self) -> float:
        return self.qty * (self.mark - self.entry)


@dataclass(frozen=True)
class Account:
    equity: float
    """Solde + PnL latent."""
    positions: dict[str, Position]


@dataclass(frozen=True)
class Fill:
    qty: float
    """Quantité signée réellement exécutée."""
    price: float
    fee: float


def round_step(qty: float, step: float) -> float:
    """Tronque vers zéro au pas de quantité, sans résidu binaire."""
    n = math.floor(abs(qty) / step + 1e-9)
    decimals = max(0, -math.floor(math.log10(step) + 1e-9)) if step < 1 else 0
    return math.copysign(round(n * step, decimals), qty) if n else 0.0


class Broker(ABC):
    """Contrat minimal du moteur de portefeuille.  Méthodes synchrones."""

    name: str
    capital: float | None = None
    """Part du compte allouée au bot ; nul : tout le compte."""

    @abstractmethod
    def prepare(self, symbols: Sequence[str], rules: Mapping[str, MarketRules]) -> list[str]:
        """Configure le compte ; rend les avertissements à signaler."""

    @abstractmethod
    def account(self, ticks: Mapping[str, Tick]) -> Account: ...

    @abstractmethod
    def market_order(self, symbol: str, qty: float, reduce_only: bool,
                     ticks: Mapping[str, Tick]) -> Fill: ...

    @abstractmethod
    def set_stops(self, stops: Mapping[str, float], account: Account) -> dict[str, float]:
        """Pose, côté exchange, un stop de clôture totale par position ouverte.

        Rend les stops réellement en place.
        Dernier filet si le serveur meurt ; ce n'est pas la sortie normale.
        """


class PaperBroker(Broker):
    """Compte simulé aux prix réels, frais, glissement et funding compris."""

    name = "papier"

    def __init__(self, store: Store, initial_balance: float):
        self._store = store
        state = store.get("paper") or {
            "balance": initial_balance, "positions": {}, "next_funding": {}, "stops": {}}
        self._s = state

    def prepare(self, symbols, rules) -> list[str]:
        return []

    def _save(self) -> None:
        self._store.set("paper", self._s)

    def account(self, ticks: Mapping[str, Tick]) -> Account:
        self._accrue_funding(ticks)
        self._trigger_stops(ticks)
        pos = {s: Position(s, p["qty"], p["entry"], ticks[s].mark)
               for s, p in self._s["positions"].items()}
        return Account(self._s["balance"] + sum(p.unrealized for p in pos.values()), pos)

    def _accrue_funding(self, ticks: Mapping[str, Tick]) -> None:
        now_ms, changed = time.time() * 1000, False
        for s, p in self._s["positions"].items():
            due = self._s["next_funding"].get(s)
            if due and now_ms >= due["ts"]:
                self._s["balance"] -= p["qty"] * ticks[s].mark * due["rate"]
                changed = True
            if due is None or now_ms >= due["ts"] or due["rate"] != ticks[s].funding_rate:
                self._s["next_funding"][s] = {"ts": ticks[s].next_funding_ms,
                                              "rate": ticks[s].funding_rate}
                changed = True
        if changed:
            self._save()

    def _trigger_stops(self, ticks: Mapping[str, Tick]) -> None:
        for s, stop in list(self._s["stops"].items()):
            p = self._s["positions"].get(s)
            if p and (ticks[s].mark <= stop if p["qty"] > 0 else ticks[s].mark >= stop):
                self.market_order(s, -p["qty"], True, ticks)

    def market_order(self, symbol, qty, reduce_only, ticks) -> Fill:
        p = self._s["positions"].get(symbol, {"qty": 0.0, "entry": 0.0})
        if reduce_only:
            if p["qty"] * qty >= 0:
                return Fill(0.0, ticks[symbol].mark, 0.0)
            qty = math.copysign(min(abs(qty), abs(p["qty"])), qty)
        price = ticks[symbol].mark * (1 + math.copysign(PAPER_SLIPPAGE, qty))
        fee = abs(qty) * price * FEE_TAKER
        old, new = p["qty"], p["qty"] + qty
        if old * qty < 0:
            closed = min(abs(qty), abs(old))
            self._s["balance"] += math.copysign(closed, old) * (price - p["entry"])
            entry = p["entry"] if old * new > 0 else price
        else:
            entry = (p["entry"] * abs(old) + price * abs(qty)) / abs(new)
        self._s["balance"] -= fee
        if abs(new) < 1e-12:
            for k in ("positions", "next_funding", "stops"):
                self._s[k].pop(symbol, None)
        else:
            self._s["positions"][symbol] = {"qty": new, "entry": entry}
        self._save()
        return Fill(qty, price, fee)

    def set_stops(self, stops, account) -> dict[str, float]:
        self._s["stops"] = dict(stops)
        self._save()
        return dict(stops)


class BinanceBroker(Broker):
    """Binance USDS-M via CCXT.  ``sandbox: true`` → demo trading."""

    def __init__(self, cfg: ExchangeConfig, leverage: int, ledger: CapitalLedger | None = None):
        import ccxt

        self._ledger = ledger
        self.capital = ledger.capital if ledger else None
        self._funding_at = self._sweep_at = 0.0

        self.name = "démo" if cfg.sandbox else "réel"
        self._leverage = leverage
        self._x = ccxt.binance({
            "apiKey": cfg.api_key, "secret": cfg.api_secret,
            "enableRateLimit": True, "timeout": 30_000,
            # Ne charger que l'USDS-M : par défaut CCXT interroge aussi le Spot et le
            # COIN-M, et une lenteur de ces API sans rapport bloquerait le démarrage.
            "options": {"defaultType": "future", "fetchMarkets": {"types": ["linear"]}},
        })
        if cfg.sandbox:
            # Méthode native : une substitution manuelle d'URL laisse CCXT appeler
            # le Spot de production et échouer en -2008.
            self._x.enable_demo_trading(True)
        self._stops: dict[str, float] = {}

    @staticmethod
    def _unified(symbol: str) -> str:
        return f"{symbol.removesuffix('USDT')}/USDT:USDT"

    def prepare(self, symbols, rules) -> list[str]:
        self._symbols = list(symbols)
        self._x.load_markets()
        if self._x.fetch_position_mode(None, {"subType": "linear"})["hedged"]:
            raise ValueError("Compte en mode hedge : passez-le en « One-way » dans Binance")
        positions = [p for p in self._x.fetch_positions() if float(p["contracts"] or 0)]
        if self._ledger and not self._ledger.opened:
            # Avant tout réglage de marge ou de levier : ces positions ne sont pas à nous.
            taken = [p["info"]["symbol"] for p in positions if p["info"]["symbol"] in self._symbols]
            if taken:
                raise ValueError(
                    f"Capital alloué : position déjà ouverte sur {', '.join(sorted(taken))}. Le bot la "
                    "prendrait pour la sienne et la modifierait. Fermez-la ou retirez la paire.")
            now_ms = int(self._x.fetch_time())
            self._ledger.open(self._snapshot()[0], now_ms)
        for s in symbols:
            u = self._unified(s)
            try:
                self._x.set_margin_mode("cross", u)
            except Exception as e:
                # -4046 : déjà dans ce mode.
                if "-4046" not in str(e):
                    logger.warning("Mode de marge inchangé sur %s : %s", s, e)
            self._x.set_leverage(self._leverage, u)
        foreign = [p["info"]["symbol"] for p in positions if p["info"]["symbol"] not in self._symbols]
        if foreign and self._ledger:
            return [f"Compte partagé : {len(foreign)} position(s) étrangère(s) au bot, exclue(s) de "
                    "ses calculs. La marge reste commune : une forte perte de leur côté peut "
                    "liquider aussi les positions du bot."]
        if foreign:
            return [f"Compte partagé : {len(foreign)} position(s) étrangère(s) au bot "
                    f"({', '.join(foreign[:5])}…). Leur PnL compte dans l'équité et dans "
                    "les limites de perte ; un compte dédié est préférable."]
        return []

    def account(self, ticks) -> Account:
        if self._ledger:
            equity = self._virtual_equity()
        else:
            equity = float(self._x.fetch_balance()["info"]["totalMarginBalance"])
        pos = {}
        for p in self._x.fetch_positions([self._unified(s) for s in self._symbols]):
            qty = float(p["contracts"] or 0) * float(p.get("contractSize") or 1)
            if not qty:
                continue
            s = p["info"]["symbol"]
            if p["side"] == "short":
                qty = -qty
            pos[s] = Position(s, qty, float(p["entryPrice"]), ticks[s].mark)
        return Account(equity, pos)

    def _snapshot(self) -> tuple[float, dict[str, float], float]:
        """Solde USDT, quantités et latent des paires du bot, tirés d'une **même** réponse :
        lus à deux instants, une clôture entre les deux passerait pour une perte."""
        info = self._x.fetch_balance()["info"]
        mine = [p for p in info["positions"] if p["symbol"] in self._symbols]
        return (sum(float(a["walletBalance"]) for a in info["assets"] if a["asset"] == "USDT"),
                {p["symbol"]: float(p["positionAmt"]) for p in mine},
                sum(float(p["unrealizedProfit"]) for p in mine))

    def _virtual_equity(self) -> float:
        now = time.time()
        if now - self._funding_at >= FUNDING_EVERY:
            self._ledger.add_funding(self._x.fapiPrivateGetIncome)
            self._funding_at = now
        if now - self._sweep_at >= SWEEP_EVERY:
            for s in self._symbols:
                self._ledger.add_trades(s, int(now * 1000), self._x.fapiPrivateGetUserTrades)
            self._sweep_at = now
        for wait in (*TRADE_WAITS, None):
            _, quantities, unrealized = self._snapshot()
            missing = self._ledger.mismatched(quantities)
            if not missing:
                return self._ledger.equity(unrealized)
            for s in missing:
                self._ledger.add_trades(s, int(time.time() * 1000), self._x.fapiPrivateGetUserTrades)
            if not self._ledger.mismatched(quantities):
                return self._ledger.equity(unrealized)
            if wait is not None:
                time.sleep(wait)
        # Mieux vaut une itération en échec, signalée et reprise, qu'une équité fausse
        # qui déclencherait ou masquerait un arrêt de sécurité.
        raise RuntimeError(f"Exécutions non publiées par Binance : {', '.join(missing)}")

    def market_order(self, symbol, qty, reduce_only, ticks) -> Fill:
        u = self._unified(symbol)
        cid = f"icarus-{uuid.uuid4().hex[:20]}"
        params = {"newClientOrderId": cid}
        if reduce_only:
            params["reduceOnly"] = True
        side = "buy" if qty > 0 else "sell"
        try:
            o = self._x.create_order(u, "market", side, abs(qty), None, params)
        except Exception as e:
            import ccxt
            if not isinstance(e, ccxt.NetworkError):
                raise
            # Réponse perdue : l'ordre est peut-être passé.  On le cherche par notre
            # identifiant au lieu de le renvoyer et de doubler la position.
            time.sleep(1)
            o = self._x.fetch_order(cid, u, {"origClientOrderId": cid})
        for _ in range(10):
            if o.get("status") == "closed" and o.get("average"):
                break
            time.sleep(0.3)
            o = self._x.fetch_order(o["id"], u)
        filled = float(o.get("filled") or 0)
        price = float(o.get("average") or ticks[symbol].mark)
        return Fill(math.copysign(filled, qty), price, filled * price * FEE_TAKER)

    def set_stops(self, stops, account) -> dict[str, float]:
        """Ne touche qu'aux stops qui changent ; un échec remonte au moteur."""
        for s in set(self._stops) | set(stops):
            u = self._unified(s)
            old, new = self._stops.get(s), stops.get(s)
            if old is not None and new is not None and abs(new / old - 1) < 0.02:
                continue
            for o in self._x.fetch_open_orders(u, params={"trigger": True}):
                self._x.cancel_order(o["id"], u, {"trigger": True})
            self._stops.pop(s, None)
            if new is None:
                continue
            side = "sell" if account.positions[s].qty > 0 else "buy"
            price = float(self._x.price_to_precision(u, new))
            # Pas de reduceOnly : Binance le refuse avec closePosition (implicite).
            self._x.create_order(u, "STOP_MARKET", side, None, None, {
                "stopPrice": price, "closePosition": True, "workingType": "MARK_PRICE"})
            self._stops[s] = new
        return dict(self._stops)
