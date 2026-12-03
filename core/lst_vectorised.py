from pathlib import Path
import time

import numpy as np
import pandas as pd

from core.load_lst import load_lst

from core.lst_benchmark import (
    FastLSTLoader,
    decode_for_benchmark,
    validate_decoders
)


class VectorisedLSTLoader(FastLSTLoader):
    """
    Vectorised MR-ToF LST decoder.

    Retains the original MCS6 decoding conventions,
    event ordering, sweep overflow handling and
    time-of-flight units.

    Binary records are processed in chunks to
    limit temporary memory usage.
    """

    CHUNK_RECORDS = 1_000_000

    @staticmethod
    def extract_bits(words, low_bit, width):
        """Extract a bit field from unsigned integers."""

        mask = np.uint64(
            (1 << width) - 1
        )

        return (
            words >> np.uint64(low_bit)
        ) & mask

    @staticmethod
    def bytes_to_words(raw, data_length):
        """
        Convert little-endian binary records
        into unsigned 64-bit integers.
        """

        if data_length == 2:

            return np.frombuffer(
                raw,
                dtype="<u2"
            ).astype(np.uint64)

        if data_length == 4:

            return np.frombuffer(
                raw,
                dtype="<u4"
            ).astype(np.uint64)

        if data_length == 8:

            return np.frombuffer(
                raw,
                dtype="<u8"
            )

        if data_length == 6:

            # NumPy has no native 48-bit integer.
            # Assemble six-byte records into uint64.

            byte_matrix = np.frombuffer(
                raw,
                dtype=np.uint8
            ).reshape(-1, 6)

            words = np.zeros(
                len(byte_matrix),
                dtype=np.uint64
            )

            for byte_index in range(6):

                words |= (
                    byte_matrix[:, byte_index]
                    .astype(np.uint64)
                    << np.uint64(8 * byte_index)
                )

            return words

        raise ValueError(
            f"Unsupported record length: "
            f"{data_length} bytes"
        )

    def decode_binary(
        self,
        binary,
        time_patch,
        verbose=0
    ):
        """
        Decode an LST file using vectorised
        NumPy bitwise operations.
        """

        # Preserve detailed original debugging
        # functionality when explicitly requested.

        if verbose > 1:

            return super().decode_binary(
                binary,
                time_patch,
                verbose=verbose
            )

        try:

            patch = time_patch.decode("ascii")

            if patch not in self.conversion_df.index:

                raise ValueError(
                    f"Unsupported time patch: {patch}"
                )

            config = self.conversion_df.loc[patch]

            data_length = int(
                config["Data_Length"]
            )

            nb_bits = 8 * data_length

            time_bits = int(
                config["Time_Bits"]
            )

            data_lost_bit = config[
                "Data_Lost_Bit"
            ]

            tag_bits = config["Tag_Bits"]

            sweep_counter = config[
                "Sweep_Counter"
            ]

            # ==================================
            # Determine available fields
            # ==================================

            has_fifo = not np.isnan(
                data_lost_bit
            )

            has_tag = not np.isnan(
                tag_bits[0]
            )

            has_sweep = not np.isnan(
                sweep_counter[0]
            )

            # ==================================
            # Determine field boundaries
            # ==================================

            # Reproduce the original convert_bytes
            # indexing convention exactly.

            metadata_low_bits = [nb_bits]

            if has_fifo:

                metadata_low_bits.append(
                    int(data_lost_bit)
                )

            if has_tag:

                metadata_low_bits.append(
                    int(tag_bits[0])
                )

            if has_sweep:

                metadata_low_bits.append(
                    int(sweep_counter[0])
                )

            tof_low_bit = (
                min(metadata_low_bits)
                - time_bits
            )

            edge_bit = tof_low_bit - 1

            channel_width = edge_bit

            if (
                tof_low_bit < 2
                or channel_width < 1
            ):

                raise ValueError(
                    f"Invalid bit field layout "
                    f"for time patch {patch}."
                )

            if has_sweep:

                sweep_low = int(
                    sweep_counter[0]
                )

                sweep_width = (
                    int(sweep_counter[1])
                    - sweep_low + 1
                )

                sweep_period = (
                    1 << sweep_width
                )

            if has_tag:

                tag_low = int(
                    tag_bits[0]
                )

                tag_width = (
                    int(tag_bits[1])
                    - tag_low + 1
                )

            # ==================================
            # Determine number of records
            # ==================================

            remaining_bytes = (
                len(binary) - binary.tell()
            )

            record_count = (
                remaining_bytes // data_length
            )

            trailing_bytes = (
                remaining_bytes % data_length
            )

            if trailing_bytes:

                print(
                    "Warning: "
                    f"{trailing_bytes} incomplete "
                    "trailing bytes ignored."
                )

            self.last_record_count = (
                record_count
            )

            self.last_time_patch = patch

            if verbose:

                print(
                    f"Time patch: {patch}"
                )

                print(
                    f"Binary records: "
                    f"{record_count:,}"
                )

                print(
                    f"Record length: "
                    f"{data_length} bytes"
                )

            # ==================================
            # Initialise sweep tracking
            # ==================================

            previous_sweep = 0
            overflow_count = 0

            decoded_chunks = []

            processed = 0

            # ==================================
            # Process binary records in chunks
            # ==================================

            while processed < record_count:

                chunk_size = min(
                    self.CHUNK_RECORDS,
                    record_count - processed
                )

                raw = binary.read(
                    chunk_size * data_length
                )

                if len(raw) != (
                    chunk_size * data_length
                ):

                    raise IOError(
                        "Unexpected end of LST file."
                    )

                words = self.bytes_to_words(
                    raw,
                    data_length
                )

                # ------------------------------
                # Extract ToF and channel fields
                # ------------------------------

                tof = self.extract_bits(
                    words,
                    tof_low_bit,
                    time_bits
                )

                channel = self.extract_bits(
                    words,
                    0,
                    channel_width
                )

                # ------------------------------
                # Decode sweep counter
                # ------------------------------

                if has_sweep:

                    # Original decoder subtracts
                    # one from the hardware sweep.

                    sweep = (
                        self.extract_bits(
                            words,
                            sweep_low,
                            sweep_width
                        ).astype(np.int64)
                        - 1
                    )

                    # IMPORTANT:
                    # Sweep overflows are detected
                    # using every non-zero ToF
                    # record, before filtering
                    # detector channels.

                    nonzero_tof = tof != 0

                    valid_sweeps = (
                        sweep[nonzero_tof]
                    )

                    if len(valid_sweeps):

                        wrapped = np.empty(
                            len(valid_sweeps),
                            dtype=bool
                        )

                        # Include the transition
                        # from the previous chunk.

                        wrapped[0] = (
                            previous_sweep
                            > valid_sweeps[0]
                        )

                        # Detect every decrease
                        # in the sweep counter.

                        wrapped[1:] = (
                            valid_sweeps[:-1]
                            > valid_sweeps[1:]
                        )

                        cumulative_wraps = (
                            np.cumsum(
                                wrapped,
                                dtype=np.int64
                            )
                            + overflow_count
                        )

                        corrected_sweeps = (
                            valid_sweeps
                            + cumulative_wraps
                            * sweep_period
                        )

                        sweep[nonzero_tof] = (
                            corrected_sweeps
                        )

                        # Retain raw final sweep
                        # and overflow state for
                        # the next chunk.

                        previous_sweep = int(
                            valid_sweeps[-1]
                        )

                        overflow_count = int(
                            cumulative_wraps[-1]
                        )

                    # Zero-ToF records retain
                    # their original raw sweep,
                    # exactly as in load_lst.py.

                else:

                    sweep = np.full(
                        len(words),
                        np.nan,
                        dtype=np.float64
                    )

                # ------------------------------
                # Select real detector events
                # ------------------------------

                keep = channel != 0

                event_count = int(
                    np.count_nonzero(keep)
                )

                if event_count:

                    event_words = words[keep]

                    # Only extract these remaining
                    # fields for retained events.

                    edge = self.extract_bits(
                        event_words,
                        edge_bit,
                        1
                    )

                    if has_tag:

                        tag = self.extract_bits(
                            event_words,
                            tag_low,
                            tag_width
                        )

                    else:

                        tag = np.full(
                            event_count,
                            np.nan
                        )

                    if has_fifo:

                        fifo = self.extract_bits(
                            event_words,
                            int(data_lost_bit),
                            1
                        )

                    else:

                        fifo = np.full(
                            event_count,
                            np.nan
                        )

                    # Preserve original six-field
                    # output order.

                    chunk = np.empty(
                        (event_count, 6),
                        dtype=np.float64
                    )

                    chunk[:, 0] = tof[keep]
                    chunk[:, 1] = sweep[keep]
                    chunk[:, 2] = channel[keep]
                    chunk[:, 3] = edge
                    chunk[:, 4] = tag
                    chunk[:, 5] = fifo

                    decoded_chunks.append(
                        chunk
                    )

                processed += chunk_size

                if verbose:

                    percentage = (
                        100 * processed
                        / record_count
                    )

                    print(
                        f"Decoded "
                        f"{processed:,}/"
                        f"{record_count:,} "
                        f"records "
                        f"({percentage:.1f}%)"
                    )

            # ==================================
            # Combine retained detector events
            # ==================================

            if decoded_chunks:

                converted = np.concatenate(
                    decoded_chunks,
                    axis=0
                )

            else:

                converted = np.empty(
                    (0, 6),
                    dtype=np.float64
                )

            self.last_event_count = len(
                converted
            )

            return converted

        finally:

            binary.close()


# ==========================================
# Validate individual binary field extraction
# ==========================================

def test_bit_extraction():

    print("BIT EXTRACTION SELF-TEST")
    print("=" * 75)

    loader = VectorisedLSTLoader([])

    rng = np.random.default_rng(
        12345
    )

    # Test the original single-record conversion
    # against vectorised field extraction for
    # every defined time patch.

    for patch in (
        loader.conversion_df.index
    ):

        config = loader.conversion_df.loc[
            patch
        ]

        data_length = int(
            config["Data_Length"]
        )

        nb_bits = 8 * data_length

        time_bits = int(
            config["Time_Bits"]
        )

        fifo_bit = config[
            "Data_Lost_Bit"
        ]

        tag_bits = config["Tag_Bits"]

        sweep_bits = config[
            "Sweep_Counter"
        ]

        # Generate deterministic random records.

        raw_records = rng.integers(
            0,
            256,
            size=(1000, data_length),
            dtype=np.uint8
        )

        words = loader.bytes_to_words(
            raw_records.tobytes(),
            data_length
        )

        metadata_low_bits = [nb_bits]

        if not np.isnan(fifo_bit):

            metadata_low_bits.append(
                int(fifo_bit)
            )

        if not np.isnan(tag_bits[0]):

            metadata_low_bits.append(
                int(tag_bits[0])
            )

        if not np.isnan(sweep_bits[0]):

            metadata_low_bits.append(
                int(sweep_bits[0])
            )

        tof_low_bit = (
            min(metadata_low_bits)
            - time_bits
        )

        edge_bit = tof_low_bit - 1

        channel_width = edge_bit

        tof = loader.extract_bits(
            words,
            tof_low_bit,
            time_bits
        )

        edge = loader.extract_bits(
            words,
            edge_bit,
            1
        )

        channel = loader.extract_bits(
            words,
            0,
            channel_width
        )

        if not np.isnan(sweep_bits[0]):

            sweep_low = int(
                sweep_bits[0]
            )

            sweep_width = (
                int(sweep_bits[1])
                - sweep_low + 1
            )

            sweep = (
                loader.extract_bits(
                    words,
                    sweep_low,
                    sweep_width
                ).astype(np.int64)
                - 1
            )

        else:

            sweep = np.full(
                len(words),
                np.nan
            )

        if not np.isnan(tag_bits[0]):

            tag_low = int(tag_bits[0])

            tag_width = (
                int(tag_bits[1])
                - tag_low + 1
            )

            tag = loader.extract_bits(
                words,
                tag_low,
                tag_width
            )

        else:

            tag = np.full(
                len(words),
                np.nan
            )

        if not np.isnan(fifo_bit):

            fifo = loader.extract_bits(
                words,
                int(fifo_bit),
                1
            )

        else:

            fifo = np.full(
                len(words),
                np.nan
            )

        actual = np.column_stack([
            tof,
            sweep,
            channel,
            edge,
            tag,
            fifo
        ])

        expected = np.array([
            loader.convert_bytes(
                record.tobytes(),
                nb_bits,
                fifo_bit,
                tag_bits,
                sweep_bits,
                time_bits
            )
            for record in raw_records
        ])

        np.testing.assert_array_equal(
            expected,
            actual
        )

        print(
            f"Time patch {patch:>3}: "
            "1,000 random records - PASS"
        )

    print(
        "\nAll binary field extraction "
        "self-tests passed."
    )


# ==========================================
# Validate chunk boundaries
# ==========================================

def test_chunk_boundaries(file_path, reference):

    class SmallChunkLoader(
        VectorisedLSTLoader
    ):

        CHUNK_RECORDS = 8191

    result = decode_for_benchmark(
        SmallChunkLoader,
        file_path
    )

    np.testing.assert_array_equal(
        reference["converted"],
        result["converted"]
    )

    pd.testing.assert_frame_equal(
        reference["dataframe"],
        result["dataframe"],
        check_exact=True,
        check_dtype=True
    )

    print(
        "Alternative chunk size: 8,191 records"
    )

    print(
        "Chunk-boundary validation: EXACT MATCH"
    )


# ==========================================
# Experimental file benchmark
# ==========================================

def benchmark_file(file_path):

    file_path = Path(file_path)

    print("\n" + "=" * 75)

    print(
        "VECTORISED LST BENCHMARK:",
        file_path.name
    )

    print("=" * 75)

    print(
        "File size:",
        f"{file_path.stat().st_size / 1024**2:.3f} MB"
    )

    # ------------------------------
    # Run validated reference loader
    # ------------------------------

    print(
        "\nRunning reference decoder...",
        flush=True
    )

    reference = decode_for_benchmark(
        FastLSTLoader,
        file_path
    )

    reference_time = (
        reference["decode_seconds"]
    )

    print(
        "Reference decoding time:",
        f"{reference_time:.4f} s"
    )

    # ------------------------------
    # Run vectorised loader
    # ------------------------------

    print(
        "\nRunning vectorised decoder...",
        flush=True
    )

    vectorised = decode_for_benchmark(
        VectorisedLSTLoader,
        file_path
    )

    vectorised_time = (
        vectorised["decode_seconds"]
    )

    print(
        "Vectorised decoding time:",
        f"{vectorised_time:.4f} s"
    )

    # ------------------------------
    # Compare all scientific data
    # ------------------------------

    print("\nSCIENTIFIC VALIDATION")
    print("-" * 75)

    validate_decoders(
        reference,
        vectorised
    )

    # ------------------------------
    # Validate sweep continuity
    # across different chunk sizes
    # ------------------------------

    print("\nCHUNK BOUNDARY VALIDATION")
    print("-" * 75)

    test_chunk_boundaries(
        file_path,
        vectorised
    )

    # ------------------------------
    # Validate existing interface
    # ------------------------------

    print("\nLOADER INTERFACE VALIDATION")
    print("-" * 75)

    loader = VectorisedLSTLoader(
        [str(file_path)]
    )

    start = time.perf_counter()

    loaded = loader.process(
        export_csv=False
    )

    total_time = (
        time.perf_counter() - start
    )

    df = loaded[file_path.stem]

    pd.testing.assert_frame_equal(
        vectorised["dataframe"],
        df,
        check_exact=True,
        check_dtype=True
    )

    print(
        "Existing loader interface: PASS"
    )

    # ------------------------------
    # Data summary
    # ------------------------------

    print("\nEXPERIMENTAL DATA SUMMARY")
    print("-" * 75)

    print(
        "Time patch:",
        loader.last_time_patch
    )

    print(
        "Total binary records:",
        f"{loader.last_record_count:,}"
    )

    print(
        "Detector events:",
        f"{len(df):,}"
    )

    print(
        "Sweeps with detections:",
        f"{df['sweep'].nunique():,}"
    )

    print(
        "Minimum ToF:",
        f"{df['tof'].min():.1f} ns"
    )

    print(
        "Maximum ToF:",
        f"{df['tof'].max():.1f} ns"
    )

    print(
        "Median ToF:",
        f"{df['tof'].median():.1f} ns"
    )

    print(
        "Minimum sweep:",
        df["sweep"].min()
    )

    print(
        "Maximum sweep:",
        df["sweep"].max()
    )

    # ------------------------------
    # Performance results
    # ------------------------------

    speedup = (
        reference_time
        / vectorised_time
    )

    print("\nPERFORMANCE SUMMARY")
    print("-" * 75)

    print(
        "Reference decoding:",
        f"{reference_time:.4f} s"
    )

    print(
        "Vectorised decoding:",
        f"{vectorised_time:.4f} s"
    )

    print(
        "Complete vectorised loading:",
        f"{total_time:.4f} s"
    )

    print(
        "Decoder speedup:",
        f"{speedup:.2f}x"
    )

    print(
        "Scientific validation: PASS"
    )

    return {
        "file": file_path.name,
        "binary_records":
            loader.last_record_count,
        "events": len(df),
        "reference_s": reference_time,
        "vectorised_s": vectorised_time,
        "total_loading_s": total_time,
        "speedup": speedup
    }


# ==========================================
# Run validation and benchmark
# ==========================================

if __name__ == "__main__":

    test_bit_extraction()

    data_dir = (
        Path(__file__).resolve().parents[1]
        / "data"
    )

    test_files = [
        "test_run455.lst",
        "2024_10_Hg_079.lst"
    ]

    results = []

    for filename in test_files:

        file_path = data_dir / filename

        if not file_path.exists():

            print(
                f"Skipping missing file: "
                f"{filename}"
            )

            continue

        results.append(
            benchmark_file(file_path)
        )

    if not results:

        raise FileNotFoundError(
            "No benchmark LST files found."
        )

    print("\nFINAL BENCHMARK SUMMARY")
    print("=" * 75)

    summary = pd.DataFrame(results)

    print(
        summary.to_string(
            index=False,
            float_format=lambda x: f"{x:.4f}"
        )
    )

    print(
        "\nAll vectorised LST decoder "
        "validation tests passed."
    )

    print(
        "No experimental files or CSV "
        "files were modified."
    )