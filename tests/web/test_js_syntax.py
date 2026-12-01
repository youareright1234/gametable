"""Syntax aller Browser-Dateien prüfen (Shell, SDK, Admin, Portal, Controller der Spiele).

Ein Tippfehler in einer JS-Datei legt am Handy die ganze Seite lahm, die Python-Tests merken davon sonst nichts.
Braucht Node (`sudo apt install nodejs`); ohne Node wird die Syntaxprüfung übersprungen. Die Prüfungen am Ende
(IDs in index.html, Import-Pfade) laufen immer.

Achtung: `node --check datei.js` erkennt bei Modulen Syntaxfehler nicht zuverlässig (Node 20 rät den Modultyp und
meldet dann nichts). Deshalb geht der Text über die Standardeingabe mit festem Typ: `--input-type=module` für Dateien
mit import/export, sonst als klassisches Skript.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "gametable"
NODE = shutil.which("node")
FILES = sorted(p for p in SRC.rglob("*.js") if "node_modules" not in p.parts)
MODULE = re.compile(r"^\s*(import|export)\b", re.M)

needs_node = pytest.mark.skipif(NODE is None, reason="Node nicht installiert (sudo apt install nodejs)")


def check(text: str, module: bool) -> subprocess.CompletedProcess:
    return subprocess.run([NODE, f"--input-type={'module' if module else 'commonjs'}", "--check"],  # type: ignore[list-item]
                          input=text, capture_output=True, text=True, timeout=30)


def test_files_found():
    assert len(FILES) > 10


@needs_node
@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(SRC)))
def test_js_syntax(path: Path):
    text = path.read_text(encoding="utf-8")
    r = check(text, bool(MODULE.search(text)))
    assert r.returncode == 0, f"{path.relative_to(SRC)}:\n{r.stderr.split('    at ')[0]}"


@needs_node
def test_check_really_catches_errors_in_modules():
    """Absicherung gegen den Fall oben: Ein kaputtes Modul muss durchfallen."""
    assert check('import x from "y";\nexport const a = ;\n', module=True).returncode != 0
    assert check('import x from "y";\nexport const a = x?.b ?? 1;\n', module=True).returncode == 0


# --- Ohne Node: Verweise zwischen Shell-HTML und JS -----------------------------------------------------
STATIC = SRC / "web" / "static"


def test_shell_ids_exist_in_html():
    """Jedes $("id") der Shell muss in index.html stehen, sonst bricht app.js beim Laden ab (Seite bleibt leer).
    IDs, die erst per innerHTML entstehen, stehen in DYNAMIC."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    DYNAMIC = {"host-target"}
    for f in ("app.js", "lobby/lobby.js", "game/game.js"):
        used = set(re.findall(r'\$\("([\w-]+)"\)', (STATIC / f).read_text(encoding="utf-8")))
        missing = used - ids - DYNAMIC
        assert not missing, f"{f}: in index.html fehlt {sorted(missing)}"


def test_static_imports_exist():
    for path in FILES:
        for target in re.findall(r'^\s*import [^;]*?from "(/static/[^"]+)"', path.read_text(encoding="utf-8"), re.M):
            assert (STATIC / target.removeprefix("/static/")).is_file(), f"{path.relative_to(SRC)}: {target} fehlt"
