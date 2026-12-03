from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QTimer,
    Slot
)

from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMessageBox
)

from core.multi_session import (
    create_multi_session,
    save_multi_session,
    load_multi_session,
    get_saved_spectra,
    get_saved_normalisation,
    path_identity
)


# ==========================================
# Complete MR-ToF session manager
# ==========================================

class SessionManager(QObject):

    ION_KEYS = (
        "ioi",
        "ref1",
        "ref2",
        "outside_ref1",
        "outside_ref2"
    )

    def __init__(self, main_window):

        super().__init__(main_window)

        self.window = main_window

        self.calibration_tab = (
            main_window.calibration_tab
        )

        self.spectrum_tab = (
            main_window.spectrum_tab
        )

        self.session_path = None

        self.pending_session = None

        self.restoring = False

        self.spectrum_tab.session_file_loaded.connect(
            self.on_file_loaded
        )

        # Comparison files are loaded using
        # the existing sequential background loader.
        #
        # This timer detects when the entire
        # comparison batch has completed.

        self.restore_timer = QTimer(self)

        self.restore_timer.setInterval(100)

        self.restore_timer.timeout.connect(
            self.check_comparison_loading
        )

    # ======================================
    # Status reporting
    # ======================================

    def show_status(self, message):

        self.window.statusBar().showMessage(
            message,
            10000
        )

    # ======================================
    # Default session directory
    # ======================================

    def session_directory(self):

        if self.session_path is not None:

            return self.session_path.parent

        if self.spectrum_tab.file_path is not None:

            return Path(
                self.spectrum_tab.file_path
            ).parent

        return (
            Path(__file__).resolve().parents[1]
            / "data"
        )

    # ======================================
    # Check whether session actions are safe
    # ======================================

    def check_available(self):

        spectrum = self.spectrum_tab

        if self.restoring:

            QMessageBox.information(
                self.window,

                "Session manager",

                "A session is already "
                "being restored."
            )

            return False

        if (
            spectrum.load_worker is not None
            or spectrum.loading_comparison
        ):

            QMessageBox.information(
                self.window,

                "Session manager",

                "Experimental files are still "
                "being loaded."
            )

            return False

        calibration = self.calibration_tab

        if (
            getattr(
                calibration,
                "catalogue_loading",
                False
            )

            or getattr(
                calibration,
                "loading_catalogue",
                False
            )
        ):

            QMessageBox.information(
                self.window,

                "Session manager",

                "The species catalogue "
                "is still loading."
            )

            return False

        return True

    # ======================================
    # Enable/disable session restoration
    # ======================================

    def set_restoring(self, restoring):

        self.restoring = bool(restoring)

        enabled = not self.restoring

        self.window.tabs.setEnabled(
            enabled
        )

        self.window.save_session_action.setEnabled(
            enabled
        )

        self.window.load_session_action.setEnabled(
            enabled
        )

        if restoring:

            # Hide non-modal windows so that
            # experimental spectra and overlays
            # cannot be edited during restoration.

            spectrum = self.spectrum_tab

            spectrum.spectrum_manager_dialog.hide()

            if (
                spectrum.overlay_search_dialog
                is not None
            ):

                spectrum.overlay_search_dialog.hide()

    # ======================================
    # Collect current calibration settings
    # ======================================

    def get_calibration_configuration(self):

        calibration = self.calibration_tab

        if not calibration.catalogue_loaded:

            calibration.load_catalogue()

        if not calibration.catalogue_loaded:

            raise RuntimeError(
                "The species catalogue "
                "could not be loaded."
            )

        config = (
            calibration.get_calibration_configuration()
        )

        records = {
            key: calibration.get_selected_ion(
                key,
                key
            )
            for key in self.ION_KEYS
        }

        # Validate the actual calibration
        # calculations before saving.

        calibration.build_calibration_from_records(
            config,
            records
        )

        return config

    # ======================================
    # Export theoretical species overlays
    # ======================================

    def get_species_overlays(self):

        panel = self.spectrum_tab.overlay_panel

        overlays = []

        for species_id in panel.get_overlay_ids():

            record = panel.get_overlay(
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

        return overlays

    # ======================================
    # Export complete experimental state
    # ======================================

    def get_experimental_configuration(self):

        spectrum = self.spectrum_tab

        store = spectrum.spectrum_store

        primary = store.get_primary()

        if primary is None:

            raise ValueError(
                "Load an experimental LST file "
                "before saving a session."
            )

        if (
            spectrum.load_worker is not None
            or spectrum.loading_comparison
        ):

            raise RuntimeError(
                "Cannot save while experimental "
                "files are loading."
            )

        view_range = (
            spectrum.plot_widget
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

        # Preserve the original session
        # configuration fields.

        spectrum_config = {

            "file_path": str(
                primary.file_path.resolve()
            ),

            "bin_width_ns": float(
                store.bin_width_ns
            ),

            "log_scale": bool(
                spectrum.log_checkbox.isChecked()
            ),

            "check_tof_ns": float(
                spectrum.check_tof.value()
            ),

            "tolerance_ns": float(
                spectrum.tolerance.value()
            ),

            "isobars_only": bool(
                spectrum.isobars_only.isChecked()
            ),

            "x_range": x_range,

            "y_range": y_range,

            "overlays": self.get_species_overlays()
        }

        # Export multiple-spectrum metadata
        # using the existing backend.

        multi_config = store.get_configuration()

        return (
            spectrum_config,
            multi_config["spectra"],
            multi_config["normalised"]
        )

    # ======================================
    # Save complete session
    # ======================================

    def save_session(self):

        if not self.check_available():

            return

        try:

            calibration_config = (
                self.get_calibration_configuration()
            )

            (
                spectrum_config,
                spectra,
                normalised

            ) = self.get_experimental_configuration()

            config = create_multi_session(
                calibration=calibration_config,

                spectrum=spectrum_config,

                spectra=spectra,

                normalised=normalised
            )

            primary = (
                self.spectrum_tab
                .spectrum_store
                .get_primary()
            )

            default_name = (
                primary.file_path.stem
                + "_session.json"
            )

            if self.session_path is not None:

                default_path = self.session_path

            else:

                default_path = (
                    self.session_directory()
                    / default_name
                )

            filename, _ = QFileDialog.getSaveFileName(
                self.window,

                "Save MR-ToF session",

                str(default_path),

                "MR-ToF session (*.json);;"
                "All files (*)"
            )

            if not filename:

                return

            path = save_multi_session(
                filename,
                config
            )

            self.session_path = path

            spectrum_count = len(spectra)

            overlay_count = len(
                spectrum_config["overlays"]
            )

            print("\nMR-TOF SESSION SAVED")
            print("=" * 65)

            print(
                f"Session: {path}"
            )

            print(
                f"Experimental spectra: "
                f"{spectrum_count}"
            )

            print(
                f"Species overlays: "
                f"{overlay_count}"
            )

            print(
                f"Normalised: {normalised}"
            )

            for record in spectra:

                spectrum_type = (
                    "Primary"
                    if record["primary"]
                    else "Comparison"
                )

                print(
                    f"{spectrum_type}: "
                    f"{record['file_path']}"
                    f" | {record['color']}"
                    f" | visible={record['visible']}"
                )

            self.show_status(
                f"Session saved: {path.name} | "
                f"{spectrum_count} spectra"
            )

        except Exception as error:

            QMessageBox.critical(
                self.window,

                "Session saving error",

                f"{type(error).__name__}: "
                f"{error}"
            )

    # ======================================
    # Resolve relocated experimental files
    # ======================================

    def resolve_experimental_file(
        self,
        saved_path,
        session_path
    ):

        original = Path(
            saved_path
        ).expanduser()

        session_directory = (
            session_path.parent
        )

        project_directory = (
            Path(__file__).resolve().parents[1]
        )

        candidates = []

        # First try the original saved location.

        if original.is_absolute():

            candidates.append(original)

        else:

            candidates.append(
                session_directory / original
            )

        # Then try the session directory
        # and project data directory.

        candidates.extend([

            session_directory
            / original.name,

            session_directory
            / "data"
            / original.name,

            project_directory
            / "data"
            / original.name,

            project_directory
            / original.name
        ])

        seen = set()

        for candidate in candidates:

            identity = path_identity(
                candidate
            )

            if identity in seen:

                continue

            seen.add(identity)

            if candidate.is_file():

                return candidate.resolve()

        # ==================================
        # Ask user to locate missing file
        # ==================================

        QMessageBox.information(
            self.window,

            "Locate experimental file",

            "The following experimental file "
            "could not be found:\n\n"

            f"{saved_path}\n\n"

            "Select its current location."
        )

        filename, _ = QFileDialog.getOpenFileName(
            self.window,

            f"Locate {original.name}",

            str(session_directory),

            "LST files (*.lst *.LST);;"
            "All files (*)"
        )

        if not filename:

            return None

        path = Path(filename).resolve()

        if not path.is_file():

            raise FileNotFoundError(
                f"Experimental file not found:\n"
                f"{path}"
            )

        if path.name != original.name:

            answer = QMessageBox.question(
                self.window,

                "Confirm replacement file",

                "The selected file has a different "
                "filename from the saved file.\n\n"

                f"Expected: {original.name}\n"

                f"Selected: {path.name}\n\n"

                "Use this file?",

                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,

                QMessageBox.StandardButton.No
            )

            if answer != QMessageBox.StandardButton.Yes:

                return None

        return path

    # ======================================
    # Resolve every experimental file
    # before changing the current session
    # ======================================

    def resolve_all_spectra(
        self,
        config,
        session_path
    ):

        saved_spectra = get_saved_spectra(
            config["spectrum"]
        )

        resolved = []

        used_paths = set()

        for saved in saved_spectra:

            path = self.resolve_experimental_file(
                saved["file_path"],
                session_path
            )

            if path is None:

                return None

            identity = path_identity(path)

            if identity in used_paths:

                raise ValueError(
                    "Two saved experimental spectra "
                    "resolve to the same file:\n\n"
                    f"{path}"
                )

            used_paths.add(identity)

            record = dict(saved)

            record["resolved_path"] = path

            resolved.append(record)

        return resolved

    # ======================================
    # Load complete session
    # ======================================

    def load_session(self):

        if not self.check_available():

            return

        filename, _ = QFileDialog.getOpenFileName(
            self.window,

            "Load MR-ToF session",

            str(self.session_directory()),

            "MR-ToF session (*.json);;"
            "All files (*)"
        )

        if not filename:

            return

        try:

            session_path = Path(
                filename
            ).resolve()

            config = load_multi_session(
                session_path
            )

            # ==================================
            # Validate and resolve all files
            # before modifying the application
            # ==================================

            resolved = self.resolve_all_spectra(
                config,
                session_path
            )

            if resolved is None:

                self.show_status(
                    "Session loading cancelled."
                )

                return

            primary = resolved[0]

            if not primary["primary"]:

                raise RuntimeError(
                    "Invalid primary spectrum "
                    "restoration order."
                )

            # ==================================
            # Initialise restoration
            # ==================================

            self.pending_session = {

                "path": session_path,

                "config": config,

                "spectra": resolved,

                "stage": "primary",

                "warnings": []
            }

            self.set_restoring(True)

            self.show_status(
                "Restoring MR-ToF session..."
            )

            # ==================================
            # Restore calibration
            # ==================================

            calibration = self.calibration_tab

            calibration.restore_calibration_configuration(
                config["calibration"]
            )

            calibration.configuration_path = (
                session_path
            )

            calibration.configuration_snapshot = (
                calibration.get_calibration_configuration()
            )

            calibration.update_configuration_label()

            calibration.apply_calibration()

            spectrum = self.spectrum_tab

            if (
                spectrum.predictions is None
                or spectrum.predictions.empty
            ):

                raise RuntimeError(
                    "The saved calibration "
                    "could not be applied."
                )

            # ==================================
            # Restore bin width before loading
            # the experimental data
            # ==================================

            previous = spectrum.bin_width.blockSignals(
                True
            )

            try:

                spectrum.bin_width.setValue(
                    config["spectrum"]["bin_width_ns"]
                )

            finally:

                spectrum.bin_width.blockSignals(
                    previous
                )

            # ==================================
            # Start primary experimental file
            # ==================================

            print("\nRESTORING MR-TOF SESSION")
            print("=" * 65)

            print(
                f"Session: {session_path}"
            )

            print(
                f"Experimental spectra: "
                f"{len(resolved)}"
            )

            print(
                f"Primary: "
                f"{primary['resolved_path']}"
            )

            spectrum.start_background_loading(
                primary["resolved_path"]
            )

            if spectrum.load_worker is None:

                raise RuntimeError(
                    "Primary experimental file "
                    "loading did not start."
                )

        except Exception as error:

            self.abort_restoration(
                str(error)
            )

    # ======================================
    # Receive primary file completion
    # ======================================

    @Slot(bool)
    def on_file_loaded(self, success):

        # Ignore ordinary LST loading.

        if self.pending_session is None:

            return

        if not self.restoring:

            return

        pending = self.pending_session

        if pending["stage"] != "primary":

            return

        if not success:

            self.abort_restoration(
                "The primary experimental "
                "file could not be loaded."
            )

            return

        try:

            spectrum = self.spectrum_tab

            primary = (
                spectrum.spectrum_store.get_primary()
            )

            if primary is None:

                raise RuntimeError(
                    "Primary experimental "
                    "spectrum is missing."
                )

            expected_path = (
                pending["spectra"][0]["resolved_path"]
            )

            if path_identity(
                primary.file_path

            ) != path_identity(
                expected_path
            ):

                raise RuntimeError(
                    "The loaded primary spectrum "
                    "does not match the session."
                )

            # ==================================
            # Restore basic display controls
            # ==================================

            spectrum.restore_spectrum_settings(
                pending["config"]["spectrum"]
            )

            comparisons = (
                pending["spectra"][1:]
            )

            # ==================================
            # No comparison files
            # ==================================

            if not comparisons:

                self.finish_restoration()

                return

            # ==================================
            # Queue comparison files
            # ==================================

            pending["stage"] = "comparisons"

            spectrum.comparison_queue = [

                record["resolved_path"]

                for record in comparisons
            ]

            spectrum.comparison_errors = []

            spectrum.comparison_loaded_count = 0

            spectrum.loading_comparison = True

            print(
                f"Restoring {len(comparisons)} "
                "comparison spectrum(s)..."
            )

            spectrum.load_next_comparison()

            # Wait for the entire sequential
            # background loading batch to finish.

            self.restore_timer.start()

        except Exception as error:

            self.abort_restoration(
                str(error)
            )

    # ======================================
    # Detect completion of comparison loading
    # ======================================

    @Slot()
    def check_comparison_loading(self):

        if (
            not self.restoring
            or self.pending_session is None
        ):

            self.restore_timer.stop()

            return

        if (
            self.pending_session["stage"]
            != "comparisons"
        ):

            self.restore_timer.stop()

            return

        spectrum = self.spectrum_tab

        if (
            spectrum.load_worker is not None
            or spectrum.loading_comparison
        ):

            return

        # The comparison loader may display
        # a warning dialog if a file failed.
        # Avoid restoring inside that dialog's
        # nested Qt event loop.

        if QApplication.activeModalWidget() is not None:

            return

        self.restore_timer.stop()

        self.finish_restoration()

    # ======================================
    # Restore experimental spectrum appearance
    # ======================================

    def restore_experimental_appearance(self):

        pending = self.pending_session

        spectrum = self.spectrum_tab

        store = spectrum.spectrum_store

        warnings = []

        for saved in pending["spectra"]:

            path = saved["resolved_path"]

            record = store.find_file(path)

            if record is None:

                warnings.append(
                    f"Experimental spectrum "
                    f"could not be restored: "
                    f"{path.name}"
                )

                continue

            spectrum.set_spectrum_color(
                record.spectrum_id,
                saved["color"]
            )

            spectrum.set_spectrum_visibility(
                record.spectrum_id,
                saved["visible"]
            )

        # ==================================
        # Restore normalisation
        # ==================================

        normalised = get_saved_normalisation(
            pending["config"]["spectrum"]
        )

        spectrum.set_spectrum_normalisation(
            normalised
        )

        # Synchronise every graphical control.

        spectrum.spectrum_manager.refresh()

        spectrum.update_spectrum_manager_button()

        return warnings

    # ======================================
    # Complete session restoration
    # ======================================

    def finish_restoration(self):

        self.restore_timer.stop()

        pending = self.pending_session

        if pending is None:

            self.set_restoring(False)

            return

        try:

            spectrum = self.spectrum_tab

            spectrum_config = (
                pending["config"]["spectrum"]
            )

            if (
                spectrum.load_worker is not None
                or spectrum.loading_comparison
            ):

                raise RuntimeError(
                    "Experimental loading "
                    "has not completed."
                )

            # ==================================
            # Restore common spectrum settings
            # ==================================

            spectrum.restore_spectrum_settings(
                spectrum_config
            )

            # ==================================
            # Restore colours, visibility and
            # experimental normalisation
            # ==================================

            warnings = list(
                pending["warnings"]
            )

            warnings.extend(
                self.restore_experimental_appearance()
            )

            # ==================================
            # Restore theoretical species overlays
            # ==================================

            overlay_warnings = (
                spectrum.restore_session_overlays(
                    spectrum_config["overlays"]
                )
            )

            warnings.extend(
                overlay_warnings
            )

            # ==================================
            # Restore the active Spectrum tab
            # ==================================

            self.window.tabs.setCurrentWidget(
                spectrum
            )

            # ==================================
            # Restore plot zoom last
            # ==================================

            spectrum.restore_session_zoom(
                spectrum_config
            )

            # ==================================
            # Synchronise the graphical managers
            # ==================================

            spectrum.spectrum_manager.refresh()

            spectrum.update_spectrum_manager_button()

            spectrum.sync_overlay_interfaces()

            spectrum.update_overlay_search_availability()

            restored_count = len(
                spectrum.spectrum_store.records
            )

            expected_count = len(
                pending["spectra"]
            )

            overlay_count = len(
                spectrum.species_overlays
            )

            path = pending["path"]

            if restored_count != expected_count:

                warnings.append(
                    f"Only {restored_count} of "
                    f"{expected_count} experimental "
                    "spectra were restored."
                )

            # Only associate the current state
            # with the saved session when the
            # restoration completed without warnings.

            if warnings:

                self.session_path = None

            else:

                self.session_path = path

            self.pending_session = None

            self.set_restoring(False)

            print("\nSESSION RESTORATION COMPLETE")
            print("=" * 65)

            print(
                f"Session: {path}"
            )

            print(
                f"Experimental spectra: "
                f"{restored_count}/{expected_count}"
            )

            print(
                f"Species overlays: "
                f"{overlay_count}"
            )

            print(
                f"Normalised: "
                f"{spectrum.spectrum_store.normalised}"
            )

            print(
                f"Bin width: "
                f"{spectrum.spectrum_store.bin_width_ns}"
                " ns"
            )

            if warnings:

                self.show_status(
                    "Session restored with warnings."
                )

                QMessageBox.warning(
                    self.window,

                    "Session restoration warnings",

                    "The session was restored "
                    "with the following warnings:\n\n"

                    + "\n".join(warnings)
                )

            else:

                self.show_status(
                    f"Session restored: {path.name} | "
                    f"{restored_count} spectra | "
                    f"{overlay_count} species overlays"
                )

        except Exception as error:

            self.abort_restoration(
                str(error)
            )

    # ======================================
    # Abort failed restoration
    # ======================================

    def abort_restoration(self, message):

        restoration_started = (
            self.restoring
            or self.pending_session is not None
        )

        self.restore_timer.stop()

        self.pending_session = None

        if restoration_started:

            self.session_path = None

            self.set_restoring(False)

        self.show_status(
            "Session loading failed."
        )

        details = str(message)

        if restoration_started:

            details += (
                "\n\nThe calibration or experimental "
                "spectra may have been partially "
                "restored."
            )

        QMessageBox.critical(
            self.window,

            "Session loading error",

            details
        )