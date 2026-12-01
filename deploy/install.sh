#!/usr/bin/env bash
# Einmalige Einrichtung des Autostarts (ARCHITECTURE.md 7.4, 8.1):
#   sudo deploy/install.sh
# - Pakete, Benutzer "gametable" (Gruppen spi, gpio, audio)
# - /etc/gametable/config.toml (aus config/pi.toml, nur wenn noch nicht vorhanden)
# - Boot-Einstellungen für SPI/Ton prüfen und fehlende ergänzen (mit Sicherungskopie)
# - WLAN-Stromsparen aus, Log dauerhaft (journald), systemd-Dienst einrichten, erstes Release
# Mehrfaches Ausführen schadet nicht.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
BOOT=/boot/firmware
REBOOT=0

if [[ $EUID -ne 0 ]]; then
    echo "Bitte mit sudo starten: sudo $0" >&2
    exit 1
fi

echo "→ Pakete"
apt-get install -y -q python3-venv python3-spidev rsync iw >/dev/null

echo "→ Benutzer gametable"
if ! id gametable >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/gametable --create-home \
        --shell /usr/sbin/nologin gametable
fi
usermod -aG spi,gpio,audio gametable

echo "→ Konfiguration"
mkdir -p /etc/gametable
if [[ ! -f /etc/gametable/config.toml ]]; then
    install -m 644 "$REPO/config/pi.toml" /etc/gametable/config.toml
    echo "   /etc/gametable/config.toml angelegt (aus config/pi.toml)"
else
    echo "   /etc/gametable/config.toml existiert – bleibt unverändert"
fi

echo "→ Boot-Einstellungen"
while IFS= read -r line; do
    [[ -z "$line" || "$line" == \#* ]] && continue
    if ! grep -qxF "$line" "$BOOT/config.txt"; then
        [[ $REBOOT -eq 0 ]] && cp "$BOOT/config.txt" "$BOOT/config.txt.bak-gametable"
        printf '%s\n' "$line" >> "$BOOT/config.txt"
        echo "   ergänzt: $line"
        REBOOT=1
    fi
done < "$REPO/deploy/boot/config.txt.snippet"
param="$(tr -d '\n' < "$REPO/deploy/boot/cmdline.txt.snippet")"
if ! grep -qw "$param" "$BOOT/cmdline.txt"; then
    cp "$BOOT/cmdline.txt" "$BOOT/cmdline.txt.bak-gametable"
    sed -i "1 s/\$/ $param/" "$BOOT/cmdline.txt"     # cmdline.txt ist genau eine Zeile
    echo "   ergänzt: $param"
    REBOOT=1
fi

echo "→ WLAN-Stromsparen aus"
install -m 644 "$REPO/deploy/networkmanager/conf.d/gametable-wifi-powersave.conf" \
    /etc/NetworkManager/conf.d/gametable-wifi-powersave.conf
iw dev wlan0 set power_save off 2>/dev/null || true
systemctl reload NetworkManager 2>/dev/null || true

echo "→ Ausschalten über die Admin-Seite erlauben (polkit)"
install -m 644 "$REPO/deploy/polkit/50-gametable-power.rules" /etc/polkit-1/rules.d/50-gametable-power.rules
install -d -o gametable -g gametable -m 755 /var/lib/gametable     # gespeicherte Einstellungen

echo "→ Log dauerhaft speichern (journald, höchstens 50 MB)"
install -d -m 755 /etc/systemd/journald.conf.d
install -m 644 "$REPO/deploy/journald/50-gametable.conf" /etc/systemd/journald.conf.d/50-gametable.conf
install -d -g systemd-journal -m 2755 /var/log/journal
systemctl restart systemd-journald
sleep 1                                   # direkt nach dem Neustart griff --flush am 2026-11-15 nicht
journalctl --flush || true
if journalctl --header 2>/dev/null | grep -q "File path: /var/log/journal"; then
    echo "  Journal liegt jetzt in /var/log/journal"
else
    echo "  WARNUNG: Journal noch im RAM – 'sudo journalctl --flush' oder neu starten" >&2
fi

echo "→ systemd-Dienst"
install -m 644 "$REPO/deploy/systemd/gametable-core.service" /etc/systemd/system/gametable-core.service
systemctl daemon-reload
systemctl enable gametable-core

echo "→ Release"
"$REPO/deploy/release.sh"
if [[ $REBOOT -eq 1 ]]; then
    echo
    echo "Boot-Einstellungen wurden geändert. Bitte neu starten: sudo reboot"
    echo "Danach startet GameTable automatisch (Port 80)."
else
    echo
    echo "GameTable läuft als Dienst. Logs: journalctl -u gametable-core -f"
fi
