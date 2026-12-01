#!/usr/bin/env bash
# Entwicklung: laufenden Dienst stoppen (SPI-Geräte kann nur ein Prozess belegen) und die
# Arbeitskopie im Vordergrund mit Auto-Reload starten. Simulator: http://<hostname>.local:8000/sim
# Nach Strg+C wird der Dienst wieder gestartet, falls er vorher lief.
set -euo pipefail
cd "$(dirname "$0")/.."

WAS_ACTIVE=0
if systemctl is-active --quiet gametable-core 2>/dev/null; then
    echo "Stoppe gametable-core …"
    sudo systemctl stop gametable-core
    WAS_ACTIVE=1
fi

if [[ ! -x .venv/bin/python ]]; then
    echo "Keine venv gefunden. Einmalig einrichten:" >&2
    echo "  python3 -m venv --system-site-packages .venv && .venv/bin/pip install -e '.[dev,audio]'" >&2
    exit 1
fi

restart_service() {
    if [[ $WAS_ACTIVE -eq 1 ]]; then
        echo "Starte gametable-core wieder …"
        sudo systemctl start gametable-core
    fi
}
trap restart_service EXIT

echo "Simulator: http://$(hostname).local:8000/sim"
.venv/bin/python -m gametable --config "${GAMETABLE_CONFIG:-config/dev.toml}" --reload "$@" || true
