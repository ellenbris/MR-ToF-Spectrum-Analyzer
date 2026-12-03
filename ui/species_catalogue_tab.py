from pathlib import Path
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
    QMessageBox
)

from core.persistent_species import (
    PersistentSpeciesDatabase
)


# ==========================================
# High-performance species table model
# ==========================================

class SpeciesTableModel(QAbstractTableModel):

    COLUMNS = [
        ("species", "Species"),
        ("composition", "Composition"),
        ("kind", "Type"),
        ("mass_number", "A"),
        ("charge", "Charge"),
        ("mass_u", "Mass (u)"),
        ("mq", "m/q (u/e)"),
        ("uncertainty_keV", "Uncertainty (keV)"),
        ("mass_estimated", "Estimated"),
        ("mass_change_keV", "Mass change (keV)"),
        ("usable", "Usable"),
        ("validation_status", "Validation"),
        ("excel_row", "Excel row")
    ]

    NUMERIC_COLUMNS = {
        "mass_number",
        "charge",
        "mass_u",
        "mq",
        "uncertainty_keV",
        "mass_change_keV",
        "excel_row"
    }

    INTEGER_COLUMNS = {
        "mass_number",
        "charge",
        "excel_row"
    }

    BOOLEAN_COLUMNS = {
        "mass_estimated",
        "usable"
    }

    def __init__(self, parent=None):

        super().__init__(parent)

        self.df = pd.DataFrame()

        self.display_arrays = []
        self.sort_arrays = {}
        self.search_arrays = {}

        self.visible_rows = np.empty(
            0,
            dtype=np.int64
        )

        self.filter_mask = np.empty(
            0,
            dtype=bool
        )

        self.estimated_codes = np.empty(
            0,
            dtype=np.int8
        )

        self.usable_mask = np.empty(
            0,
            dtype=bool
        )

        self.sort_column = 3

        self.sort_order = (
            Qt.SortOrder.AscendingOrder
        )

        self.search_text = ""
        self.search_field = "all"
        self.kind_filter = "all"
        self.charge_filter = "all"
        self.estimated_filter = "all"
        self.usable_filter = "usable"

        self.last_prepare_seconds = 0.0
        self.last_filter_seconds = 0.0
        self.last_sort_seconds = 0.0

    # ======================================
    # Format individual cell values
    # ======================================

    @classmethod
    def format_value(cls, key, value):

        if pd.isna(value):

            if key == "mass_estimated":

                return "Unknown"

            return ""

        if key in cls.BOOLEAN_COLUMNS:

            return (
                "Yes" if bool(value) else "No"
            )

        if key in cls.INTEGER_COLUMNS:

            return str(int(value))

        if key in ("mass_u", "mq"):

            return f"{float(value):.12f}"

        if key == "uncertainty_keV":

            return f"{float(value):.8g}"

        if key == "mass_change_keV":

            return f"{float(value):+.8g}"

        return str(value)

    # ======================================
    # Prepare table data
    # ======================================

    def set_dataframe(self, dataframe):

        start = time.perf_counter()

        required_columns = {
            key for key, _ in self.COLUMNS
        }

        missing = (
            required_columns
            - set(dataframe.columns)
        )

        if missing:

            raise ValueError(
                "Missing species catalogue columns: "
                + ", ".join(sorted(missing))
            )

        df = dataframe.reset_index(
            drop=True
        ).copy()

        if df["excel_row"].duplicated().any():

            raise ValueError(
                "Duplicate catalogue identifiers."
            )

        display_arrays = []
        sort_arrays = {}
        search_arrays = {}

        # ----------------------------------
        # Prepare display and sorting arrays
        # ----------------------------------

        for key, _ in self.COLUMNS:

            values = df[key].to_numpy()

            formatted = [
                self.format_value(key, value)
                for value in values
            ]

            display_arrays.append(
                np.asarray(
                    formatted,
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

            elif key in self.BOOLEAN_COLUMNS:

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
                        str(value).casefold()
                        if not pd.isna(value)
                        else ""
                        for value in values
                    ],
                    dtype=str
                )

        # ----------------------------------
        # Prepare searchable text
        # ----------------------------------

        for key in (
            "species",
            "composition",
            "kind",
            "validation_status"
        ):

            search_arrays[key] = np.asarray(
                [
                    str(value).casefold()
                    if not pd.isna(value)
                    else ""

                    for value in df[key].to_numpy()
                ],
                dtype=str
            )

        estimated_codes = (
            sort_arrays["mass_estimated"]
        )

        usable_mask = (
            df["usable"]
            .fillna(False)
            .to_numpy(dtype=bool)
        )

        # ----------------------------------
        # Install prepared arrays
        # ----------------------------------

        self.beginResetModel()

        self.df = df
        self.display_arrays = display_arrays
        self.sort_arrays = sort_arrays
        self.search_arrays = search_arrays

        self.estimated_codes = estimated_codes
        self.usable_mask = usable_mask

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
    # Literal substring matching
    # ======================================

    @staticmethod
    def contains(values, query):

        return np.char.find(
            values,
            query
        ) >= 0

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
        # Usable and excluded species
        # ----------------------------------

        if self.usable_filter == "usable":

            mask &= self.usable_mask

        elif self.usable_filter == "excluded":

            mask &= ~self.usable_mask

        # ----------------------------------
        # Atomic / molecular / isomer filter
        # ----------------------------------

        if self.kind_filter != "all":

            mask &= (
                self.search_arrays["kind"]
                == self.kind_filter
            )

        # ----------------------------------
        # Charge state
        # ----------------------------------

        charges = self.sort_arrays["charge"]

        if self.charge_filter == "single":

            mask &= charges == 1

        elif self.charge_filter == "multiple":

            mask &= charges > 1

        # ----------------------------------
        # Estimated mass status
        # ----------------------------------

        if self.estimated_filter == "yes":

            mask &= self.estimated_codes == 1

        elif self.estimated_filter == "no":

            mask &= self.estimated_codes == 0

        elif self.estimated_filter == "unknown":

            mask &= self.estimated_codes == 2

        # ----------------------------------
        # Text and numerical searching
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
            "composition",
            "validation_status"
        ):

            mask &= self.contains(
                self.search_arrays[
                    self.search_field
                ],
                query
            )

        else:

            # General search includes species
            # names, compositions and nominal A.

            match = (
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

                match |= (
                    self.sort_arrays["mass_number"]
                    == number
                )

            except ValueError:

                pass

            mask &= match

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

            # Missing numerical values stay
            # at the bottom in either direction.

            if missing.any():

                sorted_rows = np.concatenate(
                    [
                        sorted_rows,
                        rows[missing]
                    ]
                )

            return sorted_rows

        order = np.argsort(
            values,
            kind="stable"
        )

        if descending:

            order = order[::-1]

        return rows[order]

    # ======================================
    # Update filters
    # ======================================

    def set_filters(
        self,
        text="",
        field="all",
        kind="all",
        charge="all",
        estimated="all",
        usable="usable"
    ):

        start = time.perf_counter()

        self.search_text = (
            text.strip().casefold()
        )

        self.search_field = field
        self.kind_filter = kind
        self.charge_filter = charge
        self.estimated_filter = estimated
        self.usable_filter = usable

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
    # Sort by selected column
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

        print(
            f"Species sort: "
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

        return len(self.visible_rows)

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

        if role != Qt.ItemDataRole.DisplayRole:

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

        row = index.row()
        column = index.column()

        if not (
            0 <= row < len(self.visible_rows)
            and 0 <= column < len(self.COLUMNS)
        ):

            return None

        source_row = int(
            self.visible_rows[row]
        )

        key = self.COLUMNS[column][0]

        if role == Qt.ItemDataRole.DisplayRole:

            return self.display_arrays[
                column
            ][source_row]

        if role == Qt.ItemDataRole.TextAlignmentRole:

            if key in self.NUMERIC_COLUMNS:

                return (
                    Qt.AlignmentFlag.AlignRight
                    | Qt.AlignmentFlag.AlignVCenter
                )

            return (
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
            )

        if role == Qt.ItemDataRole.ToolTipRole:

            if key == "mass_change_keV":

                return (
                    "Current AME-derived mass minus "
                    "the original Excel catalogue mass, "
                    "expressed in keV."
                )

            if key == "mass_estimated":

                code = self.estimated_codes[
                    source_row
                ]

                if code == 2:

                    return (
                        "Estimation status unavailable "
                        "for one or more constituents."
                    )

                if code == 1:

                    return (
                        "At least one constituent mass "
                        "is marked as estimated."
                    )

                return (
                    "No constituent mass is "
                    "marked as estimated."
                )

            return self.display_arrays[
                column
            ][source_row]

        return None

    # ======================================
    # Retrieve exact underlying data
    # ======================================

    def get_filtered_dataframe(self):

        return self.df.iloc[
            self.visible_rows
        ].copy()

    def get_record(self, visible_row):

        if not (
            0 <= visible_row
            < len(self.visible_rows)
        ):

            return None

        source_row = int(
            self.visible_rows[visible_row]
        )

        return self.df.iloc[
            source_row
        ].to_dict()


# ==========================================
# Full species catalogue viewer
# ==========================================

class SpeciesCatalogueTab(QWidget):

    FILTER_DELAY_MS = 150

    def __init__(
        self,
        database=None,
        parent=None
    ):

        super().__init__(parent)

        self.database = database

        self.loaded = False
        self.loading = False
        self.active_ame = None

        layout = QVBoxLayout(self)

        # ==================================
        # Heading
        # ==================================

        heading = QLabel(
            "Atomic and Molecular Species Catalogue"
        )

        font = heading.font()

        font.setPointSize(
            font.pointSize() + 3
        )

        font.setBold(True)

        heading.setFont(font)

        layout.addWidget(heading)

        # ==================================
        # AME selection
        # ==================================

        ame_layout = QHBoxLayout()

        ame_layout.addWidget(
            QLabel("Mass evaluation:")
        )

        self.ame_version = QComboBox()

        for version in (
            2026, 2020, 2016, 2013, 2003
        ):

            self.ame_version.addItem(
                f"AME{version}",
                version
            )

        ame_layout.addWidget(
            self.ame_version
        )

        self.reload_button = QPushButton(
            "Reload catalogue"
        )

        self.reload_button.clicked.connect(
            self.load_catalogue
        )

        ame_layout.addWidget(
            self.reload_button
        )

        ame_layout.addStretch()

        layout.addLayout(ame_layout)

        self.database_info = QLabel(
            "Catalogue not yet loaded."
        )

        self.database_info.setWordWrap(True)

        layout.addWidget(
            self.database_info
        )

        # ==================================
        # Search controls
        # ==================================

        search_layout = QHBoxLayout()

        self.search_field = self.create_combo(
            [
                ("All", "all"),
                ("Species name", "species"),
                ("Composition", "composition"),
                ("Mass number (A)", "mass_number"),
                ("Excel row", "excel_row"),
                (
                    "Validation status",
                    "validation_status"
                )
            ]
        )

        search_layout.addWidget(
            self.search_field
        )

        self.search_input = QLineEdit()

        self.search_input.setPlaceholderText(
            "Examples: Rb, RbFF, 127, 19F"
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

        self.usable_filter = self.create_combo(
            [
                ("Usable species", "usable"),
                ("Excluded species", "excluded"),
                ("All catalogue records", "all")
            ]
        )

        filter_layout.addWidget(
            self.usable_filter
        )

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

        filter_layout.addStretch()

        layout.addLayout(
            filter_layout
        )

        # ==================================
        # Catalogue table
        # ==================================

        self.model = SpeciesTableModel(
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
            120,   # Species
            220,   # Composition
            85,    # Type
            55,    # A
            65,    # Charge
            165,   # Mass
            165,   # m/q
            145,   # Uncertainty
            100,   # Estimated
            155,   # Mass change
            75,    # Usable
            220,   # Validation
            90     # Excel row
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
            3,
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
        # Selected species details
        # ==================================

        self.details_label = QLabel(
            "Select a species to inspect its details."
        )

        self.details_label.setWordWrap(True)

        self.details_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        layout.addWidget(
            self.details_label
        )

        self.table.selectionModel().selectionChanged.connect(
            self.update_selected_details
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

        actions.addStretch()

        layout.addLayout(actions)

        self.status_label = QLabel(
            "No species loaded."
        )

        self.status_label.setWordWrap(True)

        layout.addWidget(
            self.status_label
        )

        # ==================================
        # Debounced searching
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
            self.usable_filter,
            self.kind_filter,
            self.charge_filter,
            self.estimated_filter
        ):

            combo.currentIndexChanged.connect(
                self.apply_filters
            )

        self.ame_version.currentIndexChanged.connect(
            self.load_catalogue
        )

    # ======================================
    # Create a filter combo box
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
    # Lazy initial loading
    # ======================================

    def showEvent(self, event):

        super().showEvent(event)

        if not self.loaded and not self.loading:

            self.load_catalogue()

    # ======================================
    # Initialise database connection
    # ======================================

    def initialise_database(self):

        if self.database is not None:

            return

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

        self.database = (
            PersistentSpeciesDatabase(
                excel_files[0]
            )
        )

    # ======================================
    # Load full species catalogue
    # ======================================

    def load_catalogue(self, *args):

        if self.loading:

            return

        start = time.perf_counter()

        self.loading = True
        self.loaded = False

        self.filter_timer.stop()

        self.reload_button.setEnabled(False)
        self.ame_version.setEnabled(False)

        self.copy_button.setEnabled(False)
        self.export_button.setEnabled(False)

        version = int(
            self.ame_version.currentData()
        )

        try:

            self.initialise_database()

            # ------------------------------
            # Retrieve database records
            # ------------------------------

            database_start = time.perf_counter()

            usable_species = self.database.load(
                version
            )

            # The raw catalogue contains both
            # usable and excluded records.

            raw = self.database.raw

            if raw is None or raw.empty:

                raise ValueError(
                    "Full species catalogue unavailable."
                )

            if not raw["ame_version"].eq(
                version
            ).all():

                raise ValueError(
                    "Unexpected AME version in catalogue."
                )

            database_seconds = (
                time.perf_counter()
                - database_start
            )

            usable_count = int(
                raw["usable"]
                .fillna(False)
                .sum()
            )

            if usable_count != len(usable_species):

                raise ValueError(
                    "Usable species count mismatch."
                )

            # ------------------------------
            # Prepare active filter settings
            # ------------------------------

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

            self.model.usable_filter = (
                self.usable_filter.currentData()
            )

            # ------------------------------
            # Prepare table
            # ------------------------------

            model_start = time.perf_counter()

            self.model.set_dataframe(
                raw
            )

            model_seconds = (
                time.perf_counter()
                - model_start
            )

            self.active_ame = version
            self.loaded = True

            self.details_label.setText(
                "Select a species to inspect its details."
            )

            self.update_status()

            # ------------------------------
            # Catalogue statistics
            # ------------------------------

            total_count = len(raw)

            excluded_count = (
                total_count - usable_count
            )

            elapsed = (
                time.perf_counter() - start
            )

            self.database_info.setText(
                f"AME{version} | "
                f"{total_count:,} total records | "
                f"{usable_count:,} usable | "
                f"{excluded_count:,} excluded | "
                f"Source: "
                f"{self.database.last_load_source} | "
                f"Loaded in {elapsed:.3f} s"
            )

            print(
                f"\nSPECIES CATALOGUE AME{version}"
            )

            print("=" * 65)

            print(
                "Total records:",
                f"{total_count:,}"
            )

            print(
                "Usable species:",
                f"{usable_count:,}"
            )

            print(
                "Excluded records:",
                f"{excluded_count:,}"
            )

            print(
                "Database retrieval:",
                f"{database_seconds:.4f} s"
            )

            print(
                "Model preparation:",
                f"{model_seconds:.4f} s"
            )

            print(
                "Total catalogue loading:",
                f"{elapsed:.4f} s"
            )

        except Exception as error:

            self.loaded = False
            self.active_ame = None

            # Clear the visible model to avoid
            # displaying a previous AME as current.

            self.model.beginResetModel()

            self.model.df = pd.DataFrame()

            self.model.visible_rows = np.empty(
                0,
                dtype=np.int64
            )

            self.model.filter_mask = np.empty(
                0,
                dtype=bool
            )

            self.model.endResetModel()

            self.database_info.setText(
                f"Unable to load AME{version} catalogue."
            )

            self.details_label.setText(
                "No species available."
            )

            self.status_label.setText(
                "Catalogue loading failed."
            )

            QMessageBox.critical(
                self,
                "Catalogue error",
                str(error)
            )

        finally:

            self.loading = False

            self.reload_button.setEnabled(True)
            self.ame_version.setEnabled(True)

            self.copy_button.setEnabled(
                self.loaded
            )

            self.export_button.setEnabled(
                self.loaded
            )

    # ======================================
    # Schedule filtering
    # ======================================

    def schedule_filter(self, *args):

        self.filter_timer.start()

    # ======================================
    # Apply current filters
    # ======================================

    def apply_filters(self, *args):

        self.filter_timer.stop()

        if not self.loaded:

            return

        self.model.set_filters(
            text=self.search_input.text(),

            field=self.search_field.currentData(),

            kind=self.kind_filter.currentData(),

            charge=self.charge_filter.currentData(),

            estimated=(
                self.estimated_filter.currentData()
            ),

            usable=self.usable_filter.currentData()
        )

        self.update_status()

        self.details_label.setText(
            "Select a species to inspect its details."
        )

        print(
            f"Species filter AME{self.active_ame}: "
            f"{self.model.rowCount():,} rows | "
            f"{self.model.last_filter_seconds:.4f} s"
        )

    # ======================================
    # Reset all filters
    # ======================================

    def reset_filters(self):

        widgets = [
            self.search_input,
            self.search_field,
            self.usable_filter,
            self.kind_filter,
            self.charge_filter,
            self.estimated_filter
        ]

        previous_states = [
            widget.blockSignals(True)
            for widget in widgets
        ]

        try:

            self.search_input.clear()

            for combo in widgets[1:]:

                combo.setCurrentIndex(0)

        finally:

            for widget, state in zip(
                widgets,
                previous_states
            ):

                widget.blockSignals(state)

        self.apply_filters()

    # ======================================
    # Update row count
    # ======================================

    def update_status(self):

        self.status_label.setText(
            f"Showing {self.model.rowCount():,} "
            f"of {len(self.model.df):,} "
            "catalogue records"
        )

    # ======================================
    # Format numerical details
    # ======================================

    @staticmethod
    def format_number(value, decimals=12):

        if pd.isna(value):

            return "Unavailable"

        return f"{float(value):.{decimals}f}"

    # ======================================
    # Display selected species information
    # ======================================

    def update_selected_details(self, *args):

        if not self.loaded:

            return

        selected = (
            self.table.selectionModel()
            .selectedRows()
        )

        if not selected:

            self.details_label.setText(
                "Select a species to inspect its details."
            )

            return

        if len(selected) > 1:

            self.details_label.setText(
                f"{len(selected):,} species selected."
            )

            return

        record = self.model.get_record(
            selected[0].row()
        )

        if record is None:

            return

        name = record["species"]

        composition = record.get(
            "composition",
            ""
        )

        mass = self.format_number(
            record.get("mass_u", np.nan)
        )

        original_mass = self.format_number(
            record.get("original_mass_u", np.nan)
        )

        mq = self.format_number(
            record.get("mq", np.nan)
        )

        uncertainty = self.format_number(
            record.get("uncertainty_keV", np.nan),
            decimals=8
        )

        mass_change = self.format_number(
            record.get("mass_change_keV", np.nan),
            decimals=8
        )

        estimated = self.model.format_value(
            "mass_estimated",
            record.get("mass_estimated", pd.NA)
        )

        validation = record.get(
            "validation_status",
            ""
        )

        missing_isotopes = record.get(
            "missing_isotopes",
            ""
        )

        text = (
            f"{name} ({int(record['charge'])}+) | "
            f"Composition: {composition} | "
            f"AME{self.active_ame}\n"

            f"Mass: {mass} u | "
            f"Original Excel mass: {original_mass} u | "
            f"m/q: {mq} u/e\n"

            f"Uncertainty: {uncertainty} keV | "
            f"Mass change: {mass_change} keV | "
            f"Estimated: {estimated}\n"

            f"Validation: {validation} | "
            f"Excel row: {record['excel_row']}"
        )

        if (
            missing_isotopes is not None
            and str(missing_isotopes)
            not in ("", "nan", "<NA>", "None")
        ):

            text += (
                f"\nMissing isotopes: "
                f"{missing_isotopes}"
            )

        self.details_label.setText(text)

    # ======================================
    # Copy selected rows to clipboard
    # ======================================

    def copy_selected(self):

        if not self.loaded:

            return

        selected = (
            self.table.selectionModel()
            .selectedRows()
        )

        if not selected:

            self.status_label.setText(
                "Select one or more species first."
            )

            return

        selected = sorted(
            selected,
            key=lambda index: index.row()
        )

        lines = [
            "\t".join(
                label
                for _, label in self.model.COLUMNS
            )
        ]

        for index in selected:

            source_row = int(
                self.model.visible_rows[
                    index.row()
                ]
            )

            values = [
                str(column[source_row])

                for column in
                self.model.display_arrays
            ]

            lines.append(
                "\t".join(values)
            )

        QApplication.clipboard().setText(
            "\n".join(lines)
        )

        self.status_label.setText(
            f"Copied {len(selected):,} species "
            "to clipboard."
        )

    # ======================================
    # Export filtered scientific data
    # ======================================

    def export_csv(self):

        if not self.loaded:

            return

        if self.filter_timer.isActive():

            self.apply_filters()

        df = self.model.get_filtered_dataframe()

        if df.empty:

            QMessageBox.information(
                self,
                "CSV export",
                "No matching species to export."
            )

            return

        data_dir = (
            Path(__file__).resolve().parents[1]
            / "data"
        )

        default_path = (
            data_dir
            / f"species_AME{self.active_ame}_filtered.csv"
        )

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export filtered species",
            str(default_path),
            "CSV files (*.csv)"
        )

        if not filename:

            return

        path = Path(filename)

        if path.suffix.lower() != ".csv":

            path = path.with_suffix(".csv")

        try:

            # Export full underlying records,
            # including validation metadata.
            # Do not use rounded display strings.

            df.to_csv(
                path,
                index=False
            )

            self.status_label.setText(
                f"Exported {len(df):,} records "
                f"to {path.name}"
            )

        except Exception as error:

            QMessageBox.critical(
                self,
                "CSV export error",
                str(error)
            )


# ==========================================
# Scientific and performance self-tests
# ==========================================

def test_species_model(database):

    print("SPECIES CATALOGUE SELF-TEST")

    print("=" * 65)

    start = time.perf_counter()

    usable = database.load(2026)

    raw = database.raw.copy()

    model = SpeciesTableModel()

    model.set_dataframe(raw)

    if len(raw) != 23698:

        raise AssertionError(
            "Unexpected full catalogue count."
        )

    if model.rowCount() != 23176:

        raise AssertionError(
            "Unexpected usable species count."
        )

    print(
        "AME2026 usable species: "
        "23,176 | PASS"
    )

    print(
        "Model preparation:",
        f"{model.last_prepare_seconds:.4f} s"
    )

    # ======================================
    # Excluded species
    # ======================================

    model.set_filters(
        usable="excluded"
    )

    if model.rowCount() != 522:

        raise AssertionError(
            "Unexpected excluded species count."
        )

    print(
        "Excluded species: 522 | PASS"
    )

    # ======================================
    # Full catalogue
    # ======================================

    model.set_filters(
        usable="all"
    )

    if model.rowCount() != 23698:

        raise AssertionError(
            "Full catalogue filter failed."
        )

    print(
        "Full catalogue: 23,698 | PASS"
    )

    # ======================================
    # Exact scientific data preservation
    # ======================================

    restored = (
        model.get_filtered_dataframe()
        .sort_values("excel_row")
        .reset_index(drop=True)
    )

    original = (
        raw.sort_values("excel_row")
        .reset_index(drop=True)
    )

    pd.testing.assert_frame_equal(
        original,
        restored,
        check_exact=True,
        check_dtype=True
    )

    print(
        "Full scientific DataFrame: EXACT MATCH"
    )

    # ======================================
    # Reference species validation
    # ======================================

    for name in (
        "K-39",
        "Ni-58",
        "Rb-85",
        "Cs-133",
        "RbFF-127"
    ):

        model.set_filters(
            text=name,
            field="species"
        )

        actual = (
            model.get_filtered_dataframe()
        )

        actual = actual[
            (actual["species"] == name)
            & (actual["charge"] == 1)
        ]

        expected = usable[
            (usable["species"] == name)
            & (usable["charge"] == 1)
        ]

        if len(actual) != len(expected):

            raise AssertionError(
                f"Incorrect search result: {name}"
            )

        if len(actual) != 1:

            raise AssertionError(
                f"Unexpected reference count: {name}"
            )

        if (
            actual.iloc[0]["mq"]
            != expected.iloc[0]["mq"]
        ):

            raise AssertionError(
                f"Mass-to-charge mismatch: {name}"
            )

        print(
            f"{name:12s} | "
            f"m/q = {actual.iloc[0]['mq']:.12f} | "
            "PASS"
        )

    # ======================================
    # Nominal mass number search
    # ======================================

    model.set_filters(
        text="127",
        field="mass_number"
    )

    expected = usable[
        usable["mass_number"] == 127
    ]

    actual = (
        model.get_filtered_dataframe()
    )

    if set(actual["excel_row"]) != set(
        expected["excel_row"]
    ):

        raise AssertionError(
            "Nominal mass filter failed."
        )

    print(
        f"A=127 isobars: "
        f"{len(actual):,} | PASS"
    )

    # ======================================
    # Multiply charged species
    # ======================================

    model.set_filters(
        charge="multiple"
    )

    expected = usable[
        usable["charge"] > 1
    ]

    actual = (
        model.get_filtered_dataframe()
    )

    if set(actual["excel_row"]) != set(
        expected["excel_row"]
    ):

        raise AssertionError(
            "Multiply charged species filter failed."
        )

    print(
        f"Multiply charged species: "
        f"{len(actual):,} | PASS"
    )

    # ======================================
    # Species type filters
    # ======================================

    for kind in (
        "atom",
        "molecule",
        "isomer"
    ):

        model.set_filters(
            kind=kind
        )

        actual = (
            model.get_filtered_dataframe()
        )

        expected = usable[
            usable["kind"]
            .astype(str)
            .str.casefold()
            == kind
        ]

        if set(actual["excel_row"]) != set(
            expected["excel_row"]
        ):

            raise AssertionError(
                f"Incorrect species type: {kind}"
            )

        print(
            f"Species type {kind}: "
            f"{len(actual):,} | PASS"
        )

    # ======================================
    # Estimated mass status
    # ======================================

    model.set_filters(
        estimated="yes"
    )

    expected = usable[
        usable["mass_estimated"]
        .fillna(False)
    ]

    actual = (
        model.get_filtered_dataframe()
    )

    if set(actual["excel_row"]) != set(
        expected["excel_row"]
    ):

        raise AssertionError(
            "Estimated mass filter failed."
        )

    print(
        f"Estimated species: "
        f"{len(actual):,} | PASS"
    )

    model.set_filters(
        estimated="unknown"
    )

    expected = usable[
        usable["mass_estimated"].isna()
    ]

    actual = (
        model.get_filtered_dataframe()
    )

    if set(actual["excel_row"]) != set(
        expected["excel_row"]
    ):

        raise AssertionError(
            "Unknown estimation filter failed."
        )

    print(
        f"Unknown estimation status: "
        f"{len(actual):,} | PASS"
    )

    # ======================================
    # Numerical sorting validation
    # ======================================

    model.set_filters(
        usable="all"
    )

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

            result = (
                model.get_filtered_dataframe()
            )

            values = (
                result[key]
                .dropna()
                .to_numpy(dtype=float)
            )

            differences = np.diff(values)

            if order == (
                Qt.SortOrder.AscendingOrder
            ):

                valid = (
                    differences >= 0
                ).all()

            else:

                valid = (
                    differences <= 0
                ).all()

            if not valid:

                raise AssertionError(
                    f"Incorrect numerical sort: {key}"
                )

    print(
        "Numerical sorting: PASS"
    )

    # ======================================
    # AME switching validation
    # ======================================

    model.set_filters()

    database.load(2020)

    model.set_dataframe(
        database.raw
    )

    model.set_filters(
        text="Ni-58",
        field="species"
    )

    result = model.get_filtered_dataframe()

    result = result[
        (result["species"] == "Ni-58")
        & (result["charge"] == 1)
    ]

    if len(result) != 1:

        raise AssertionError(
            "AME2020 isotope search failed."
        )

    expected_mq = 57.934793070091

    if not np.isclose(
        float(result.iloc[0]["mq"]),
        expected_mq,
        rtol=0,
        atol=1e-12
    ):

        raise AssertionError(
            "Incorrect AME2020 Ni-58 m/q."
        )

    print(
        "AME switching: PASS"
    )

    elapsed = (
        time.perf_counter() - start
    )

    print(
        "\nAll species catalogue self-tests passed."
    )

    print(
        "Complete self-test:",
        f"{elapsed:.4f} s"
    )


# ==========================================
# Independent viewer test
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

    test_species_model(database)

    window = SpeciesCatalogueTab(
        database=database
    )

    window.setWindowTitle(
        "MR-ToF — Species Catalogue Test"
    )

    window.resize(
        1600,
        850
    )

    window.show()

    sys.exit(app.exec())
