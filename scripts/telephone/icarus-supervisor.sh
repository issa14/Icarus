#!/data/data/com.termux/files/usr/bin/bash
# Relance le bot tant que ~/icarus.stop n'existe pas.
LOG="$HOME/icarus.log"; STOP="$HOME/icarus.stop"
MIN="${ICARUS_MIN_DELAY:-10}"; MAX=300
exec 9>"$HOME/.icarus-supervisor.lock"
flock -n 9 || { echo "superviseur déjà actif"; exit 0; }
termux-wake-lock
say() { echo "$(date '+%F %T') [superviseur] $*" >> "$LOG"; }
delay=$MIN
while [ ! -e "$STOP" ]; do
  if [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 10000000 ]; then mv "$LOG" "$LOG.1"; fi
  say "démarrage"
  began=$(date +%s)
  proot-distro login debian -- /root/icarus/run-once.sh >> "$LOG" 2>&1 9>&-
  code=$?
  ran=$(( $(date +%s) - began ))
  say "arrêt, code $code après ${ran}s"
  [ "$code" -eq 78 ] && break
  [ -e "$STOP" ] && break
  if [ "$ran" -gt 600 ]; then delay=$MIN; fi
  sleep "$delay"
  delay=$(( delay * 2 > MAX ? MAX : delay * 2 ))
done
say "superviseur terminé"
termux-wake-unlock
