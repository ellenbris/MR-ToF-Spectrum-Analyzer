from pathlib import Path
import time
import traceback

import numpy as np
import pandas as pd

from PySide6.QtCore import (
    QThread,
    Signal,
    Slot,
    QObject,
    QCoreApplication,
    QEventLoop,
    QTimer
)

from core.lst_vectorised import VectorisedLSTLoader


# ==========================================
# Experimental file loading
# ==========================================

def load_experimental_file(file_path):
    """
    Load and validate an experimental LST file.

    This function performs no GUI operations.
    It can run either synchronously or in a
    background worker thread.
    """

    start_time = time.perf_counter()

    path = Path(file_path)

    if not path.is_file():

        raise FileNotFoundError(
            f"Experimental file not found: {path}"
        )

    # ----------------------------------
    # Decode binary experimental data
    # ----------------------------------

    decode_start = time.perf_counter()

    loader = VectorisedLSTLoader(
        [str(path)]
    )

    loaded = loader.process(
        export_csv=False
    )

    decode_seconds = (
        time.perf_counter() - decode_start
    )

    if path.stem not in loaded.columns.get_level_values(0):

        raise ValueError(
            "Decoded experimental data not found."
        )

    df = loaded[path.stem].copy()

    # ----------------------------------
    # Validate decoded data
    # ----------------------------------

    validation_start = time.perf_counter()

    required_columns = {
        "tof",
        "sweep"
    }

    missing_columns = (
        required_columns - set(df.columns)
    )

    if missing_columns:

        raise ValueError(
            "Missing experimental data columns: "
            + ", ".join(
                sorted(missing_columns)
            )
        )

    if df.empty:

        raise ValueError(
            "No detector events found."
        )

    tof = df["tof"].to_numpy(
        dtype=np.float64,
        copy=True
    )

    finite = np.isfinite(tof)

    removed_events = int(
        np.count_nonzero(~finite)
    )

    if removed_events:

        df = df.loc[finite].copy()
        tof = tof[finite]

    if len(tof) == 0:

        raise ValueError(
            "No finite ToF values found."
        )

    # ----------------------------------
    # Calculate experimental statistics
    # ----------------------------------

    event_count = len(df)

    sweep_count = int(
        df["sweep"].nunique()
    )

    minimum_tof = float(
        np.min(tof)
    )

    maximum_tof = float(
        np.max(tof)
    )

    median_tof = float(
        np.median(tof)
    )

    minimum_sweep = int(
        df["sweep"].min()
    )

    maximum_sweep = int(
        df["sweep"].max()
    )

    validation_seconds = (
        time.perf_counter()
        - validation_start
    )

    total_seconds = (
        time.perf_counter()
        - start_time
    )

    # ----------------------------------
    # Return experimental data
    # ----------------------------------

    return {
        "file_path": path,

        "dataframe": df,

        "tof": tof,

        "event_count": event_count,

        "sweep_count": sweep_count,

        "time_patch":
            loader.last_time_patch,

        "record_count":
            loader.last_record_count,

        "minimum_tof": minimum_tof,

        "maximum_tof": maximum_tof,

        "median_tof": median_tof,

        "minimum_sweep": minimum_sweep,

        "maximum_sweep": maximum_sweep,

        "removed_events": removed_events,

        "decode_seconds": decode_seconds,

        "validation_seconds":
            validation_seconds,

        "total_seconds": total_seconds
    }


# ==========================================
# Background Qt worker
# ==========================================

class LSTLoadWorker(QThread):
    """
    Load experimental LST data in a
    separate Qt worker thread.
    """

    result_ready = Signal(object)

    error_occurred = Signal(str)

    status_changed = Signal(str)

    def __init__(
        self,
        file_path,
        parent=None
    ):

        super().__init__(parent)

        self.file_path = Path(file_path)

    def run(self):
        """
        Executed in the background thread.

        Never create or modify GUI widgets here.
        """

        try:

            self.status_changed.emit(
                f"Loading {self.file_path.name}..."
            )

            result = load_experimental_file(
                self.file_path
            )

            self.status_changed.emit(
                "Experimental data loaded."
            )

            self.result_ready.emit(result)

        except Exception as error:

            message = (
                f"Unable to load "
                f"{self.file_path.name}.\n\n"
                f"{type(error).__name__}: {error}"
            )

            traceback.print_exc()

            self.error_occurred.emit(
                message
            )

    # QThread automatically emits its built-in
    # finished signal when run() returns.


# ==========================================
# Independent worker validation
# ==========================================

class WorkerTestReceiver(QObject):
    """
    Receive background results in the
    main Qt thread.

    Used only for independent testing.
    """

    def __init__(self):

        super().__init__()

        self.result = None
        self.error = None

        self.heartbeat_count = 0

        self.main_thread = (
            QThread.currentThread()
        )

        self.correct_receiver_thread = None

        self.status_messages = []

    @Slot(object)
    def receive_result(self, result):

        self.correct_receiver_thread = (
            QThread.currentThread()
            == self.main_thread
        )

        self.result = result

    @Slot(str)
    def receive_error(self, message):

        self.error = message

    @Slot(str)
    def receive_status(self, message):

        self.status_messages.append(
            message
        )

        print(
            f"Worker status: {message}"
        )

    @Slot()
    def heartbeat(self):

        self.heartbeat_count += 1


# ==========================================
# Execute background worker
# ==========================================

def run_worker_test(file_path):

    receiver = WorkerTestReceiver()

    worker = LSTLoadWorker(
        file_path
    )

    event_loop = QEventLoop()

    # The main thread will execute this timer
    # while the background worker is loading.

    timer = QTimer()

    timer.setInterval(20)

    timer.timeout.connect(
        receiver.heartbeat
    )

    worker.result_ready.connect(
        receiver.receive_result
    )

    worker.error_occurred.connect(
        receiver.receive_error
    )

    worker.status_changed.connect(
        receiver.receive_status
    )

    worker.finished.connect(
        event_loop.quit
    )

    start_time = time.perf_counter()

    timer.start()

    worker.start()

    event_loop.exec()

    timer.stop()

    # Ensure the thread has completely stopped
    # before allowing it to be destroyed.

    worker.wait()

    elapsed = (
        time.perf_counter()
        - start_time
    )

    return {
        "result": receiver.result,

        "error": receiver.error,

        "heartbeat_count":
            receiver.heartbeat_count,

        "correct_receiver_thread":
            receiver.correct_receiver_thread,

        "status_messages":
            receiver.status_messages,

        "elapsed": elapsed,

        "thread_stopped":
            not worker.isRunning()
    }


# ==========================================
# Validate experimental file
# ==========================================

def validate_experimental_file(
    file_path,
    expected_events,
    expected_sweeps,
    expected_patch
):

    print("\n" + "=" * 75)

    print(
        "BACKGROUND LOADING TEST:",
        file_path.name
    )

    print("=" * 75)

    # ----------------------------------
    # Load normally for comparison
    # ----------------------------------

    print(
        "\nRunning synchronous reference..."
    )

    reference = load_experimental_file(
        file_path
    )

    print(
        "Synchronous loading time:",
        f"{reference['total_seconds']:.4f} s"
    )

    # ----------------------------------
    # Load in background thread
    # ----------------------------------

    print(
        "\nRunning background worker..."
    )

    test = run_worker_test(
        file_path
    )

    if test["error"] is not None:

        raise RuntimeError(
            test["error"]
        )

    result = test["result"]

    if result is None:

        raise RuntimeError(
            "Worker returned no result."
        )

    # ----------------------------------
    # Verify exact scientific agreement
    # ----------------------------------

    pd.testing.assert_frame_equal(
        reference["dataframe"],
        result["dataframe"],
        check_exact=True,
        check_dtype=True
    )

    np.testing.assert_array_equal(
        reference["tof"],
        result["tof"]
    )

    comparison_fields = (
        "event_count",
        "sweep_count",
        "time_patch",
        "record_count",
        "minimum_tof",
        "maximum_tof",
        "median_tof",
        "minimum_sweep",
        "maximum_sweep",
        "removed_events"
    )

    for field in comparison_fields:

        if reference[field] != result[field]:

            raise AssertionError(
                f"Worker mismatch in {field}."
            )

    if result["event_count"] != expected_events:

        raise AssertionError(
            "Unexpected detector event count."
        )

    if result["sweep_count"] != expected_sweeps:

        raise AssertionError(
            "Unexpected sweep count."
        )

    if result["time_patch"] != expected_patch:

        raise AssertionError(
            "Unexpected time patch."
        )

    if not test["correct_receiver_thread"]:

        raise RuntimeError(
            "Results were not received "
            "in the main Qt thread."
        )

    if not test["thread_stopped"]:

        raise RuntimeError(
            "Worker thread failed to stop."
        )

    # ----------------------------------
    # Report experimental statistics
    # ----------------------------------

    print("\nEXPERIMENTAL STATISTICS")
    print("-" * 75)

    print(
        "Time patch:",
        result["time_patch"]
    )

    print(
        "Binary records:",
        f"{result['record_count']:,}"
    )

    print(
        "Detector events:",
        f"{result['event_count']:,}"
    )

    print(
        "Sweeps with detections:",
        f"{result['sweep_count']:,}"
    )

    print(
        "Minimum ToF:",
        f"{result['minimum_tof']:.1f} ns"
    )

    print(
        "Maximum ToF:",
        f"{result['maximum_tof']:.1f} ns"
    )

    print(
        "Median ToF:",
        f"{result['median_tof']:.1f} ns"
    )

    print(
        "Minimum sweep:",
        result["minimum_sweep"]
    )

    print(
        "Maximum sweep:",
        result["maximum_sweep"]
    )

    print(
        "Non-finite events removed:",
        result["removed_events"]
    )

    # ----------------------------------
    # Report responsiveness
    # ----------------------------------

    print("\nTHREAD RESPONSIVENESS")
    print("-" * 75)

    print(
        "Worker loading time:",
        f"{result['total_seconds']:.4f} s"
    )

    print(
        "Complete threaded operation:",
        f"{test['elapsed']:.4f} s"
    )

    print(
        "Main-thread timer interval:",
        "20 ms"
    )

    print(
        "Main-thread timer callbacks:",
        test["heartbeat_count"]
    )

    if test["heartbeat_count"] > 0:

        print(
            "Main-thread responsiveness: PASS"
        )

    else:

        print(
            "Main-thread responsiveness: "
            "Not demonstrated by this run"
        )

    # ----------------------------------
    # Final validation report
    # ----------------------------------

    print("\nSCIENTIFIC VALIDATION")
    print("-" * 75)

    print(
        "Experimental DataFrame: EXACT MATCH"
    )

    print(
        "ToF array: EXACT MATCH"
    )

    print(
        "Sweep numbers: EXACT MATCH"
    )

    print(
        "Event ordering: EXACT MATCH"
    )

    print(
        "Experimental statistics: EXACT MATCH"
    )

    print(
        "Main-thread result delivery: PASS"
    )

    print(
        "Worker thread shutdown: PASS"
    )

    print(
        "Background loading validation: PASS"
    )

    return {
        "file": file_path.name,

        "events": result["event_count"],

        "synchronous_s":
            reference["total_seconds"],

        "threaded_s":
            test["elapsed"],

        "main_thread_callbacks":
            test["heartbeat_count"]
    }


# ==========================================
# Validate error handling
# ==========================================

def validate_error_handling(data_dir):

    print("\n" + "=" * 75)

    print("WORKER ERROR HANDLING TEST")

    print("=" * 75)

    missing_file = (
        data_dir
        / "__nonexistent_worker_test_file__.lst"
    )

    if missing_file.exists():

        raise RuntimeError(
            "Test file unexpectedly exists."
        )

    result = run_worker_test(
        missing_file
    )

    if result["error"] is None:

        raise AssertionError(
            "Missing file error was not reported."
        )

    if result["result"] is not None:

        raise AssertionError(
            "Failed worker returned "
            "experimental data."
        )

    if not result["thread_stopped"]:

        raise RuntimeError(
            "Failed worker did not shut down."
        )

    print(
        "\nExpected error received:"
    )

    print(
        result["error"]
    )

    print(
        "\nMissing-file detection: PASS"
    )

    print(
        "Error signal delivery: PASS"
    )

    print(
        "Worker shutdown after error: PASS"
    )

    print(
        "Error handling validation: PASS"
    )


# ==========================================
# Run independent background worker tests
# ==========================================

if __name__ == "__main__":

    # A Qt event loop is required to receive
    # signals from background threads.
    # No graphical window is needed.

    app = QCoreApplication.instance()

    if app is None:

        app = QCoreApplication([])

    data_dir = (
        Path(__file__).resolve().parents[1]
        / "data"
    )

    test_files = [
        {
            "filename": "test_run455.lst",
            "events": 24067,
            "sweeps": 4928,
            "patch": "1a"
        },
        {
            "filename": "2024_10_Hg_079.lst",
            "events": 136518,
            "sweeps": 34971,
            "patch": "32"
        }
    ]

    results = []

    for test in test_files:

        path = (
            data_dir / test["filename"]
        )

        if not path.exists():

            raise FileNotFoundError(path)

        result = validate_experimental_file(
            file_path=path,

            expected_events=test["events"],

            expected_sweeps=test["sweeps"],

            expected_patch=test["patch"]
        )

        results.append(result)

    validate_error_handling(data_dir)

    print("\n" + "=" * 75)

    print("BACKGROUND WORKER TEST SUMMARY")

    print("=" * 75)

    summary = pd.DataFrame(results)

    print(
        summary.to_string(
            index=False,
            float_format=lambda x: f"{x:.4f}"
        )
    )

    print(
        "\nAll background worker "
        "scientific validation tests passed."
    )

    print(
        "No experimental files or CSV "
        "files were modified."
    )
