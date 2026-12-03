from pathlib import Path

import numpy as np

from core.species_database import SpeciesDatabase
from core.calibration import ToFCalibration, ELECTRON_MASS_U


def predict_species(
    species_table,
    calibration,
    selected_mq,
    revolutions,
    check_tof_ns
):
    """Calculate predicted ToFs for all species."""

    df = species_table.copy()

    # Reproduce Excel column F
    df["mq"] = (
        df["mass_u"]
        - df["charge"] * ELECTRON_MASS_U
    ) / df["charge"]

    # Reproduce Excel columns I through M
    result = calibration.calculate(
        candidate_mq=df["mq"].to_numpy(),
        selected_mq=selected_mq,
        revolutions=revolutions
    )

    # Store intermediate calculations
    df["calibrated_tof_us"] = (
        result["calibrated_tof_us"]
    )

    df["inside_tof_us"] = (
        result["inside_tof_us"]
    )

    df["per_revolution_us"] = (
        result["per_revolution_us"]
    )

    df["requested_inside_us"] = (
        result["requested_inside_us"]
    )

    df["total_tof_us"] = (
        result["total_tof_us"]
    )

    df["total_tof_ns"] = (
        result["total_tof_ns"]
    )

    # Calculate expected ToF of the ion of interest
    expected_tof_ns = calibration.predict_tof(
        candidate_mq=selected_mq,
        selected_mq=selected_mq,
        revolutions=revolutions
    )

    # Reproduce Excel column O
    df["delta_ioi_us"] = (
        df["total_tof_ns"] - expected_tof_ns
    ) / 1000

    # Reproduce Excel column P
    df["delta_check_ns"] = (
        df["total_tof_ns"] - check_tof_ns
    )
    # Reproduce Excel column N
    # Acquisition delay FAST MCA (ns)
    delay_us = df["total_tof_us"].to_numpy() - 10.0

    df["acq_delay_ns"] = (
            np.sign(delay_us)
            * np.floor(np.abs(delay_us) + 0.5)
            * 1000
    ).astype(np.int64)
    return df


if __name__ == "__main__":

    project_dir = Path(__file__).resolve().parents[1]

    excel_path = next(
        (project_dir / "data").glob("*.xlsm")
    )

    # Load the complete species catalogue
    database = SpeciesDatabase(excel_path)
    species = database.load()

    # Calibration from the Cs-127 Excel screenshot
    calibration = ToFCalibration(
        mq1=84.91124115613057,
        mq2=132.90490338,
        tof1=44375.8436,
        tof2=55517.9956,
        outside_mq1=38.963157904910574,
        outside_mq2=84.91124115613057,
        outside_tof1=23.923962,
        outside_tof2=35.166135,
        calibration_revolutions=2000
    )

    # Experimental configuration
    ioi = "Cs-127"
    revolutions = 2000
    check_tof_ns = 55518051

    selected = database.find_species(ioi).iloc[0]

    selected_mq = (
        selected["mass_u"]
        - selected["charge"] * ELECTRON_MASS_U
    ) / selected["charge"]

    # Calculate all predicted flight times
    predictions = predict_species(
        species_table=species,
        calibration=calibration,
        selected_mq=selected_mq,
        revolutions=revolutions,
        check_tof_ns=check_tof_ns
    )

    print("SPECIES PREDICTIONS")
    print("=" * 70)

    print("Ion of interest:", ioi)
    print("Revolutions:", revolutions)
    print("Check ToF:", check_tof_ns, "ns")
    print("Calculated species:", len(predictions))

    # Compare mass-to-charge calculations with Excel
    mq_error = np.abs(
        predictions["mq"] - predictions["excel_mq"]
    )

    print("\nMass-to-charge validation:")
    print("Maximum absolute difference:", mq_error.max())

    print(
        "Number of differences above 1e-9:",
        (mq_error > 1e-9).sum()
    )

    columns = [
        "species",
        "charge",
        "mq",
        "total_tof_us",
        "delta_ioi_us",
        "delta_check_ns"
    ]

    print("\nFirst 10 predictions:")

    print(
        predictions[columns]
        .head(10)
        .to_string(index=False)
    )

    print("\nSelected species:")

    print(
        predictions.loc[
            predictions["species"].isin(
                ["H-1", "K-39", "Ni-58", "Rb-85"]
            ),
            columns
        ].to_string(index=False)
    )

    # Display the calibration coefficients
    print("\nCALIBRATION COEFFICIENTS")
    print("=" * 70)

    print(f"a2 = {calibration.a2:.12f}")
    print(f"b2 = {calibration.b2:.12f}")

    # Calculate the expected ToF of the IOI
    expected_tof = calibration.predict_tof(
        candidate_mq=selected_mq,
        selected_mq=selected_mq,
        revolutions=revolutions
    )

    print("\nION OF INTEREST")
    print("=" * 70)

    print("Species:", ioi)
    print("Mass-to-charge:", selected_mq)
    print(f"Expected ToF: {expected_tof / 1000:.8f} us")

    # Reproduce the Excel isobar filter
    isobars = predictions[
        predictions["mass_number"]
        == selected["mass_number"]
    ]

    print("\nISOBAR PREDICTIONS")
    print("=" * 70)

    print("Number of isobars:", len(isobars))

    comparison_columns = [
        "species",
        "charge",
        "total_tof_us",
        "delta_ioi_us",
        "delta_check_ns"
    ]

    print(
        isobars[comparison_columns]
        .head(25)
        .to_string(
            index=False,
            float_format=lambda x: f"{x:.6f}"
        )
    )

    print("\nPrediction complete.")