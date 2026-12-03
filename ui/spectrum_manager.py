import sys

from PySide6.QtCore import Qt, Signal

from PySide6.QtGui import QColor

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QCheckBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QColorDialog
)

import numpy as np

from core.multi_spectrum import MultiSpectrumStore


class SpectrumManager(QWidget):

    # ======================================
    # Signals sent to the Spectrum tab
    # ======================================

    visibility_changed = Signal(int, bool)

    color_changed = Signal(int, str)

    remove_requested = Signal(int)

    zoom_requested = Signal(int)

    clear_requested = Signal()

    normalisation_changed = Signal(bool)

    add_requested = Signal()

    # ======================================
    # Initialise widget
    # ======================================

    def __init__(self, parent=None):

        super().__init__(parent)

        self.store = None

        self.row_lookup = {}

        self.visibility_widgets = {}

        self.color_buttons = {}

        self.updating = False

        layout = QVBoxLayout(self)

        layout.setContentsMargins(
            0, 0, 0, 0
        )

        # ==================================
        # Heading and action buttons
        # ==================================

        heading_layout = QHBoxLayout()

        heading = QLabel(
            "Experimental spectra"
        )

        font = heading.font()
        font.setBold(True)

        heading.setFont(font)

        heading_layout.addWidget(heading)

        heading_layout.addStretch()

        self.add_button = QPushButton(
            "Add LST"
        )

        self.add_button.clicked.connect(
            self.request_add
        )

        heading_layout.addWidget(
            self.add_button
        )

        layout.addLayout(
            heading_layout
        )

        # ==================================
        # Spectrum control buttons
        # ==================================

        controls = QHBoxLayout()

        self.show_all_button = QPushButton(
            "Show all"
        )

        self.hide_all_button = QPushButton(
            "Hide all"
        )

        self.clear_button = QPushButton(
            "Clear comparisons"
        )

        self.show_all_button.clicked.connect(
            lambda: self.request_all_visibility(True)
        )

        self.hide_all_button.clicked.connect(
            lambda: self.request_all_visibility(False)
        )

        self.clear_button.clicked.connect(
            self.request_clear
        )

        controls.addWidget(
            self.show_all_button
        )

        controls.addWidget(
            self.hide_all_button
        )

        controls.addWidget(
            self.clear_button
        )

        controls.addStretch()

        layout.addLayout(controls)

        # ==================================
        # Experimental spectrum table
        # ==================================

        self.table = QTableWidget()

        self.table.setColumnCount(7)

        self.table.setHorizontalHeaderLabels([
            "Show",
            "Color",
            "File",
            "Events",
            "Type",
            "Zoom",
            "Remove"
        ])

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )

        self.table.setSortingEnabled(False)

        self.table.verticalHeader().setVisible(
            False
        )

        self.table.verticalHeader().setDefaultSectionSize(
            32
        )

        self.table.setMinimumHeight(120)

        header = self.table.horizontalHeader()

        for column in (0, 1, 3, 4, 5, 6):

            header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.ResizeToContents
            )

        header.setSectionResizeMode(
            2,
            QHeaderView.ResizeMode.Stretch
        )

        self.table.cellDoubleClicked.connect(
            self.on_double_clicked
        )

        layout.addWidget(self.table)

        # ==================================
        # Normalisation control
        # ==================================

        self.normalise_checkbox = QCheckBox(
            "Normalise spectra to maximum count"
        )

        self.normalise_checkbox.setToolTip(
            "Divide each displayed histogram by "
            "its own maximum count. "
            "Original counts and ToF data "
            "remain unchanged."
        )

        self.normalise_checkbox.toggled.connect(
            self.request_normalisation
        )

        layout.addWidget(
            self.normalise_checkbox
        )

        # ==================================
        # Status information
        # ==================================

        self.status_label = QLabel(
            "No experimental spectra loaded."
        )

        self.status_label.setWordWrap(True)

        layout.addWidget(
            self.status_label
        )

        self.set_store(None)

    # ======================================
    # Attach spectrum storage
    # ======================================

    def set_store(self, store):

        self.store = store

        self.refresh()

    # ======================================
    # Rebuild table from current storage
    # ======================================

    def refresh(self):

        self.updating = True

        try:

            self.table.setRowCount(0)

            self.row_lookup.clear()

            self.visibility_widgets.clear()

            self.color_buttons.clear()

            if self.store is not None:

                for spectrum_id in (
                    self.store.get_spectrum_ids()
                ):

                    record = (
                        self.store.get_spectrum(
                            spectrum_id
                        )
                    )

                    self.insert_spectrum_row(
                        record
                    )

                self.normalise_checkbox.setChecked(
                    self.store.normalised
                )

            else:

                self.normalise_checkbox.setChecked(
                    False
                )

        finally:

            self.updating = False

        self.update_status()

    # ======================================
    # Centre a widget inside a table cell
    # ======================================

    @staticmethod
    def centred_widget(widget):

        container = QWidget()

        layout = QHBoxLayout(container)

        layout.setContentsMargins(
            2, 0, 2, 0
        )

        layout.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        layout.addWidget(widget)

        return container

    # ======================================
    # Insert individual spectrum row
    # ======================================

    def insert_spectrum_row(self, record):

        row = self.table.rowCount()

        spectrum_id = record.spectrum_id

        self.table.insertRow(row)

        self.row_lookup[spectrum_id] = row

        # ------------------------------
        # Visibility checkbox
        # ------------------------------

        checkbox = QCheckBox()

        checkbox.setChecked(
            record.visible
        )

        checkbox.toggled.connect(
            lambda checked, sid=spectrum_id:
                self.request_visibility(
                    sid,
                    checked
                )
        )

        self.visibility_widgets[
            spectrum_id
        ] = checkbox

        self.table.setCellWidget(
            row,
            0,
            self.centred_widget(checkbox)
        )

        # ------------------------------
        # Colour selection
        # ------------------------------

        color_button = QPushButton()

        color_button.setFixedSize(
            24, 22
        )

        color_button.setToolTip(
            "Change spectrum colour"
        )

        self.apply_button_color(
            color_button,
            record.color
        )

        color_button.clicked.connect(
            lambda checked=False, sid=spectrum_id:
                self.choose_color(sid)
        )

        self.color_buttons[
            spectrum_id
        ] = color_button

        self.table.setCellWidget(
            row,
            1,
            self.centred_widget(color_button)
        )

        # ------------------------------
        # Filename
        # ------------------------------

        file_item = QTableWidgetItem(
            record.filename
        )

        file_item.setData(
            Qt.ItemDataRole.UserRole,
            spectrum_id
        )

        file_item.setToolTip(
            str(record.file_path)
        )

        self.table.setItem(
            row,
            2,
            file_item
        )

        # ------------------------------
        # Event count
        # ------------------------------

        events_item = QTableWidgetItem(
            f"{record.event_count:,}"
        )

        events_item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignVCenter
        )

        self.table.setItem(
            row,
            3,
            events_item
        )

        # ------------------------------
        # Spectrum type
        # ------------------------------

        type_item = QTableWidgetItem(
            "Primary"
            if record.primary
            else "Comparison"
        )

        type_item.setTextAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.table.setItem(
            row,
            4,
            type_item
        )

        # ------------------------------
        # Zoom button
        # ------------------------------

        zoom_button = QPushButton(
            "Zoom"
        )

        zoom_button.clicked.connect(
            lambda checked=False, sid=spectrum_id:
                self.request_zoom(sid)
        )

        self.table.setCellWidget(
            row,
            5,
            zoom_button
        )

        # ------------------------------
        # Remove button
        # ------------------------------

        remove_button = QPushButton(
            "Remove"
        )

        remove_button.setEnabled(
            not record.primary
        )

        if record.primary:

            remove_button.setToolTip(
                "Open a new primary LST file "
                "to replace this spectrum."
            )

        remove_button.clicked.connect(
            lambda checked=False, sid=spectrum_id:
                self.request_remove(sid)
        )

        self.table.setCellWidget(
            row,
            6,
            remove_button
        )

    # ======================================
    # Set colour button appearance
    # ======================================

    @staticmethod
    def apply_button_color(button, color):

        button.setStyleSheet(
            "QPushButton {"
            f"background-color: {color};"
            "border: 1px solid #64748b;"
            "border-radius: 3px;"
            "}"
        )

    # ======================================
    # Request additional experimental files
    # ======================================

    def request_add(self):

        if not self.updating:

            self.add_requested.emit()

    # ======================================
    # Visibility controls
    # ======================================

    def request_visibility(
        self,
        spectrum_id,
        visible
    ):

        if self.updating:

            return

        if self.store is None:

            return

        record = self.store.get_spectrum(
            spectrum_id
        )

        if record is None:

            return

        self.visibility_changed.emit(
            spectrum_id,
            bool(visible)
        )

        self.sync_spectrum(
            spectrum_id
        )

    def request_all_visibility(self, visible):

        if self.store is None:

            return

        for spectrum_id in (
            self.store.get_spectrum_ids()
        ):

            self.request_visibility(
                spectrum_id,
                visible
            )

    # ======================================
    # Native Qt colour picker
    # ======================================

    def choose_color(self, spectrum_id):

        if self.store is None:

            return

        record = self.store.get_spectrum(
            spectrum_id
        )

        if record is None:

            return

        color = QColorDialog.getColor(
            QColor(record.color),
            self,
            "Select spectrum colour"
        )

        if color.isValid():

            self.color_changed.emit(
                spectrum_id,
                color.name()
            )

            self.sync_spectrum(
                spectrum_id
            )

    # ======================================
    # Request zoom
    # ======================================

    def request_zoom(self, spectrum_id):

        if self.store is None:

            return

        if self.store.get_spectrum(
            spectrum_id
        ) is not None:

            self.zoom_requested.emit(
                spectrum_id
            )

    def on_double_clicked(self, row, column):

        if column not in (2, 3, 4):

            return

        item = self.table.item(
            row,
            2
        )

        if item is None:

            return

        spectrum_id = int(
            item.data(
                Qt.ItemDataRole.UserRole
            )
        )

        self.request_zoom(
            spectrum_id
        )

    # ======================================
    # Request individual spectrum removal
    # ======================================

    def request_remove(self, spectrum_id):

        if self.store is None:

            return

        record = self.store.get_spectrum(
            spectrum_id
        )

        if record is None or record.primary:

            return

        self.remove_requested.emit(
            spectrum_id
        )

        self.refresh()

    # ======================================
    # Request removal of all comparisons
    # ======================================

    def request_clear(self):

        if self.store is None:

            return

        if not self.store.get_comparison_ids():

            return

        self.clear_requested.emit()

        self.refresh()

    # ======================================
    # Request normalisation
    # ======================================

    def request_normalisation(
        self,
        normalised
    ):

        if self.updating:

            return

        self.normalisation_changed.emit(
            bool(normalised)
        )

        if self.store is not None:

            previous = (
                self.normalise_checkbox.blockSignals(
                    True
                )
            )

            try:

                self.normalise_checkbox.setChecked(
                    self.store.normalised
                )

            finally:

                self.normalise_checkbox.blockSignals(
                    previous
                )

        self.update_status()

    # ======================================
    # Synchronise an individual row
    # ======================================

    def sync_spectrum(self, spectrum_id):

        if self.store is None:

            return

        record = self.store.get_spectrum(
            spectrum_id
        )

        if record is None:

            self.refresh()

            return

        checkbox = self.visibility_widgets.get(
            spectrum_id
        )

        if checkbox is not None:

            previous = checkbox.blockSignals(
                True
            )

            try:

                checkbox.setChecked(
                    record.visible
                )

            finally:

                checkbox.blockSignals(
                    previous
                )

        color_button = self.color_buttons.get(
            spectrum_id
        )

        if color_button is not None:

            self.apply_button_color(
                color_button,
                record.color
            )

        self.update_status()

    # ======================================
    # Update spectrum status
    # ======================================

    def update_status(self):

        if self.store is None:

            total = 0
            visible = 0
            comparisons = 0
            normalised = False

        else:

            total = len(
                self.store.get_spectrum_ids()
            )

            visible = len(
                self.store.get_visible_ids()
            )

            comparisons = len(
                self.store.get_comparison_ids()
            )

            normalised = (
                self.store.normalised
            )

        self.add_button.setEnabled(
            total > 0
        )

        self.show_all_button.setEnabled(
            total > 0
        )

        self.hide_all_button.setEnabled(
            total > 0
        )

        self.clear_button.setEnabled(
            comparisons > 0
        )

        self.normalise_checkbox.setEnabled(
            total > 0
        )

        if total == 0:

            self.status_label.setText(
                "No experimental spectra loaded."
            )

            return

        mode = (
            "Normalised counts"
            if normalised
            else "Raw counts"
        )

        self.status_label.setText(
            f"{total} spectra loaded | "
            f"{visible} visible | "
            f"{total - visible} hidden | "
            f"{mode}"
        )


# ==========================================
# Standalone graphical test
# ==========================================

def create_test_store():

    rng = np.random.default_rng(42)

    store = MultiSpectrumStore(
        bin_width_ns=2.0
    )

    store.add_spectrum(
        "Hg_079.lst",

        rng.normal(
            55502730,
            15,
            136518
        ),

        primary=True
    )

    store.add_spectrum(
        "Hg_080.lst",

        rng.normal(
            55502735,
            17,
            98210
        )
    )

    store.add_spectrum(
        "Hg_081.lst",

        rng.normal(
            55502725,
            12,
            76240
        )
    )

    return store


# ==========================================
# Connect test manager to storage
# ==========================================

def connect_test_manager(manager, store):

    manager.visibility_changed.connect(
        store.set_visibility
    )

    manager.color_changed.connect(
        store.set_color
    )

    manager.remove_requested.connect(
        store.remove_spectrum
    )

    manager.clear_requested.connect(
        store.clear_comparisons
    )

    manager.normalisation_changed.connect(
        store.set_normalised
    )

    manager.zoom_requested.connect(
        lambda sid: print(
            f"Zoom requested: "
            f"{store.get_spectrum(sid).filename}"
        )
    )

    manager.add_requested.connect(
        lambda: print(
            "Add LST requested."
        )
    )


# ==========================================
# Automated graphical validation
# ==========================================

def test_spectrum_manager():

    print("SPECTRUM MANAGER SELF-TEST")
    print("=" * 65)

    store = create_test_store()

    manager = SpectrumManager()

    manager.set_store(store)

    connect_test_manager(
        manager,
        store
    )

    ids = store.get_spectrum_ids()

    first, second, third = ids

    # ======================================
    # Initial table
    # ======================================

    assert manager.table.rowCount() == 3

    assert len(manager.row_lookup) == 3

    assert not manager.table.cellWidget(
        0, 6
    ).isEnabled()

    print("Initial spectrum table: PASS")

    # ======================================
    # Independent visibility
    # ======================================

    manager.visibility_widgets[
        second
    ].setChecked(False)

    assert not store.get_spectrum(
        second
    ).visible

    assert store.get_spectrum(
        first
    ).visible

    print("Independent visibility: PASS")

    # ======================================
    # Hide and show all
    # ======================================

    manager.request_all_visibility(False)

    assert len(
        store.get_visible_ids()
    ) == 0

    manager.request_all_visibility(True)

    assert len(
        store.get_visible_ids()
    ) == 3

    print("Show/hide all: PASS")

    # ======================================
    # Colour synchronisation
    # ======================================

    manager.color_changed.emit(
        second,
        "#ff0000"
    )

    manager.sync_spectrum(second)

    assert (
        store.get_spectrum(second).color
        == "#ff0000"
    )

    assert "#ff0000" in (
        manager.color_buttons[
            second
        ].styleSheet()
    )

    print("Colour synchronisation: PASS")

    # ======================================
    # Normalisation
    # ======================================

    manager.normalise_checkbox.setChecked(
        True
    )

    assert store.normalised

    manager.normalise_checkbox.setChecked(
        False
    )

    assert not store.normalised

    print("Normalisation controls: PASS")

    # ======================================
    # Zoom request
    # ======================================

    zoom_ids = []

    manager.zoom_requested.connect(
        zoom_ids.append
    )

    manager.request_zoom(second)

    assert zoom_ids == [second]

    print("Zoom signal: PASS")

    # ======================================
    # Remove middle comparison
    # ======================================

    manager.request_remove(second)

    assert manager.table.rowCount() == 2

    assert store.get_spectrum(second) is None

    assert manager.row_lookup[third] == 1

    print("Comparison removal and row mapping: PASS")

    # ======================================
    # Protect primary spectrum
    # ======================================

    manager.request_remove(first)

    assert store.get_spectrum(first) is not None

    assert manager.table.rowCount() == 2

    print("Primary spectrum protection: PASS")

    # ======================================
    # Clear comparisons
    # ======================================

    manager.request_clear()

    assert manager.table.rowCount() == 1

    assert len(store.records) == 1

    assert store.get_primary() is not None

    print("Clear comparisons: PASS")

    # ======================================
    # Empty store
    # ======================================

    store.clear()

    manager.refresh()

    assert manager.table.rowCount() == 0

    assert not manager.add_button.isEnabled()

    assert not manager.normalise_checkbox.isEnabled()

    print("Empty spectrum store: PASS")

    manager.close()

    print(
        "\nAll spectrum manager self-tests passed."
    )


# ==========================================
# Standalone application
# ==========================================

if __name__ == "__main__":

    app = QApplication(sys.argv)

    test_spectrum_manager()

    store = create_test_store()

    window = QWidget()

    window.setWindowTitle(
        "MR-ToF — Spectrum Manager Test"
    )

    layout = QVBoxLayout(window)

    manager = SpectrumManager()

    manager.set_store(store)

    connect_test_manager(
        manager,
        store
    )

    layout.addWidget(manager)

    window.resize(
        1000,
        350
    )

    window.show()

    sys.exit(app.exec())
