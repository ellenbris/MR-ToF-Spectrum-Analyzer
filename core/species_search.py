from pathlib import Path

from core.species_database import SpeciesDatabase
from core.calibration import ToFCalibration, ELECTRON_MASS_U
from core.species_predictor import predict_species


def search_species(
    predictions,
    check_tof_ns,
    tolerance_ns=100,
    mass_number=None,
    charge=None
):
    """Find species within a selected ToF window."""

    if tolerance_ns < 0:
        raise ValueError(
            "Search tolerance cannot be negative."
        )

    df = predictions.copy()

    # Optional isobar filter
    if mass_number is not None:

        df = df[
            df["mass_number"] == mass_number
        ].copy()

    # Optional charge-state filter
    if charge is not None:

        df = df[
            df["charge"] == charge
        ].copy()

    # Calculate difference from selected ToF
    df["delta_check_ns"] = (
        df["total_tof_ns"] - check_tof_ns
    )

    # Absolute difference for ranking
    df["abs_delta_ns"] = (
        df["delta_check_ns"].abs()
    )

    # Retain candidates within the tolerance
    matches = df[
        df["abs_delta_ns"] <= tolerance_ns
    ].copy()

    # Sort closest matches first
    matches = matches.sort_values(
        "abs_delta_ns"
    ).reset_index(drop=True)

    return matches


if __name__ == "__main__":

    project_dir = Path(__file__).resolve().parents[1]

    excel_path = next(
        (project_dir / "data").glob("*.xlsm")
    )

    database = SpeciesDatabase(excel_path)
    species = database.load()

    # Same calibration as Step 16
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

    ioi = "Cs-127"
    revolutions = 2000

    selected = database.find_species(ioi).iloc[0]

    selected_mq = (
        selected["mass_u"]
        - selected["charge"] * ELECTRON_MASS_U
    ) / selected["charge"]

    # ToF to investigate
    check_tof_ns = 54250771

    # Calculate predicted flight times
    predictions = predict_species(
        species_table=species,
        calibration=calibration,
        selected_mq=selected_mq,
        revolutions=revolutions,
        check_tof_ns=check_tof_ns
    )

    columns = [
        "excel_row",
        "species",
        "mass_number",
        "charge",
        "total_tof_ns",
        "delta_check_ns",
        "abs_delta_ns"
    ]

    print("SPECIES SEARCH")
    print("=" * 75)

    print("Ion of interest:", ioi)
    print("Revolutions:", revolutions)
    print("Check ToF:", check_tof_ns, "ns")

    # Test several search tolerances
    for tolerance in [10, 70, 150, 1000]:

        matches = search_species(
            predictions=predictions,
            check_tof_ns=check_tof_ns,
            tolerance_ns=tolerance
        )

        print(f"\nTolerance: +/- {tolerance} ns")
        print("Matches:", len(matches))

        print(
            matches[columns].to_string(
                index=False,
                float_format=lambda x: f"{x:.3f}"
            )
        )

    # Test the isobar filter
    isobar_matches = search_species(
        predictions=predictions,
        check_tof_ns=check_tof_ns,
        tolerance_ns=1000,
        mass_number=127
    )

    print("\nISOBAR SEARCH")
    print("=" * 75)

    print("Mass number: 127")
    print("Tolerance: +/- 1000 ns")
    print("Matches:", len(isobar_matches))

    print(
        isobar_matches[columns].to_string(
            index=False,
            float_format=lambda x: f"{x:.3f}"
        )
    )

    print("\nSearch complete.")