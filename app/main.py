"""Entry point. Starts the local server and the page pipeline, then opens the window. Closing the window quits:
the pipeline stops, the model server the app started is shut down, and unfinished pages wait for the next launch.

    python -m app.main            the app in its own window
    python -m app.main --browser  no window: serve on a local port and print the address (for development)
"""
import argparse
import atexit
import logging
import logging.handlers
import os
import signal
import sys

from . import APP_NAME, __version__
from .paths import data_dir, log_dir


def setup_logging(verbose=False):
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(log_dir() / "traslado.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)
    if verbose:
        root.addHandler(logging.StreamHandler(sys.stderr))
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def selfcheck():
    """Used by the build script on the finished app: every module loads, the pages are inside the bundle, an
    export can be written, the Squeezer round-trips, and llama.cpp is where the app looks for it."""
    import json
    import tempfile
    os.environ.setdefault("TRASLADO_HOME", tempfile.mkdtemp(prefix="traslado-selfcheck-"))
    os.chdir(data_dir())
    from . import export, ingest, schemas
    from .llama_runtime import find_llama_server
    from .server import create_app
    from .vendor import squeezer
    app = create_app()
    page = app.test_client().get("/").get_data(as_text=True)
    assert "app.js" in page, "the interface files are missing"
    assert app.test_client().get("/static/app.js").status_code == 200, "the interface files are missing"
    sq = squeezer.Squeezer(schemas.READ_SCHEMA)
    sample = {"lines": [{"top": 1, "bottom": 2, "role": "para", "text": "ok"}]}
    assert sq.parse(sq.encode(sample)) == sample
    doc = {"id": "x", "name": "Check", "pages": [{"n": 1, "w": 10, "h": 10, "lines": [dict(sample["lines"][0], status="ok")]}]}
    assert export.export(doc, app.store, "docx")[0][:2] == b"PK" and export.export(doc, app.store, "pdf")[0][:4] == b"%PDF"
    assert ingest.sample_image()[:2] == b"\xff\xd8"
    from PIL import Image, ImageDraw
    from . import detect
    probe = Image.new("RGB", (640, 320), "white")
    ImageDraw.Draw(probe).text((60, 130), "traslado de la carta", fill="black", font_size=40)
    found = detect.lines(probe)
    detector = "ok" if found else ("MISSING" if found is None else "found nothing")
    try:
        import webview                                 # noqa: F401
        window = "ok"
    except Exception as e:
        window = f"MISSING ({type(e).__name__})"
    exe, where = find_llama_server()
    from . import repo
    print(json.dumps({"traslado": __version__, "updates_from": repo.REPO or "nowhere (no address in this copy)",
                      "interface": "ok", "exports": "ok", "squeezer": squeezer.__version__,
                      "window": window, "line_detector": detector, "llama_server": exe or "MISSING", "llama_from": where}))
    return 0 if exe and window == "ok" else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog=APP_NAME.lower())
    ap.add_argument("--browser", action="store_true", help="no window: serve locally and print the address")
    ap.add_argument("--port", type=int, default=0, help="port for --browser (default: any free port)")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--selfcheck", action="store_true", help="check that this copy of the app is complete, then exit")
    args = ap.parse_args(argv)
    if args.selfcheck:
        try:
            return selfcheck()
        except BaseException as e:                 # a windowed program on Windows has nowhere to print: leave a note
            if isinstance(e, SystemExit) and not e.code:
                return 0
            import traceback
            note = os.environ.get("TRASLADO_SELFCHECK_LOG")
            if note:
                with open(note, "w", encoding="utf-8") as f:
                    f.write(traceback.format_exc())
            if sys.stderr:
                traceback.print_exc()
            return 1

    os.chdir(data_dir())            # a small, known working folder (model search also looks in the current one)
    setup_logging(args.browser)
    log = logging.getLogger("traslado")
    log.info("%s %s starting", APP_NAME, __version__)

    from .server import ServerThread, create_app
    app = create_app()
    engine = app.engine
    http = ServerThread(app, args.port)
    http.start()
    engine.start()
    app.updates.check_soon()        # one request to GitHub, if a repository is set and the switch is on

    closed = {"done": False}

    def shutdown(*_a):
        if closed["done"]:
            return
        closed["done"] = True
        log.info("shutting down")
        try:
            engine.shutdown()
            try:
                app.embedder.close()
            except Exception:
                pass
        finally:
            try:
                http.stop()
            except Exception:
                pass
    atexit.register(shutdown)
    asked = {"n": 0}

    def on_signal(*_a):
        """Ctrl-C or a request to quit. The first one only raises a flag: the tidy shutdown happens on the main
        thread. A second one, if that shutdown hangs, ends the process at once."""
        asked["n"] += 1
        if asked["n"] > 1:
            os._exit(1)
        if not args.browser:
            shutdown()
            sys.exit(0)
    for sig in (signal.SIGTERM, signal.SIGINT, getattr(signal, "SIGBREAK", None)):
        if sig is None:
            continue
        try:
            signal.signal(sig, on_signal)
        except (ValueError, OSError):
            pass
    # With a window open the main thread sits inside the window system, not in Python, so the handler above
    # would only run when the window closes: Ctrl-C did nothing. The interpreter can also write a byte to a
    # socket the moment a signal arrives, whatever the main thread is doing; a helper thread waits for that
    # byte and shuts the app down.
    try:
        import socket
        import threading
        r_end, w_end = socket.socketpair()
        w_end.setblocking(False)
        signal.set_wakeup_fd(w_end.fileno(), warn_on_full_buffer=False)

        def on_wake():
            r_end.recv(1)
            print("Stopping…", flush=True)
            try:
                shutdown()
            finally:
                logging.shutdown()
                os._exit(0)
        threading.Thread(target=on_wake, name="traslado-signals", daemon=True).start()
    except (ValueError, OSError, AttributeError):
        pass

    if args.browser:
        print(f"{APP_NAME} is running at {http.url}  (Ctrl-C to stop)", flush=True)
        # Wait in short steps. On Windows a plain join() cannot be interrupted, so Ctrl-C was never seen here
        # while the model (in the same console) did receive it and stopped: "model not reachable", and no exit.
        try:
            while http.is_alive() and not asked["n"]:
                http.join(0.3)
        except KeyboardInterrupt:
            pass
        print("Stopping…", flush=True)
        shutdown()
        logging.shutdown()
        os._exit(0)                 # worker threads may still be inside a network call: do not wait for them

    import webview
    http.wait_ready()
    window = webview.create_window(APP_NAME, http.url, width=1280, height=860, min_size=(900, 600),
                                   text_select=True, background_color="#F5F5F7")
    app.native["window"] = window
    window.events.closed += shutdown
    webview.start()
    shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
