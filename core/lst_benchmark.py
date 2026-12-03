from pathlib import Path
from tempfile import TemporaryDirectory

import time
import numpy as np
import pandas as pd

from core.load_lst import load_lst


class FastLSTLoader(load_lst):
    """
    Optimised version of the original LST decoder.

    Retains the original binary conversion logic,
    but eliminates repeated NumPy array copying.
    """

    def decode_binary(
        self,
        binary,
        time_patch,
        verbose=0
    ):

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

            data_lost_bit = config[
                "Data_Lost_Bit"
            ]

            tag_bits = config["Tag_Bits"]

            sweep_counter = config[
                "Sweep_Counter"
            ]

            time_bits = int(
                config["Time_Bits"]
            )

            remaining_bytes = (
                len(binary) - binary.tell()
            )

            steps = (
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

            # Preallocate the maximum possible
            # number of detector events.

            converted_data = np.empty(
                (steps, 6),
                dtype=np.float64
            )

            event_count = 0

            sweep_counter_overflow = 0
            old_sweep = 0

            has_sweep = not np.isnan(
                sweep_counter[0]
            )

            if has_sweep:

                sweep_period = 2 ** (
                    int(sweep_counter[1])
                    - int(sweep_counter[0])
                    + 1
                )

            else:

                sweep_period = None

            progress_interval = max(
                steps // 10,
                1
            )

            # Decode each binary record using
            # the original conversion function.

            for i in range(steps):

                if (
                    verbose > 0
                    and i % progress_interval == 0
                ):

                    print(
                        f"Step {i} of {steps}."
                    )

                byteword = binary.read(
                    data_length
                )

                (
                    tof,
                    sweep,
                    channel,
                    edge,
                    tag,
                    fifo
                ) = self.convert_bytes(
                    byteword,
                    nb_bits,
                    data_lost_bit,
                    tag_bits,
                    sweep_counter,
                    time_bits,
                    verbose=verbose
                )

                # Preserve original sweep
                # overflow behaviour.

                if tof != 0 and has_sweep:

                    if old_sweep > sweep:

                        sweep_counter_overflow += 1

                    old_sweep = sweep

                    sweep += (
                        sweep_counter_overflow
                        * sweep_period
                    )

                # Preserve original event selection.

                if channel != 0:

                    converted_data[
                        event_count
                    ] = (
                        tof,
                        sweep,
                        channel,
                        edge,
                        tag,
                        fifo
                    )

                    event_count += 1

            return converted_data[
                :event_count
            ].copy()

        finally:

            binary.close()

    def process(
        self,
        verbose=0,
        export_csv=False
    ):
        """
        Load LST files without exporting CSV
        unless explicitly requested.

        Returns the same multi-level DataFrame
        structure as the original loader.
        """

        self.data_dict = {}

        for filename in self.lst_files:

            path = Path(filename)

            start = time.perf_counter()

            with path.open("rb") as listfile:

                binary, time_patch = (
                    self.get_time_patch_and_binary(
                        listfile,
                        verbose=verbose
                    )
                )

                converted = self.decode_binary(
                    binary,
                    time_patch,
                    verbose=verbose
                )

            if not np.isfinite(
                converted[:, 1]
            ).all():

                raise ValueError(
                    "This LST format does not "
                    "provide valid sweep numbers."
                )

            dataframe = pd.DataFrame(
                converted[:, [0, 1]],
                columns=["tof", "sweep"]
            )

            # Preserve original conversion:
            # 100 ps units -> nanoseconds.

            dataframe["tof"] = (
                dataframe["tof"] / 10
            )

            dataframe["sweep"] = (
                dataframe["sweep"].astype(
                    "int64"
                )
            )

            # CSV export is now optional.

            if export_csv:

                csv_path = path.with_suffix(
                    ".csv"
                )

                dataframe.to_csv(
                    csv_path,
                    index=False
                )

            self.data_dict[
                path.stem
            ] = dataframe

            elapsed = (
                time.perf_counter() - start
            )

            print(
                f"File {path.stem} loaded "
                f"successfully in {elapsed:.4f} s."
            )

        return pd.concat(
            self.data_dict,
            axis=1
        )


# ==========================================
# Benchmark individual decoding operations
# ==========================================

def decode_for_benchmark(
    loader_class,
    file_path
):

    loader = loader_class(
        [str(file_path)]
    )

    start = time.perf_counter()

    with file_path.open("rb") as file:

        binary, time_patch = (
            loader.get_time_patch_and_binary(
                file
            )
        )

        try:

            patch = time_patch.decode(
                "ascii"
            )

            header_seconds = (
                time.perf_counter() - start
            )

            decode_start = (
                time.perf_counter()
            )

            converted = loader.decode_binary(
                binary,
                time_patch
            )

            decode_seconds = (
                time.perf_counter()
                - decode_start
            )

        finally:

            if not binary.closed:

                binary.close()

    converted = np.atleast_2d(
        converted
    )

    if converted.shape[1] != 6:

        raise ValueError(
            "Unexpected decoded array shape: "
            f"{converted.shape}"
        )

    dataframe_start = time.perf_counter()

    dataframe = pd.DataFrame(
        converted[:, [0, 1]],
        columns=["tof", "sweep"]
    )

    dataframe["tof"] = (
        dataframe["tof"] / 10
    )

    dataframe["sweep"] = (
        dataframe["sweep"].astype(
            "int64"
        )
    )

    dataframe_seconds = (
        time.perf_counter()
        - dataframe_start
    )

    return {
        "time_patch": patch,
        "converted": converted,
        "dataframe": dataframe,
        "header_seconds": header_seconds,
        "decode_seconds": decode_seconds,
        "dataframe_seconds": dataframe_seconds
    }


# ==========================================
# Measure CSV export independently
# ==========================================

def benchmark_csv_export(dataframe):

    # Use a temporary directory so that
    # existing experimental CSV files
    # are never overwritten.

    with TemporaryDirectory() as directory:

        csv_path = (
            Path(directory) / "benchmark.csv"
        )

        start = time.perf_counter()

        dataframe.to_csv(
            csv_path,
            index=False
        )

        elapsed = (
            time.perf_counter() - start
        )

        size_mb = (
            csv_path.stat().st_size
            / (1024 ** 2)
        )

    return elapsed, size_mb


# ==========================================
# Scientific validation
# ==========================================

def validate_decoders(
    original,
    optimised
):

    # Validate every decoded field:
    #
    # 0 - ToF
    # 1 - Sweep
    # 2 - Channel
    # 3 - Edge
    # 4 - Tag
    # 5 - FIFO/data lost flag

    np.testing.assert_array_equal(
        original["converted"],
        optimised["converted"]
    )

    pd.testing.assert_frame_equal(
        original["dataframe"],
        optimised["dataframe"],
        check_exact=True,
        check_dtype=True
    )

    if (
        original["time_patch"]
        != optimised["time_patch"]
    ):

        raise AssertionError(
            "Time patch mismatch."
        )

    print(
        "All six decoded fields: EXACT MATCH"
    )

    print(
        "ToF values in nanoseconds: EXACT MATCH"
    )

    print(
        "Sweep numbers: EXACT MATCH"
    )

    print(
        "Event ordering: EXACT MATCH"
    )

    print(
        "DataFrame types: EXACT MATCH"
    )


# ==========================================
# Benchmark one experimental file
# ==========================================

def benchmark_file(file_path):

    file_path = Path(file_path)

    print("\n" + "=" * 75)

    print(
        "LST BENCHMARK:",
        file_path.name
    )

    print("=" * 75)

    print(
        "File size:",
        f"{file_path.stat().st_size / 1024**2:.3f} MB"
    )

    # ------------------------------
    # Original decoder
    # ------------------------------

    print("\nRunning original decoder...")

    original = decode_for_benchmark(
        load_lst,
        file_path
    )

    print(
        "Original decoding time:",
        f"{original['decode_seconds']:.4f} s"
    )

    # ------------------------------
    # Optimised decoder
    # ------------------------------

    print("\nRunning optimised decoder...")

    optimised = decode_for_benchmark(
        FastLSTLoader,
        file_path
    )

    print(
        "Optimised decoding time:",
        f"{optimised['decode_seconds']:.4f} s"
    )

    # ------------------------------
    # Scientific validation
    # ------------------------------

    print("\nSCIENTIFIC VALIDATION")
    print("-" * 75)

    validate_decoders(
        original,
        optimised
    )

    df = optimised["dataframe"]

    # ------------------------------
    # Measure CSV writing
    # ------------------------------

    csv_seconds, csv_size = (
        benchmark_csv_export(df)
    )

    # ------------------------------
    # Calculate measured speedup
    # ------------------------------

    original_total = (
        original["header_seconds"]
        + original["decode_seconds"]
        + original["dataframe_seconds"]
        + csv_seconds
    )

    optimised_total = (
        optimised["header_seconds"]
        + optimised["decode_seconds"]
        + optimised["dataframe_seconds"]
    )

    decoder_speedup = (
        original["decode_seconds"]
        / optimised["decode_seconds"]
    )

    loading_speedup = (
        original_total
        / optimised_total
    )

    # ------------------------------
    # Experimental data summary
    # ------------------------------

    print("\nEXPERIMENTAL DATA SUMMARY")
    print("-" * 75)

    print(
        "Time patch:",
        optimised["time_patch"]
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
    # Performance summary
    # ------------------------------

    print("\nPERFORMANCE SUMMARY")
    print("-" * 75)

    print(
        "Original header loading:",
        f"{original['header_seconds']:.4f} s"
    )

    print(
        "Original binary decoding:",
        f"{original['decode_seconds']:.4f} s"
    )

    print(
        "Original DataFrame creation:",
        f"{original['dataframe_seconds']:.4f} s"
    )

    print(
        "CSV export:",
        f"{csv_seconds:.4f} s"
    )

    print(
        "CSV size:",
        f"{csv_size:.3f} MB"
    )

    print(
        "Estimated original loading total:",
        f"{original_total:.4f} s"
    )

    print()

    print(
        "Optimised header loading:",
        f"{optimised['header_seconds']:.4f} s"
    )

    print(
        "Optimised binary decoding:",
        f"{optimised['decode_seconds']:.4f} s"
    )

    print(
        "Optimised DataFrame creation:",
        f"{optimised['dataframe_seconds']:.4f} s"
    )

    print(
        "Optimised loading total:",
        f"{optimised_total:.4f} s"
    )

    print()

    print(
        "Decoder speedup:",
        f"{decoder_speedup:.2f}x"
    )

    print(
        "Estimated loading speedup:",
        f"{loading_speedup:.2f}x"
    )

    # ------------------------------
    # Validate normal loader interface
    # ------------------------------

    print("\nLOADER INTERFACE VALIDATION")
    print("-" * 75)

    loader = FastLSTLoader(
        [str(file_path)]
    )

    result = loader.process(
        export_csv=False
    )

    pd.testing.assert_frame_equal(
        df,
        result[file_path.stem],
        check_exact=True,
        check_dtype=True
    )

    print(
        "Existing loader interface: PASS"
    )

    print(
        "Benchmark validation: PASS"
    )

    return {
        "file": file_path.name,
        "events": len(df),
        "original_seconds": original_total,
        "optimised_seconds": optimised_total,
        "speedup": loading_speedup
    }


# ==========================================
# Run experimental benchmarks
# ==========================================

if __name__ == "__main__":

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
        "\nAll LST benchmarks completed "
        "successfully."
    )

    print(
        "Original experimental files "
        "and CSV files were not modified."
    )
