from pathlib import Path
from functools import lru_cache
from collections import Counter

import math
import re

import openpyxl
import pandas as pd


# Supported Excel formula components
AME_REF = re.compile(
    r"'?(AME20\d{2})'?!\$?R\$?(\d+)"
)

LOCAL_REF = re.compile(
    r"\$?D\$?(\d+)"
)

NUMBER = re.compile(
    r"\d+(?:\.\d+)?"
)


def extract_compositions(excel_path):
    """Reconstruct species definitions without modifying Excel."""

    formulas = openpyxl.load_workbook(
        excel_path,
        data_only=False
    )

    values = None

    try:

        values = openpyxl.load_workbook(
            excel_path,
            data_only=True
        )

        sheet = formulas["new tof calibration"]
        saved = values[sheet.title]

        # ==================================
        # Resolve individual mass formulas
        # ==================================

        @lru_cache(maxsize=None)
        def resolve(row):

            formula = sheet.cell(row, 4).value

            if isinstance(formula, (int, float)):

                return (), float(formula), float(formula)

            if (
                not isinstance(formula, str)
                or not formula.startswith("=")
            ):

                raise ValueError(
                    f"Unsupported mass formula: {formula}"
                )

            atoms = []
            offset = 0.0
            mass = 0.0

            terms = (
                formula[1:]
                .replace(" ", "")
                .split("+")
            )

            for term in terms:

                match = AME_REF.fullmatch(term)
                local = LOCAL_REF.fullmatch(term)

                # Direct AME mass reference
                if match:

                    version, number = match.groups()

                    source = values[version]
                    r = int(number)

                    a = int(
                        source.cell(r, 16).value
                    )

                    element = str(
                        source.cell(r, 17).value
                    ).strip()

                    atomic_mass = float(
                        source.cell(r, 18).value
                    )

                    if (
                        a <= 0
                        or not math.isfinite(atomic_mass)
                    ):

                        raise ValueError(
                            f"Invalid isotope: {term}"
                        )

                    atoms.append(
                        (version, a, element)
                    )

                    mass += atomic_mass

                # Reference to another species row
                elif local:

                    sub_atoms, sub_offset, sub_mass = (
                        resolve(int(local.group(1)))
                    )

                    atoms.extend(sub_atoms)
                    offset += sub_offset
                    mass += sub_mass

                # Constant mass offset
                elif NUMBER.fullmatch(term):

                    offset += float(term)
                    mass += float(term)

                else:

                    raise ValueError(
                        f"Unsupported term: {term}"
                    )

            return tuple(atoms), offset, mass

        # ==================================
        # Reconstruct the complete catalogue
        # ==================================

        records = []

        for row in range(
            12, saved.max_row + 1
        ):

            name, a, mass, mq, charge = [
                saved.cell(row, c).value
                for c in (1, 2, 4, 6, 18)
            ]

            # Use the same basic catalogue filters
            if not name:
                continue

            if not all(
                isinstance(x, (int, float))
                and math.isfinite(x)
                and x > 0
                for x in (a, mass, mq, charge)
            ):
                continue

            record = {
                "excel_row": row,
                "species": name,
                "mass_number": int(a),
                "charge": int(charge),
                "saved_mass_u": mass,
                "formula": sheet.cell(row, 4).value
            }

            try:

                atoms, offset, calculated = resolve(row)

                # Count repeated constituent isotopes
                composition = Counter(
                    f"{a}{el}"
                    for _, a, el in atoms
                )

                composition_text = " + ".join(
                    f"{n}*{iso}" if n > 1 else iso
                    for iso, n in composition.items()
                )

                # Calculate actual nominal mass number
                actual_a = sum(
                    a for _, a, _ in atoms
                )

                # Identify source AME evaluations
                source_ame = ", ".join(
                    sorted({
                        version
                        for version, _, _ in atoms
                    })
                )

                # Classify the species
                if len(atoms) > 1:

                    kind = "molecule"

                elif offset:

                    kind = "isomer"

                else:

                    kind = "atom"

                # Validate nominal mass number
                if atoms and actual_a == a:

                    status = "OK"

                else:

                    status = "CHECK A"

                record.update({
                    "atoms": atoms,

                    "composition":
                        composition_text,

                    "constituent_A":
                        actual_a,

                    "offset_u":
                        offset,

                    "reconstructed_mass_u":
                        calculated,

                    "mass_error_u":
                        calculated - mass,

                    "source_ame":
                        source_ame,

                    "kind":
                        kind,

                    "status":
                        status
                })

            except (
                ValueError,
                TypeError,
                KeyError,
                RecursionError
            ) as error:

                record.update({
                    "status": "UNSUPPORTED",
                    "error": str(error)
                })

            records.append(record)

        return pd.DataFrame(records)

    finally:

        formulas.close()

        if values is not None:
            values.close()


# ==================================
# Independent validation
# ==================================

if __name__ == "__main__":

    data_dir = (
        Path(__file__).resolve().parents[1]
        / "data"
    )

    excel_path = next(
        data_dir.glob("2025*.xlsm")
    )

    df = extract_compositions(excel_path)

    print("SPECIES COMPOSITION VALIDATION")
    print("=" * 70)

    print("Catalogue entries:", len(df))

    print("\nStatus counts:")

    print(
        df["status"]
        .value_counts()
        .to_string()
    )

    print("\nSpecies types:")

    print(
        df["kind"]
        .value_counts()
        .to_string()
    )

    print(
        "\nMaximum absolute mass error (u):",
        df["mass_error_u"].abs().max()
    )

    print(
        "Mass errors above 1e-9 u:",
        (df["mass_error_u"].abs() > 1e-9).sum()
    )

    columns = [
        "excel_row",
        "species",
        "composition",
        "mass_number",
        "constituent_A",
        "offset_u",
        "source_ame",
        "status"
    ]

    # Representative examples
    target_rows = [
        311,
        3592,
        3603,
        4868,
        7772,
        10000,
        13744,
        23222,
        24017,
        24034
    ]

    print("\nRepresentative species:")

    print(
        df[
            df["excel_row"].isin(target_rows)
        ][columns].to_string(index=False)
    )

    print("\nFirst 15 flagged entries:")

    print(
        df[
            df["status"] != "OK"
        ][columns]
        .head(15)
        .to_string(index=False)
    )

    print("\nUnsupported formulas:")

    print(
        df[
            df["status"] == "UNSUPPORTED"
        ][
            ["excel_row", "species", "formula"]
        ].to_string(index=False)
    )

    print("\nInspection complete. No files modified.")
