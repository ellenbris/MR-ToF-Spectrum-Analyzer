from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

from PySide6.QtCore import (
    Qt,
    Signal,
    QAbstractTableModel,
    QModelIndex,
    QTimer
)

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QCheckBox,
    QPushButton,
    QTableView,
    QHeaderView,
    QAbstractItemView,
    QMessageBox
)

from core.persistent_species import (
    PersistentSpeciesDatabase
)

from core.calibration import ToFCalibration
from core.species_predictor import predict_species


# ==========================================
# High-performance prediction table
# ==========================================

class OverlaySearchModel(QAbstractTableModel):

    COLUMNS = [
        ("added", "Added"),
        ("species", "Species"),
        ("composition", "Composition"),
        ("kind", "Type"),
        ("mass_number", "A"),
        ("charge", "Charge"),
        ("mq", "m/q (u/e)"),
        ("total_tof_ns", "Predicted ToF (ns)"),
        ("acq_delay_ns", "Acq. Delay FAST (ns)"),
        ("uncertainty_keV", "Uncertainty (keV)"),
        ("mass_estimated", "Estimated"),
        ("excel_row", "Catalogue ID")
    ]

    NUMERIC_COLUMNS = {
        "mass_number",
        "charge",
        "mq",
        "total_tof_ns",
        "uncertainty_keV",
        "excel_row",
        "acq_delay_ns"
    }

    INTEGER_COLUMNS = {
        "mass_number",
        "charge",
        "excel_row",
        "acq_delay_ns"
    }

    def __init__(self, parent=None):

        super().__init__(parent)

        self.df = pd.DataFrame()

        self.display_arrays = []
        self.sort_arrays = {}
        self.search_arrays = {}

        self.species_ids = np.empty(
            0,
            dtype=np.int64
        )

        self.added_ids = set()

        self.added_mask = np.empty(
            0,
            dtype=bool
        )

        self.estimated_codes = np.empty(
            0,
            dtype=np.int8
        )

        self.visible_rows = np.empty(
            0,
            dtype=np.int64
        )

        self.filter_mask = np.empty(
            0,
            dtype=bool
        )

        # Default sorting: species name.

        self.sort_column = 1

        self.sort_order = (
            Qt.SortOrder.AscendingOrder
        )

        self.search_text = ""
        self.search_field = "all"
        self.kind_filter = "all"
        self.charge_filter = "all"
        self.estimated_filter = "all"

        self.hide_added = False

        self.last_prepare_seconds = 0.0
        self.last_filter_seconds = 0.0
        self.last_sort_seconds = 0.0

    # ======================================
    # Format individual values
    # ======================================

    @classmethod
    def format_value(cls, key, value):

        if pd.isna(value):

            if key == "mass_estimated":

                return "Unknown"

            return ""

        if key == "mass_estimated":

            return (
                "Yes" if bool(value) else "No"
            )

        if key in cls.INTEGER_COLUMNS:

            return str(int(value))

        if key == "mq":

            return f"{float(value):.12f}"

        if key == "total_tof_ns":

            return f"{float(value):.3f}"

        if key == "uncertainty_keV":

            return f"{float(value):.8g}"

        return str(value)

    # ======================================
    # Install active calibration predictions
    # ======================================

    def set_predictions(
        self,
        predictions,
        added_ids=None
    ):

        start = time.perf_counter()

        required = {
            key

            for key, _ in self.COLUMNS

            if key != "added"
        }

        if predictions is None:

            df = pd.DataFrame(
                columns=sorted(required)
            )

        else:

            missing = (
                required
                - set(predictions.columns)
            )

            if missing:

                raise ValueError(
                    "Missing prediction columns: "
                    + ", ".join(sorted(missing))
                )

            df = predictions.reset_index(
                drop=True
            ).copy()

        if df["excel_row"].duplicated().any():

            raise ValueError(
                "Duplicate species identifiers "
                "in calibration predictions."
            )

        # ----------------------------------
        # Verify predicted flight times
        # ----------------------------------

        tof_values = pd.to_numeric(
            df["total_tof_ns"],
            errors="coerce"
        ).to_numpy(
            dtype=np.float64,
            na_value=np.nan
        )

        if not np.isfinite(tof_values).all():

            raise ValueError(
                "Invalid predicted ToF values."
            )

        species_ids = df[
            "excel_row"
        ].to_numpy(
            dtype=np.int64
        )

        # ----------------------------------
        # Precompute table arrays
        # ----------------------------------

        display_arrays = []
        sort_arrays = {}
        search_arrays = {}

        for key, _ in self.COLUMNS:

            if key == "added":

                display_arrays.append(None)

                continue

            values = df[key].to_numpy()

            display_arrays.append(
                np.asarray(
                    [
                        self.format_value(
                            key,
                            value
                        )

                        for value in values
                    ],
                    dtype=object
                )
            )

            if key in self.NUMERIC_COLUMNS:

                numeric = pd.to_numeric(
                    df[key],
                    errors="coerce"
                )

                sort_arrays[key] = (
                    numeric.to_numpy(
                        dtype=np.float64,
                        na_value=np.nan
                    )
                )

            elif key == "mass_estimated":

                sort_arrays[key] = np.asarray(
                    [
                        2 if pd.isna(value)
                        else int(bool(value))

                        for value in values
                    ],
                    dtype=np.int8
                )

            else:

                sort_arrays[key] = np.asarray(
                    [
                        ""
                        if pd.isna(value)
                        else str(value).casefold()

                        for value in values
                    ],
                    dtype=str
                )

        for key in (
            "species",
            "composition",
            "kind"
        ):

            search_arrays[key] = (
                sort_arrays[key]
            )

        new_added_ids = (
            set()

            if added_ids is None

            else {
                int(sid)
                for sid in added_ids
            }
        )

        added_mask = np.isin(
            species_ids,
            list(new_added_ids)
        )

        sort_arrays["added"] = (
            added_mask.astype(np.int8)
        )

        # ----------------------------------
        # Install prepared arrays
        # ----------------------------------

        self.beginResetModel()

        self.df = df

        self.species_ids = species_ids

        self.display_arrays = display_arrays
        self.sort_arrays = sort_arrays
        self.search_arrays = search_arrays

        self.added_ids = new_added_ids
        self.added_mask = added_mask

        self.estimated_codes = (
            sort_arrays["mass_estimated"]
        )

        self.filter_mask = (
            self.calculate_filter()
        )

        self.visible_rows = (
            self.calculate_visible_rows()
        )

        self.endResetModel()

        self.last_prepare_seconds = (
            time.perf_counter() - start
        )

    # ======================================
    # Synchronise existing overlays
    # ======================================

    def set_added_ids(self, species_ids):

        new_ids = {
            int(sid)
            for sid in species_ids
        }

        if new_ids == self.added_ids:

            return

        self.added_ids = new_ids

        self.added_mask = np.isin(
            self.species_ids,
            list(self.added_ids)
        )

        self.sort_arrays["added"] = (
            self.added_mask.astype(np.int8)
        )

        # Recalculate rows only when their
        # visibility or ordering may change.

        if (
            self.hide_added
            or self.sort_column == 0
        ):

            self.beginResetModel()

            self.filter_mask = (
                self.calculate_filter()
            )

            self.visible_rows = (
                self.calculate_visible_rows()
            )

            self.endResetModel()

        elif self.rowCount() > 0:

            self.dataChanged.emit(
                self.index(0, 0),

                self.index(
                    self.rowCount() - 1,
                    0
                ),

                [
                    Qt.ItemDataRole.DisplayRole,
                    Qt.ItemDataRole.ToolTipRole
                ]
            )

    # ======================================
    # Literal substring search
    # ======================================

    @staticmethod
    def contains(values, query):

        return (
            np.char.find(
                values,
                query
            ) >= 0
        )

    # ======================================
    # Calculate vectorised filters
    # ======================================

    def calculate_filter(self):

        count = len(self.df)

        mask = np.ones(
            count,
            dtype=bool
        )

        if count == 0:

            return mask

        # ----------------------------------
        # Already added species
        # ----------------------------------

        if self.hide_added:

            mask &= ~self.added_mask

        # ----------------------------------
        # Species type
        # ----------------------------------

        if self.kind_filter != "all":

            mask &= (
                self.search_arrays["kind"]
                == self.kind_filter
            )

        # ----------------------------------
        # Charge state
        # ----------------------------------

        charges = self.sort_arrays[
            "charge"
        ]

        if self.charge_filter == "single":

            mask &= charges == 1

        elif self.charge_filter == "multiple":

            mask &= charges > 1

        # ----------------------------------
        # Estimated masses
        # ----------------------------------

        if self.estimated_filter == "yes":

            mask &= self.estimated_codes == 1

        elif self.estimated_filter == "no":

            mask &= self.estimated_codes == 0

        elif self.estimated_filter == "unknown":

            mask &= self.estimated_codes == 2

        # ----------------------------------
        # Text search
        # ----------------------------------

        query = self.search_text

        if not query:

            return mask

        if self.search_field in (
            "mass_number",
            "excel_row"
        ):

            try:

                number = int(query)

            except ValueError:

                return np.zeros(
                    count,
                    dtype=bool
                )

            mask &= (
                self.sort_arrays[
                    self.search_field
                ] == number
            )

        elif self.search_field in (
            "species",
            "composition"
        ):

            mask &= self.contains(
                self.search_arrays[
                    self.search_field
                ],
                query
            )

        else:

            matches = (
                self.contains(
                    self.search_arrays["species"],
                    query
                )
                |
                self.contains(
                    self.search_arrays["composition"],
                    query
                )
            )

            try:

                number = int(query)

                matches |= (
                    self.sort_arrays["mass_number"]
                    == number
                )

            except ValueError:

                pass

            mask &= matches

        return mask

    # ======================================
    # Calculate sorted row positions
    # ======================================

    def calculate_visible_rows(self):

        rows = np.flatnonzero(
            self.filter_mask
        )

        if len(rows) == 0:

            return rows

        key = self.COLUMNS[
            self.sort_column
        ][0]

        values = self.sort_arrays[
            key
        ][rows]

        descending = (
            self.sort_order
            == Qt.SortOrder.DescendingOrder
        )

        if np.issubdtype(
            values.dtype,
            np.number
        ):

            missing = np.isnan(values)

            valid_rows = rows[~missing]

            valid_values = values[~missing]

            if descending:

                valid_values = -valid_values

            order = np.argsort(
                valid_values,
                kind="stable"
            )

            result = valid_rows[order]

            if missing.any():

                result = np.concatenate(
                    [
                        result,
                        rows[missing]
                    ]
                )

            return result

        order = np.argsort(
            values,
            kind="stable"
        )

        if descending:

            order = order[::-1]

        return rows[order]

    # ======================================
    # Apply filters
    # ======================================

    def set_filters(
        self,
        text="",
        field="all",
        kind="all",
        charge="all",
        estimated="all",
        hide_added=False
    ):

        start = time.perf_counter()

        self.search_text = (
            text.strip().casefold()
        )

        self.search_field = field
        self.kind_filter = kind
        self.charge_filter = charge

        self.estimated_filter = estimated

        self.hide_added = bool(hide_added)

        self.beginResetModel()

        self.filter_mask = (
            self.calculate_filter()
        )

        self.visible_rows = (
            self.calculate_visible_rows()
        )

        self.endResetModel()

        self.last_filter_seconds = (
            time.perf_counter() - start
        )

    # ======================================
    # Numerical and alphabetical sorting
    # ======================================

    def sort(
        self,
        column,
        order=Qt.SortOrder.AscendingOrder
    ):

        if not (
            0 <= column < len(self.COLUMNS)
        ):

            return

        self.sort_column = column
        self.sort_order = order

        if self.df.empty:

            return

        start = time.perf_counter()

        self.beginResetModel()

        self.visible_rows = (
            self.calculate_visible_rows()
        )

        self.endResetModel()

        self.last_sort_seconds = (
            time.perf_counter() - start
        )

    # ======================================
    # Table dimensions
    # ======================================

    def rowCount(
        self,
        parent=QModelIndex()
    ):

        if parent.isValid():

            return 0

        return len(self.visible_rows)

    def columnCount(
        self,
        parent=QModelIndex()
    ):

        if parent.isValid():

            return 0

        return len(self.COLUMNS)

    # ======================================
    # Header labels
    # ======================================

    def headerData(
        self,
        section,
        orientation,
        role=Qt.ItemDataRole.DisplayRole
    ):

        if role != Qt.ItemDataRole.DisplayRole:

            return None

        if orientation == Qt.Orientation.Horizontal:

            if 0 <= section < len(self.COLUMNS):

                return self.COLUMNS[
                    section
                ][1]

            return None

        return str(section + 1)

    # ======================================
    # Fast cell retrieval
    # ======================================

    def data(
        self,
        index,
        role=Qt.ItemDataRole.DisplayRole
    ):

        if not index.isValid():

            return None

        row = index.row()
        column = index.column()

        if not (
            0 <= row < len(self.visible_rows)

            and

            0 <= column < len(self.COLUMNS)
        ):

            return None

        source_row = int(
            self.visible_rows[row]
        )

        key = self.COLUMNS[column][0]

        if role == Qt.ItemDataRole.DisplayRole:

            if key == "added":

                return (
                    "Yes"

                    if self.added_mask[source_row]

                    else ""
                )

            return self.display_arrays[
                column
            ][source_row]

        if role == Qt.ItemDataRole.TextAlignmentRole:

            if key in self.NUMERIC_COLUMNS:

                return (
                    Qt.AlignmentFlag.AlignRight
                    | Qt.AlignmentFlag.AlignVCenter
                )

            if key == "added":

                return (
                    Qt.AlignmentFlag.AlignCenter
                )

            return (
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
            )

        if role == Qt.ItemDataRole.ToolTipRole:

            if key == "added":

                if self.added_mask[source_row]:

                    return (
                        "Already present in the "
                        "active overlay manager."
                    )

                return (
                    "Select this row to add "
                    "a new overlay."
                )

            if key == "uncertainty_keV":

                return (
                    "Mass uncertainty, not "
                    "predicted ToF uncertainty."
                )

            if key == "total_tof_ns":

                return (
                    "Predicted flight time "
                    "using the active calibration."
                )

            if key == "mass_estimated":

                return (
                    "Whether any constituent "
                    "mass is marked as estimated. "
                    "Unknown indicates unavailable "
                    "estimation metadata."
                )

            return self.display_arrays[
                column
            ][source_row]

        if role == Qt.ItemDataRole.UserRole:

            return int(
                self.species_ids[source_row]
            )

        return None

    # ======================================
    # Retrieve underlying species identity
    # ======================================

    def get_species_id(self, visible_row):

        if not (
            0 <= visible_row
            < len(self.visible_rows)
        ):

            return None

        source_row = int(
            self.visible_rows[visible_row]
        )

        return int(
            self.species_ids[source_row]
        )

    # ======================================
    # Retrieve exact scientific data
    # ======================================

    def get_filtered_dataframe(self):

        return self.df.iloc[
            self.visible_rows
        ].copy()


# ==========================================
# Independent overlay search dialog
# ==========================================

class OverlaySearchDialog(QDialog):

    # Emit unique catalogue identifiers.
    # The Spectrum tab will create the lines.

    add_requested = Signal(object)

    FILTER_DELAY_MS = 150

    def __init__(self, parent=None):

        super().__init__(parent)

        self.setWindowTitle(
            "MR-ToF — Add Species Overlays"
        )

        self.resize(
            1450,
            700
        )

        self.setModal(False)

        self.calibration_valid = False

        layout = QVBoxLayout(self)

        # ==================================
        # Calibration information
        # ==================================

        heading = QLabel(
            "Search all predicted species"
        )

        font = heading.font()

        font.setBold(True)

        font.setPointSize(
            font.pointSize() + 3
        )

        heading.setFont(font)

        layout.addWidget(heading)

        self.calibration_info = QLabel(
            "No active calibration."
        )

        self.calibration_info.setWordWrap(
            True
        )

        layout.addWidget(
            self.calibration_info
        )

        description = QLabel(
            "Search independently of the Check ToF "
            "cursor and candidate search tolerance."
        )

        description.setWordWrap(True)

        layout.addWidget(description)

        # ==================================
        # Search controls
        # ==================================

        search_layout = QHBoxLayout()

        self.search_field = self.create_combo(
            [
                ("All fields", "all"),

                ("Species name", "species"),

                ("Composition", "composition"),

                (
                    "Mass number (A)",
                    "mass_number"
                ),

                ("Catalogue ID", "excel_row")
            ]
        )

        search_layout.addWidget(
            self.search_field
        )

        self.search_input = QLineEdit()

        self.search_input.setPlaceholderText(
            "Examples: RbFF, Cs-133, 127, 19F"
        )

        self.search_input.setClearButtonEnabled(
            True
        )

        search_layout.addWidget(
            self.search_input,
            1
        )

        self.reset_button = QPushButton(
            "Reset filters"
        )

        self.reset_button.clicked.connect(
            self.reset_filters
        )

        search_layout.addWidget(
            self.reset_button
        )

        layout.addLayout(search_layout)

        # ==================================
        # Additional filters
        # ==================================

        filter_layout = QHBoxLayout()

        self.kind_filter = self.create_combo(
            [
                ("All species types", "all"),
                ("Atomic ions", "atom"),
                ("Molecular ions", "molecule"),
                ("Isomers", "isomer")
            ]
        )

        filter_layout.addWidget(
            self.kind_filter
        )

        self.charge_filter = self.create_combo(
            [
                ("All charge states", "all"),
                ("Singly charged", "single"),
                ("Multiply charged", "multiple")
            ]
        )

        filter_layout.addWidget(
            self.charge_filter
        )

        self.estimated_filter = self.create_combo(
            [
                ("All estimation statuses", "all"),
                ("Estimated only", "yes"),
                ("Not marked estimated", "no"),
                ("Unknown status", "unknown")
            ]
        )

        filter_layout.addWidget(
            self.estimated_filter
        )

        self.hide_added_checkbox = QCheckBox(
            "Hide already added"
        )

        filter_layout.addWidget(
            self.hide_added_checkbox
        )

        filter_layout.addStretch()

        layout.addLayout(filter_layout)

        # ==================================
        # Prediction table
        # ==================================

        self.model = OverlaySearchModel(
            parent=self
        )

        self.table = QTableView()

        self.table.setModel(
            self.model
        )

        self.table.setAlternatingRowColors(
            True
        )

        self.table.setWordWrap(False)

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )

        header = (
            self.table.horizontalHeader()
        )

        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )

        header.setStretchLastSection(
            True
        )

        widths = [
            65,    # Added
            125,   # Species
            210,   # Composition
            85,    # Type
            55,    # A
            65,    # Charge
            170,   # m/q
            175,   # Predicted ToF
            175,  # Acquisition delay
            145,   # Uncertainty
            100,   # Estimated
            100    # Catalogue ID
        ]

        for column, width in enumerate(
            widths
        ):

            self.table.setColumnWidth(
                column,
                width
            )

        vertical_header = (
            self.table.verticalHeader()
        )

        vertical_header.setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed
        )

        vertical_header.setDefaultSectionSize(
            24
        )

        header.setSortIndicator(
            1,
            Qt.SortOrder.AscendingOrder
        )

        self.table.setSortingEnabled(
            True
        )

        self.table.doubleClicked.connect(
            self.add_double_clicked
        )

        layout.addWidget(
            self.table,
            1
        )

        # ==================================
        # Selection information
        # ==================================

        self.selection_info = QLabel(
            "Select one or more species. "
            "Use Ctrl or Shift for multiple selection."
        )

        self.selection_info.setWordWrap(
            True
        )

        layout.addWidget(
            self.selection_info
        )

        # ==================================
        # Action buttons
        # ==================================

        actions = QHBoxLayout()

        self.add_button = QPushButton(
            "Add selected overlays"
        )

        self.add_button.setEnabled(False)

        self.add_button.clicked.connect(
            self.add_selected
        )

        actions.addWidget(
            self.add_button
        )

        actions.addStretch()

        self.close_button = QPushButton(
            "Close"
        )

        self.close_button.clicked.connect(
            self.close
        )

        actions.addWidget(
            self.close_button
        )

        layout.addLayout(actions)

        self.status_label = QLabel(
            "No predictions available."
        )

        self.status_label.setWordWrap(
            True
        )

        layout.addWidget(
            self.status_label
        )

        # ==================================
        # Debounced filtering
        # ==================================

        self.filter_timer = QTimer(self)

        self.filter_timer.setSingleShot(
            True
        )

        self.filter_timer.setInterval(
            self.FILTER_DELAY_MS
        )

        self.filter_timer.timeout.connect(
            self.apply_filters
        )

        self.search_input.textChanged.connect(
            self.schedule_filter
        )

        self.search_input.returnPressed.connect(
            self.apply_filters
        )

        for combo in (
            self.search_field,
            self.kind_filter,
            self.charge_filter,
            self.estimated_filter
        ):

            combo.currentIndexChanged.connect(
                self.apply_filters
            )

        self.hide_added_checkbox.toggled.connect(
            self.apply_filters
        )

        self.table.selectionModel().selectionChanged.connect(
            self.update_selection
        )

        self.model.modelReset.connect(
            self.update_selection
        )

    # ======================================
    # Create combo box
    # ======================================

    @staticmethod
    def create_combo(options):

        combo = QComboBox()

        for label, value in options:

            combo.addItem(
                label,
                value
            )

        return combo

    # ======================================
    # Install current predictions
    # ======================================

    def set_predictions(
        self,
        predictions,
        added_ids=None,
        calibration_text=None
    ):

        self.filter_timer.stop()

        self.calibration_valid = False

        self.add_button.setEnabled(False)

        self.model.search_text = (
            self.search_input.text()
            .strip()
            .casefold()
        )

        self.model.search_field = (
            self.search_field.currentData()
        )

        self.model.kind_filter = (
            self.kind_filter.currentData()
        )

        self.model.charge_filter = (
            self.charge_filter.currentData()
        )

        self.model.estimated_filter = (
            self.estimated_filter.currentData()
        )

        self.model.hide_added = (
            self.hide_added_checkbox.isChecked()
        )

        try:

            self.model.set_predictions(
                predictions,
                added_ids=added_ids
            )

        except Exception:

            self.model.set_predictions(None)

            self.calibration_info.setText(
                "Invalid calibration predictions."
            )

            self.update_status()
            self.update_selection()

            raise

        self.calibration_valid = (
            predictions is not None
            and not predictions.empty
        )

        if self.calibration_valid:

            if calibration_text is None:

                calibration_text = (
                    "Active calibration predictions"
                )

                if "ame_version" in predictions.columns:

                    versions = predictions[
                        "ame_version"
                    ].dropna().unique()

                    if len(versions) == 1:

                        calibration_text = (
                            f"Active calibration: "
                            f"AME{int(versions[0])}"
                        )

            self.calibration_info.setText(
                calibration_text
            )

        else:

            self.calibration_info.setText(
                "No active calibration. "
                "Apply calibration first."
            )

        self.update_status()
        self.update_selection()

        print(
            f"Overlay search model: "
            f"{len(self.model.df):,} predictions | "
            f"{self.model.last_prepare_seconds:.4f} s"
        )

    # ======================================
    # Update added species status
    # ======================================

    def set_added_ids(self, species_ids):

        self.model.set_added_ids(
            species_ids
        )

        self.update_status()
        self.update_selection()

    # ======================================
    # Search scheduling
    # ======================================

    def schedule_filter(self, *args):

        # Prevent adding stale search results
        # while a new query is pending.

        self.add_button.setEnabled(False)

        self.filter_timer.start()

    # ======================================
    # Apply current filters
    # ======================================

    def apply_filters(self, *args):

        self.filter_timer.stop()

        self.model.set_filters(
            text=self.search_input.text(),

            field=self.search_field.currentData(),

            kind=self.kind_filter.currentData(),

            charge=self.charge_filter.currentData(),

            estimated=(
                self.estimated_filter.currentData()
            ),

            hide_added=(
                self.hide_added_checkbox.isChecked()
            )
        )

        self.update_status()
        self.update_selection()

        print(
            f"Overlay search: "
            f"{self.model.rowCount():,} matches | "
            f"{self.model.last_filter_seconds:.4f} s"
        )

    # ======================================
    # Reset filters
    # ======================================

    def reset_filters(self):

        widgets = [
            self.search_input,
            self.search_field,
            self.kind_filter,
            self.charge_filter,
            self.estimated_filter,
            self.hide_added_checkbox
        ]

        previous_states = [
            widget.blockSignals(True)

            for widget in widgets
        ]

        try:

            self.search_input.clear()

            for combo in widgets[1:-1]:

                combo.setCurrentIndex(0)

            self.hide_added_checkbox.setChecked(
                False
            )

        finally:

            for widget, state in zip(
                widgets,
                previous_states
            ):

                widget.blockSignals(state)

        self.apply_filters()

    # ======================================
    # Retrieve selected species IDs
    # ======================================

    def get_selected_ids(
        self,
        exclude_added=True
    ):

        selected = (
            self.table.selectionModel()
            .selectedRows()
        )

        selected = sorted(
            selected,
            key=lambda index: index.row()
        )

        species_ids = []

        for index in selected:

            species_id = (
                self.model.get_species_id(
                    index.row()
                )
            )

            if species_id is None:

                continue

            if (
                exclude_added

                and species_id
                in self.model.added_ids
            ):

                continue

            species_ids.append(
                species_id
            )

        return species_ids

    # ======================================
    # Update selection status
    # ======================================

    def update_selection(self, *args):

        all_selected = (
            self.get_selected_ids(
                exclude_added=False
            )
        )

        new_selected = (
            self.get_selected_ids(
                exclude_added=True
            )
        )

        already_added = (
            len(all_selected)
            - len(new_selected)
        )

        self.add_button.setText(
            f"Add selected overlays "
            f"({len(new_selected)})"
        )

        enabled = (
            self.calibration_valid

            and

            len(new_selected) > 0

            and

            not self.filter_timer.isActive()
        )

        self.add_button.setEnabled(
            enabled
        )

        if not all_selected:

            self.selection_info.setText(
                "Select one or more species. "
                "Use Ctrl or Shift for multiple selection."
            )

        else:

            self.selection_info.setText(
                f"{len(all_selected)} selected | "
                f"{len(new_selected)} new overlays | "
                f"{already_added} already added"
            )

    # ======================================
    # Request addition of selected species
    # ======================================

    def add_selected(self):

        if not self.calibration_valid:

            return

        if self.filter_timer.isActive():

            self.apply_filters()

            return

        species_ids = (
            self.get_selected_ids(
                exclude_added=True
            )
        )

        if not species_ids:

            return

        # The receiving Spectrum tab confirms
        # which overlays were successfully added
        # by calling set_added_ids().

        self.add_requested.emit(
            species_ids
        )

    # ======================================
    # Double-click to add one species
    # ======================================

    def add_double_clicked(self, index):

        if not self.calibration_valid:

            return

        if self.filter_timer.isActive():

            self.apply_filters()

            return

        species_id = (
            self.model.get_species_id(
                index.row()
            )
        )

        if species_id is None:

            return

        if species_id in self.model.added_ids:

            return

        self.add_requested.emit(
            [species_id]
        )

    # ======================================
    # Update status information
    # ======================================

    def update_status(self):

        visible = self.model.rowCount()

        total = len(
            self.model.df
        )

        added = int(
            np.count_nonzero(
                self.model.added_mask
            )
        )

        self.status_label.setText(
            f"Showing {visible:,} of "
            f"{total:,} predicted species | "
            f"{added} already in overlay manager"
        )


# ==========================================
# Hg test calibration
# ==========================================

def create_test_predictions(database):

    version = 2026

    species = database.load(version)

    def get_mq(name):

        matches = species[
            (species["species"] == name)
            & (species["charge"] == 1)
        ]

        if len(matches) != 1:

            raise ValueError(
                f"Missing or ambiguous "
                f"test reference: {name}"
            )

        return float(
            matches.iloc[0]["mq"]
        )

    rb_mq = get_mq("Rb-85")

    cs_mq = get_mq("Cs-133")

    calibration = ToFCalibration(
        mq1=rb_mq,
        mq2=cs_mq,

        tof1=44363.462,
        tof2=55502.6226,

        outside_mq1=rb_mq,
        outside_mq2=cs_mq,

        outside_tof1=34.2237,
        outside_tof2=42.6848,

        calibration_revolutions=2000
    )

    predictions = predict_species(
        species_table=species,

        calibration=calibration,

        selected_mq=cs_mq,

        revolutions=2000,

        check_tof_ns=55502730.0
    )

    return predictions


# ==========================================
# Independent scientific self-tests
# ==========================================

def test_overlay_search(predictions):

    print("OVERLAY SEARCH SELF-TEST")

    print("=" * 65)

    start = time.perf_counter()

    model = OverlaySearchModel()

    model.set_predictions(
        predictions
    )

    assert model.rowCount() == 23176

    print(
        "Prediction catalogue: "
        "23,176 species | PASS"
    )

    print(
        "Model preparation:",
        f"{model.last_prepare_seconds:.4f} s"
    )

    # ======================================
    # Scientific data preservation
    # ======================================

    actual = (
        model.get_filtered_dataframe()
        .sort_values("excel_row")
        .reset_index(drop=True)
    )

    expected = (
        predictions
        .sort_values("excel_row")
        .reset_index(drop=True)
    )

    pd.testing.assert_frame_equal(
        expected,
        actual,
        check_exact=True,
        check_dtype=True
    )

    print(
        "Full prediction DataFrame: "
        "EXACT MATCH"
    )

    # ======================================
    # Reference ToF checks
    # ======================================

    reference_times = {
        "Rb-85": 44363462.0,
        "Cs-133": 55502622.6
    }

    reference_ids = {}

    for name, expected_tof in (
        reference_times.items()
    ):

        model.set_filters(
            text=name,
            field="species"
        )

        result = (
            model.get_filtered_dataframe()
        )

        result = result[
            (result["species"] == name)
            & (result["charge"] == 1)
        ]

        assert len(result) == 1

        actual_tof = float(
            result.iloc[0]["total_tof_ns"]
        )

        np.testing.assert_allclose(
            actual_tof,
            expected_tof,
            rtol=0,
            atol=1e-5
        )

        reference_ids[name] = int(
            result.iloc[0]["excel_row"]
        )

        print(
            f"{name}: "
            f"{actual_tof:.3f} ns | PASS"
        )

    # ======================================
    # Search outside current tolerance
    # ======================================

    model.set_filters(
        text="Rb-85",
        field="species"
    )

    result = (
        model.get_filtered_dataframe()
    )

    rb = result[
        result["species"] == "Rb-85"
    ].iloc[0]

    distance = abs(
        float(rb["total_tof_ns"])
        - 55502730.0
    )

    assert distance > 200.0

    print(
        "Independent ToF search: PASS"
    )

    print(
        f"Rb-85 is {distance:,.3f} ns "
        "from the test Check ToF."
    )

    # ======================================
    # Nominal mass filter
    # ======================================

    model.set_filters(
        text="127",
        field="mass_number"
    )

    actual = (
        model.get_filtered_dataframe()
    )

    expected = predictions[
        predictions["mass_number"] == 127
    ]

    assert set(actual["excel_row"]) == set(
        expected["excel_row"]
    )

    print(
        f"A=127 search: "
        f"{len(actual)} matches | PASS"
    )

    # ======================================
    # Composition search
    # ======================================

    model.set_filters(
        text="19F",
        field="composition"
    )

    actual = (
        model.get_filtered_dataframe()
    )

    expected = predictions[
        predictions["composition"]
        .fillna("")
        .astype(str)
        .str.contains(
            "19F",
            case=False,
            regex=False
        )
    ]

    assert set(actual["excel_row"]) == set(
        expected["excel_row"]
    )

    print(
        f"Composition search: "
        f"{len(actual):,} matches | PASS"
    )

    # ======================================
    # Multiply charged species
    # ======================================

    model.set_filters(
        charge="multiple"
    )

    actual = (
        model.get_filtered_dataframe()
    )

    expected = predictions[
        predictions["charge"] > 1
    ]

    assert set(actual["excel_row"]) == set(
        expected["excel_row"]
    )

    print(
        f"Multiply charged species: "
        f"{len(actual)} | PASS"
    )

    # ======================================
    # Estimated mass filter
    # ======================================

    model.set_filters(
        estimated="yes"
    )

    actual = (
        model.get_filtered_dataframe()
    )

    expected = predictions[
        predictions["mass_estimated"]
        .fillna(False)
    ]

    assert set(actual["excel_row"]) == set(
        expected["excel_row"]
    )

    print(
        f"Estimated mass filter: "
        f"{len(actual):,} species | PASS"
    )

    # ======================================
    # Existing overlay synchronisation
    # ======================================

    model.set_filters()

    model.set_added_ids(
        reference_ids.values()
    )

    assert np.count_nonzero(
        model.added_mask
    ) == 2

    assert model.rowCount() == len(
        predictions
    )

    model.set_filters(
        hide_added=True
    )

    assert model.rowCount() == (
        len(predictions) - 2
    )

    actual = (
        model.get_filtered_dataframe()
    )

    assert not any(
        sid in reference_ids.values()

        for sid in actual["excel_row"]
    )

    print(
        "Already-added species filter: PASS"
    )

    # ======================================
    # Numerical sorting
    # ======================================

    model.set_filters()

    for column, (key, _) in enumerate(
        model.COLUMNS
    ):

        if key not in model.NUMERIC_COLUMNS:

            continue

        for order in (
            Qt.SortOrder.AscendingOrder,
            Qt.SortOrder.DescendingOrder
        ):

            model.sort(
                column,
                order
            )

            values = (
                model.get_filtered_dataframe()[key]
                .dropna()
                .to_numpy(dtype=float)
            )

            differences = np.diff(
                values
            )

            if order == Qt.SortOrder.AscendingOrder:

                assert (
                    differences >= 0
                ).all()

            else:

                assert (
                    differences <= 0
                ).all()

    print(
        "Numerical sorting: PASS"
    )

    # ======================================
    # Calibration invalidation
    # ======================================

    model.set_predictions(None)

    assert model.rowCount() == 0

    assert len(model.added_ids) == 0

    print(
        "Calibration invalidation: PASS"
    )

    # ======================================
    # Verify dialog signal delivery
    # ======================================

    dialog = OverlaySearchDialog()

    dialog.set_predictions(
        predictions
    )

    dialog.search_field.setCurrentIndex(
        dialog.search_field.findData(
            "species"
        )
    )

    dialog.search_input.setText(
        "Rb-85"
    )

    dialog.apply_filters()

    target_id = reference_ids[
        "Rb-85"
    ]

    target_row = None

    for row in range(
        dialog.model.rowCount()
    ):

        if (
            dialog.model.get_species_id(row)
            == target_id
        ):

            target_row = row

            break

    assert target_row is not None

    events = []

    dialog.add_requested.connect(
        lambda ids:
            events.append(list(ids))
    )

    dialog.table.selectRow(
        target_row
    )

    dialog.add_selected()

    assert events == [
        [target_id]
    ]

    dialog.set_added_ids(
        [target_id]
    )

    dialog.add_selected()

    assert len(events) == 1

    print(
        "Add-selected signal: PASS"
    )

    print(
        "Duplicate addition prevention: PASS"
    )

    dialog.set_predictions(None)

    assert not dialog.add_button.isEnabled()

    print(
        "Invalid calibration disables addition: PASS"
    )

    dialog.close()

    elapsed = (
        time.perf_counter() - start
    )

    print(
        "\nAll overlay search self-tests passed."
    )

    print(
        "Complete self-test:",
        f"{elapsed:.4f} s"
    )


# ==========================================
# Standalone graphical test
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

    predictions = create_test_predictions(
        database
    )

    test_overlay_search(
        predictions
    )

    dialog = OverlaySearchDialog()

    # This set simulates the active overlay
    # manager during standalone testing.

    active_ids = set()

    prediction_lookup = {
        int(record["excel_row"]): record

        for record in predictions.to_dict(
            "records"
        )
    }

    def on_add_requested(species_ids):

        for species_id in species_ids:

            species_id = int(species_id)

            if species_id in active_ids:

                continue

            record = prediction_lookup.get(
                species_id
            )

            if record is None:

                continue

            active_ids.add(
                species_id
            )

            print(
                f"Overlay addition requested: "
                f"{record['species']} "
                f"({record['charge']}+) | "
                f"{record['total_tof_ns']:.3f} ns"
            )

        dialog.set_added_ids(
            active_ids
        )

        print(
            f"Simulated active overlays: "
            f"{len(active_ids)}"
        )

    dialog.add_requested.connect(
        on_add_requested
    )

    dialog.set_predictions(
        predictions,

        added_ids=active_ids,

        calibration_text=(
            "Hg test calibration | AME2026 | "
            "IOI: Cs-133 (1+) | "
            "2,000 revolutions"
        )
    )

    dialog.show()

    sys.exit(app.exec())
