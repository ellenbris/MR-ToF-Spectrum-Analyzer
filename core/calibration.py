import numpy as np


# Electron mass in atomic mass units
# Same value as Excel cell D12
ELECTRON_MASS_U = 0.00054857990943


def mass_to_charge(mass_u, charge=1):
    """Convert neutral mass to ionic mass-to-charge ratio."""

    if charge <= 0:
        raise ValueError("Charge must be positive.")

    return (
        mass_u - charge * ELECTRON_MASS_U
    ) / charge


def calculate_coefficients(mq1, mq2, tof1, tof2):
    """Calculate a and b for ToF = a * sqrt(m/q) + b."""

    if mq1 <= 0 or mq2 <= 0:
        raise ValueError("Mass-to-charge must be positive.")

    if mq1 == mq2:
        raise ValueError("Reference masses must differ.")

    a = (tof1 - tof2) / (
        np.sqrt(mq1) - np.sqrt(mq2)
    )

    b = tof1 - a * np.sqrt(mq1)

    return a, b


class ToFCalibration:
    """Reproduce the Excel MR-ToF calibration model."""

    def __init__(
        self,
        mq1,
        mq2,
        tof1,
        tof2,
        outside_mq1,
        outside_mq2,
        outside_tof1,
        outside_tof2,
        calibration_revolutions
    ):

        if calibration_revolutions <= 0:
            raise ValueError(
                "Calibration revolutions must be positive."
            )

        self.calibration_revolutions = (
            calibration_revolutions
        )

        # Total flight-time calibration
        # Excel V1 and V2
        self.a2, self.b2 = calculate_coefficients(
            mq1,
            mq2,
            tof1,
            tof2
        )

        # Outside flight-time calibration
        # Excel AE2 and AE3
        self.a1, self.b1 = calculate_coefficients(
            outside_mq1,
            outside_mq2,
            outside_tof1,
            outside_tof2
        )

    def outside_tof(self, selected_mq):
        """Outside flight time in microseconds."""

        return (
            self.a1 * np.sqrt(selected_mq)
            + self.b1
        )

    def calibrated_tof(self, candidate_mq):
        """Flight time at calibration revolutions."""

        return (
            self.a2 * np.sqrt(candidate_mq)
            + self.b2
        )

    def calculate(self, candidate_mq,
                  selected_mq, revolutions):
        """Reproduce Excel columns I through M."""

        if revolutions < 0:
            raise ValueError(
                "Revolutions cannot be negative."
            )

        # Excel L1 and L2
        outside = self.outside_tof(selected_mq)

        f1_tof = outside * 3 / 4
        mcp_tof = f1_tof / 3

        # Column I
        calibrated = self.calibrated_tof(
            candidate_mq
        )

        # Column J
        inside = calibrated - f1_tof - mcp_tof

        # Column K
        per_revolution = (
            inside / self.calibration_revolutions
        )

        # Column L
        requested_inside = (
            per_revolution * revolutions
        )

        # Column M
        total = requested_inside + mcp_tof + f1_tof

        return {
            "f1_tof_us": f1_tof,
            "mcp_tof_us": mcp_tof,
            "outside_tof_us": outside,
            "calibrated_tof_us": calibrated,
            "inside_tof_us": inside,
            "per_revolution_us": per_revolution,
            "requested_inside_us": requested_inside,
            "total_tof_us": total,
            "total_tof_ns": total * 1000
        }

    def predict_tof(
        self,
        candidate_mq,
        selected_mq,
        revolutions
    ):
        """Return predicted flight time in nanoseconds."""

        result = self.calculate(
            candidate_mq,
            selected_mq,
            revolutions
        )

        return result["total_tof_ns"]


if __name__ == "__main__":

    # Reference atomic masses from AME2020
    potassium_mass = 38.963706484820
    rubidium_mass = 84.911789736040

    mq1 = mass_to_charge(potassium_mass)
    mq2 = mass_to_charge(rubidium_mass)

    # Reproduce the saved Excel calibration
    calibration = ToFCalibration(
        mq1=mq1,
        mq2=mq2,
        tof1=30053.35287,
        tof2=44365.59428,
        outside_mq1=mq1,
        outside_mq2=mq2,
        outside_tof1=23.923962,
        outside_tof2=35.166135,
        calibration_revolutions=2000
    )

    print("CALIBRATION COEFFICIENTS")
    print("=" * 60)

    print(f"a1 = {calibration.a1:.15f}")
    print(f"b1 = {calibration.b1:.15f}")
    print(f"a2 = {calibration.a2:.15f}")
    print(f"b2 = {calibration.b2:.15f}")

    # Selected nuclide: Ni-58
    selected_mq = mass_to_charge(
        57.935341650000
    )

    # Candidate species: H-1
    candidate_mq = mass_to_charge(
        1.007825031898
    )

    result = calibration.calculate(
        candidate_mq=candidate_mq,
        selected_mq=selected_mq,
        revolutions=0
    )

    print("\nSPECIES CALCULATION: H-1")
    print("Selected nuclide: Ni-58")
    print("Revolutions: 0")
    print("=" * 60)

    for key, value in result.items():
        print(f"{key:25s}: {value:.12f}")

    # Excel cell M7
    check_tof = 29103

    difference = (
        result["total_tof_ns"] - check_tof
    )

    print(
        f"\nDifference from check ToF: "
        f"{difference:.12f} ns"
    )