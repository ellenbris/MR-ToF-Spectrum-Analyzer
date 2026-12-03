from pathlib import Path
import time

from core.database_storage import DatabaseStorage


class PersistentSpeciesDatabase:
    """
    SQLite-backed species catalogue.

    Provides the same interface required by
    the existing calibration application,
    without reconstructing Excel formulas.
    """

    SUPPORTED_VERSIONS = (
        2026, 2020, 2016, 2013, 2003
    )

    def __init__(self, excel_path):

        self.excel_path = Path(excel_path)
        self.data_dir = self.excel_path.parent

        self.database_path = (
            self.data_dir / "mrtof.sqlite"
        )

        self.storage = DatabaseStorage(
            self.database_path
        )

        # In-memory cache
        self.tables = {}
        self.usable_tables = {}

        self.raw = None
        self.species = None
        self.active_version = None

        self.last_load_seconds = 0.0
        self.last_load_source = None

        self.database_signature = None

    # ==================================
    # Validate persistent storage
    # ==================================

    def validate_database(self):

        if not self.database_path.exists():

            raise FileNotFoundError(
                "The persistent species database "
                "does not exist.\n\n"
                "Run core/database_storage.py "
                "to build it."
            )

        if not self.storage.is_current(
            self.excel_path
        ):

            raise RuntimeError(
                "The persistent database is outdated "
                "or its source files have changed.\n\n"
                "Run core/database_storage.py "
                "to rebuild it."
            )

        stat = self.database_path.stat()

        signature = (
            stat.st_size,
            stat.st_mtime_ns
        )

        # Clear cached tables if the SQLite
        # database has been replaced.
        if signature != self.database_signature:

            self.tables.clear()
            self.usable_tables.clear()

            self.raw = None
            self.species = None
            self.active_version = None

            self.database_signature = signature

    # ==================================
    # Load selected AME catalogue
    # ==================================

    def load(self, version=2020):

        start = time.perf_counter()

        version = int(version)

        if version not in self.SUPPORTED_VERSIONS:

            raise ValueError(
                f"Unsupported AME version: {version}"
            )

        self.validate_database()

        # ------------------------------
        # Reuse an in-memory catalogue
        # ------------------------------

        if version in self.tables:

            self.raw = self.tables[version]

            self.species = (
                self.usable_tables[version]
            )

            self.last_load_source = "Memory"

        # ------------------------------
        # Retrieve catalogue from SQLite
        # ------------------------------

        else:

            complete = self.storage.load_species(
                version=version,
                usable_only=False
            )

            if complete.empty:

                raise RuntimeError(
                    f"AME{version} species table "
                    "is empty."
                )

            required_columns = {
                "excel_row",
                "species",
                "mass_number",
                "element",
                "charge",
                "mass_u",
                "uncertainty_keV",
                "mq",
                "usable",
                "ame_version",
                "validation_status"
            }

            missing_columns = (
                required_columns
                - set(complete.columns)
            )

            if missing_columns:

                raise RuntimeError(
                    "Database is missing columns: "
                    + ", ".join(
                        sorted(missing_columns)
                    )
                )

            if not complete[
                "ame_version"
            ].eq(version).all():

                raise RuntimeError(
                    "Unexpected AME version "
                    "in stored catalogue."
                )

            usable = complete[
                complete["usable"].fillna(False)
            ].copy()

            self.tables[version] = complete

            self.usable_tables[version] = usable

            self.raw = complete
            self.species = usable

            self.last_load_source = "SQLite"

        self.active_version = version

        self.last_load_seconds = (
            time.perf_counter() - start
        )

        print(
            f"AME{version}: "
            f"{len(self.species):,} usable species "
            f"loaded from {self.last_load_source} "
            f"in {self.last_load_seconds:.4f} s"
        )

        return self.species

    # ==================================
    # Species lookup
    # ==================================

    def find_species(self, name):

        if self.species is None:

            raise ValueError(
                "Load an AME evaluation first."
            )

        name = name.strip()

        return self.species[
            self.species["species"] == name
        ].copy()

    def get_isobars(self, mass_number):

        if self.species is None:

            raise ValueError(
                "Load an AME evaluation first."
            )

        return self.species[
            self.species["mass_number"]
            == int(mass_number)
        ].copy()

    # ==================================
    # Atomic mass database access
    # ==================================

    def load_ame(self, version=2020):

        self.validate_database()

        return self.storage.load_ame(version)

    # ==================================
    # Catalogue summary
    # ==================================

    def print_summary(self):

        if self.raw is None:
            return

        print(
            f"\nAME{self.active_version} "
            "PERSISTENT SPECIES CATALOGUE"
        )

        print("=" * 65)

        print(
            "Total entries:",
            len(self.raw)
        )

        print(
            "Usable entries:",
            len(self.species)
        )

        print(
            "Excluded entries:",
            len(self.raw) - len(self.species)
        )

        print(
            "Loading source:",
            self.last_load_source
        )

        print(
            "Loading time:",
            f"{self.last_load_seconds:.4f} s"
        )


# ==================================
# Independent adapter test
# ==================================

if __name__ == "__main__":

    data_dir = (
        Path(__file__).resolve().parents[1]
        / "data"
    )

    excel_files = list(
        data_dir.glob("2025*.xlsm")
    )

    if len(excel_files) != 1:

        raise ValueError(
            "Expected exactly one original "
            "2025 species workbook."
        )

    database = PersistentSpeciesDatabase(
        excel_files[0]
    )

    expected_counts = {
        2026: 23176,
        2020: 23176,
        2016: 22437,
        2013: 21378,
        2003: 20617
    }

    print("PERSISTENT SPECIES ADAPTER TEST")
    print("=" * 65)

    print("\nFIRST ACCESS - SQLITE")

    for version, expected in (
        expected_counts.items()
    ):

        species = database.load(version)

        if len(species) != expected:

            raise RuntimeError(
                f"Unexpected AME{version} "
                f"catalogue count."
            )

    print("\nSECOND ACCESS - MEMORY")

    for version, expected in (
        expected_counts.items()
    ):

        species = database.load(version)

        if len(species) != expected:

            raise RuntimeError(
                f"Unexpected cached AME{version} "
                f"catalogue count."
            )

        if database.last_load_source != "Memory":

            raise RuntimeError(
                "Memory cache was not used."
            )

    print("\nREFERENCE ION VALIDATION")

    database.load(2026)

    for name in (
        "K-39",
        "Ni-58",
        "Rb-85",
        "Cs-133"
    ):

        matches = database.find_species(name)

        if len(matches) != 1:

            raise RuntimeError(
                f"Invalid reference ion: {name}"
            )

        row = matches.iloc[0]

        print(
            f"{name:10s} "
            f"mass = {row['mass_u']:.12f} u | "
            f"m/q = {row['mq']:.12f}"
        )

    print("\nPersistent adapter validation complete.")
