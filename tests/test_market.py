"""Client REST : la compression ne doit rien changer aux données lues."""

from __future__ import annotations

import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from icarus.live.market import MarketData

ROWS = [{"symbol": "BTCUSDT", "markPrice": "100.5", "lastFundingRate": "0.0001",
         "nextFundingTime": 123}]


@pytest.fixture(params=[True, False], ids=["gzip", "brut"])
def server(request):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Accept-Encoding"))
            body = json.dumps(ROWS).encode()
            self.send_response(200)
            if request.param:
                body = gzip.compress(body)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_): ...

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", seen
    httpd.shutdown()
    httpd.server_close()


def test_lit_les_prix_compresses_ou_non(server):
    url, seen = server
    tick = MarketData(url).ticks()["BTCUSDT"]
    assert (tick.mark, tick.funding_rate, tick.next_funding_ms) == (100.5, 0.0001, 123)
    assert seen == ["gzip"]
