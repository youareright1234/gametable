#!/usr/bin/env bash
# netd einrichten: GameTable übernimmt danach das WLAN (wlan0) – Hotspot, Captive-Portal, Offline-Modus.
#   sudo deploy/install-netd.sh
# Voraussetzung: deploy/install.sh wurde schon ausgeführt. Der Pi sollte per LAN-Kabel erreichbar sein,
# denn beim Wechsel in den Hotspot bricht jede Verbindung über WLAN ab (ARCHITECTURE.md 8.1).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG=/etc/gametable/config.toml

if [[ $EUID -ne 0 ]]; then
    echo "Bitte mit sudo starten: sudo $0" >&2
    exit 1
fi
if [[ ! -x /opt/gametable/venv/bin/python || ! -f "$CONFIG" ]]; then
    echo "Zuerst sudo deploy/install.sh ausführen." >&2
    exit 1
fi

if [[ "$(cat /sys/class/net/eth0/operstate 2>/dev/null)" != "up" ]]; then
    echo "WARNUNG: eth0 (LAN-Kabel) ist nicht verbunden."
    echo "Findet der Tisch kein bekanntes WLAN, startet er den Hotspot – SSH und VS Code über WLAN brechen dann ab."
    read -r -p "Trotzdem fortfahren? (ja/nein) " answer
    [[ "$answer" == "ja" ]] || exit 1
fi

echo "→ DNS-Wildcard für den Hotspot"
install -D -m 644 "$REPO/deploy/networkmanager/dnsmasq-shared.d/gametable.conf" \
    /etc/NetworkManager/dnsmasq-shared.d/gametable.conf

echo "→ netd im core einschalten ($CONFIG: [netd] mode = \"socket\")"
cp "$CONFIG" "$CONFIG.bak-netd"
if grep -q '^\[netd\]' "$CONFIG"; then
    if sed -n '/^\[netd\]/,/^\[/p' "$CONFIG" | grep -q '^mode *='; then
        sed -i '/^\[netd\]/,/^\[/ s/^mode *=.*/mode = "socket"/' "$CONFIG"
    else
        sed -i '/^\[netd\]/a mode = "socket"' "$CONFIG"
    fi
else
    printf '\n[netd]\nmode = "socket"\n' >> "$CONFIG"
fi
/opt/gametable/venv/bin/python -c "from gametable.config import load_config; load_config('$CONFIG')" \
    || { echo "Konfiguration ungültig – stelle $CONFIG.bak-netd wieder her" >&2; cp "$CONFIG.bak-netd" "$CONFIG"; exit 1; }

echo "→ systemd-Dienst gametable-netd"
install -m 644 "$REPO/deploy/systemd/gametable-netd.service" /etc/systemd/system/gametable-netd.service
systemctl daemon-reload
systemctl enable --now gametable-netd
systemctl restart gametable-core

sleep 3
echo
systemctl --no-pager --lines=8 status gametable-netd || true
echo
echo "netd läuft. Zustand: curl -s http://localhost/api/net"
echo "Logs: journalctl -u gametable-netd -f"
