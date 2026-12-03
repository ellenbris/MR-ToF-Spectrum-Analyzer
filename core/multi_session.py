import json
import os
import re
import tempfile

from pathlib import Path

from core.configuration import (
    create_configuration,
    validate_configuration
)


# ==========================================
# Default display settings
# ==========================================

DEFAULT_PRIMARY_COLOR = "#dce5ef"


# ==========================================
# Validate experimental file paths
# ==========================================

def path_identity(file_path):

    return os.path.normcase(
        str(
            Path(file_path).expanduser().resolve()
        )
    )


# ==========================================
# Validate spectrum colour
# ==========================================

def validate_spectrum_color(color):

    if not isinstance(color, str):

        raise ValueError(
            "Spectrum colour must be a string."
        )

    if re.fullmatch(
        r"#[0-9a-fA-F]{6}",
        color
    ) is None:

        raise ValueError(
            f"Invalid spectrum colour: {color}"
        )

    return color.lower()


# ==========================================
# Validate boolean values
# ==========================================

def require_boolean(value, name):

    if type(value) is not bool:

        raise ValueError(
            f"{name} must be True or False."
        )

    return value


# ==========================================
# Validate individual spectrum record
# ==========================================

def validate_spectrum_record(record):

    if not isinstance(record, dict):

        raise ValueError(
            "Invalid experimental spectrum record."
        )

    required = {
        "file_path",
        "color",
        "visible",
        "primary"
    }

    missing = required - set(record)

    if missing:

        raise ValueError(
            "Missing experimental spectrum fields: "
            + ", ".join(sorted(missing))
        )

    file_path = record["file_path"]

    if (
        not isinstance(file_path, str)
        or not file_path.strip()
        or "\x00" in file_path
    ):

        raise ValueError(
            "Invalid experimental file path."
        )

    return {
        "file_path": file_path,

        "color": validate_spectrum_color(
            record["color"]
        ),

        "visible": require_boolean(
            record["visible"],
            "Spectrum visibility"
        ),

        "primary": require_boolean(
            record["primary"],
            "Primary spectrum flag"
        )
    }


# ==========================================
# Read and validate experimental spectra
# ==========================================

def get_saved_spectra(spectrum_config):

    if not isinstance(spectrum_config, dict):

        raise ValueError(
            "Session does not contain "
            "experimental spectrum settings."
        )

    primary_path = spectrum_config.get(
        "file_path"
    )

    if (
        not isinstance(primary_path, str)
        or not primary_path.strip()
    ):

        raise ValueError(
            "Session does not contain "
            "a primary experimental file."
        )

    # ======================================
    # Backward compatibility
    # ======================================

    if "spectra" not in spectrum_config:

        if "normalised" in spectrum_config:

            raise ValueError(
                "Incomplete multiple-spectrum "
                "session configuration."
            )

        return [
            {
                "file_path": primary_path,
                "color": DEFAULT_PRIMARY_COLOR,
                "visible": True,
                "primary": True
            }
        ]

    # ======================================
    # Multiple-spectrum configuration
    # ======================================

    spectra = spectrum_config["spectra"]

    if not isinstance(spectra, list):

        raise ValueError(
            "Experimental spectra must be a list."
        )

    if not spectra:

        raise ValueError(
            "No experimental spectra in session."
        )

    if "normalised" not in spectrum_config:

        raise ValueError(
            "Missing normalisation setting."
        )

    require_boolean(
        spectrum_config["normalised"],
        "Normalisation"
    )

    validated = []

    used_paths = set()

    primary_count = 0

    for saved in spectra:

        record = validate_spectrum_record(
            saved
        )

        identity = path_identity(
            record["file_path"]
        )

        if identity in used_paths:

            raise ValueError(
                "Duplicate experimental file "
                "in session:\n"
                + record["file_path"]
            )

        used_paths.add(identity)

        if record["primary"]:

            primary_count += 1

            if identity != path_identity(
                primary_path
            ):

                raise ValueError(
                    "Primary spectrum path "
                    "does not match the session "
                    "experimental file."
                )

        validated.append(record)

    if primary_count != 1:

        raise ValueError(
            "A session must contain exactly "
            "one primary experimental spectrum."
        )

    # Ensure that the primary spectrum
    # is always restored first.

    primary = [
        record
        for record in validated
        if record["primary"]
    ]

    comparisons = [
        record
        for record in validated
        if not record["primary"]
    ]

    return primary + comparisons


# ==========================================
# Read saved normalisation setting
# ==========================================

def get_saved_normalisation(spectrum_config):

    return require_boolean(
        spectrum_config.get(
            "normalised",
            False
        ),
        "Normalisation"
    )


# ==========================================
# Extract original configuration fields
# ==========================================

def get_base_configuration(config):

    if not isinstance(config, dict):

        raise ValueError(
            "Invalid session configuration."
        )

    base = dict(config)

    spectrum = base.get("spectrum")

    if isinstance(spectrum, dict):

        spectrum = dict(spectrum)

        spectrum.pop("spectra", None)

        spectrum.pop("normalised", None)

        base["spectrum"] = spectrum

    return base


# ==========================================
# Validate complete session
# ==========================================

def validate_multi_session(config):

    # Reuse all existing validation
    # for calibration, zoom, overlays,
    # bin width and other settings.

    validate_configuration(
        get_base_configuration(config)
    )

    spectrum = config.get("spectrum")

    if spectrum is None:

        raise ValueError(
            "This file contains calibration "
            "settings but no experimental session."
        )

    get_saved_spectra(spectrum)

    get_saved_normalisation(spectrum)

    return True


# ==========================================
# Create multiple-spectrum session
# ==========================================

def create_multi_session(
    calibration,
    spectrum,
    spectra,
    normalised=False
):

    base_spectrum = dict(spectrum)

    base_spectrum.pop("spectra", None)

    base_spectrum.pop("normalised", None)

    config = create_configuration(
        calibration=calibration,
        spectrum=base_spectrum
    )

    config["spectrum"]["spectra"] = [
        dict(record)
        for record in spectra
    ]

    config["spectrum"]["normalised"] = (
        require_boolean(
            normalised,
            "Normalisation"
        )
    )

    validate_multi_session(config)

    return config


# ==========================================
# Atomically save session JSON
# ==========================================

def save_multi_session(file_path, config):

    validate_multi_session(config)

    path = Path(file_path).expanduser()

    if path.suffix.lower() != ".json":

        path = Path(
            str(path) + ".json"
        )

    path = path.resolve()

    if not path.parent.is_dir():

        raise FileNotFoundError(
            f"Session folder not found:\n"
            f"{path.parent}"
        )

    temporary_path = None

    try:

        with tempfile.NamedTemporaryFile(
            mode="w",

            encoding="utf-8",

            dir=path.parent,

            prefix=path.stem + "_",

            suffix=".tmp",

            delete=False

        ) as temporary_file:

            temporary_path = Path(
                temporary_file.name
            )

            json.dump(
                config,
                temporary_file,

                indent=4,

                ensure_ascii=False,

                allow_nan=False
            )

            temporary_file.write("\n")

            temporary_file.flush()

            os.fsync(
                temporary_file.fileno()
            )

        # The original session file is
        # replaced only after a successful write.

        os.replace(
            temporary_path,
            path
        )

    finally:

        if (
            temporary_path is not None
            and temporary_path.exists()
        ):

            temporary_path.unlink()

    return path


# ==========================================
# Reject invalid JSON numerical values
# ==========================================

def reject_invalid_json_constant(value):

    raise ValueError(
        f"Invalid JSON numerical value: {value}"
    )


# ==========================================
# Load multiple-spectrum session
# ==========================================

def load_multi_session(file_path):

    path = Path(file_path).expanduser().resolve()

    if not path.is_file():

        raise FileNotFoundError(
            f"Session file not found:\n{path}"
        )

    with path.open(
        "r",
        encoding="utf-8"
    ) as session_file:

        config = json.load(
            session_file,

            parse_constant=(
                reject_invalid_json_constant
            )
        )

    validate_multi_session(config)

    return config


# ==========================================
# Standalone validation tests
# ==========================================

def test_multi_session():

    from copy import deepcopy

    print("MULTIPLE-SPECTRUM SESSION SELF-TEST")
    print("=" * 65)

    # ======================================
    # Example calibration
    # ======================================

    calibration = {

        "ame_version": 2026,

        "ioi": {
            "species_id": 1683,
            "species": "Cs-133",
            "charge": 1
        },

        "ref1": {
            "species_id": 1001,
            "species": "Rb-85",
            "charge": 1
        },

        "ref2": {
            "species_id": 1683,
            "species": "Cs-133",
            "charge": 1
        },

        "outside_ref1": {
            "species_id": 1001,
            "species": "Rb-85",
            "charge": 1
        },

        "outside_ref2": {
            "species_id": 1683,
            "species": "Cs-133",
            "charge": 1
        },

        "revolutions": 2000,

        "calibration_revolutions": 2000,

        "ref1_tof_us": 44363.462,

        "ref2_tof_us": 55502.6226,

        "outside_tof1_us": 34.2237,

        "outside_tof2_us": 42.6848
    }

    # ======================================
    # Original spectrum configuration
    # ======================================

    spectrum = {

        "file_path": "run_001.lst",

        "bin_width_ns": 2.0,

        "log_scale": False,

        "check_tof_ns": 55502730.0,

        "tolerance_ns": 200.0,

        "isobars_only": False,

        "x_range": [
            55502000.0,
            55503500.0
        ],

        "y_range": [
            0.0,
            2500.0
        ],

        "overlays": [
            {
                "species_id": 1683,

                "species": "Cs-133",

                "charge": 1,

                "color": "#60a5fa",

                "visible": True
            }
        ]
    }

    spectra = [

        {
            "file_path": "run_001.lst",
            "color": "#dce5ef",
            "visible": True,
            "primary": True
        },

        {
            "file_path": "run_002.lst",
            "color": "#60a5fa",
            "visible": False,
            "primary": False
        },

        {
            "file_path": "run_003.lst",
            "color": "#f59e0b",
            "visible": True,
            "primary": False
        }
    ]

    # ======================================
    # Create new configuration
    # ======================================

    config = create_multi_session(
        calibration=calibration,

        spectrum=spectrum,

        spectra=spectra,

        normalised=True
    )

    assert validate_multi_session(config)

    assert len(
        get_saved_spectra(
            config["spectrum"]
        )
    ) == 3

    print(
        "Multiple-spectrum configuration: PASS"
    )

    # ======================================
    # Session save/load round trip
    # ======================================

    with tempfile.TemporaryDirectory() as folder:

        path = Path(folder) / "test_session.json"

        saved_path = save_multi_session(
            path,
            config
        )

        loaded = load_multi_session(
            saved_path
        )

        assert loaded == config

        assert loaded["spectrum"]["normalised"]

        assert (
            loaded["spectrum"]["spectra"][1]["visible"]
            is False
        )

        assert (
            loaded["spectrum"]["spectra"][2]["color"]
            == "#f59e0b"
        )

        assert (
            loaded["spectrum"]["overlays"]
            == spectrum["overlays"]
        )

        print(
            "Session JSON round trip: PASS"
        )

    # ======================================
    # Old session compatibility
    # ======================================

    legacy = create_configuration(
        calibration=calibration,

        spectrum=spectrum
    )

    assert validate_multi_session(legacy)

    legacy_spectra = get_saved_spectra(
        legacy["spectrum"]
    )

    assert len(legacy_spectra) == 1

    assert legacy_spectra[0]["primary"]

    assert legacy_spectra[0]["visible"]

    assert not get_saved_normalisation(
        legacy["spectrum"]
    )

    print(
        "Legacy single-spectrum compatibility: PASS"
    )

    # ======================================
    # Invalid configuration tests
    # ======================================

    invalid_cases = []

    duplicate = deepcopy(config)

    duplicate["spectrum"]["spectra"].append(
        deepcopy(
            duplicate["spectrum"]["spectra"][1]
        )
    )

    invalid_cases.append((
        "Duplicate spectrum rejection",
        duplicate
    ))

    two_primary = deepcopy(config)

    two_primary["spectrum"]["spectra"][1][
        "primary"
    ] = True

    invalid_cases.append((
        "Multiple primary rejection",
        two_primary
    ))

    no_primary = deepcopy(config)

    no_primary["spectrum"]["spectra"][0][
        "primary"
    ] = False

    invalid_cases.append((
        "Missing primary rejection",
        no_primary
    ))

    invalid_color = deepcopy(config)

    invalid_color["spectrum"]["spectra"][1][
        "color"
    ] = "blue"

    invalid_cases.append((
        "Invalid colour rejection",
        invalid_color
    ))

    invalid_visibility = deepcopy(config)

    invalid_visibility["spectrum"]["spectra"][1][
        "visible"
    ] = "False"

    invalid_cases.append((
        "Invalid visibility rejection",
        invalid_visibility
    ))

    invalid_normalisation = deepcopy(config)

    invalid_normalisation["spectrum"][
        "normalised"
    ] = 1

    invalid_cases.append((
        "Invalid normalisation rejection",
        invalid_normalisation
    ))

    invalid_primary_path = deepcopy(config)

    invalid_primary_path["spectrum"][
        "file_path"
    ] = "different_file.lst"

    invalid_cases.append((
        "Primary path mismatch rejection",
        invalid_primary_path
    ))

    for name, invalid in invalid_cases:

        try:

            validate_multi_session(invalid)

        except ValueError:

            print(f"{name}: PASS")

        else:

            raise AssertionError(
                f"{name}: FAILED"
            )

    print(
        "\nAll multiple-spectrum "
        "session self-tests passed."
    )


if __name__ == "__main__":

    test_multi_session()