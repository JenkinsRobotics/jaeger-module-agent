"""Bounded system inventory and process readings for the operator dashboard.

Process names and resource counters only: never command lines or environments.
CPU is sampled between requests; a first process sample stays unknown.
"""
import os
import platform
import subprocess
import threading
import time
from functools import lru_cache

_lock = threading.Lock()
_stamp = 0.0
_cached = {}
_previous = {}


@lru_cache(maxsize=1)
def identity():
    values = {"os_name": f"{platform.system()} {platform.release()}", "cpu_name": platform.processor() or platform.machine()}
    if platform.system() == "Darwin":
        values["os_name"] = f"macOS {platform.mac_ver()[0]}"
        for field, key in (("cpu_name", "machdep.cpu.brand_string"), ("hardware_model", "hw.model")):
            try:
                values[field] = subprocess.check_output(["/usr/sbin/sysctl", "-n", key], text=True, timeout=1).strip()
            except (OSError, subprocess.SubprocessError):
                pass
    return values


def sample():
    global _cached, _stamp, _previous
    with _lock:
        now = time.monotonic()
        if now - _stamp < 3:
            return _cached
        result = {**identity(), "sampled_at": time.time(), "processes": []}
        try:
            import psutil
            ram, swap = psutil.virtual_memory(), psutil.swap_memory()
            result.update(cpu_cores=psutil.cpu_count(logical=False), cpu_threads=psutil.cpu_count(),
                          ram_available_gb=round(ram.available / 1024**3, 1),
                          swap_total_gb=round(swap.total / 1024**3, 1),
                          uptime_s=max(0, int(time.time() - psutil.boot_time())))
            if hasattr(os, "getloadavg"):
                result["load_average"] = [round(n, 2) for n in os.getloadavg()]
            snapshots, rows = {}, []
            elapsed = now - _stamp
            for proc in psutil.process_iter(["pid", "name", "memory_info", "cpu_times", "create_time"]):
                try:
                    info = proc.info
                    if not info["memory_info"] or not info["cpu_times"]:
                        continue
                    key = (info["pid"], info["create_time"])
                    cpu = info["cpu_times"].user + info["cpu_times"].system
                    previous = _previous.get(key)
                    snapshots[key] = cpu
                    rows.append({"pid": info["pid"], "name": info["name"] or "Unknown process",
                                 "memory_mb": round(info["memory_info"].rss / 1024**2, 1),
                                 "cpu_percent": round(max(0, cpu - previous) / elapsed * 100, 1)
                                 if previous is not None and elapsed > 0 else None,
                                 "role": "Agent service" if info["pid"] == os.getpid() else ""})
                except (psutil.Error, OSError, KeyError, TypeError, AttributeError):
                    continue
            rows.sort(key=lambda row: row["memory_mb"], reverse=True)
            watched = [row for row in rows if row["role"]]
            result["processes"] = watched + [row for row in rows if not row["role"]][:9]
            _previous = snapshots
        except (ImportError, OSError) as exc:
            result["monitor_error"] = f"Detailed system readings unavailable: {type(exc).__name__}"
        _cached, _stamp = result, now
        return result
