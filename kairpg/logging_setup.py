"""Logging: rotating file under the app data dir; console shows warnings+."""
from __future__ import annotations

import logging
import logging.handlers

from .config import Config

_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(config: Config, *, verbose: bool = False) -> logging.Logger:
    root = logging.getLogger("kairpg")
    root.setLevel(logging.DEBUG)
    root.handlers.clear()

    config.log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        config.log_dir / "kai.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(_FMT))
    root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setLevel(logging.INFO if verbose else logging.WARNING)
    console.setFormatter(logging.Formatter(_FMT))
    root.addHandler(console)
    return root


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"kairpg.{name}")
