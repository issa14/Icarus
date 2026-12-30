"""Disponibilité et rebalancements du bot, d'après sa base SQLite.

    python uptime.py data/icarus_paper.db [heures]

La courbe d'équité reçoit un point toutes les ~5 min : un trou = un bot arrêté ou sans réseau.
"""
import sqlite3
import sys
import time

MAX_GAP = 900
BENIN = 3600  # UTC+1, sans heure d'été
DUE = 4 * 3600  # échéance quotidienne : 04 h 00 UTC


def local(ts):
    return time.strftime("%d/%m %H:%M", time.gmtime(ts + BENIN))


hours = float(sys.argv[2]) if len(sys.argv) > 2 else 48
now = time.time()
since = now - hours * 3600
db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
ts = [r[0] for r in db.execute("SELECT ts FROM equity WHERE ts >= ? ORDER BY ts", (since,))]
# Bot déjà en service avant la fenêtre : une panne à son tout début doit compter.
if db.execute("SELECT 1 FROM equity WHERE ts < ? LIMIT 1", (since,)).fetchone():
    ts.insert(0, since)
if not ts:
    raise SystemExit("aucune mesure")

points = ts + [now]
gaps = [(a, b - a) for a, b in zip(points, points[1:]) if b - a > MAX_GAP]
total = now - points[0]
up = 100 * (1 - sum(g for _, g in gaps) / total) if total else 100
print(f"{total / 3600:.1f} h observées sur {hours:g} demandées, "
      f"disponibilité {up:.1f} %, {len(gaps)} trou(s) > 15 min")
for start, gap in gaps:
    print(f"  trou   {local(start)} : {gap / 60:.0f} min")
for t, msg in db.execute("SELECT ts, message FROM events WHERE ts >= ? AND "
                         "message LIKE 'Rebalancement%' ORDER BY ts", (since,)):
    late = (t - DUE) % 86400 / 60
    print(f"  {local(t)} ({late:.0f} min après l'échéance) {msg[:110]}")
