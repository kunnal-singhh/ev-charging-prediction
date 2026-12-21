"""Benchmark EVConnect inference latency across batch sizes 1, 100, and 1000."""

import ctypes
import os
import platform
import sys
import time
from pathlib import Path

import numpy as np

try:
    import winreg
except ImportError:
    winreg = None

SERVICE_DIR = Path(__file__).resolve().parent
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))

from app.feature_engineering import create_features  # noqa: E402
from app.main import FEATURE_NAMES, model  # noqa: E402
from app.occupancy_service import (  # noqa: E402
    _stations,
    get_batch_occupancy_history,
    get_latest_timestamp,
)


def _get_windows_cpu_name() -> str:
    if winreg is not None:
        try:
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            )
            name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            winreg.CloseKey(key)
            return str(name).strip()
        except OSError:
            pass
    return platform.processor() or "Unknown CPU"


def _get_total_ram_gb() -> float | None:
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return mem.ullTotalPhys / (1024 ** 3)
    return None


def _summarize(samples_ms: list[float], batch_size: int) -> dict[str, float]:
    arr = np.asarray(samples_ms, dtype=np.float64)
    total_median = float(np.median(arr))
    total_p95 = float(np.percentile(arr, 95))
    total_mean = float(np.mean(arr))
    return {
        "total_median_ms": total_median,
        "total_p95_ms": total_p95,
        "total_mean_ms": total_mean,
        "per_item_median_ms": total_median / batch_size,
        "per_item_p95_ms": total_p95 / batch_size,
        "per_item_mean_ms": total_mean / batch_size,
    }


def _build_batch_inputs(batch_size: int, station_ids: list[str], timestamp: str) -> list[tuple[str, str]]:
    n_stations = len(station_ids)
    return [(station_ids[i % n_stations], timestamp) for i in range(batch_size)]


def _run_pipeline(items: list[tuple[str, str]]) -> np.ndarray:
    input_matrix = _build_feature_matrix(items)
    return model.predict_proba(input_matrix)[:, 1]


def _build_feature_matrix(items: list[tuple[str, str]]) -> np.ndarray:
    batch_station_ids = [sid for sid, _ in items]
    timestamp = items[0][1]
    histories = get_batch_occupancy_history(batch_station_ids, timestamp)
    feature_rows = []
    for sid, ts in items:
        occupancy_history = histories[sid]
        features = create_features(
            station_id=sid,
            timestamp=ts,
            occupancy_history=occupancy_history,
        )
        feature_rows.append([features[f] for f in FEATURE_NAMES])
    return np.array(feature_rows, dtype=np.float32)


def main() -> None:
    if model is None:
        raise RuntimeError("XGBoost model is not loaded")

    station_ids = list(_stations)
    latest_ts = str(get_latest_timestamp())
    batch_sizes = [1, 100, 1000]
    warmup_runs = 3
    measured_runs = 20

    ram_gb = _get_total_ram_gb()
    ram_str = f"{ram_gb:.2f} GiB" if ram_gb is not None else "Unknown"

    print("=== Machine Specs ===")
    print(f"OS: {platform.platform()}")
    print(f"CPU: {_get_windows_cpu_name()}")
    print(f"Logical CPUs: {os.cpu_count()}")
    print(f"Total RAM: {ram_str}")
    print(f"Python: {platform.python_version()}")
    print(f"Stations available: {len(station_ids)} | Timestamp used: {latest_ts}")
    print(f"Warmup runs: {warmup_runs} | Measured runs per batch size: {measured_runs}")
    print()

    model_only_results = []
    pipeline_results = []

    for bs in batch_sizes:
        items = _build_batch_inputs(bs, station_ids, latest_ts)
        input_matrix = _build_feature_matrix(items)

        # Warmup model.predict_proba only
        for _ in range(warmup_runs):
            _ = model.predict_proba(input_matrix)[:, 1]

        model_samples_ms: list[float] = []
        for _ in range(measured_runs):
            t0 = time.perf_counter()
            _ = model.predict_proba(input_matrix)[:, 1]
            t1 = time.perf_counter()
            model_samples_ms.append((t1 - t0) * 1000.0)
        model_stats = _summarize(model_samples_ms, bs)
        model_stats["batch_size"] = bs
        model_only_results.append(model_stats)

        # Warmup full pipeline (history lookup + feature engineering + np.array + predict_proba)
        for _ in range(warmup_runs):
            _ = _run_pipeline(items)

        pipe_samples_ms: list[float] = []
        for _ in range(measured_runs):
            t0 = time.perf_counter()
            _ = _run_pipeline(items)
            t1 = time.perf_counter()
            pipe_samples_ms.append((t1 - t0) * 1000.0)
        pipe_stats = _summarize(pipe_samples_ms, bs)
        pipe_stats["batch_size"] = bs
        pipeline_results.append(pipe_stats)

    print("=== Benchmark 1: Model predict_proba only (precomputed float32 matrix -> model.predict_proba[:, 1]) ===")
    print(f"{'Batch':>7} | {'Total Median (ms)':>17} | {'Total p95 (ms)':>14} | {'Per-Item Median (ms)':>20} | {'Per-Item p95 (ms)':>17}")
    print("-" * 87)
    for r in model_only_results:
        print(
            f"{r['batch_size']:>7d} | {r['total_median_ms']:>17.4f} | {r['total_p95_ms']:>14.4f} | "
            f"{r['per_item_median_ms']:>20.6f} | {r['per_item_p95_ms']:>17.6f}"
        )

    print()
    print("=== Benchmark 2: Full inference pipeline (get_batch_occupancy_history + create_features + np.array + model.predict_proba) ===")
    print(f"{'Batch':>7} | {'Total Median (ms)':>17} | {'Total p95 (ms)':>14} | {'Per-Item Median (ms)':>20} | {'Per-Item p95 (ms)':>17}")
    print("-" * 87)
    for r in pipeline_results:
        print(
            f"{r['batch_size']:>7d} | {r['total_median_ms']:>17.4f} | {r['total_p95_ms']:>14.4f} | "
            f"{r['per_item_median_ms']:>20.6f} | {r['per_item_p95_ms']:>17.6f}"
        )


if __name__ == "__main__":
    main()
