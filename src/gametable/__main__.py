"""python -m gametable [--config config/dev.toml] [--reload]  → startet den core."""

from __future__ import annotations

import argparse
import copy
import os
import sys
from pathlib import Path

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from gametable.config import ENV_VAR, ConfigError, config_path, load_config

SRC_DIR = Path(__file__).resolve().parent


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gametable", description="GameTable core")
    p.add_argument("--config", type=Path, default=None, help=f"TOML-Datei (Standard: ${ENV_VAR} oder config/dev.toml)")
    p.add_argument("--reload", action="store_true", help="bei Codeänderungen neu starten (Entwicklung)")
    p.add_argument("--log-level", default="info", choices=["debug", "info", "warning", "error"])
    args = p.parse_args(argv)

    path = (args.config or config_path()).resolve()
    os.environ[ENV_VAR] = str(path)   # der von uvicorn (neu) geladene Prozess liest denselben Pfad
    try:
        cfg = load_config(path)
    except ConfigError as e:
        print(f"Konfigurationsfehler: {e}", file=sys.stderr)
        return 2

    # Über log_config, damit es auch im Prozess gilt, den uvicorn beim Reload neu startet
    log_config = copy.deepcopy(LOGGING_CONFIG)
    log_config["loggers"]["gametable"] = {"handlers": ["default"], "level": args.log_level.upper(),
                                         "propagate": False}
    uvicorn.run(
        "gametable.app:create_app",
        factory=True,
        host=cfg.web.host,
        port=cfg.web.port,
        reload=args.reload,
        reload_dirs=[str(SRC_DIR), str(path.parent)] if args.reload else None,
        reload_includes=["*.py", "*.toml", "*.html", "*.js", "*.css"] if args.reload else None,
        log_level=args.log_level,
        log_config=log_config,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
