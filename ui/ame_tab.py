from pathlib import Path
import re
import sys
import time

import numpy as np
import pandas as pd

from PySide6.QtCore import (
    Qt,
    QAbstractTableModel,
    QModelIndex,
    QTimer
)

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QPushButton,
    QTableView,
    QHeaderView,
    QAbstractItemView,
    QFileDialog,
    QMessageBox,
    QTabWidget
)

from core.database_storage import DatabaseStorage


# ==========================================
# High-performance atomic mass table model
# ==========================================

class AMETableModel(QAbstractTableModel):
    """
    NumPy-backed Qt table model.

    Sorting and filtering are vectorised.
    Display values are formatted once.

    Qt accesses precomputed arrays instead of
    repeatedly retrieving pandas rows.
    """

    COLUMNS = [
        ("isotope", "Isotope"),
        ("element", "Element"),
        ("proton_number", "Z"),
        ("neutron_number", "N"),
        ("mass_number", "A"),
        ("mass_u", "Atomic mass (u)"),
        ("uncertainty_u", "Uncertainty (u)"),
        (
            "uncertainty_keV",
            "Uncertainty (keV)"
        ),
        (
            "relative_uncertainty",
            "Relative uncertainty"
        ),
        (
            "mass_estimated",
            "Estimated mass"
        )
    ]

    TEXT_COLUMNS = {
        "isotope",
        "element"
    }

    INTEGER_COLUMNS = {
        "proton_number",
        "neutron_number",
        "mass_number"
    }

    U_TO_KEV = 931494.061

    def __init__(self, parent=None):

        super().__init__(parent)

        self.df = pd.DataFrame(
            columns=[
                key for key, _ in self.COLUMNS
            ]
        )

        # Original values used for sorting
        # and scientific data retrieval.
        self.raw_arrays = {}

        # Preformatted values used by Qt.
        self.display_arrays = []

        # Precomputed sorting arrays.
        self.sort_arrays = {}

        # Precomputed search arrays.
        self.search_arrays = {}

        self.estimated_codes = np.empty(
            0,
            dtype=np.int8
        )

        # Maps displayed rows to original rows.
        self.visible_rows = np.empty(
            0,
            dtype=np.int64
        )

        # Cached filtering state.
        self.filter_mask = np.empty(
            0,
            dtype=bool
        )

        self.search_text = ""
        self.search_field = "all"
        self.estimated_filter = "all"

        # Default sorting: mass number A.
        self.sort_column = 4

        self.sort_order = (
            Qt.SortOrder.AscendingOrder
        )

        self.last_prepare_seconds = 0.0
        self.last_filter_seconds = 0.0
        self.last_sort_seconds = 0.0

    # ======================================
    # Format display values
    # ======================================

    @staticmethod
    def format_value(key, value):

        if key == "mass_estimated":

            if pd.isna(value):

                return "Unknown"

            return (
                "Yes" if bool(value) else "No"
            )

        if pd.isna(value):

            return ""

        if key == "mass_u":

            return f"{float(value):.12f}"

        if key == "uncertainty_u":

            return f"{float(value):.6e}"

        if key == "uncertainty_keV":

            return f"{float(value):.8g}"

        if key == "relative_uncertainty":

            return f"{float(value):.6e}"

        if key in (
            "proton_number",
            "neutron_number",
            "mass_number"
        ):

            return str(int(value))

        return str(value)

    # ======================================
    # Normalise isotope names
    # ======================================

    @staticmethod
    def normalise_isotope(value):

        return re.sub(
            r"[\s\-]",
            "",
            str(value).lower()
        )

    # ======================================
    # Prepare all table arrays
    # ======================================

    def set_dataframe(self, dataframe):

        start_time = time.perf_counter()

        df = dataframe.copy()

        df["uncertainty_keV"] = (
            df["uncertainty_u"]
            * self.U_TO_KEV
        )

        df["relative_uncertainty"] = (
            df["uncertainty_u"]
            / df["mass_u"]
        )

        for key, _ in self.COLUMNS:

            if key not in df.columns:

                df[key] = pd.NA

        df = df.reset_index(
            drop=True
        )

        # Prepare arrays before notifying Qt
        # that the table has changed.

        raw_arrays = {}
        display_arrays = []
        sort_arrays = {}

        for key, _ in self.COLUMNS:

            values = df[key].to_numpy()

            raw_arrays[key] = values

            # Format each cell only once.
            display = [
                self.format_value(key, value)
                for value in values
            ]

            display_arrays.append(
                np.asarray(
                    display,
                    dtype=object
                )
            )

            # Prepare native numerical sorting
            # arrays rather than formatted text.

            if key in self.TEXT_COLUMNS:

                sort_arrays[key] = np.asarray(
                    [
                        str(value).lower()
                        if not pd.isna(value)
                        else ""
                        for value in values
                    ],
                    dtype=str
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

        # ==================================
        # Prepare searchable isotope names
        # ==================================

        isotope_search = np.asarray(
            [
                self.normalise_isotope(value)
                for value in raw_arrays["isotope"]
            ],
            dtype=str
        )

        element_search = np.asarray(
            [
                str(value).lower()
                if not pd.isna(value)
                else ""
                for value in raw_arrays["element"]
            ],
            dtype=str
        )

        reversed_isotope_search = np.asarray(
            [
                (
                    f"{element}{int(a)}"
                    if not pd.isna(a)
                    else ""
                )

                for element, a in zip(
                    element_search,
                    raw_arrays["mass_number"]
                )
            ],
            dtype=str
        )

        search_arrays = {
            "isotope":
                isotope_search,

            "isotope_reversed":
                reversed_isotope_search,

            "element":
                element_search,

            "mass_number":
                sort_arrays["mass_number"],

            "proton_number":
                sort_arrays["proton_number"],

            "neutron_number":
                sort_arrays["neutron_number"]
        }

        estimated_codes = (
            sort_arrays["mass_estimated"]
        )

        # ==================================
        # Install prepared data
        # ==================================

        self.beginResetModel()

        self.df = df
        self.raw_arrays = raw_arrays
        self.display_arrays = display_arrays
        self.sort_arrays = sort_arrays
        self.search_arrays = search_arrays

        self.estimated_codes = estimated_codes

        self.filter_mask = self.calculate_filter()

        self.visible_rows = (
            self.calculate_visible_rows()
        )

        self.endResetModel()

        self.last_prepare_seconds = (
            time.perf_counter() - start_time
        )

    # ======================================
    # Vectorised filtering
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
        # Estimated mass filtering
        # ----------------------------------

        if self.estimated_filter == "yes":

            mask &= (
                self.estimated_codes == 1
            )

        elif self.estimated_filter == "no":

            mask &= (
                self.estimated_codes == 0
            )

        elif self.estimated_filter == "unknown":

            mask &= (
                self.estimated_codes == 2
            )

        # ----------------------------------
        # Text and numerical search
        # ----------------------------------

        query = self.search_text

        if not query:

            return mask

        normalised = (
            self.normalise_isotope(query)
        )

        isotope_match = (
            (
                self.search_arrays["isotope"]
                == normalised
            )
            |
            (
                self.search_arrays[
                    "isotope_reversed"
                ]
                == normalised
            )
        )

        element_match = (
            self.search_arrays["element"]
            == query
        )

        # ----------------------------------
        # Specific field search
        # ----------------------------------

        if self.search_field == "isotope":

            mask &= isotope_match

        elif self.search_field == "element":

            mask &= element_match

        elif self.search_field in (
            "mass_number",
            "proton_number",
            "neutron_number"
        ):

            try:

                number = int(query)

            except ValueError:

                return np.zeros(
                    count,
                    dtype=bool
                )

            mask &= (
                self.search_arrays[
                    self.search_field
                ]
                == number
            )

        else:

            # General search:
            # isotope, element or nominal A.

            combined = (
                isotope_match
                | element_match
            )

            if query.isdigit():

                combined |= (
                    self.search_arrays[
                        "mass_number"
                    ]
                    == int(query)
                )

            mask &= combined

        return mask

    # ======================================
    # Vectorised sorting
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

        # Keep missing numerical values
        # at the bottom in either sort order.

        if np.issubdtype(
            values.dtype,
            np.number
        ):

            missing = np.isnan(values)

            valid_rows = rows[~missing]

            valid_values = values[~missing]

            if self.sort_order == (
                Qt.SortOrder.DescendingOrder
            ):

                order = np.argsort(
                    -valid_values,
                    kind="stable"
                )

            else:

                order = np.argsort(
                    valid_values,
                    kind="stable"
                )

            sorted_rows = valid_rows[
                order
            ]

            if missing.any():

                sorted_rows = np.concatenate(
                    [
                        sorted_rows,
                        rows[missing]
                    ]
                )

            return sorted_rows

        # Text sorting.

        order = np.argsort(
            values,
            kind="stable"
        )

        if self.sort_order == (
            Qt.SortOrder.DescendingOrder
        ):

            order = order[::-1]

        return rows[order]

    # ======================================
    # Apply filters
    # ======================================

    def set_search(
        self,
        text,
        field="all",
        estimated="all"
    ):

        start_time = time.perf_counter()

        self.search_text = (
            text.strip().lower()
        )

        self.search_field = field
        self.estimated_filter = estimated

        self.beginResetModel()

        self.filter_mask = (
            self.calculate_filter()
        )

        self.visible_rows = (
            self.calculate_visible_rows()
        )

        self.endResetModel()

        self.last_filter_seconds = (
            time.perf_counter() - start_time
        )

    # ======================================
    # Qt column sorting
    # ======================================

    def sort(
        self,
        column,
        order=Qt.SortOrder.AscendingOrder
    ):

        if (
            column < 0
            or column >= len(self.COLUMNS)
        ):

            return

        self.sort_column = column
        self.sort_order = order

        if len(self.df) == 0:

            return

        start_time = time.perf_counter()

        self.beginResetModel()

        self.visible_rows = (
            self.calculate_visible_rows()
        )

        self.endResetModel()

        self.last_sort_seconds = (
            time.perf_counter() - start_time
        )

        print(
            f"AME table sort: "
            f"{self.COLUMNS[column][1]} | "
            f"{len(self.visible_rows):,} rows | "
            f"{self.last_sort_seconds:.4f} s"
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

        return len(
            self.visible_rows
        )

    def columnCount(
        self,
        parent=QModelIndex()
    ):

        if parent.isValid():

            return 0

        return len(self.COLUMNS)

    # ======================================
    # Table headers
    # ======================================

    def headerData(
        self,
        section,
        orientation,
        role=Qt.ItemDataRole.DisplayRole
    ):

        if role != (
            Qt.ItemDataRole.DisplayRole
        ):

            return None

        if orientation == (
            Qt.Orientation.Horizontal
        ):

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

        column = index.column()

        if not (
            0 <= index.row()
            < len(self.visible_rows)
        ):

            return None

        if not (
            0 <= column
            < len(self.COLUMNS)
        ):

            return None

        key = self.COLUMNS[column][0]

        source_row = int(
            self.visible_rows[
                index.row()
            ]
        )

        # ----------------------------------
        # Direct display array access
        # ----------------------------------

        if role == (
            Qt.ItemDataRole.DisplayRole
        ):

            return self.display_arrays[
                column
            ][source_row]

        # ----------------------------------
        # Cell alignment
        # ----------------------------------

        if role == (
            Qt.ItemDataRole.TextAlignmentRole
        ):

            if key in (
                "isotope",
                "element",
                "mass_estimated"
            ):

                return (
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignVCenter
                )

            return (
                Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter
            )

        # ----------------------------------
        # Tooltips
        # ----------------------------------

        if role == (
            Qt.ItemDataRole.ToolTipRole
        ):

            if key == "mass_estimated":

                code = self.estimated_codes[
                    source_row
                ]

                if code == 2:

                    return (
                        "Estimation status is not "
                        "available in the imported "
                        "source."
                    )

                if code == 1:

                    return (
                        "Mass is marked as estimated "
                        "in the AME evaluation."
                    )

                return (
                    "Mass is not marked "
                    "as estimated."
                )

            if key == "relative_uncertainty":

                return (
                    "Atomic mass uncertainty "
                    "divided by atomic mass."
                )

            return self.display_arrays[
                column
            ][source_row]

        return None

    # ======================================
    # Retrieve filtered scientific data
    # ======================================

    def get_filtered_dataframe(self):

        return self.df.iloc[
            self.visible_rows
        ].copy()


# ==========================================
# AME database viewer
# ==========================================

class AMETab(QWidget):

    FILTER_DELAY_MS = 120

    def __init__(
        self,
        version,
        storage,
        parent=None
    ):

        super().__init__(parent)

        self.version = int(version)
        self.storage = storage

        self.loaded = False
        self.df = None

        layout = QVBoxLayout(self)

        # ==================================
        # Heading
        # ==================================

        self.heading = QLabel(
            f"AME{self.version} — Atomic Mass Evaluation"
        )

        font = self.heading.font()

        font.setPointSize(
            font.pointSize() + 3
        )

        font.setBold(True)

        self.heading.setFont(font)

        layout.addWidget(
            self.heading
        )

        self.database_info = QLabel(
            "Database not yet loaded."
        )

        self.database_info.setWordWrap(
            True
        )

        layout.addWidget(
            self.database_info
        )

        # ==================================
        # Search controls
        # ==================================

        search_layout = QHBoxLayout()

        self.search_field = QComboBox()

        search_fields = [
            ("All", "all"),
            ("Isotope", "isotope"),
            ("Element", "element"),
            (
                "Mass number (A)",
                "mass_number"
            ),
            (
                "Proton number (Z)",
                "proton_number"
            ),
            (
                "Neutron number (N)",
                "neutron_number"
            )
        ]

        for label, key in search_fields:

            self.search_field.addItem(
                label,
                key
            )

        search_layout.addWidget(
            self.search_field
        )

        self.search_input = QLineEdit()

        self.search_input.setPlaceholderText(
            "Examples: 85Rb, Rb-85, Cs, 133"
        )

        self.search_input.setClearButtonEnabled(
            True
        )

        search_layout.addWidget(
            self.search_input,
            1
        )

        self.estimated_filter = QComboBox()

        for label, key in [
            ("All masses", "all"),
            ("Estimated only", "yes"),
            ("Not marked estimated", "no"),
            (
                "Unknown estimation status",
                "unknown"
            )
        ]:

            self.estimated_filter.addItem(
                label,
                key
            )

        search_layout.addWidget(
            self.estimated_filter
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

        layout.addLayout(
            search_layout
        )

        # ==================================
        # High-performance table model
        # ==================================

        self.model = AMETableModel(
            parent=self
        )

        # No QSortFilterProxyModel required.

        self.table = QTableView()

        self.table.setModel(
            self.model
        )

        self.table.setAlternatingRowColors(
            True
        )

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )

        self.table.setWordWrap(False)

        # ==================================
        # Fixed initial column widths
        # ==================================

        header = (
            self.table.horizontalHeader()
        )

        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )

        header.setStretchLastSection(
            True
        )

        column_widths = [
            95,
            85,
            60,
            60,
            60,
            185,
            150,
            150,
            170,
            140
        ]

        for column, width in enumerate(
            column_widths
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

        # Configure initial sorting before
        # inserting any scientific data.

        header.setSortIndicator(
            4,
            Qt.SortOrder.AscendingOrder
        )

        self.table.setSortingEnabled(
            True
        )

        layout.addWidget(
            self.table,
            1
        )

        # ==================================
        # Data actions
        # ==================================

        actions = QHBoxLayout()

        self.copy_button = QPushButton(
            "Copy selected rows"
        )

        self.copy_button.clicked.connect(
            self.copy_selected
        )

        actions.addWidget(
            self.copy_button
        )

        self.export_button = QPushButton(
            "Export filtered data to CSV"
        )

        self.export_button.clicked.connect(
            self.export_csv
        )

        actions.addWidget(
            self.export_button
        )

        self.reload_button = QPushButton(
            "Reload database"
        )

        self.reload_button.clicked.connect(
            self.reload_database
        )

        actions.addWidget(
            self.reload_button
        )

        actions.addStretch()

        layout.addLayout(actions)

        # ==================================
        # Status information
        # ==================================

        self.status_label = QLabel(
            "No database entries loaded."
        )

        self.status_label.setWordWrap(
            True
        )

        layout.addWidget(
            self.status_label
        )

        # ==================================
        # Debounced text searching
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

        self.search_field.currentIndexChanged.connect(
            self.apply_filters
        )

        self.estimated_filter.currentIndexChanged.connect(
            self.apply_filters
        )

    # ======================================
    # Lazy database loading
    # ======================================

    def showEvent(self, event):

        super().showEvent(event)

        if not self.loaded:

            self.load_database()

    # ======================================
    # Retrieve atomic data from SQLite
    # ======================================

    def load_database(self):

        start_time = time.perf_counter()

        self.reload_button.setEnabled(False)

        try:

            self.filter_timer.stop()

            database_start = (
                time.perf_counter()
            )

            df = self.storage.load_ame(
                self.version
            )

            database_seconds = (
                time.perf_counter()
                - database_start
            )

            if df.empty:

                raise ValueError(
                    "Atomic mass table is empty."
                )

            required_columns = {
                "isotope",
                "element",
                "mass_number",
                "proton_number",
                "neutron_number",
                "mass_u",
                "uncertainty_u",
                "mass_estimated",
                "ame_version"
            }

            missing_columns = (
                required_columns
                - set(df.columns)
            )

            if missing_columns:

                raise ValueError(
                    "Missing AME columns: "
                    + ", ".join(
                        sorted(missing_columns)
                    )
                )

            if not df["ame_version"].eq(
                self.version
            ).all():

                raise ValueError(
                    "Unexpected AME version "
                    "in database."
                )

            # ------------------------------
            # Prepare model filters
            # ------------------------------

            self.model.search_text = (
                self.search_input.text()
                .strip()
                .lower()
            )

            self.model.search_field = (
                self.search_field.currentData()
            )

            self.model.estimated_filter = (
                self.estimated_filter.currentData()
            )

            # ------------------------------
            # Prepare vectorised model
            # ------------------------------

            model_start = time.perf_counter()

            self.model.set_dataframe(
                df
            )

            model_seconds = (
                time.perf_counter()
                - model_start
            )

            self.df = df

            self.loaded = True

            self.update_status()

            # ------------------------------
            # Database statistics
            # ------------------------------

            estimated = int(
                df["mass_estimated"]
                .fillna(False)
                .sum()
            )

            unknown = int(
                df["mass_estimated"]
                .isna()
                .sum()
            )

            total_seconds = (
                time.perf_counter()
                - start_time
            )

            self.database_info.setText(
                f"Source: SQLite | "
                f"{len(df):,} atomic mass entries | "
                f"{estimated:,} estimated | "
                f"{unknown:,} unknown estimation status | "
                f"Loaded in {total_seconds:.3f} s"
            )

            # ------------------------------
            # Performance diagnostics
            # ------------------------------

            print(
                f"\nAME{self.version} VIEWER"
            )

            print("=" * 60)

            print(
                "Atomic mass entries:",
                f"{len(df):,}"
            )

            print(
                "SQLite retrieval:",
                f"{database_seconds:.4f} s"
            )

            print(
                "Model preparation:",
                f"{model_seconds:.4f} s"
            )

            print(
                "Total viewer loading:",
                f"{total_seconds:.4f} s"
            )

        except Exception as error:

            self.loaded = False

            self.database_info.setText(
                "Unable to load atomic mass database."
            )

            QMessageBox.critical(
                self,
                "AME database error",
                str(error)
            )

        finally:

            self.reload_button.setEnabled(
                True
            )

    # ======================================
    # Reload database
    # ======================================

    def reload_database(self):

        self.load_database()

    # ======================================
    # Schedule text filtering
    # ======================================

    def schedule_filter(self, *args):

        self.filter_timer.start()

    # ======================================
    # Apply vectorised filters
    # ======================================

    def apply_filters(self, *args):

        self.filter_timer.stop()

        if not self.loaded:

            return

        self.model.set_search(
            text=self.search_input.text(),

            field=self.search_field.currentData(),

            estimated=(
                self.estimated_filter.currentData()
            )
        )

        self.update_status()

        print(
            f"AME{self.version} filter: "
            f"{self.model.rowCount():,} rows | "
            f"{self.model.last_filter_seconds:.4f} s"
        )

    # ======================================
    # Reset filters
    # ======================================

    def reset_filters(self):

        fields = [
            self.search_input,
            self.search_field,
            self.estimated_filter
        ]

        previous_states = [
            field.blockSignals(True)
            for field in fields
        ]

        try:

            self.search_input.clear()

            self.search_field.setCurrentIndex(
                0
            )

            self.estimated_filter.setCurrentIndex(
                0
            )

        finally:

            for field, previous in zip(
                fields,
                previous_states
            ):

                field.blockSignals(
                    previous
                )

        self.apply_filters()

    # ======================================
    # Update visible row count
    # ======================================

    def update_status(self):

        visible = self.model.rowCount()

        total = len(
            self.model.df
        )

        self.status_label.setText(
            f"Showing {visible:,} of "
            f"{total:,} atomic mass entries"
        )

    # ======================================
    # Retrieve filtered rows
    # ======================================

    def get_filtered_dataframe(self):

        # Apply any pending search before export.

        if self.filter_timer.isActive():

            self.apply_filters()

        return (
            self.model.get_filtered_dataframe()
        )

    # ======================================
    # Copy selected rows
    # ======================================

    def copy_selected(self):

        selected = (
            self.table.selectionModel()
            .selectedRows()
        )

        if not selected:

            self.status_label.setText(
                "Select one or more rows to copy."
            )

            return

        selected = sorted(
            selected,
            key=lambda index: index.row()
        )

        header = "\t".join(
            label
            for _, label in self.model.COLUMNS
        )

        lines = [header]

        for index in selected:

            source_row = int(
                self.model.visible_rows[
                    index.row()
                ]
            )

            values = [
                str(
                    column[source_row]
                )
                for column in (
                    self.model.display_arrays
                )
            ]

            lines.append(
                "\t".join(values)
            )

        text = "\n".join(lines)

        QApplication.clipboard().setText(
            text
        )

        self.status_label.setText(
            f"Copied {len(selected):,} rows "
            "to clipboard."
        )

    # ======================================
    # Export filtered data
    # ======================================

    def export_csv(self):

        df = self.get_filtered_dataframe()

        if df.empty:

            QMessageBox.information(
                self,
                "CSV export",
                "No matching entries to export."
            )

            return

        default_path = (
            self.storage.database_path.parent
            / f"AME{self.version}_filtered.csv"
        )

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export AME data",
            str(default_path),
            "CSV files (*.csv)"
        )

        if not filename:

            return

        path = Path(filename)

        if path.suffix.lower() != ".csv":

            path = path.with_suffix(
                ".csv"
            )

        columns = [
            key for key, _ in self.model.COLUMNS
        ]

        try:

            export_data = df[columns].copy()

            export_data["ame_version"] = (
                self.version
            )

            export_data.to_csv(
                path,
                index=False
            )

            self.status_label.setText(
                f"Exported {len(export_data):,} "
                f"entries to {path.name}"
            )

        except Exception as error:

            QMessageBox.critical(
                self,
                "CSV export error",
                str(error)
            )


# ==========================================
# Scientific and performance self-test
# ==========================================

def test_ame_model(storage):

    print("AME MODEL SELF-TEST")
    print("=" * 60)

    start_time = time.perf_counter()

    df = storage.load_ame(2026)

    model = AMETableModel()

    model.set_dataframe(df)

    if model.rowCount() != 3723:

        raise AssertionError(
            "Unexpected AME2026 row count."
        )

    print(
        "Initial model:",
        f"{model.rowCount():,} rows | "
        f"{model.last_prepare_seconds:.4f} s"
    )

    # ==================================
    # Isotope search
    # ==================================

    for query in (
        "85Rb",
        "Rb-85",
        "Rb85"
    ):

        model.set_search(
            query,
            field="all"
        )

        result = (
            model.get_filtered_dataframe()
        )

        if len(result) != 1:

            raise AssertionError(
                f"Unexpected result for {query}."
            )

        if result.iloc[0]["isotope"] != "85Rb":

            raise AssertionError(
                "Incorrect isotope returned."
            )

        print(
            f"Search {query}: PASS | "
            f"{model.last_filter_seconds:.4f} s"
        )

    # ==================================
    # Estimated mass filters
    # ==================================

    model.set_search(
        "",
        estimated="yes"
    )

    if model.rowCount() != 1036:

        raise AssertionError(
            "Incorrect estimated mass count."
        )

    print(
        "Estimated masses: PASS | "
        "1,036 entries"
    )

    model.set_search(
        "",
        estimated="no"
    )

    if model.rowCount() != 2687:

        raise AssertionError(
            "Incorrect non-estimated mass count."
        )

    print(
        "Not marked estimated: PASS | "
        "2,687 entries"
    )

    model.set_search(
        "",
        estimated="unknown"
    )

    if model.rowCount() != 0:

        raise AssertionError(
            "Unexpected unknown estimation status."
        )

    print(
        "Unknown estimation status: PASS | "
        "0 entries"
    )

    # ==================================
    # Numerical field searches
    # ==================================

    search_tests = [
        ("mass_number", "133", 133),
        ("proton_number", "55", 55),
        ("neutron_number", "82", 82)
    ]

    for field, query, value in search_tests:

        model.set_search(
            query,
            field=field
        )

        actual = (
            model.get_filtered_dataframe()
        )

        expected = df[
            df[field] == value
        ]

        if set(actual["isotope"]) != set(
            expected["isotope"]
        ):

            raise AssertionError(
                f"Incorrect filter: {field}"
            )

        print(
            f"{field} search: PASS | "
            f"{len(actual):,} entries"
        )

    # ==================================
    # Element search
    # ==================================

    model.set_search(
        "Cs",
        field="element"
    )

    actual = model.get_filtered_dataframe()

    expected = df[
        df["element"] == "Cs"
    ]

    if set(actual["isotope"]) != set(
        expected["isotope"]
    ):

        raise AssertionError(
            "Incorrect element search."
        )

    print(
        "Element search: PASS"
    )

    # ==================================
    # Exact mass preservation
    # ==================================

    model.set_search("")

    restored = (
        model.get_filtered_dataframe()
        .sort_values("isotope")
        .reset_index(drop=True)
    )

    original = (
        df.sort_values("isotope")
        .reset_index(drop=True)
    )

    np.testing.assert_array_equal(
        original["mass_u"].to_numpy(),
        restored["mass_u"].to_numpy()
    )

    np.testing.assert_array_equal(
        original["uncertainty_u"].to_numpy(),
        restored["uncertainty_u"].to_numpy()
    )

    print(
        "Atomic masses and uncertainties: "
        "EXACT MATCH"
    )

    # ==================================
    # Numerical sorting
    # ==================================

    numerical_columns = [
        (2, "proton_number"),
        (3, "neutron_number"),
        (4, "mass_number"),
        (5, "mass_u"),
        (6, "uncertainty_u"),
        (7, "uncertainty_keV"),
        (8, "relative_uncertainty")
    ]

    for column, key in numerical_columns:

        for order in (
            Qt.SortOrder.AscendingOrder,
            Qt.SortOrder.DescendingOrder
        ):

            model.sort(
                column,
                order
            )

            result = (
                model.get_filtered_dataframe()
            )

            values = (
                result[key]
                .dropna()
                .to_numpy(dtype=float)
            )

            difference = np.diff(
                values
            )

            if order == (
                Qt.SortOrder.AscendingOrder
            ):

                valid = (
                    difference >= 0
                ).all()

            else:

                valid = (
                    difference <= 0
                ).all()

            if not valid:

                raise AssertionError(
                    f"Incorrect numerical "
                    f"sorting: {key}"
                )

    print(
        "Numerical sorting: PASS"
    )

    elapsed = (
        time.perf_counter() - start_time
    )

    print(
        "\nAll AME model self-tests passed."
    )

    print(
        "Complete self-test time:",
        f"{elapsed:.4f} s"
    )


# ==========================================
# Independent AME viewer test
# ==========================================

if __name__ == "__main__":

    app = QApplication(sys.argv)

    project_dir = (
        Path(__file__).resolve().parents[1]
    )

    database_path = (
        project_dir
        / "data"
        / "mrtof.sqlite"
    )

    storage = DatabaseStorage(
        database_path
    )

    excel_files = list(
        database_path.parent.glob(
            "2025*.xlsm"
        )
    )

    if (
        len(excel_files) != 1

        or not storage.is_current(
            excel_files[0]
        )
    ):

        QMessageBox.critical(
            None,
            "Database unavailable",
            "The database is missing or outdated.\n\n"
            "Run core/database_storage.py first."
        )

        sys.exit(1)

    # Run scientific validation before
    # displaying the test window.

    test_ame_model(storage)

    tabs = QTabWidget()

    tabs.setWindowTitle(
        "MR-ToF — Optimised AME Database Viewer Test"
    )

    for version in (
        2026,
        2020,
        2016,
        2013,
        2003
    ):

        tab = AMETab(
            version=version,
            storage=storage
        )

        tabs.addTab(
            tab,
            f"AME{version}"
        )

    tabs.resize(
        1400,
        800
    )

    tabs.show()

    sys.exit(app.exec())
