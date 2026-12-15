"""What this computer can hold, and what a model needs: so that a model is started in a way that fits.

Three ways a model can run with the engine the app starts itself:

    all on the graphics card   weights, image projector and context memory fit in the card's free memory (fastest)
    shared                     as many layers as fit go on the card, the rest stays in ordinary memory (slower)
    processor only             no usable card: everything in ordinary memory (slowest)

On a Mac the graphics memory is the ordinary memory, so there is only "fits" or "does not fit".

llama.cpp decides the exact split itself when it is not told a layer count (its --fit, which measures the real
free memory when it starts). This module answers the questions that come before that: is there room at all, how
much context is safe, which model suits this computer. Its numbers are estimates and are named as such."""
import ctypes
import os
import platform
import re
import struct
import subprocess

MIN_CTX = 8192            # below this a full page (image + instructions + its transcription) may not fit: see docs
GOOD_CTX = 16384          # room for the densest pages, and what the text passes are sized for
CTX_STEPS = (8192, 12288, 16384, 24576, 32768, 49152, 65536)
OVERHEAD = 1.2e9          # work buffers, the image encoder's own memory, the program itself (an estimate)
GPU_MARGIN = 1.0e9        # left free on a graphics card: the desktop and other programs use it too
RAM_SHARE = 0.80          # of the ordinary memory that is free, how much the model may take
MAC_SHARE = 0.72          # of a Mac's memory, how much the graphics side may use (macOS's own ceiling is near this)

IS_MAC = platform.system() == "Darwin"
IS_WIN = os.name == "nt"


# ------------------------------------------------------------------------------------------- this computer
def ram():
    """-> (total, available) bytes of ordinary memory; (0, 0) when it cannot be read."""
    try:
        if IS_WIN:
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return int(ms.ullTotalPhys), int(ms.ullAvailPhys)
        if IS_MAC:
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout.strip())
            return total, int(total * 0.75)                 # macOS frees cached memory on demand: most of it is usable
        info = {}
        with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
            for row in f:
                k, _, v = row.partition(":")
                info[k] = int(v.split()[0]) * 1024
        return info.get("MemTotal", 0), info.get("MemAvailable", info.get("MemFree", 0))
    except Exception:
        return 0, 0


DEVICE_ROW = re.compile(r"^\s*([A-Za-z]+\d*):\s*(.+?)\s*\((\d+)\s*MiB,\s*(\d+)\s*MiB free\)\s*$")


def parse_devices(text):
    """llama-server --list-devices -> [{id, name, total, free}] (bytes). Its rows look like
    '  Vulkan0: NVIDIA GeForce RTX 3090 Ti (24564 MiB, 23012 MiB free)'."""
    out = []
    for row in (text or "").splitlines():
        m = DEVICE_ROW.match(row)
        if m:
            out.append({"id": m.group(1), "name": m.group(2), "total": int(m.group(3)) << 20, "free": int(m.group(4)) << 20})
    return out


# Graphics that share the computer's ordinary memory (built into the processor), and software renderers. Through
# Vulkan they report a large "memory" that is really the computer's own RAM, so on a laptop with an RTX 4060 the
# Intel graphics could look like the bigger card and be chosen (seen on Windows: the card shown with the wrong size).
INTEGRATED = re.compile(r"\b(UHD|Iris|HD Graphics|Intel\(R\) Graphics|Intel Graphics|Arc\(TM\) Graphics|Radeon\(TM\) Graphics|"
                        r"Radeon Graphics|Radeon Vega|Vega \d+ Graphics|Radeon \d{3}M|llvmpipe|lavapipe|SwiftShader|Microsoft Basic)\b", re.I)


def integrated(name):
    return bool(INTEGRATED.search(name or ""))


def gib(b):
    """Bytes as the GB a person sees in Windows or macOS (1024 x 1024 x 1024): an 8 GB card is 8, not 8.6."""
    v = (b or 0) / 2 ** 30
    return f"{v:.0f} GB" if v >= 9.5 else f"{v:.1f} GB"


def nvidia_smi():
    """NVIDIA cards from nvidia-smi, when llama.cpp cannot be asked (no engine, or it gave no answer)."""
    try:
        extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if IS_WIN else {}
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL, **extra)
        out = []
        for k, row in enumerate((r.stdout or "").splitlines()):
            parts = [x.strip() for x in row.split(",")]
            if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
                out.append({"id": f"CUDA{k}", "name": parts[0], "total": int(parts[1]) << 20, "free": int(parts[2]) << 20})
        return out
    except Exception:
        return []


_devices = {}


def devices(exe, fresh=False):
    """The graphics devices llama.cpp can use, asked of llama.cpp itself. [] when there are none or it cannot say."""
    if not exe:
        return []
    if exe in _devices and not fresh:
        return _devices[exe]
    found = []
    try:
        extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if IS_WIN else {}
        r = subprocess.run([exe, "--list-devices"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                           cwd=os.path.dirname(exe) or None, **extra)
        found = parse_devices((r.stdout or "") + "\n" + (r.stderr or ""))
    except Exception:
        found = []
    if not any(not integrated(g["name"]) for g in found) and not IS_MAC:
        found = found + [g for g in nvidia_smi() if not any(f["name"] == g["name"] for f in found)]
    _devices[exe] = found
    return found


def machine(exe=None, fresh=False):
    """-> {ram, ram_free, gpus: [...], gpu, gpu_free, unified, kind}: what the model may use.
    kind: "mac" (one shared memory), "gpu" (a card with its own memory), "cpu" (none found)."""
    total, avail = ram()
    gpus = [dict(g, integrated=integrated(g["name"])) for g in devices(exe, fresh) if g["total"] >= (1 << 30)]
    if IS_MAC:
        usable = int(total * MAC_SHARE)
        return {"ram": total, "ram_free": avail, "gpus": gpus, "gpu": usable, "gpu_free": min(usable, avail) if avail else usable,
                "unified": True, "kind": "mac"}
    # the card with its own memory: the largest such card, never graphics that borrow the ordinary memory
    best = max((g for g in gpus if not g["integrated"]), key=lambda g: g["total"], default=None)
    return {"ram": total, "ram_free": avail, "gpus": gpus, "gpu": best["total"] if best else 0, "gpu_free": best["free"] if best else 0,
            "gpu_name": best["name"] if best else "", "gpu_id": best["id"] if best else "", "unified": False, "kind": "gpu" if best else "cpu"}


# ------------------------------------------------------------------------------------------- a model file
_GG = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


def gguf_info(path, want=("block_count", "embedding_length", "attention.head_count", "attention.head_count_kv",
                          "attention.key_length", "attention.value_length", "context_length", "general.architecture")):
    """The few numbers of a GGUF file's header that say how much memory its context takes. {} when it cannot be read.
    Only the header is read, never the weights."""
    out = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return {}
            version, = struct.unpack("<I", f.read(4))
            if version < 2:
                return {}
            _tensors, count = struct.unpack("<QQ", f.read(16))

            def text():
                n, = struct.unpack("<Q", f.read(8))
                if n > (1 << 26):
                    raise ValueError("not a GGUF header")
                return f.read(n).decode("utf-8", "replace")

            def value(t, keep):
                if t in _GG:
                    size = struct.calcsize(_GG[t])
                    raw = f.read(size)
                    return struct.unpack("<" + _GG[t], raw)[0] if keep else None
                if t == 8:
                    return text()
                if t == 9:
                    et, n = struct.unpack("<IQ", f.read(12))
                    if et in _GG:                                # numbers: step over them in one go
                        f.seek(struct.calcsize(_GG[et]) * n, 1)
                        return None
                    for _ in range(n):
                        value(et, False)
                    return None
                raise ValueError("unknown GGUF type")

            for _ in range(min(count, 4096)):
                key = text()
                t, = struct.unpack("<I", f.read(4))
                keep = key == "general.architecture" or any(key.endswith("." + w) for w in want)
                v = value(t, keep)
                if keep and v is not None:
                    out[key.split(".", 1)[1] if key != "general.architecture" and "." in key else key] = v
    except Exception:
        return out
    return out


def kv_per_token(info, model_bytes=0):
    """Bytes of context memory per token: an estimate.

    The header gives the figure for a model whose every layer keeps a full attention cache (layers x heads x key and
    value sizes, at 16 bits). Newer models (the Qwen3.5 family and what is built on it) keep less, and the header
    does not say how much less, so the figure is capped in proportion to the model's size. That cap can come out
    too low for an older, plainer model; the margins below and llama.cpp's own measurement when it starts cover
    for it. A figure that is too high would be worse: it would call a working setup too big."""
    cap = int(model_bytes / 120000) if model_bytes else 150_000
    try:
        layers, width = int(info["block_count"]), int(info["embedding_length"])
        heads = int(info.get("attention.head_count") or 0)
        kv_heads = int(info.get("attention.head_count_kv") or heads or 0)
        k = int(info.get("attention.key_length") or (width // heads if heads else 0))
        v = int(info.get("attention.value_length") or k)
        if layers and kv_heads and k:
            return min(layers * kv_heads * (k + v) * 2, cap)
    except (KeyError, TypeError, ValueError):
        pass
    return cap


def model_needs(model_path, mmproj_path="", ctx=GOOD_CTX):
    """-> {weights, mmproj, per_token, ctx_bytes, total, layers}: what running this model takes at this context."""
    size = os.path.getsize(model_path) if model_path and os.path.isfile(model_path) else 0
    proj = os.path.getsize(mmproj_path) if mmproj_path and os.path.isfile(mmproj_path) else 0
    info = gguf_info(model_path) if size else {}
    return needs(size, proj, kv_per_token(info, size), ctx, int(info.get("block_count") or 0))


def needs(weights, mmproj, per_token, ctx, layers=0):
    ctx_bytes = int(per_token * ctx)
    return {"weights": int(weights), "mmproj": int(mmproj), "per_token": int(per_token), "ctx": int(ctx), "ctx_bytes": ctx_bytes,
            "total": int(weights + mmproj + ctx_bytes + OVERHEAD), "layers": int(layers)}


# ------------------------------------------------------------------------------------------- does it fit, and how
def plan(need, mach, use="auto"):
    """How this model would run on this computer. use: "auto", or "cpu" to keep off the graphics card.
    -> {mode: "gpu" | "shared" | "cpu" | "no", fits, on_gpu (share of the model on the card, 0..1), room, short,
        text (a sentence for the person), max_ctx, good_ctx}."""
    total = need["total"]
    gb = gib
    # free memory now, or what a computer of this size can free: whichever is more (caches are given up on demand)
    ram_room = int(max(mach["ram_free"] * RAM_SHARE, mach["ram"] * 0.6))
    known = bool(mach["ram"])
    out = {"mode": "cpu", "fits": True, "hard": False, "on_gpu": 0.0, "need": total, "short": 0}
    # "hard": the files alone are more than every byte of memory this computer has. Then starting is refused.
    # Anything short of that is only this module's estimate, so it is said as a warning and the model is tried.
    everything = mach["ram"] * 0.92 + (0 if mach["unified"] else mach["gpu"])
    if mach["unified"]:
        room = mach["gpu_free"] or mach["gpu"]
        out.update(mode="gpu", on_gpu=1.0, room=room, fits=total <= room or not known, short=max(0, total - room))
        out["hard"] = known and need["weights"] + need["mmproj"] > everything
        out["text"] = (f"Fits: about {gb(total)} of this Mac's {gb(mach['ram'])}." if out["fits"] else
                       f"Probably too big for this Mac: it needs about {gb(total)}, and about {gb(room)} can be used. Choose a smaller model or a smaller context.")
    else:
        card = max(0, mach["gpu_free"] - GPU_MARGIN) if use != "cpu" else 0
        if card and total <= card:
            out.update(mode="gpu", on_gpu=1.0, room=int(card))
            out["text"] = f"Fits on the graphics card: about {gb(total)} of {gb(mach['gpu'])}. Fastest."
        elif card >= 2e9 and total <= card + ram_room:
            # the context memory and the projector stay with the layers on the card; the weights that do not fit go to memory
            share = max(0.0, min(1.0, (card - need["mmproj"] - OVERHEAD) / max(1.0, need["weights"] + need["ctx_bytes"])))
            out.update(mode="shared", on_gpu=round(share, 2), room=int(card + ram_room))
            out["text"] = (f"Shared: about {round(share * 100)}% on the graphics card ({gb(mach['gpu'])}), the rest in memory. "
                           "It works, but slower than a model that fits on the card.")
        elif total <= ram_room or not known:
            out.update(mode="cpu", on_gpu=0.0, room=int(ram_room))
            out["text"] = ("On the processor only: " + ("no graphics card that llama.cpp can use was found. " if not mach["gpu"] else "kept off the graphics card. ")
                           + f"It needs about {gb(total)} of memory and will be slow. A smaller model is quicker.")
        else:
            room = int(card + ram_room)
            out.update(mode="no", fits=False, room=room, short=total - room, hard=need["weights"] + need["mmproj"] > everything)
            out["text"] = (f"Probably too big for this computer: it needs about {gb(total)}, and about {gb(room)} is free"
                           + (f" ({gb(mach['gpu_free'])} on the graphics card, the rest in memory)" if card else "")
                           + ". Choose a smaller model or a smaller context.")
    # how much context this model can have here, and what to suggest
    fixed = need["weights"] + need["mmproj"] + OVERHEAD
    room = out.get("room") or 0
    most = max((c for c in CTX_STEPS if fixed + need["per_token"] * c <= room), default=0) if known else CTX_STEPS[-1]
    # suggest the context that still leaves the model in its best mode (all on the card), if the minimum allows it
    best_room = (mach["gpu_free"] or mach["gpu"]) if mach["unified"] else max(0, mach["gpu_free"] - GPU_MARGIN) if use != "cpu" else 0
    on_card = max((c for c in CTX_STEPS if fixed + need["per_token"] * c <= best_room), default=0)
    good = min(GOOD_CTX, on_card) if on_card >= MIN_CTX else min(GOOD_CTX, most) if most >= MIN_CTX else MIN_CTX
    out.update(max_ctx=int(most), good_ctx=int(good), min_ctx=MIN_CTX)
    return out


def advice(mach):
    """A size class for choosing among the models on offer: how many bytes a model (with everything) may take to run
    well here: all on the card, or within a Mac's memory; on a computer without a card, a modest share of memory."""
    if mach["unified"]:
        return int(mach["gpu"])
    if mach["gpu_free"] >= 3e9:
        return int(max(0, mach["gpu"] - GPU_MARGIN))
    return int(mach["ram"] * 0.45)
