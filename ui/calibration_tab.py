from pathlib import Path
import math
import time

import numpy as np
import pandas as pd

from PySide6.QtCore import (
    Signal,
    QSignalBlocker
)

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QSpinBox,
    QDoubleSpinBox,
    QPushButton,
    QLabel,
    QHBoxLayout,
    QMessageBox,
    QComboBox,
    QScrollArea,
    QFileDialog
)

from core.persistent_species import (
    PersistentSpeciesDatabase
)

from core.calibration import ToFCalibration
from core.species_predictor import predict_species

from core.configuration import (
    create_configuration,
    save_configuration,
    load_configuration,
    validate_configuration,
    SCHEMA_VERSION,
    ION_KEYS
)

from ui.ion_selector import (
    IonSelector,
    IonCatalogueCache
)


class CalibrationTab(QWidget):

    calibration_applied = Signal(object)

    def __init__(self):
        super().__init__()

        # ==================================
        # Scientific backend
        # ==================================

        self.database = None
        self.catalogue_cache = None
        self.catalogue = None

        self.calibration = None
        self.predictions = None
        self.selected_species = None
        self.active_ame = None

        self.catalogue_loading = False
        self.catalogue_loaded = False

        self.catalogue_seconds = 0.0

        # ==================================
        # Configuration state
        # ==================================

        self.configuration_path = None
        self.configuration_snapshot = None
        self.restoring_configuration = False

        # ==================================
        # Scrollable main layout
        # ==================================

        outer_layout = QVBoxLayout(self)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)

        content = QWidget()
        layout = QVBoxLayout(content)

        scroll_area.setWidget(content)

        outer_layout.addWidget(scroll_area)

        # ==================================
        # Configuration controls
        # ==================================

        config_layout = QHBoxLayout()

        self.save_calibration_button = QPushButton(
            "Save calibration"
        )

        self.load_calibration_button = QPushButton(
            "Load calibration"
        )

        self.save_calibration_button.setEnabled(
            False
        )

        self.save_calibration_button.clicked.connect(
            self.save_calibration_file
        )

        self.load_calibration_button.clicked.connect(
            self.load_calibration_file
        )

        config_layout.addWidget(
            self.save_calibration_button
        )

        config_layout.addWidget(
            self.load_calibration_button
        )

        config_layout.addStretch()

        layout.addLayout(config_layout)

        self.configuration_label = QLabel(
            "Configuration: Hg startup defaults"
        )

        self.configuration_label.setWordWrap(True)

        layout.addWidget(
            self.configuration_label
        )

        # ==================================
        # Atomic mass evaluation
        # ==================================

        ame_group = QGroupBox(
            "Atomic mass evaluation"
        )

        ame_form = QFormLayout(ame_group)

        self.ame_version = QComboBox()

        for version in (
            2026, 2020, 2016, 2013, 2003
        ):

            self.ame_version.addItem(
                f"AME{version}",
                version
            )

        # Hg default: AME2026

        self.ame_version.setCurrentIndex(
            self.ame_version.findData(2026)
        )

        ame_form.addRow(
            "Mass evaluation:",
            self.ame_version
        )

        self.ame_info = QLabel(
            "Select an AME evaluation and "
            "apply calibration."
        )

        self.ame_info.setWordWrap(True)

        ame_form.addRow(self.ame_info)

        self.database_info = QLabel(
            "Database: SQLite | Not yet loaded"
        )

        self.database_info.setWordWrap(True)

        ame_form.addRow(
            self.database_info
        )

        self.reload_catalogue_button = QPushButton(
            "Reload ion catalogue"
        )

        self.reload_catalogue_button.clicked.connect(
            self.load_catalogue
        )

        ame_form.addRow(
            self.reload_catalogue_button
        )

        layout.addWidget(ame_group)

        # ==================================
        # Experimental configuration
        # ==================================

        experiment_group = QGroupBox(
            "Experimental configuration"
        )

        experiment_form = QFormLayout(
            experiment_group
        )

        # Hg experiment defaults

        self.ioi = IonSelector(
            default_species="Cs-133"
        )

        self.revolutions = QSpinBox()

        self.revolutions.setRange(
            0, 100000
        )

        self.revolutions.setValue(2000)

        experiment_form.addRow(
            "Nuclide of interest:",
            self.ioi
        )

        self.ioi_info = QLabel("m/q: -")
        self.ioi_info.setWordWrap(True)

        experiment_form.addRow(
            self.ioi_info
        )

        experiment_form.addRow(
            "Requested revolutions:",
            self.revolutions
        )

        layout.addWidget(
            experiment_group
        )

        # ==================================
        # MR-ToF calibration
        # ==================================

        calibration_group = QGroupBox(
            "MR-ToF calibration"
        )

        calibration_form = QFormLayout(
            calibration_group
        )

        self.ref1 = IonSelector(
            default_species="Rb-85"
        )

        self.ref2 = IonSelector(
            default_species="Cs-133"
        )

        self.ref1_tof = self.create_tof_input(
            44363.462
        )

        self.ref2_tof = self.create_tof_input(
            55502.6226
        )

        self.ref1_info = QLabel("m/q: -")
        self.ref1_info.setWordWrap(True)

        self.ref2_info = QLabel("m/q: -")
        self.ref2_info.setWordWrap(True)

        self.calibration_revolutions = QSpinBox()

        self.calibration_revolutions.setRange(
            1, 100000
        )

        self.calibration_revolutions.setValue(
            2000
        )

        calibration_form.addRow(
            "Reference ion 1:",
            self.ref1
        )

        calibration_form.addRow(
            self.ref1_info
        )

        calibration_form.addRow(
            "Reference ToF 1 (us):",
            self.ref1_tof
        )

        calibration_form.addRow(
            "Reference ion 2:",
            self.ref2
        )

        calibration_form.addRow(
            self.ref2_info
        )

        calibration_form.addRow(
            "Reference ToF 2 (us):",
            self.ref2_tof
        )

        calibration_form.addRow(
            "Calibration revolutions:",
            self.calibration_revolutions
        )

        layout.addWidget(
            calibration_group
        )

        # ==================================
        # Outside-flight calibration
        # ==================================

        outside_group = QGroupBox(
            "Outside-flight calibration"
        )

        outside_form = QFormLayout(
            outside_group
        )

        self.outside_ref1 = IonSelector(
            default_species="Rb-85"
        )

        self.outside_ref2 = IonSelector(
            default_species="Cs-133"
        )

        self.outside_ref1_info = QLabel(
            "m/q: -"
        )

        self.outside_ref1_info.setWordWrap(
            True
        )

        self.outside_ref2_info = QLabel(
            "m/q: -"
        )

        self.outside_ref2_info.setWordWrap(
            True
        )

        self.outside_tof1 = self.create_tof_input(
            34.2237
        )

        self.outside_tof2 = self.create_tof_input(
            42.6848
        )

        outside_form.addRow(
            "Reference ion 1:",
            self.outside_ref1
        )

        outside_form.addRow(
            self.outside_ref1_info
        )

        outside_form.addRow(
            "Reference ToF 1 (us):",
            self.outside_tof1
        )

        outside_form.addRow(
            "Reference ion 2:",
            self.outside_ref2
        )

        outside_form.addRow(
            self.outside_ref2_info
        )

        outside_form.addRow(
            "Reference ToF 2 (us):",
            self.outside_tof2
        )

        layout.addWidget(
            outside_group
        )

        # ==================================
        # Shared selector collection
        # ==================================

        self.ion_selectors = {
            "ioi": self.ioi,
            "ref1": self.ref1,
            "ref2": self.ref2,
            "outside_ref1": self.outside_ref1,
            "outside_ref2": self.outside_ref2
        }

        self.ion_info_labels = {
            "ioi": self.ioi_info,
            "ref1": self.ref1_info,
            "ref2": self.ref2_info,
            "outside_ref1": self.outside_ref1_info,
            "outside_ref2": self.outside_ref2_info
        }

        for selector in self.ion_selectors.values():

            selector.setEnabled(False)

        # ==================================
        # Calibration outputs
        # ==================================

        output_group = QGroupBox(
            "Calibration outputs"
        )

        output_form = QFormLayout(
            output_group
        )

        self.outputs = {}

        output_names = {
            "active_ame":
                "Applied mass evaluation",

            "selected_mq":
                "IOI mass-to-charge (u/e)",

            "ref1_mq":
                "Reference ion 1 m/q (u/e)",

            "ref2_mq":
                "Reference ion 2 m/q (u/e)",

            "expected_tof":
                "Expected ToF (us)",

            "acquisition_delay":
                "Acq. Delay FAST MCA (ns)",

            "f1_tof":
                "F1 flight time (us)",

            "mcp_tof":
                "MCP flight time (us)",

            "g1_tof":
                "G1 trapping time (us)",

            "a1": "Coefficient a1",
            "b1": "Coefficient b1",
            "a2": "Coefficient a2",
            "b2": "Coefficient b2"
        }

        for key, name in output_names.items():

            field = QLineEdit()
            field.setReadOnly(True)
            field.setText("-")

            self.outputs[key] = field

            output_form.addRow(
                name + ":",
                field
            )

        layout.addWidget(output_group)

        # ==================================
        # Apply calibration button
        # ==================================

        button_layout = QHBoxLayout()

        self.apply_button = QPushButton(
            "Apply calibration"
        )

        self.apply_button.setEnabled(False)

        self.apply_button.clicked.connect(
            self.apply_calibration
        )

        button_layout.addWidget(
            self.apply_button
        )

        button_layout.addStretch()

        layout.addLayout(button_layout)

        self.status_label = QLabel(
            "Calibration not yet applied."
        )

        self.status_label.setWordWrap(True)

        layout.addWidget(
            self.status_label
        )

        self.performance_label = QLabel(
            "Calibration time: -"
        )

        self.performance_label.setWordWrap(True)

        layout.addWidget(
            self.performance_label
        )

        layout.addStretch()

        # ==================================
        # Connect AME selection
        # ==================================

        self.ame_version.currentIndexChanged.connect(
            self.on_ame_changed
        )

        # ==================================
        # Connect independent ion selections
        # ==================================

        for key, selector in (
            self.ion_selectors.items()
        ):

            selector.selection_changed.connect(
                lambda record, k=key:
                    self.on_ion_changed(k, record)
            )

        # ==================================
        # Connect numerical input changes
        # ==================================

        numeric_fields = [
            self.revolutions,
            self.calibration_revolutions,
            self.ref1_tof,
            self.ref2_tof,
            self.outside_tof1,
            self.outside_tof2
        ]

        for field in numeric_fields:

            field.valueChanged.connect(
                self.invalidate_calibration
            )

    # ======================================
    # Lazy initial catalogue loading
    # ======================================

    def showEvent(self, event):

        super().showEvent(event)

        if not self.catalogue_loaded:

            if not self.catalogue_loading:

                self.load_catalogue()

    # ======================================
    # Input helpers
    # ======================================

    @staticmethod
    def create_tof_input(value):

        field = QDoubleSpinBox()

        field.setDecimals(9)
        field.setRange(0, 1e9)
        field.setSingleStep(0.001)

        field.setKeyboardTracking(
            False
        )

        field.setValue(value)

        return field

    # ======================================
    # Configuration directory
    # ======================================

    @staticmethod
    def configuration_directory():

        folder = (
            Path(__file__).resolve().parents[1]
            / "configurations"
        )

        folder.mkdir(
            parents=True,
            exist_ok=True
        )

        return folder

    # ======================================
    # Initialise persistent database
    # ======================================

    def initialise_database(self):

        if self.database is not None:

            return

        project_dir = (
            Path(__file__).resolve().parents[1]
        )

        data_dir = project_dir / "data"

        excel_files = list(
            data_dir.glob("2025*.xlsm")
        )

        if len(excel_files) != 1:

            raise ValueError(
                "Expected exactly one original "
                "2025 species catalogue workbook "
                "in the data directory."
            )

        self.database = (
            PersistentSpeciesDatabase(
                excel_files[0]
            )
        )

        self.catalogue_cache = IonCatalogueCache(
            self.database
        )

    # ======================================
    # Retrieve current calibration inputs
    # ======================================

    def get_calibration_configuration(self):

        if not self.catalogue_loaded:

            raise ValueError(
                "Load an ion catalogue first."
            )

        version = int(
            self.ame_version.currentData()
        )

        config = {
            "ame_version": version,

            "revolutions":
                self.revolutions.value(),

            "calibration_revolutions":
                self.calibration_revolutions.value(),

            "ref1_tof_us":
                self.ref1_tof.value(),

            "ref2_tof_us":
                self.ref2_tof.value(),

            "outside_tof1_us":
                self.outside_tof1.value(),

            "outside_tof2_us":
                self.outside_tof2.value()
        }

        for key in ION_KEYS:

            record = self.get_selected_ion(
                key,
                key
            )

            config[key] = {
                "species_id":
                    int(record["excel_row"]),

                "species":
                    str(record["species"]),

                "charge":
                    int(record["charge"])
            }

        # Validate the configuration structure.

        create_configuration(config)

        return config

    # ======================================
    # Update configuration file label
    # ======================================

    def update_configuration_label(self):

        if self.restoring_configuration:

            return

        if self.configuration_path is None:

            if self.configuration_snapshot is None:

                self.configuration_label.setText(
                    "Configuration: Unsaved settings"
                )

            return

        name = self.configuration_path.name

        try:

            current = (
                self.get_calibration_configuration()
            )

            modified = (
                current
                != self.configuration_snapshot
            )

        except Exception:

            modified = True

        suffix = (
            " — Modified"
            if modified
            else ""
        )

        self.configuration_label.setText(
            f"Configuration: {name}{suffix}"
        )

    # ======================================
    # Resolve saved ion identity
    # ======================================

    @staticmethod
    def resolve_saved_ion(catalogue, saved_ion):

        species_id = int(
            saved_ion["species_id"]
        )

        name = saved_ion["species"]

        charge = int(
            saved_ion["charge"]
        )

        record = catalogue.get_species(
            species_id
        )

        # Check the saved catalogue identifier.

        if record is not None:

            if (
                str(record["species"]) == name
                and int(record["charge"]) == charge
            ):

                return species_id

        # Fallback if catalogue identifiers
        # have changed.

        matches = catalogue.name_lookup.get(
            name.casefold(),
            []
        )

        matches = [
            sid
            for sid in matches
            if int(
                catalogue.species_lookup[sid]["charge"]
            ) == charge
        ]

        if len(matches) == 1:

            return matches[0]

        raise ValueError(
            f"Cannot uniquely restore "
            f"{name} ({charge}+)."
        )

    # ======================================
    # Validate calibration science
    # ======================================

    @staticmethod
    def build_calibration_from_records(
        config,
        records
    ):

        ref1_mq = float(
            records["ref1"]["mq"]
        )

        ref2_mq = float(
            records["ref2"]["mq"]
        )

        outside_mq1 = float(
            records["outside_ref1"]["mq"]
        )

        outside_mq2 = float(
            records["outside_ref2"]["mq"]
        )

        all_mq = [
            float(record["mq"])
            for record in records.values()
        ]

        if not all(
            math.isfinite(mq) and mq > 0
            for mq in all_mq
        ):

            raise ValueError(
                "Invalid selected mass-to-charge ratio."
            )

        if ref1_mq == ref2_mq:

            raise ValueError(
                "The MR-ToF reference ions "
                "must have different m/q values."
            )

        if outside_mq1 == outside_mq2:

            raise ValueError(
                "The outside-flight reference ions "
                "must have different m/q values."
            )

        tof_keys = [
            "ref1_tof_us",
            "ref2_tof_us",
            "outside_tof1_us",
            "outside_tof2_us"
        ]

        for key in tof_keys:

            tof = float(config[key])

            if not math.isfinite(tof) or tof <= 0:

                raise ValueError(
                    "Reference flight times "
                    "must be positive and finite."
                )

        calibration = ToFCalibration(
            mq1=ref1_mq,
            mq2=ref2_mq,

            tof1=config["ref1_tof_us"],
            tof2=config["ref2_tof_us"],

            outside_mq1=outside_mq1,
            outside_mq2=outside_mq2,

            outside_tof1=config["outside_tof1_us"],
            outside_tof2=config["outside_tof2_us"],

            calibration_revolutions=int(
                config["calibration_revolutions"]
            )
        )

        coefficients = [
            calibration.a1,
            calibration.b1,
            calibration.a2,
            calibration.b2
        ]

        if not all(
            math.isfinite(value)
            for value in coefficients
        ):

            raise ValueError(
                "Invalid calibration coefficients."
            )

        if (
            calibration.a1 <= 0
            or calibration.a2 <= 0
        ):

            raise ValueError(
                "Invalid calibration slope. "
                "Check reference masses "
                "and flight times."
            )

        return calibration

    # ======================================
    # Save calibration configuration
    # ======================================

    def save_calibration_file(self):

        if self.catalogue_loading:

            return

        try:

            config = (
                self.get_calibration_configuration()
            )

            records = {
                key: self.get_selected_ion(
                    key,
                    key
                )
                for key in ION_KEYS
            }

            # Reject invalid scientific parameters
            # before saving.

            self.build_calibration_from_records(
                config,
                records
            )

            folder = (
                self.configuration_directory()
            )

            if self.configuration_path is not None:

                default_path = (
                    self.configuration_path
                )

            else:

                ioi = config["ioi"]["species"]

                default_path = (
                    folder
                    / (
                        f"{ioi}_"
                        f"{config['revolutions']}revs_"
                        f"AME{config['ame_version']}.json"
                    )
                )

            filename, _ = QFileDialog.getSaveFileName(
                self,

                "Save calibration configuration",

                str(default_path),

                "JSON configuration (*.json)"
            )

            if not filename:

                return

            path = Path(filename)

            if path.suffix.lower() != ".json":

                path = path.with_suffix(".json")

                # Confirm replacement if appending
                # the suffix changes the target.

                if path.exists():

                    answer = QMessageBox.question(
                        self,

                        "Replace configuration",

                        f"{path.name} already exists.\n"
                        "Replace this file?",

                        QMessageBox.StandardButton.Yes
                        | QMessageBox.StandardButton.No,

                        QMessageBox.StandardButton.No
                    )

                    if answer != (
                        QMessageBox.StandardButton.Yes
                    ):

                        return

            complete_config = (
                create_configuration(config)
            )

            saved_path = save_configuration(
                path,
                complete_config
            )

            self.configuration_path = saved_path

            self.configuration_snapshot = config

            self.update_configuration_label()

            self.status_label.setText(
                f"Calibration saved to "
                f"{saved_path.name}."
            )

            print(
                f"\nCALIBRATION SAVED"
            )

            print("=" * 60)

            print(
                f"File: {saved_path}"
            )

            print(
                f"AME: {config['ame_version']}"
            )

            print(
                f"IOI: {config['ioi']['species']}"
            )

            print(
                f"Revolutions: "
                f"{config['revolutions']}"
            )

        except Exception as error:

            QMessageBox.critical(
                self,
                "Save calibration error",
                str(error)
            )

    # ======================================
    # Load calibration configuration
    # ======================================

    def load_calibration_file(self):

        if self.catalogue_loading:

            return

        try:

            folder = (
                self.configuration_directory()
            )

            if self.configuration_path is not None:

                folder = (
                    self.configuration_path.parent
                )

            filename, _ = QFileDialog.getOpenFileName(
                self,

                "Load calibration configuration",

                str(folder),

                "JSON configuration (*.json)"
            )

            if not filename:

                return

            path = Path(filename)

            complete_config = (
                load_configuration(path)
            )

            config = complete_config[
                "calibration"
            ]

            self.restore_calibration_configuration(
                config
            )

            self.configuration_path = path

            self.configuration_snapshot = (
                self.get_calibration_configuration()
            )

            self.update_configuration_label()

            self.status_label.setText(
                f"Calibration loaded from {path.name}. "
                "Review the parameters and "
                "click Apply calibration."
            )

            print(
                f"\nCALIBRATION LOADED"
            )

            print("=" * 60)

            print(
                f"File: {path}"
            )

            print(
                f"AME: {config['ame_version']}"
            )

            print(
                f"IOI: {config['ioi']['species']}"
            )

            print(
                f"Revolutions: "
                f"{config['revolutions']}"
            )

            print(
                "Calibration inputs restored."
            )

            print(
                "Awaiting Apply calibration."
            )

        except Exception as error:

            QMessageBox.critical(
                self,

                "Load calibration error",

                str(error)
            )

    # ======================================
    # Restore calibration parameters
    # ======================================

    def restore_calibration_configuration(
        self,
        config
    ):

        if self.catalogue_loading:

            raise RuntimeError(
                "Catalogue loading is in progress."
            )

        start = time.perf_counter()

        # Validate all saved values.

        validate_configuration({
            "schema_version": SCHEMA_VERSION,
            "calibration": config,
            "spectrum": None
        })

        version = int(
            config["ame_version"]
        )

        version_index = (
            self.ame_version.findData(version)
        )

        if version_index < 0:

            raise ValueError(
                f"AME{version} is unavailable."
            )

        self.initialise_database()

        # Load and validate the target catalogue
        # before changing visible controls.

        previous_version = (
            self.ame_version.currentData()
        )

        try:

            catalogue = self.catalogue_cache.load(
                version
            )

            resolved_ids = {}

            for key in ION_KEYS:

                resolved_ids[key] = (
                    self.resolve_saved_ion(
                        catalogue,
                        config[key]
                    )
                )

            records = {
                key: catalogue.get_species(
                    resolved_ids[key]
                )
                for key in ION_KEYS
            }

            # Verify that these parameters can
            # produce a valid calibration.

            self.build_calibration_from_records(
                config,
                records
            )

        except Exception:

            # Restore the backend's active AME
            # if target validation fails.

            if self.catalogue_loaded:

                self.catalogue_cache.load(
                    int(previous_version)
                )

            raise

        # ==================================
        # Apply validated inputs
        # ==================================

        self.restoring_configuration = True
        self.catalogue_loading = True

        self.apply_button.setEnabled(False)
        self.save_calibration_button.setEnabled(False)
        self.load_calibration_button.setEnabled(False)

        self.ame_version.setEnabled(False)

        self.reload_catalogue_button.setEnabled(
            False
        )

        fields = [
            self.ame_version,
            self.revolutions,
            self.calibration_revolutions,
            self.ref1_tof,
            self.ref2_tof,
            self.outside_tof1,
            self.outside_tof2
        ]

        blockers = [
            QSignalBlocker(field)
            for field in fields
        ]

        try:

            self.invalidate_calibration()

            self.ame_version.setCurrentIndex(
                version_index
            )

            self.catalogue = catalogue

            # Attach the same catalogue
            # to every ion selector.

            for key, selector in (
                self.ion_selectors.items()
            ):

                selector.set_catalogue(
                    catalogue,
                    emit_signal=False
                )

                success = selector.select_species_id(
                    resolved_ids[key],
                    emit_signal=False
                )

                if not success:

                    raise ValueError(
                        f"Unable to restore {key}."
                    )

                self.update_ion_info(
                    key,
                    selector.get_selected_species()
                )

            # Restore numerical inputs.

            self.revolutions.setValue(
                int(config["revolutions"])
            )

            self.calibration_revolutions.setValue(
                int(
                    config["calibration_revolutions"]
                )
            )

            self.ref1_tof.setValue(
                config["ref1_tof_us"]
            )

            self.ref2_tof.setValue(
                config["ref2_tof_us"]
            )

            self.outside_tof1.setValue(
                config["outside_tof1_us"]
            )

            self.outside_tof2.setValue(
                config["outside_tof2_us"]
            )

            self.catalogue_loaded = True

            species_count = (
                catalogue.rowCount()
            )

            excluded_count = (
                len(self.database.raw)
                - species_count
            )

            self.catalogue_seconds = (
                time.perf_counter() - start
            )

            self.ame_info.setText(
                f"AME{version} | "
                f"{species_count:,} usable species | "
                f"{excluded_count:,} excluded entries"
            )

            self.database_info.setText(
                f"Database: "
                f"{self.database.last_load_source} | "
                f"Configuration restored in "
                f"{self.catalogue_seconds:.3f} s"
            )

            self.status_label.setText(
                "Configuration restored. "
                "Click Apply calibration."
            )

        except Exception:

            # Prevent use of a partially
            # restored calibration.

            self.catalogue_loaded = False

            self.catalogue = None

            self.status_label.setText(
                "Configuration restoration failed. "
                "Reload the ion catalogue."
            )

            self.ame_info.setText(
                "Catalogue not ready."
            )

            self.database_info.setText(
                "Configuration restoration failed."
            )

            raise

        finally:

            # Unblock numerical input signals.

            for blocker in blockers:

                blocker.unblock()

            self.restoring_configuration = False
            self.catalogue_loading = False

            self.ame_version.setEnabled(True)

            self.reload_catalogue_button.setEnabled(
                True
            )

            for selector in (
                self.ion_selectors.values()
            ):

                selector.setEnabled(
                    self.catalogue_loaded
                )

            self.update_apply_button()

    # ======================================
    # Invalidate old calibration
    # ======================================

    def invalidate_calibration(self, *args):

        had_calibration = (
            self.predictions is not None
        )

        self.calibration = None
        self.predictions = None
        self.selected_species = None
        self.active_ame = None

        for field in self.outputs.values():

            field.setText("-")

        self.status_label.setText(
            "Calibration inputs changed. "
            "Click Apply calibration."
        )

        self.performance_label.setText(
            "Calibration time: -"
        )

        if had_calibration:

            self.calibration_applied.emit(None)

        if not self.restoring_configuration:

            if not self.catalogue_loading:

                self.update_apply_button()

                self.update_configuration_label()

    # ======================================
    # AME selection changed
    # ======================================

    def on_ame_changed(self, *args):

        if self.restoring_configuration:

            return

        self.invalidate_calibration()

        self.load_catalogue()

    # ======================================
    # Attach shared catalogue model
    # ======================================

    def attach_catalogue(self, catalogue):

        attach_start = time.perf_counter()

        unavailable = []

        for key, selector in (
            self.ion_selectors.items()
        ):

            previous_id = selector.selected_id

            selector.set_catalogue(
                catalogue,
                emit_signal=False
            )

            record = (
                selector.get_selected_species()
            )

            self.update_ion_info(
                key,
                record
            )

            if (
                previous_id is not None
                and record is None
            ):

                unavailable.append(key)

        self.catalogue = catalogue

        attach_seconds = (
            time.perf_counter()
            - attach_start
        )

        return attach_seconds, unavailable

    # ======================================
    # Load current AME catalogue
    # ======================================

    def load_catalogue(self, *args):

        if self.catalogue_loading:

            return False

        start_time = time.perf_counter()

        self.catalogue_loading = True
        self.catalogue_loaded = False

        self.invalidate_calibration()

        self.apply_button.setEnabled(False)

        self.save_calibration_button.setEnabled(
            False
        )

        self.load_calibration_button.setEnabled(
            False
        )

        self.reload_catalogue_button.setEnabled(
            False
        )

        self.ame_version.setEnabled(False)

        for selector in self.ion_selectors.values():

            selector.setEnabled(False)

        version = int(
            self.ame_version.currentData()
        )

        self.ame_info.setText(
            f"Loading AME{version} catalogue..."
        )

        try:

            self.initialise_database()

            catalogue = (
                self.catalogue_cache.load(
                    version
                )
            )

            (
                attach_seconds,
                unavailable
            ) = self.attach_catalogue(
                catalogue
            )

            self.catalogue_loaded = True

            self.catalogue_seconds = (
                time.perf_counter()
                - start_time
            )

            species_count = (
                catalogue.rowCount()
            )

            excluded_count = (
                len(self.database.raw)
                - species_count
            )

            self.ame_info.setText(
                f"AME{version} | "
                f"{species_count:,} usable species | "
                f"{excluded_count:,} excluded entries"
            )

            self.database_info.setText(
                f"Database: "
                f"{self.database.last_load_source} | "
                f"Five shared ion selectors | "
                f"Catalogue ready in "
                f"{self.catalogue_seconds:.3f} s"
            )

            if unavailable:

                names = {
                    "ioi": "Ion of interest",

                    "ref1": "Reference ion 1",

                    "ref2": "Reference ion 2",

                    "outside_ref1":
                        "Outside reference ion 1",

                    "outside_ref2":
                        "Outside reference ion 2"
                }

                affected = ", ".join(
                    names[key]
                    for key in unavailable
                )

                self.status_label.setText(
                    "Some previously selected ions "
                    f"are unavailable in AME{version}: "
                    f"{affected}. "
                    "Please select replacement ions."
                )

            else:

                self.status_label.setText(
                    "Ion catalogue ready. "
                    "Click Apply calibration."
                )

            print(
                f"Calibration catalogue AME{version}: "
                f"species={species_count:,} | "
                f"attachment={attach_seconds:.4f} s | "
                f"total={self.catalogue_seconds:.4f} s"
            )

            return True

        except Exception as error:

            self.catalogue_loaded = False

            self.catalogue = None

            self.ame_info.setText(
                f"AME{version} catalogue unavailable."
            )

            self.database_info.setText(
                "Unable to load ion catalogue."
            )

            self.status_label.setText(
                "Catalogue loading failed."
            )

            QMessageBox.critical(
                self,

                "Ion catalogue error",

                str(error)
            )

            return False

        finally:

            self.catalogue_loading = False

            self.ame_version.setEnabled(True)

            self.reload_catalogue_button.setEnabled(
                True
            )

            for selector in (
                self.ion_selectors.values()
            ):

                selector.setEnabled(
                    self.catalogue_loaded
                )

            self.update_apply_button()

            self.update_configuration_label()

    # ======================================
    # Display selected ion information
    # ======================================

    def update_ion_info(self, key, record):

        label = self.ion_info_labels[key]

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

        validation = record.get(
            "validation_status",
            ""
        )

        text = (
            f"m/q: {record['mq']:.12f} u/e | "
            f"Composition: "
            f"{record.get('composition', '')} | "
            f"Estimated: {estimation_status}"
        )

        if validation and validation != "OK":

            text += (
                f" | {validation}"
            )

        label.setText(text)

    # ======================================
    # Handle changed ion selection
    # ======================================

    def on_ion_changed(self, key, record):

        self.update_ion_info(
            key,
            record
        )

        if self.catalogue_loading:

            return

        if self.restoring_configuration:

            return

        self.invalidate_calibration()

        self.update_apply_button()

    # ======================================
    # Enable calibration and saving
    # ======================================

    def update_apply_button(self):

        ready = (
            self.catalogue_loaded
            and not self.catalogue_loading
            and not self.restoring_configuration
        )

        if ready:

            ready = all(
                selector.get_selected_species()
                is not None

                for selector in
                self.ion_selectors.values()
            )

        if ready:

            ready = all(
                field.value() > 0

                for field in [
                    self.ref1_tof,
                    self.ref2_tof,
                    self.outside_tof1,
                    self.outside_tof2
                ]
            )

        self.apply_button.setEnabled(
            ready
        )

        self.save_calibration_button.setEnabled(
            ready
        )

        self.load_calibration_button.setEnabled(
            not self.catalogue_loading
            and not self.restoring_configuration
        )

    # ======================================
    # Retrieve selected ion
    # ======================================

    def get_selected_ion(
        self,
        key,
        description
    ):

        selector = self.ion_selectors[key]

        record = (
            selector.get_selected_species()
        )

        if record is None:

            raise ValueError(
                f"No valid {description} selected."
            )

        version = int(
            self.ame_version.currentData()
        )

        if selector.active_ame != version:

            raise ValueError(
                f"{description} uses the wrong "
                "AME catalogue."
            )

        if int(record["ame_version"]) != version:

            raise ValueError(
                f"{description} has inconsistent "
                "AME metadata."
            )

        mq = float(record["mq"])

        if not np.isfinite(mq) or mq <= 0:

            raise ValueError(
                f"{description} has invalid m/q."
            )

        return record

    # ======================================
    # Compatibility species lookup
    # ======================================

    def get_species(self, name):

        if self.database is None:

            raise ValueError(
                "Ion catalogue not loaded."
            )

        matches = self.database.find_species(
            str(name).strip()
        )

        if len(matches) != 1:

            raise ValueError(
                f"Species '{name}' is unavailable "
                "or ambiguous."
            )

        return matches.iloc[0]

    # ======================================
    # Verify current species database
    # ======================================

    def load_species_database(self, version):

        self.initialise_database()

        catalogue = self.catalogue_cache.load(
            version
        )

        if catalogue is not self.catalogue:

            (
                attach_seconds,
                unavailable
            ) = self.attach_catalogue(
                catalogue
            )

            if unavailable:

                raise ValueError(
                    "The updated database no longer "
                    "contains some selected ions. "
                    "Please select replacements."
                )

        self.catalogue_loaded = True

        return catalogue.species_table

    # ======================================
    # Apply calibration
    # ======================================

    def apply_calibration(self):

        if self.catalogue_loading:

            return

        start_time = time.perf_counter()

        self.invalidate_calibration()

        self.apply_button.setEnabled(False)

        self.save_calibration_button.setEnabled(
            False
        )

        self.status_label.setText(
            "Calculating calibration..."
        )

        try:

            # ------------------------------
            # Verify active AME catalogue
            # ------------------------------

            version = int(
                self.ame_version.currentData()
            )

            catalogue_start = time.perf_counter()

            species_table = (
                self.load_species_database(
                    version
                )
            )

            catalogue_check_seconds = (
                time.perf_counter()
                - catalogue_start
            )

            # ------------------------------
            # Retrieve selected ion records
            # ------------------------------

            records = {
                key: self.get_selected_ion(
                    key,
                    key
                )
                for key in ION_KEYS
            }

            selected = records["ioi"]
            ref1 = records["ref1"]
            ref2 = records["ref2"]

            selected_mq = float(
                selected["mq"]
            )

            ref1_mq = float(
                ref1["mq"]
            )

            ref2_mq = float(
                ref2["mq"]
            )

            revolutions = (
                self.revolutions.value()
            )

            # ------------------------------
            # Validate and create calibration
            # ------------------------------

            config = (
                self.get_calibration_configuration()
            )

            calibration = (
                self.build_calibration_from_records(
                    config,
                    records
                )
            )

            # ------------------------------
            # Calculate IOI flight times
            # ------------------------------

            result = calibration.calculate(
                candidate_mq=selected_mq,

                selected_mq=selected_mq,

                revolutions=revolutions
            )

            expected_tof = float(
                result["total_tof_us"]
            )

            if not math.isfinite(expected_tof):

                raise ValueError(
                    "Invalid expected flight time."
                )

            # Excel acquisition delay convention.
            # Round half away from zero.

            delay_us = expected_tof - 10.0

            acquisition_delay = (
                math.copysign(
                    math.floor(
                        abs(delay_us) + 0.5
                    ),
                    delay_us
                ) * 1000
            )

            # ------------------------------
            # Predict all species
            # ------------------------------

            prediction_start = time.perf_counter()

            predictions = predict_species(
                species_table=species_table,

                calibration=calibration,

                selected_mq=selected_mq,

                revolutions=revolutions,

                check_tof_ns=result["total_tof_ns"]
            )

            prediction_seconds = (
                time.perf_counter()
                - prediction_start
            )

            if not np.isfinite(
                predictions["total_tof_ns"]
            ).all():

                raise ValueError(
                    "Invalid predicted flight times."
                )

            # ------------------------------
            # Update calibration outputs
            # ------------------------------

            values = {
                "selected_mq":
                    selected_mq,

                "ref1_mq":
                    ref1_mq,

                "ref2_mq":
                    ref2_mq,

                "expected_tof":
                    expected_tof,

                "acquisition_delay":
                    acquisition_delay,

                "f1_tof":
                    result["f1_tof_us"],

                "mcp_tof":
                    result["mcp_tof_us"],

                "g1_tof":
                    result["requested_inside_us"],

                "a1": calibration.a1,
                "b1": calibration.b1,
                "a2": calibration.a2,
                "b2": calibration.b2
            }

            self.outputs[
                "active_ame"
            ].setText(
                f"AME{version}"
            )

            for key, value in values.items():

                if key == "acquisition_delay":

                    self.outputs[key].setText(
                        f"{value:.0f}"
                    )

                else:

                    self.outputs[key].setText(
                        f"{value:.12f}"
                    )

            # ------------------------------
            # Store successful calibration
            # ------------------------------

            self.calibration = calibration
            self.predictions = predictions

            self.selected_species = pd.Series(
                selected
            )

            self.active_ame = version

            excluded_count = (
                len(self.database.raw)
                - len(species_table)
            )

            self.ame_info.setText(
                f"AME{version} | "
                f"{len(species_table):,} usable species | "
                f"{excluded_count:,} excluded entries"
            )

            self.database_info.setText(
                f"Database: "
                f"{self.database.last_load_source} | "
                "Five shared ion selectors | "
                f"Catalogue check: "
                f"{catalogue_check_seconds:.3f} s"
            )

            self.status_label.setText(
                f"Calibration applied successfully "
                f"using AME{version}. "
                f"{len(predictions):,} species calculated."
            )

            # ------------------------------
            # Notify Spectrum tab
            # ------------------------------

            self.calibration_applied.emit(
                self.predictions
            )

            # ------------------------------
            # Performance information
            # ------------------------------

            elapsed = (
                time.perf_counter()
                - start_time
            )

            self.performance_label.setText(
                f"Total calibration: "
                f"{elapsed:.3f} s | "
                f"ToF predictions: "
                f"{prediction_seconds:.4f} s"
            )

            print(
                f"Calibration AME{version}: "
                f"total={elapsed:.4f} s | "
                f"catalogue="
                f"{catalogue_check_seconds:.4f} s | "
                f"predictions="
                f"{prediction_seconds:.4f} s"
            )

            print(
                f"IOI: {selected['species']} "
                f"({selected['charge']}+) | "
                f"m/q={selected_mq:.12f}"
            )

            print(
                f"Reference 1: {ref1['species']} "
                f"({ref1['charge']}+) | "
                f"m/q={ref1_mq:.12f}"
            )

            print(
                f"Reference 2: {ref2['species']} "
                f"({ref2['charge']}+) | "
                f"m/q={ref2_mq:.12f}"
            )

            print(
                f"Expected ToF: "
                f"{expected_tof:.12f} us"
            )

            print(
                f"Acq. Delay FAST MCA: "
                f"{acquisition_delay:.0f} ns"
            )

            self.update_configuration_label()

        except Exception as error:

            self.calibration = None
            self.predictions = None
            self.selected_species = None
            self.active_ame = None

            for field in self.outputs.values():

                field.setText("-")

            self.status_label.setText(
                "Calibration failed."
            )

            self.performance_label.setText(
                "Calibration time: -"
            )

            self.calibration_applied.emit(None)

            QMessageBox.critical(
                self,
                "Calibration error",
                str(error)
            )

        finally:

            self.update_apply_button()
