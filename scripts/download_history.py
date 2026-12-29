#!/usr/bin/env python3
"""scripts/download_history.py — Historique long (bougies 1h + funding), Futures USDS-M.

Alimente la recherche multi-années (``icarus/research/slow.py``).
Données publiques, aucune clé nécessaire.  Écrit dans ``icarus/cache/long/`` :
``<SYM>_1h.csv`` et ``<SYM>_funding.csv``.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://fapi.binance.com/fapi/v1"
OUT = Path(__file__).resolve().parent.parent / "icarus" / "cache" / "long"
# Paires déjà liquides en 2021 : les choisir sur leur succès ultérieur
# introduirait un biais de survie encore plus fort que celui qui reste.
SYMBOLS = ("BTC ETH BNB SOL XRP DOGE ADA AVAX LINK LTC DOT BCH ETC ATOM UNI "
           "FIL AAVE NEAR TRX XLM").split()


def get(path: str, **params) -> list:
    url = f"{BASE}/{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(6):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                if int(r.headers.get("x-mbx-used-weight-1m", 0)) > 1500:
                    time.sleep(20)
                return json.load(r)
        except Exception as e:  # réseau ou limite de débit : on patiente
            print(f"   nouvelle tentative ({e})", flush=True)
            time.sleep(5 * (attempt + 1))
    raise SystemExit(f"Échec persistant : {path} {params}")


def paginate(path: str, key: str, start: int, end: int, **params) -> list:
    rows: list = []
    while start < end:
        chunk = get(path, startTime=start, endTime=end, **params)
        if not chunk:
            break
        rows += chunk
        last = chunk[-1][0] if isinstance(chunk[-1], list) else chunk[-1][key]
        if last < start:
            break
        start = last + 1
        if len(chunk) < params["limit"]:
            break
        time.sleep(0.15)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--start", default="2021-01-01")
    ap.add_argument("--force", action="store_true", help="Retélécharge même si en cache")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    start = int(time.mktime(time.strptime(args.start, "%Y-%m-%d"))) * 1000
    # On s'arrête à la dernière heure pleine : une bougie en cours fausserait la fin.
    end = int(time.time() // 3600 * 3600 * 1000) - 1

    for s in args.symbols.split(","):
        sym = s.strip().upper() + "USDT"
        if (OUT / f"{sym}_funding.csv").exists() and not args.force:
            print(f"{sym}: déjà en cache", flush=True)
            continue
        kl = paginate("klines", "", start, end, symbol=sym, interval="1h", limit=1500)
        with open(OUT / f"{sym}_1h.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["timestamp_ms", "open", "high", "low", "close", "volume"])
            w.writerows(k[:6] for k in kl)
        fr = paginate("fundingRate", "fundingTime", start, end, symbol=sym, limit=1000)
        with open(OUT / f"{sym}_funding.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["timestamp_ms", "rate"])
            w.writerows((r["fundingTime"], r["fundingRate"]) for r in fr)
        print(f"{sym}: {len(kl)} bougies 1h, {len(fr)} fundings", flush=True)


if __name__ == "__main__":
    main()
