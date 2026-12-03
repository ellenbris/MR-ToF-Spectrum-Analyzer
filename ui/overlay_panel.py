from dataclasses import dataclass
from pathlib import Path
import sys
import math

from PySide6.QtCore import (
    Qt,
    Signal
)

from PySide6.QtGui import QColor

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QColorDialog,
    QCheckBox,
    QSizePolicy
)


# ==========================================
# Overlay information
# ==========================================

@dataclass
class OverlayRecord:

    species_id: int
    species: str
    charge: int
    tof_ns: float
    color: str

    visible: bool = True


# ==========================================
# Active overlay management panel
# ==========================================

class OverlayPanel(QWidget):
    """
    Manage active species overlays.

    The panel does not directly modify the
    experimental spectrum.

    Instead, it emits signals that the
    Spectrum tab can connect to its
    plotting methods.
    """

    visibility_changed = Signal(int, bool)

    color_changed = Signal(int, str)

    remove_requested = Signal(int)

    zoom_requested = Signal(int)

    clear_requested = Signal()

    DEFAULT_COLORS = [
        "#60a5fa",
        "#f59e0b",
        "#4ade80",
        "#c084fc",
        "#f472b6",
        "#22d3ee",
        "#facc15",
        "#fb923c"
    ]

    def __init__(self, parent=None):

        super().__init__(parent)

        self.overlays = {}

        self.row_lookup = {}

        self.visibility_widgets = {}

        self.color_buttons = {}

        self.color_index = 0

        self.updating = False

        # ==================================
        # Main layout
        # ==================================

        layout = QVBoxLayout(self)

        layout.setContentsMargins(
            0, 0, 0, 0
        )

        # ==================================
        # Heading and global actions
        # ==================================

        heading_layout = QHBoxLayout()

        self.heading = QLabel(
            "Active species overlays"
        )

        font = self.heading.font()

        font.setBold(True)

        self.heading.setFont(font)

        heading_layout.addWidget(
            self.heading
        )

        heading_layout.addStretch()

        self.show_all_button = QPushButton(
            "Show all"
        )

        self.show_all_button.clicked.connect(
            self.show_all
        )

        heading_layout.addWidget(
            self.show_all_button
        )

        self.hide_all_button = QPushButton(
            "Hide all"
        )

        self.hide_all_button.clicked.connect(
            self.hide_all
        )

        heading_layout.addWidget(
            self.hide_all_button
        )

        self.clear_button = QPushButton(
            "Clear all"
        )

        self.clear_button.clicked.connect(
            self.request_clear
        )

        heading_layout.addWidget(
            self.clear_button
        )

        layout.addLayout(
            heading_layout
        )

        # ==================================
        # Overlay table
        # ==================================

        self.table = QTableWidget()

        self.table.setColumnCount(7)

        self.table.setHorizontalHeaderLabels(
            [
                "Show",
                "Color",
                "Species",
                "Charge",
                "Predicted ToF (ns)",
                "Zoom",
                "Remove"
            ]
        )

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )

        self.table.setAlternatingRowColors(
            True
        )

        self.table.setSortingEnabled(False)

        header = (
            self.table.horizontalHeader()
        )

        for column in (
            0, 1, 3, 5, 6
        ):

            header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.ResizeToContents
            )

        header.setSectionResizeMode(
            2,
            QHeaderView.ResizeMode.Stretch
        )

        header.setSectionResizeMode(
            4,
            QHeaderView.ResizeMode.Stretch
        )

        vertical_header = (
            self.table.verticalHeader()
        )

        vertical_header.setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed
        )

        vertical_header.setDefaultSectionSize(
            32
        )

        self.table.setMinimumHeight(140)

        self.table.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding
        )

        self.table.cellDoubleClicked.connect(
            self.on_double_clicked
        )

        layout.addWidget(
            self.table
        )

        # ==================================
        # Overlay status
        # ==================================

        self.status_label = QLabel(
            "No active overlays."
        )

        self.status_label.setWordWrap(True)

        layout.addWidget(
            self.status_label
        )

        self.update_status()

    # ======================================
    # Select next default color
    # ======================================

    def next_color(self):

        color = self.DEFAULT_COLORS[
            self.color_index
            % len(self.DEFAULT_COLORS)
        ]

        self.color_index += 1

        return color

    # ======================================
    # Validate color
    # ======================================

    @staticmethod
    def validate_color(color):

        qcolor = QColor(str(color))

        if not qcolor.isValid():

            raise ValueError(
                f"Invalid overlay color: {color}"
            )

        return qcolor.name()

    # ======================================
    # Add overlay
    # ======================================

    def add_overlay(
        self,
        species_id,
        species,
        charge,
        tof_ns,
        color=None,
        visible=True
    ):

        species_id = int(species_id)

        # Prevent duplicate overlays.

        if species_id in self.overlays:

            return False

        species = str(species)

        charge = int(charge)

        tof_ns = float(tof_ns)

        if not math.isfinite(tof_ns):

            raise ValueError(
                "Predicted ToF must be finite."
            )

        if charge <= 0:

            raise ValueError(
                "Overlay charge must be positive."
            )

        if color is None:

            color = self.next_color()

        color = self.validate_color(
            color
        )

        record = OverlayRecord(
            species_id=species_id,
            species=species,
            charge=charge,
            tof_ns=tof_ns,
            color=color,
            visible=bool(visible)
        )

        self.overlays[species_id] = record

        self.insert_overlay_row(
            record
        )

        self.update_status()

        return True

    # ======================================
    # Insert one table row
    # ======================================

    def insert_overlay_row(self, record):

        species_id = record.species_id

        row = self.table.rowCount()

        self.table.insertRow(row)

        self.row_lookup[species_id] = row

        # ----------------------------------
        # Visibility checkbox
        # ----------------------------------

        visibility_container = QWidget()

        visibility_layout = QHBoxLayout(
            visibility_container
        )

        visibility_layout.setContentsMargins(
            0, 0, 0, 0
        )

        visibility_layout.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        checkbox = QCheckBox()

        checkbox.setChecked(
            record.visible
        )

        checkbox.toggled.connect(
            lambda checked, sid=species_id:
                self.set_visibility(
                    sid,
                    checked
                )
        )

        visibility_layout.addWidget(
            checkbox
        )

        self.visibility_widgets[
            species_id
        ] = checkbox

        self.table.setCellWidget(
            row,
            0,
            visibility_container
        )

        # ----------------------------------
        # Color selector
        # ----------------------------------

        color_button = QPushButton("")

        color_button.setFixedSize(
            30,
            23
        )

        color_button.clicked.connect(
            lambda checked=False, sid=species_id:
                self.choose_color(sid)
        )

        color_container = QWidget()

        color_layout = QHBoxLayout(
            color_container
        )

        color_layout.setContentsMargins(
            2, 0, 2, 0
        )

        color_layout.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        color_layout.addWidget(
            color_button
        )

        self.color_buttons[
            species_id
        ] = color_button

        self.table.setCellWidget(
            row,
            1,
            color_container
        )

        self.update_color_button(
            species_id
        )

        # ----------------------------------
        # Species name and identity
        # ----------------------------------

        name_item = QTableWidgetItem(
            record.species
        )

        name_item.setData(
            Qt.ItemDataRole.UserRole,
            species_id
        )

        name_item.setToolTip(
            f"Catalogue ID: {species_id}"
        )

        self.table.setItem(
            row,
            2,
            name_item
        )

        # ----------------------------------
        # Charge state
        # ----------------------------------

        charge_item = QTableWidgetItem(
            f"{record.charge}+"
        )

        charge_item.setTextAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.table.setItem(
            row,
            3,
            charge_item
        )

        # ----------------------------------
        # Predicted ToF
        # ----------------------------------

        tof_item = QTableWidgetItem(
            f"{record.tof_ns:.3f}"
        )

        tof_item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignVCenter
        )

        self.table.setItem(
            row,
            4,
            tof_item
        )

        # ----------------------------------
        # Zoom button
        # ----------------------------------

        zoom_button = QPushButton(
            "Zoom"
        )

        zoom_button.setToolTip(
            "Navigate to this predicted ToF"
        )

        zoom_button.clicked.connect(
            lambda checked=False, sid=species_id:
                self.request_zoom(sid)
        )

        self.table.setCellWidget(
            row,
            5,
            zoom_button
        )

        # ----------------------------------
        # Remove button
        # ----------------------------------

        remove_button = QPushButton(
            "Remove"
        )

        remove_button.clicked.connect(
            lambda checked=False, sid=species_id:
                self.request_remove(sid)
        )

        self.table.setCellWidget(
            row,
            6,
            remove_button
        )

    # ======================================
    # Update color button appearance
    # ======================================

    def update_color_button(
        self,
        species_id
    ):

        record = self.overlays.get(
            species_id
        )

        button = self.color_buttons.get(
            species_id
        )

        if record is None or button is None:

            return

        button.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {record.color};
                border: 1px solid #808080;
                border-radius: 3px;
            }}
            """
        )

        button.setToolTip(
            f"Change color: {record.color}"
        )

    # ======================================
    # Show or hide individual overlay
    # ======================================

    def set_visibility(
        self,
        species_id,
        visible,
        emit_signal=True
    ):

        species_id = int(species_id)

        record = self.overlays.get(
            species_id
        )

        if record is None:

            return False

        visible = bool(visible)

        changed = (
            record.visible != visible
        )

        record.visible = visible

        checkbox = self.visibility_widgets.get(
            species_id
        )

        if checkbox is not None:

            previous_state = (
                checkbox.blockSignals(True)
            )

            try:

                checkbox.setChecked(
                    visible
                )

            finally:

                checkbox.blockSignals(
                    previous_state
                )

        self.update_status()

        if changed and emit_signal:

            self.visibility_changed.emit(
                species_id,
                visible
            )

        return True

    # ======================================
    # Show all overlays
    # ======================================

    def show_all(self):

        for species_id in list(
            self.overlays
        ):

            self.set_visibility(
                species_id,
                True
            )

    # ======================================
    # Hide all overlays
    # ======================================

    def hide_all(self):

        for species_id in list(
            self.overlays
        ):

            self.set_visibility(
                species_id,
                False
            )

    # ======================================
    # Change individual overlay color
    # ======================================

    def set_color(
        self,
        species_id,
        color,
        emit_signal=True
    ):

        species_id = int(species_id)

        record = self.overlays.get(
            species_id
        )

        if record is None:

            return False

        color = self.validate_color(
            color
        )

        changed = (
            record.color != color
        )

        record.color = color

        self.update_color_button(
            species_id
        )

        if changed and emit_signal:

            self.color_changed.emit(
                species_id,
                color
            )

        return True

    # ======================================
    # Open color selection dialog
    # ======================================

    def choose_color(self, species_id):

        record = self.overlays.get(
            species_id
        )

        if record is None:

            return

        color = QColorDialog.getColor(
            QColor(record.color),
            self,
            f"Overlay color — {record.species}"
        )

        if not color.isValid():

            return

        self.set_color(
            species_id,
            color.name()
        )

    # ======================================
    # Update predicted ToF
    # ======================================

    def set_tof(
        self,
        species_id,
        tof_ns
    ):

        species_id = int(species_id)

        record = self.overlays.get(
            species_id
        )

        if record is None:

            return False

        tof_ns = float(tof_ns)

        if not math.isfinite(tof_ns):

            raise ValueError(
                "Predicted ToF must be finite."
            )

        record.tof_ns = tof_ns

        row = self.row_lookup[
            species_id
        ]

        item = self.table.item(
            row,
            4
        )

        if item is not None:

            item.setText(
                f"{tof_ns:.3f}"
            )

        return True

    # ======================================
    # Request zoom
    # ======================================

    def request_zoom(self, species_id):

        if species_id in self.overlays:

            self.zoom_requested.emit(
                species_id
            )

    # ======================================
    # Double-click species to zoom
    # ======================================

    def on_double_clicked(
        self,
        row,
        column
    ):

        if column not in (2, 3, 4):

            return

        item = self.table.item(
            row,
            2
        )

        if item is None:

            return

        species_id = item.data(
            Qt.ItemDataRole.UserRole
        )

        if species_id is not None:

            self.request_zoom(
                int(species_id)
            )

    # ======================================
    # Request overlay removal
    # ======================================

    def request_remove(
        self,
        species_id
    ):

        if species_id in self.overlays:

            self.remove_requested.emit(
                species_id
            )

    # ======================================
    # Remove confirmed overlay
    # ======================================

    def remove_overlay(
        self,
        species_id
    ):

        species_id = int(species_id)

        if species_id not in self.overlays:

            return False

        row = self.row_lookup.pop(
            species_id
        )

        self.overlays.pop(
            species_id
        )

        self.visibility_widgets.pop(
            species_id,
            None
        )

        self.color_buttons.pop(
            species_id,
            None
        )

        self.table.removeRow(row)

        # Update row indices after deletion.

        for sid, old_row in list(
            self.row_lookup.items()
        ):

            if old_row > row:

                self.row_lookup[sid] = (
                    old_row - 1
                )

        self.update_status()

        return True

    # ======================================
    # Request clear all
    # ======================================

    def request_clear(self):

        if self.overlays:

            self.clear_requested.emit()

    # ======================================
    # Clear confirmed overlays
    # ======================================

    def clear_overlays(self):

        self.overlays.clear()

        self.row_lookup.clear()

        self.visibility_widgets.clear()

        self.color_buttons.clear()

        self.table.setRowCount(0)

        self.color_index = 0

        self.update_status()

    # ======================================
    # Retrieve overlay information
    # ======================================

    def get_overlay(
        self,
        species_id
    ):

        return self.overlays.get(
            int(species_id)
        )

    def get_overlay_ids(self):

        return list(
            self.overlays.keys()
        )

    def get_visible_ids(self):

        return [
            species_id

            for species_id, record
            in self.overlays.items()

            if record.visible
        ]

    # ======================================
    # Update status information
    # ======================================

    def update_status(self):

        total = len(
            self.overlays
        )

        visible = sum(
            record.visible

            for record in
            self.overlays.values()
        )

        hidden = total - visible

        self.heading.setText(
            f"Active species overlays ({total})"
        )

        self.status_label.setText(
            f"{total} active overlays | "
            f"{visible} visible | "
            f"{hidden} hidden"
        )

        enabled = total > 0

        self.show_all_button.setEnabled(
            enabled
        )

        self.hide_all_button.setEnabled(
            enabled
        )

        self.clear_button.setEnabled(
            enabled
        )


# ==========================================
# Independent overlay panel self-test
# ==========================================

def test_overlay_panel():

    print("OVERLAY PANEL SELF-TEST")

    print("=" * 65)

    panel = OverlayPanel()

    events = {
        "visibility": [],
        "color": [],
        "zoom": [],
        "remove": [],
        "clear": []
    }

    panel.visibility_changed.connect(
        lambda sid, visible:
            events["visibility"].append(
                (sid, visible)
            )
    )

    panel.color_changed.connect(
        lambda sid, color:
            events["color"].append(
                (sid, color)
            )
    )

    panel.zoom_requested.connect(
        lambda sid:
            events["zoom"].append(sid)
    )

    panel.remove_requested.connect(
        lambda sid:
            events["remove"].append(sid)
    )

    panel.clear_requested.connect(
        lambda:
            events["clear"].append(True)
    )

    # ======================================
    # Add three test overlays
    # ======================================

    assert panel.add_overlay(
        101,
        "Cs-133",
        1,
        55502622.6
    )

    assert panel.add_overlay(
        102,
        "Ba-133",
        1,
        55502738.7
    )

    assert panel.add_overlay(
        103,
        "Xe-133",
        1,
        55502718.4
    )

    assert len(panel.overlays) == 3

    assert panel.table.rowCount() == 3

    print("Overlay addition: PASS")

    # ======================================
    # Reject duplicate identities
    # ======================================

    assert not panel.add_overlay(
        101,
        "Cs-133",
        1,
        55502622.6
    )

    assert len(panel.overlays) == 3

    print("Duplicate prevention: PASS")

    # ======================================
    # Individual visibility
    # ======================================

    panel.set_visibility(
        102,
        False
    )

    assert not panel.overlays[102].visible

    assert len(panel.overlays) == 3

    assert (102, False) in (
        events["visibility"]
    )

    print(
        "Hide without removal: PASS"
    )

    # ======================================
    # Global visibility controls
    # ======================================

    panel.hide_all()

    assert len(
        panel.get_visible_ids()
    ) == 0

    assert len(panel.overlays) == 3

    panel.show_all()

    assert len(
        panel.get_visible_ids()
    ) == 3

    print("Show all / Hide all: PASS")

    # ======================================
    # Color updates
    # ======================================

    panel.set_color(
        101,
        "#ff0000"
    )

    assert panel.overlays[101].color == (
        "#ff0000"
    )

    assert (101, "#ff0000") in (
        events["color"]
    )

    print("Color selection signal: PASS")

    # ======================================
    # Zoom request
    # ======================================

    panel.request_zoom(103)

    assert events["zoom"][-1] == 103

    print("Zoom request signal: PASS")

    # ======================================
    # Remove middle overlay
    # ======================================

    panel.request_remove(102)

    assert events["remove"][-1] == 102

    assert panel.remove_overlay(102)

    assert len(panel.overlays) == 2

    assert panel.table.rowCount() == 2

    assert panel.row_lookup[103] == 1

    print("Individual removal: PASS")

    print("Table row remapping: PASS")

    # ======================================
    # Update predicted ToF
    # ======================================

    panel.set_tof(
        103,
        55502720.123
    )

    assert panel.overlays[103].tof_ns == (
        55502720.123
    )

    item = panel.table.item(
        panel.row_lookup[103],
        4
    )

    assert item.text() == (
        "55502720.123"
    )

    print("Predicted ToF update: PASS")

    # ======================================
    # Clear all overlays
    # ======================================

    panel.request_clear()

    assert events["clear"][-1]

    panel.clear_overlays()

    assert len(panel.overlays) == 0

    assert panel.table.rowCount() == 0

    assert len(panel.row_lookup) == 0

    assert len(
        panel.visibility_widgets
    ) == 0

    assert len(
        panel.color_buttons
    ) == 0

    print("Clear all overlays: PASS")

    # ======================================
    # Repeated addition after clearing
    # ======================================

    panel.add_overlay(
        104,
        "Rb-85",
        1,
        44363462.0
    )

    assert panel.table.rowCount() == 1

    assert panel.row_lookup[104] == 0

    assert panel.overlays[104].color == (
        panel.DEFAULT_COLORS[0]
    )

    print("Reuse after clearing: PASS")

    print(
        "\nAll overlay panel self-tests passed."
    )


# ==========================================
# Independent graphical test window
# ==========================================

class OverlayTestWindow(QWidget):

    def __init__(self):

        super().__init__()

        self.setWindowTitle(
            "MR-ToF — Overlay Manager Test"
        )

        self.resize(
            1100,
            450
        )

        layout = QVBoxLayout(self)

        heading = QLabel(
            "Active Species Overlay Manager"
        )

        font = heading.font()

        font.setBold(True)

        font.setPointSize(
            font.pointSize() + 4
        )

        heading.setFont(font)

        layout.addWidget(heading)

        description = QLabel(
            "Standalone interface test. "
            "The overlay positions are illustrative "
            "and are not connected to a live spectrum."
        )

        description.setWordWrap(True)

        layout.addWidget(description)

        # ==================================
        # Overlay panel
        # ==================================

        self.panel = OverlayPanel()

        layout.addWidget(
            self.panel,
            1
        )

        # ==================================
        # Test controls
        # ==================================

        controls = QHBoxLayout()

        reload_button = QPushButton(
            "Restore test overlays"
        )

        reload_button.clicked.connect(
            self.restore_test_overlays
        )

        controls.addWidget(
            reload_button
        )

        controls.addStretch()

        layout.addLayout(controls)

        self.event_label = QLabel(
            "Last operation: -"
        )

        self.event_label.setWordWrap(True)

        layout.addWidget(
            self.event_label
        )

        # ==================================
        # Connect overlay signals
        # ==================================

        self.panel.visibility_changed.connect(
            self.on_visibility_changed
        )

        self.panel.color_changed.connect(
            self.on_color_changed
        )

        self.panel.remove_requested.connect(
            self.on_remove_requested
        )

        self.panel.zoom_requested.connect(
            self.on_zoom_requested
        )

        self.panel.clear_requested.connect(
            self.on_clear_requested
        )

        self.restore_test_overlays()

    # ======================================
    # Restore illustrative test overlays
    # ======================================

    def restore_test_overlays(self):

        self.panel.clear_overlays()

        test_overlays = [
            (
                101,
                "Cs-133",
                1,
                55502622.6
            ),
            (
                102,
                "Ba-133",
                1,
                55502738.7
            ),
            (
                103,
                "Xe-133",
                1,
                55502718.4
            ),
            (
                104,
                "PdFO-133",
                1,
                55502740.4
            )
        ]

        for overlay in test_overlays:

            self.panel.add_overlay(
                *overlay
            )

        self.report(
            "Test overlays restored."
        )

    # ======================================
    # Display emitted events
    # ======================================

    def report(self, message):

        self.event_label.setText(
            f"Last operation: {message}"
        )

        print(message)

    def on_visibility_changed(
        self,
        species_id,
        visible
    ):

        record = self.panel.get_overlay(
            species_id
        )

        if record is None:

            return

        state = (
            "Visible" if visible else "Hidden"
        )

        self.report(
            f"{record.species}: {state}"
        )

    def on_color_changed(
        self,
        species_id,
        color
    ):

        record = self.panel.get_overlay(
            species_id
        )

        if record is None:

            return

        self.report(
            f"{record.species}: "
            f"Color changed to {color}"
        )

    def on_remove_requested(
        self,
        species_id
    ):

        record = self.panel.get_overlay(
            species_id
        )

        if record is None:

            return

        name = record.species

        self.panel.remove_overlay(
            species_id
        )

        self.report(
            f"Removed {name}"
        )

    def on_zoom_requested(
        self,
        species_id
    ):

        record = self.panel.get_overlay(
            species_id
        )

        if record is None:

            return

        self.report(
            f"Zoom requested: {record.species} "
            f"at {record.tof_ns:.3f} ns"
        )

    def on_clear_requested(self):

        self.panel.clear_overlays()

        self.report(
            "All overlays cleared."
        )


# ==========================================
# Application entry point
# ==========================================

if __name__ == "__main__":

    app = QApplication(sys.argv)

    test_overlay_panel()

    window = OverlayTestWindow()

    window.show()

    sys.exit(app.exec())
