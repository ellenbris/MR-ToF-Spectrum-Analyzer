from pathlib import Path
from collections import Counter

import math

import numpy as np
import pandas as pd

from core.mass_database import MassDatabase
from core.species_database import SpeciesDatabase
from core.species_composition import extract_compositions
from core.calibration import ELECTRON_MASS_U


# Same mass-energy conversion used in Excel
U_TO_KEV = 931494.061


class DynamicSpeciesDatabase:
    """
    Recalculate the original Excel species catalogue
    using a selectable AME evaluation.
    """

    SUPPORTED_VERSIONS = [
        2026, 2020, 2016, 2013, 2003
    ]

    def __init__(self, excel_path):

        self.excel_path = Path(excel_path)

        self.mass_database = MassDatabase(
            self.excel_path
        )

        self.original_database = SpeciesDatabase(
            self.excel_path
        )

        self.original_species = None
        self.compositions = None

        # Cache recalculated catalogues
        self.tables = {}

        self.active_version = None
        self.species = None
        self.raw = None

    def load_definitions(self):
        """Load original species and their compositions."""

        if self.compositions is not None:
            return

        self.original_species = (
            self.original_database.load()
        )

        self.compositions = extract_compositions(
            self.excel_path
        )

        if (
            len(self.original_species)
            != len(self.compositions)
        ):

            raise ValueError(
                "Species and composition counts differ."
            )

        original_ids = set(
            self.original_species["excel_row"]
        )

        composition_ids = set(
            self.compositions["excel_row"]
        )

        if original_ids != composition_ids:

            raise ValueError(
                "Species and composition IDs differ."
            )

        print("\nSpecies definitions loaded.")

        print(
            "Original catalogue entries:",
            len(self.original_species)
        )

    def build_mass_lookup(self, version):
        """Create a fast isotope-to-mass lookup."""

        table = self.mass_database.load_ame(
            version
        )

        if table["isotope"].duplicated().any():

            raise ValueError(
                f"Duplicate isotopes in AME{version}."
            )

        lookup = {}

        for row in table.itertuples(index=False):

            lookup[row.isotope] = {
                "mass_u": float(row.mass_u),

                "uncertainty_u": float(
                    row.uncertainty_u
                ),

                "mass_estimated":
                    row.mass_estimated
            }

        return lookup

    def calculate_species_mass(
        self,
        atoms,
        offset_u,
        lookup
    ):
        """Calculate one atomic or molecular mass."""

        if not isinstance(atoms, (tuple, list)):

            raise ValueError(
                "Invalid isotope composition."
            )

        if not atoms:

            raise ValueError(
                "Species has no isotope composition."
            )

        # Count repeated constituent isotopes
        composition = Counter(
            f"{a}{element}"
            for _, a, element in atoms
        )

        mass = float(offset_u)
        variance = 0.0

        estimated = False
        unknown_estimation = False

        missing = []

        for isotope, count in composition.items():

            if isotope not in lookup:

                missing.append(isotope)
                continue

            record = lookup[isotope]

            mass += (
                count * record["mass_u"]
            )

            # Repeated occurrences of the same isotope
            # share the same atomic mass uncertainty.
            variance += (
                count * record["uncertainty_u"]
            ) ** 2

            flag = record["mass_estimated"]

            if pd.isna(flag):

                unknown_estimation = True

            elif bool(flag):

                estimated = True

        if missing:

            return {
                "mass_u": np.nan,
                "uncertainty_u": np.nan,
                "mass_estimated": pd.NA,
                "missing_isotopes": ", ".join(missing),
                "mass_available": False
            }

        if estimated:

            estimation_flag = True

        elif unknown_estimation:

            estimation_flag = pd.NA

        else:

            estimation_flag = False

        return {
            "mass_u": mass,
            "uncertainty_u": math.sqrt(variance),

            "mass_estimated":
                estimation_flag,

            "missing_isotopes": "",
            "mass_available": True
        }

    def load(self, version=2020):
        """Recalculate all original species masses."""

        version = int(version)

        if version not in self.SUPPORTED_VERSIONS:

            raise ValueError(
                f"Unsupported AME version: {version}"
            )

        # Reuse previously calculated catalogue
        if version in self.tables:

            self.raw = self.tables[version]
            self.active_version = version

            self.species = self.raw[
                self.raw["usable"]
            ].copy()

            return self.species

        self.load_definitions()

        lookup = self.build_mass_lookup(version)

        # Preserve the original Excel catalogue
        original = self.original_species.rename(
            columns={
                "mass_u": "original_mass_u",

                "uncertainty_keV":
                    "original_uncertainty_keV",

                "excel_mq": "original_mq"
            }
        )

        definitions = self.compositions[[
            "excel_row",
            "atoms",
            "composition",
            "constituent_A",
            "offset_u",
            "source_ame",
            "kind",
            "status"
        ]]

        df = original.merge(
            definitions,
            on="excel_row",
            how="left",
            validate="one_to_one"
        )

        calculated = []

        for row in df.itertuples(index=False):

            if row.status == "UNSUPPORTED":

                result = {
                    "mass_u": np.nan,
                    "uncertainty_u": np.nan,
                    "mass_estimated": pd.NA,
                    "missing_isotopes": "",
                    "mass_available": False
                }

            else:

                result = self.calculate_species_mass(
                    atoms=row.atoms,
                    offset_u=row.offset_u,
                    lookup=lookup
                )

            calculated.append(result)

        calculated_df = pd.DataFrame(calculated)

        df = pd.concat(
            [
                df.reset_index(drop=True),
                calculated_df
            ],
            axis=1
        )

        df["ame_version"] = version

        df["mass_estimated"] = (
            df["mass_estimated"].astype("boolean")
        )

        # Convert atomic mass uncertainty to keV
        df["uncertainty_keV"] = (
            df["uncertainty_u"] * U_TO_KEV
        )

        # Ionic mass-to-charge ratio
        df["mq"] = (
            df["mass_u"]
            - df["charge"] * ELECTRON_MASS_U
        ) / df["charge"]

        # Comparison against original Excel values
        df["mass_change_u"] = (
            df["mass_u"]
            - df["original_mass_u"]
        )

        df["mass_change_keV"] = (
            df["mass_change_u"] * U_TO_KEV
        )

        # Retain information about nominal A mismatch
        df["nominal_A_valid"] = (
            df["mass_number"]
            == df["constituent_A"]
        )

        # Detect neutron-containing definitions
        df["contains_neutron"] = df["atoms"].apply(
            lambda atoms: (
                any(
                    element == "n"
                    for _, _, element in atoms
                )
                if isinstance(atoms, (tuple, list))
                else False
            )
        )

        # The original isomer excitation offsets
        # have not yet been independently validated.
        df["isomer_offset_unverified"] = (
            df["kind"] == "isomer"
        )

        # Determine which species may be used
        df["usable"] = (
            df["mass_available"]
            & df["nominal_A_valid"]
            & ~df["contains_neutron"]
            & (df["status"] == "OK")
            & np.isfinite(df["mq"])
            & (df["mq"] > 0)
        )

        # Give each entry an explicit validation status
        df["validation_status"] = "OK"

        df.loc[
            df["isomer_offset_unverified"],
            "validation_status"
        ] = "UNVERIFIED ISOMER OFFSET"

        df.loc[
            df["contains_neutron"],
            "validation_status"
        ] = "CONTAINS NEUTRON"

        df.loc[
            ~df["nominal_A_valid"],
            "validation_status"
        ] = "NOMINAL A MISMATCH"

        df.loc[
            ~df["mass_available"],
            "validation_status"
        ] = "MASS UNAVAILABLE"

        df.loc[
            df["status"] == "UNSUPPORTED",
            "validation_status"
        ] = "UNSUPPORTED FORMULA"

        # Keep all original entries for auditing
        self.raw = df

        # Catalogue recommended for species search
        self.species = df[
            df["usable"]
        ].copy()

        self.active_version = version

        self.tables[version] = df

        return self.species

    def find_species(self, name):
        """Find species in the active usable catalogue."""

        if self.species is None:

            raise ValueError(
                "Load an AME evaluation first."
            )

        return self.species[
            self.species["species"] == name
        ].copy()

    def get_isobars(self, mass_number):
        """Retrieve isobars in the active catalogue."""

        if self.species is None:

            raise ValueError(
                "Load an AME evaluation first."
            )

        return self.species[
            self.species["mass_number"]
            == mass_number
        ].copy()

    def print_summary(self):
        """Display the active catalogue statistics."""

        if self.raw is None:
            return

        df = self.raw

        print(
            f"\nAME{self.active_version} "
            "SPECIES CATALOGUE"
        )

        print("=" * 70)

        print("Original entries:", len(df))

        print(
            "Masses available:",
            int(df["mass_available"].sum())
        )

        print(
            "Missing masses:",
            int((~df["mass_available"]).sum())
        )

        print(
            "Nominal A mismatches:",
            int((~df["nominal_A_valid"]).sum())
        )

        print(
            "Neutron-containing entries:",
            int(df["contains_neutron"].sum())
        )

        print(
            "Usable catalogue entries:",
            len(self.species)
        )

        print(
            "Estimated usable masses:",
            int(
                self.species["mass_estimated"]
                .fillna(False)
                .sum()
            )
        )

        print(
            "Unknown estimation status:",
            int(
                self.species["mass_estimated"]
                .isna()
                .sum()
            )
        )

        print("\nValidation status:")

        print(
            df["validation_status"]
            .value_counts()
            .to_string()
        )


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

    database = DynamicSpeciesDatabase(
        excel_path
    )

    versions = [
        2020, 2026, 2016, 2013, 2003
    ]

    # Recalculate the catalogue using every AME
    for version in versions:

        database.load(version)
        database.print_summary()

    # ==================================
    # Validate AME2020 against Excel
    # ==================================

    database.load(2020)

    df = database.raw

    # Only compare entries originally based
    # entirely on AME2020.
    comparison = df[
        df["source_ame"].eq("AME2020")
        & df["mass_available"]
    ].copy()

    errors = comparison[
        "mass_change_u"
    ].abs()

    print("\nAME2020 MASS VALIDATION")
    print("=" * 70)

    print(
        "Comparable entries:",
        len(comparison)
    )

    print(
        "Maximum absolute mass difference (u):",
        errors.max()
    )

    print(
        "Differences above 1e-9 u:",
        int((errors > 1e-9).sum())
    )

    # ==================================
    # Compare individual species
    # ==================================

    test_species = [
        "K-39",
        "Ni-58",
        "Rb-85",
        "Cs-133",
        "YF-127",
        "RbFF-127",
        "SbO-127",
        "TcFO-127",
        "CC-133",
        "Zn-m-79"
    ]

    print("\nSPECIES MASS COMPARISON")
    print("=" * 70)

    for name in test_species:

        print(f"\n{name}")

        for version in versions:

            database.load(version)

            matches = database.raw[
                database.raw["species"] == name
            ]

            if matches.empty:

                print(
                    f"  AME{version}: "
                    "Species not found"
                )

                continue

            for _, row in matches.iterrows():

                if not row["mass_available"]:

                    print(
                        f"  AME{version}: "
                        "Unavailable - "
                        f"{row['missing_isotopes']}"
                    )

                    continue

                print(
                    f"  AME{version}: "
                    f"{row['mass_u']:.12f} u "
                    f"+/- {row['uncertainty_u']:.3e} u"
                )

    # ==================================
    # Examine AME2026 mass changes
    # ==================================

    database.load(2026)

    df = database.raw

    columns = [
        "species",
        "composition",
        "original_mass_u",
        "mass_u",
        "mass_change_keV",
        "validation_status"
    ]

    largest_changes = df[
        df["usable"]
    ].copy()

    largest_changes["abs_change"] = (
        largest_changes["mass_change_keV"].abs()
    )

    largest_changes = largest_changes.sort_values(
        "abs_change",
        ascending=False
    )

    print("\nLARGEST AME2026 MASS CHANGES")
    print("=" * 70)

    print(
        largest_changes[columns]
        .head(15)
        .to_string(
            index=False,
            float_format=lambda x: f"{x:.9f}"
        )
    )

    # ==================================
    # Examine unavailable isotopes
    # ==================================

    unavailable = df[
        ~df["mass_available"]
    ]

    print("\nAME2026 UNAVAILABLE SPECIES")
    print("=" * 70)

    print(
        unavailable[[
            "excel_row",
            "species",
            "composition",
            "missing_isotopes"
        ]]
        .head(15)
        .to_string(index=False)
    )

    print("\nDynamic species validation complete.")