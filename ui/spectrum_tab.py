from pathlib import Path
import time

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import (
    Qt, QTimer, Slot, QEvent, Signal
)

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QFileDialog,
    QDoubleSpinBox,
    QCheckBox,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QProgressBar,
    QSplitter,
    QDialog
)

from core.lst_worker import LSTLoadWorker
from core.species_search import search_species

from core.multi_spectrum import (
    MultiSpectrumStore,
    calculate_aligned_histogram
)

from ui.overlay_panel import OverlayPanel
from ui.overlay_search import OverlaySearchDialog
from ui.spectrum_manager import SpectrumManager


# ==========================================
# Time-of-flight axis
# ==========================================

class ToFAxis(pg.AxisItem):

    def tickStrings(self, values, scale, spacing):

        return [
            f"{value:.1f}"
            for value in values
        ]


# ==========================================
# Spectrum analysis tab
# ==========================================

class SpectrumTab(QWidget):

    session_file_loaded = Signal(bool)

    def __init__(self):

        super().__init__()

        # ==================================
        # Experimental data
        # ==================================

        self.df = None
        self.tof = None
        self.file_path = None
        self.selected_tof = 0.0

        self.spectrum_store = MultiSpectrumStore(
            bin_width_ns=1.0
        )

        self.spectrum_curves = {}

        # ==================================
        # Comparison loading state
        # ==================================

        self.comparison_queue = []
        self.loading_comparison = False
        self.comparison_errors = []
        self.comparison_loaded_count = 0
        self.loading_result_received = False

        # ==================================
        # Background worker
        # ==================================

        self.load_worker = None
        self.loading_path = None
        self.loading_start = None
        self.loading_error = None

        self.close_guard_window = None

        # ==================================
        # Calibration and predictions
        # ==================================

        self.predictions = None
        self.matches = None
        self.ioi_mass_number = None

        self.prediction_lookup = {}

        # ==================================
        # Species overlays
        # ==================================

        self.species_overlays = {}

        # ==================================
        # Independent overlay search
        # ==================================

        self.overlay_search_dialog = None
        self.search_dialog_predictions = None

        # ==================================
        # Main layout
        # ==================================

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()

        # ==================================
        # Open primary experimental file
        # ==================================

        self.open_button = QPushButton(
            "Open LST File"
        )

        self.open_button.clicked.connect(
            self.open_file
        )

        controls.addWidget(self.open_button)

        # ==================================
        # Add comparison files
        # ==================================

        self.add_lst_button = QPushButton(
            "Add LST"
        )

        self.add_lst_button.setEnabled(False)

        self.add_lst_button.setToolTip(
            "Add experimental spectra acquired "
            "at the same number of revolutions."
        )

        self.add_lst_button.clicked.connect(
            self.add_comparison_files
        )

        controls.addWidget(
            self.add_lst_button
        )

        # ==================================
        # Manage experimental spectra
        # ==================================

        self.manage_spectra_button = QPushButton(
            "Manage spectra (0)"
        )

        self.manage_spectra_button.clicked.connect(
            self.open_spectrum_manager
        )

        controls.addWidget(
            self.manage_spectra_button
        )

        # ==================================
        # Histogram bin width
        # ==================================

        controls.addWidget(
            QLabel("Bin width (ns):")
        )

        self.bin_width = QDoubleSpinBox()

        self.bin_width.setRange(0.1, 1000)
        self.bin_width.setDecimals(1)
        self.bin_width.setSingleStep(0.1)
        self.bin_width.setValue(1.0)
        self.bin_width.setKeyboardTracking(False)

        self.bin_width.valueChanged.connect(
            self.plot_spectrum
        )

        controls.addWidget(self.bin_width)

        # ==================================
        # Logarithmic scale
        # ==================================

        self.log_checkbox = QCheckBox(
            "Log scale"
        )

        self.log_checkbox.toggled.connect(
            self.change_scale
        )

        controls.addWidget(self.log_checkbox)

        # ==================================
        # Plot navigation
        # ==================================

        self.reset_button = QPushButton(
            "Reset Zoom"
        )

        self.reset_button.clicked.connect(
            self.reset_zoom
        )

        controls.addWidget(self.reset_button)

        self.zoom_check_button = QPushButton(
            "Zoom to Check ToF"
        )

        self.zoom_check_button.clicked.connect(
            self.zoom_to_check_tof
        )

        controls.addWidget(
            self.zoom_check_button
        )

        controls.addStretch()

        layout.addLayout(controls)

        # ==================================
        # File information
        # ==================================

        self.file_label = QLabel(
            "No experimental file loaded."
        )

        self.file_label.setWordWrap(True)

        layout.addWidget(self.file_label)

        self.performance_label = QLabel(
            "Loading time: -"
        )

        self.performance_label.setWordWrap(True)

        layout.addWidget(
            self.performance_label
        )

        # ==================================
        # Background loading indicator
        # ==================================

        self.loading_status = QLabel("")

        self.loading_status.setWordWrap(True)
        self.loading_status.hide()

        layout.addWidget(self.loading_status)

        self.loading_progress = QProgressBar()

        self.loading_progress.setRange(0, 0)
        self.loading_progress.setTextVisible(False)
        self.loading_progress.setMaximumHeight(10)
        self.loading_progress.hide()

        layout.addWidget(self.loading_progress)

        # ==================================
        # Check ToF controls
        # ==================================

        tof_controls = QHBoxLayout()

        tof_controls.addWidget(
            QLabel("Check ToF (ns):")
        )

        self.check_tof = QDoubleSpinBox()

        self.check_tof.setDecimals(1)
        self.check_tof.setRange(0, 1e12)
        self.check_tof.setSingleStep(1.0)
        self.check_tof.setKeyboardTracking(False)
        self.check_tof.setEnabled(False)

        self.check_tof.valueChanged.connect(
            self.on_check_tof_changed
        )

        tof_controls.addWidget(self.check_tof)
        tof_controls.addStretch()

        layout.addLayout(tof_controls)

        # ==================================
        # Main vertical splitter
        # ==================================

        self.main_splitter = QSplitter(
            Qt.Orientation.Vertical
        )

        self.main_splitter.setChildrenCollapsible(
            False
        )

        layout.addWidget(
            self.main_splitter,
            1
        )

        # ==================================
        # Experimental spectrum manager
        # ==================================

        self.spectrum_manager = SpectrumManager()

        self.spectrum_manager.set_store(
            self.spectrum_store
        )

        self.spectrum_manager.visibility_changed.connect(
            self.set_spectrum_visibility
        )

        self.spectrum_manager.color_changed.connect(
            self.set_spectrum_color
        )

        self.spectrum_manager.zoom_requested.connect(
            self.zoom_to_spectrum
        )

        self.spectrum_manager.remove_requested.connect(
            self.remove_comparison_spectrum
        )

        self.spectrum_manager.clear_requested.connect(
            self.clear_comparison_spectra
        )

        self.spectrum_manager.normalisation_changed.connect(
            self.set_spectrum_normalisation
        )

        self.spectrum_manager.add_requested.connect(
            self.add_comparison_files
        )

        # ==================================
        # Separate spectrum manager window
        # ==================================

        self.spectrum_manager_dialog = QDialog(self)

        self.spectrum_manager_dialog.setWindowTitle(
            "Experimental spectra"
        )

        self.spectrum_manager_dialog.setModal(False)

        self.spectrum_manager_dialog.setAttribute(
            Qt.WidgetAttribute.WA_DeleteOnClose,
            False
        )

        manager_layout = QVBoxLayout(
            self.spectrum_manager_dialog
        )

        manager_layout.addWidget(
            self.spectrum_manager
        )

        self.spectrum_manager_dialog.resize(
            1000, 350
        )

        # ==================================
        # Interactive spectrum plot
        # ==================================

        self.plot_widget = pg.PlotWidget(
            axisItems={
                "bottom": ToFAxis(
                    orientation="bottom"
                )
            }
        )

        self.plot_widget.setBackground(
            "#101419"
        )

        self.plot_widget.setLabel(
            "bottom",
            "Time of flight",
            units="ns"
        )

        self.plot_widget.setLabel(
            "left",
            "Counts"
        )

        self.plot_widget.showGrid(
            x=True,
            y=True,
            alpha=0.2
        )

        self.plot_widget.setMinimumHeight(180)

        self.curve = self.plot_widget.plot(
            [],
            [],
            pen=pg.mkPen(
                "#dce5ef",
                width=1.5
            ),
            stepMode="center"
        )

        # ==================================
        # Draggable ToF cursor
        # ==================================

        self.tof_cursor = pg.InfiniteLine(
            pos=0,
            angle=90,
            movable=True,
            bounds=(0, 1e12),
            pen=pg.mkPen(
                "#ef4444",
                width=2
            ),
            hoverPen=pg.mkPen(
                "#facc15",
                width=2
            )
        )

        self.tof_cursor.setZValue(20)

        self.plot_widget.addItem(
            self.tof_cursor,
            ignoreBounds=True
        )

        self.tof_cursor.hide()

        self.tof_cursor.sigPositionChanged.connect(
            self.on_cursor_moved
        )

        self.plot_widget.scene().sigMouseClicked.connect(
            self.on_spectrum_clicked
        )

        self.main_splitter.addWidget(
            self.plot_widget
        )

        # ==================================
        # Lower horizontal splitter
        # ==================================

        self.lower_splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        self.lower_splitter.setChildrenCollapsible(
            False
        )

        self.main_splitter.addWidget(
            self.lower_splitter
        )

        # ==================================
        # Candidate search panel
        # ==================================

        candidate_panel = QWidget()

        candidate_layout = QVBoxLayout(
            candidate_panel
        )

        candidate_layout.setContentsMargins(
            0, 0, 0, 0
        )

        heading = QLabel(
            "Candidate species"
        )

        font = heading.font()
        font.setBold(True)
        heading.setFont(font)

        candidate_layout.addWidget(heading)

        # ==================================
        # Species search controls
        # ==================================

        search_controls = QHBoxLayout()

        search_controls.addWidget(
            QLabel("Tolerance (ns):")
        )

        self.tolerance = QDoubleSpinBox()

        self.tolerance.setRange(0, 1e9)
        self.tolerance.setDecimals(1)
        self.tolerance.setValue(150.0)
        self.tolerance.setKeyboardTracking(False)

        search_controls.addWidget(
            self.tolerance
        )

        self.isobars_only = QCheckBox(
            "IOI isobars only"
        )

        search_controls.addWidget(
            self.isobars_only
        )

        search_controls.addStretch()

        candidate_layout.addLayout(
            search_controls
        )

        # ==================================
        # Candidate species table
        # ==================================

        self.candidate_table = QTableWidget()

        self.candidate_table.setColumnCount(7)

        self.candidate_table.setHorizontalHeaderLabels([
            "Add",
            "Species",
            "A",
            "Charge",
            "Predicted ToF (ns)",
            "Acq. Delay FAST (ns)",
            "Delta ToF (ns)"
        ])

        self.candidate_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        self.candidate_table.setAlternatingRowColors(
            True
        )

        self.candidate_table.setSortingEnabled(
            False
        )

        self.candidate_table.setMinimumHeight(
            120
        )

        candidate_header = (
            self.candidate_table.horizontalHeader()
        )

        for column in (0, 2, 3):

            candidate_header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.ResizeToContents
            )

        for column in (1, 4, 5, 6):

            candidate_header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.Stretch
            )

        self.candidate_table.itemChanged.connect(
            self.on_candidate_changed
        )

        candidate_layout.addWidget(
            self.candidate_table,
            1
        )

        self.search_status = QLabel(
            "Apply a calibration to enable species search."
        )

        self.search_status.setWordWrap(True)

        candidate_layout.addWidget(
            self.search_status
        )

        self.lower_splitter.addWidget(
            candidate_panel
        )

        # ==================================
        # Overlay manager container
        # ==================================

        overlay_container = QWidget()

        overlay_layout = QVBoxLayout(
            overlay_container
        )

        overlay_layout.setContentsMargins(
            0, 0, 0, 0
        )

        # ==================================
        # Independent search button
        # ==================================

        self.overlay_search_button = QPushButton(
            "Search all species"
        )

        self.overlay_search_button.setToolTip(
            "Search the entire calibrated species "
            "catalogue, independently of the "
            "current Check ToF and tolerance."
        )

        self.overlay_search_button.setEnabled(False)

        self.overlay_search_button.clicked.connect(
            self.open_overlay_search
        )

        overlay_layout.addWidget(
            self.overlay_search_button
        )

        # ==================================
        # Active species overlay manager
        # ==================================

        self.overlay_panel = OverlayPanel()

        overlay_layout.addWidget(
            self.overlay_panel,
            1
        )

        self.lower_splitter.addWidget(
            overlay_container
        )

        self.overlay_panel.visibility_changed.connect(
            self.set_overlay_visibility
        )

        self.overlay_panel.color_changed.connect(
            self.set_overlay_color
        )

        self.overlay_panel.remove_requested.connect(
            self.remove_species_overlay
        )

        self.overlay_panel.zoom_requested.connect(
            self.zoom_to_overlay
        )

        self.overlay_panel.clear_requested.connect(
            self.clear_overlays
        )

        # ==================================
        # Splitter proportions
        # ==================================

        self.main_splitter.setStretchFactor(0, 3)
        self.main_splitter.setStretchFactor(1, 2)

        self.main_splitter.setSizes([
            500,
            320
        ])

        self.lower_splitter.setStretchFactor(0, 1)
        self.lower_splitter.setStretchFactor(1, 1)

        self.lower_splitter.setSizes([
            720,
            720
        ])

        # ==================================
        # Debounced species searching
        # ==================================

        self.search_timer = QTimer(self)

        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(100)

        self.search_timer.timeout.connect(
            self.update_candidates
        )

        self.tolerance.valueChanged.connect(
            self.schedule_search
        )

        self.isobars_only.toggled.connect(
            self.schedule_search
        )

        # ==================================
        # Safe application shutdown
        # ==================================

        app = QApplication.instance()

        if app is not None:

            app.aboutToQuit.connect(
                self.wait_for_worker
            )

    # ======================================
    # Prevent closing during loading
    # ======================================

    def install_close_guard(self):

        main_window = self.window()

        if self.close_guard_window is main_window:
            return

        if self.close_guard_window is not None:

            self.close_guard_window.removeEventFilter(
                self
            )

        main_window.installEventFilter(self)

        self.close_guard_window = main_window

    def eventFilter(self, watched, event):

        if (
            watched is self.close_guard_window
            and event.type() == QEvent.Type.Close
            and (
                self.load_worker is not None
                or self.loading_comparison
            )
        ):

            self.loading_status.setText(
                "Experimental file loading is still "
                "in progress. Close the application "
                "after loading completes."
            )

            self.loading_status.show()

            event.ignore()

            return True

        return super().eventFilter(
            watched,
            event
        )

    @Slot()
    def wait_for_worker(self):

        if self.load_worker is not None:

            if self.load_worker.isRunning():

                self.load_worker.wait()

    # ======================================
    # Export spectrum configuration
    # ======================================

    def get_spectrum_configuration(self):

        if (
            self.load_worker is not None
            or self.loading_comparison
        ):

            raise RuntimeError(
                "Cannot save a session while "
                "experimental files are loading."
            )

        # Multiple-spectrum session support
        # will be added in Step 49D.

        if (
            self.spectrum_store.get_comparison_ids()
        ):

            raise ValueError(
                "Multiple-spectrum session saving "
                "is not implemented yet.\n\n"
                "Remove comparison spectra before "
                "saving this session."
            )

        overlays = []

        for species_id in (
            self.overlay_panel.get_overlay_ids()
        ):

            record = self.overlay_panel.get_overlay(
                species_id
            )

            if record is None:
                continue

            overlays.append({
                "species_id": int(species_id),
                "species": str(record.species),
                "charge": int(record.charge),
                "color": str(record.color),
                "visible": bool(record.visible)
            })

        x_range = None
        y_range = None

        if self.tof is not None:

            view_range = (
                self.plot_widget
                .getViewBox()
                .viewRange()
            )

            x_range = [
                float(value)
                for value in view_range[0]
            ]

            y_range = [
                float(value)
                for value in view_range[1]
            ]

        return {
            "file_path": (
                str(Path(self.file_path).resolve())
                if self.file_path is not None
                else None
            ),

            "bin_width_ns": float(
                self.bin_width.value()
            ),

            "log_scale": bool(
                self.log_checkbox.isChecked()
            ),

            "check_tof_ns": float(
                self.check_tof.value()
            ),

            "tolerance_ns": float(
                self.tolerance.value()
            ),

            "isobars_only": bool(
                self.isobars_only.isChecked()
            ),

            "x_range": x_range,

            "y_range": y_range,

            "overlays": overlays
        }

    # ======================================
    # Restore spectrum display settings
    # ======================================

    def restore_spectrum_settings(self, config):

        if self.load_worker is not None:

            raise RuntimeError(
                "Wait until experimental file "
                "loading has completed."
            )

        self.bin_width.setValue(
            config["bin_width_ns"]
        )

        self.log_checkbox.setChecked(
            config["log_scale"]
        )

        self.tolerance.setValue(
            config["tolerance_ns"]
        )

        self.isobars_only.setChecked(
            config["isobars_only"]
        )

        if self.tof is not None:

            self.plot_spectrum()

            self.set_check_position(
                config["check_tof_ns"],
                schedule=False
            )

        self.update_candidates()

    # ======================================
    # Restore saved species overlays
    # ======================================

    def restore_session_overlays(self, overlays):

        if self.load_worker is not None:

            raise RuntimeError(
                "Cannot restore overlays while "
                "experimental data is loading."
            )

        if overlays and self.tof is None:

            raise ValueError(
                "Load an experimental spectrum first."
            )

        if overlays and self.predictions is None:

            raise ValueError(
                "Apply calibration before "
                "restoring overlays."
            )

        resolved = []
        warnings = []
        used_ids = set()

        for saved in overlays:

            species_id = int(saved["species_id"])
            name = saved["species"]
            charge = int(saved["charge"])

            record = self.prediction_lookup.get(
                species_id
            )

            valid = (
                record is not None
                and record[0] == name
                and int(record[1]) == charge
            )

            if not valid:

                matches = [
                    sid
                    for sid, candidate in
                    self.prediction_lookup.items()
                    if candidate[0] == name
                    and int(candidate[1]) == charge
                ]

                if len(matches) != 1:

                    warnings.append(
                        f"Could not restore "
                        f"{name} ({charge}+)."
                    )

                    continue

                species_id = matches[0]

            if species_id in used_ids:

                warnings.append(
                    f"Duplicate overlay skipped: "
                    f"{name} ({charge}+)."
                )

                continue

            used_ids.add(species_id)

            resolved.append(
                (species_id, saved)
            )

        self.clear_overlays(refresh=False)

        for species_id, saved in resolved:

            try:

                added = self.add_species_overlay(
                    species_id,
                    refresh=False
                )

                if not added:

                    raise ValueError(
                        "Overlay could not be added."
                    )

                self.set_overlay_color(
                    species_id,
                    saved["color"]
                )

                self.set_overlay_visibility(
                    species_id,
                    saved["visible"]
                )

            except Exception as error:

                self.remove_species_overlay(
                    species_id
                )

                warnings.append(
                    f"{saved['species']}: {error}"
                )

        self.sync_overlay_interfaces()

        return warnings

    # ======================================
    # Restore plot zoom
    # ======================================

    def restore_session_zoom(self, config):

        if self.tof is None:
            return

        x_range = config.get("x_range")
        y_range = config.get("y_range")

        view_box = self.plot_widget.getViewBox()

        if x_range is not None:

            view_box.setXRange(
                x_range[0],
                x_range[1],
                padding=0
            )

        if y_range is not None:

            view_box.setYRange(
                y_range[0],
                y_range[1],
                padding=0
            )

    # ======================================
    # Open separate spectrum manager
    # ======================================

    def open_spectrum_manager(self):

        self.spectrum_manager.refresh()

        self.update_spectrum_manager_button()

        self.spectrum_manager_dialog.show()
        self.spectrum_manager_dialog.raise_()
        self.spectrum_manager_dialog.activateWindow()

    # ======================================
    # Update spectrum manager button
    # ======================================

    def update_spectrum_manager_button(self):

        count = len(
            self.spectrum_store.records
        )

        self.manage_spectra_button.setText(
            f"Manage spectra ({count})"
        )

    # ======================================
    # Register new primary spectrum
    # ======================================

    def register_primary_spectrum(self, new_store):

        record = new_store.get_primary()

        # Remove old comparison curves.

        for curve in self.spectrum_curves.values():

            if curve is not self.curve:

                self.plot_widget.removeItem(
                    curve
                )

        self.spectrum_curves.clear()

        self.spectrum_store = new_store

        # Reuse the primary curve.

        self.spectrum_curves[
            record.spectrum_id
        ] = self.curve

        self.spectrum_manager.set_store(
            self.spectrum_store
        )

        self.refresh_spectrum_curves()

        self.update_spectrum_manager_button()

    # ======================================
    # Refresh all experimental curves
    # ======================================

    def refresh_spectrum_curves(self):

        for spectrum_id in (
            self.spectrum_store.get_spectrum_ids()
        ):

            self.refresh_spectrum_curve(
                spectrum_id
            )

        if self.spectrum_store.normalised:

            self.plot_widget.setLabel(
                "left",
                "Relative counts"
            )

        else:

            self.plot_widget.setLabel(
                "left",
                "Counts"
            )

    # ======================================
    # Refresh individual experimental curve
    # ======================================

    def refresh_spectrum_curve(self, spectrum_id):

        record = self.spectrum_store.get_spectrum(
            spectrum_id
        )

        curve = self.spectrum_curves.get(
            spectrum_id
        )

        if record is None or curve is None:
            return

        edges, counts = (
            self.spectrum_store.get_plot_data(
                spectrum_id
            )
        )

        curve.setData(
            edges,
            counts
        )

        curve.setLogMode(
            False,
            self.log_checkbox.isChecked()
        )

        curve.setPen(
            pg.mkPen(
                record.color,
                width=1
            )
        )

        curve.setVisible(
            record.visible
        )

    # ======================================
    # Individual spectrum visibility
    # ======================================

    def set_spectrum_visibility(
        self,
        spectrum_id,
        visible
    ):

        changed = (
            self.spectrum_store.set_visibility(
                spectrum_id,
                visible
            )
        )

        if not changed:
            return

        curve = self.spectrum_curves.get(
            spectrum_id
        )

        if curve is not None:

            curve.setVisible(visible)

        self.spectrum_manager.sync_spectrum(
            spectrum_id
        )

    # ======================================
    # Individual spectrum colour
    # ======================================

    def set_spectrum_color(
        self,
        spectrum_id,
        color
    ):

        changed = (
            self.spectrum_store.set_color(
                spectrum_id,
                color
            )
        )

        if not changed:
            return

        curve = self.spectrum_curves.get(
            spectrum_id
        )

        if curve is not None:

            curve.setPen(
                pg.mkPen(
                    color,
                    width=1
                )
            )

        self.spectrum_manager.sync_spectrum(
            spectrum_id
        )

    # ======================================
    # Normalise experimental spectra
    # ======================================

    def set_spectrum_normalisation(
        self,
        normalised
    ):

        self.spectrum_store.set_normalised(
            normalised
        )

        self.refresh_spectrum_curves()

        self.spectrum_manager.update_status()

        view_box = self.plot_widget.getViewBox()

        view_box.enableAutoRange(
            axis=1,
            enable=True
        )

    # ======================================
    # Zoom to individual experimental file
    # ======================================

    def zoom_to_spectrum(self, spectrum_id):

        record = self.spectrum_store.get_spectrum(
            spectrum_id
        )

        if record is None:
            return

        if not record.visible:

            self.set_spectrum_visibility(
                spectrum_id,
                True
            )

        minimum = float(record.edges[0])
        maximum = float(record.edges[-1])

        self.plot_widget.setXRange(
            minimum,
            maximum,
            padding=0.02
        )

        view_box = self.plot_widget.getViewBox()

        view_box.enableAutoRange(
            axis=1,
            enable=True
        )

    # ======================================
    # Remove individual comparison spectrum
    # ======================================

    def remove_comparison_spectrum(
        self,
        spectrum_id
    ):

        record = self.spectrum_store.get_spectrum(
            spectrum_id
        )

        if record is None:
            return

        if record.primary:
            return

        curve = self.spectrum_curves.pop(
            spectrum_id,
            None
        )

        if curve is not None:

            self.plot_widget.removeItem(
                curve
            )

        self.spectrum_store.remove_spectrum(
            spectrum_id
        )

        self.update_spectrum_manager_button()

        print(
            f"Comparison spectrum removed: "
            f"{record.filename}"
        )

    # ======================================
    # Clear comparison spectra
    # ======================================

    def clear_comparison_spectra(self):

        for spectrum_id in (
            self.spectrum_store.get_comparison_ids()
        ):

            self.remove_comparison_spectrum(
                spectrum_id
            )

        self.spectrum_manager.refresh()

        self.update_spectrum_manager_button()

    # ======================================
    # Update shared histogram bin width
    # ======================================

    def update_spectrum_bin_width(self):

        old_width = (
            self.spectrum_store.bin_width_ns
        )

        new_width = self.bin_width.value()

        try:

            self.spectrum_store.set_bin_width(
                new_width
            )

            self.refresh_spectrum_curves()

        except (ValueError, RuntimeError) as error:

            previous = self.bin_width.blockSignals(
                True
            )

            try:

                self.bin_width.setValue(
                    old_width
                )

            finally:

                self.bin_width.blockSignals(
                    previous
                )

            QMessageBox.warning(
                self,
                "Histogram error",
                str(error)
            )

    # ======================================
    # Restore controls after file loading
    # ======================================

    def restore_loading_controls(self):

        self.open_button.setEnabled(True)

        self.add_lst_button.setEnabled(
            self.spectrum_store.get_primary()
            is not None
        )

        self.manage_spectra_button.setEnabled(True)

        self.bin_width.setEnabled(True)

        self.log_checkbox.setEnabled(True)

        self.spectrum_manager_dialog.setEnabled(
            True
        )

        self.loading_progress.hide()

        self.loading_status.hide()

        self.spectrum_manager.refresh()

        self.update_spectrum_manager_button()

        self.update_overlay_search_availability()

    # ======================================
    # Select comparison experimental files
    # ======================================

    def add_comparison_files(self):

        if (
            self.load_worker is not None
            or self.loading_comparison
        ):

            return

        if self.spectrum_store.get_primary() is None:

            QMessageBox.information(
                self,
                "Add experimental spectra",
                "Load a primary LST file first."
            )

            return

        folder = Path(
            self.file_path
        ).parent

        filenames, _ = QFileDialog.getOpenFileNames(
            self,

            "Add comparison LST files",

            str(folder),

            "LST files (*.lst *.LST);;All files (*)"
        )

        if not filenames:
            return

        paths = []
        duplicates = []
        seen = set()

        for filename in filenames:

            path = Path(filename).resolve()

            if (
                path in seen
                or self.spectrum_store.find_file(path)
                is not None
            ):

                duplicates.append(path.name)

                continue

            seen.add(path)
            paths.append(path)

        if not paths:

            QMessageBox.information(
                self,
                "Add experimental spectra",
                "The selected files are already loaded."
            )

            return

        # The LST metadata does not reliably
        # establish the number of revolutions.

        answer = QMessageBox.question(
            self,

            "Confirm comparison spectra",

            f"Add {len(paths)} comparison spectrum(s)?\n\n"

            "These files should have been acquired "
            "at the same number of revolutions "
            "as the primary spectrum.\n\n"

            "Their original flight times will "
            "not be shifted or aligned.",

            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,

            QMessageBox.StandardButton.No
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        self.comparison_queue = paths

        self.comparison_errors = []

        self.comparison_loaded_count = 0

        self.loading_comparison = True

        if duplicates:

            print(
                "Already loaded files skipped: "
                + ", ".join(duplicates)
            )

        self.load_next_comparison()

    # ======================================
    # Sequential comparison loading
    # ======================================

    def load_next_comparison(self):

        if self.load_worker is not None:
            return

        while self.comparison_queue:

            path = self.comparison_queue.pop(0)

            try:

                self.start_background_loading(
                    path,
                    comparison=True
                )

                if self.load_worker is not None:

                    return

                raise RuntimeError(
                    "Background loader did not start."
                )

            except Exception as error:

                self.comparison_errors.append(
                    f"{path.name}: {error}"
                )

        self.finish_comparison_batch()

    # ======================================
    # Complete comparison loading batch
    # ======================================

    def finish_comparison_batch(self):

        self.loading_comparison = False

        self.restore_loading_controls()

        print("\nCOMPARISON LOADING COMPLETE")
        print("=" * 65)

        print(
            f"Comparison spectra added: "
            f"{self.comparison_loaded_count}"
        )

        print(
            f"Total spectra loaded: "
            f"{len(self.spectrum_store.records)}"
        )

        errors = self.comparison_errors.copy()

        self.comparison_queue.clear()
        self.comparison_errors.clear()

        if errors:

            QMessageBox.warning(
                self,

                "Comparison loading",

                f"{self.comparison_loaded_count} "
                "comparison spectra added.\n\n"

                "The following files could not "
                "be loaded:\n\n"

                + "\n".join(errors)
            )

    # ======================================
    # Select an unused spectrum colour
    # ======================================

    def get_comparison_color(self):

        colors = [
            "#60a5fa",
            "#f59e0b",
            "#4ade80",
            "#f472b6",
            "#c084fc",
            "#22d3ee",
            "#facc15",
            "#ef4444"
        ]

        used_colors = {
            record.color.lower()

            for record in
            self.spectrum_store.records.values()
        }

        for color in colors:

            if color not in used_colors:

                return color

        index = (
            len(self.spectrum_store.records) - 1
        ) % len(colors)

        return colors[index]

    # ======================================
    # Receive comparison experimental data
    # ======================================

    def on_comparison_result(self, result):

        record = None
        curve = None

        try:

            path = Path(
                result["file_path"]
            ).resolve()

            df = result["dataframe"]
            tof = result["tof"]

            if df.empty or len(tof) == 0:

                raise ValueError(
                    "No valid detector events found."
                )

            if len(df) != len(tof):

                raise ValueError(
                    "Experimental DataFrame and ToF "
                    "array have different lengths."
                )

            if self.spectrum_store.get_primary() is None:

                raise RuntimeError(
                    "Primary spectrum is missing."
                )

            # Preserve the current plot position.

            view_box = (
                self.plot_widget.getViewBox()
            )

            previous_range = view_box.viewRange()

            plot_start = time.perf_counter()

            # Register comparison spectrum.
            # The primary spectrum is unchanged.

            record = self.spectrum_store.add_spectrum(
                file_path=path,
                tof=tof,
                primary=False,
                color=self.get_comparison_color()
            )

            edges, counts = (
                self.spectrum_store.get_plot_data(
                    record.spectrum_id
                )
            )

            # Create independent plot curve.

            curve = pg.PlotDataItem(
                edges,
                counts,

                pen=pg.mkPen(
                    record.color,
                    width=1
                ),

                stepMode="center"
            )

            curve.setZValue(0)

            self.plot_widget.addItem(curve)

            curve.setLogMode(
                False,
                self.log_checkbox.isChecked()
            )

            self.spectrum_curves[
                record.spectrum_id
            ] = curve

            curve.setVisible(
                record.visible
            )

            # Update experimental manager.

            self.spectrum_manager.refresh()

            self.update_spectrum_manager_button()

            # Preserve the current zoom.

            view_box.setRange(
                xRange=previous_range[0],
                yRange=previous_range[1],
                padding=0
            )

            plot_seconds = (
                time.perf_counter()
                - plot_start
            )

            total_seconds = (
                time.perf_counter()
                - self.loading_start
            )

            self.performance_label.setText(
                f"Comparison loaded: {path.name} | "

                f"Background loading: "
                f"{result['total_seconds']:.3f} s | "

                f"Plot preparation: "
                f"{plot_seconds:.3f} s | "

                f"Total: {total_seconds:.3f} s"
            )

            print(
                f"\nCOMPARISON LST LOADED: "
                f"{path.name}"
            )

            print("=" * 65)

            print(
                f"Detector events: "
                f"{record.event_count:,}"
            )

            print(
                f"Colour: {record.color}"
            )

            print(
                f"Total loading: "
                f"{total_seconds:.4f} s"
            )

            print(
                "Primary spectrum preserved."
            )

            print(
                "Species overlays preserved."
            )

            self.comparison_loaded_count += 1

            self.loading_result_received = True

        except Exception as error:

            # Roll back partially added spectrum.

            if curve is not None:

                self.plot_widget.removeItem(
                    curve
                )

            if record is not None:

                self.spectrum_curves.pop(
                    record.spectrum_id,
                    None
                )

                self.spectrum_store.remove_spectrum(
                    record.spectrum_id
                )

            self.spectrum_manager.refresh()

            self.update_spectrum_manager_button()

            self.loading_error = (
                f"{type(error).__name__}: {error}"
            )

    # ======================================
    # Select primary experimental file
    # ======================================

    def open_file(self):

        if (
            self.load_worker is not None
            or self.loading_comparison
        ):

            return

        project_dir = (
            Path(__file__).resolve().parents[1]
        )

        data_dir = project_dir / "data"

        filename, _ = QFileDialog.getOpenFileName(
            self,

            "Open experimental LST file",

            str(data_dir),

            "LST files (*.lst *.LST);;All files (*)"
        )

        if not filename:
            return

        if self.spectrum_store.get_comparison_ids():

            answer = QMessageBox.question(
                self,

                "Replace experimental spectra",

                "Opening a new primary LST file "
                "will remove the existing experimental "
                "spectra and species overlays.\n\n"

                "Continue?",

                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,

                QMessageBox.StandardButton.No
            )

            if answer != QMessageBox.StandardButton.Yes:

                return

        try:

            self.start_background_loading(
                Path(filename)
            )

        except Exception as error:

            QMessageBox.critical(
                self,
                "LST loading error",
                str(error)
            )

    # ======================================
    # Start background loading
    # ======================================

    def start_background_loading(
        self,
        path,
        comparison=False
    ):

        if self.load_worker is not None:

            raise RuntimeError(
                "An experimental file is already loading."
            )

        if self.loading_comparison and not comparison:

            raise RuntimeError(
                "Comparison loading is in progress."
            )

        path = Path(path).resolve()

        if not path.is_file():

            raise FileNotFoundError(
                f"Experimental file not found: {path}"
            )

        self.install_close_guard()

        self.loading_comparison = bool(comparison)

        self.loading_path = path

        self.loading_start = (
            time.perf_counter()
        )

        self.loading_error = None

        self.loading_result_received = False

        self.open_button.setEnabled(False)

        self.add_lst_button.setEnabled(False)

        self.manage_spectra_button.setEnabled(False)

        self.bin_width.setEnabled(False)

        self.log_checkbox.setEnabled(False)

        self.spectrum_manager_dialog.setEnabled(
            False
        )

        self.overlay_search_button.setEnabled(
            False
        )

        if self.overlay_search_dialog is not None:

            self.overlay_search_dialog.setEnabled(
                False
            )

        mode = (
            "comparison"
            if comparison
            else "primary"
        )

        self.loading_status.setText(
            f"Loading {mode} spectrum: "
            f"{self.loading_path.name}..."
        )

        self.loading_status.show()
        self.loading_progress.show()

        try:

            self.load_worker = LSTLoadWorker(
                self.loading_path,
                parent=self
            )

            self.load_worker.status_changed.connect(
                self.on_loading_status
            )

            self.load_worker.result_ready.connect(
                self.on_loading_result
            )

            self.load_worker.error_occurred.connect(
                self.on_loading_error
            )

            self.load_worker.finished.connect(
                self.on_loading_finished
            )

            self.load_worker.start()

        except Exception:

            worker = self.load_worker

            self.load_worker = None

            if worker is not None:

                if worker.isRunning():

                    worker.wait()

                worker.deleteLater()

            self.loading_path = None
            self.loading_start = None
            self.loading_error = None

            if not comparison:

                self.loading_comparison = False

                self.restore_loading_controls()

            raise

    # ======================================
    # Receive background status
    # ======================================

    @Slot(str)
    def on_loading_status(self, message):

        self.loading_status.setText(
            message
        )

    # ======================================
    # Receive experimental data
    # ======================================

    @Slot(object)
    def on_loading_result(self, result):

        # Route comparison files separately.

        if self.loading_comparison:

            self.on_comparison_result(
                result
            )

            return

        # ==================================
        # Primary experimental spectrum
        # ==================================

        try:

            path = Path(
                result["file_path"]
            ).resolve()

            df = result["dataframe"]
            tof = result["tof"]

            if df.empty or len(tof) == 0:

                raise ValueError(
                    "No valid detector events found."
                )

            if len(df) != len(tof):

                raise ValueError(
                    "Experimental DataFrame and ToF "
                    "array have different lengths."
                )

            # ------------------------------
            # Prepare new histogram
            # ------------------------------

            plot_start = time.perf_counter()

            new_store = MultiSpectrumStore(
                bin_width_ns=self.bin_width.value()
            )

            new_store.add_spectrum(
                file_path=path,
                tof=tof,
                primary=True,
                color="#dce5ef"
            )

            # ------------------------------
            # Install new experimental data
            # ------------------------------

            self.search_timer.stop()

            self.clear_overlays(
                refresh=False
            )

            self.file_path = path
            self.df = df

            self.tof = (
                new_store.get_primary().tof
            )

            self.register_primary_spectrum(
                new_store
            )

            self.file_label.setText(
                f"{path.name} | "
                f"{result['event_count']:,} detector events | "
                f"{result['sweep_count']:,} sweeps with detections | "
                f"Time patch: {result['time_patch']}"
            )

            # ------------------------------
            # Initialise Check ToF
            # ------------------------------

            self.check_tof.setEnabled(True)

            self.set_check_position(
                result["median_tof"],
                schedule=False
            )

            self.tof_cursor.show()

            self.reset_zoom()

            plot_seconds = (
                time.perf_counter()
                - plot_start
            )

            # ------------------------------
            # Update species candidates
            # ------------------------------

            search_start = time.perf_counter()

            self.update_candidates()

            self.sync_overlay_search()

            search_seconds = (
                time.perf_counter()
                - search_start
            )

            # ------------------------------
            # Performance reporting
            # ------------------------------

            total_seconds = (
                time.perf_counter()
                - self.loading_start
            )

            worker_seconds = (
                result["total_seconds"]
            )

            decode_seconds = (
                result["decode_seconds"]
            )

            validation_seconds = (
                result["validation_seconds"]
            )

            self.performance_label.setText(
                f"Background loading: "
                f"{worker_seconds:.3f} s | "
                f"Plot preparation: "
                f"{plot_seconds:.3f} s | "
                f"Species search: "
                f"{search_seconds:.3f} s | "
                f"Total: {total_seconds:.3f} s"
            )

            print(
                f"\nLST FILE LOADED: {path.name}"
            )

            print("=" * 65)

            print(
                "Decoder: Vectorised NumPy"
            )

            print(
                "Execution: Background QThread"
            )

            print(
                "Time patch:",
                result["time_patch"]
            )

            print(
                "Binary records:",
                f"{result['record_count']:,}"
            )

            print(
                "Detector events:",
                f"{result['event_count']:,}"
            )

            print(
                "Sweeps with detections:",
                f"{result['sweep_count']:,}"
            )

            print(
                "Decoding:",
                f"{decode_seconds:.4f} s"
            )

            print(
                "Data validation:",
                f"{validation_seconds:.4f} s"
            )

            print(
                "Background worker:",
                f"{worker_seconds:.4f} s"
            )

            print(
                "Plot preparation:",
                f"{plot_seconds:.4f} s"
            )

            print(
                "Species search:",
                f"{search_seconds:.4f} s"
            )

            print(
                "Total loading:",
                f"{total_seconds:.4f} s"
            )

            print(
                "Automatic CSV export: Disabled"
            )

            self.loading_result_received = True

        except Exception as error:

            self.loading_error = (
                "Unable to display the loaded data.\n\n"
                f"{type(error).__name__}: {error}"
            )

    # ======================================
    # Background loading error
    # ======================================

    @Slot(str)
    def on_loading_error(self, message):

        self.loading_error = message

    # ======================================
    # Worker completion and cleanup
    # ======================================

    @Slot()
    def on_loading_finished(self):

        worker = self.load_worker

        if worker is not None:

            worker.wait()

            self.load_worker = None

            worker.deleteLater()

        error = self.loading_error

        comparison = self.loading_comparison

        completed_path = self.loading_path

        if (
            error is None
            and not self.loading_result_received
        ):

            error = (
                "The background worker finished "
                "without returning valid data."
            )

        success = error is None

        self.loading_path = None
        self.loading_start = None
        self.loading_error = None
        self.loading_result_received = False

        # ==================================
        # Comparison file completion
        # ==================================

        if comparison:

            if not success:

                name = (
                    completed_path.name
                    if completed_path is not None
                    else "Unknown file"
                )

                self.comparison_errors.append(
                    f"{name}: {error}"
                )

            # Continue sequentially without
            # emitting the primary session signal.

            self.load_next_comparison()

            return

        # ==================================
        # Primary file completion
        # ==================================

        self.loading_comparison = False

        self.restore_loading_controls()

        if error is not None:

            QMessageBox.critical(
                self,
                "LST loading error",
                error
            )

        self.session_file_loaded.emit(
            success
        )

    # ======================================
    # Calculate aligned spectrum histogram
    # ======================================

    @staticmethod
    def calculate_histogram(tof, width):

        return calculate_aligned_histogram(
            tof,
            width
        )

    # ======================================
    # Plot experimental spectra
    # ======================================

    def plot_spectrum(self, *args):

        if self.tof is None:
            return

        if self.spectrum_store.get_primary() is None:
            return

        self.update_spectrum_bin_width()

    # ======================================
    # Change logarithmic scale
    # ======================================

    def change_scale(self, checked):

        self.plot_widget.setLogMode(
            x=False,
            y=checked
        )

        self.reset_zoom()

    # ======================================
    # Reset plot zoom
    # ======================================

    def reset_zoom(self):

        if self.tof is None:
            return

        self.plot_widget.enableAutoRange()

        self.plot_widget.autoRange()

    # ======================================
    # Zoom around specified ToF
    # ======================================

    def zoom_to_tof(
        self,
        center,
        half_width=None
    ):

        if self.tof is None:
            return

        center = float(center)

        if half_width is None:

            half_width = max(
                self.tolerance.value() * 1.5,
                100.0
            )

        half_width = float(half_width)

        self.plot_widget.setXRange(
            center - half_width,
            center + half_width,
            padding=0
        )

    def zoom_to_check_tof(self):

        self.zoom_to_tof(
            self.check_tof.value()
        )

    # ======================================
    # Synchronise cursor and Check ToF
    # ======================================

    def set_check_position(
        self,
        value,
        schedule=True
    ):

        value = float(value)

        if not np.isfinite(value):
            return

        value = max(
            self.check_tof.minimum(),
            min(
                value,
                self.check_tof.maximum()
            )
        )

        previous_check_state = (
            self.check_tof.blockSignals(True)
        )

        previous_cursor_state = (
            self.tof_cursor.blockSignals(True)
        )

        try:

            self.check_tof.setValue(
                round(value, 1)
            )

            self.selected_tof = float(
                self.check_tof.value()
            )

            self.tof_cursor.setValue(
                self.selected_tof
            )

        finally:

            self.check_tof.blockSignals(
                previous_check_state
            )

            self.tof_cursor.blockSignals(
                previous_cursor_state
            )

        if schedule:

            self.schedule_search()

    # ======================================
    # Cursor movement
    # ======================================

    def on_cursor_moved(self, *args):

        if self.tof is None:
            return

        self.set_check_position(
            self.tof_cursor.value()
        )

    def on_check_tof_changed(self, value):

        if self.tof is None:
            return

        self.set_check_position(value)

    def on_spectrum_clicked(self, event):

        if self.tof is None:
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        if event.isAccepted():
            return

        view_box = self.plot_widget.getViewBox()

        if not view_box.sceneBoundingRect().contains(
            event.scenePos()
        ):

            return

        point = view_box.mapSceneToView(
            event.scenePos()
        )

        self.set_check_position(
            point.x()
        )

    # ======================================
    # Receive calibration predictions
    # ======================================

    def set_predictions(
        self,
        predictions,
        ioi_mass_number=None
    ):

        self.search_timer.stop()

        # Existing overlays belong to the
        # previous calibration.

        self.clear_overlays(
            refresh=False
        )

        self.predictions = None
        self.prediction_lookup = {}
        self.ioi_mass_number = None

        if predictions is not None:

            required_columns = {
                "excel_row",
                "species",
                "charge",
                "mass_number",
                "total_tof_ns",
                "acq_delay_ns"
            }

            missing = (
                required_columns
                - set(predictions.columns)
            )

            if missing:

                self.update_candidates()

                self.refresh_overlay_search(
                    force=True
                )

                self.update_overlay_search_availability()

                QMessageBox.critical(
                    self,
                    "Prediction error",
                    "Missing prediction columns: "
                    + ", ".join(sorted(missing))
                )

                return

            if predictions["excel_row"].duplicated().any():

                self.update_candidates()

                self.refresh_overlay_search(
                    force=True
                )

                self.update_overlay_search_availability()

                QMessageBox.critical(
                    self,
                    "Prediction error",
                    "Duplicate catalogue identifiers."
                )

                return

            self.predictions = predictions

            self.ioi_mass_number = (
                ioi_mass_number
            )

            lookup_columns = [
                "excel_row",
                "species",
                "charge",
                "total_tof_ns"
            ]

            self.prediction_lookup = {
                int(row.excel_row): (
                    str(row.species),
                    int(row.charge),
                    float(row.total_tof_ns)
                )
                for row in predictions[
                    lookup_columns
                ].itertuples(index=False)
            }

        self.update_candidates()

        self.refresh_overlay_search(
            force=True
        )

        self.update_overlay_search_availability()

    # ======================================
    # Schedule candidate search
    # ======================================

    def schedule_search(self, *args):

        self.search_timer.start()

    # ======================================
    # Update candidate species table
    # ======================================

    def update_candidates(self):

        previous_state = (
            self.candidate_table.blockSignals(True)
        )

        try:

            self.candidate_table.setRowCount(0)

            self.matches = None

            if self.predictions is None:

                self.search_status.setText(
                    "Apply a calibration to enable "
                    "species search."
                )

                return

            if self.tof is None:

                self.search_status.setText(
                    "Calibration available. "
                    "Load an LST file."
                )

                return

            mass_filter = (
                self.ioi_mass_number
                if self.isobars_only.isChecked()
                else None
            )

            self.matches = search_species(
                predictions=self.predictions,
                check_tof_ns=self.selected_tof,
                tolerance_ns=self.tolerance.value(),
                mass_number=mass_filter
            )

            display_matches = (
                self.matches.head(500)
            )

            self.candidate_table.setRowCount(
                len(display_matches)
            )

            for row_index, (_, species) in enumerate(
                display_matches.iterrows()
            ):

                species_id = int(
                    species["excel_row"]
                )

                checkbox_item = QTableWidgetItem()

                checkbox_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsUserCheckable
                )

                checkbox_item.setData(
                    Qt.ItemDataRole.UserRole,
                    species_id
                )

                checkbox_item.setToolTip(
                    "Add or remove this species "
                    "from the overlay manager."
                )

                if species_id in self.species_overlays:

                    checkbox_item.setCheckState(
                        Qt.CheckState.Checked
                    )

                else:

                    checkbox_item.setCheckState(
                        Qt.CheckState.Unchecked
                    )

                self.candidate_table.setItem(
                    row_index,
                    0,
                    checkbox_item
                )

                values = [
                    str(species["species"]),
                    str(int(species["mass_number"])),
                    str(int(species["charge"])),
                    f"{species['total_tof_ns']:.3f}",
                    f"{species['acq_delay_ns']:.0f}",
                    f"{species['delta_check_ns']:+.3f}"
                ]

                for column, value in enumerate(
                    values,
                    start=1
                ):

                    item = QTableWidgetItem(
                        value
                    )

                    if column > 1:

                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignRight
                            | Qt.AlignmentFlag.AlignVCenter
                        )

                    self.candidate_table.setItem(
                        row_index,
                        column,
                        item
                    )

            self.update_search_status()

        finally:

            self.candidate_table.blockSignals(
                previous_state
            )

    # ======================================
    # Update candidate search status
    # ======================================

    def update_search_status(self):

        if self.matches is None:
            return

        total = len(self.matches)

        displayed = (
            self.candidate_table.rowCount()
        )

        active = len(
            self.species_overlays
        )

        visible = len(
            self.overlay_panel.get_visible_ids()
        )

        self.search_status.setText(
            f"{total:,} matching species | "
            f"Showing {displayed:,} | "
            f"{active} overlays "
            f"({visible} visible).\n"
            "Verify calibration for this experimental run."
        )

    # ======================================
    # Synchronise candidate checkboxes
    # ======================================

    def sync_candidate_checkboxes(self):

        previous_state = (
            self.candidate_table.blockSignals(True)
        )

        try:

            for row in range(
                self.candidate_table.rowCount()
            ):

                item = self.candidate_table.item(
                    row,
                    0
                )

                if item is None:
                    continue

                species_id = item.data(
                    Qt.ItemDataRole.UserRole
                )

                if species_id in self.species_overlays:

                    state = (
                        Qt.CheckState.Checked
                    )

                else:

                    state = (
                        Qt.CheckState.Unchecked
                    )

                if item.checkState() != state:

                    item.setCheckState(state)

        finally:

            self.candidate_table.blockSignals(
                previous_state
            )

        self.update_search_status()

    # ======================================
    # Candidate checkbox changed
    # ======================================

    def on_candidate_changed(self, item):

        if item.column() != 0:
            return

        species_id = item.data(
            Qt.ItemDataRole.UserRole
        )

        if species_id is None:
            return

        species_id = int(species_id)

        try:

            if item.checkState() == Qt.CheckState.Checked:

                self.add_species_overlay(
                    species_id,
                    refresh=False
                )

            else:

                self.remove_species_overlay(
                    species_id
                )

        except Exception as error:

            QMessageBox.critical(
                self,
                "Overlay error",
                str(error)
            )

        finally:

            self.sync_overlay_interfaces()

    # ======================================
    # Synchronise overlay interfaces
    # ======================================

    def sync_overlay_interfaces(self):

        self.sync_candidate_checkboxes()

        self.sync_overlay_search()

    # ======================================
    # Add species overlay
    # ======================================

    def add_species_overlay(
        self,
        species_id,
        refresh=True
    ):

        species_id = int(species_id)

        if self.predictions is None:
            return False

        if self.tof is None:
            return False

        if self.load_worker is not None:
            return False

        if species_id in self.species_overlays:
            return False

        prediction = self.prediction_lookup.get(
            species_id
        )

        if prediction is None:
            return False

        name, charge, tof_ns = prediction

        if not np.isfinite(tof_ns):

            raise ValueError(
                "Invalid predicted ToF."
            )

        added = self.overlay_panel.add_overlay(
            species_id=species_id,
            species=name,
            charge=charge,
            tof_ns=tof_ns
        )

        if not added:
            return False

        record = self.overlay_panel.get_overlay(
            species_id
        )

        color = record.color

        line = None

        try:

            line = pg.InfiniteLine(
                pos=tof_ns,
                angle=90,
                movable=False,

                pen=pg.mkPen(
                    color,
                    width=2
                ),

                label=f"{name} ({charge}+)",

                labelOpts={
                    "position": 0.90,
                    "color": color
                }
            )

            line.setZValue(10)

            self.plot_widget.addItem(
                line,
                ignoreBounds=True
            )

            line.setVisible(
                record.visible
            )

            self.species_overlays[
                species_id
            ] = line

        except Exception:

            if line is not None:

                self.plot_widget.removeItem(
                    line
                )

            self.overlay_panel.remove_overlay(
                species_id
            )

            raise

        print(
            f"Overlay added: "
            f"{name} ({charge}+) | "
            f"{tof_ns:.3f} ns | "
            f"{color}"
        )

        if refresh:

            self.sync_overlay_interfaces()

        return True

    # ======================================
    # Add multiple species overlays
    # ======================================

    @Slot(object)
    def add_multiple_overlays(
        self,
        species_ids
    ):

        if (
            self.predictions is None
            or self.tof is None
            or self.load_worker is not None
        ):

            return

        unique_ids = list(
            dict.fromkeys(
                int(sid)
                for sid in species_ids
            )
        )

        eligible_ids = [
            sid
            for sid in unique_ids
            if sid not in self.species_overlays
            and sid in self.prediction_lookup
        ]

        if not eligible_ids:

            self.sync_overlay_interfaces()

            return

        original_predictions = self.predictions

        if len(eligible_ids) > 50:

            answer = QMessageBox.question(
                self,

                "Add many overlays",

                f"You selected "
                f"{len(eligible_ids):,} species.\n\n"

                "A large number of overlay lines "
                "may make the spectrum difficult "
                "to read and slow down rendering.\n\n"

                "Continue adding these overlays?",

                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,

                QMessageBox.StandardButton.No
            )

            if answer != QMessageBox.StandardButton.Yes:
                return

        start = time.perf_counter()

        added_count = 0
        errors = []

        for species_id in eligible_ids:

            if self.predictions is not original_predictions:
                break

            try:

                added = self.add_species_overlay(
                    species_id,
                    refresh=False
                )

                if added:

                    added_count += 1

            except Exception as error:

                errors.append(
                    f"ID {species_id}: {error}"
                )

        self.sync_overlay_interfaces()

        elapsed = (
            time.perf_counter() - start
        )

        print(
            f"Batch overlay addition: "
            f"{added_count} added | "
            f"{elapsed:.4f} s"
        )

        if errors:

            QMessageBox.warning(
                self,

                "Overlay addition",

                f"{added_count} overlays added.\n\n"

                f"{len(errors)} additions failed:\n"

                + "\n".join(errors[:10])
            )

    # ======================================
    # Show or hide species overlay
    # ======================================

    @Slot(int, bool)
    def set_overlay_visibility(
        self,
        species_id,
        visible
    ):

        species_id = int(species_id)

        line = self.species_overlays.get(
            species_id
        )

        if line is None:
            return

        line.setVisible(bool(visible))

        self.overlay_panel.set_visibility(
            species_id,
            visible,
            emit_signal=False
        )

        self.update_search_status()

    # ======================================
    # Change species overlay colour
    # ======================================

    @Slot(int, str)
    def set_overlay_color(
        self,
        species_id,
        color
    ):

        species_id = int(species_id)

        line = self.species_overlays.get(
            species_id
        )

        if line is None:
            return

        color = self.overlay_panel.validate_color(
            color
        )

        line.setPen(
            pg.mkPen(
                color,
                width=2
            )
        )

        if line.label is not None:

            line.label.setColor(color)

        self.overlay_panel.set_color(
            species_id,
            color,
            emit_signal=False
        )

        record = self.overlay_panel.get_overlay(
            species_id
        )

        if record is not None:

            print(
                f"Overlay color: "
                f"{record.species} | {color}"
            )

    # ======================================
    # Zoom to predicted species overlay
    # ======================================

    @Slot(int)
    def zoom_to_overlay(self, species_id):

        record = self.overlay_panel.get_overlay(
            species_id
        )

        if record is None:
            return

        if self.tof is None:
            return

        tof_ns = float(record.tof_ns)

        self.set_check_position(
            tof_ns
        )

        self.zoom_to_tof(
            tof_ns
        )

        print(
            f"Zoom to overlay: "
            f"{record.species} | "
            f"{tof_ns:.3f} ns"
        )

    # ======================================
    # Remove individual species overlay
    # ======================================

    @Slot(int)
    def remove_species_overlay(
        self,
        species_id
    ):

        species_id = int(species_id)

        record = self.overlay_panel.get_overlay(
            species_id
        )

        line = self.species_overlays.pop(
            species_id,
            None
        )

        if line is not None:

            self.plot_widget.removeItem(
                line
            )

        self.overlay_panel.remove_overlay(
            species_id
        )

        self.sync_overlay_interfaces()

        if record is not None:

            print(
                f"Overlay removed: "
                f"{record.species}"
            )

    # ======================================
    # Clear all species overlays
    # ======================================

    def clear_overlays(self, refresh=True):

        count = len(
            self.species_overlays
        )

        for line in list(
            self.species_overlays.values()
        ):

            self.plot_widget.removeItem(
                line
            )

        self.species_overlays.clear()

        self.overlay_panel.clear_overlays()

        if refresh:

            self.sync_overlay_interfaces()

        if count:

            print(
                f"Cleared {count} species overlays."
            )

    # ======================================
    # Independent overlay search availability
    # ======================================

    def can_add_independent_overlays(self):

        return (
            self.predictions is not None
            and not self.predictions.empty
            and self.tof is not None
            and self.load_worker is None
            and not self.loading_comparison
        )

    def update_overlay_search_availability(self):

        ready = (
            self.can_add_independent_overlays()
        )

        self.overlay_search_button.setEnabled(
            ready
        )

        if self.overlay_search_dialog is not None:

            self.overlay_search_dialog.setEnabled(
                self.load_worker is None
                and not self.loading_comparison
            )

            self.overlay_search_dialog.update_selection()

    # ======================================
    # Construct calibration description
    # ======================================

    def get_search_calibration_text(self):

        if self.predictions is None:

            return "No active calibration."

        parts = [
            "Active calibration"
        ]

        if "ame_version" in self.predictions.columns:

            versions = self.predictions[
                "ame_version"
            ].dropna().unique()

            if len(versions) == 1:

                parts.append(
                    f"AME{int(versions[0])}"
                )

        if self.ioi_mass_number is not None:

            parts.append(
                f"IOI A={self.ioi_mass_number}"
            )

        parts.append(
            f"{len(self.predictions):,} "
            "predicted species"
        )

        if self.file_path is not None:

            parts.append(
                self.file_path.name
            )

        if len(self.spectrum_store.records) > 1:

            parts.append(
                f"{len(self.spectrum_store.records)} "
                "experimental spectra"
            )

        return " | ".join(parts)

    # ======================================
    # Open independent species search
    # ======================================

    def open_overlay_search(self):

        if not self.can_add_independent_overlays():

            QMessageBox.information(
                self,
                "Overlay search",
                "Load an experimental LST file "
                "and apply a valid calibration first."
            )

            return

        if self.overlay_search_dialog is None:

            self.overlay_search_dialog = (
                OverlaySearchDialog(
                    parent=self.window()
                )
            )

            self.overlay_search_dialog.setAttribute(
                Qt.WidgetAttribute.WA_DeleteOnClose,
                False
            )

            self.overlay_search_dialog.add_requested.connect(
                self.add_multiple_overlays
            )

            self.search_dialog_predictions = None

        success = self.refresh_overlay_search()

        if not success:
            return

        self.overlay_search_dialog.setEnabled(True)

        self.overlay_search_dialog.show()

        self.overlay_search_dialog.raise_()

        self.overlay_search_dialog.activateWindow()

        self.overlay_search_dialog.search_input.setFocus()

    # ======================================
    # Refresh independent species search
    # ======================================

    def refresh_overlay_search(self, force=False):

        dialog = self.overlay_search_dialog

        if dialog is None:
            return True

        needs_rebuild = (
            force
            or self.search_dialog_predictions
            is not self.predictions
        )

        try:

            if needs_rebuild:

                start = time.perf_counter()

                predictions = (
                    self.predictions
                    if self.tof is not None
                    else None
                )

                dialog.set_predictions(
                    predictions,

                    added_ids=(
                        self.species_overlays.keys()
                    ),

                    calibration_text=(
                        self.get_search_calibration_text()
                    )
                )

                self.search_dialog_predictions = (
                    predictions
                )

                elapsed = (
                    time.perf_counter() - start
                )

                print(
                    "Independent overlay search "
                    f"refreshed in {elapsed:.4f} s"
                )

            else:

                self.sync_overlay_search()

            return True

        except Exception as error:

            self.search_dialog_predictions = None

            dialog.set_predictions(None)

            QMessageBox.critical(
                self,
                "Overlay search error",
                str(error)
            )

            return False

    # ======================================
    # Synchronise independent species search
    # ======================================

    def sync_overlay_search(self):

        dialog = self.overlay_search_dialog

        if dialog is None:
            return

        if (
            self.search_dialog_predictions
            is not self.predictions
        ):

            return

        dialog.set_added_ids(
            self.species_overlays.keys()
        )

        if self.predictions is not None:

            dialog.calibration_info.setText(
                self.get_search_calibration_text()
            )