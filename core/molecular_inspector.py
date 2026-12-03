from pathlib import Path

import openpyxl


def inspect_molecules(excel_path):
    """Inspect the original Excel species mass formulas."""

    formula_workbook = openpyxl.load_workbook(
        excel_path,
        data_only=False,
        read_only=False
    )

    value_workbook = openpyxl.load_workbook(
        excel_path,
        data_only=True,
        read_only=False
    )

    try:

        formulas = formula_workbook[
            "new tof calibration"
        ]

        values = value_workbook[
            "new tof calibration"
        ]

        print("MOLECULAR MASS INSPECTION")
        print("=" * 75)

        print("Workbook:", excel_path.name)
        print("Worksheet:", formulas.title)
        print("Total rows:", formulas.max_row)

        # Representative atomic and molecular species
        target_rows = [
            12,
            13,
            14,
            311,
            922,
            1580,
            3569,
            4000,
            4868,
            4869,
            4870,
            7772,
            10000,
            10731,
            13744,
            15000,
            20000,
            24017,
            24019,
            24020,
            24034
        ]

        columns = {
            "A": "Species name",
            "B": "Nominal mass number",
            "C": "Element or molecule",
            "D": "Neutral mass (u)",
            "E": "Mass uncertainty (keV)",
            "F": "Mass-to-charge ratio",
            "R": "Charge state",
            "V": "Element length",
            "W": "Molecule flag"
        }

        for row in target_rows:

            species_name = values[f"A{row}"].value

            print("\n" + "=" * 75)

            print(
                f"ROW {row} - {species_name}"
            )

            print("=" * 75)

            for column, description in columns.items():

                address = f"{column}{row}"

                formula = formulas[address].value
                value = values[address].value

                print(
                    f"\n{address} - {description}"
                )

                print(
                    f"  Formula/input: {formula}"
                )

                print(
                    f"  Saved value:   {value}"
                )

        # ==================================
        # Identify doubled charge states
        # ==================================

        print("\n")
        print("DOUBLY CHARGED SPECIES")
        print("=" * 75)

        for row in range(
            12, values.max_row + 1
        ):

            charge = values[f"R{row}"].value

            if charge != 2:
                continue

            print(
                f"\nRow {row}: "
                f"{values[f'A{row}'].value}"
            )

            for column in [
                "B", "C", "D", "E", "F", "R"
            ]:

                address = f"{column}{row}"

                print(
                    f"  {address}: "
                    f"{formulas[address].value}"
                )

                print(
                    f"    Saved: "
                    f"{values[address].value}"
                )

        # ==================================
        # Detect changes in molecular families
        # ==================================

        print("\n")
        print("SPECIES FAMILY TRANSITIONS")
        print("=" * 75)

        previous_family = None

        for row in range(
            12, values.max_row + 1
        ):

            name = values[f"C{row}"].value
            mass_number = values[f"B{row}"].value
            formula = formulas[f"D{row}"].value

            if name is None or formula is None:
                continue

            if not isinstance(formula, str):
                family = "Hardcoded mass"

            elif "AME2020" in formula:
                family = "Direct AME2020 reference"

            else:
                family = "Other formula"

            if family != previous_family:

                print(
                    f"\nRow {row}: "
                    f"{name}-{mass_number}"
                )

                print("  Family:", family)
                print("  Formula:", formula)

                previous_family = family

        print("\nInspection complete.")

    finally:

        formula_workbook.close()
        value_workbook.close()


if __name__ == "__main__":

    project_dir = Path(
        __file__
    ).resolve().parents[1]

    excel_path = next(
        (project_dir / "data").glob("2025*.xlsm")
    )

    inspect_molecules(excel_path)
