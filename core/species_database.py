from pathlib import Path

import pandas as pd
import openpyxl


class SpeciesDatabase:
    """Complete species catalogue from the Excel workbook."""

    def __init__(self, excel_path):

        self.excel_path = Path(excel_path)

        self.raw = None
        self.species = None

    def load(self):
        """Load the species catalogue."""

        workbook = openpyxl.load_workbook(
            self.excel_path,
            data_only=True,
            read_only=True
        )

        records = []

        try:
            sheet = workbook["new tof calibration"]

            for row_number, row in enumerate(
                sheet.iter_rows(
                    min_row=12,
                    max_col=23,
                    values_only=True
                ),
                start=12
            ):

                records.append({
                    "excel_row": row_number,
                    "species": row[0],
                    "mass_number": row[1],
                    "element": row[2],
                    "mass_u": row[3],
                    "uncertainty_keV": row[4],
                    "excel_mq": row[5],
                    "charge": row[17],
                    "excel_is_molecule": row[22]
                })

        finally:
            workbook.close()

        df = pd.DataFrame(records)

        # Convert numerical fields
        numeric_columns = [
            "mass_number",
            "mass_u",
            "uncertainty_keV",
            "excel_mq",
            "charge"
        ]

        for column in numeric_columns:

            df[column] = pd.to_numeric(
                df[column],
                errors="coerce"
            )

        # Preserve all extracted rows
        self.raw = df.copy()

        # Keep usable species for ToF calculations
        valid = df.dropna(
            subset=[
                "species",
                "mass_number",
                "mass_u",
                "charge",
                "excel_mq"
            ]
        ).copy()

        valid = valid[
            (valid["mass_u"] > 0)
            & (valid["charge"] > 0)
            & (valid["excel_mq"] > 0)
            & (valid["mass_number"] > 0)
        ].copy()

        valid["mass_number"] = (
            valid["mass_number"].astype(int)
        )

        valid["charge"] = (
            valid["charge"].astype(int)
        )

        self.species = valid

        return valid

    def get_isobars(self, mass_number):
        """Return species with the requested nominal A."""

        return self.species[
            self.species["mass_number"] == mass_number
        ].copy()

    def find_species(self, name):
        """Find all entries with an exact species name."""

        return self.species[
            self.species["species"] == name
        ].copy()


if __name__ == "__main__":

    project_dir = Path(__file__).resolve().parents[1]

    excel_path = next(
        (project_dir / "data").glob("*.xlsm")
    )

    database = SpeciesDatabase(excel_path)

    df = database.load()

    print("SPECIES DATABASE")
    print("=" * 65)

    print("Raw rows:", len(database.raw))
    print("Valid species:", len(df))
    print("Excluded rows:", len(database.raw) - len(df))

    columns = [
        "excel_row",
        "species",
        "mass_number",
        "mass_u",
        "charge",
        "excel_mq"
    ]

    print("\nFirst 10 species:")
    print(
        df[columns].head(10).to_string(index=False)
    )

    print("\nLast 10 species:")
    print(
        df[columns].tail(10).to_string(index=False)
    )

    print("\nCharge state distribution:")
    print(
        df["charge"].value_counts().sort_index()
    )

    # Test specific species lookups
    print("\nSPECIES LOOKUPS")
    print("=" * 65)

    for name in [
        "K-39",
        "Rb-85",
        "Ni-58",
        "Cs-127",
        "YF-127"
    ]:

        matches = database.find_species(name)

        print(f"\n{name}:")

        print(
            matches[columns].to_string(index=False)
        )

    # Reproduce the Excel isobar filter
    isobars = database.get_isobars(127)

    print("\nISOBARS OF A = 127")
    print("=" * 65)

    print("Number of matches:", len(isobars))

    print(
        isobars[columns].head(25).to_string(index=False)
    )

    # Examine excluded rows
    excluded = database.raw.loc[
        ~database.raw.index.isin(df.index)
    ]

    print("\nFirst 15 excluded rows:")

    print(
        excluded[columns].head(15).to_string(index=False)
    )