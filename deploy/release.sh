#!/usr/bin/env bash
# Arbeitskopie → /opt/gametable übertragen, Abhängigkeiten installieren, Dienst neu starten.
#   sudo deploy/release.sh
# Die Konfiguration in /etc/gametable/config.toml bleibt unverändert.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
TARGET=/opt/gametable

if [[ $EUID -ne 0 ]]; then
    echo "Bitte mit sudo starten: sudo $0" >&2
    exit 1
fi

echo "→ Kopiere $REPO nach $TARGET/app"
mkdir -p "$TARGET/app"
rsync -a --delete \
    --exclude '__pycache__' --exclude '*.egg-info' \
    "$REPO/pyproject.toml" "$REPO/src" "$REPO/config" "$TARGET/app/"

if [[ ! -x "$TARGET/venv/bin/python" ]]; then
    echo "→ Lege venv an (mit Systempaketen für spidev)"
    python3 -m venv --system-site-packages "$TARGET/venv"
    "$TARGET/venv/bin/pip" install -q --upgrade pip
fi

echo "→ Installiere gametable mit Ton-Unterstützung"
"$TARGET/venv/bin/pip" install -q --upgrade "$TARGET/app[audio]"
"$TARGET/venv/bin/python" -c "import gametable; print('   Version', gametable.__version__)"

# Probestart ohne Hardware: Konfiguration prüfen und App aufbauen (Routen, Spiele, Dateien).
# Schlägt das fehl, bleibt der laufende Dienst unangetastet.
CONFIG=/etc/gametable/config.toml
[[ -f "$CONFIG" ]] || CONFIG="$TARGET/app/config/pi.toml"
echo "→ Probestart mit $CONFIG"
if ! "$TARGET/venv/bin/python" -c "
from gametable.app import create_app
from gametable.config import load_config
create_app(load_config('$CONFIG'))
print('   ok')
"; then
    echo "Probestart fehlgeschlagen – Dienst wird NICHT neu gestartet." >&2
    exit 1
fi

# Neue Einstellungen aus config/pi.toml, die in der installierten Konfiguration fehlen
if [[ "$CONFIG" == /etc/gametable/config.toml ]]; then
    "$TARGET/venv/bin/python" - "$CONFIG" "$TARGET/app/config/pi.toml" <<'PY' || true
import sys, tomllib
have, tmpl = (tomllib.load(open(p, "rb")) for p in sys.argv[1:3])
missing = [f"[{sec}] {key} = {val!r}" for sec, keys in tmpl.items() for key, val in keys.items()
           if key not in have.get(sec, {})]
if missing:
    print("   Hinweis: In", sys.argv[1], "fehlen neue Einstellungen (es gelten die Standardwerte):")
    for m in missing:
        print("     ", m)
PY
fi

if [[ -n "$(git -C "$REPO" status --porcelain 2>/dev/null)" ]]; then
    echo "   Hinweis: Die Arbeitskopie hat nicht committete Änderungen – sie sind mit übertragen."
fi
git -C "$REPO" log -1 --format='   Stand: %h %s' 2>/dev/null > "$TARGET/RELEASE" || true
cat "$TARGET/RELEASE" 2>/dev/null || true

if systemctl is-enabled --quiet gametable-core 2>/dev/null; then
    echo "→ Starte gametable-core neu"
    systemctl restart gametable-core
    PORT="$("$TARGET/venv/bin/python" -c "from gametable.config import load_config; print(load_config('$CONFIG').web.port)")"
    for _ in $(seq 30); do      # erst wenn der Webserver antwortet, läuft der Dienst wirklich
        if curl -fs -o /dev/null "http://localhost:$PORT/api/stats"; then
            echo "   läuft: http://$(hostname).local$([[ $PORT == 80 ]] || echo ":$PORT")/"
            exit 0
        fi
        sleep 1
    done
    echo "Dienst antwortet nach 30 s nicht. Letzte Log-Zeilen:" >&2
    journalctl -u gametable-core -n 30 --no-pager >&2
    exit 1
fi
