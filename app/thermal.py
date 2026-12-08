"""Temperatures of this computer, for the limit that pauses the model when it runs hot.

Sources, tried in this order and combined:
  nvidia-smi                  GPU temperature on any system with an NVIDIA card
  macOS HID sensors           Apple Silicon: the die sensors the system itself reads (CPU cores, GPU, SoC),
                              through IOKit, without administrator rights
  /sys/class/thermal, hwmon   Linux CPU temperature
  pmset -g therm              macOS fallback: no temperature, only whether the system is already slowing the
                              processor down because of heat ("pressure")

read() never raises: a sensor that is missing or fails simply gives None. Only this computer can be measured.
A model running on another computer cannot be, which the settings screen says.
"""
import glob
import platform
import shutil
import os
import subprocess
import threading
import time

_cache = {"t": 0.0, "value": None}
_lock = threading.Lock()
_QUIET = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}   # no console window flashing up
_mac_state = {"tried": False, "fn": None}


def _nvidia():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=6, **_QUIET)
        vals = [float(x) for x in r.stdout.split() if x.strip().replace(".", "", 1).isdigit()]
        return max(vals) if vals else None
    except Exception:
        return None


def _linux_cpu():
    best = None
    for pat in ("/sys/class/thermal/thermal_zone*/temp", "/sys/class/hwmon/hwmon*/temp*_input"):
        for f in glob.glob(pat):
            try:
                with open(f) as fh:
                    v = float(fh.read().strip()) / 1000.0
                if 5 < v < 130 and (best is None or v > best):
                    best = v
            except (OSError, ValueError):
                continue
    return best


def _mac_hid_reader():
    """Build a function that reads Apple Silicon's temperature sensors -> {name: degrees C}. The IOHID event
    system is what the system's own tools use; it needs no special rights. None when it is not available."""
    import ctypes
    import ctypes.util
    cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    io = ctypes.CDLL(ctypes.util.find_library("IOKit"))
    vp, c_long = ctypes.c_void_p, ctypes.c_long
    cf.CFStringCreateWithCString.restype, cf.CFStringCreateWithCString.argtypes = vp, [vp, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFNumberCreate.restype, cf.CFNumberCreate.argtypes = vp, [vp, c_long, vp]
    cf.CFDictionaryCreate.restype = vp
    cf.CFDictionaryCreate.argtypes = [vp, ctypes.POINTER(vp), ctypes.POINTER(vp), c_long, vp, vp]
    cf.CFArrayGetCount.restype, cf.CFArrayGetCount.argtypes = c_long, [vp]
    cf.CFArrayGetValueAtIndex.restype, cf.CFArrayGetValueAtIndex.argtypes = vp, [vp, c_long]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFStringGetCString.argtypes = [vp, ctypes.c_char_p, c_long, ctypes.c_uint32]
    cf.CFRelease.argtypes = [vp]
    io.IOHIDEventSystemClientCreate.restype, io.IOHIDEventSystemClientCreate.argtypes = vp, [vp]
    io.IOHIDEventSystemClientSetMatching.argtypes = [vp, vp]
    io.IOHIDEventSystemClientCopyServices.restype, io.IOHIDEventSystemClientCopyServices.argtypes = vp, [vp]
    io.IOHIDServiceClientCopyProperty.restype, io.IOHIDServiceClientCopyProperty.argtypes = vp, [vp, vp]
    io.IOHIDServiceClientCopyEvent.restype = vp
    io.IOHIDServiceClientCopyEvent.argtypes = [vp, ctypes.c_int64, ctypes.c_int32, ctypes.c_int64]
    io.IOHIDEventGetFloatValue.restype, io.IOHIDEventGetFloatValue.argtypes = ctypes.c_double, [vp, ctypes.c_int32]
    UTF8, SINT32, TEMPERATURE = 0x08000100, 3, 15

    def cfstr(s):
        return cf.CFStringCreateWithCString(None, s.encode(), UTF8)

    def cfnum(n):
        v = ctypes.c_int32(n)
        return cf.CFNumberCreate(None, SINT32, ctypes.byref(v))
    keys = (vp * 2)(cfstr("PrimaryUsagePage"), cfstr("PrimaryUsage"))
    vals = (vp * 2)(cfnum(0xFF00), cfnum(5))                       # Apple vendor page, temperature sensors
    key_cb = ctypes.byref(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"))
    val_cb = ctypes.byref(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))
    match = cf.CFDictionaryCreate(None, keys, vals, 2, key_cb, val_cb)
    client = io.IOHIDEventSystemClientCreate(None)
    if not client or not match:
        return None
    io.IOHIDEventSystemClientSetMatching(client, match)
    product = cfstr("Product")

    def read():
        out = {}
        services = io.IOHIDEventSystemClientCopyServices(client)
        if not services:
            return out
        try:
            for i in range(cf.CFArrayGetCount(services)):
                svc = cf.CFArrayGetValueAtIndex(services, i)
                name_ref = io.IOHIDServiceClientCopyProperty(svc, product)
                if not name_ref:
                    continue
                buf = ctypes.create_string_buffer(128)
                named = cf.CFStringGetCString(name_ref, buf, 128, UTF8)
                cf.CFRelease(name_ref)
                event = io.IOHIDServiceClientCopyEvent(svc, TEMPERATURE, 0, 0)
                if not event:
                    continue
                value = io.IOHIDEventGetFloatValue(event, TEMPERATURE << 16)
                cf.CFRelease(event)
                if named and 5 < value < 130:
                    out[buf.value.decode("utf-8", "replace")] = float(value)
        finally:
            cf.CFRelease(services)
        return out
    return read


def _mac():
    """-> (gpu, cpu, pressure)."""
    if not _mac_state["tried"]:
        _mac_state["tried"] = True
        try:
            fn = _mac_hid_reader()
            if fn and fn():
                _mac_state["fn"] = fn
        except Exception:
            _mac_state["fn"] = None
    gpu = cpu = None
    if _mac_state["fn"]:
        try:
            for name, v in _mac_state["fn"]().items():
                low = name.lower()
                if "gpu" in low:
                    gpu = v if gpu is None else max(gpu, v)
                elif any(k in low for k in ("acc", "tdie", "soc", "cpu")):
                    cpu = v if cpu is None else max(cpu, v)
        except Exception:
            pass
        if gpu is None:
            gpu = cpu                                              # one chip: its hottest point stands for both
    pressure = None
    if gpu is None and cpu is None:
        try:
            r = subprocess.run(["pmset", "-g", "therm"], capture_output=True, text=True, timeout=6, **_QUIET)
            for line in r.stdout.splitlines():
                if "CPU_Speed_Limit" in line:
                    pressure = int(line.split("=")[-1].strip()) < 100
        except Exception:
            pass
    return gpu, cpu, pressure


def read(max_age=2.0):
    """-> {"gpu": degrees C or None, "cpu": degrees C or None, "pressure": True/False/None, "source": text}."""
    now = time.time()
    if _cache["value"] is not None and now - _cache["t"] < max_age:
        return _cache["value"]
    # one reading at a time: asking the graphics driver can take seconds, and a second caller that arrives
    # meanwhile is better served by the last reading than by starting another
    if not _lock.acquire(blocking=_cache["value"] is None):
        return _cache["value"]
    try:
        return _read_now()
    finally:
        _lock.release()


def latest():
    """The last reading, however old, without asking the sensors (a first reading if there is none yet). For
    the interface, which must never wait on a slow driver; the engine's watch keeps the reading fresh."""
    return _cache["value"] if _cache["value"] is not None else read()


def _read_now():
    now = time.time()
    gpu = cpu = pressure = None
    source = []
    system = platform.system()
    n = _nvidia()
    if n is not None:
        gpu = n
        source.append("nvidia-smi")
    if system == "Darwin":
        g, c, pressure = _mac()
        if g is not None or c is not None:
            source.append("macOS sensors")
        elif pressure is not None:
            source.append("macOS thermal state")
        gpu = gpu if gpu is not None else g
        cpu = c
    elif system == "Linux":
        cpu = _linux_cpu()
        if cpu is not None:
            source.append("system sensors")
    out = {"gpu": None if gpu is None else round(gpu, 1), "cpu": None if cpu is None else round(cpu, 1),
           "pressure": pressure, "source": ", ".join(source)}
    _cache.update(t=now, value=out)
    return out


def over(reading, limit_gpu, limit_cpu, margin=0.0):
    """Is the reading over a limit (minus margin)? -> a short description of what is hot, or ''. A limit of 0
    is off. With no temperature at all but the system already slowing down for heat, that counts as hot."""
    hot = []
    if limit_gpu and reading.get("gpu") is not None and reading["gpu"] >= limit_gpu - margin:
        hot.append(f"GPU at {reading['gpu']:.0f}°C (limit {limit_gpu:.0f}°C)")
    if limit_cpu and reading.get("cpu") is not None and reading["cpu"] >= limit_cpu - margin:
        hot.append(f"CPU at {reading['cpu']:.0f}°C (limit {limit_cpu:.0f}°C)")
    if not hot and (limit_gpu or limit_cpu) and reading.get("gpu") is None and reading.get("cpu") is None \
            and reading.get("pressure"):
        hot.append("the system reports it is running hot")
    return ", ".join(hot)
