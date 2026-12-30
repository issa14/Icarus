"""API : authentification et contrat consommé par l'app Android."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from icarus.api.app import create_app
from icarus.config.models import PortfolioConfig
from icarus.live.broker import PaperBroker
from icarus.live.engine import LiveEngine
from icarus.live.store import Store
from tests.test_live_engine import SYMBOLS, FakeMarket

TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(tmp_path):
    store = Store(str(tmp_path / "a.db"))
    engine = LiveEngine(PortfolioConfig(symbols=SYMBOLS, strategy="trois_primes"),
                        PaperBroker(store, 10_000), FakeMarket(), store)
    asyncio.run(engine._prepare())
    asyncio.run(engine.tick())
    return TestClient(create_app(engine, store, TOKEN, push_seconds=0.01))


GETS = ["status", "positions", "fills", "events", "equity", "stats", "targets", "settings"]
POSTS = ["control/pause", "control/resume", "control/flatten"]


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer faux"}, {"Authorization": TOKEN}])
def test_tout_est_ferme_sans_jeton(client, header):
    assert all(client.get(f"/api/v1/{p}", headers=header).status_code == 401 for p in GETS)
    assert all(client.post(f"/api/v1/{p}", headers=header).status_code == 401 for p in POSTS)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws", headers=header) as ws:
            ws.receive_json()


def test_jeton_trop_court_refuse(tmp_path):
    with pytest.raises(ValueError, match="trop court"):
        create_app(None, None, "court")


def test_lecture(client):
    for p in GETS:
        assert client.get(f"/api/v1/{p}", headers=AUTH).status_code == 200
    pos = client.get("/api/v1/positions", headers=AUTH).json()
    assert {p["side"] for p in pos} == {"long", "short"}
    assert client.get("/api/v1/equity", headers=AUTH).json()[0]["equity"] > 0


def test_commandes(client):
    assert client.post("/api/v1/control/flatten", headers=AUTH).json()["open_positions"] == 0
    assert client.get("/api/v1/positions", headers=AUTH).json() == []
    client.post("/api/v1/control/resume", headers=AUTH)
    client.post("/api/v1/control/pause", headers=AUTH)
    messages = [e["message"] for e in client.get("/api/v1/events", headers=AUTH).json()]
    assert messages[0].startswith("Pause") and messages[1] == "Reprise"


def test_websocket(client):
    with client.websocket_connect("/api/v1/ws", headers=AUTH) as ws:
        msg = ws.receive_json()
    assert msg["status"]["open_positions"] == len(msg["positions"]) == 2


def test_bornes(client):
    assert client.get("/api/v1/fills?limit=99999", headers=AUTH).status_code == 422
    assert client.get("/api/v1/fills?before_id=0", headers=AUTH).status_code == 422


def test_pagination_et_filtre(client):
    def fills(query):
        return client.get(f"/api/v1/fills?{query}", headers=AUTH).json()

    first = fills("limit=1")
    second = fills(f"limit=1&before_id={first[0]['id']}")
    assert second[0]["id"] < first[0]["id"]
    assert fills(f"before_id={second[0]['id']}") == []
    assert {f["symbol"] for f in fills(f"symbol={SYMBOLS[0]}")} == {SYMBOLS[0]}
    events = client.get("/api/v1/events", headers=AUTH).json()
    older = client.get(f"/api/v1/events?before_id={events[0]['id']}", headers=AUTH).json()
    assert older == events[1:]


def test_les_reglages_ne_montrent_aucun_secret(client):
    body = client.get("/api/v1/settings", headers=AUTH).text.lower()
    assert not any(word in body for word in ("key", "secret", "token", "password"))
