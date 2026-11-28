import pytest

from PySide6 import QtWidgets

from kairpg.ai.provider import MockProvider
from kairpg.config import Config
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService, StoryService
from kairpg.interface.main_window import MainWindow, format_strata_status
from kairpg.ai.discovery import StrataEndpoint
from kairpg.storage.db import open_database
from kairpg.storage.repositories import CampaignRepository, ConversationRepository


@pytest.fixture()
def window(qapp, tmp_path):
    conn = open_database(tmp_path / "win.db")
    service = CampaignService(CampaignRepository(conn))
    conversations = ConversationService(ConversationRepository(conn))
    config = Config(config_path=tmp_path / "c.toml", data_dir=tmp_path)
    story_factory = lambda: StoryService(MockProvider(["ok"]), conversations)  # noqa: E731
    win = MainWindow(service, config, story_factory, conversations)
    yield win, service, conn
    conn.close()


def test_starts_empty(window):
    win, service, _ = window
    assert service.list() == []
    assert win.selected_id() is None


def test_selection_binds_story_pane(window):
    win, service, _ = window
    campaign = service.create("Alpha", "the first")
    win.refresh_campaigns(select_id=campaign.id)
    assert win.story is not None
    assert win.story._campaign_id == campaign.id


def test_new_campaign_via_dialog(window, monkeypatch):
    win, service, _ = window
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("Bravo", QtWidgets.QDialog.Accepted)),
    )
    win.new_campaign()
    assert [c.name for c in service.list()] == ["Bravo"]
    assert win.selected_id() == service.list()[0].id


def test_new_campaign_duplicate_warns(window, monkeypatch):
    win, service, _ = window
    service.create("Dup")
    warnings: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("Dup", QtWidgets.QDialog.Accepted)),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning",
        staticmethod(lambda parent, title, text, *a, **k: warnings.append(text)),
    )
    win.new_campaign()
    assert warnings and "Dup" in warnings[0]
    assert len(service.list()) == 1


def test_rename_via_dialog(window, monkeypatch):
    win, service, _ = window
    campaign = service.create("Before")
    win.refresh_campaigns(select_id=campaign.id)
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("After", QtWidgets.QDialog.Accepted)),
    )
    win.rename_campaign()
    assert service.get(campaign.id).name == "After"


def test_delete_with_confirmation(window, monkeypatch):
    win, service, _ = window
    campaign = service.create("Doomed")
    win.refresh_campaigns(select_id=campaign.id)
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes),
    )
    win.delete_campaign()
    assert service.list() == []
    assert win.selected_id() is None


def test_delete_declined_keeps_campaign(window, monkeypatch):
    win, service, _ = window
    campaign = service.create("Kept")
    win.refresh_campaigns(select_id=campaign.id)
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.No),
    )
    win.delete_campaign()
    assert len(service.list()) == 1


def test_status_label_update(window):
    win, _, _ = window
    win._on_status(True, "Strata: model-x · 256k ctx")
    assert "model-x" in win.status_label.text()
    win._on_status(False, "Strata: offline")
    assert win.status_label.text() == "Strata: offline"


def test_format_strata_status():
    endpoint = StrataEndpoint("http://x:1", "k", "model-y", 131072)
    assert format_strata_status(endpoint) == "Strata: model-y · 128k ctx"
    bare = StrataEndpoint("http://x:1", "k", "model-y", None)
    assert format_strata_status(bare) == "Strata: model-y"


def test_campaigns_survive_window_recreation(qapp, tmp_path):
    conn = open_database(tmp_path / "persist.db")
    service = CampaignService(CampaignRepository(conn))
    service.create("Persistent")
    win = MainWindow(service, Config(config_path=tmp_path / "c.toml", data_dir=tmp_path))
    assert [c.name for c in service.list()] == ["Persistent"]
    conn.close()

    conn2 = open_database(tmp_path / "persist.db")
    service2 = CampaignService(CampaignRepository(conn2))
    win2 = MainWindow(service2, Config(config_path=tmp_path / "c.toml", data_dir=tmp_path))
    assert [c.name for c in service2.list()] == ["Persistent"]
    win.deleteLater()
    win2.deleteLater()
    conn2.close()
