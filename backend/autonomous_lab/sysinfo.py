"""Host-Ressourcen ohne Zusatzpakete (für Command Center)."""
import os
import shutil
import subprocess
import time


def _cpu_times() -> tuple[int, int]:
    with open("/proc/stat") as f:
        vals = [int(x) for x in f.readline().split()[1:]]
    idle = vals[3] + vals[4]
    return idle, sum(vals)


def cpu_percent(interval: float = 0.2) -> float:
    i1, t1 = _cpu_times()
    time.sleep(interval)
    i2, t2 = _cpu_times()
    dt = t2 - t1
    return round(100.0 * (1 - (i2 - i1) / dt), 1) if dt else 0.0


def memory() -> dict:
    info = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
    total, avail = info["MemTotal"], info["MemAvailable"]
    return {"total_bytes": total, "available_bytes": avail,
            "used_percent": round(100 * (1 - avail / total), 1)}


def gpus() -> list[dict]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return []
    res = []
    for line in out.strip().splitlines():
        name, util, used, total, temp = [x.strip() for x in line.split(",")]
        res.append({"name": name, "util_percent": float(util), "mem_used_mb": float(used),
                    "mem_total_mb": float(total), "temp_c": float(temp)})
    return res


def snapshot() -> dict:
    du = shutil.disk_usage(os.path.expanduser("~"))
    return {"cpu_percent": cpu_percent(), "cpu_count": os.cpu_count(), "memory": memory(),
            "gpus": gpus(), "disk": {"total_bytes": du.total, "free_bytes": du.free}}
