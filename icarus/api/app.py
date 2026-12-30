"""icarus.api.app — Façade HTTP/WebSocket du moteur live.

Aucune clé d'exchange ne transite par ici, dans un sens comme dans l'autre : l'app
ne connaît que le jeton de l'API.
"""

from __future__ import annotations

import asyncio
import hmac
import time

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect

from icarus.live.engine import LiveEngine
from icarus.live.store import Store

MIN_TOKEN_LENGTH = 32


def create_app(engine: LiveEngine, store: Store, token: str, push_seconds: float = 2.0) -> FastAPI:
    if len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(
            f"ICARUS_API_TOKEN absent ou trop court (minimum {MIN_TOKEN_LENGTH} caractères). "
            'Générer : python -c "import secrets; print(secrets.token_urlsafe(32))"')

    expected = f"Bearer {token}".encode()

    def authorized(header: str | None) -> bool:
        return hmac.compare_digest((header or "").encode(), expected)

    def auth(authorization: str | None = Header(default=None)) -> None:
        if not authorized(authorization):
            raise HTTPException(401, "Jeton invalide")

    # Pas de documentation interactive : elle décrirait l'API à qui scanne le port.
    app = FastAPI(title="Icarus", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health() -> dict:
        """Sonde sans authentification : dit seulement si le moteur tourne."""
        state = engine.status()["state"]
        if state == "error":
            raise HTTPException(503, "moteur en erreur")
        return {"status": "ok"}

    @app.get("/api/v1/status", dependencies=[Depends(auth)])
    def status() -> dict:
        return engine.status()

    @app.get("/api/v1/positions", dependencies=[Depends(auth)])
    def positions() -> list[dict]:
        return engine.positions()

    @app.get("/api/v1/fills", dependencies=[Depends(auth)])
    def fills(limit: int = Query(100, ge=1, le=500), before_id: int | None = Query(None, ge=1),
              symbol: str | None = Query(None, max_length=30)) -> list[dict]:
        return store.fills(limit, before_id, symbol)

    @app.get("/api/v1/events", dependencies=[Depends(auth)])
    def events(limit: int = Query(100, ge=1, le=500), after_id: int = Query(0, ge=0),
               before_id: int | None = Query(None, ge=1)) -> list[dict]:
        return store.events(limit, after_id, before_id)

    @app.get("/api/v1/equity", dependencies=[Depends(auth)])
    def equity(days: float = Query(7, gt=0, le=3650)) -> list[dict]:
        return store.equity_curve(time.time() - days * 86_400)

    @app.get("/api/v1/stats", dependencies=[Depends(auth)])
    def stats() -> dict:
        result = engine.stats()
        if result is None:
            raise HTTPException(503, "Le bot démarre, bilan bientôt disponible")
        return result

    @app.get("/api/v1/targets", dependencies=[Depends(auth)])
    def targets() -> list[dict]:
        return engine.targets()

    @app.get("/api/v1/settings", dependencies=[Depends(auth)])
    def settings() -> dict:
        return engine.settings()

    @app.post("/api/v1/control/pause", dependencies=[Depends(auth)])
    async def pause() -> dict:
        engine.pause()
        return engine.status()

    @app.post("/api/v1/control/resume", dependencies=[Depends(auth)])
    async def resume() -> dict:
        await engine.resume()
        return engine.status()

    @app.post("/api/v1/control/flatten", dependencies=[Depends(auth)])
    async def flatten() -> dict:
        try:
            await engine.flatten()
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e
        return engine.status()

    @app.websocket("/api/v1/ws")
    async def ws(sock: WebSocket) -> None:
        if not authorized(sock.headers.get("authorization")):
            await sock.close(code=4401)
            return
        await sock.accept()
        try:
            while True:
                await sock.send_json({"status": engine.status(), "positions": engine.positions()})
                await asyncio.sleep(push_seconds)
        except (WebSocketDisconnect, RuntimeError):
            pass

    return app
