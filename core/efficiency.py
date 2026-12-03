import math


# Excel conversion factor.
# Singly charged ions.
IONS_PER_PA = 6_250_000.0


def counts_per_shot(total_counts, number_of_shots):
    """
    Calculate mean counts per shot and
    Poisson counting uncertainty.
    """

    total_counts = float(total_counts)
    number_of_shots = float(number_of_shots)

    if not math.isfinite(total_counts):
        raise ValueError("Counts must be finite.")

    if not math.isfinite(number_of_shots):
        raise ValueError("Shots must be finite.")

    if total_counts < 0:
        raise ValueError("Counts cannot be negative.")

    if number_of_shots <= 0:
        raise ValueError("Number of shots must be positive.")

    if not total_counts.is_integer():
        raise ValueError("Total counts must be an integer.")

    if not number_of_shots.is_integer():
        raise ValueError("Number of shots must be an integer.")

    mean = total_counts / number_of_shots

    uncertainty = (
        math.sqrt(total_counts)
        / number_of_shots
    )

    return mean, uncertainty


def calculate_efficiency(
    current_pa,
    current_uncertainty_pa,
    counts_per_shot,
    counts_uncertainty,
    interval_us
):
    """
    Reproduce the original Excel
    ISOLTRAP efficiency calculation.
    """

    current_pa = float(current_pa)

    current_uncertainty_pa = float(
        current_uncertainty_pa
    )

    counts_per_shot = float(counts_per_shot)
    counts_uncertainty = float(counts_uncertainty)
    interval_us = float(interval_us)

    inputs = [
        current_pa,
        current_uncertainty_pa,
        counts_per_shot,
        counts_uncertainty,
        interval_us
    ]

    if not all(math.isfinite(x) for x in inputs):
        raise ValueError("All inputs must be finite.")

    if current_pa <= 0:
        raise ValueError(
            "Faraday cup current must be positive."
        )

    if interval_us <= 0:
        raise ValueError(
            "Time interval must be positive."
        )

    if any(x < 0 for x in [
        current_uncertainty_pa,
        counts_per_shot,
        counts_uncertainty
    ]):
        raise ValueError(
            "Counts and uncertainties cannot be negative."
        )

    # Excel F3 and H3
    incoming_rate = current_pa * IONS_PER_PA

    incoming_uncertainty = (
        current_uncertainty_pa * IONS_PER_PA
    )

    # Excel F5 and H5
    detected_rate = (
        1_000_000 / interval_us
        * counts_per_shot
    )

    detected_uncertainty = (
        1_000_000 / interval_us
        * counts_uncertainty
    )

    # Excel F6
    efficiency = (
        detected_rate / incoming_rate * 100
    )

    # Excel H6
    efficiency_uncertainty = math.sqrt(
        (
            100 / incoming_rate
            * detected_uncertainty
        ) ** 2
        +
        (
            detected_rate
            / incoming_rate ** 2
            * 100
            * incoming_uncertainty
        ) ** 2
    )

    return {
        "incoming_rate": incoming_rate,

        "incoming_uncertainty": incoming_uncertainty,

        "detected_rate": detected_rate,

        "detected_uncertainty": detected_uncertainty,

        "efficiency_percent": efficiency,

        "efficiency_uncertainty_pp":
            efficiency_uncertainty,

        "counts_per_shot": counts_per_shot,

        "counts_uncertainty": counts_uncertainty,

        "interval_us": interval_us
    }


# ==========================================
# Scientific validation against Excel
# ==========================================

def assert_close(actual, expected):

    if not math.isclose(
        actual,
        expected,
        rel_tol=1e-12,
        abs_tol=1e-12
    ):
        raise AssertionError(
            f"Expected {expected}, got {actual}"
        )


def print_results(result):

    print(
        f"Counts per shot: "
        f"{result['counts_per_shot']:.9f} "
        f"+/- {result['counts_uncertainty']:.9f}"
    )

    print(
        f"Incoming ions/s: "
        f"{result['incoming_rate']:,.6f} "
        f"+/- {result['incoming_uncertainty']:,.6f}"
    )

    print(
        f"Detected ions/s: "
        f"{result['detected_rate']:,.6f} "
        f"+/- {result['detected_uncertainty']:,.6f}"
    )

    print(
        f"Efficiency: "
        f"{result['efficiency_percent']:.9f} % "
        f"+/- "
        f"{result['efficiency_uncertainty_pp']:.9f} pp"
    )


def test_efficiency():

    print("EFFICIENCY CALCULATOR SELF-TEST")
    print("=" * 65)

    # ======================================
    # 2024 Excel workbook
    # ======================================

    mean, uncertainty = counts_per_shot(
        total_counts=2890,
        number_of_shots=2000
    )

    result_2024 = calculate_efficiency(
        current_pa=0.055,
        current_uncertainty_pa=0.005,
        counts_per_shot=mean,
        counts_uncertainty=uncertainty,
        interval_us=100
    )

    expected_2024 = {
        "counts_per_shot": 1.445,

        "counts_uncertainty":
            0.026879360111431227,

        "incoming_rate": 343750,

        "incoming_uncertainty": 31250,

        "detected_rate": 14450,

        "detected_uncertainty":
            268.79360111431225,

        "efficiency_percent":
            4.203636363636363,

        "efficiency_uncertainty_pp":
            0.3900667317107256
    }

    for key, expected in expected_2024.items():
        assert_close(
            result_2024[key],
            expected
        )

    print("\n2024 EXCEL WORKBOOK")
    print("-" * 65)

    print_results(result_2024)

    print("Excel validation: PASS")

    # ======================================
    # 2025 Excel workbook
    # ======================================

    result_2025 = calculate_efficiency(
        current_pa=0.37,
        current_uncertainty_pa=0.02,
        counts_per_shot=7.14,
        counts_uncertainty=0.5,
        interval_us=100
    )

    expected_2025 = {
        "incoming_rate": 2312500,

        "incoming_uncertainty": 125000,

        "detected_rate": 71400,

        "detected_uncertainty": 5000,

        "efficiency_percent":
            3.0875675675675676,

        "efficiency_uncertainty_pp":
            0.27313654978102486
    }

    for key, expected in expected_2025.items():
        assert_close(
            result_2025[key],
            expected
        )

    print("\n2025 EXCEL WORKBOOK")
    print("-" * 65)

    print_results(result_2025)

    print("Excel validation: PASS")

    # ======================================
    # Zero detected counts
    # ======================================

    mean, uncertainty = counts_per_shot(
        total_counts=0,
        number_of_shots=2000
    )

    zero_result = calculate_efficiency(
        current_pa=0.055,
        current_uncertainty_pa=0.005,
        counts_per_shot=mean,
        counts_uncertainty=uncertainty,
        interval_us=100
    )

    assert zero_result["efficiency_percent"] == 0

    print("\nZero detected counts: PASS")

    # ======================================
    # Invalid input rejection
    # ======================================

    invalid_tests = [
        lambda: counts_per_shot(-1, 2000),

        lambda: counts_per_shot(100, 0),

        lambda: counts_per_shot(100, 1.5),

        lambda: calculate_efficiency(
            0, 0.005, 1.445, 0.027, 100
        ),

        lambda: calculate_efficiency(
            0.055, 0.005, 1.445, 0.027, 0
        ),

        lambda: calculate_efficiency(
            0.055, -0.005, 1.445, 0.027, 100
        ),

        lambda: calculate_efficiency(
            float("nan"), 0.005, 1.445, 0.027, 100
        )
    ]

    for test in invalid_tests:

        try:
            test()

        except ValueError:
            pass

        else:
            raise AssertionError(
                "Invalid input was accepted."
            )

    print("Invalid input rejection: PASS")

    print(
        "\nAll efficiency calculator self-tests passed."
    )


if __name__ == "__main__":

    test_efficiency()