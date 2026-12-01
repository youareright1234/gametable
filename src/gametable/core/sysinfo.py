"""Systemwerte für die Admin-Seite, direkt aus /proc und /sys (ohne vcgencmd/Subprozesse)."""

from __future__ import annotations

import os
import resource
from glob import glob
from pathlib import Path


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def cpu_temp_c() -> float | None:
    raw = _read("/sys/class/thermal/thermal_zone0/temp")
    return round(int(raw) / 1000, 1) if raw and raw.lstrip("-").isdigit() else None


def undervoltage_now() -> bool | None:
    """Unterspannungs-Alarm der Raspberry-Pi-Firmware (hwmon in0_lcrit_alarm)."""
    for path in glob("/sys/devices/platform/soc/soc:firmware/raspberrypi-hwmon/hwmon/*/in0_lcrit_alarm"):
        raw = _read(path)
        if raw is not None:
            return raw == "1"
    return None


def uptime_s() -> float | None:
    raw = _read("/proc/uptime")
    return float(raw.split()[0]) if raw else None


def memory_mb() -> dict[str, float] | None:
    raw = _read("/proc/meminfo")
    if not raw:
        return None
    info = {}
    for line in raw.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
            info[key] = int(rest.split()[0]) / 1024
    return {k: round(v) for k, v in info.items()}


def process_rss_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def current_rss_mb() -> float | None:
    raw = _read(f"/proc/{os.getpid()}/statm")
    if not raw:
        return None
    return round(int(raw.split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2**20, 1)


def snapshot() -> dict:
    load = os.getloadavg()
    return {"temp_c": cpu_temp_c(), "undervoltage": undervoltage_now(), "uptime_s": uptime_s(),
            "load": [round(v, 2) for v in load], "memory_mb": memory_mb(),
            "rss_mb": current_rss_mb(), "rss_peak_mb": process_rss_mb()}
