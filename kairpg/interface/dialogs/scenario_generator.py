"""Extra > Scenario Generator: dial a scenario in, save it, reuse forever.

Two calm collapsible sections (Basic / Story & Gameplay). Every field can
be left to the AI, picked explicitly, custom-typed, rolled with its own
dice, or rolled globally while locked fields hold still. Explicit choices
are passed to the model as requirements. Generated scenarios (and bare
configurations) can be saved to the library and loaded again here or in
the New Story wizard.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...engines.scenario import (
    GENRES,
    KNOWLEDGE_LEVELS,
    MAIN_CONFLICTS,
    OPENING_CONTEXTS,
    PLAYER_ORIGINS,
    PLAYER_ROLES,
    STARTING_RESOURCES,
    STARTING_SITUATIONS,
    STORY_SCALES,
    SUPERNATURAL_LEVELS,
    TIME_PERIODS,
    TONES,
    Scenario,
    ScenarioConfig,
    generate_scenario,
    scenario_config_from_json,
    scenario_config_to_json,
    scenario_from_json,
    scenario_to_json,
)
from ...engines.world.service import WorldService
from ...logging_setup import get_logger
from ...storage.repositories import ScenarioLibraryRepository
from .generator_common import (
    AI_DECIDE,
    ConfigField,
    ConfigFieldsMixin,
    GeneratorWorker,
    Section,
)

_log = get_logger("interface.dialogs.scenario_generator")

_NO_WORLD = "— none / new world —"


class ScenarioGeneratorDialog(QWidget, ConfigFieldsMixin):
    def __init__(self, provider_factory: Callable | None,
                 worlds: WorldService | None = None,
                 library: ScenarioLibraryRepository | None = None,
                 parent: QWidget | None = None, *,
                 library_row: dict | None = None,
                 max_tokens: int = 3000):
        super().__init__(parent)
        self._max_tokens = max_tokens
        self._library_row = library_row or None
        self.on_back: Callable = lambda: None
        self.setWindowTitle("Edit Scenario" if library_row
                            else "Scenario Generator")
        self.resize(620, 680)
        self._provider_factory = provider_factory
        self._worlds = worlds
        self._library = library
        self._last_scenario: Scenario | None = None
        self._generating = False
        self._init_fields()

        root = QVBoxLayout(self)
        root.addWidget(QLabel(
            "Set only what matters to you — every explicit choice is a "
            "requirement; everything else is the model's to invent."))

        basic = Section("Basic Configuration")
        self._register(basic.add_field(
            ConfigField("genre", "Genre", GENRES, allow_custom=True)))
        world_row = QHBoxLayout()
        world_label = QLabel("World")
        world_label.setMinimumWidth(150)
        world_row.addWidget(world_label)
        self.world_combo = QComboBox()
        self.world_combo.addItem(_NO_WORLD)
        if worlds is not None:
            for world in worlds.list():
                self.world_combo.addItem(world.name, world.id)
        world_row.addWidget(self.world_combo, stretch=1)
        world_row.addSpacing(34 + 60)  # align with dice+lock of other rows
        basic.body.layout().addLayout(world_row)
        self.world_combo.currentIndexChanged.connect(
            self._on_world_choice)
        self._register(basic.add_field(
            ConfigField("tone", "Tone", TONES, allow_custom=True)))
        self._register(basic.add_field(
            ConfigField("premise", "Premise", (), allow_custom=True)))
        self.field("premise").combo.setItemText(0, "— AI-generated —")
        self._register(basic.add_field(ConfigField(
            "starting_situation", "Starting situation",
            STARTING_SITUATIONS, allow_custom=True)))
        self._register(basic.add_field(
            ConfigField("main_conflict", "Main conflict", MAIN_CONFLICTS,
                        allow_custom=True)))
        self._register(basic.add_field(
            ConfigField("time_period", "Time period", TIME_PERIODS,
                        allow_custom=True)))
        self._register(basic.add_field(
            ConfigField("supernatural", "Supernatural elements",
                        SUPERNATURAL_LEVELS)))
        self._register(basic.add_field(ConfigField(
            "opening_context", "Opening context", OPENING_CONTEXTS)))
        root.addWidget(basic)

        gameplay = Section("Story and Gameplay", expanded=False)
        self._register(gameplay.add_field(
            ConfigField("player_role", "Player role", PLAYER_ROLES,
                        allow_custom=True)))
        self._register(gameplay.add_field(
            ConfigField("player_origin", "Player origin", PLAYER_ORIGINS,
                        allow_custom=True)))
        self._register(gameplay.add_field(
            ConfigField("story_scale", "Story scale", STORY_SCALES)))
        self._register(gameplay.add_field(
            ConfigField("starting_resources", "Starting resources",
                        STARTING_RESOURCES)))
        self._register(gameplay.add_field(
            ConfigField("knowledge_level", "Knowledge level",
                        KNOWLEDGE_LEVELS, allow_custom=True)))
        root.addWidget(gameplay)

        buttons = QHBoxLayout()
        self.randomize_button = QPushButton("🎲 Randomize Scenario")
        self.randomize_button.setToolTip(
            "Roll every field that is not locked")
        self.randomize_button.clicked.connect(self.randomize_unlocked)
        basic.roll_all.clicked.connect(
            lambda: self._roll_section(basic))
        gameplay.roll_all.clicked.connect(
            lambda: self._roll_section(gameplay))
        buttons.addWidget(self.randomize_button)
        buttons.addStretch(1)
        self.load_button = QPushButton("Load…")
        self.load_button.clicked.connect(self._load_saved)
        self.save_button = QPushButton("Save…")
        self.save_button.clicked.connect(self._save)
        self.generate_button = QPushButton("Generate")
        self.generate_button.setDefault(True)
        self.generate_button.clicked.connect(self._generate)
        back = QPushButton("◀ Back")
        back.clicked.connect(lambda: self.on_back())
        buttons.addWidget(self.load_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.generate_button)
        buttons.addWidget(back)
        root.addLayout(buttons)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(
            "The generated scenario appears here. Save it to reuse it in "
            "any future story.")
        root.addWidget(self.preview, stretch=1)

        if library_row:
            self.load_row(library_row)

    # ---- reuse for new vs edit ----------------------------------------------------

    def load_row(self, library_row: dict | None) -> None:
        """Edit mode: prefill a saved row. New mode: reset to AI-decides."""
        self._library_row = library_row
        if library_row is None:
            self._apply_config(ScenarioConfig())
            self.world_combo.setCurrentIndex(0)
            self._last_scenario = None
            self.preview.setPlainText("")
            return
        self._apply_config(
            scenario_config_from_json(library_row["config"]))
        loaded = scenario_from_json(library_row["scenario"])
        if loaded is not None:
            self._last_scenario = loaded
            self.preview.setPlainText(self._describe(loaded))

    # ---- values ------------------------------------------------------------------

    def _on_world_choice(self, _index: int) -> None:
        """A world owns its era and supernatural rules — picking one must
        not leave contradictory picks behind."""
        bound = self.world_combo.currentText() != _NO_WORLD
        reason = ("Defined by the selected world — "
                  "edit it in World Management")
        for key in ("time_period", "supernatural"):
            field_widget = self.field(key)
            field_widget.combo.setEnabled(not bound)
            field_widget.dice_button.setEnabled(not bound)
            field_widget.setToolTip(reason if bound else "")

    def _roll_section(self, section: Section) -> None:
        for field_widget in self._fields.values():
            if field_widget.parent() is not None and not \
                    field_widget.lock_check.isChecked():
                inside = section.isAncestorOf(field_widget)
                if inside:
                    field_widget.reroll()

    def build_config(self) -> ScenarioConfig:
        world_name = self.world_combo.currentText()
        world_summary = None
        if world_name == _NO_WORLD:
            world_name = None
        elif self._worlds is not None:
            world = self._worlds.get(self.world_combo.currentData())
            world_summary = world.description or None
        values = {key: field.value() for key, field in self._fields.items()}
        if world_name is not None:
            values["time_period"] = None
            values["supernatural"] = None
        return ScenarioConfig(
            genre=values["genre"], tone=values["tone"],
            premise=values["premise"],
            world_name=world_name, world_summary=world_summary,
            starting_situation=values["starting_situation"],
            main_conflict=values["main_conflict"],
            time_period=values["time_period"],
            supernatural=values["supernatural"],
            opening_context=values["opening_context"],
            player_role=values["player_role"],
            player_origin=values["player_origin"],
            story_scale=values["story_scale"],
            starting_resources=values["starting_resources"],
            knowledge_level=values["knowledge_level"],
        )

    def _apply_config(self, config: ScenarioConfig) -> None:
        for key, field_widget in self._fields.items():
            field_widget.set_value(getattr(config, key, None))
        if config.world_name:
            index = self.world_combo.findText(config.world_name)
            if index >= 0:
                self.world_combo.setCurrentIndex(index)

    # ---- actions ------------------------------------------------------------------

    def _generate(self) -> None:
        if self._provider_factory is None:
            QMessageBox.information(self, "Unavailable",
                                    "No AI backend is connected — configure [ai] in config.toml.")
            return
        if self._generating:
            return
        self._generating = True
        self.generate_button.setEnabled(False)
        self.generate_button.setText("Generating…")
        config = self.build_config()
        provider_factory = self._provider_factory
        max_tokens = self._max_tokens

        def work():
            return generate_scenario(provider_factory(), config=config,
                                     max_tokens=max_tokens)

        worker = GeneratorWorker(work)
        worker.signals.done.connect(self._on_generated)
        worker.signals.failed.connect(self._on_failed)
        QThreadPool.globalInstance().start(worker)

    @staticmethod
    def _describe(scenario: Scenario) -> str:
        lines = [f"{scenario.title} — {scenario.tagline}", "",
                 scenario.description, "", f"Opening: {scenario.hook}", ""]
        lines.append("Seeds:")
        lines += [f"  • [{e.kind}] {e.name}: {e.summary}"
                  for e in scenario.entries]
        if scenario.cast:
            lines.append("")
            lines.append("Cast:")
            lines += [f"  • {c.name} ({c.role}): {c.persona}"
                      for c in scenario.cast]
        return "\n".join(lines)

    def _on_generated(self, scenario) -> None:
        self._generating = False
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Generate")
        if isinstance(scenario, Scenario):
            self._last_scenario = scenario
            self.preview.setPlainText(self._describe(scenario))
        else:
            self.preview.setPlainText(f"Generation failed: {scenario}")

    def _on_failed(self, message: str) -> None:
        self._generating = False
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Generate")
        self.preview.setPlainText(f"Generation failed: {message}")

    def _save(self) -> None:
        if self._library is None:
            QMessageBox.information(self, "Unavailable",
                                    "Scenario library not wired up.")
            return
        name, accepted = QInputDialog.getText(
            self, "Save scenario", "Name this configuration:")
        name = name.strip()
        if not accepted or not name:
            return
        scenario_json = (scenario_to_json(self._last_scenario)
                         if self._last_scenario else "")
        try:
            if self._library_row is not None:
                self._library.update(int(self._library_row["id"]), name=name,
                                     config=scenario_config_to_json(
                                         self.build_config()),
                                     scenario=scenario_json or None)
            else:
                self._library.add(name,
                                  scenario_config_to_json(self.build_config()),
                                  scenario_json)
        except Exception as exc:  # UNIQUE constraint etc.
            QMessageBox.warning(self, "Cannot save", str(exc))
            return
        self.status_hint = name
        self.preview.appendPlainText(f"\nSaved to library as {name!r}.")

    def _load_saved(self) -> None:
        if self._library is None:
            QMessageBox.information(self, "Unavailable",
                                    "Scenario library not wired up.")
            return
        rows = self._library.list()
        if not rows:
            QMessageBox.information(self, "Empty library",
                                    "Nothing saved yet — configure and "
                                    "press Save.")
            return
        labels = [row["name"] for row in rows]
        label, accepted = QInputDialog.getItem(
            self, "Load scenario", "Saved:", labels, 0, False)
        if not accepted:
            return
        row = rows[labels.index(label)]
        self._apply_config(scenario_config_from_json(row["config"]))
        scenario = scenario_from_json(row["scenario"])
        if scenario is not None:
            self._last_scenario = scenario
            self.preview.setPlainText(self._describe(scenario))
