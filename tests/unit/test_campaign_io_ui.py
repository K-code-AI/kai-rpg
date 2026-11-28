"""Campaign export/import through the MainWindow (file dialogs mocked)."""
import json

import pytest

from PySide6.QtWidgets import QFileDialog, QMessageBox

from kairpg.config import Config
from kairpg.core.campaigns import CampaignService
from kairpg.interface.dialogs.campaign_io import ImportPreviewDialog
from kairpg.interface.main_window import MainWindow
from kairpg.storage.repositories import CampaignRepository


@pytest.fixture()
def window(qapp, db_conn, config):
    service = CampaignService(CampaignRepository(db_conn))
    win = MainWindow(service, config, connection=db_conn)
    yield win, service, db_conn


def test_export_writes_file(qapp, window, tmp_path, monkeypatch):
    win, service, _conn = window
    campaign = service.create("Nightfall")
    win.refresh_campaigns(select_id=campaign.id)
    out = tmp_path / "out.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    win.export_selected()
    doc = json.loads(out.read_text())
    assert doc["schema_version"] == 1
    assert doc["campaign"]["name"] == "Nightfall"


def test_export_requires_selection(qapp, window, monkeypatch):
    win, _service, _conn = window
    infos = []
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: infos.append(a[2])))
    win.export_selected()
    assert infos == ["Select a campaign first."]


def test_import_flow_creates_campaign(qapp, window, tmp_path, monkeypatch):
    win, service, conn = window
    source = service.create("Ashfall")
    from kairpg.core.portable import export_campaign, write_document
    path = write_document(export_campaign(conn, source.id), tmp_path / "ash.json")
    service.delete(source.id)  # make the DB the way a fresh target would be

    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(path), "")))
    monkeypatch.setattr(ImportPreviewDialog, "exec", lambda self: 1)
    win.import_from_file()

    assert "Ashfall" in [c.name for c in service.list()]
    selected = win.campaign_list.currentItem()
    assert selected is not None and "Ashfall" in selected.text()


def test_import_collision_shows_message(qapp, window, tmp_path, monkeypatch):
    win, service, conn = window
    service.create("Ashfall")
    from kairpg.core.portable import export_campaign, write_document
    path = write_document(export_campaign(conn, service.list()[0].id),
                          tmp_path / "ash.json")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(path), "")))
    monkeypatch.setattr(ImportPreviewDialog, "exec", lambda self: 1)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warnings.append(a[2])))
    win.import_from_file()
    assert warnings and "already exists" in warnings[0]


def test_import_with_renamed_preview_succeeds(qapp, window, tmp_path, monkeypatch):
    win, service, conn = window
    service.create("Ashfall")
    from kairpg.core.portable import export_campaign, write_document
    path = write_document(export_campaign(conn, service.list()[0].id),
                          tmp_path / "ash.json")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(path), "")))

    def accept_with_rename(self):
        self.name_input.setText("Ashfall (copy)")
        return 1

    monkeypatch.setattr(ImportPreviewDialog, "exec", accept_with_rename)
    win.import_from_file()
    names = [c.name for c in service.list()]
    assert "Ashfall (copy)" in names


def test_import_cancel_preview_creates_nothing(qapp, window, tmp_path, monkeypatch):
    win, service, conn = window
    from kairpg.core.portable import export_campaign, write_document
    path = write_document(export_campaign(conn, service.create("Quiet").id),
                          tmp_path / "q.json")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(path), "")))
    monkeypatch.setattr(ImportPreviewDialog, "exec", lambda self: 0)
    win.import_from_file()
    assert [c.name for c in service.list()] == ["Quiet"]


def test_import_bad_file_shows_error(qapp, window, tmp_path, monkeypatch):
    win, _service, _conn = window
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(bad), "")))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warnings.append(a[2])))
    win.import_from_file()
    assert warnings and "cannot read" in warnings[0].lower()
