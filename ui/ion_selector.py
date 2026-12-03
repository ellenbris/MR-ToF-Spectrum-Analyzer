from pathlib import Path
from collections import Counter
import sys
import time

import pandas as pd

from PySide6.QtCore import (
    Qt,
    Signal,
    QSignalBlocker,
    QAbstractListModel,
    QModelIndex
)

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QFormLayout,
    QLabel,
    QComboBox,
    QCompleter,
    QGroupBox,
    QMessageBox
)

from core.persistent_species import (
    PersistentSpeciesDatabase
)


# ==========================================
# Lightweight shared catalogue model
# ==========================================

class IonCatalogueModel(QAbstractListModel):
    """
    Read-only model containing one AME
    species catalogue.

    Multiple IonSelector widgets may share
    the same model without sharing their
    current selections.
    """

    SPECIES_ID_ROLE = Qt.ItemDataRole.UserRole

    def __init__(
        self,
        species_table,
        version=None,
        parent=None
    ):

        super().__init__(parent)

        start = time.perf_counter()

        self.version = version

        required_columns = {
            "excel_row",
            "species",
            "charge",
            "mass_u",
            "mq",
            "mass_number"
        }

        missing = (
            required_columns
            - set(species_table.columns)
        )

        if missing:

            raise ValueError(
                "Missing catalogue columns: "
                + ", ".join(sorted(missing))
            )

        df = species_table.sort_values(
            ["species", "charge", "excel_row"]
        ).reset_index(drop=True)

        if df["excel_row"].duplicated().any():

            raise ValueError(
                "Duplicate species identifiers."
            )

        self.species_table = df

        self.records = df.to_dict(
            "records"
        )

        self.labels = []
        self.ids = []

        self.species_lookup = {}
        self.index_lookup = {}
        self.name_lookup = {}
        self.label_lookup = {}

        # ----------------------------------
        # Detect ambiguous display names
        # ----------------------------------

        base_labels = [
            self.format_species(record)
            for record in self.records
        ]

        label_counts = Counter(
            base_labels
        )

        # ----------------------------------
        # Prepare lookup dictionaries
        # ----------------------------------

        for index, record in enumerate(
            self.records
        ):

            species_id = int(
                record["excel_row"]
            )

            name = str(
                record["species"]
            )

            label = base_labels[index]

            # Distinguish entries with identical
            # names and charge states.

            if label_counts[label] > 1:

                label += (
                    f" [row {species_id}]"
                )

            self.labels.append(label)
            self.ids.append(species_id)

            self.species_lookup[
                species_id
            ] = record

            self.index_lookup[
                species_id
            ] = index

            self.name_lookup.setdefault(
                name.casefold(),
                []
            ).append(species_id)

            self.label_lookup[
                label.casefold()
            ] = species_id

        self.prepare_seconds = (
            time.perf_counter() - start
        )

        print(
            f"Catalogue model AME{version}: "
            f"{len(df):,} species | "
            f"{self.prepare_seconds:.4f} s"
        )

    # ======================================
    # Display formatting
    # ======================================

    @staticmethod
    def format_species(record):

        name = str(
            record["species"]
        )

        charge = int(
            record["charge"]
        )

        return f"{name} ({charge}+)"

    # ======================================
    # Model dimensions
    # ======================================

    def rowCount(
        self,
        parent=QModelIndex()
    ):

        if parent.isValid():

            return 0

        return len(self.labels)

    # ======================================
    # Fast data retrieval
    # ======================================

    def data(
        self,
        index,
        role=Qt.ItemDataRole.DisplayRole
    ):

        if not index.isValid():

            return None

        row = index.row()

        if not (
            0 <= row < len(self.labels)
        ):

            return None

        if role in (
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.EditRole
        ):

            return self.labels[row]

        if role == self.SPECIES_ID_ROLE:

            return self.ids[row]

        if role == Qt.ItemDataRole.ToolTipRole:

            record = self.records[row]

            return (
                f"Species: {record['species']}\n"
                f"Charge: {record['charge']}+\n"
                f"Composition: "
                f"{record.get('composition', '')}\n"
                f"Mass: {record['mass_u']:.12f} u\n"
                f"m/q: {record['mq']:.12f} u/e\n"
                f"AME evaluation: {self.version}"
            )

        return None

    # ======================================
    # Model item flags
    # ======================================

    def flags(self, index):

        if not index.isValid():

            return Qt.ItemFlag.NoItemFlags

        return (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
        )

    # ======================================
    # Retrieve species record
    # ======================================

    def get_species(self, species_id):

        return self.species_lookup.get(
            int(species_id)
        )


# ==========================================
# Searchable ion selector
# ==========================================

class IonSelector(QComboBox):
    """
    Searchable selector using a lightweight
    catalogue model.

    Each selector maintains an independent
    selection and autocomplete popup.
    """

    selection_changed = Signal(object)

    def __init__(
        self,
        parent=None,
        default_species=None
    ):

        super().__init__(parent)

        self.default_species = (
            default_species
        )

        self.catalogue = None

        self.active_ame = None
        self.selected_id = None

        # ==================================
        # Editable combo box
        # ==================================

        self.setEditable(True)

        self.setInsertPolicy(
            QComboBox.InsertPolicy.NoInsert
        )

        self.setMaxVisibleItems(15)

        self.setMinimumWidth(220)

        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy
            .AdjustToMinimumContentsLengthWithIcon
        )

        self.setMinimumContentsLength(20)

        self.lineEdit().setPlaceholderText(
            "Type an isotope or molecule..."
        )

        # ==================================
        # Independent autocomplete
        # ==================================

        self.completer_model = QCompleter(
            self
        )

        self.completer_model.setCaseSensitivity(
            Qt.CaseSensitivity.CaseInsensitive
        )

        self.completer_model.setFilterMode(
            Qt.MatchFlag.MatchContains
        )

        self.completer_model.setCompletionMode(
            QCompleter.CompletionMode.PopupCompletion
        )

        self.completer_model.setCompletionRole(
            Qt.ItemDataRole.DisplayRole
        )

        self.completer_model.setMaxVisibleItems(
            15
        )

        self.setCompleter(
            self.completer_model
        )

        # ==================================
        # Selection signals
        # ==================================

        self.activated.connect(
            self.on_item_activated
        )

        self.completer_model.activated[str].connect(
            self.on_completion_activated
        )

        self.lineEdit().textEdited.connect(
            self.on_text_edited
        )

        self.lineEdit().editingFinished.connect(
            self.on_editing_finished
        )

    # ======================================
    # Install a shared catalogue
    # ======================================

    def set_catalogue(
        self,
        catalogue,
        emit_signal=True
    ):

        start = time.perf_counter()

        if not isinstance(
            catalogue,
            IonCatalogueModel
        ):

            raise TypeError(
                "Expected an IonCatalogueModel."
            )

        if catalogue is self.catalogue:

            return

        previous_id = self.selected_id

        first_catalogue = (
            self.catalogue is None
        )

        # Retain a reference to the old model
        # until the combo and completer have
        # both been connected to the new one.

        old_catalogue = self.catalogue

        combo_blocker = QSignalBlocker(self)

        line_blocker = QSignalBlocker(
            self.lineEdit()
        )

        completer_blocker = QSignalBlocker(
            self.completer_model
        )

        try:

            self.hidePopup()

            self.completer_model.popup().hide()

            # Replace the complete model instead
            # of clearing thousands of items.

            self.setModel(catalogue)

            self.completer_model.setModel(
                catalogue
            )

            self.setCompleter(
                self.completer_model
            )

            self.catalogue = catalogue

            self.active_ame = (
                catalogue.version
            )

            self.setCurrentIndex(-1)

            self.lineEdit().clear()

            self.selected_id = None

            # ------------------------------
            # Restore the selected identity
            # ------------------------------

            if previous_id is not None:

                self.select_species_id(
                    previous_id,
                    emit_signal=False
                )

            elif (
                first_catalogue
                and self.default_species
            ):

                self.select_species(
                    self.default_species,
                    charge=1,
                    emit_signal=False
                )

        finally:

            del completer_blocker
            del line_blocker
            del combo_blocker

        del old_catalogue

        if emit_signal:

            self.selection_changed.emit(
                self.get_selected_species()
            )

        elapsed = (
            time.perf_counter() - start
        )

        print(
            f"Ion selector AME{self.active_ame}: "
            f"model attached in {elapsed:.4f} s"
        )

    # ======================================
    # Compatibility with standalone use
    # ======================================

    def set_species_table(
        self,
        species_table,
        version=None
    ):

        catalogue = IonCatalogueModel(
            species_table,
            version=version
        )

        self.set_catalogue(
            catalogue
        )

    # ======================================
    # Select by unique catalogue identifier
    # ======================================

    def select_species_id(
        self,
        species_id,
        emit_signal=True
    ):

        if self.catalogue is None:

            return False

        species_id = int(species_id)

        index = self.catalogue.index_lookup.get(
            species_id
        )

        if index is None:

            return False

        self.setCurrentIndex(index)

        self.setEditText(
            self.catalogue.labels[index]
        )

        self.selected_id = species_id

        if emit_signal:

            self.selection_changed.emit(
                self.get_selected_species()
            )

        return True

    # ======================================
    # Select by name and charge
    # ======================================

    def select_species(
        self,
        name,
        charge=None,
        emit_signal=True
    ):

        if self.catalogue is None:

            return False

        name = str(name).strip().casefold()

        matching_ids = (
            self.catalogue.name_lookup.get(
                name,
                []
            )
        )

        if charge is not None:

            matching_ids = [
                species_id

                for species_id in matching_ids

                if int(
                    self.catalogue.species_lookup[
                        species_id
                    ]["charge"]
                ) == int(charge)
            ]

        if len(matching_ids) != 1:

            return False

        return self.select_species_id(
            matching_ids[0],
            emit_signal=emit_signal
        )

    # ======================================
    # Retrieve selected scientific record
    # ======================================

    def get_selected_species(self):

        if self.catalogue is None:

            return None

        if self.selected_id is None:

            return None

        index = self.catalogue.index_lookup.get(
            self.selected_id
        )

        if index is None:

            return None

        expected_text = (
            self.catalogue.labels[index]
        )

        if (
            self.currentText().strip()
            != expected_text
        ):

            return None

        record = self.catalogue.get_species(
            self.selected_id
        )

        if record is None:

            return None

        return dict(record)

    # ======================================
    # Convenience access methods
    # ======================================

    def get_species_name(self):

        record = self.get_selected_species()

        if record is None:

            return None

        return str(record["species"])

    def get_charge(self):

        record = self.get_selected_species()

        if record is None:

            return None

        return int(record["charge"])

    def get_mq(self):

        record = self.get_selected_species()

        if record is None:

            raise ValueError(
                "No valid ion selected."
            )

        return float(record["mq"])

    # ======================================
    # Dropdown item selected
    # ======================================

    def on_item_activated(self, index):

        if self.catalogue is None:

            return

        species_id = self.itemData(
            index,
            IonCatalogueModel.SPECIES_ID_ROLE
        )

        if species_id is None:

            self.selected_id = None

            self.selection_changed.emit(None)

            return

        self.select_species_id(
            species_id
        )

    # ======================================
    # Autocomplete item selected
    # ======================================

    def on_completion_activated(self, text):

        if self.catalogue is None:

            return

        species_id = (
            self.catalogue.label_lookup.get(
                text.strip().casefold()
            )
        )

        if species_id is not None:

            self.select_species_id(
                species_id
            )

    # ======================================
    # User edits selection
    # ======================================

    def on_text_edited(self, text):

        self.selected_id = None

        self.selection_changed.emit(None)

    # ======================================
    # Resolve completed text entry
    # ======================================

    def on_editing_finished(self):

        if self.catalogue is None:

            return

        # Avoid emitting unnecessary selection
        # changes if the selection is unchanged.

        if self.get_selected_species() is not None:

            return

        text = self.currentText().strip()

        if not text:

            self.selected_id = None

            self.selection_changed.emit(None)

            return

        # Exact formatted catalogue label.

        species_id = (
            self.catalogue.label_lookup.get(
                text.casefold()
            )
        )

        if species_id is not None:

            self.select_species_id(
                species_id
            )

            return

        # Plain name, only when unambiguous.

        if self.select_species(text):

            return

        self.selected_id = None

        self.selection_changed.emit(None)


# ==========================================
# Shared catalogue cache
# ==========================================

class IonCatalogueCache:
    """
    Retain one catalogue model per AME version.

    Multiple widgets may use the same model.
    """

    def __init__(self, database):

        self.database = database
        self.models = {}

    def load(self, version):

        start = time.perf_counter()

        version = int(version)

        # Use the existing database freshness
        # checks and in-memory species cache.

        species = self.database.load(
            version
        )

        # Rebuild models if the backend has
        # invalidated its underlying tables.

        for cached_version in list(
            self.models
        ):

            current_table = (
                self.database.usable_tables.get(
                    cached_version
                )
            )

            cached_table = (
                self.models[cached_version][0]
            )

            if current_table is not cached_table:

                del self.models[
                    cached_version
                ]

        if version in self.models:

            model = self.models[version][1]

            source = "Memory"

        else:

            model = IonCatalogueModel(
                species,
                version=version
            )

            self.models[version] = (
                species,
                model
            )

            source = "New model"

        elapsed = (
            time.perf_counter() - start
        )

        print(
            f"Shared catalogue AME{version}: "
            f"{source} | {elapsed:.4f} s"
        )

        return model


# ==========================================
# Independent scientific validation
# ==========================================

def test_ion_selector(cache):

    print("ION SELECTOR SELF-TEST")
    print("=" * 65)

    catalogue_2026 = cache.load(2026)

    selector = IonSelector(
        default_species="Ni-58"
    )

    selector.set_catalogue(
        catalogue_2026
    )

    if selector.count() != 23176:

        raise AssertionError(
            "Unexpected catalogue count."
        )

    if selector.get_species_name() != "Ni-58":

        raise AssertionError(
            "Default selection failed."
        )

    print("Default selection: PASS")

    # ==================================
    # Reference ion validation
    # ==================================

    for name in (
        "K-39",
        "Ni-58",
        "Rb-85",
        "Cs-133",
        "RbFF-127"
    ):

        if not selector.select_species(
            name,
            charge=1
        ):

            raise AssertionError(
                f"Unable to select {name}."
            )

        actual = (
            selector.get_selected_species()
        )

        species = (
            catalogue_2026.species_table
        )

        expected = species[
            (species["species"] == name)
            & (species["charge"] == 1)
        ].iloc[0]

        if actual["mass_u"] != expected["mass_u"]:

            raise AssertionError(
                f"Mass mismatch: {name}"
            )

        if actual["mq"] != expected["mq"]:

            raise AssertionError(
                f"Mass-to-charge mismatch: {name}"
            )

        print(
            f"{name:12s} | "
            f"m/q = {actual['mq']:.12f} | "
            "PASS"
        )

    # ==================================
    # Validate five shared selectors
    # ==================================

    print("\nSHARED MODEL VALIDATION")
    print("-" * 65)

    defaults = [
        "Ni-58",
        "K-39",
        "Rb-85",
        "K-39",
        "Rb-85"
    ]

    selectors = []

    shared_start = time.perf_counter()

    for name in defaults:

        widget = IonSelector(
            default_species=name
        )

        widget.set_catalogue(
            catalogue_2026
        )

        selectors.append(widget)

    for widget in selectors:

        if widget.model() is not catalogue_2026:

            raise AssertionError(
                "Catalogue model is not shared."
            )

    # Changing one selector must not
    # affect any other selector.

    selectors[0].select_species(
        "Cs-133",
        charge=1
    )

    expected_names = [
        "Cs-133",
        "K-39",
        "Rb-85",
        "K-39",
        "Rb-85"
    ]

    actual_names = [
        widget.get_species_name()
        for widget in selectors
    ]

    if actual_names != expected_names:

        raise AssertionError(
            "Selector states are not independent."
        )

    print("Five shared selectors: PASS")

    print("Independent selections: PASS")

    print(
        "Five-selector construction:",
        f"{time.perf_counter() - shared_start:.4f} s"
    )

    # ==================================
    # AME switching validation
    # ==================================

    print("\nAME SWITCHING VALIDATION")
    print("-" * 65)

    selector.select_species(
        "Ni-58",
        charge=1
    )

    previous_id = selector.selected_id

    old_mq = selector.get_mq()

    catalogue_2020 = cache.load(2020)

    switch_start = time.perf_counter()

    selector.set_catalogue(
        catalogue_2020
    )

    if selector.selected_id != previous_id:

        raise AssertionError(
            "Species identity was not preserved."
        )

    new_mq = selector.get_mq()

    if old_mq == new_mq:

        raise AssertionError(
            "Mass did not change with AME version."
        )

    # Validate shared selectors across
    # the same AME switch.

    for widget in selectors:

        widget.set_catalogue(
            catalogue_2020
        )

    actual_names = [
        widget.get_species_name()
        for widget in selectors
    ]

    if actual_names != expected_names:

        raise AssertionError(
            "Shared selections were not preserved."
        )

    print(
        "Six-selector AME switching time:",
        f"{time.perf_counter() - switch_start:.4f} s"
    )

    print("AME switching: PASS")

    print(
        f"Ni-58 AME2026 m/q: {old_mq:.12f}"
    )

    print(
        f"Ni-58 AME2020 m/q: {new_mq:.12f}"
    )

    # ==================================
    # Cached model switching
    # ==================================

    restored = cache.load(2026)

    if restored is not catalogue_2026:

        raise AssertionError(
            "Cached model was not reused."
        )

    selector.set_catalogue(restored)

    if selector.get_mq() != old_mq:

        raise AssertionError(
            "Cached mass was not restored."
        )

    print("Cached AME model reuse: PASS")

    # ==================================
    # Invalid selection validation
    # ==================================

    selector.setEditText(
        "Not a real species"
    )

    selector.on_editing_finished()

    if selector.get_selected_species() is not None:

        raise AssertionError(
            "Invalid species accepted."
        )

    print("Invalid species rejection: PASS")

    # ==================================
    # Explicit charge-state validation
    # ==================================

    species = catalogue_2026.species_table

    multiply_charged = species[
        species["charge"] > 1
    ]

    for _, row in multiply_charged.iterrows():

        species_id = int(
            row["excel_row"]
        )

        if not selector.select_species_id(
            species_id
        ):

            raise AssertionError(
                "Charge-state selection failed."
            )

        record = selector.get_selected_species()

        if record["charge"] != row["charge"]:

            raise AssertionError(
                "Incorrect selected charge."
            )

        if record["mq"] != row["mq"]:

            raise AssertionError(
                "Incorrect charged-ion m/q."
            )

    print(
        "Multiply charged ion validation: "
        f"PASS | {len(multiply_charged)} entries"
    )

    print(
        "\nAll ion selector self-tests passed."
    )


# ==========================================
# Independent graphical test window
# ==========================================

class IonSelectorTestWindow(QWidget):

    def __init__(self, cache):

        super().__init__()

        self.cache = cache

        self.setWindowTitle(
            "MR-ToF — Shared Ion Selector Test"
        )

        self.resize(950, 700)

        layout = QVBoxLayout(self)

        # ==================================
        # AME selection
        # ==================================

        ame_group = QGroupBox(
            "Atomic mass evaluation"
        )

        ame_form = QFormLayout(ame_group)

        self.ame_combo = QComboBox()

        for version in (
            2026, 2020, 2016, 2013, 2003
        ):

            self.ame_combo.addItem(
                f"AME{version}",
                version
            )

        ame_form.addRow(
            "Mass evaluation:",
            self.ame_combo
        )

        layout.addWidget(ame_group)

        # ==================================
        # Five independent ion selectors
        # ==================================

        selection_group = QGroupBox(
            "Shared catalogue selectors"
        )

        selection_form = QFormLayout(
            selection_group
        )

        fields = [
            ("ioi", "Ion of interest:", "Ni-58"),

            ("ref1", "Reference ion 1:", "K-39"),

            ("ref2", "Reference ion 2:", "Rb-85"),

            (
                "outside1",
                "Outside reference 1:",
                "K-39"
            ),

            (
                "outside2",
                "Outside reference 2:",
                "Rb-85"
            )
        ]

        self.selectors = {}

        self.mass_labels = {}

        for key, label, default in fields:

            selector = IonSelector(
                default_species=default
            )

            mass_label = QLabel(
                "m/q: -"
            )

            mass_label.setWordWrap(True)

            selection_form.addRow(
                label,
                selector
            )

            selection_form.addRow(
                mass_label
            )

            self.selectors[key] = selector

            self.mass_labels[key] = mass_label

            selector.selection_changed.connect(
                lambda record, k=key:
                    self.update_selection(k, record)
            )

        layout.addWidget(
            selection_group
        )

        # ==================================
        # Status and performance
        # ==================================

        self.performance_label = QLabel("")

        self.performance_label.setWordWrap(
            True
        )

        layout.addWidget(
            self.performance_label
        )

        layout.addStretch()

        self.ame_combo.currentIndexChanged.connect(
            self.load_catalogue
        )

        self.load_catalogue()

    # ======================================
    # Load selected evaluation
    # ======================================

    def load_catalogue(self, *args):

        start = time.perf_counter()

        version = int(
            self.ame_combo.currentData()
        )

        try:

            catalogue = self.cache.load(
                version
            )

            attach_start = time.perf_counter()

            for selector in (
                self.selectors.values()
            ):

                selector.set_catalogue(
                    catalogue
                )

            attach_seconds = (
                time.perf_counter()
                - attach_start
            )

            elapsed = (
                time.perf_counter() - start
            )

            self.performance_label.setText(
                f"AME{version} | "
                f"{catalogue.rowCount():,} species | "
                f"One shared model | "
                f"Five-selector attachment: "
                f"{attach_seconds:.3f} s | "
                f"Total: {elapsed:.3f} s"
            )

            print(
                f"Five-selector GUI AME{version}: "
                f"attachment={attach_seconds:.4f} s | "
                f"total={elapsed:.4f} s"
            )

        except Exception as error:

            QMessageBox.critical(
                self,
                "Catalogue error",
                str(error)
            )

    # ======================================
    # Display selected ion mass
    # ======================================

    def update_selection(
        self,
        key,
        record
    ):

        label = self.mass_labels[key]

        if record is None:

            label.setText(
                "No valid ion selected."
            )

            return

        estimated = record.get(
            "mass_estimated",
            pd.NA
        )

        if pd.isna(estimated):

            estimation_status = "Unknown"

        elif bool(estimated):

            estimation_status = "Yes"

        else:

            estimation_status = "No"

        label.setText(
            f"m/q: {record['mq']:.12f} u/e | "
            f"Composition: "
            f"{record.get('composition', '')} | "
            f"Estimated: {estimation_status}"
        )


# ==========================================
# Application entry point
# ==========================================

if __name__ == "__main__":

    app = QApplication(sys.argv)

    data_dir = (
        Path(__file__).resolve().parents[1]
        / "data"
    )

    excel_files = list(
        data_dir.glob("2025*.xlsm")
    )

    if len(excel_files) != 1:

        raise ValueError(
            "Expected exactly one original "
            "2025 species workbook."
        )

    database = PersistentSpeciesDatabase(
        excel_files[0]
    )

    cache = IonCatalogueCache(
        database
    )

    test_ion_selector(cache)

    window = IonSelectorTestWindow(
        cache
    )

    window.show()

    sys.exit(app.exec())