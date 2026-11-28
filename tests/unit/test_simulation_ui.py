"""Phase 7 UI: Simulation dialog (clock controls, tick worker, review queue)."""
import json

import pytest

from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from kairpg.ai.provider import MockProvider
from kairpg.engines.memory.service import MemoryService
from kairpg.engines.simulation.service import SimulationService, TickRunner
from kairpg.interface.dialogs.simulation import SimulationDialog
from kairpg.storage.repositories import MemoryRepository, SimRepository


@pytest.fixture()
def sim_ctx(db_conn, service):
    cid = service.create("Nightfall").id
    sim_repo = SimRepository(db_conn)
    memories = MemoryService(MemoryRepository(db_conn))
    sims = SimulationService(sim_repo, memories, service)
    return cid, sims, sim_repo, memories


def make_dialog(cid, sims, sim_repo, memories, service, provider=None):
    provider = provider or MockProvider(["{}"])

    def runner_factory():
        return TickRunner(provider, sims, sim_repo, conversations=None)

    return SimulationDialog(sims, service, memories, cid, runner_factory)


def test_clock_display_and_save(qapp, sim_ctx, service):
    cid, sims, sim_repo, memories = sim_ctx
    dialog = make_dialog(cid, sims, sim_repo, memories, service)
    assert "Story time" in dialog.clock_label.text()
    dialog.minutes_spin.setValue(90)
    dialog.interval_spin.setValue(120)
    dialog.enabled_check.setChecked(True)
    dialog.save_clock()
    clock = sims.clock(cid)
    assert clock["tick_minutes"] == 90 and clock["tick_interval_seconds"] == 120
    assert clock["enabled"] == 1


def test_set_story_time_rejects_garbage(qapp, sim_ctx, service, monkeypatch):
    cid, sims, sim_repo, memories = sim_ctx
    dialog = make_dialog(cid, sims, sim_repo, memories, service)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warnings.append(a[2])))
    dialog.story_time_input.setText("whenever")
    dialog.set_story_time()
    assert warnings and "story time" in warnings[0].lower()


def test_tick_now_stores_pending(qapp, sim_ctx, service):
    cid, sims, sim_repo, memories = sim_ctx
    sims.configure(cid, story_time="2026-01-01T08:00")
    provider = MockProvider([json.dumps({"events": [
        {"text": "Distant drums echo over the moor.", "importance": 3},
    ]})])
    dialog = make_dialog(cid, sims, sim_repo, memories, service, provider)
    dialog.tick_now()
    QThreadPool.globalInstance().waitForDone(5000)
    QTest.qWait(100)  # deliver the worker's queued finished signal
    assert len(sims.pending(cid)) == 1
    assert dialog.pending_list.count() == 1
    assert "1 event(s) await review" in dialog.status_label.text()
    assert sims.clock(cid)["story_time"] == "2026-01-01T09:00"


def test_approve_and_reject_flow(qapp, sim_ctx, service):
    cid, sims, sim_repo, memories = sim_ctx
    events = [
        {"text": "The ferryman refuses coin.", "importance": 2},
        {"text": "Wolves circle the sheepfold.", "importance": 4},
    ]
    provider = MockProvider([json.dumps({"events": events})])
    dialog = make_dialog(cid, sims, sim_repo, memories, service, provider)
    dialog.tick_now()
    QThreadPool.globalInstance().waitForDone(5000)
    QTest.qWait(100)  # deliver the worker's queued finished signal
    assert dialog.pending_list.count() == 2

    dialog.pending_list.setCurrentRow(0)
    dialog.approve_selected()
    assert dialog.pending_list.count() == 1
    accepted = memories.list(cid, status="accepted")
    assert len(accepted) == 1 and accepted[0].source == "simulation"

    dialog.pending_list.setCurrentRow(0)
    dialog.reject_selected()
    assert dialog.pending_list.count() == 0
    history_text = " ".join(
        dialog.history_list.item(i).text() for i in range(dialog.history_list.count())
    )
    assert "[applied]" in history_text and "[rejected]" in history_text


def test_auto_tick_timer_import_path(qapp, db_conn, config):
    """Regression: _maybe_auto_tick had `from ...engines...` (beyond top
    level) and raised ImportError from the QTimer every minute."""
    from kairpg.core.campaigns import CampaignService
    from kairpg.engines.memory.service import MemoryService
    from kairpg.engines.simulation.service import SimulationService
    from kairpg.interface.main_window import MainWindow
    from kairpg.storage.repositories import (
        CampaignRepository, MemoryRepository, SimRepository)

    service = CampaignService(CampaignRepository(db_conn))
    campaign = service.create("Nightfall")
    sims = SimulationService(SimRepository(db_conn),
                             MemoryService(MemoryRepository(db_conn)), service)
    # make a clock that is overdue so is_due() actually runs
    sims.configure(campaign.id, tick_minutes=60, tick_interval_seconds=30,
                   enabled=True)
    from datetime import datetime, timedelta, timezone
    db_conn.execute(
        "UPDATE sim_clock SET last_tick_at = ? WHERE campaign_id = ?",
        ((datetime.now(timezone.utc) - timedelta(hours=2))
         .strftime("%Y-%m-%dT%H:%M:%S"), campaign.id))
    window = MainWindow(service, config, sims=sims,
                        runner_factory=lambda: None)
    window.refresh_campaigns(select_id=campaign.id)
    window._maybe_auto_tick()  # must not raise; tick worker will fail softly
    if window._sim_timer is not None:
        window._sim_timer.stop()
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(5000)
    window.deleteLater()
