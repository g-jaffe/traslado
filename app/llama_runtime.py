"""The llama-server the app starts itself ("Run it for me on this computer").

It is started with the model's own multi-token-prediction (MTP) drafts when the build and the model have them:
about 2.2x faster writing with identical output. A model without an MTP head makes the server exit at startup
with that flag, so the first start tries with it, falls back to starting without, and the result is remembered
per model file (the same approach as launch_llama() in squeezer.py).

The process belongs to the app: it is stopped when the app quits, and a server left over from a crash is found
through a pid file and stopped at the next start.
"""
import logging
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import hardware
from .paths import LLAMA_EXE, bundled_llama_dir, data_dir, log_dir
from .vendor import squeezer as sqz

log = logging.getLogger("traslado.runtime")


def find_llama_server():
    """-> (path, where it came from) or (None, None): the copy shipped inside the app first, then one the user
    has installed (PATH, Homebrew and the other usual places)."""
    env = os.environ.get("TRASLADO_LLAMA_SERVER")
    if env and os.path.isfile(env):
        return env, "TRASLADO_LLAMA_SERVER"
    if os.environ.get("TRASLADO_NO_LOCAL_ENGINE"):      # the checks: as on a computer with no llama.cpp at all
        return None, None
    d = bundled_llama_dir()
    if d:
        return str(d / LLAMA_EXE), "bundled"
    exe = shutil.which("llama-server")
    if exe:
        return exe, "installed"
    try:
        exe, why = sqz.find_llama_server({})
        return (exe, "installed") if exe else (None, None)
    except SystemExit:
        return None, None


class ManagedServer:
    def __init__(self, settings):
        self.settings = settings
        self.lock = threading.RLock()          # one start at a time; status() and stop() never wait for it
        self.proc = None
        self.pending = None                    # a process that is still loading its model
        self.suspended = False
        self.closing = threading.Event()       # set when the app quits: no new starts after that
        self.url = None
        self.model = None
        self.mmproj = None
        self._fit_known, self.placed = {}, None
        self.mtp = False
        self.state = "stopped"          # stopped | starting | running | failed
        self.error = ""
        self.pidfile = str(data_dir() / "llama-server.pid")
        self.logfile = str(log_dir() / "llama-server.log")

    # -- housekeeping
    def _kill_stale(self):
        try:
            with open(self.pidfile) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return
        try:
            if os.name == "nt":               # no ps on Windows: ask tasklist for the program's name
                cmd = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                     timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            else:
                cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5).stdout
            if "llama-server" in cmd:
                log.info("stopping a llama-server left over from an earlier run (pid %d)", pid)
                os.kill(pid, signal.SIGTERM)
                time.sleep(1.0)
        except Exception:
            pass
        try:
            os.remove(self.pidfile)
        except OSError:
            pass

    def _has_mtp_flag(self, exe):
        try:
            r = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=60)
            return "draft-mtp" in (r.stdout + r.stderr)
        except Exception:
            return False

    def _help(self, exe):
        """llama-server's --help text, asked once per program."""
        if exe not in self._fit_known:
            try:
                extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
                r = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                                   cwd=os.path.dirname(exe) or None, **extra)
                self._fit_known[exe] = (r.stdout or "") + (r.stderr or "")
            except Exception:
                self._fit_known[exe] = ""
        return self._fit_known[exe]

    def _has_flag(self, exe, flag):
        return flag in self._help(exe)

    def _has_fit(self, exe):
        """Does this llama-server place the layers itself to fit the free memory (--fit)?"""
        return self._has_flag(exe, "--fit-target")

    def _placement(self, exe, model, mmproj, ctx):
        """Where the model's layers go: the options for llama-server, and self.placed for the interface.

        Until 0.32.0 the app always said "everything on the graphics card" (-ngl 99). A model bigger than the card
        then failed to start, where it could have run with part of it in ordinary memory. Now:
          - "cpu" in the settings: nothing on the card;
          - a llama-server that fits layers itself (--fit, 2026 builds): it is left to do so, measuring the real
            free memory as it starts, with a margin left free on the card;
          - an older llama-server: the app works the share out from its own estimate."""
        use = (self.settings.get().get("advanced") or {}).get("gpu") or "auto"
        mach = hardware.machine(exe, fresh=True)
        need = hardware.model_needs(model, mmproj, ctx)
        pl = hardware.plan(need, mach, use)
        self.placed = {"mode": pl["mode"], "on_gpu": pl["on_gpu"], "text": pl["text"], "fits": pl["fits"], "by": "estimate"}
        if use == "cpu" or (pl["mode"] == "cpu" and not mach["unified"]):
            return ["-ngl", "0"]
        # Only the card chosen above: llama.cpp otherwise spreads layers over every device it lists, the graphics
        # built into the processor included, which borrows ordinary memory and slows the whole model down.
        dev = []
        if not mach["unified"] and mach.get("gpu_id") and len(mach["gpus"]) > 1 and self._has_flag(exe, "--device"):
            dev = ["--device", mach["gpu_id"]]
        if self._has_fit(exe):
            self.placed["by"] = "llama.cpp"
            # the margin left free on the card: llama.cpp's usual 1 GB, plus room for the image projector, which
            # is loaded after the layers are placed
            margin = int((hardware.GPU_MARGIN + need["mmproj"] * 1.3) // (1 << 20))
            return dev + ["--fit", "on", "--fit-target", str(margin)]
        if pl["mode"] == "shared" and need["layers"]:
            return dev + ["-ngl", str(max(0, int(need["layers"] * pl["on_gpu"])))]
        return dev + ["-ngl", "99"]

    def _spawn(self, exe, model, mmproj, ctx, with_mtp):
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            port = so.getsockname()[1]
        cmd = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx), "-np", "1"]
        cmd += self._placement(exe, model, mmproj, ctx)
        if mmproj:
            cmd += ["--mmproj", mmproj]
        if with_mtp:
            cmd += ["--spec-type", "draft-mtp"]
        sink = open(self.logfile, "a", encoding="utf-8")
        sink.write("\n$ llama-server " + " ".join(cmd[1:]) + "\n")
        sink.flush()
        env = dict(os.environ)
        env.pop("LLAMA_API_KEY", None)
        extra = {}
        if os.name == "nt":
            # its own process group, and no console window: Ctrl-C in the app's console then reaches the app
            # only, which stops the model itself in an orderly way
            extra["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(cmd, stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                cwd=os.path.dirname(exe) or None, env=env, **extra)
        self.pending = proc
        try:
            with open(self.pidfile, "w") as f:
                f.write(str(proc.pid))
        except OSError:
            pass
        return proc, f"http://127.0.0.1:{port}"

    def _wait_ready(self, proc, url, stop, limit=900):
        """-> True when the server answers, False when the process exited or the wait ran out."""
        t0 = time.time()
        while time.time() - t0 < limit:
            if self._halt(stop):
                return False
            if proc.poll() is not None:
                return False
            try:
                with urllib.request.urlopen(url + "/health", timeout=2) as r:
                    if r.status == 200:
                        return True
            except urllib.error.HTTPError:
                pass                      # 503 while the model loads
            except Exception:
                pass
            time.sleep(0.5)
        return False

    def _halt(self, stop):
        return self.closing.is_set() or (stop is not None and stop.is_set())

    def suspend(self, on):
        """Pause (True) or continue (False) the running server, for the temperature limit. A paused process
        does no work at all, so the machine cools; the call in progress simply waits. -> did it apply?"""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return False
        try:
            if os.name == "nt":
                # Windows has no stop signal; the system call behind Task Manager's "Suspend" does the same
                import ctypes
                ntdll = ctypes.windll.ntdll
                handle = ctypes.c_void_p(int(proc._handle))
                status = ntdll.NtSuspendProcess(handle) if on else ntdll.NtResumeProcess(handle)
                if status != 0:
                    return False
            elif hasattr(signal, "SIGSTOP"):
                os.kill(proc.pid, signal.SIGSTOP if on else signal.SIGCONT)
            else:
                return False
            self.suspended = bool(on)
            return True
        except Exception:
            return False

    def _terminate(self, proc):
        if proc is None or proc.poll() is not None:
            return
        if self.suspended:
            self.suspend(False)                        # a paused process cannot act on a request to quit
        elif hasattr(signal, "SIGCONT"):
            try:
                os.kill(proc.pid, signal.SIGCONT)
            except OSError:
                pass
        self.suspended = False
        proc.terminate()
        try:
            proc.wait(15 if os.name != "nt" else 5)
        except Exception:
            proc.kill()

    def _log_tail(self):
        try:
            with open(self.logfile, encoding="utf-8", errors="replace") as f:
                lines = [x.strip() for x in f.read()[-6000:].splitlines() if x.strip()]
        except OSError:
            return ""
        errs = [x for x in lines if any(w in x.lower() for w in ("error", "failed", "unsupported", "not supported"))]
        return (errs or lines or [""])[-1][-200:]

    # -- start / stop
    def ensure(self, model, mmproj="", ctx=16384, mtp="auto", stop=None):
        """Make sure a server with this model is running. -> its address. Raises RuntimeError with a message
        that can be shown to the user."""
        with self.lock:
            if self.proc is not None and self.proc.poll() is None and self.state == "running" \
                    and self.model == model and self.mmproj == (mmproj or ""):
                return self.url
            if self.closing.is_set():
                raise RuntimeError("stopped")
            self._stop_now()
            exe, _where = find_llama_server()
            if not exe:
                self.state, self.error = "failed", "The llama.cpp engine is missing from this copy of the app."
                raise RuntimeError(self.error)
            if not model or not os.path.isfile(model):
                self.state, self.error = "failed", "The model file is no longer where it was. Choose it again in the model settings."
                raise RuntimeError(self.error)
            hard = hardware.plan(hardware.model_needs(model, mmproj, ctx), hardware.machine(exe, fresh=True),
                                 (self.settings.get().get("advanced") or {}).get("gpu") or "auto")
            if hard["hard"]:                              # the files alone are more than all the memory there is
                self.state = "failed"
                self.error = ("This model is too big for this computer: its files alone are more than all of its memory. "
                              "Choose a smaller model in Settings.")
                raise RuntimeError(self.error)
            self._kill_stale()
            self.state, self.error = "starting", ""
            key = os.path.realpath(model)
            known = (self.settings.get().get("mtp_known") or {}).get(key)
            try_mtp = mtp != "off" and known is not False and self._has_mtp_flag(exe)
            proc, url, ok = None, None, False
            if try_mtp:
                proc, url = self._spawn(exe, model, mmproj, ctx, True)
                ok = self._wait_ready(proc, url, stop)
                if not ok:
                    self._terminate(proc)
                    if self._halt(stop):
                        self.state = "stopped"
                        raise RuntimeError("stopped")
                    log.info("the server did not start with MTP drafts; starting without them")
            if not ok:
                proc, url = self._spawn(exe, model, mmproj, ctx, False)
                ok = self._wait_ready(proc, url, stop)
                if not ok:
                    self._terminate(proc)
                    if self._halt(stop):
                        self.state = "stopped"
                        raise RuntimeError("stopped")
                    self.state = "failed"
                    why = "" if (self.placed or {}).get("fits", True) else (self.placed["text"] + " ")
                    self.error = "The model did not start. " + why + (self._log_tail() or "See llama-server.log.")
                    raise RuntimeError(self.error)
                mtp_on = False
            else:
                mtp_on = True
            if try_mtp and known is not mtp_on:
                mk = dict(self.settings.get().get("mtp_known") or {})
                mk[key] = mtp_on
                self.settings.update({"mtp_known": mk})
            self.proc, self.url, self.model, self.mmproj, self.mtp = proc, url, model, mmproj or "", mtp_on
            self.pending = None
            self.state = "running"
            log.info("llama-server ready at %s (MTP drafts %s)", url, "on" if mtp_on else "off")
            return url

    def forget_mtp(self):
        """Drafts turned out not to work for this model in use (not only at startup): remember that."""
        if True:
            if self.model:
                mk = dict(self.settings.get().get("mtp_known") or {})
                mk[os.path.realpath(self.model)] = False
                self.settings.update({"mtp_known": mk})

    def _stop_now(self):
        mine = {p.pid for p in (self.pending, self.proc) if p is not None}
        self._terminate(self.pending)
        self._terminate(self.proc)
        self.proc, self.pending, self.url, self.state, self.mtp = None, None, None, "stopped", False
        # Delete the record only when it names a server this run started and has just stopped. A record left by
        # an earlier run that crashed names a server that may still be running: _kill_stale needs it to stop
        # that one. (Until 0.34.2 it was deleted here first, so the leftover server was never stopped.)
        try:
            with open(self.pidfile) as f:
                recorded = int(f.read().strip())
        except (OSError, ValueError):
            return
        if recorded in mine:
            try:
                os.remove(self.pidfile)
            except OSError:
                pass

    def stop(self, final=False):
        """Stop the server, also one that is still starting. final=True (the app is quitting) also refuses
        any further start."""
        if final:
            self.closing.set()
        self._stop_now()

    def status(self):
        proc = self.proc
        if self.state == "running" and not (proc is not None and proc.poll() is None):
            self.state, self.error = "failed", "The model stopped unexpectedly. " + self._log_tail()
        return {"state": self.state, "error": self.error, "mtp": self.mtp, "model": self.model,
                "placed": self.placed if self.state in ("running", "starting") else None}
