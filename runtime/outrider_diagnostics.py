"""Read-only Linux health signals. Missing probes are reported as null."""
from pathlib import Path
import subprocess


def report(proc=Path("/proc")):
    pressure = {}
    for resource in ("cpu", "memory", "io"):
        try:
            lines = (proc / "pressure" / resource).read_text().splitlines()
            pressure[resource] = {
                row[0]: float(row[1].removeprefix("avg10="))
                for row in map(str.split, lines)
            } or None
        except (OSError, IndexError, ValueError):
            pressure[resource] = None
    try:
        failed = subprocess.check_output(
            ["systemctl", "--failed", "--plain", "--no-legend", "--no-pager"],
            text=True, stderr=subprocess.DEVNULL, timeout=3)
        units = [line.split()[0] for line in failed.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        units = None
    return dict(pressure_percent_10s=pressure, failed_units=units)
