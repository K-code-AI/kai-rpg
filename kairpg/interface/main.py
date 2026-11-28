"""Application entry point."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..config import Config, ConfigError, load_config
from ..core.campaigns import CampaignService
from ..logging_setup import get_logger, setup_logging
from ..storage.db import open_database
from ..storage.repositories import CampaignRepository


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kai-rpg", description="Kai-RPG story engine")
    parser.add_argument("--config", type=Path, default=None, help="path to config.toml")
    parser.add_argument("--verbose", action="store_true", help="INFO logging on console")
    parser.add_argument("--offline", action="store_true", help="skip the Strata status check")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        config: Config = load_config(args.config)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    setup_logging(config, verbose=args.verbose)
    log = get_logger("main")

    conn = open_database(config.db_path)
    service = CampaignService(CampaignRepository(conn))

    from PySide6.QtWidgets import QApplication  # import late: CLI stays Qt-free

    from .main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Kai-RPG")
    window = MainWindow(service, config)
    window.show()
    if not args.offline:
        window.check_strata()
    log.info("kai-rpg started; data dir %s", config.data_dir)
    code = app.exec()
    conn.close()
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
