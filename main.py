#!/usr/bin/env python3
"""main.py — Démarre le moteur live, l'API et Telegram dans une même boucle.

    ICARUS_API_TOKEN=... python main.py [--config config.yaml] [--no-api]

Par défaut : compte papier local, aucune clé nécessaire.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys

from icarus.config.loader import generate_example_config, load_config
from icarus.config.models import BaseConfig
from icarus.live.broker import BinanceBroker, Broker, PaperBroker
from icarus.live.capital import CapitalLedger
from icarus.live.engine import LiveEngine
from icarus.live.market import MarketData
from icarus.live.store import Store
from icarus.monitoring.telegram import TelegramBot

logger = logging.getLogger("icarus")

REAL_MONEY_ENV = "ICARUS_ALLOW_REAL_MONEY"


def build_broker(cfg: BaseConfig, store: Store) -> Broker:
    if cfg.portfolio.broker == "paper":
        return PaperBroker(store, cfg.portfolio.paper_balance)
    # Deux verrous indépendants : une faute de frappe dans le YAML ne doit pas
    # suffire à engager de l'argent.
    if not cfg.exchange.sandbox and os.environ.get(REAL_MONEY_ENV) != "yes":
        raise SystemExit(
            f"exchange.sandbox est à false : argent réel. Refusé sans {REAL_MONEY_ENV}=yes.")
    p = cfg.portfolio
    ledger = CapitalLedger(store, p.capital, p.symbols) if p.capital else None
    return BinanceBroker(cfg.exchange, p.leverage, ledger)


def database_path(cfg: BaseConfig) -> str:
    """Base distincte par mode et par capital alloué : l'historique papier ne doit jamais
    se mélanger à celui d'un vrai compte, et un changement de capital passerait pour un
    gain ou une perte (pic d'équité, limites, exécutions)."""
    p = cfg.portfolio
    mode = "paper" if p.broker == "paper" else ("demo" if cfg.exchange.sandbox else "real")
    root, ext = os.path.splitext(p.db_path)
    return f"{root}_{mode}{f'_{p.capital:g}' if p.capital else ''}{ext}"


def register_commands(bot: TelegramBot, engine: LiveEngine) -> None:
    async def status(*_):
        s = engine.status()
        return (f"<b>{s['state']}</b> ({s['mode']})\nÉquité : {s['equity'] or 0:.2f} $\n"
                f"Jour : {s['daily_pnl']:+.2f} $ ({s['daily_pnl_pct']:+.2f} %)\n"
                f"Positions : {s['open_positions']} · exposition {s['gross_exposure']:.0%}")

    async def positions(*_):
        return "\n".join(f"{p['symbol']} {p['side']} {p['notional']:.2f} $ "
                         f"({p['unrealized_pnl']:+.2f} $)" for p in engine.positions()) or "Aucune position"

    async def pause(*_):
        engine.pause()

    async def resume(*_):
        await engine.resume()

    async def flatten(*_):
        await engine.flatten()

    for name, fn in {"status": status, "positions": positions, "pause": pause,
                     "resume": resume, "flatten": flatten}.items():
        bot.register_command(name, fn)


async def run(cfg: BaseConfig, with_api: bool) -> None:
    store = Store(database_path(cfg))

    bot = TelegramBot(cfg.telegram)
    engine = LiveEngine(cfg.portfolio, build_broker(cfg, store), MarketData(), store,
                        notify=bot.send_text if bot.is_available else None)
    if bot.is_available:
        register_commands(bot, engine)
        await bot.start_bot()

    tasks = [asyncio.create_task(engine.run(), name="moteur")]
    server = None
    if with_api and cfg.api.enabled:
        import uvicorn

        from icarus.api.app import create_app

        app = create_app(engine, store, os.environ.get("ICARUS_API_TOKEN", ""))
        server = uvicorn.Server(uvicorn.Config(
            app, host=cfg.api.host, port=cfg.api.port, log_level="warning"))
        server.install_signal_handlers = lambda: None
        server.capture_signals = _no_capture
        tasks.append(asyncio.create_task(server.serve(), name="api"))
        logger.info("API sur http://%s:%d", cfg.api.host, cfg.api.port)

    def shutdown() -> None:
        engine.stop()
        if server:
            server.should_exit = True

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, shutdown)
        except NotImplementedError:  # Windows
            pass
    try:
        # Si l'un des deux tombe, on arrête tout : le superviseur redémarre un
        # processus sain, plutôt qu'un bot aveugle ou une API sans moteur.
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        shutdown()
        await asyncio.gather(*tasks)
    finally:
        if bot.is_available:
            await bot.stop()
        store.close()


class _no_capture:
    """Uvicorn intercepterait SIGTERM et couperait l'API sans arrêter le moteur."""

    def __enter__(self): ...
    def __exit__(self, *_): ...


def main() -> int:
    ap = argparse.ArgumentParser(description="Icarus — moteur de portefeuille Futures")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    ap.add_argument("--generate-config", action="store_true", help="Écrit un exemple et quitte")
    ap.add_argument("--no-api", action="store_true")
    ap.add_argument("--host", help="Remplace api.host (0.0.0.0 dans le conteneur, derrière le proxy TLS)")
    ap.add_argument("--db", help="Remplace portfolio.db_path")
    args = ap.parse_args()

    if args.generate_config:
        if os.path.exists(args.config):
            raise SystemExit(f"{args.config} existe déjà — refus de l'écraser (il contient vos clés)")
        generate_example_config(args.config)
        return 0

    logging.basicConfig(level=args.log_level, stream=sys.stderr,
                        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s")
    for lib in ("ccxt", "urllib3", "websockets"):
        logging.getLogger(lib).setLevel(logging.WARNING)
    cfg = load_config(args.config)
    cfg.api.host = args.host or cfg.api.host
    cfg.portfolio.db_path = args.db or cfg.portfolio.db_path
    asyncio.run(run(cfg, not args.no_api))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
