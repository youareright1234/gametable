"""Alle Nicht-Python-Dateien des Pakets müssen von package-data erfasst sein,
sonst fehlen sie nach `pip install` in /opt/gametable (Fehler vom 2026-10-28)."""

import tomllib
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "gametable"


def test_package_data_covers_all_assets():
    patterns = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["gametable"]
    missing = []
    for path in PKG.rglob("*"):
        if path.is_dir() or path.suffix in (".py", ".pyc") or "__pycache__" in path.parts:
            continue
        rel = PurePosixPath(path.relative_to(PKG).as_posix())
        if not any(rel.full_match(p) for p in patterns):
            missing.append(str(rel))
    assert not missing, f"Nicht in package-data: {missing}"


def test_controller_classes_have_styles():
    """Jede Klasse, die ein Controller aus seinem HTML per querySelector holt, hat eine Regel in style.css."""
    import re
    from pathlib import Path

    import gametable

    games = Path(gametable.__file__).parent / "games"
    for js in games.glob("*/controller/index.js"):
        css = (js.parent / "style.css").read_text()
        for cls in set(re.findall(r'querySelector\("\.([a-z]{3,4}-(?:ring|knob|pad))"\)', js.read_text())):
            assert f".{cls}" in css, f"{js.parent.parent.name}: .{cls} fehlt in style.css"
