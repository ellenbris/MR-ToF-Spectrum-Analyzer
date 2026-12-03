import sys

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QDoubleSpinBox,
    QSpinBox,
    QComboBox,
    QPushButton,
    QProgressBar,
    QScrollArea
)

from core.efficiency import (
    calculate_efficiency,
    counts_per_shot
)


class EfficiencyTab(QWidget):

    def __init__(self, parent=None):

        super().__init__(parent)

        self.result = None
        self.updating = False

        # ==================================
        # Main scrollable layout
        # ==================================

        outer_layout = QVBoxLayout(self)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)

        content = QWidget()
        layout = QVBoxLayout(content)

        scroll_area.setWidget(content)

        outer_layout.addWidget(scroll_area)

        # ==================================
        # Heading
        # ==================================

        heading = QLabel(
            "ISOLTRAP Efficiency Calculator"
        )

        font = heading.font()
        font.setPointSize(font.pointSize() + 4)
        font.setBold(True)
        heading.setFont(font)

        layout.addWidget(heading)

        description = QLabel(
            "Calculate the overall efficiency "
            "from the ISOLDE Faraday cup current "
            "and ISOLTRAP detector count rate."
        )

        description.setWordWrap(True)

        layout.addWidget(description)

        # ==================================
        # Experimental presets
        # ==================================

        preset_layout = QHBoxLayout()

        preset_2024 = QPushButton(
            "2024 Excel preset"
        )

        preset_2025 = QPushButton(
            "2025 Excel preset"
        )

        preset_2024.clicked.connect(
            self.load_2024
        )

        preset_2025.clicked.connect(
            self.load_2025
        )

        preset_layout.addWidget(preset_2024)
        preset_layout.addWidget(preset_2025)
        preset_layout.addStretch()

        layout.addLayout(preset_layout)

        # ==================================
        # ISOLDE Faraday cup
        # ==================================

        fc_group = QGroupBox(
            "ISOLDE Faraday cup"
        )

        fc_form = QFormLayout(fc_group)

        self.current_pa = self.create_input(
            value=0.055,
            decimals=9,
            maximum=1e9,
            step=0.001
        )

        self.current_error_pa = self.create_input(
            value=0.005,
            decimals=9,
            maximum=1e9,
            step=0.001
        )

        fc_form.addRow(
            "Current (pA):",
            self.current_pa
        )

        fc_form.addRow(
            "Current uncertainty (pA):",
            self.current_error_pa
        )

        self.incoming_rate = self.create_output()

        self.incoming_error = self.create_output()

        fc_form.addRow(
            "Incoming ions/s:",
            self.incoming_rate
        )

        fc_form.addRow(
            "Uncertainty (ions/s):",
            self.incoming_error
        )

        layout.addWidget(fc_group)

        # ==================================
        # ISOLTRAP detector inputs
        # ==================================

        detector_group = QGroupBox(
            "ISOLTRAP detector"
        )

        detector_form = QFormLayout(
            detector_group
        )

        self.count_mode = QComboBox()

        self.count_mode.addItem(
            "Manual counts per shot",
            "manual"
        )

        self.count_mode.addItem(
            "Total counts and number of shots",
            "automatic"
        )

        detector_form.addRow(
            "Count input method:",
            self.count_mode
        )

        # ==================================
        # Manual counts per shot
        # ==================================

        self.mean_counts = self.create_input(
            value=1.445,
            decimals=12,
            maximum=1e9,
            step=0.01
        )

        self.mean_error = self.create_input(
            value=0.026879360111,
            decimals=12,
            maximum=1e9,
            step=0.001
        )

        detector_form.addRow(
            "Counts per shot:",
            self.mean_counts
        )

        detector_form.addRow(
            "Counts per shot uncertainty:",
            self.mean_error
        )

        # ==================================
        # Automatic count calculation
        # ==================================

        self.total_counts = QSpinBox()

        self.total_counts.setRange(
            0,
            2_147_483_647
        )

        self.total_counts.setValue(2890)

        self.total_counts.setKeyboardTracking(
            False
        )

        self.number_of_shots = QSpinBox()

        self.number_of_shots.setRange(
            1,
            2_147_483_647
        )

        self.number_of_shots.setValue(2000)

        self.number_of_shots.setKeyboardTracking(
            False
        )

        detector_form.addRow(
            "Total detected counts:",
            self.total_counts
        )

        detector_form.addRow(
            "Number of shots:",
            self.number_of_shots
        )

        self.count_info = QLabel("")

        self.count_info.setWordWrap(True)

        detector_form.addRow(
            self.count_info
        )

        # ==================================
        # Time interval
        # ==================================

        self.interval_us = self.create_input(
            value=100.0,
            decimals=6,
            maximum=1e9,
            step=1.0
        )

        self.interval_us.setToolTip(
            "The bg/us input from the original "
            "Excel efficiency calculator, "
            "interpreted as a time interval "
            "in microseconds."
        )

        detector_form.addRow(
            "bg/us — Time interval (us):",
            self.interval_us
        )

        self.detected_rate = self.create_output()

        self.detected_error = self.create_output()

        detector_form.addRow(
            "Detected ions/s:",
            self.detected_rate
        )

        detector_form.addRow(
            "Uncertainty (ions/s):",
            self.detected_error
        )

        layout.addWidget(detector_group)

        # ==================================
        # Efficiency outputs
        # ==================================

        result_group = QGroupBox(
            "Efficiency results"
        )

        result_form = QFormLayout(
            result_group
        )

        self.efficiency_output = (
            self.create_output()
        )

        self.efficiency_error = (
            self.create_output()
        )

        self.relative_error = (
            self.create_output()
        )

        result_form.addRow(
            "Efficiency (%):",
            self.efficiency_output
        )

        result_form.addRow(
            "Uncertainty (percentage points):",
            self.efficiency_error
        )

        result_form.addRow(
            "Relative uncertainty (%):",
            self.relative_error
        )

        self.efficiency_summary = QLabel("-")

        font = self.efficiency_summary.font()
        font.setPointSize(font.pointSize() + 8)
        font.setBold(True)

        self.efficiency_summary.setFont(font)

        result_form.addRow(
            self.efficiency_summary
        )

        # ==================================
        # Visual efficiency indicator
        # ==================================

        self.efficiency_bar = QProgressBar()

        self.efficiency_bar.setRange(
            0, 10000
        )

        self.efficiency_bar.setTextVisible(
            False
        )

        self.efficiency_bar.setMaximumHeight(
            18
        )

        result_form.addRow(
            self.efficiency_bar
        )

        layout.addWidget(result_group)

        # ==================================
        # Copy results
        # ==================================

        actions = QHBoxLayout()

        self.copy_button = QPushButton(
            "Copy calculation results"
        )

        self.copy_button.clicked.connect(
            self.copy_results
        )

        actions.addWidget(self.copy_button)
        actions.addStretch()

        layout.addLayout(actions)

        # ==================================
        # Status and scientific assumptions
        # ==================================

        self.status_label = QLabel("")

        self.status_label.setWordWrap(True)

        layout.addWidget(self.status_label)

        assumptions = QLabel(
            "Calculation follows the original "
            "Excel efficiency convention: "
            "6.25 × 10^6 ions/s per pA, "
            "singly charged incoming ions, "
            "independent input uncertainties, "
            "and negligible time-interval uncertainty. "
            "Automatic count uncertainties use "
            "Poisson counting statistics."
        )

        assumptions.setWordWrap(True)

        layout.addWidget(assumptions)

        layout.addStretch()

        # ==================================
        # Automatic calculation signals
        # ==================================

        self.count_mode.currentIndexChanged.connect(
            self.update_count_mode
        )

        numeric_inputs = [
            self.current_pa,
            self.current_error_pa,
            self.mean_counts,
            self.mean_error,
            self.total_counts,
            self.number_of_shots,
            self.interval_us
        ]

        for field in numeric_inputs:

            field.valueChanged.connect(
                self.recalculate
            )

        # ==================================
        # Initial calculation
        # ==================================

        self.load_2024()

    # ======================================
    # Create numerical input
    # ======================================

    @staticmethod
    def create_input(
        value,
        decimals,
        maximum,
        step
    ):

        field = QDoubleSpinBox()

        field.setDecimals(decimals)

        field.setRange(
            0,
            maximum
        )

        field.setSingleStep(step)

        field.setKeyboardTracking(
            False
        )

        field.setValue(value)

        return field

    # ======================================
    # Create read-only output
    # ======================================

    @staticmethod
    def create_output():

        field = QLineEdit()

        field.setReadOnly(True)

        field.setText("-")

        return field

    # ======================================
    # Update count input method
    # ======================================

    def update_count_mode(self, *args):

        automatic = (
            self.count_mode.currentData()
            == "automatic"
        )

        self.mean_counts.setEnabled(
            not automatic
        )

        self.mean_error.setEnabled(
            not automatic
        )

        self.total_counts.setEnabled(
            automatic
        )

        self.number_of_shots.setEnabled(
            automatic
        )

        if automatic:

            self.count_info.setText(
                "Counts per shot and uncertainty "
                "are calculated from total counts "
                "and the total number of shots."
            )

        else:

            self.count_info.setText(
                "Enter measured counts per shot "
                "and their uncertainty directly."
            )

        self.recalculate()

    # ======================================
    # Load experimental presets
    # ======================================

    def load_2024(self):

        self.updating = True

        try:

            self.current_pa.setValue(
                0.055
            )

            self.current_error_pa.setValue(
                0.005
            )

            self.total_counts.setValue(
                2890
            )

            self.number_of_shots.setValue(
                2000
            )

            self.mean_counts.setValue(
                1.445
            )

            self.mean_error.setValue(
                0.026879360111431227
            )

            self.interval_us.setValue(
                100.0
            )

            self.count_mode.setCurrentIndex(
                self.count_mode.findData(
                    "automatic"
                )
            )

        finally:

            self.updating = False

        self.update_count_mode()

    def load_2025(self):

        self.updating = True

        try:

            self.current_pa.setValue(
                0.37
            )

            self.current_error_pa.setValue(
                0.02
            )

            self.mean_counts.setValue(
                7.14
            )

            self.mean_error.setValue(
                0.5
            )

            self.interval_us.setValue(
                100.0
            )

            self.count_mode.setCurrentIndex(
                self.count_mode.findData(
                    "manual"
                )
            )

        finally:

            self.updating = False

        self.update_count_mode()

    # ======================================
    # Clear invalid results
    # ======================================

    def clear_results(self):

        self.result = None

        outputs = [
            self.incoming_rate,
            self.incoming_error,
            self.detected_rate,
            self.detected_error,
            self.efficiency_output,
            self.efficiency_error,
            self.relative_error
        ]

        for field in outputs:

            field.setText("-")

        self.efficiency_summary.setText("-")

        self.efficiency_bar.setValue(0)

        self.copy_button.setEnabled(False)

    # ======================================
    # Perform scientific calculation
    # ======================================

    def recalculate(self, *args):

        if self.updating:

            return

        self.updating = True

        try:

            # ------------------------------
            # Determine counts per shot
            # ------------------------------

            automatic = (
                self.count_mode.currentData()
                == "automatic"
            )

            if automatic:

                mean, uncertainty = (
                    counts_per_shot(
                        total_counts=(
                            self.total_counts.value()
                        ),
                        number_of_shots=(
                            self.number_of_shots.value()
                        )
                    )
                )

                self.mean_counts.setValue(mean)

                self.mean_error.setValue(
                    uncertainty
                )

            else:

                mean = self.mean_counts.value()

                uncertainty = (
                    self.mean_error.value()
                )

            # ------------------------------
            # Use validated scientific backend
            # ------------------------------

            result = calculate_efficiency(
                current_pa=(
                    self.current_pa.value()
                ),
                current_uncertainty_pa=(
                    self.current_error_pa.value()
                ),
                counts_per_shot=mean,
                counts_uncertainty=uncertainty,
                interval_us=(
                    self.interval_us.value()
                )
            )

            self.result = result

            # ------------------------------
            # Ion rates
            # ------------------------------

            self.incoming_rate.setText(
                f"{result['incoming_rate']:.6f}"
            )

            self.incoming_error.setText(
                f"{result['incoming_uncertainty']:.6f}"
            )

            self.detected_rate.setText(
                f"{result['detected_rate']:.6f}"
            )

            self.detected_error.setText(
                f"{result['detected_uncertainty']:.6f}"
            )

            # ------------------------------
            # Efficiency
            # ------------------------------

            efficiency = result[
                "efficiency_percent"
            ]

            error = result[
                "efficiency_uncertainty_pp"
            ]

            self.efficiency_output.setText(
                f"{efficiency:.9f}"
            )

            self.efficiency_error.setText(
                f"{error:.9f}"
            )

            if efficiency > 0:

                relative_error = (
                    100 * error / efficiency
                )

                self.relative_error.setText(
                    f"{relative_error:.6f}"
                )

            else:

                self.relative_error.setText(
                    "Undefined"
                )

            self.efficiency_summary.setText(
                f"Efficiency: "
                f"{efficiency:.4f}% "
                f"± {error:.4f} pp"
            )

            # ------------------------------
            # Visual efficiency bar
            # ------------------------------

            bar_value = int(
                round(
                    min(
                        100.0,
                        max(0.0, efficiency)
                    ) * 100
                )
            )

            self.efficiency_bar.setValue(
                bar_value
            )

            # ------------------------------
            # Input warnings
            # ------------------------------

            warnings = []

            if efficiency > 100:

                warnings.append(
                    "Efficiency exceeds 100%. "
                    "Check the experimental inputs."
                )

            if (
                self.current_error_pa.value()
                >= self.current_pa.value()
            ):

                warnings.append(
                    "Current uncertainty is large "
                    "relative to the measured current. "
                    "Linear uncertainty propagation "
                    "may be unreliable."
                )

            if automatic and (
                self.total_counts.value() == 0
            ):

                warnings.append(
                    "Zero observed counts do not "
                    "establish zero true efficiency. "
                    "The simple Poisson uncertainty "
                    "is not a confidence limit."
                )

            if warnings:

                self.status_label.setText(
                    "\n".join(warnings)
                )

                self.status_label.setStyleSheet(
                    "color: #b45309;"
                )

            else:

                self.status_label.setText(
                    "Calculation successful."
                )

                self.status_label.setStyleSheet("")

            self.copy_button.setEnabled(True)

        except (ValueError, ArithmeticError) as error:

            self.clear_results()

            self.status_label.setText(
                f"Invalid inputs: {error}"
            )

            self.status_label.setStyleSheet(
                "color: #dc2626;"
            )

        finally:

            self.updating = False

    # ======================================
    # Copy calculation to clipboard
    # ======================================

    def copy_results(self):

        if self.result is None:

            return

        r = self.result

        lines = [
            "ISOLTRAP EFFICIENCY",

            "",

            f"Faraday cup current (pA): "
            f"{self.current_pa.value():.9g}",

            f"Current uncertainty (pA): "
            f"{self.current_error_pa.value():.9g}",

            f"Time interval (us): "
            f"{r['interval_us']:.9g}",

            f"Counts per shot: "
            f"{r['counts_per_shot']:.12g}",

            f"Counts uncertainty: "
            f"{r['counts_uncertainty']:.12g}",

            f"Incoming ions/s: "
            f"{r['incoming_rate']:.6f}",

            f"Incoming rate uncertainty: "
            f"{r['incoming_uncertainty']:.6f}",

            f"Detected ions/s: "
            f"{r['detected_rate']:.6f}",

            f"Detected rate uncertainty: "
            f"{r['detected_uncertainty']:.6f}",

            "",

            f"Efficiency (%): "
            f"{r['efficiency_percent']:.9f}",

            f"Efficiency uncertainty (pp): "
            f"{r['efficiency_uncertainty_pp']:.9f}"
        ]

        if (
            self.count_mode.currentData()
            == "automatic"
        ):

            lines.extend([
                "",
                f"Total counts: "
                f"{self.total_counts.value()}",

                f"Total shots: "
                f"{self.number_of_shots.value()}"
            ])

        QApplication.clipboard().setText(
            "\n".join(lines)
        )

        self.status_label.setText(
            "Calculation results copied to clipboard."
        )

        self.status_label.setStyleSheet("")


# ==========================================
# Independent graphical validation
# ==========================================

def test_efficiency_tab(tab):

    print("EFFICIENCY TAB SELF-TEST")
    print("=" * 65)

    tab.load_2024()

    assert tab.result is not None

    assert abs(
        tab.result["efficiency_percent"]
        - 4.203636363636363
    ) < 1e-9

    assert abs(
        tab.result["efficiency_uncertainty_pp"]
        - 0.3900667317107256
    ) < 1e-9

    print("2024 preset: PASS")

    assert not tab.mean_counts.isEnabled()

    assert tab.total_counts.isEnabled()

    print("Automatic counts mode: PASS")

    tab.load_2025()

    assert tab.result is not None

    assert abs(
        tab.result["efficiency_percent"]
        - 3.0875675675675676
    ) < 1e-9

    assert abs(
        tab.result["efficiency_uncertainty_pp"]
        - 0.27313654978102486
    ) < 1e-9

    print("2025 preset: PASS")

    assert tab.mean_counts.isEnabled()

    assert not tab.total_counts.isEnabled()

    print("Manual counts mode: PASS")

    # Test automatic recalculation.

    original = tab.result[
        "efficiency_percent"
    ]

    tab.current_pa.setValue(
        0.74
    )

    assert abs(
        tab.result["efficiency_percent"]
        - original / 2
    ) < 1e-9

    print("Automatic recalculation: PASS")

    # Test invalid inputs.

    tab.current_pa.setValue(0)

    assert tab.result is None

    assert not tab.copy_button.isEnabled()

    print("Invalid input handling: PASS")

    # Restore initial experimental settings.

    tab.load_2024()

    assert tab.result is not None

    assert tab.copy_button.isEnabled()

    print("Preset restoration: PASS")

    print(
        "\nAll efficiency tab self-tests passed."
    )


# ==========================================
# Standalone application
# ==========================================

if __name__ == "__main__":

    app = QApplication(sys.argv)

    window = EfficiencyTab()

    test_efficiency_tab(window)

    window.setWindowTitle(
        "MR-ToF — Efficiency Calculator Test"
    )

    window.resize(
        950,
        850
    )

    window.show()

    sys.exit(app.exec())