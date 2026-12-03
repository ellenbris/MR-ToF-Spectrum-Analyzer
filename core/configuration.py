import json
import math
import os
import re
import tempfile

from pathlib import Path
from datetime import datetime, timezone


SCHEMA_VERSION = 1

AME_VERSIONS = (
    2026, 2020, 2016, 2013, 2003
)

ION_KEYS = (
    "ioi",
    "ref1",
    "ref2",
    "outside_ref1",
    "outside_ref2"
)


# ==========================================
# Validation helpers
# ==========================================

def validate_number(
    value,
    name,
    minimum=None,
    maximum=None,
    integer=False
):

    if type(value) not in (int, float):

        raise ValueError(
            f"{name} must be numerical."
        )

    if not math.isfinite(value):

        raise ValueError(
            f"{name} must be finite."
        )

    if integer and int(value) != value:

        raise ValueError(
            f"{name} must be an integer."
        )

    if minimum is not None:

        if value < minimum:

            raise ValueError(
                f"{name} must be at least {minimum}."
            )

    if maximum is not None:

        if value > maximum:

            raise ValueError(
                f"{name} cannot exceed {maximum}."
            )

    return int(value) if integer else float(value)


def validate_boolean(value, name):

    if type(value) is not bool:

        raise ValueError(
            f"{name} must be True or False."
        )

    return value


def validate_ion(ion, name):

    if not isinstance(ion, dict):

        raise ValueError(
            f"Invalid ion record: {name}"
        )

    species = ion.get("species")

    if not isinstance(species, str) or not species.strip():

        raise ValueError(
            f"Missing species name: {name}"
        )

    validate_number(
        ion.get("species_id"),
        f"{name} catalogue ID",
        minimum=1,
        integer=True
    )

    validate_number(
        ion.get("charge"),
        f"{name} charge",
        minimum=1,
        integer=True
    )


# ==========================================
# Validate complete configuration
# ==========================================

def validate_configuration(config):

    if not isinstance(config, dict):

        raise ValueError(
            "Configuration must be a JSON object."
        )

    if (
        type(config.get("schema_version")) is not int
        or config["schema_version"] != SCHEMA_VERSION
    ):

        raise ValueError(
            "Unsupported configuration version."
        )

    calibration = config.get("calibration")

    if not isinstance(calibration, dict):

        raise ValueError(
            "Calibration parameters are missing."
        )

    version = calibration.get("ame_version")

    if (
        type(version) is not int
        or version not in AME_VERSIONS
    ):

        raise ValueError(
            f"Unsupported AME evaluation: {version}"
        )

    # ======================================
    # Selected ion identities
    # ======================================

    for key in ION_KEYS:

        validate_ion(
            calibration.get(key),
            key
        )

    # ======================================
    # Revolution counts
    # ======================================

    validate_number(
        calibration.get("revolutions"),
        "Requested revolutions",
        minimum=0,
        maximum=100000,
        integer=True
    )

    validate_number(
        calibration.get("calibration_revolutions"),
        "Calibration revolutions",
        minimum=1,
        maximum=100000,
        integer=True
    )

    # ======================================
    # Reference flight times
    # ======================================

    tof_keys = (
        "ref1_tof_us",
        "ref2_tof_us",
        "outside_tof1_us",
        "outside_tof2_us"
    )

    for key in tof_keys:

        validate_number(
            calibration.get(key),
            key,
            minimum=1e-9,
            maximum=1e9
        )

    # ======================================
    # Optional experimental spectrum
    # ======================================

    spectrum = config.get("spectrum")

    if spectrum is None:

        return True

    if not isinstance(spectrum, dict):

        raise ValueError(
            "Invalid spectrum configuration."
        )

    file_path = spectrum.get("file_path")

    if file_path is not None:

        if (
            not isinstance(file_path, str)
            or not file_path.strip()
        ):

            raise ValueError(
                "Invalid experimental file path."
            )

    validate_number(
        spectrum.get("bin_width_ns"),
        "Bin width",
        minimum=0.1,
        maximum=1000
    )

    validate_number(
        spectrum.get("check_tof_ns"),
        "Check ToF",
        minimum=0,
        maximum=1e12
    )

    validate_number(
        spectrum.get("tolerance_ns"),
        "Search tolerance",
        minimum=0,
        maximum=1e9
    )

    validate_boolean(
        spectrum.get("log_scale"),
        "Log scale"
    )

    validate_boolean(
        spectrum.get("isobars_only"),
        "Isobars only"
    )

    # ======================================
    # Optional plot zoom ranges
    # ======================================

    for key in ("x_range", "y_range"):

        bounds = spectrum.get(key)

        if bounds is None:

            continue

        if not isinstance(bounds, list) or len(bounds) != 2:

            raise ValueError(
                f"Invalid plot range: {key}"
            )

        lower = validate_number(
            bounds[0],
            f"{key} lower bound"
        )

        upper = validate_number(
            bounds[1],
            f"{key} upper bound"
        )

        if lower >= upper:

            raise ValueError(
                f"Invalid plot range: {key}"
            )

    # ======================================
    # Active species overlays
    # ======================================

    overlays = spectrum.get(
        "overlays",
        []
    )

    if not isinstance(overlays, list):

        raise ValueError(
            "Overlays must be a list."
        )

    seen_ids = set()

    for overlay in overlays:

        validate_ion(
            overlay,
            "Overlay"
        )

        species_id = overlay["species_id"]

        if species_id in seen_ids:

            raise ValueError(
                f"Duplicate overlay ID: {species_id}"
            )

        seen_ids.add(species_id)

        color = overlay.get("color")

        if (
            not isinstance(color, str)
            or re.fullmatch(
                r"#[0-9a-fA-F]{6}",
                color
            ) is None
        ):

            raise ValueError(
                f"Invalid overlay color: {color}"
            )

        validate_boolean(
            overlay.get("visible"),
            "Overlay visibility"
        )

    return True


# ==========================================
# Construct configuration
# ==========================================

def create_configuration(
    calibration,
    spectrum=None
):

    config = {
        "schema_version": SCHEMA_VERSION,

        "application": "MR-ToF Analysis",

        "saved_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "calibration": calibration,

        "spectrum": spectrum
    }

    validate_configuration(config)

    return config


# ==========================================
# Save configuration safely
# ==========================================

def save_configuration(path, config):

    validate_configuration(config)

    path = Path(path)

    if path.suffix.lower() != ".json":

        path = path.with_suffix(".json")

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = None

    try:

        # Write to a temporary file first.
        # Protect an existing configuration
        # if saving fails halfway through.

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False
        ) as file:

            temporary_path = Path(file.name)

            json.dump(
                config,
                file,
                indent=4,
                ensure_ascii=False,
                allow_nan=False
            )

            file.write("\n")

            file.flush()

            os.fsync(file.fileno())

        # Replace only after writing succeeds.

        os.replace(
            temporary_path,
            path
        )

    finally:

        if temporary_path is not None:

            if temporary_path.exists():

                temporary_path.unlink()

    return path


# ==========================================
# Load configuration
# ==========================================

def load_configuration(path):

    path = Path(path)

    if not path.is_file():

        raise FileNotFoundError(
            f"Configuration not found: {path}"
        )

    def reject_constant(value):

        raise ValueError(
            f"Invalid JSON numerical value: {value}"
        )

    with path.open(
        "r",
        encoding="utf-8"
    ) as file:

        config = json.load(
            file,
            parse_constant=reject_constant
        )

    validate_configuration(config)

    return config


# ==========================================
# Standalone configuration self-tests
# ==========================================

def test_configuration():

    from copy import deepcopy

    print("CONFIGURATION SELF-TEST")
    print("=" * 65)

    # These IDs are illustrative.
    # Actual configurations will use the
    # scientific database's catalogue IDs.

    rb = {
        "species_id": 101,
        "species": "Rb-85",
        "charge": 1
    }

    cs = {
        "species_id": 102,
        "species": "Cs-133",
        "charge": 1
    }

    # ======================================
    # Hg experimental calibration
    # ======================================

    calibration = {
        "ame_version": 2026,

        "ioi": cs.copy(),

        "revolutions": 2000,

        "ref1": rb.copy(),
        "ref2": cs.copy(),

        "ref1_tof_us": 44363.462,
        "ref2_tof_us": 55502.6226,

        "calibration_revolutions": 2000,

        "outside_ref1": rb.copy(),
        "outside_ref2": cs.copy(),

        "outside_tof1_us": 34.2237,
        "outside_tof2_us": 42.6848
    }

    # ======================================
    # Spectrum settings
    # ======================================

    spectrum = {
        "file_path": "data/2024_10_Hg_079.lst",

        "bin_width_ns": 2.0,

        "log_scale": False,

        "check_tof_ns": 55502730.0,

        "tolerance_ns": 200.0,

        "isobars_only": False,

        "x_range": [
            55502430.0,
            55503030.0
        ],

        "y_range": [
            0.0,
            1000.0
        ],

        "overlays": [
            {
                **cs,

                "color": "#60a5fa",

                "visible": True
            },

            {
                **rb,

                "color": "#f59e0b",

                "visible": False
            }
        ]
    }

    config = create_configuration(
        calibration,
        spectrum
    )

    print("Configuration creation: PASS")

    # ======================================
    # Test files in temporary directory
    # ======================================

    with tempfile.TemporaryDirectory() as folder:

        path = Path(folder) / "hg_test.json"

        save_configuration(
            path,
            config
        )

        assert path.is_file()

        print("JSON file saving: PASS")

        restored = load_configuration(path)

        assert restored == config

        print("Complete save/load round trip: EXACT MATCH")

        # ==================================
        # Calibration-only configuration
        # ==================================

        calibration_only = create_configuration(
            calibration
        )

        path2 = save_configuration(
            Path(folder) / "calibration_only",
            calibration_only
        )

        assert path2.suffix == ".json"

        restored = load_configuration(path2)

        assert restored == calibration_only

        assert restored["spectrum"] is None

        print("Calibration-only saving: PASS")

        # ==================================
        # Overwrite an existing file
        # ==================================

        modified = deepcopy(config)

        modified["spectrum"][
            "bin_width_ns"
        ] = 5.0

        save_configuration(
            path,
            modified
        )

        assert load_configuration(
            path
        ) == modified

        print("Existing file replacement: PASS")

        # ==================================
        # Invalid configuration tests
        # ==================================

        invalid_configs = []

        invalid = deepcopy(config)

        invalid["schema_version"] = 999

        invalid_configs.append(
            ("Unsupported version", invalid)
        )

        invalid = deepcopy(config)

        invalid["calibration"][
            "ame_version"
        ] = 1900

        invalid_configs.append(
            ("Invalid AME", invalid)
        )

        invalid = deepcopy(config)

        invalid["calibration"][
            "ref1_tof_us"
        ] = -1

        invalid_configs.append(
            ("Negative reference ToF", invalid)
        )

        invalid = deepcopy(config)

        invalid["calibration"][
            "revolutions"
        ] = 2.5

        invalid_configs.append(
            ("Fractional revolutions", invalid)
        )

        invalid = deepcopy(config)

        invalid["calibration"][
            "ioi"
        ]["charge"] = 0

        invalid_configs.append(
            ("Invalid ion charge", invalid)
        )

        invalid = deepcopy(config)

        invalid["spectrum"][
            "bin_width_ns"
        ] = 0

        invalid_configs.append(
            ("Invalid bin width", invalid)
        )

        invalid = deepcopy(config)

        invalid["spectrum"][
            "x_range"
        ] = [100, 50]

        invalid_configs.append(
            ("Invalid zoom range", invalid)
        )

        invalid = deepcopy(config)

        invalid["spectrum"][
            "overlays"
        ][0]["color"] = "invalid_color"

        invalid_configs.append(
            ("Invalid overlay color", invalid)
        )

        invalid = deepcopy(config)

        invalid["spectrum"][
            "overlays"
        ].append(
            invalid["spectrum"]["overlays"][0].copy()
        )

        invalid_configs.append(
            ("Duplicate overlay", invalid)
        )

        for name, invalid in invalid_configs:

            try:

                save_configuration(
                    path,
                    invalid
                )

            except ValueError:

                print(f"{name} rejection: PASS")

            else:

                raise AssertionError(
                    f"{name} was accepted."
                )

        # Invalid saves must not overwrite
        # an existing valid configuration.

        assert load_configuration(path) == modified

        print("Existing configuration protection: PASS")

        # ==================================
        # Missing file
        # ==================================

        try:

            load_configuration(
                Path(folder) / "missing.json"
            )

        except FileNotFoundError:

            print("Missing file detection: PASS")

        else:

            raise AssertionError(
                "Missing file was accepted."
            )

        # ==================================
        # Corrupted JSON
        # ==================================

        corrupted = Path(folder) / "corrupted.json"

        corrupted.write_text(
            "{invalid JSON",
            encoding="utf-8"
        )

        try:

            load_configuration(corrupted)

        except ValueError:

            print("Corrupted JSON detection: PASS")

        else:

            raise AssertionError(
                "Corrupted file was accepted."
            )

    print(
        "\nAll configuration self-tests passed."
    )

    print(
        "No experimental files or databases modified."
    )


if __name__ == "__main__":

    test_configuration()