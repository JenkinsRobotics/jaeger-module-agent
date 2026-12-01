"""Bounded host readings for Operator and menu; no agent or privileged daemon.

Apple GPU probe adapted from JaegerAI v1.0.5 jaeger_orchestration/sysmon.py
(Jenkins Robotics, Apache-2.0). Missing readings remain unknown, never fake 0%.
"""
import platform
import re
import subprocess
import threading
import time

_lock = threading.Lock()
_stamp = 0.0
_sample = {}


def sample():
    global _stamp, _sample
    with _lock:
        if time.monotonic() - _stamp < 2:
            return dict(_sample)
        result = {}
        try:
            import psutil
            ram = psutil.virtual_memory()
            result.update(cpu_percent=psutil.cpu_percent(interval=0.05), ram_percent=ram.percent,
                          ram_total_gb=round(ram.total / 1024**3, 1),
                          ram_used_gb=round((ram.total - ram.available) / 1024**3, 1),
                          swap_used_gb=round(psutil.swap_memory().used / 1024**3, 1))
        except ImportError:
            result["telemetry_error"] = "System monitoring requires the Operator dependencies (psutil)."
        if platform.system() == "Darwin":
            try:
                raw = subprocess.check_output(["/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"],
                    text=True, stderr=subprocess.DEVNULL, timeout=2)
                values = [int(n) for n in re.findall(r'"Device Utilization %"\s*=\s*(\d+)', raw)]
                if values:
                    result["gpu_percent"] = min(100, max(values))
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                import Foundation
                code = int(Foundation.NSProcessInfo.processInfo().thermalState())
                result["thermal"] = {0: "nominal", 1: "fair", 2: "serious", 3: "critical"}.get(code, "unknown")
            except (ImportError, AttributeError):
                pass
        ram_percent = result.get("ram_percent", 0)
        result["pressure"] = ("high" if ram_percent >= 90 or result.get("thermal") in {"serious", "critical"}
                              else "elevated" if ram_percent >= 75 or result.get("swap_used_gb", 0) >= 4 else "nominal") if "ram_percent" in result else "unknown"
        _sample, _stamp = result, time.monotonic()
        return dict(result)
