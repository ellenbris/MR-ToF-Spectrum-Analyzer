from pathlib import Path

import hashlib
import json
import sqlite3
import time

import numpy as np
import pandas as pd

from core.dynamic_species import DynamicSpeciesDatabase


class DatabaseStorage:
    """
    Persistent SQLite storage for atomic masses,
    species definitions and calculated catalogues.
    """

    SCHEMA_VERSION = 1

    AME_VERSIONS = (
        2026, 2020, 2016, 2013, 2003
    )

    BOOLEAN_COLUMNS = (
        "mass_estimated",
        "mass_available",
        "nominal_A_valid",
        "contains_neutron",
        "isomer_offset_unverified",
        "usable"
    )

    JSON_COLUMNS = (
        "atoms",
    )

    def __init__(self, database_path):

        self.database_path = Path(database_path)

    # ==================================
    # Database connection
    # ==================================

    def connect(self):

        return sqlite3.connect(
            str(self.database_path),
            timeout=30
        )

    # ==================================
    # Source file tracking
    # ==================================

    @staticmethod
    def calculate_file_hash(file_path):

        hasher = hashlib.sha256()

        with Path(file_path).open("rb") as file:

            while True:

                block = file.read(1024 * 1024)

                if not block:
                    break

                hasher.update(block)

        return hasher.hexdigest()

    def get_source_manifest(self, excel_path):

        excel_path = Path(excel_path)
        data_dir = excel_path.parent

        core_dir = Path(
            __file__
        ).resolve().parent

        source_files = [
            excel_path,
            data_dir / "AME16.txt",
            data_dir / "AME26.txt",
            core_dir / "mass_database.py",
            core_dir / "species_database.py",
            core_dir / "species_composition.py",
            core_dir / "dynamic_species.py",
            core_dir / "calibration.py",
            core_dir / "database_storage.py"
        ]

        manifest = {}

        for path in source_files:

            if not path.exists():

                raise FileNotFoundError(
                    f"Required source not found: {path}"
                )

            manifest[path.name] = {
                "size_bytes": path.stat().st_size,
                "sha256": self.calculate_file_hash(path)
            }

        return manifest

    # ==================================
    # DataFrame serialisation
    # ==================================

    def prepare_dataframe(self, dataframe):
        """Convert pandas values into SQLite values."""

        df = dataframe.copy()

        for column in self.JSON_COLUMNS:

            if column in df.columns:

                df[column] = df[column].apply(
                    lambda value: (
                        json.dumps(value)
                        if isinstance(
                            value,
                            (tuple, list, dict)
                        )
                        else None
                    )
                )

        for column in self.BOOLEAN_COLUMNS:

            if column in df.columns:

                df[column] = (
                    df[column]
                    .astype("boolean")
                    .astype("Int64")
                )

        return df

    def restore_dataframe(self, dataframe):
        """Restore scientific data types."""

        df = dataframe.copy()

        for column in self.JSON_COLUMNS:

            if column in df.columns:

                df[column] = df[column].apply(
                    lambda value: (
                        tuple(
                            tuple(atom)
                            for atom in json.loads(value)
                        )
                        if isinstance(value, str)
                        else None
                    )
                )

        for column in self.BOOLEAN_COLUMNS:

            if column in df.columns:

                df[column] = (
                    df[column].astype("boolean")
                )

        return df

    # ==================================
    # Database writing
    # ==================================

    def write_dataframe(
        self,
        connection,
        table_name,
        dataframe
    ):

        prepared = self.prepare_dataframe(
            dataframe
        )

        prepared.to_sql(
            table_name,
            connection,
            if_exists="replace",
            index=False,
            chunksize=1000
        )

    # ==================================
    # Build complete database
    # ==================================

    def build(self, excel_path):

        start_time = time.perf_counter()

        excel_path = Path(excel_path)

        manifest = self.get_source_manifest(
            excel_path
        )

        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        temporary_path = (
            self.database_path.with_suffix(
                ".building.sqlite"
            )
        )

        if temporary_path.exists():

            temporary_path.unlink()

        connection = None

        try:

            connection = sqlite3.connect(
                str(temporary_path)
            )

            print("BUILDING PERSISTENT DATABASE")
            print("=" * 70)

            print(
                "Source workbook:",
                excel_path.name
            )

            print(
                "Destination:",
                self.database_path
            )

            dynamic_db = DynamicSpeciesDatabase(
                excel_path
            )

            # ------------------------------
            # Original species definitions
            # ------------------------------

            print(
                "\nExtracting species definitions..."
            )

            definition_start = time.perf_counter()

            dynamic_db.load_definitions()

            original = dynamic_db.original_species
            compositions = dynamic_db.compositions

            self.write_dataframe(
                connection,
                "original_species",
                original
            )

            self.write_dataframe(
                connection,
                "species_compositions",
                compositions
            )

            print(
                "Definitions stored:",
                len(compositions)
            )

            print(
                "Definition preparation time:",
                f"{time.perf_counter() - definition_start:.3f} s"
            )

            # ------------------------------
            # AME-specific databases
            # ------------------------------

            summary = []

            for version in self.AME_VERSIONS:

                version_start = time.perf_counter()

                print(
                    f"\nPreparing AME{version}..."
                )

                usable = dynamic_db.load(version)

                atomic = (
                    dynamic_db.mass_database
                    .load_ame(version)
                )

                complete = dynamic_db.raw

                raw_atomic = (
                    dynamic_db.mass_database.tables[
                        f"AME{version}_raw"
                    ]
                )

                tables = {
                    f"atomic_{version}": atomic,

                    f"atomic_raw_{version}":
                        raw_atomic,

                    f"species_{version}":
                        complete
                }

                for name, table in tables.items():

                    self.write_dataframe(
                        connection,
                        name,
                        table
                    )

                # --------------------------
                # Create search indices
                # --------------------------

                connection.execute(
                    f"""
                    CREATE UNIQUE INDEX
                    idx_atomic_{version}_isotope
                    ON atomic_{version}(isotope)
                    """
                )

                connection.execute(
                    f"""
                    CREATE UNIQUE INDEX
                    idx_species_{version}_row
                    ON species_{version}(excel_row)
                    """
                )

                for column in (
                    "species",
                    "mass_number",
                    "usable"
                ):

                    connection.execute(
                        f"""
                        CREATE INDEX
                        idx_species_{version}_{column}
                        ON species_{version}({column})
                        """
                    )

                elapsed = (
                    time.perf_counter()
                    - version_start
                )

                summary.append({
                    "ame_version": version,
                    "atomic_entries": len(atomic),
                    "species_entries": len(complete),
                    "usable_entries": len(usable),
                    "build_seconds": elapsed
                })

                print(f"AME{version} stored:")

                print(
                    "  Atomic entries:",
                    len(atomic)
                )

                print(
                    "  Species entries:",
                    len(complete)
                )

                print(
                    "  Usable species:",
                    len(usable)
                )

                print(
                    "  Preparation time:",
                    f"{elapsed:.3f} s"
                )

            # ------------------------------
            # Store metadata
            # ------------------------------

            summary_df = pd.DataFrame(summary)

            self.write_dataframe(
                connection,
                "database_summary",
                summary_df
            )

            metadata = {
                "schema_version":
                    self.SCHEMA_VERSION,

                "source_manifest":
                    manifest,

                "source_workbook":
                    excel_path.name,

                "ame_versions":
                    list(self.AME_VERSIONS)
            }

            connection.execute(
                """
                CREATE TABLE metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

            connection.executemany(
                """
                INSERT INTO metadata
                (key, value)
                VALUES (?, ?)
                """,
                [
                    (key, json.dumps(value))
                    for key, value in metadata.items()
                ]
            )

            connection.commit()

            # ------------------------------
            # SQLite integrity validation
            # ------------------------------

            integrity = connection.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

            if integrity != "ok":

                raise RuntimeError(
                    f"Database integrity check "
                    f"failed: {integrity}"
                )

            print("\nSQLite integrity check: OK")

            # ------------------------------
            # Scientific validation
            # ------------------------------

            self.validate_roundtrip(
                connection,
                dynamic_db
            )

            final_manifest = (
                self.get_source_manifest(
                    excel_path
                )
            )

            if final_manifest != manifest:

                raise RuntimeError(
                    "Source files changed during "
                    "database preparation."
                )

            connection.close()
            connection = None

            # Install only a validated database

            temporary_path.replace(
                self.database_path
            )

            elapsed = (
                time.perf_counter() - start_time
            )

            size_mb = (
                self.database_path.stat().st_size
                / (1024 ** 2)
            )

            print("\nDATABASE BUILD COMPLETE")
            print("=" * 70)

            print(
                summary_df.to_string(index=False)
            )

            print(
                "\nTotal build time:",
                f"{elapsed:.3f} s"
            )

            print(
                "Database size:",
                f"{size_mb:.2f} MB"
            )

        except Exception:

            if connection is not None:

                connection.close()

            if temporary_path.exists():

                temporary_path.unlink()

            raise

    # ==================================
    # Scientific round-trip validation
    # ==================================

    def validate_roundtrip(
        self,
        connection,
        dynamic_db
    ):

        print("\nSCIENTIFIC DATA VALIDATION")
        print("=" * 70)

        definition_tables = {
            "original_species":
                dynamic_db.original_species,

            "species_compositions":
                dynamic_db.compositions
        }

        for name, expected in (
            definition_tables.items()
        ):

            self.validate_table(
                connection,
                name,
                expected
            )

        for version in self.AME_VERSIONS:

            tables = {
                f"atomic_{version}":
                    dynamic_db.mass_database.tables[
                        f"AME{version}"
                    ],

                f"atomic_raw_{version}":
                    dynamic_db.mass_database.tables[
                        f"AME{version}_raw"
                    ],

                f"species_{version}":
                    dynamic_db.tables[version]
            }

            for name, expected in tables.items():

                self.validate_table(
                    connection,
                    name,
                    expected
                )

        print(
            "\nAll scientific tables passed "
            "exact round-trip validation."
        )

    def validate_table(
        self,
        connection,
        table_name,
        expected
    ):

        restored = pd.read_sql_query(
            f"SELECT * FROM {table_name} "
            "ORDER BY rowid",
            connection
        )

        restored = self.restore_dataframe(
            restored
        )

        try:

            self.assert_tables_equal(
                expected,
                restored
            )

        except AssertionError as error:

            raise AssertionError(
                f"Validation failed in table "
                f"'{table_name}':\n{error}"
            ) from error

        print(
            f"{table_name}: PASS | "
            f"{len(expected):,} entries"
        )

    @staticmethod
    def assert_tables_equal(expected, restored):
        """
        Compare scientific tables exactly.

        Missing values may have different Python
        representations after SQLite storage.

        Their locations must nevertheless be
        identical. All non-missing values must
        match exactly.
        """

        expected = expected.reset_index(drop=True)
        restored = restored.reset_index(drop=True)

        # ------------------------------
        # Check table dimensions
        # ------------------------------

        if expected.shape != restored.shape:

            raise AssertionError(
                "Table dimensions differ: "
                f"{expected.shape} vs "
                f"{restored.shape}"
            )

        if list(expected.columns) != list(
            restored.columns
        ):

            raise AssertionError(
                "Table column names or order differ."
            )

        # ------------------------------
        # Check every column separately
        # ------------------------------

        for column in expected.columns:

            left = expected[column]
            right = restored[column]

            left_missing = left.isna().to_numpy()
            right_missing = right.isna().to_numpy()

            # Missing values must occur in exactly
            # the same locations.

            if not np.array_equal(
                left_missing,
                right_missing
            ):

                mismatch_rows = np.flatnonzero(
                    left_missing != right_missing
                )

                raise AssertionError(
                    f"Column '{column}' has "
                    f"different missing-value locations. "
                    f"First affected rows: "
                    f"{mismatch_rows[:10].tolist()}"
                )

            # Compare only non-missing values.
            # This safely handles pd.NA, None and NaN.

            left_valid = left[
                ~left_missing
            ].reset_index(drop=True)

            right_valid = right[
                ~right_missing
            ].reset_index(drop=True)

            # Compare actual values exactly.
            # Object conversion preserves the stored
            # Python values, including isotope tuples.

            left_valid = left_valid.astype(object)
            right_valid = right_valid.astype(object)

            pd.testing.assert_series_equal(
                left_valid,
                right_valid,
                check_dtype=False,
                check_exact=True,
                check_names=False,
                obj=f"Column '{column}'"
            )

    # ==================================
    # Database freshness
    # ==================================

    def read_metadata(self):

        if not self.database_path.exists():

            raise FileNotFoundError(
                self.database_path
            )

        connection = self.connect()

        try:

            rows = connection.execute(
                """
                SELECT key, value
                FROM metadata
                """
            ).fetchall()

            return {
                key: json.loads(value)
                for key, value in rows
            }

        finally:

            connection.close()

    def is_current(self, excel_path):

        if not self.database_path.exists():

            return False

        try:

            metadata = self.read_metadata()

            if (
                metadata.get("schema_version")
                != self.SCHEMA_VERSION
            ):

                return False

            current_manifest = (
                self.get_source_manifest(
                    excel_path
                )
            )

            return (
                metadata.get("source_manifest")
                == current_manifest
            )

        except (
            sqlite3.Error,
            OSError,
            ValueError,
            KeyError
        ):

            return False

    # ==================================
    # Read saved tables
    # ==================================

    def read_table(
        self,
        table_name,
        usable_only=False
    ):

        if not self.database_path.exists():

            raise FileNotFoundError(
                self.database_path
            )

        allowed_tables = {
            "original_species",
            "species_compositions",
            "database_summary"
        }

        for version in self.AME_VERSIONS:

            allowed_tables.update({
                f"atomic_{version}",
                f"atomic_raw_{version}",
                f"species_{version}"
            })

        if table_name not in allowed_tables:

            raise ValueError(
                f"Unknown database table: "
                f"{table_name}"
            )

        query = f"SELECT * FROM {table_name}"

        if usable_only:

            valid_species_tables = {
                f"species_{version}"
                for version in self.AME_VERSIONS
            }

            if table_name not in valid_species_tables:

                raise ValueError(
                    "Usable filtering is only "
                    "supported for AME species tables."
                )

            query += " WHERE usable = 1"

        query += " ORDER BY rowid"

        connection = self.connect()

        try:

            df = pd.read_sql_query(
                query,
                connection
            )

            return self.restore_dataframe(df)

        finally:

            connection.close()

    def load_ame(self, version=2020):

        version = int(version)

        if version not in self.AME_VERSIONS:

            raise ValueError(
                f"Unsupported AME version: {version}"
            )

        return self.read_table(
            f"atomic_{version}"
        )

    def load_species(
        self,
        version=2020,
        usable_only=True
    ):

        version = int(version)

        if version not in self.AME_VERSIONS:

            raise ValueError(
                f"Unsupported AME version: {version}"
            )

        return self.read_table(
            f"species_{version}",
            usable_only=usable_only
        )


# ==================================
# Test missing-value validation
# ==================================

def test_validation():

    original = pd.DataFrame({
        "element": pd.Series(
            ["H", pd.NA, "He"],
            dtype="string"
        ),
        "mass_u": [
            1.007825031910,
            np.nan,
            4.002603254650
        ],
        "atoms": [
            (("AME2026", 1, "H"),),
            None,
            (("AME2026", 4, "He"),)
        ]
    })

    restored = pd.DataFrame({
        "element": ["H", None, "He"],
        "mass_u": [
            1.007825031910,
            np.nan,
            4.002603254650
        ],
        "atoms": [
            (("AME2026", 1, "H"),),
            None,
            (("AME2026", 4, "He"),)
        ]
    })

    # Equivalent missing-value representations
    # must pass.

    DatabaseStorage.assert_tables_equal(
        original,
        restored
    )

    # A genuine numerical change must fail.

    incorrect = restored.copy()

    incorrect.loc[0, "mass_u"] += 1e-12

    try:

        DatabaseStorage.assert_tables_equal(
            original,
            incorrect
        )

    except AssertionError:

        pass

    else:

        raise RuntimeError(
            "Validation failed to detect "
            "an altered atomic mass."
        )

    # A change in missing-value location must fail.

    incorrect = restored.copy()
    incorrect.loc[1, "element"] = "H"

    try:

        DatabaseStorage.assert_tables_equal(
            original,
            incorrect
        )

    except AssertionError:

        pass

    else:

        raise RuntimeError(
            "Validation failed to detect "
            "an altered missing value."
        )

    print(
        "Validation self-test: PASS"
    )


# ==================================
# Independent build and speed test
# ==================================

if __name__ == "__main__":

    test_validation()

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
            "2025 Excel workbook."
        )

    excel_path = excel_files[0]

    database_path = (
        data_dir / "mrtof.sqlite"
    )

    storage = DatabaseStorage(
        database_path
    )

    # ------------------------------
    # Build only when necessary
    # ------------------------------

    start = time.perf_counter()

    current = storage.is_current(
        excel_path
    )

    print(
        "Database freshness check:",
        f"{time.perf_counter() - start:.3f} s"
    )

    if current:

        print(
            "\nExisting SQLite database is current."
        )

        print(
            "No Excel reconstruction required."
        )

    else:

        storage.build(excel_path)

    # ------------------------------
    # Measure database loading speed
    # ------------------------------

    print(
        "\nPERSISTENT DATABASE LOADING TEST"
    )

    print("=" * 70)

    for version in storage.AME_VERSIONS:

        atomic_start = time.perf_counter()

        atomic = storage.load_ame(
            version
        )

        atomic_elapsed = (
            time.perf_counter()
            - atomic_start
        )

        species_start = time.perf_counter()

        species = storage.load_species(
            version
        )

        species_elapsed = (
            time.perf_counter()
            - species_start
        )

        print(f"\nAME{version}")

        print(
            "  Atomic entries:",
            len(atomic)
        )

        print(
            "  Atomic loading time:",
            f"{atomic_elapsed:.4f} s"
        )

        print(
            "  Usable species:",
            len(species)
        )

        print(
            "  Species loading time:",
            f"{species_elapsed:.4f} s"
        )

        print(
            "  Total loading time:",
            f"{atomic_elapsed + species_elapsed:.4f} s"
        )

    # ------------------------------
    # Verify restored species
    # ------------------------------

    species = storage.load_species(
        version=2026
    )

    test_species = [
        "K-39",
        "Ni-58",
        "Rb-85",
        "Cs-133",
        "RbFF-127",
        "TcFO-127",
        "CC-133",
        "Zn-m-79"
    ]

    print("\nRESTORED AME2026 SPECIES")
    print("=" * 70)

    columns = [
        "species",
        "composition",
        "mass_u",
        "uncertainty_u",
        "mq",
        "validation_status"
    ]

    print(
        species[
            species["species"].isin(test_species)
        ][columns].to_string(
            index=False,
            float_format=lambda x: f"{x:.12f}"
        )
    )

    print(
        "\nDatabase storage validation complete."
    )
