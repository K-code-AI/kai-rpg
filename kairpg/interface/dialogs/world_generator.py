"""Extra > World Generator: the one place worlds are created and edited.

The Edit Story hub only SELECTS a saved world now; building one happens
here. Collapsible sections keep the wall of choices calm: characteristics,
races (tier checkboxes + custom races), and player notes. Explicit picks
are requirements for the model; the dice and lock buttons give the same
randomize-with-respect behavior as the Scenario Generator. Generated
worlds save into the world library with their lore entries, and existing
worlds can be edited (entries added, edited, removed) from here too.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...engines.world.service import WorldError, WorldService
from ...engines.worldgen import (
    ANOMALIES,
    CREATURE_GROUPS,
    RACE_PRESETS,
    CIVILIZATIONS,
    CREATURE_LEVELS,
    DENSITIES,
    FACTION_LEVELS,
    GEOGRAPHIES,
    HISTORIES,
    MAGIC_SYSTEMS,
    RACES,
    RELIGIONS,
    SOCIETIES,
    TECH_LEVELS,
    THREAT_LEVELS,
    CustomRace,
    WorldConfig,
    WorldGenError,
    generate_world,
)
from ...logging_setup import get_logger
from .generator_common import (
    ConfigField,
    ConfigFieldsMixin,
    GeneratorWorker,
    Section,
)

_log = get_logger("interface.dialogs.world_generator")


class WorldGeneratorDialog(QWidget, ConfigFieldsMixin):
    def __init__(self, worlds: WorldService | None,
                 provider_factory: Callable | None = None,
                 parent: QWidget | None = None, *,
                 max_tokens: int = 5000):
        super().__init__(parent)
        self._max_tokens = max_tokens
        self.on_back: Callable = lambda: None
        self.setWindowTitle("World Generator")
        self.resize(660, 720)
        self._worlds = worlds
        self._provider_factory = provider_factory
        self._last_generated = None
        self._generating = False
        self._init_fields()

        root = QVBoxLayout(self)
        root.addWidget(QLabel(
            "Pick the bones; the AI grows the lore. Unlocked fields roll, "
            "locked ones hold, empty ones are the model's call."))

        character = Section("World Characteristics")
        spec = [
            ("tech_level", "Technology level", TECH_LEVELS, True),
            ("magic_system", "Magic system", MAGIC_SYSTEMS, True),
            ("civilization", "Civilization", CIVILIZATIONS, True),
            ("society", "Society", SOCIETIES, True),
            ("population_density", "Population density", DENSITIES, False),
            ("geography", "Geography", GEOGRAPHIES, True),
            ("factions", "Factions", FACTION_LEVELS, False),
            ("threat_level", "Threat level", THREAT_LEVELS, False),
            ("religion", "Religion", RELIGIONS, True),
            ("anomalies", "World anomalies", ANOMALIES, False),
            ("history", "Historical background", HISTORIES, True),
        ]
        for key, label, options, custom in spec:
            field_widget = ConfigField(key, label, options, allow_custom=custom)
            character.add_field(field_widget)
            self._register(field_widget)
        root.addWidget(character)

        races = Section("Races & Creatures", expanded=False)
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Race set"))
        self.race_preset = QComboBox()
        self.race_preset.addItems(["— AI decides —", *RACE_PRESETS,
                                   "Custom…"])
        self.race_preset.setToolTip(
            "Pick a ready-made roster for the genre, or Custom to tick "
            "every race yourself")
        self.race_preset.currentTextChanged.connect(
            self._on_race_preset)
        preset_row.addWidget(self.race_preset, stretch=1)
        races.body.layout().addLayout(preset_row)
        self.races_detail = QWidget()
        detail_layout = QVBoxLayout(self.races_detail)
        detail_layout.setContentsMargins(12, 0, 0, 0)
        detail_layout.addWidget(QLabel(
            "Tick what exists — groups stay generic so the world varies; "
            "everything must fit the world's lore."))
        self.race_boxes: dict[str, QCheckBox] = {}
        group_row = QHBoxLayout()
        for group in CREATURE_GROUPS:
            box = QCheckBox(group)
            self.race_boxes[group] = box
            group_row.addWidget(box)
        detail_layout.addLayout(group_row)
        grid = QGridLayout()
        for i, race in enumerate(RACES):
            box = QCheckBox(race)
            self.race_boxes[race] = box
            grid.addWidget(box, i // 4, i % 4)
        detail_layout.addLayout(grid)
        custom_row = QHBoxLayout()
        self.custom_race_name = QLineEdit()
        self.custom_race_name.setPlaceholderText("custom race name")
        self.custom_race_desc = QLineEdit()
        self.custom_race_desc.setPlaceholderText("description (AI expands it)")
        add_race = QPushButton("Add race")
        add_race.clicked.connect(self._add_custom_race)
        custom_row.addWidget(self.custom_race_name)
        custom_row.addWidget(self.custom_race_desc, stretch=1)
        custom_row.addWidget(add_race)
        detail_layout.addLayout(custom_row)
        self.custom_race_list = QListWidget()
        self.custom_race_list.setMaximumHeight(72)
        detail_layout.addWidget(self.custom_race_list)
        remove_race = QPushButton("Remove selected race")
        remove_race.clicked.connect(self._remove_custom_race)
        detail_layout.addWidget(remove_race)
        self.races_detail.setVisible(False)
        races.body.layout().addWidget(self.races_detail)
        root.addWidget(races)

        notes = Section("Player Notes", expanded=False)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(
            "Anything else the world must feel like…")
        self.notes_edit.setFixedHeight(64)
        notes.body.layout().addWidget(self.notes_edit)
        root.addWidget(notes)

        buttons = QHBoxLayout()
        self.randomize_button = QPushButton("🎲 Randomize")
        self.randomize_button.setToolTip("Roll every unlocked characteristic")
        self.randomize_button.clicked.connect(self._randomize)
        character.roll_all.clicked.connect(self._randomize)
        buttons.addWidget(self.randomize_button)
        buttons.addStretch(1)
        self.edit_world_button = QPushButton("Edit saved world…")
        self.edit_world_button.clicked.connect(self._edit_saved_world)
        self.generate_button = QPushButton("Generate")
        self.generate_button.setDefault(True)
        self.generate_button.clicked.connect(self._generate)
        self.save_button = QPushButton("Save as new world…")
        self.save_button.clicked.connect(self._save_world)
        back = QPushButton("◀ Back")
        back.clicked.connect(lambda: self.on_back())
        buttons.addWidget(self.edit_world_button)
        buttons.addWidget(self.generate_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(back)
        root.addLayout(buttons)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(
            "The generated world appears here. Save it to use it in Edit "
            "Story > World, or in a new scenario.")
        root.addWidget(self.preview, stretch=1)

    # ---- fields bookkeeping ----------------------------------------------------

    def _on_race_preset(self, choice: str) -> None:
        self.races_detail.setVisible(choice == "Custom…")

    def _randomize(self) -> None:
        for field_widget in self._fields.values():
            if not field_widget.lock_check.isChecked():
                field_widget.reroll()

    def _add_custom_race(self) -> None:
        name = self.custom_race_name.text().strip()
        if not name:
            return
        self.custom_race_list.addItem(name)
        self.custom_race_desc.setText("")
        self.custom_race_name.setText("")

    def _remove_custom_race(self) -> None:
        row = self.custom_race_list.currentRow()
        if row >= 0:
            self.custom_race_list.takeItem(row)

    def build_config(self) -> WorldConfig:
        values = {key: field.value() for key, field in self._fields.items()}
        choice = self.race_preset.currentText()
        if choice == "Custom…":
            races: list[str] = [name for name, box
                                in self.race_boxes.items()
                                if box.isChecked()]
        elif choice in RACE_PRESETS:
            races = list(RACE_PRESETS[choice])
        else:
            races = []
        custom = [CustomRace(item.text())
                  for item in (self.custom_race_list.item(i)
                               for i in range(self.custom_race_list.count()))]
        return WorldConfig(
            races=tuple(races), custom_races=tuple(custom),
            brief=self.notes_edit.toPlainText().strip() or None,
            **values,
        )

    # ---- generation --------------------------------------------------------------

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
            return generate_world(provider_factory(), config,
                                  max_tokens=max_tokens)

        worker = GeneratorWorker(work)
        worker.signals.done.connect(self._on_generated)
        worker.signals.failed.connect(self._on_failed)
        QThreadPool.globalInstance().start(worker)

    def _on_generated(self, result) -> None:
        self._generating = False
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Generate")
        if isinstance(result, str) or getattr(result, "name", None) is None:
            self.preview.setPlainText(f"Generation failed: {result}")
            return
        self._last_generated = result
        self.preview.setPlainText(self._describe(result))

    @staticmethod
    def _describe(world) -> str:
        lines = [f"{world.name} — {world.genre} ({world.tone})", "",
                 world.description, "", "Lore entries:"]
        lines += [f"  • [{e['kind']}] {e['name']}: {e['summary']}"
                  for e in world.entries]
        return "\n".join(lines)

    def _on_failed(self, message: str) -> None:
        self._generating = False
        self.generate_button.setEnabled(True)
        self.generate_button.setText("Generate")
        self.preview.setPlainText(f"Generation failed: {message}")

    # ---- library -----------------------------------------------------------------

    def _save_world(self) -> None:
        if self._worlds is None:
            QMessageBox.information(self, "Unavailable",
                                    "World system not wired up.")
            return
        if self._last_generated is None:
            QMessageBox.information(
                self, "Nothing to save",
                "Generate a world first — or edit a saved one below.")
            return
        generated = self._last_generated
        name, accepted = QInputDialog.getText(
            self, "Save world", "World name:", text=generated.name)
        name = name.strip()
        if not accepted or not name:
            return
        try:
            world = self._worlds.create(name, genre=generated.genre,
                                        tone=generated.tone,
                                        description=generated.description)
            for entry in generated.entries:
                try:
                    self._worlds.add_entry(world.id, entry["kind"],
                                           entry["name"],
                                           summary=entry["summary"],
                                           details=entry["details"])
                except WorldError:
                    pass  # duplicate seed names must not sink the world
        except WorldError as exc:
            QMessageBox.warning(self, "Cannot save world", str(exc))
            return
        self.preview.appendPlainText(f"\nSaved as world {name!r}.")

    def _edit_saved_world(self) -> None:
        if self._worlds is None:
            QMessageBox.information(self, "Unavailable",
                                    "World system not wired up.")
            return
        from .world_editor import WorldEditorDialog
        worlds = self._worlds.list()
        if not worlds:
            QMessageBox.information(self, "No worlds",
                                    "Generate and save a world first.")
            return
        labels = [w.name for w in worlds]
        label, accepted = QInputDialog.getItem(
            self, "Edit saved world", "World:", labels, 0, False)
        if not accepted:
            return
        world = worlds[labels.index(label)]
        dialog = WorldEditorDialog(self._worlds, world, parent=self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
