#!/bin/bash
# Lance une instance du bot. Le verrou interdit d'en avoir deux.
cd "${ICARUS_DIR:-/root/icarus}" || exit 1
set -a; . ./.env; set +a
unset ICARUS_ALLOW_REAL_MONEY
export TZ=WAT-1   # journal à l'heure du Bénin ; la stratégie calcule en UTC
if ! .venv/bin/python - <<'PY'
import sys, yaml
cfg = yaml.safe_load(open("config.yaml")) or {}
sys.exit((cfg.get("exchange") or {}).get("sandbox") is not True)
PY
then
  echo "REFUS : exchange.sandbox doit valoir true sur ce téléphone"
  exit 78
fi
exec flock -n -F -E 75 data/.lock .venv/bin/python main.py --db data/icarus.db
