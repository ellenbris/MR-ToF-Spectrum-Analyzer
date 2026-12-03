from dataclasses import dataclass
from pathlib import Path

import math
import re

import numpy as np


# Maximum number of histogram bins per spectrum.
MAX_HISTOGRAM_BINS = 2_000_000


SPECTRUM_COLORS = (
    "#dce5ef",
    "#60a5fa",
    "#f59e0b",
    "#4ade80",
    "#f472b6",
    "#c084fc",
    "#22d3ee",
    "#facc15"
)


# ==========================================
# Common histogram calculation
# ==========================================

def calculate_aligned_histogram(
    tof,
    bin_width_ns
):

    tof = np.asarray(
        tof,
        dtype=np.float64
    )

    bin_width_ns = float(bin_width_ns)

    if not math.isfinite(bin_width_ns):
        raise ValueError("Invalid bin width.")

    if bin_width_ns < 0.1 or bin_width_ns > 1000:
        raise ValueError(
            "Bin width must be between "
            "0.1 and 1000 ns."
        )

    if tof.ndim != 1 or tof.size == 0:
        raise ValueError(
            "ToF must be a non-empty "
            "one-dimensional array."
        )

    if not np.isfinite(tof).all():
        raise ValueError(
            "ToF contains invalid values."
        )

    minimum = float(tof.min())
    maximum = float(tof.max())

    # Align all spectra to a common zero origin.
    # Histograms need not cover the same range.

    first_bin = math.floor(
        minimum / bin_width_ns
    )

    last_bin = math.floor(
        maximum / bin_width_ns
    ) + 1

    number_of_bins = last_bin - first_bin

    if number_of_bins > MAX_HISTOGRAM_BINS:

        raise ValueError(
            f"Histogram requires "
            f"{number_of_bins:,} bins. "
            "Increase the bin width."
        )

    # Construct edges from global bin indices.
    # This ensures identical bin alignment
    # across independently loaded spectra.

    edges = (
        np.arange(
            first_bin,
            last_bin + 1,
            dtype=np.int64
        ).astype(np.float64)
        * bin_width_ns
    )

    # Protect against floating-point rounding
    # at the histogram boundaries.

    if edges[0] > minimum:

        edges = np.insert(
            edges,
            0,
            (first_bin - 1) * bin_width_ns
        )

    if edges[-1] < maximum:

        edges = np.append(
            edges,
            (last_bin + 1) * bin_width_ns
        )

    if len(edges) - 1 > MAX_HISTOGRAM_BINS:

        raise ValueError(
            "Histogram exceeds the bin limit."
        )

    counts, edges = np.histogram(
        tof,
        bins=edges
    )

    if int(counts.sum()) != len(tof):

        raise RuntimeError(
            "Histogram event conservation failed."
        )

    return edges, counts


# ==========================================
# Individual experimental spectrum
# ==========================================

@dataclass
class SpectrumRecord:

    spectrum_id: int

    file_path: Path

    tof: np.ndarray

    color: str

    visible: bool = True

    primary: bool = False

    bin_width_ns: float = 1.0

    edges: np.ndarray = None

    counts: np.ndarray = None

    @property
    def filename(self):

        return self.file_path.name

    @property
    def event_count(self):

        return len(self.tof)

    @property
    def minimum_tof(self):

        return float(self.tof.min())

    @property
    def maximum_tof(self):

        return float(self.tof.max())

    def get_display_counts(
        self,
        normalised=False
    ):

        if self.counts is None:

            raise RuntimeError(
                "Histogram has not been calculated."
            )

        if not normalised:

            return self.counts

        maximum = self.counts.max()

        if maximum <= 0:

            return np.zeros(
                len(self.counts),
                dtype=np.float64
            )

        return (
            self.counts.astype(np.float64)
            / maximum
        )


# ==========================================
# Multiple experimental spectrum storage
# ==========================================

class MultiSpectrumStore:

    def __init__(self, bin_width_ns=1.0):

        self.bin_width_ns = float(
            bin_width_ns
        )

        if (
            not math.isfinite(self.bin_width_ns)
            or not 0.1 <= self.bin_width_ns <= 1000
        ):

            raise ValueError(
                "Invalid initial bin width."
            )

        self.records = {}

        self.primary_id = None

        self.next_id = 1

        self.color_index = 0

        self.normalised = False

    # ======================================
    # Spectrum colours
    # ======================================

    @staticmethod
    def validate_color(color):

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

    def next_color(self):

        color = SPECTRUM_COLORS[
            self.color_index
            % len(SPECTRUM_COLORS)
        ]

        self.color_index += 1

        return color

    # ======================================
    # Find an existing experimental file
    # ======================================

    def find_file(self, file_path):

        path = Path(file_path).resolve()

        for record in self.records.values():

            if record.file_path == path:

                return record

        return None

    # ======================================
    # Add experimental spectrum
    # ======================================

    def add_spectrum(
        self,
        file_path,
        tof,
        primary=False,
        color=None,
        visible=True
    ):

        file_path = Path(
            file_path
        ).resolve()

        if self.find_file(file_path) is not None:

            raise ValueError(
                f"Spectrum already loaded: "
                f"{file_path.name}"
            )

        if primary and self.primary_id is not None:

            raise ValueError(
                "A primary spectrum already exists."
            )

        if not self.records:

            primary = True

        # Retain an independent, read-only copy
        # of the original measured event times.

        tof = np.array(
            tof,
            dtype=np.float64,
            copy=True
        )

        # Validate and prepare the histogram
        # before modifying the spectrum store.

        edges, counts = (
            calculate_aligned_histogram(
                tof,
                self.bin_width_ns
            )
        )

        tof.setflags(write=False)

        if color is None:

            color = self.next_color()

        color = self.validate_color(color)

        spectrum_id = self.next_id

        record = SpectrumRecord(
            spectrum_id=spectrum_id,

            file_path=file_path,

            tof=tof,

            color=color,

            visible=bool(visible),

            primary=bool(primary),

            bin_width_ns=self.bin_width_ns,

            edges=edges,

            counts=counts
        )

        self.records[spectrum_id] = record

        self.next_id += 1

        if primary:

            self.primary_id = spectrum_id

        return record

    # ======================================
    # Retrieve loaded spectra
    # ======================================

    def get_spectrum(self, spectrum_id):

        return self.records.get(
            spectrum_id
        )

    def get_primary(self):

        return self.records.get(
            self.primary_id
        )

    def get_spectrum_ids(self):

        return list(
            self.records.keys()
        )

    def get_visible_ids(self):

        return [
            spectrum_id

            for spectrum_id, record
            in self.records.items()

            if record.visible
        ]

    def get_comparison_ids(self):

        return [
            spectrum_id

            for spectrum_id, record
            in self.records.items()

            if not record.primary
        ]

    # ======================================
    # Change common histogram bin width
    # ======================================

    def set_bin_width(self, bin_width_ns):

        bin_width_ns = float(
            bin_width_ns
        )

        if (
            not math.isfinite(bin_width_ns)
            or not 0.1 <= bin_width_ns <= 1000
        ):

            raise ValueError(
                "Invalid bin width."
            )

        if bin_width_ns == self.bin_width_ns:

            return False

        # Prepare all new histograms first.
        # If one fails, preserve every old histogram.

        prepared = {}

        for spectrum_id, record in (
            self.records.items()
        ):

            prepared[spectrum_id] = (
                calculate_aligned_histogram(
                    record.tof,
                    bin_width_ns
                )
            )

        # Commit only after all calculations succeed.

        for spectrum_id, histogram in (
            prepared.items()
        ):

            edges, counts = histogram

            record = self.records[
                spectrum_id
            ]

            record.edges = edges

            record.counts = counts

            record.bin_width_ns = (
                bin_width_ns
            )

        self.bin_width_ns = bin_width_ns

        return True

    # ======================================
    # Display settings
    # ======================================

    def set_visibility(
        self,
        spectrum_id,
        visible
    ):

        record = self.get_spectrum(
            spectrum_id
        )

        if record is None:

            return False

        record.visible = bool(visible)

        return True

    def set_color(
        self,
        spectrum_id,
        color
    ):

        record = self.get_spectrum(
            spectrum_id
        )

        if record is None:

            return False

        record.color = self.validate_color(
            color
        )

        return True

    def set_normalised(self, normalised):

        self.normalised = bool(
            normalised
        )

    def get_plot_data(self, spectrum_id):

        record = self.get_spectrum(
            spectrum_id
        )

        if record is None:

            raise KeyError(
                f"Unknown spectrum ID: {spectrum_id}"
            )

        return (
            record.edges,

            record.get_display_counts(
                normalised=self.normalised
            )
        )

    # ======================================
    # Remove comparison spectrum
    # ======================================

    def remove_spectrum(self, spectrum_id):

        if spectrum_id not in self.records:

            return False

        if spectrum_id == self.primary_id:

            raise ValueError(
                "Cannot remove the primary "
                "spectrum individually. "
                "Open a new primary spectrum instead."
            )

        del self.records[spectrum_id]

        return True

    def clear_comparisons(self):

        for spectrum_id in (
            self.get_comparison_ids()
        ):

            del self.records[spectrum_id]

    def clear(self):

        self.records.clear()

        self.primary_id = None

        self.color_index = 0

        # Do not reset next_id.
        # Avoid accidentally reusing old identifiers.

    # ======================================
    # Export spectrum metadata for sessions
    # ======================================

    def get_configuration(self):

        return {
            "normalised": self.normalised,

            "spectra": [
                {
                    "file_path": str(
                        record.file_path
                    ),

                    "color": record.color,

                    "visible": record.visible,

                    "primary": record.primary
                }

                for record
                in self.records.values()
            ]
        }


# ==========================================
# Independent validation
# ==========================================

def test_multi_spectrum():

    print("MULTI-SPECTRUM SELF-TEST")
    print("=" * 65)

    rng = np.random.default_rng(42)

    # Synthetic experimental spectra.
    # Same revolution count, similar flight times.

    tof1 = rng.normal(
        55502730.0,
        15.0,
        100000
    )

    tof2 = rng.normal(
        55502735.0,
        17.0,
        60000
    )

    tof3 = rng.normal(
        55502725.0,
        12.0,
        25000
    )

    store = MultiSpectrumStore(
        bin_width_ns=2.0
    )

    # ======================================
    # Add primary spectrum
    # ======================================

    first = store.add_spectrum(
        "run_001.lst",
        tof1,
        primary=True
    )

    assert first.primary

    assert first.event_count == 100000

    assert first.counts.sum() == 100000

    assert store.get_primary() is first

    print("Primary spectrum: PASS")

    # ======================================
    # Add comparison spectra
    # ======================================

    second = store.add_spectrum(
        "run_002.lst",
        tof2
    )

    third = store.add_spectrum(
        "run_003.lst",
        tof3
    )

    assert len(store.records) == 3

    assert len(
        store.get_comparison_ids()
    ) == 2

    assert second.counts.sum() == 60000

    assert third.counts.sum() == 25000

    print("Multiple spectra: PASS")

    # ======================================
    # Verify common bin alignment
    # ======================================

    for record in store.records.values():

        assert np.allclose(
            np.diff(record.edges),
            2.0
        )

        grid_positions = (
            record.edges / 2.0
        )

        assert np.allclose(
            grid_positions,

            np.round(grid_positions),

            rtol=0,

            atol=1e-8
        )

    # Check that overlapping grid edges match.

    common_edges = np.intersect1d(
        first.edges,
        second.edges
    )

    assert len(common_edges) > 0

    print("Common histogram alignment: PASS")

    # ======================================
    # Duplicate file rejection
    # ======================================

    try:

        store.add_spectrum(
            "run_001.lst",
            tof1
        )

    except ValueError:

        print("Duplicate file rejection: PASS")

    else:

        raise AssertionError(
            "Duplicate file accepted."
        )

    # ======================================
    # Independent visibility
    # ======================================

    store.set_visibility(
        second.spectrum_id,
        False
    )

    assert second.spectrum_id not in (
        store.get_visible_ids()
    )

    assert first.spectrum_id in (
        store.get_visible_ids()
    )

    assert third.spectrum_id in (
        store.get_visible_ids()
    )

    print("Independent visibility: PASS")

    # ======================================
    # Independent colours
    # ======================================

    store.set_color(
        second.spectrum_id,
        "#ff0000"
    )

    assert second.color == "#ff0000"

    assert first.color != second.color

    print("Independent colours: PASS")

    # ======================================
    # Normalisation
    # ======================================

    raw_counts = first.counts.copy()

    store.set_normalised(True)

    edges, display_counts = (
        store.get_plot_data(
            first.spectrum_id
        )
    )

    assert display_counts.max() == 1.0

    assert np.array_equal(
        first.counts,
        raw_counts
    )

    store.set_normalised(False)

    edges, display_counts = (
        store.get_plot_data(
            first.spectrum_id
        )
    )

    assert np.array_equal(
        display_counts,
        raw_counts
    )

    print("Non-destructive normalisation: PASS")

    # ======================================
    # Common bin width update
    # ======================================

    store.set_bin_width(0.5)

    for record in store.records.values():

        assert record.bin_width_ns == 0.5

        assert record.counts.sum() == (
            record.event_count
        )

        assert np.allclose(
            np.diff(record.edges),
            0.5
        )

    print("Common bin width update: PASS")

    # ======================================
    # Original experimental data preserved
    # ======================================

    assert np.array_equal(
        first.tof,
        tof1
    )

    assert np.array_equal(
        second.tof,
        tof2
    )

    assert np.array_equal(
        third.tof,
        tof3
    )

    assert not first.tof.flags.writeable

    print("Original ToF preservation: PASS")

    # ======================================
    # Session metadata
    # ======================================

    config = store.get_configuration()

    assert len(config["spectra"]) == 3

    assert config["spectra"][0]["primary"]

    assert not config["spectra"][1]["visible"]

    assert (
        config["spectra"][1]["color"]
        == "#ff0000"
    )

    print("Session metadata export: PASS")

    # ======================================
    # Remove individual comparison
    # ======================================

    store.remove_spectrum(
        second.spectrum_id
    )

    assert len(store.records) == 2

    assert store.get_primary() is first

    print("Comparison spectrum removal: PASS")

    # ======================================
    # Clear comparison spectra
    # ======================================

    store.clear_comparisons()

    assert len(store.records) == 1

    assert store.get_primary() is first

    print("Clear comparison spectra: PASS")

    # ======================================
    # Protect primary spectrum
    # ======================================

    try:

        store.remove_spectrum(
            first.spectrum_id
        )

    except ValueError:

        print("Primary spectrum protection: PASS")

    else:

        raise AssertionError(
            "Primary spectrum incorrectly removed."
        )

    # ======================================
    # Invalid histogram rejection
    # ======================================

    try:

        store.set_bin_width(0)

    except ValueError:

        assert store.bin_width_ns == 0.5

        print("Invalid bin width rejection: PASS")

    else:

        raise AssertionError(
            "Invalid bin width accepted."
        )

    # ======================================
    # Excessive histogram protection
    # ======================================

    wide = MultiSpectrumStore(
        bin_width_ns=1000.0
    )

    record = wide.add_spectrum(
        "wide_range.lst",
        np.array([0.0, 1000000.0])
    )

    previous_counts = record.counts.copy()

    try:

        wide.set_bin_width(0.1)

    except ValueError:

        assert wide.bin_width_ns == 1000.0

        assert np.array_equal(
            record.counts,
            previous_counts
        )

        print(
            "Excessive histogram protection: PASS"
        )

    else:

        raise AssertionError(
            "Oversized histogram accepted."
        )

    # ======================================
    # Clear and reuse
    # ======================================

    store.clear()

    assert len(store.records) == 0

    assert store.get_primary() is None

    new_primary = store.add_spectrum(
        "new_run.lst",
        tof2
    )

    assert new_primary.primary

    assert new_primary.spectrum_id > (
        third.spectrum_id
    )

    print("Clear and reuse: PASS")

    print(
        "\nAll multi-spectrum self-tests passed."
    )


if __name__ == "__main__":

    test_multi_spectrum()
