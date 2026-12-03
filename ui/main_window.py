from pathlib import Path
import sys

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QTabWidget,
    QWidget,
    QVBoxLayout,
    QLabel
)

from PySide6.QtGui import QAction

from ui.session_manager import SessionManager

from core.database_storage import DatabaseStorage

from ui.spectrum_tab import SpectrumTab
from ui.calibration_tab import CalibrationTab
from ui.ame_tab import AMETab
from ui.species_catalogue_tab import SpeciesCatalogueTab
from ui.efficiency_tab import EfficiencyTab


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("MR-ToF Analysis")

        self.resize(1500, 950)

        # ==================================
        # Project paths
        # ==================================

        self.project_dir = (
            Path(__file__).resolve().parents[1]
        )

        self.data_dir = (
            self.project_dir / "data"
        )

        self.database_path = (
            self.data_dir / "mrtof.sqlite"
        )

        # ==================================
        # Shared SQLite storage
        # ==================================

        self.storage = DatabaseStorage(
            self.database_path
        )

        # ==================================
        # Verify database freshness
        # ==================================

        self.database_current = (
            self.check_database()
        )

        # ==================================
        # Main tab widget
        # ==================================

        self.tabs = QTabWidget()

        self.setCentralWidget(
            self.tabs
        )

        # ==================================
        # Spectrum tab
        # ==================================

        self.spectrum_tab = SpectrumTab()

        self.tabs.addTab(
            self.spectrum_tab,
            "Spectrum"
        )

        # ==================================
        # Calibration tab
        # ==================================

        self.calibration_tab = CalibrationTab()

        self.tabs.addTab(
            self.calibration_tab,
            "Calibration"
        )

        # ==================================
        # Full species catalogue viewer
        # ==================================

        if self.database_current:

            self.species_catalogue_tab = (
                SpeciesCatalogueTab()
            )

        else:

            self.species_catalogue_tab = (
                self.create_placeholder(
                    "Species Catalogue",

                    "The SQLite database is missing "
                    "or outdated.\n\n"

                    "Close the application and run "
                    "core/database_storage.py."
                )
            )

        self.tabs.addTab(
            self.species_catalogue_tab,
            "Species Catalogue"
        )

        # ==================================
        # AME database viewers
        # ==================================

        self.ame_tabs = {}

        versions = (
            2026,
            2020,
            2016,
            2013,
            2003
        )

        for version in versions:

            if self.database_current:

                tab = AMETab(
                    version=version,
                    storage=self.storage
                )

            else:

                tab = self.create_placeholder(
                    f"AME{version}",

                    "The SQLite database is missing "
                    "or outdated.\n\n"

                    "Close the application and run "
                    "core/database_storage.py."
                )

            self.ame_tabs[version] = tab

            self.tabs.addTab(
                tab,
                f"AME{version}"
            )

        # ==================================
        # Efficiency calculator
        # ==================================

        self.efficiency_tab = EfficiencyTab()

        self.tabs.addTab(
            self.efficiency_tab,
            "Efficiency"
        )

        # ==================================
        # Experimental session management
        # ==================================

        self.session_manager = SessionManager(self)

        self.create_session_toolbar()

        # ==================================
        # Connect calibration and spectrum
        # ==================================

        self.calibration_tab.calibration_applied.connect(
            self.on_calibration_applied
        )

        # ==================================
        # Initial status
        # ==================================

        if self.database_current:

            self.statusBar().showMessage(
                "Ready | SQLite database current"
            )

        else:

            self.statusBar().showMessage(
                "SQLite database missing or outdated"
            )

        self.tabs.setCurrentIndex(0)

    # ======================================
    # Verify database freshness
    # ======================================

    def check_database(self):

        excel_files = list(
            self.data_dir.glob("2025*.xlsm")
        )

        if len(excel_files) != 1:

            return False

        return self.storage.is_current(
            excel_files[0]
        )

    # ======================================
    # Create placeholder tab
    # ======================================

    @staticmethod
    def create_placeholder(
        name,
        message=None
    ):

        widget = QWidget()

        layout = QVBoxLayout(widget)

        heading = QLabel(name)

        font = heading.font()

        font.setPointSize(
            font.pointSize() + 4
        )

        font.setBold(True)

        heading.setFont(font)

        layout.addWidget(heading)

        if message is None:

            message = (
                f"{name} functionality "
                "will be implemented in "
                "a later development step."
            )

        label = QLabel(message)

        label.setWordWrap(True)

        layout.addWidget(label)

        layout.addStretch()

        return widget

    # ======================================
    # Experimental session toolbar
    # ======================================

    def create_session_toolbar(self):

        toolbar = self.addToolBar(
            "Experimental session"
        )

        toolbar.setMovable(False)

        self.save_session_action = QAction(
            "Save session",
            self
        )

        self.save_session_action.setShortcut(
            "Ctrl+S"
        )

        self.save_session_action.setToolTip(
            "Save calibration, experimental file, "
            "spectrum settings and species overlays."
        )

        self.load_session_action = QAction(
            "Load session",
            self
        )

        self.load_session_action.setShortcut(
            "Ctrl+O"
        )

        self.load_session_action.setToolTip(
            "Restore a complete experimental session."
        )

        self.save_session_action.triggered.connect(
            self.session_manager.save_session
        )

        self.load_session_action.triggered.connect(
            self.session_manager.load_session
        )

        toolbar.addAction(
            self.save_session_action
        )

        toolbar.addAction(
            self.load_session_action
        )

    # ======================================
    # Transfer calibration predictions
    # to the Spectrum tab
    # ======================================

    def on_calibration_applied(
        self,
        predictions
    ):

        mass_number = None

        if (
            self.calibration_tab.selected_species
            is not None
        ):

            mass_number = int(
                self.calibration_tab
                .selected_species["mass_number"]
            )

        self.spectrum_tab.set_predictions(
            predictions,
            ioi_mass_number=mass_number
        )

        if predictions is not None:

            version = (
                self.calibration_tab.active_ame
            )

            self.statusBar().showMessage(
                f"Calibration applied | "
                f"AME{version} | "
                f"{len(predictions):,} "
                "species calculated"
            )

        else:

            self.statusBar().showMessage(
                "No valid calibration"
            )


# ==========================================
# Application entry point
# ==========================================

if __name__ == "__main__":

    app = QApplication(sys.argv)

    window = MainWindow()

    window.show()

    sys.exit(app.exec())
