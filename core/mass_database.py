from pathlib import Path
import re

import numpy as np
import pandas as pd
import openpyxl


class MassDatabase:
    """Atomic mass database supporting five AME evaluations."""

    SUPPORTED_VERSIONS = [
        2026, 2020, 2016, 2013, 2003
    ]

    def __init__(self, excel_path):

        self.excel_path = Path(excel_path)
        self.data_dir = self.excel_path.parent
        self.tables = {}

    @staticmethod
    def parse_number(value):
        """Convert AME numerical values into floats."""

        if value is None:
            return np.nan

        text = str(value).strip()

        if text in ("", "*", "nan", "<NA>"):
            return np.nan

        # AME uses # instead of a decimal point
        # to indicate estimated values.
        text = text.replace("#", ".")

        try:
            return float(text)

        except ValueError:
            return np.nan

    @staticmethod
    def is_estimated(value):
        """Check whether an AME value is estimated."""

        return "#" in str(value)

    def load_ame(self, version=2020):
        """Load the requested AME evaluation."""

        version = int(version)

        if version not in self.SUPPORTED_VERSIONS:
            raise ValueError(
                f"Unsupported AME version: {version}"
            )

        table_name = f"AME{version}"

        # Reuse an already loaded database
        if table_name in self.tables:
            return self.tables[table_name]

        if version == 2026:
            return self.load_ame2026()

        if version == 2016:
            return self.load_ame2016()

        if version == 2003:
            return self.load_ame2003()

        return self.load_excel_ame(version)

    def read_excel_rows(self, sheet_name, start_row):
        """Read an AME worksheet from the workbook."""

        workbook = openpyxl.load_workbook(
            self.excel_path,
            data_only=True,
            read_only=True
        )

        try:
            sheet = workbook[sheet_name]

            rows = list(
                sheet.iter_rows(
                    min_row=start_row,
                    values_only=True
                )
            )

        finally:
            workbook.close()

        return rows

    def load_excel_ame(self, version):
        """Load AME2020 or AME2013 from Excel."""

        sheet_name = f"AME{version}"

        rows = self.read_excel_rows(
            sheet_name,
            start_row=2
        )

        records = []

        for row in rows:

            records.append({
                "neutron_number": row[1],
                "proton_number": row[2],
                "mass_number": row[15],
                "element": row[16],

                "mass_excess_keV":
                    self.parse_number(row[5]),

                "mass_excess_uncertainty_keV":
                    self.parse_number(row[6]),

                "mass_u":
                    self.parse_number(row[17]),

                "uncertainty_u":
                    self.parse_number(row[18]),

                "mass_estimated": (
                    True
                    if self.is_estimated(row[13])
                    else pd.NA
                )
            })

        return self.finalise_table(
            records,
            version
        )

    def load_ame2003(self):
        """Load AME2003 from its original worksheet."""

        rows = self.read_excel_rows(
            "AME2003",
            start_row=3
        )

        records = []

        for row in rows:

            mass_integer = self.parse_number(
                row[13]
            )

            mass_fraction = self.parse_number(
                row[14]
            )

            uncertainty = self.parse_number(
                row[15]
            )

            mass = (
                mass_integer
                + mass_fraction / 1e6
            )

            records.append({
                "neutron_number": row[2],
                "proton_number": row[3],
                "mass_number": row[4],
                "element": row[5],

                "mass_excess_keV":
                    self.parse_number(row[6]),

                "mass_excess_uncertainty_keV":
                    self.parse_number(row[7]),

                "mass_u": mass,

                "uncertainty_u":
                    uncertainty / 1e6,

                "mass_estimated":
                    self.is_estimated(row[14])
            })

        return self.finalise_table(
            records,
            2003
        )

    def load_ame2016(self):
        """Load the local AME2016 text file."""

        return self.load_ame_text(
            self.data_dir / "AME16.txt",
            version=2016
        )

    def load_ame2026(self):
        """Load the local AME2026 text file."""

        return self.load_ame_text(
            self.data_dir / "AME26.txt",
            version=2026
        )

    def load_ame_text(self, file_path, version):
        """Read AME2016 or AME2026 atomic masses."""

        file_path = Path(file_path)

        if not file_path.exists():
            raise FileNotFoundError(
                f"Mass evaluation file not found: "
                f"{file_path}"
            )

        records = []

        # The atomic mass is stored as an integer
        # followed by a six-digit micro-u component.
        #
        # AME2016 may have no separating space.
        # AME2026 includes a separating space.
        #
        # Both formats are supported here.

        mass_pattern = re.compile(
            r"\s*(\d{1,3})"
            r"\s*(\d{6}(?:\.\d*|#))"
            r"\s+(\d+(?:\.\d*|#))"
            r"\s*"
        )

        with open(
            file_path,
            "r",
            encoding="utf-8-sig"
        ) as file:

            for line_number, line in enumerate(
                file,
                start=1
            ):

                # Skip headers and explanatory text
                try:

                    neutron_number = int(
                        line[4:9]
                    )

                    proton_number = int(
                        line[9:14]
                    )

                    mass_number = int(
                        line[14:19]
                    )

                except ValueError:

                    continue

                # Validate the isotope fields
                if (
                    neutron_number + proton_number
                    != mass_number
                ):

                    raise ValueError(
                        f"Invalid isotope at line "
                        f"{line_number} in "
                        f"{file_path.name}"
                    )

                element = line[20:23].strip()

                # Extract the atomic mass fields
                match = mass_pattern.fullmatch(
                    line[96:].rstrip()
                )

                if match is None:

                    raise ValueError(
                        f"Cannot parse atomic mass at "
                        f"line {line_number} in "
                        f"{file_path.name}:\n{line}"
                    )

                (
                    mass_integer,
                    mass_fraction,
                    uncertainty
                ) = match.groups()

                mass_u = (
                    int(mass_integer)
                    + self.parse_number(
                        mass_fraction
                    ) / 1e6
                )

                uncertainty_u = (
                    self.parse_number(uncertainty)
                    / 1e6
                )

                # The local AME2016 file has lost
                # its original estimation markers.
                if (
                    self.is_estimated(mass_fraction)
                    or self.is_estimated(uncertainty)
                ):

                    mass_estimated = True

                elif version == 2016:

                    mass_estimated = pd.NA

                else:

                    mass_estimated = False

                records.append({
                    "source_line": line_number,

                    "neutron_number":
                        neutron_number,

                    "proton_number":
                        proton_number,

                    "mass_number":
                        mass_number,

                    "element":
                        element,

                    "mass_u":
                        mass_u,

                    "uncertainty_u":
                        uncertainty_u,

                    "mass_estimated":
                        mass_estimated
                })

        return self.finalise_table(
            records,
            version
        )

    def finalise_table(self, records, version):
        """Standardise and validate an AME database."""

        if not records:
            raise ValueError(
                f"No entries found for AME{version}."
            )

        df = pd.DataFrame(records)

        numeric_columns = [
            "neutron_number",
            "proton_number",
            "mass_number",
            "mass_u",
            "uncertainty_u"
        ]

        for column in numeric_columns:

            df[column] = pd.to_numeric(
                df[column],
                errors="coerce"
            )

        df["element"] = (
            df["element"]
            .astype("string")
            .str.strip()
        )

        df["mass_estimated"] = (
            df["mass_estimated"]
            .astype("boolean")
        )

        df["ame_version"] = version

        table_name = f"AME{version}"

        # Preserve the unfiltered records
        self.tables[
            f"{table_name}_raw"
        ] = df.copy()

        valid = df.dropna(
            subset=[
                "mass_number",
                "element",
                "mass_u",
                "uncertainty_u"
            ]
        ).copy()

        valid = valid[
            (valid["mass_number"] > 0)
            & (valid["mass_u"] > 0)
            & (valid["uncertainty_u"] >= 0)
            & (valid["element"] != "")
        ].copy()

        valid["mass_number"] = (
            valid["mass_number"].astype(int)
        )

        # Standard isotope name: e.g. 39K
        valid["isotope"] = (
            valid["mass_number"].astype(str)
            + valid["element"]
        )

        valid["relative_uncertainty"] = (
            valid["uncertainty_u"]
            / valid["mass_u"]
        )

        if valid.empty:
            raise ValueError(
                f"No valid masses found in {table_name}."
            )

        # Check for duplicate isotope identifiers
        duplicates = valid[
            valid["isotope"].duplicated(
                keep=False
            )
        ]

        if not duplicates.empty:

            print(
                f"Warning: {table_name} contains "
                f"{len(duplicates)} duplicate entries."
            )

        # Basic sanity check on the parsed masses
        mass_difference = (
            valid["mass_u"]
            - valid["mass_number"]
        ).abs()

        if (mass_difference > 0.5).any():

            raise ValueError(
                f"Possible mass parsing error "
                f"in {table_name}."
            )

        self.tables[table_name] = valid

        print(
            f"\n{table_name} loaded successfully."
        )

        print(
            "Raw entries:",
            len(df)
        )

        print(
            "Valid mass entries:",
            len(valid)
        )

        print(
            "Excluded entries:",
            len(df) - len(valid)
        )

        return valid

    def get_isotope(self, isotope, version=2020):
        """Return the full record for one isotope."""

        table = self.load_ame(version)

        isotope = isotope.strip()

        matches = table[
            table["isotope"] == isotope
        ]

        if matches.empty:

            raise ValueError(
                f"Isotope '{isotope}' not found "
                f"in AME{version}."
            )

        if len(matches) > 1:

            raise ValueError(
                f"Multiple entries found for "
                f"'{isotope}' in AME{version}."
            )

        return matches.iloc[0]

    def get_mass(self, isotope, version=2020):
        """Return neutral atomic mass in u."""

        record = self.get_isotope(
            isotope,
            version
        )

        return record["mass_u"]

    def get_uncertainty(self, isotope, version=2020):
        """Return atomic mass uncertainty in u."""

        record = self.get_isotope(
            isotope,
            version
        )

        return record["uncertainty_u"]


if __name__ == "__main__":

    project_dir = Path(
        __file__
    ).resolve().parents[1]

    excel_path = next(
        (project_dir / "data").glob("2025*.xlsm")
    )

    database = MassDatabase(excel_path)

    versions = [
        2026,
        2020,
        2016,
        2013,
        2003
    ]

    # Load all five evaluations
    for version in versions:

        database.load_ame(version)

    # Compare atomic masses
    print("\nATOMIC MASS COMPARISON")
    print("=" * 70)

    test_isotopes = [
        "1H",
        "12C",
        "16O",
        "39K",
        "58Ni",
        "85Rb",
        "133Cs"
    ]

    for isotope in test_isotopes:

        print(f"\n{isotope}")

        for version in versions:

            record = database.get_isotope(
                isotope,
                version
            )

            mass = record["mass_u"]

            uncertainty = record[
                "uncertainty_u"
            ]

            print(
                f"  AME{version}: "
                f"{mass:.12f} u "
                f"+/- {uncertainty:.3e} u"
            )

    # Examine the new AME2026 evaluation
    ame2026 = database.tables["AME2026"]

    estimated = ame2026[
        ame2026["mass_estimated"].fillna(False)
    ]

    measured = ame2026[
        ame2026["mass_estimated"]
        .eq(False)
        .fillna(False)
    ]

    print("\nAME2026 SUMMARY")
    print("=" * 70)

    print(
        "Total entries:",
        len(ame2026)
    )

    print(
        "Experimentally determined masses:",
        len(measured)
    )

    print(
        "Estimated masses:",
        len(estimated)
    )

    print(
        "Duplicate isotopes:",
        ame2026["isotope"].duplicated().sum()
    )

    print("\nFirst 10 estimated masses:")

    columns = [
        "isotope",
        "mass_u",
        "uncertainty_u",
        "mass_estimated"
    ]

    print(
        estimated[columns]
        .head(10)
        .to_string(index=False)
    )

    # Compare database coverage
    print("\nAME DATABASE COVERAGE")
    print("=" * 70)

    for version in versions:

        table = database.tables[
            f"AME{version}"
        ]

        print(
            f"AME{version}: "
            f"{len(table):,} entries"
        )

    print("\nMass database validation complete.")
