#!/usr/bin/env python3
"""status.py — métriques lecture seule pour le compte ha-ctl.

Renvoie un JSON sur stdout. Aucune écriture, aucun sudo.
Lisible par tout utilisateur (données /proc, /sys, df).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time


def read_first_line(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.readline().strip()
    except OSError:
        return ""


def read_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def cpu_percent(sample=0.3):
    """Usage CPU instantané en % via delta de /proc/stat."""
    def snapshot():
        with open("/proc/stat", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("cpu "):
                    parts = [int(x) for x in line.split()[1:]]
                    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
                    return idle, sum(parts)
        return 0, 0

    idle1, total1 = snapshot()
    time.sleep(sample)
    idle2, total2 = snapshot()
    dt = total2 - total1
    if dt <= 0:
        return 0.0
    return round(100.0 * (1.0 - (idle2 - idle1) / dt), 1)


def memory():
    meminfo = read_file("/proc/meminfo")
    values = {}
    for line in meminfo.splitlines():
        m = re.match(r"^(\w+):\s+(\d+)\s*kB", line)
        if m:
            values[m.group(1)] = int(m.group(2))
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", 0)
    used = total - available
    percent = round(100.0 * used / total, 1) if total else 0.0
    return {
        "total_mb": round(total / 1024.0, 1),
        "used_mb": round(used / 1024.0, 1),
        "percent": percent,
    }


def disk(path="/"):
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - free
    percent = round(100.0 * used / total, 1) if total else 0.0
    return {
        "mount": path,
        "total_gb": round(total / 1e9, 1),
        "used_gb": round(used / 1e9, 1),
        "percent": percent,
    }


def gpu():
    """Détecte NVIDIA (nvidia-smi) ou AMD/sysfs (gpu_busy_percent)."""
    # NVIDIA
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run(
                [smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5,
            )
            gpus = []
            for line in out.stdout.strip().splitlines():
                name, util, mem_used, mem_total, temp = [x.strip() for x in line.split(",")]
                gpus.append({
                    "name": name,
                    "util_percent": float(util) if util.isdigit() else None,
                    "mem_used_mb": float(mem_used) if mem_used.replace(".", "").isdigit() else None,
                    "mem_total_mb": float(mem_total) if mem_total.replace(".", "").isdigit() else None,
                    "temp_c": float(temp) if temp.replace(".", "").isdigit() else None,
                })
            if gpus:
                return {"type": "nvidia", "gpus": gpus}
        except (subprocess.SubprocessError, OSError, ValueError):
            pass

    # AMD / générique via sysfs
    busy_paths = []
    for base in ("/sys/class/drm",):
        try:
            for card in os.listdir(base):
                p = os.path.join(base, card, "device", "gpu_busy_percent")
                if os.path.exists(p):
                    busy_paths.append(p)
        except OSError:
            pass
    if busy_paths:
        utils = []
        for p in busy_paths:
            v = read_first_line(p)
            if v.replace(".", "").isdigit():
                utils.append(float(v))
        if utils:
            return {"type": "sysfs", "util_percent": round(sum(utils) / len(utils), 1)}

    return None


def battery():
    """Puissance instantanée (W) depuis /sys/class/power_supply (ACPI)."""
    base = "/sys/class/power_supply"
    try:
        entries = os.listdir(base)
    except OSError:
        return None
    for name in entries:
        if not name.upper().startswith("BAT"):
            continue
        d = os.path.join(base, name)
        power_now = read_first_line(os.path.join(d, "power_now"))   # µW
        current_now = read_first_line(os.path.join(d, "current_now"))  # µA
        voltage_now = read_first_line(os.path.join(d, "voltage_now")) # µV
        status = read_first_line(os.path.join(d, "status"))
        watts = None
        if power_now.isdigit():
            watts = round(int(power_now) / 1e6, 1)
        elif current_now.isdigit() and voltage_now.isdigit():
            watts = round(int(current_now) * int(voltage_now) / 1e12, 1)
        if watts is not None:
            return {
                "source": "battery",
                "watts": watts,
                "status": status or "Unknown",
            }
    return None


def main():
    payload = {
        "ts": int(time.time()),
        "hostname": read_first_line("/proc/sys/kernel/hostname"),
        "cpu_percent": cpu_percent(),
        "memory": memory(),
        "disk": disk("/"),
        "gpu": gpu(),
        "battery": battery(),
        "load_avg": read_first_line("/proc/loadavg"),
    }
    json.dump(payload, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
