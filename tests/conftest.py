"""Shared fixtures. Qt runs offscreen in tests (no display required)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from kairpg.config import Config, StrataOverrides  # noqa: E402
from kairpg.core.campaigns import CampaignService  # noqa: E402
from kairpg.storage.db import MIGRATIONS_DIR, open_database  # noqa: E402
from kairpg.storage.repositories import CampaignRepository  # noqa: E402


@pytest.fixture()
def db_conn(tmp_path):
    conn = open_database(tmp_path / "kai.db", migrations_dir=MIGRATIONS_DIR)
    yield conn
    conn.close()


@pytest.fixture()
def service(db_conn) -> CampaignService:
    return CampaignService(CampaignRepository(db_conn))


@pytest.fixture()
def config(tmp_path) -> Config:
    return Config(config_path=tmp_path / "config.toml", data_dir=tmp_path)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
