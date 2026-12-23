"""The local web server behind the window. It listens on 127.0.0.1 only, on a port chosen at start, and every
request must carry the session token the window was given, so other programs and web pages on the machine
cannot use it."""
import io
import logging
import os
import secrets
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file, g

from . import APP_NAME, __version__, detect, tags, export as exporter, ingest, keychain, models, outline, package, thermal
from . import download
from . import schemas
from . import embed
from . import hardware
from . import layout
from . import pipeline
from . import figures as figures_mod
from . import figexport
from .llama_runtime import find_llama_server
from . import update
import webbrowser
from .llm import Client, LLMError, normalize_url
from .paths import IS_MAC, machine_arch, web_dir
from .pipeline import Engine, NoModel, engine_info, replace_region
from .schemas import DOC_KINDS, FIX_REASONS, ROLES
from .settings import Settings
from . import settings as settings_mod
from .store import DEFAULT_OPTIONS, Store, new_event

log = logging.getLogger("traslado.server")
LOCAL_SERVERS = [("Ollama", "http://127.0.0.1:11434"), ("LM Studio", "http://127.0.0.1:1234")]


def create_app(settings=None, store=None, engine=None):
    settings = settings or Settings()
    store = store or Store()
    engine = engine or Engine(settings, store)
    app = Flask(APP_NAME, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 4 * 2 ** 30
    app.token = secrets.token_urlsafe(24)
    app.native = {"window": None}                      # set by main.py when there is a real window
    app.engine, app.store, app.settings = engine, store, settings
    saved_paths = set()
    HISTORY_SENT = 300                                 # the newest changes sent with a document; the rest on request
    web = web_dir()

    # -- access
    @app.before_request
    def guard():
        host = (request.host or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            abort(403)
        if request.path.startswith("/api/"):
            given = request.headers.get("X-Traslado-Token") or request.args.get("t")
            if not given or not secrets.compare_digest(given, app.token):
                abort(403)

    @app.after_request
    def headers(resp):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.errorhandler(KeyError)
    def missing(e):
        # A document that is not there is asked for by its id. Any other KeyError is a fault in the program: it used
        # to be reported as a missing document too, which hid what had gone wrong (and where).
        doc_id = (request.view_args or {}).get("doc_id")
        if doc_id is None or store.get(doc_id) is None:
            return jsonify(error="That document no longer exists."), 404
        log.error("a fault while answering %s %s", request.method, request.path, exc_info=e)
        return jsonify(error=f"Something went wrong inside Traslado here (a missing {e.args[0] if e.args else 'value'!r} while answering "
                             f"{request.path.split('/')[-1]}). The details are in the log: please report them."), 500

    # -- the page itself
    @app.get("/")
    def index():
        html = (web / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", app.token)
        return Response(html, mimetype="text/html")

    @app.get("/static/<path:name>")
    def static_file(name):
        p = (web / name).resolve()
        if web.resolve() not in p.parents or not p.is_file():
            abort(404)
        return send_file(p)

    # -- state and settings
    def model_ready(paths, label, use=False):
        """A model has arrived. One the person picked from the list is used from now on; the one offered because
        there was none is used unless a model was chosen meanwhile."""
        b = settings.get()["backend"]
        if use or (b.get("mode") == "managed" and not b.get("model_path")):
            settings.update({"backend": dict(b, mode="managed", model_path=paths["model"], mmproj_path=paths.get("mmproj", ""), model_label=label)})
            if use:
                engine.client = None
                engine.managed.stop()                  # the model in use is let go: the new one starts at the next page
        engine.poke()
    downloader = download.Downloader(on_done=model_ready)
    app.downloader = downloader
    seen_models = {"t": 0.0, "any": False}
    embedder = embed.Embedder(settings, key=lambda: keychain.get_key() if settings.get()["backend"].get("mode") == "remote" else None)
    index = embed.Index(store, embedder)
    app.embedder = embedder
    updates = update.Updates(settings)
    app.updates = updates
    app.settings, app.store = settings, store

    @app.post("/api/docs/<doc_id>/find")
    def find(doc_id):
        """Search by meaning. The first search of a document prepares it (and so does one after its text changed):
        the answer then says "indexing" with how far it is, and the interface asks again."""
        q = " ".join(str((request.get_json(force=True) or {}).get("q") or "").split())
        if not q:
            return jsonify(error="Type what to look for."), 400
        try:
            k = max(1, min(50, int((request.get_json(force=True) or {}).get("k") or 10)))
        except (TypeError, ValueError):
            k = 10
        out = index.find(doc_id, q, k)
        if out.get("state") == "unavailable" and out.get("error") == "download":
            out["download"] = embedder.downloader.state()
        return jsonify(out)

    @app.patch("/api/docs/<doc_id>/searches/<sid>")
    def name_search(doc_id, sid):
        """A conversation's name (kept on its first question). An empty one puts the question back as the name."""
        title = " ".join(str((request.get_json(force=True) or {}).get("title") or "").split())[:80]

        def change(d):
            for x in d.get("searches") or []:
                if x.get("id") == sid:
                    x["title"] = title
                    return None
            return "That conversation is no longer there."
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 404
        return send_doc(doc_id)

    @app.delete("/api/docs/<doc_id>/searches/<sid>")
    def forget_search(doc_id, sid):
        # (a conversation goes whole: every turn that belongs to the one named)
        store.mutate(doc_id, lambda d: d.update(searches=[x for x in d.get("searches") or [] if x.get("id") != sid and x.get("chat") != sid]))
        return send_doc(doc_id)

    @app.post("/api/embed/download")
    def embed_download():
        problem = embedder.downloader.start()
        if problem:
            return jsonify(error=problem), 400
        return jsonify(download=embedder.downloader.state())

    @app.get("/api/embed/download")
    def embed_download_state():
        return jsonify(download=embedder.downloader.state())

    @app.post("/api/update/check")
    def update_check():
        updates.check()
        return jsonify(update=updates.state())

    @app.post("/api/update/open")
    def update_open():
        """Open the new version's installer (or its page) in the browser. Only the address GitHub gave."""
        url = updates.link((request.get_json(silent=True) or {}).get("what") or "asset")
        if not url:
            return jsonify(error="There is no newer version to open."), 400
        webbrowser.open(url)
        return jsonify(ok=True)

    @app.post("/api/update/skip")
    def update_skip():
        f = updates.state()["found"]
        settings.update({"update_skip": f["version"] if f else ""})
        return jsonify(update=updates.state())

    def this_machine(fresh=False):
        return hardware.machine(find_llama_server()[0], fresh)

    def dl_state():
        """The download's state, and whether a model is wanted: the app runs the model itself, none is chosen, and no
        vision model is found on this computer (looked for at most every 20 seconds). The model offered then is the
        one that suits this computer's memory."""
        b = settings.get()["backend"]
        wanted = b.get("mode") == "managed" and not b.get("model_path")
        if wanted and not downloader.busy():
            if time.time() - seen_models["t"] > 20:
                try:
                    seen_models["any"] = any(m.get("mmproj") for m in models.list_models(settings.get().get("model_dirs")))
                    seen_models["pick"] = download.recommend(this_machine())[0]
                except Exception:
                    seen_models["any"] = False
                seen_models["t"] = time.time()
            wanted = not seen_models["any"]
            if wanted and seen_models.get("pick"):
                downloader.offer(download.by_id(seen_models["pick"]))
        st = downloader.state()
        return dict(st, wanted=bool(wanted and not st["present"]))

    def local_models():
        """Every model file on this computer that Traslado can run: the usual folders, Ollama, and its own downloads.
        -> [{name, path, mmproj, size_gb, source, own (downloaded by Traslado, so it can delete it), catalog, kind}]."""
        own_dir = os.path.realpath(str(download.models_dir()))
        dirs = list(settings.get().get("model_dirs") or []) + [own_dir]
        seen, out = set(), []
        embed_names = {f["name"] for f in embed.EMBED_MODEL["files"]}
        for m in models.list_models(dirs):
            real = os.path.realpath(m["path"])
            if real in seen or "mmproj" in os.path.basename(real).lower():
                continue
            seen.add(real)
            own = os.path.dirname(real) == own_dir
            cat = next((c for c in download.CATALOG if any(f["role"] == "model" and f["name"] == os.path.basename(real) for f in c["files"])), None)
            kind = "search" if os.path.basename(real) in embed_names else ("vision" if m.get("mmproj") else "text")
            out.append(dict(m, path=m["path"], own=own, catalog=cat["id"] if cat else "", kind=kind,
                            label=cat["label"] if cat else (embed.EMBED_MODEL["label"] if kind == "search" else m["name"]),
                            where="Downloaded by Traslado" if own else ("Ollama" if m["source"] == "Ollama" else
                                  "LM Studio" if ".lmstudio" in real else m["source"])))
        return out

    def catalog_state():
        """Settings > the models on offer: how each would run on this computer, which suits it, and the model in use."""
        mach = this_machine()
        adv, b = settings.get()["advanced"], settings.get()["backend"]
        pick, plans = download.recommend(mach, None, adv.get("gpu") or "auto")
        ctx = max(hardware.MIN_CTX, int(adv.get("ctx") or hardware.GOOD_CTX))
        d = download.models_dir()
        items = []
        for m in download.CATALOG:
            files = {f["role"]: str(d / f["name"]) for f in m["files"]}
            items.append({"id": m["id"], "label": m["label"], "gb": round(sum(f["gb"] for f in m["files"]), 1), "about": m["about"],
                          "needs": m["needs"], "repo": m["repo"], "present": downloader.present(m), "recommended": m["id"] == pick,
                          "in_use": b.get("mode") == "managed" and os.path.normcase(b.get("model_path") or "") == os.path.normcase(files["model"]),
                          "plan": {k: plans[m["id"]][k] for k in ("mode", "fits", "on_gpu", "text")}})
        now = None
        if b.get("mode") == "managed" and b.get("model_path") and os.path.isfile(b["model_path"]):
            pl = hardware.plan(hardware.model_needs(b["model_path"], b.get("mmproj_path") or "", ctx), mach, adv.get("gpu") or "auto")
            now = {"label": b.get("model_label") or os.path.basename(b["model_path"]),
                   **{k: pl[k] for k in ("mode", "fits", "hard", "on_gpu", "text", "max_ctx", "good_ctx")}}
        gb = lambda v: round(v / 2 ** 30, 1)            # as the system itself shows memory: an 8 GB card is 8, not 8.6
        disk = []
        in_use = os.path.normcase(os.path.realpath(b.get("model_path") or "")) if b.get("mode") == "managed" else ""
        for m in local_models():
            row = dict(m, in_use=bool(in_use) and os.path.normcase(os.path.realpath(m["path"])) == in_use)
            if m["kind"] == "vision":
                pl = hardware.plan(hardware.model_needs(m["path"], m.get("mmproj") or "", ctx), mach, adv.get("gpu") or "auto")
                row["plan"] = {k: pl[k] for k in ("mode", "fits", "on_gpu", "text")}
            row["gb"] = round((os.path.getsize(m["path"]) + (os.path.getsize(m["mmproj"]) if m.get("mmproj") and os.path.isfile(m["mmproj"]) else 0)) / 1e9, 1)
            disk.append(row)
        return {"items": items, "disk": disk, "pick": pick, "now": now, "ctx": ctx, "min_ctx": hardware.MIN_CTX, "steps": list(hardware.CTX_STEPS),
                "gpu": adv.get("gpu") or "auto", "placed": engine.managed.status().get("placed"),
                "machine": {"kind": mach["kind"], "ram": gb(mach["ram"]), "gpu": gb(mach["gpu"]), "gpu_free": gb(mach["gpu_free"]),
                            "gpu_name": mach.get("gpu_name") or "", "unified": mach["unified"],
                            "others": [g["name"] for g in mach["gpus"] if g["name"] != mach.get("gpu_name")]},
                "download": dl_state()}

    fit_seen = {"t": 0.0, "key": None, "note": None}

    def model_fit():
        """For the library: the model in use, when it probably does not fit this computer (the one found on the disk
        and taken because it was the largest, say), and which of the models on offer would. None when all is well."""
        b, adv = settings.get()["backend"], settings.get()["advanced"]
        if b.get("mode") != "managed" or not b.get("model_path"):
            return None
        key = (b.get("model_path"), b.get("mmproj_path"), adv.get("ctx"), adv.get("gpu"))
        # Working this out asks llama.cpp for the graphics cards and looks through the model folders: seconds, at times.
        # The library must not wait for it (it did, whenever the answer was a minute old: the library then took three
        # or four seconds to open). It is worked out in the background and the library is given the last answer.
        if (fit_seen["key"] != key or time.time() - fit_seen["t"] > 600) and not fit_seen.get("busy"):
            fit_seen["busy"] = True

            def work(key=key):
                note = None
                try:
                    now = catalog_state()
                    if now["now"] and not now["now"]["fits"]:
                        pick = download.by_id(now["pick"])
                        note = {"label": now["now"]["label"], "text": now["now"]["text"], "pick": pick["label"] if pick else ""}
                except Exception:
                    note = None
                fit_seen.update(t=time.time(), key=key, note=note, busy=False)
            threading.Thread(target=work, name="traslado-model-fit", daemon=True).start()
            if fit_seen["key"] != key:
                fit_seen["note"] = None                # another model was chosen: what was said of the last one does not hold
        return fit_seen["note"]

    @app.get("/api/models/catalog")
    def models_catalog():
        return jsonify(catalog_state())

    @app.post("/api/model/download")
    def model_download():
        body = request.get_json(silent=True) or {}
        want = download.by_id(body.get("id")) if body.get("id") else None
        if body.get("id") and want is None:
            return jsonify(error="That model is not in the list."), 400
        if want is not None and downloader.present(want):          # already here: just use it
            d = download.models_dir()
            model_ready({f["role"]: str(d / f["name"]) for f in want["files"]}, want["label"], True)
            return jsonify(download=dl_state(), catalog=catalog_state(), state=public_state())
        problem = downloader.start(want, use=want is not None)
        if problem:
            return jsonify(error=problem), 400
        return jsonify(download=dl_state())

    @app.get("/api/uninstall")
    def uninstall_info():
        from . import uninstall
        return jsonify(uninstall.inventory())

    @app.post("/api/uninstall")
    def uninstall_now():
        """Remove Traslado: what the person chose of its data, then the program itself once it has quit."""
        from . import uninstall
        body = request.get_json(silent=True) or {}
        if body.get("confirm") != "uninstall":
            return jsonify(error="Not confirmed."), 400
        log.info("uninstalling: models=%s other=%s documents=%s", bool(body.get("models")), bool(body.get("other")), bool(body.get("documents")))
        try:
            engine.shutdown()                            # the engine's files are in use while it runs
        except Exception:
            pass
        try:
            app.embedder.close()
        except Exception:
            pass
        left = uninstall.remove(models=bool(body.get("models")), other=bool(body.get("other")), documents=bool(body.get("documents")))
        how = uninstall.remove_program_after_exit()

        def leave():
            time.sleep(1.5)                              # let this answer reach the window first
            logging.shutdown()
            os._exit(0)
        if not app.config.get("TESTING"):
            threading.Thread(target=leave, daemon=True).start()
        return jsonify(ok=True, left=left, how=how)

    @app.post("/api/models/delete")
    def model_delete():
        """Delete a model Traslado downloaded (with its image projector). Models from elsewhere (LM Studio, Ollama,
        a file you chose) are never deleted from here: they belong to those programs."""
        path = (request.get_json(silent=True) or {}).get("path") or ""
        own_dir = os.path.realpath(str(download.models_dir()))
        real = os.path.realpath(path)
        if not path or os.path.dirname(real) != own_dir or not os.path.isfile(real):
            return jsonify(error="Only models Traslado downloaded itself can be deleted here."), 400
        b = settings.get()["backend"]
        if b.get("mode") == "managed" and os.path.realpath(b.get("model_path") or "") == real:
            return jsonify(error="This model is in use. Choose another model first, then delete this one."), 400
        if downloader.busy():
            return jsonify(error="Wait for the download to finish, or stop it, first."), 400
        gone, freed = [], 0
        proj = models.projector_for(real)
        others = [m for m in local_models() if os.path.realpath(m["path"]) != real]
        victims = [real] + ([proj] if proj and os.path.dirname(os.path.realpath(proj)) == own_dir
                            and not any(os.path.realpath(m.get("mmproj") or "") == os.path.realpath(proj) for m in others) else [])
        for v in victims:
            for f in (v, v + ".part"):
                if os.path.isfile(f):
                    freed += os.path.getsize(f)
                    os.remove(f)
                    gone.append(os.path.basename(f))
        log.info("deleted downloaded model files: %s", ", ".join(gone))
        seen_models["t"] = 0.0
        return jsonify(deleted=gone, freed_gb=round(freed / 1e9, 1), catalog=catalog_state())

    @app.delete("/api/model/download")
    def model_download_stop():
        downloader.cancel()
        return jsonify(download=dl_state())

    def public_state():
        s = settings.get()
        return {"version": __version__, "backend": s["backend"], "caps": s["caps"], "advanced": s["advanced"], "tasks": engine.tasks(),
                "has_key": bool(keychain.get_key()) if s["backend"].get("mode") == "remote" else False,
                "engine": engine.snapshot(), "bundled": engine_info(), "arch": machine_arch(),
                "native": app.native["window"] is not None, "kinds": list(DOC_KINDS), "reasons": FIX_REASONS,
                "formats": exporter.NAMES, "user_name": settings.who, "user_name_set": bool(s.get("user_name")),
                "posix": os.name == "posix", "saved_notes": [x if isinstance(x, dict) else {"name": "".join(w[0] for w in str(x).split()[:4]).upper(), "text": str(x)} for x in s.get("saved_notes") or []],
                "anim": settings_mod.clean_anim(s.get("anim")), "anim_styles": list(settings_mod.ANIM_STYLES), "presets": schemas.preset_texts(), "leads": {"doc": schemas.DOC_LEAD, "page": schemas.PAGE_LEAD}, "detector": detect.available(), "download": dl_state(), "update": updates.state(), "windows": os.name == "nt", "mac": IS_MAC}

    def spp():
        sp = engine.speed()
        return sp["sec_per_page"] if sp else None

    @app.get("/api/state")
    def state():
        return jsonify(public_state())

    @app.get("/api/thermal")
    def thermal_now():
        return jsonify(thermal.read(0))

    @app.post("/api/settings")
    def save_settings():
        body = request.get_json(force=True) or {}
        adv = {k: v for k, v in (body.get("advanced") or {}).items() if k in settings.get()["advanced"]}
        try:
            if "image_side" in adv:
                adv["image_side"] = max(768, min(3000, int(adv["image_side"])))
            if "ctx" in adv:
                adv["ctx"] = max(hardware.MIN_CTX, min(131072, int(adv["ctx"])))      # below the minimum a full page may not fit
            for k in ("temp_limit_gpu", "temp_limit_cpu"):
                if k in adv:
                    v = float(adv[k] or 0)
                    adv[k] = 0 if v <= 0 else max(40.0, min(110.0, v))
            if "rest_seconds" in adv:
                adv["rest_seconds"] = max(0.0, min(600.0, float(adv["rest_seconds"] or 0)))
        except (TypeError, ValueError):
            return jsonify(error="That value is not a number."), 400
        if "mtp" in adv and adv["mtp"] not in ("auto", "off"):
            adv.pop("mtp")
        if "gpu" in adv and adv["gpu"] not in ("auto", "cpu"):
            adv.pop("gpu")
        for k in ("short_keys", "auto_outline", "confirm_boxes", "auto_transcribe"):
            if k in adv:
                adv[k] = bool(adv[k])
        before = settings.get()["advanced"]
        patch = {"advanced": adv}
        if isinstance(body.get("user_name"), str):
            patch["user_name"] = " ".join(body["user_name"].split())[:60]
        if isinstance(body.get("saved_notes"), list):
            notes = []                                 # the library of prompts: [{name, text}] (a bare text from before 0.48 gets a name from its first letters)
            for x in body["saved_notes"][:60]:
                text = schemas.note_text((x.get("text") if isinstance(x, dict) else x), 1200)
                name = " ".join(str((x.get("name") if isinstance(x, dict) else "") or "").split())[:24] or "".join(w[0] for w in text.split()[:4]).upper()
                title = " ".join(str((x.get("title") if isinstance(x, dict) else "") or "").split())[:60]
                if text and not any(y["name"].lower() == name.lower() for y in notes):
                    notes.append(dict({"name": name, "text": text}, **({"title": title} if title else {})))
            patch["saved_notes"] = notes
        if isinstance(body.get("anim"), dict):
            patch["anim"] = settings_mod.clean_anim(body["anim"], settings.get().get("anim"))
        if "check_updates" in body:
            patch["check_updates"] = bool(body["check_updates"])
            embedder.works.clear()
        settings.update(patch)
        after = settings.get()["advanced"]
        if before["short_keys"] != after["short_keys"]:
            engine.client = None                       # short keys change the grammar: build it again
        if (before["ctx"], before["mtp"], before.get("gpu")) != (after["ctx"], after["mtp"], after.get("gpu")):
            engine.client = None
            engine.managed.stop()                      # takes effect at the next start
        engine.poke()
        return jsonify(public_state())

    @app.get("/api/backend/discover")
    def discover():
        # all the usual addresses at once: on Windows an address nobody listens on takes about two seconds to
        # say so, and one after another that made this screen wait ten seconds or more
        results = [None] * len(LOCAL_SERVERS)

        def probe(k, name, url):
            try:
                ids = Client(url, timeout=2)._json("/v1/models", timeout=1.5)
                results[k] = {"name": name, "url": url,
                              "models": [x.get("id") for x in (ids or {}).get("data") or [] if x.get("id")][:60]}
            except Exception:
                pass
        workers = [threading.Thread(target=probe, args=(k, name, url), daemon=True) for k, (name, url) in enumerate(LOCAL_SERVERS)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(3)
        found = [r for r in results if r]
        info = engine_info()
        disk = models.list_models(settings.get().get("model_dirs")) if info["available"] else []
        return jsonify(local=found, disk=disk, bundled=info)

    @app.post("/api/backend/models")
    def backend_models():
        body = request.get_json(force=True) or {}
        key = body.get("key") or (keychain.get_key() if body.get("mode") == "remote" else None)
        try:
            return jsonify(models=Client(body.get("url") or "", key, timeout=20).list_models())
        except LLMError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/model/tasks")
    def model_tasks():
        body = request.get_json(force=True) or {}
        if body.get("task") not in engine.tasks():
            return jsonify(error="Unknown task."), 400
        engine.set_task(body["task"], bool(body.get("on")))
        return jsonify(state=public_state())

    @app.post("/api/backend/test")
    def backend_test():
        body = request.get_json(force=True) or {}
        be = {"mode": body.get("mode") or "", "url": normalize_url(body.get("url") or ""), "model": body.get("model") or "",
              "model_path": body.get("model_path") or "", "mmproj_path": body.get("mmproj_path") or "",
              "model_label": body.get("model_label") or ""}
        if be["mode"] not in ("managed", "local", "remote"):
            return jsonify(ok=False, message="Choose where the model runs.")
        if be["mode"] == "managed":
            if not be["model_path"]:
                return jsonify(ok=False, message="Choose a model file.")
            if not be["mmproj_path"]:
                be["mmproj_path"] = models.projector_for(be["model_path"])
            be["url"], be["model"] = "", ""
            be["model_label"] = be["model_label"] or os.path.basename(be["model_path"])
        elif not be["url"]:
            return jsonify(ok=False, message="Enter the server address.")
        out = engine.test(be, body.get("key"), more=bool(body.get("more")))
        out["state"] = public_state()
        return jsonify(out)

    @app.delete("/api/backend/key")
    def forget_key():
        keychain.delete_key()
        engine.client = None
        return jsonify(ok=True)

    @app.post("/api/pick-model")
    def pick_model():
        win = app.native["window"]
        if win is None:
            return jsonify(error="No file dialog here: type the path of the .gguf file."), 400
        import webview
        got = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                     file_types=("GGUF models (*.gguf)", "All files (*.*)"))
        path = got[0] if isinstance(got, (list, tuple)) and got else (got if isinstance(got, str) else "")
        if not path:
            return jsonify(path="")
        return jsonify(path=path, name=os.path.basename(path), mmproj=models.projector_for(path))

    # -- documents
    def send_doc(doc_id, **extra):
        doc = store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        total = len(doc["history"])
        doc["history"] = doc["history"][-HISTORY_SENT:]
        summary = store.summary(doc, spp(), store.queue_ahead(doc_id))
        summary["queue"] = len(store.queue())
        ctx = engine.n_ctx()
        pl = tags.plan(doc, doc["vocab"]["items"], ctx, True)
        summary["tagging"] = {"per_call": pl["per_call"], "calls": len(pl["groups"]), "pages": sum(len(g) for g in pl["groups"]),
                              "fits": pl["fits"], "ctx": ctx}
        # asking the model to search: how much text it would read, in how many calls, and how long that took before
        text = tags.read_pages(doc)
        chars = sum(len(t) for _n, t in text)
        rate = engine.text_speed()
        summary["ask"] = {"chars": chars, "calls": len(tags.parts(text, ctx, len(tags.SEARCH_INSTRUCTION) + 500, 900)) if ctx and text else None,
                          "seconds": round(rate * chars / 1000.0, 1) if rate and chars else None}
        for kind, j in doc["jobs"].items():            # the working lists stay on the server
            todo = j.pop("todo", None)
            # (but for the pages the step in hand reads, which the page list marks)
            if kind in ("vocab", "types", "tag", "search") and j.get("state") == "working" and todo and isinstance(todo[0], list) and all(isinstance(n, int) for n in todo[0]):
                j["reading"] = todo[0]
            # (while an answer is written, every page it is written from, not the pages of the step last read)
            src = j.pop("src", None)
            if kind == "search" and j.get("state") == "working" and j.get("writing") and src:
                j["reading"] = src
            acc = j.pop("acc", None)
            stream = j.pop("stream", None) or []
            if kind == "search" and j.get("state") == "working" and isinstance(acc, list):
                # a question being answered: the pages found so far, with their notes and quotes, as each step ends
                j["live"] = [{"page": x.get("page"), "why": x.get("why") or "", "quotes": x.get("quotes") or []}
                             for x in acc + [y for y in stream if y not in acc] if isinstance(x, dict) and x.get("page")]
            if kind in ("vocab", "types") and j.get("state") in ("queued", "working"):
                # ... but what has been found so far is shown as it grows, with what the call in hand has written
                j["live"] = (acc or []) + [x for x in stream if x not in (acc or [])]
        if isinstance(doc.get("outline"), dict):
            doc["outline"].pop("resume", None)
            if doc["outline"].get("state") != "working":
                doc["outline"].pop("reading", None)
        return jsonify(doc=doc, history_total=total, summary=summary, engine=engine.snapshot(), **extra)

    @app.get("/api/docs")
    def docs():
        return jsonify(docs=store.list(spp()), engine=engine.snapshot(), download=dl_state(), update=updates.state(), model_fit=model_fit(),
                       queue=len(store.queue()))

    def open_package(name, data):
        """A .traslado file -> a message for the user and the local document it ended up in."""
        manifest, incoming, images, thumbs = package.unpack(data)
        sender = manifest.get("exported_by") or "someone"
        local_id = store.by_uid(incoming["uid"])
        if local_id is None:
            incoming["history"].append(new_event(settings.who, "opened", data={"from": sender}))
            doc_id = store.adopt(incoming, images, thumbs)
            return doc_id, f"{incoming['name']}: opened, shared by {sender}."
        if len(store.get(local_id)["pages"]) != len(incoming["pages"]):
            raise package.PackageError(f"{name}: this is another version of a document you have, with a different number of pages. It was not merged.")
        got = store.mutate(local_id, lambda d: package.merge(d, incoming, settings.who))
        if not got["events"] and not got["pages"]:
            return local_id, f"{incoming['name']}: nothing new in this file. Your copy already has everything in it."
        bits = []
        if got["events"]:
            bits.append(f"{got['events']} change{'s' if got['events'] != 1 else ''}" + (f" by {', '.join(got['people'])}" if got["people"] else ""))
        if got["pages"]:
            bits.append(f"{got['pages']} page{'s' if got['pages'] != 1 else ''} transcribed on the other side")
        return local_id, f"{incoming['name']}: merged {' and '.join(bits)} into your copy."

    @app.post("/api/docs")
    def new_doc():
        files = request.files.getlist("files")
        if not files:
            return jsonify(error="No files were sent."), 400
        packs = [f for f in files if (f.filename or "").lower().endswith(package.EXT)]
        scans = [f for f in files if f not in packs]
        problems, messages, last_id = [], [], None
        for f in packs:
            try:
                last_id, msg = open_package(f.filename or "", f.read())
                messages.append(msg)
            except package.PackageError as e:
                problems.append(str(e))
            except Exception:
                log.exception("opening a shared file failed")
                problems.append(f"{f.filename}: could not be opened.")
        if scans:
            first = os.path.splitext(os.path.basename(scans[0].filename or "Untitled"))[0]
            doc = store.create(request.form.get("name") or first, settings.get().get("doc_defaults") or {}, settings.who)
            added = 0
            for f in scans:
                try:
                    for img in ingest.pages_from_file(f.filename or "", f.read()):
                        # left alone until someone asks for it, unless the settings say to start at once
                        if settings.get()["advanced"].get("auto_transcribe"):
                            store.add_page(doc["id"], img, ingest.thumbnail(img), "waiting", **{k: v for k, v in asking().items() if k != "qk"})
                        else:
                            store.add_page(doc["id"], img, ingest.thumbnail(img), "new")
                        added += 1
                        engine.poke()
                except ValueError as e:
                    problems.append(str(e))
                except Exception:
                    log.exception("import failed")
                    problems.append(f"{f.filename}: could not be imported.")
            if added:
                last_id = doc["id"]
            else:
                store.delete(doc["id"])
        if last_id is None:
            return jsonify(error=" ".join(problems) or "Nothing could be imported."), 400
        engine.poke()
        got = store.get(last_id)
        return jsonify(doc=store.summary(got, spp(), store.queue_ahead(last_id)), problems=problems, messages=messages,
                       shared=bool(packs) and not scans)

    @app.get("/api/docs/<doc_id>")
    def one_doc(doc_id):
        return send_doc(doc_id)

    @app.get("/api/docs/<doc_id>/history")
    def history(doc_id):
        doc = store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        page, line = request.args.get("page", type=int), request.args.get("line", type=int)
        ev = [e for e in doc["history"] if (page is None or e.get("page") == page) and (line is None or e.get("line") == line)]
        return jsonify(history=ev[-2000:], total=len(ev))

    @app.patch("/api/docs/<doc_id>")
    def patch_doc(doc_id):
        body = request.get_json(force=True) or {}
        who = settings.who
        redo, unchecked = [], []

        def change(d):
            remember = None
            if isinstance(body.get("name"), str) and body["name"].strip() and body["name"].strip()[:120] != d["name"]:
                old, d["name"] = d["name"], body["name"].strip()[:120]
                d["history"].append(new_event(who, "rename", data={"name": d["name"], "from": old}))
            if "paused" in body:
                d["paused"] = bool(body["paused"])
            if isinstance(body.get("options"), dict):
                o = d.setdefault("options", dict(DEFAULT_OPTIONS))
                before = dict(o)
                for k in DEFAULT_OPTIONS:
                    if k in body["options"]:
                        o[k] = body["options"][k]
                if o.get("kind") not in DOC_KINDS:
                    o["kind"] = "other"
                o["never_guess"], o["period"] = bool(o.get("never_guess")), bool(o.get("period"))
                o["abbrev"] = o.get("abbrev") if o.get("abbrev") in ("expand", "keep") else "expand"
                o["fold"] = o.get("fold") if o.get("fold") in ("auto", "on", "off") else "auto"
                o["columns"] = o.get("columns") if o.get("columns") in ("auto", "off") else "auto"
                o["check"] = o.get("check") if o.get("check") in ("on", "off") else "on"
                if o["check"] == "off" and before.get("check", "on") != "off":
                    # the checking pass was just turned off: pages still waiting for theirs are done as they stand
                    for p in d["pages"]:
                        if p.get("state") == "checking":
                            p.update(state="ready", error="")
                            p.pop("urgent", None)
                            unchecked.append(p["n"])
                o["language"], o["hints"] = str(o.get("language") or "")[:60], str(o.get("hints") or "")[:600]
                o["notes"] = schemas.note_text(o.get("notes"), 1400)
                o["parts"] = schemas.clean_parts(o.get("parts"))
                o["images"] = bool(o.get("images"))
                o["abbr"] = o["abbr"] if isinstance(o.get("abbr"), bool) else None
                if o["abbr"] is not None:
                    o["abbrev"] = "expand" if o["abbr"] else "keep"
                changed = {k: o[k] for k in DEFAULT_OPTIONS if o[k] != before.get(k)}
                if changed:
                    d["history"].append(new_event(who, "options", data={"options": changed}))
                    for p in d["pages"]:               # a page being read with the old settings starts again
                        if set(changed) <= {"check", "images"}:      # (whether pages are checked afterwards changes nothing in how they are transcribed)
                            break
                        if p.get("state") in ("reading", "checking"):
                            requeue(p)
                            redo.append(p["n"])
                remember = {k: o[k] for k in DEFAULT_OPTIONS if k not in ("hints", "notes", "parts", "language")}       # notes belong to one document
            return remember
        remember = store.mutate(doc_id, change)
        if remember:
            settings.update({"doc_defaults": remember})
        if unchecked:
            engine.drop(doc_id, unchecked)
        for n in redo:
            engine.restart(doc_id, n)
        engine.poke()
        return send_doc(doc_id)

    @app.delete("/api/docs/<doc_id>")
    def delete_doc(doc_id):
        store.delete(doc_id)
        return jsonify(ok=True)

    @app.get("/api/docs/<doc_id>/cover")
    def cover(doc_id):
        p = store.cover_path(doc_id)
        if not p.is_file():
            abort(404)
        r = send_file(p, mimetype="image/jpeg")
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.put("/api/docs/<doc_id>/cover")
    def set_cover(doc_id):
        """Use one of the document's pages as its cover (page 1 is the default)."""
        body = request.get_json(force=True) or {}

        def change(d):
            try:
                n = max(1, min(len(d["pages"]) or 1, int(body.get("page") or 1)))
            except (TypeError, ValueError):
                n = 1
            d["cover"] = {"page": n, "custom": False, "v": int((d.get("cover") or {}).get("v") or 0) + 1}
        store.mutate(doc_id, change)
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/cover")
    def upload_cover(doc_id):
        """Use a picture of the user's own as the cover."""
        from PIL import Image, ImageOps
        f = request.files.get("file")
        if f is None or store.get(doc_id) is None:
            abort(404)
        try:
            with Image.open(f.stream) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((640, 640), Image.LANCZOS)
                im.save(store.dir(doc_id) / "cover.jpg", "JPEG", quality=88)
        except Exception:
            return jsonify(error="That file is not a picture the app can open."), 400

        def change(d):
            c = d.get("cover") or {}
            d["cover"] = {"page": int(c.get("page") or 1), "custom": True, "v": int(c.get("v") or 0) + 1}
        store.mutate(doc_id, change)
        return send_doc(doc_id)

    @app.get("/api/docs/<doc_id>/pages/<int:n>/figures/<fid>.jpg")
    def figure_image(doc_id, n, fid):
        """One picture cut out of its page."""
        doc = store.get(doc_id)
        if doc is None or not 1 <= n <= len(doc["pages"]):
            abort(404)
        fig = next((f for f in doc["pages"][n - 1].get("figures") or [] if f["id"] == fid), None)
        if fig is None:
            abort(404)
        from PIL import Image
        with Image.open(store.page_path(doc_id, n)) as im:
            cut = figures_mod.crop(im, fig)
        if request.args.get("small"):
            cut.thumbnail((480, 480))
        buf = io.BytesIO()
        cut.save(buf, "JPEG", quality=90)
        r = send_file(io.BytesIO(buf.getvalue()), mimetype="image/jpeg")
        r.headers["Cache-Control"] = "no-cache"
        return r

    @app.post("/api/docs/<doc_id>/pages/<int:n>/figures")
    def figure_change(doc_id, n):
        """A picture on a page: its caption written by the person ("caption"), taken off as not a picture ("remove";
        it is not found again), an area marked as a picture ("add", with box), or a caption asked of the model
        again ("ask")."""
        body = request.get_json(force=True) or {}
        action, fid, who = body.get("action"), body.get("id"), settings.who
        out = {}

        def change(d):
            q = d["pages"][n - 1]
            figs = q.setdefault("figures", [])
            fig = next((f for f in figs if f["id"] == fid), None)
            if action == "add":
                b = body.get("box") or {}
                try:
                    box = {k: max(0, min(1000, int(b[k]))) for k in ("x0", "y0", "x1", "y1")}
                except (KeyError, TypeError, ValueError):
                    return "Draw the area of the picture."
                if box["x1"] - box["x0"] < 10 or box["y1"] - box["y0"] < 10:
                    return "Draw the area of the picture."
                q["fig_drop"] = [x for x in q.get("fig_drop") or [] if figures_mod.overlap(x, box) <= 0.5]
                figs[:] = [f for f in figs if figures_mod.overlap(f, box) <= 0.6]
                new = dict(box, id="f" + secrets.token_hex(3), whole=False, by="you")
                lines = q.get("lines") or []
                text, ids = figures_mod.match_caption(new, lines, len(figs) + 1)
                new.update(caption=text, caption_from="page" if text else "", cap_lines=ids, after=figures_mod.after_line(new, lines))
                for ln in lines:
                    if ln["id"] in ids:
                        ln["cap"] = new["id"]
                figs.append(new)
                figs.sort(key=lambda f: (f["y0"], f["x0"]))
                out["id"], out["ask"] = new["id"], not text
            elif fig is None:
                return "That picture is no longer on the page."
            elif action == "caption":
                text = " ".join(str(body.get("caption") or "").split())[:300]
                fig.update(caption=text, caption_from="you" if text else "")
                out["ask"] = not text
            elif action == "remove":
                if fig.get("by") != "you":
                    q.setdefault("fig_drop", []).append({k: fig[k] for k in ("x0", "y0", "x1", "y1")})
                figs.remove(fig)
                for ln in q.get("lines") or []:
                    if ln.get("cap") == fid:
                        ln.pop("cap", None)
            elif action == "ask":
                fig.update(caption="", caption_from="")
                out["ask"] = True
            else:
                return "Unknown change."
            d["history"].append(new_event(who, "figure", page=n, rev=q.get("rev"), data={"action": action, "id": out.get("id") or fid,
                                                                                          "caption": body.get("caption")}))
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 400
        if out.get("ask"):
            # the model writes the caption: a small job for this page, in line with the rest of the work
            def queue(d):
                jobs = d.setdefault("jobs", {})
                j = jobs.get("figures")
                if j and j.get("state") in ("queued", "working"):
                    if n not in (j.get("todo") or []):
                        j["todo"] = (j.get("todo") or []) + [n]
                        j["total"] = int(j.get("total") or 0) + 1
                    return
                jobs["figures"] = {"id": secrets.token_hex(4), "kind": "figures", "state": "queued", "who": who, "error": "", "done": 0,
                                   "total": 1, "todo": [n], "acc": [], "qat": time.time()}
            store.mutate(doc_id, queue)
            engine.poke()
        return send_doc(doc_id)

    @app.get("/api/docs/<doc_id>/pages/<int:n>/image")
    def page_image(doc_id, n):
        p = store.page_path(doc_id, n, thumb=bool(request.args.get("thumb")))
        if not p.is_file():
            abort(404)
        r = send_file(p, mimetype="image/jpeg", conditional=True)
        r.headers["Cache-Control"] = "no-cache"            # a turned page is the same address: always ask whether it changed
        return r

    def asking(kind="transcribe"):
        """One request by the person: its id and time, the same for every page it covers (they show as one entry in
        the queue, and the newest request is worked on first)."""
        if not getattr(g, "ask", None):
            g.ask = (secrets.token_hex(4), time.time())
        return {"q": g.ask[0], "qat": g.ask[1], "qk": kind}

    def requeue(p, front=True):
        """Send a page back to be transcribed from the start. front: as a request made now, which goes before the
        ones made earlier; otherwise it keeps its place in line."""
        # marginal notes transcribed from a marked area stay: their area is masked, so the page's new transcription
        # cannot bring them back
        pins = [ln for ln in p.get("lines") or [] if ln.get("pin")]
        p.update(state="waiting", lines=pins, error="", checked=False, stats={}, boxes=None, urgent=True, tags=[], tagged=0)
        if front or not p.get("q"):
            p.update(asking("transcribe"))

    @app.post("/api/docs/<doc_id>/pages/<int:n>/reread")
    def reread(doc_id, n):
        who = settings.who

        def change(d):
            requeue(d["pages"][n - 1])
            d["history"].append(new_event(who, "reread", page=n, rev=d["pages"][n - 1].get("rev")))
        store.mutate(doc_id, change)
        engine.restart(doc_id, n)
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/pages/<int:n>/turn")
    def turn_page(doc_id, n):
        """Turn a page's picture a quarter left or right, or round. Its masks turn with it. Lines already
        transcribed keep their text but lose their places on the picture: transcribing the page again places them."""
        deg = int((request.get_json(force=True) or {}).get("deg") or 0) % 360
        if deg not in (90, 180, 270):
            return jsonify(error="Turn by a quarter or half."), 400
        doc = store.get(doc_id)
        if doc is None or not 1 <= n <= len(doc["pages"]):
            abort(404)
        if doc["pages"][n - 1].get("state") in ("reading", "checking"):
            return jsonify(error="The model is working on this page. Turn it when it is done, or pause first."), 400
        size = store.turn_page(doc_id, n, deg)
        who = settings.who

        again = {"yes": False}

        def change(d):
            q = d["pages"][n - 1]
            worked = pipeline.turned(q, deg, size)
            if q.get("state") in ("ready", "error") and q.get("lines") and not worked:
                # its text was read from the picture the wrong way round: read again; text the person worked on stays
                requeue(q)
                again["yes"] = True
            reg = dict(q.get("reg") or {"picture": False}, by="you")
            reg["turn"] = (int(reg.get("turn") or 0) + deg) % 360
            q["reg"] = reg
            d["history"].append(new_event(who, "turned", page=n, rev=q.get("rev"), data={"deg": deg}))
        store.mutate(doc_id, change)
        if again["yes"]:
            engine.poke()
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/pages/<int:n>/bookmark")
    def set_bookmark(doc_id, n):
        """Bookmark a page, rename its bookmark, or (with an empty name and on: false) take it off. A bookmark is
        a name on a page for finding it again: "#name" in the search. It travels in shared files."""
        body = request.get_json(force=True) or {}
        name = " ".join(str(body.get("name") or "").split())[:60]
        if body.get("on", True) and not name:
            name = f"Page {n}"
        if not body.get("on", True):
            name = ""
        who = settings.who
        named = bool(" ".join(str(body.get("name") or "").split()))
        try:
            more = sorted({int(k) for k in body.get("pages") or []})[:5000]       # the same bookmark on several pages at once
        except (TypeError, ValueError):
            return jsonify(error="Those are not page numbers."), 400

        def change(d):
            for k in (more or [n]):
                if not 1 <= k <= len(d["pages"]):
                    continue
                p = d["pages"][k - 1]
                # (a bookmark set with no name is named after its own page, on each page)
                mine = name if named or not name else f"Page {k}"
                if (p.get("bookmark") or "") == mine:
                    continue
                p["bookmark"] = mine
                d["history"].append(new_event(who, "bookmark", page=k, rev=p.get("rev"), data={"name": mine}))
        store.mutate(doc_id, change)
        return send_doc(doc_id)

    @app.put("/api/docs/<doc_id>/pages/<int:n>/masks")
    def set_masks(doc_id, n):
        """The masks of one page as the editor leaves them: areas painted over before the page is read, so
        nothing in them is transcribed. An automatic mask can be removed or replaced like any other."""
        from . import layout
        body = request.get_json(force=True) or {}
        who = settings.who

        def change(d):
            p = d["pages"][n - 1]
            p["masks"] = layout.clean_masks(body.get("masks"))
            p["mask_keep"] = True                      # the editor has decided: no automatic mask is added again
            d["history"].append(new_event(who, "masks", page=n, rev=p.get("rev"), data={"count": len(p["masks"])}))
        store.mutate(doc_id, change)
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/masks")
    def doc_masks(doc_id):
        """For the whole document: look for the fold on every page and mask the facing page ("find"), or take
        the automatic masks off again ("clear"). Pages whose masks change are read again."""
        from . import layout
        body = request.get_json(force=True) or {}
        action = body.get("action")
        if action not in ("find", "clear"):
            return jsonify(error="Unknown action."), 400
        doc = store.get(doc_id)
        if doc is None:
            abort(404)
        found, skipped = {}, []
        if action == "find":
            for p in doc["pages"]:
                if any(m.get("by") == "user" for m in p.get("masks") or []):
                    skipped.append(p["n"])                 # masked by hand: left as the person made it
                elif p.get("reg") is None and p.get("state") in ("new", "waiting"):
                    continue                               # not yet turned upright: looked at when it is transcribed
                else:
                    # the same look as before a transcription: not on a spread of two pages, not over a picture
                    found[p["n"]] = [dict(m, img=int(p.get("img") or 0)) for m in engine._fold_found(store.page_path(doc_id, p["n"]), False)]
        changed = []

        def change(d):
            for p in d["pages"]:
                was = p.get("masks") or []
                if action == "clear":
                    now = [m for m in was if m.get("by") != "auto"]
                elif p["n"] in found:
                    now = found[p["n"]]
                else:
                    continue
                p["mask_keep"] = action == "clear"     # taken off by hand: they stay off; looked for: looked for again
                if now != was:
                    p["masks"] = now
                    changed.append(p["n"])
                    if p.get("state") in ("ready", "error", "checking", "reading"):
                        requeue(p, front=False)
                        p.pop("urgent", None)
            if changed:
                d["history"].append(new_event(settings.who, "masks", data={"count": len(changed), "action": action}))
        store.mutate(doc_id, change)
        engine.poke()
        return send_doc(doc_id, masked=changed, looked=len(found), folds=sorted(n for n, m in found.items() if m), skipped=skipped)

    @app.post("/api/docs/<doc_id>/pages/<int:n>/masks/find")
    def page_fold(doc_id, n):
        """Look for the fold on one page now. A fold that is found replaces the page's automatic mask; masks
        drawn by hand stay. Nothing is transcribed again: the editor offers that."""
        from . import layout
        doc = store.get(doc_id)
        if doc is None or not (1 <= n <= len(doc["pages"])):
            abort(404)
        fold = layout.find_fold(store.page_path(doc_id, n))
        mask = layout.fold_mask(store.page_path(doc_id, n)) if fold else []
        changed = []

        def change(d):
            p = d["pages"][n - 1]
            p["mask_keep"] = False
            if mask:
                was = p.get("masks") or []
                now = [m for m in was if m.get("by") != "auto"] + [dict(m, img=int(p.get("img") or 0)) for m in mask]
                if now != was:
                    p["masks"] = layout.clean_masks(now)
                    changed.append(n)
                    d["history"].append(new_event(settings.who, "masks", page=n, rev=p.get("rev"), data={"count": len(p["masks"]), "action": "find"}))
        store.mutate(doc_id, change)
        return send_doc(doc_id, fold=fold, masked=changed)

    @app.post("/api/docs/<doc_id>/rebox")
    def rebox(doc_id):
        """Find the line positions again on some pages (no model call)."""
        body = request.get_json(force=True) or {}
        doc = store.get(doc_id)
        if doc is None:
            abort(404)
        pages = sorted({int(x) for x in (body.get("pages") or [])[:300] if isinstance(x, int) and 1 <= x <= len(doc["pages"])})
        pages = [n for n in pages if doc["pages"][n - 1].get("state") == "ready" and doc["pages"][n - 1].get("lines")]
        if not pages:
            return jsonify(error="None of these pages has been transcribed yet."), 400
        got = engine.rebox(doc_id, pages)
        return send_doc(doc_id, reboxed={str(k): v for k, v in got.items()})

    # -- keywords and entities
    @app.put("/api/docs/<doc_id>/vocab")
    def save_vocab(doc_id):
        """The list as edited by hand: entries changed, added or removed, the types, the description."""
        body = request.get_json(force=True) or {}
        who = settings.who

        def change(d):
            v = d["vocab"]
            if "types" in body:
                v["types"] = tags.clean_types(body.get("types"))
            if isinstance(body.get("prompt"), str):
                v["prompt"] = body["prompt"].strip()[:1200]
            if "items" in body:
                before = [(x["id"], x["term"], x["type"]) for x in v["items"]]
                v["items"] = tags.clean_items(body.get("items"), v["types"], v["items"])
                live = {x["id"] for x in v["items"]}
                for p in d["pages"]:
                    if p.get("tags"):
                        p["tags"] = [t for t in p["tags"] if t in live]
                if [(x["id"], x["term"], x["type"]) for x in v["items"]] != before:
                    d["history"].append(new_event(who, "vocab", data={"items": len(v["items"]), "source": "user"}))
            else:
                for x in v["items"]:
                    if x["type"] not in v["types"]:
                        x["type"] = v["types"][-1]
            tags.count_terms(d, v["items"])
        store.mutate(doc_id, change)
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/jobs")
    def start_job(doc_id):
        """Queue work for the model: build the list ("vocab"), tag pages ("tag"), or search by meaning ("search")."""
        body = request.get_json(force=True) or {}
        kind = body.get("kind")
        who = settings.who
        if kind not in ("vocab", "tag", "search", "title", "compare", "survey", "figures", "types"):
            return jsonify(error="Unknown kind of work."), 400
        need = {"vocab": "keywords", "tag": "keywords", "types": "keywords", "search": "ask"}.get(kind)
        if need and not engine.task_on(need):
            return jsonify(error=f"“{engine.tasks()[need]['label']}” is turned off for this model: it did poorly at it in its test. "
                                 "Turn it on in Settings, under the model in use, to use it anyway."), 400
        job = {"id": secrets.token_hex(4), "kind": kind, "state": "queued", "who": who, "error": "", "done": 0, "total": 0, "todo": None, "acc": [],
               "qat": time.time()}
        if kind == "vocab":
            job.update(prompt=" ".join(str(body.get("prompt") or "").split())[:1200], types=tags.clean_types(body.get("types")), keep=bool(body.get("keep")))
        elif kind == "types":
            job.update(prompt=" ".join(str(body.get("prompt") or "").split())[:1200], keep=bool(body.get("keep")))
        elif kind == "search":
            job["query"] = " ".join(str(body.get("query") or "").split())[:400]
            if not job["query"]:
                return jsonify(error="Type what to look for."), 400
            if body.get("chat"):                       # a follow-up in a conversation that exists
                chat = str(body["chat"])[:12]
                if not any((x.get("chat") or x.get("id")) == chat for x in (store.get(doc_id) or {}).get("searches") or []):
                    return jsonify(error="That conversation is no longer there."), 400
                job["chat"] = chat
        elif kind == "survey":
            job.update(count=max(1, min(12, int(body.get("count") or 6))))
        elif kind == "figures":
            pages = [int(x) for x in body.get("pages") or [] if str(x).isdigit()]
            if pages:
                job["todo"], job["total"] = pages, len(pages)
        elif kind == "compare":
            # models on this computer, each transcribing a few checked pages: only with the engine the app runs itself
            if settings.get()["backend"].get("mode") != "managed" or not find_llama_server()[0]:
                return jsonify(error="Comparing models needs Traslado to run the model itself (Settings > Run it for me on this computer)."), 400
            known = {os.path.normcase(m["path"]): m for m in models.list_models(settings.get().get("model_dirs")) if m.get("mmproj")}
            chosen = []
            for path in (body.get("models") or [])[:6]:
                m = known.get(os.path.normcase(str(path)))
                if m and m["path"] not in [c["path"] for c in chosen]:
                    chosen.append({"path": m["path"], "mmproj": m["mmproj"], "label": m["name"]})
            if len(chosen) < 1:
                return jsonify(error="Choose at least one model that is on this computer."), 400
            job.update(models=chosen, count=max(1, min(10, int(body.get("count") or 3))))
        elif kind == "tag":
            job["batch"] = bool(body.get("batch"))
            if isinstance(body.get("pages"), list):
                job["pages"] = sorted({int(x) for x in body["pages"][:5000] if isinstance(x, int) and x > 0})
                if not job["pages"]:
                    return jsonify(error="No pages were chosen."), 400
        problem = {"m": ""}

        def change(d):
            if kind == "compare" and not any(p.get("checked") and p.get("lines") for p in d["pages"]):
                problem["m"] = "No page of this document is marked as checked yet. Check a few pages first: they are what the models are measured against."
            elif not any(p.get("lines") for p in d["pages"]):
                problem["m"] = "No page has been transcribed yet."
            elif kind == "tag" and not d["vocab"]["items"]:
                problem["m"] = "The list is empty: build or type the list first."
            else:
                d["jobs"][kind] = job
        store.mutate(doc_id, change)
        if problem["m"]:
            return jsonify(error=problem["m"]), 400
        engine.stop_job(doc_id)                        # a job of the same kind that was running is replaced
        return send_doc(doc_id)

    @app.delete("/api/docs/<doc_id>/jobs/<kind>")
    def stop_job(doc_id, kind):
        def change(d):
            j = d["jobs"].get(kind)
            if j is not None and j.get("state") in ("queued", "working"):
                j.update(state="cancelled", todo=[], acc=[])
            elif j is not None:
                d["jobs"].pop(kind)                    # a finished search is cleared
        store.mutate(doc_id, change)
        engine.stop_job(doc_id)
        return send_doc(doc_id)

    # -- the queue: what is in line for the model, as the requests that were made
    def queue_state():
        st = engine.status
        items = store.queue()
        for it in items:
            it["now"] = (st.get("state") in ("working", "cooling") and st.get("doc") == it["doc"]
                         and ((st.get("page") in it.get("pages", [])) if it["kind"] in ("transcribe", "check") else st.get("step") == ("outline" if it["kind"] == "outline" else "job")))
            it.pop("made", None)
        # how far each request has come (0 to 1), how long it still needs, and when it will be done: the requests
        # are worked on in this order, so each one's end is the sum of what stands before it and itself
        sp, now, ahead = engine.speed(), time.time(), 0.0
        rate = engine.text_speed()                         # seconds for a thousand characters of transcription, as measured
        per = sp["sec_per_page"] if sp else None
        for it in items:
            frac, left = 0.0, None
            if it["kind"] in ("transcribe", "check"):
                share = 1.0 if it["kind"] == "transcribe" else 0.3          # a check alone is the smaller part of a page's work
                total = max(1, it.get("total") or it["left"])
                frac = max(0.0, 1.0 - (it.get("work") or 0.0) / total)
                left = (it.get("work") or 0.0) * per * (share if it["kind"] == "check" else 1.0) if per else None
            elif it["kind"] == "outline":
                done, parts = max(0, it.get("part", 0) - 1) + (max(0, it.get("sub", 0) - 1) / it["subs"] if it.get("subs") else 0), it.get("parts") or 0
                frac = done / parts if parts else 0.0
                left = (now - it["started"]) / done * (parts - done) if it.get("started") and done and parts else None
            else:
                done, total = it.get("done") or 0, it.get("of") or 0
                steps = total + (1 if it["kind"] == "search" else 0)        # an answer is written after the reading
                frac = (done + (0.5 if it.get("writing") else 0)) / steps if steps else 0.0
                left = (now - it["started"]) / done * (steps - done) if it.get("started") and done and steps else None
            if left is None and it["kind"] not in ("transcribe", "check") and rate:
                # before its first step is done: from how fast this model reads transcribed text, and how much there is
                # (the index reads it once and groups it; summaries read it once more; a search reads it and writes)
                left = rate * store.text_chars(it["doc"]) / 1000.0 * (1.0 - frac) * {"outline": 1.2, "types": 0.4}.get(it["kind"], 1.0)
            it["frac"] = round(min(1.0, frac), 3)
            it["left_s"] = None if left is None else round(max(0.0, left), 1)
            if it["paused"]:
                it["eta_s"] = None
                continue
            ahead = None if (ahead is None or left is None) else ahead + left
            it["eta_s"] = None if ahead is None else round(ahead, 1)
            for k in ("started", "work"):
                it.pop(k, None)
        return {"items": items, "engine": engine.snapshot(), "now": now}

    @app.get("/api/queue")
    def queue_get():
        return jsonify(queue_state())

    @app.post("/api/notes/name")
    def note_name():
        """A short name for a prompt kept in the library: the model suggests one to four capital letters. {text}"""
        text = schemas.note_text((request.get_json(force=True) or {}).get("text"), 1200)
        if not text:
            return jsonify(error="There is nothing to name yet."), 400
        try:
            return jsonify(**engine.name_note(text))
        except Exception as e:
            return jsonify(error=str(e) or "The model could not be asked. Type a name."), 400

    @app.post("/api/queue/hold")
    def queue_hold():
        """Pause the whole queue, or let it go on. {on}. Paused, nothing new is started: the call in hand is
        finished (a page, one part of an index, one step of other work) and what is left waits as it stands."""
        body = request.get_json(force=True) or {}
        engine.held = bool(body.get("on"))
        engine.wake.set()
        return jsonify(queue_state())

    @app.post("/api/queue")
    def queue_change():
        """Change the order of the work, or call a request off. {doc, q, action}: "first" (do it next), "last" (after
        everything else), "cancel" (take it out of line: pages not yet transcribed go back to not transcribed, a
        page that was only waiting for its check keeps its transcription)."""
        body = request.get_json(force=True) or {}
        doc_id, q, action = str(body.get("doc") or ""), str(body.get("q") or ""), body.get("action")
        if action not in ("first", "last", "cancel") or store.get(doc_id) is None:
            return jsonify(error="That request is no longer in line."), 400
        others = [it["at"] for it in store.queue() if not (it["doc"] == doc_id and it["q"] == q)]
        at = time.time() if action == "first" else (min(others) - 1 if others else time.time())
        hit, dropped = [], []

        def change(d):
            if q == "outline":
                if d["outline"].get("state") in ("queued", "working"):
                    hit.append(0)
                    if action == "cancel":
                        d["outline"].update(state="none" if not d["outline"].get("sections") else "ready", error="")
                    else:
                        d["outline"]["qat"] = at
            elif q.startswith("job:"):
                j = (d.get("jobs") or {}).get(q[4:])
                if j is not None and j.get("state") in ("queued", "working"):
                    hit.append(0)
                    if action == "cancel":
                        j.update(state="stopped", acc=[])
                    else:
                        j["qat"] = at
            else:
                for p in d["pages"]:
                    if (p.get("q") or "") == q and p.get("state") in ("waiting", "reading", "checking"):
                        hit.append(p["n"])
                        if action == "cancel":
                            dropped.append(p["n"])
                            keep = p["state"] == "checking" and p.get("lines")
                            p.update(state="ready" if keep else "new", error="")
                            p.pop("urgent", None)
                        else:
                            p["qat"] = at
        store.mutate(doc_id, change)
        if not hit:
            return jsonify(error="That request is no longer in line."), 400
        if action == "cancel":
            if q.startswith("job:") or q == "outline":
                engine.stop_job(doc_id) if q.startswith("job:") else engine.drop(doc_id, [0])
            else:
                engine.drop(doc_id, dropped)
        engine.poke()
        return jsonify(queue_state())

    @app.post("/api/docs/<doc_id>/reread")
    def reread_many(doc_id):
        """Send several pages back to be read again, ahead of the ones waiting their turn."""
        body = request.get_json(force=True) or {}
        who = settings.who
        done = []

        def change(d):
            for n in sorted({int(x) for x in (body.get("pages") or [])[:5000] if isinstance(x, int) and 1 <= x <= len(d["pages"])}):
                requeue(d["pages"][n - 1])
                d["history"].append(new_event(who, "reread", page=n, rev=d["pages"][n - 1].get("rev")))
                done.append(n)
        store.mutate(doc_id, change)
        if not done:
            return jsonify(error="No pages were chosen."), 400
        engine.restart(doc_id, done[0])
        return send_doc(doc_id, reread=done)

    @app.post("/api/docs/<doc_id>/recheck")
    def recheck_many(doc_id):
        """Run the review of some pages again: the check of the text against the scan, without transcribing
        them again. Lines the person has decided or typed keep their text; the open flags and suggestions are
        dropped and made afresh."""
        body = request.get_json(force=True) or {}
        who = settings.who
        done = []

        def change(d):
            for n in sorted({int(x) for x in (body.get("pages") or [])[:5000] if isinstance(x, int) and 1 <= x <= len(d["pages"])}):
                p = d["pages"][n - 1]
                if p.get("state") != "ready" or not p.get("lines"):
                    continue
                for ln in p["lines"]:
                    if ln.get("status") in ("ok", "flag"):
                        ln["suggest"], ln["status"], ln["text"] = None, "ok", ln["draft"]
                p.update(state="checking", checked=False, urgent=True, error="", **asking("check"))
                d["history"].append(new_event(who, "recheck", page=n, rev=p.get("rev")))
                done.append(n)
        store.mutate(doc_id, change)
        if not done:
            return jsonify(error="None of these pages has a transcription to review."), 400
        engine.poke()
        return send_doc(doc_id, rechecked=done)

    @app.patch("/api/docs/<doc_id>/pages/<int:n>")
    def patch_page(doc_id, n):
        body = request.get_json(force=True) or {}
        who = settings.who

        again = {"yes": False}

        def change(d):
            p = d["pages"][n - 1]
            if "checked" in body:
                p["checked"] = bool(body.get("checked"))
                d["history"].append(new_event(who, "checked", page=n, rev=p.get("rev"),
                                              data={"checked": p["checked"], "rid": p.get("rid") or ""}))
            if "parts" in body:                        # prompts added to this page's notes from the library
                parts = schemas.clean_parts(body.get("parts"))
                if parts != (p.get("parts") or []):
                    p["parts"] = parts
            if "note" in body:
                note = schemas.note_text(body.get("note"))
                if note != (p.get("note") or ""):
                    p["note"] = note
                    d["history"].append(new_event(who, "note", page=n, rev=p.get("rev"), data={"note": note}))
                    if p.get("state") in ("reading", "checking") or (p.get("state") == "waiting" and p.get("urgent")):
                        requeue(p)                     # being read with the old note: start that reading again
                        again["yes"] = True
        store.mutate(doc_id, change)
        if again["yes"]:
            engine.restart(doc_id, n)
        return send_doc(doc_id)

    def region_box(body):
        try:
            b = {k: max(0, min(1000, int(round(float((body.get("box") or {}).get(k)))))) for k in ("x0", "y0", "x1", "y1")}
        except (TypeError, ValueError):
            return None
        return b if b["x1"] - b["x0"] >= 15 and b["y1"] - b["y0"] >= 8 else None

    @app.post("/api/docs/<doc_id>/pages/<int:n>/region")
    def read_region(doc_id, n):
        """Read the marked part of the page again. Nothing is saved: the answer is a proposal to look at."""
        body = request.get_json(force=True) or {}
        box = region_box(body)
        doc = store.get(doc_id)
        if doc is None or not 1 <= n <= len(doc["pages"]):
            abort(404)
        if box is None:
            return jsonify(error="Drag a larger area over the writing."), 400
        try:
            lines = engine.read_region(doc_id, n, box, " ".join(str(body.get("note") or "").split())[:800])
        except NoModel as e:
            return jsonify(error=str(e)), 409
        except (LLMError, RuntimeError) as e:
            return jsonify(error=f"The area could not be transcribed: {e}"), 502
        # the lines now on the page that the area covers: those the new reading would replace
        covered = []
        for ln in doc["pages"][n - 1].get("lines") or []:
            if ln.get("top") is None:
                continue
            mid = (ln["top"] + ln["bottom"]) / 2.0
            l, r = (ln.get("left"), ln.get("right")) if ln.get("left") is not None else (0, 1000)
            across = min(r, box["x1"]) - max(l, box["x0"])
            if box["y0"] <= mid <= box["y1"] and across >= 0.5 * min(r - l, box["x1"] - box["x0"]):
                covered.append(ln["id"])
        keep = ("top", "bottom", "left", "right", "role", "text", "box_ok")
        return jsonify(box=box, lines=[{k: ln.get(k) for k in keep} for ln in lines], removed=covered)

    @app.post("/api/docs/<doc_id>/pages/<int:n>/region/apply")
    def apply_region(doc_id, n):
        body = request.get_json(force=True) or {}
        box = region_box(body)
        who = settings.who
        new = []
        for raw in (body.get("lines") or [])[:120]:
            text = " ".join(str((raw or {}).get("text") or "").split())[:1000]
            if not text:
                continue
            ln = {"role": raw.get("role") if raw.get("role") in ROLES else "text", "draft": text, "text": text,
                  "status": "flag" if "[unclear]" in text.lower() else "ok", "suggest": None, "box_ok": bool(raw.get("box_ok"))}
            for k in ("top", "bottom", "left", "right"):
                try:
                    ln[k] = max(0, min(1000, int(raw.get(k))))
                except (TypeError, ValueError):
                    ln[k] = None
            new.append(ln)
        if box is None or not new:
            return jsonify(error="There is nothing to put on the page."), 400
        removed = [int(x) for x in (body.get("removed") or [])[:400] if isinstance(x, int)]
        as_note = bool(body.get("clean")) and all(x["role"] == "margin" for x in new)
        again = {}

        def over(ln):
            """Does this line of the transcription lie partly in the marked area?"""
            if any(ln.get(k) is None for k in ("top", "bottom", "left", "right")):
                return False
            w, hgt = min(ln["right"], box["x1"]) - max(ln["left"], box["x0"]), min(ln["bottom"], box["y1"]) - max(ln["top"], box["y0"])
            return w > 0 and hgt > 0 and w * hgt >= 0.04 * max(1, (ln["right"] - ln["left"]) * (ln["bottom"] - ln["top"]))

        def change(d):
            p = d["pages"][n - 1]
            removed_here = [i for i in removed if any(x["id"] == i for x in p["lines"])]
            was = [x["text"] for x in p["lines"] if x["id"] in removed_here]
            mixed = as_note and any(over(x) for x in p["lines"] if x.get("role") != "margin" and x["id"] not in removed_here)
            fresh = replace_region(p, removed_here, new)
            if as_note:                                # one note, however many lines; it survives a new transcription
                grp = uuid.uuid4().hex[:8]
                for x in fresh:
                    x.update(pin=True, grp=grp)
            ev = new_event(who, "region", page=n, rev=p.get("rev"),
                           data={"box": box, "lines": [dict(x) for x in fresh], "removed": removed_here,
                                 "from": " / ".join(was)[:1000], "text": " / ".join(x["text"] for x in fresh)[:1000],
                                 "rid": p.get("rid") or ""})
            if mixed:
                # the transcription had taken some of the note's words into the text: the note's area is masked and
                # the page transcribed again without it
                from . import layout
                p["masks"] = layout.clean_masks((p.get("masks") or []) + [dict(box, by="user")])
                p["mask_keep"] = True
                again["yes"] = True
            p.setdefault("regions", []).append(ev["id"])
            d["history"].append(ev)
            gone = set(removed_here)                                   # a section that started on a replaced line moves to the new one
            for s in d["outline"]["sections"]:
                if s["page"] == n and s["line"] in gone:
                    s["line"] = fresh[0]["id"]
            if again.get("yes"):
                requeue(p)
                d["history"].append(new_event(who, "reread", page=n, rev=p.get("rev")))
        store.mutate(doc_id, change)
        if again.get("yes"):
            engine.restart(doc_id, n)
        return send_doc(doc_id, again=bool(again.get("yes")))

    @app.post("/api/docs/<doc_id>/pages/<int:n>/lines/remove")
    def remove_lines(doc_id, n):
        """Take lines off a page (text the model wrote that is not on the page, or not wanted). In the history it
        is a replacement of those lines by nothing, so it travels in shared files like any other."""
        body = request.get_json(force=True) or {}
        who = settings.who
        ids = [int(x) for x in (body.get("ids") or [])[:2000] if isinstance(x, int)]

        def change(d):
            p = d["pages"][n - 1]
            here = [i for i in ids if any(x["id"] == i for x in p["lines"])]
            if not here:
                return "Those lines are no longer on the page."
            order = [x["id"] for x in p["lines"]]
            was = [x["text"] for x in p["lines"] if x["id"] in here]
            p["lines"] = [x for x in p["lines"] if x["id"] not in here]
            left = [x["id"] for x in p["lines"]]
            ev = new_event(who, "region", page=n, rev=p.get("rev"),
                           data={"box": None, "lines": [], "removed": here, "from": " / ".join(was)[:1000], "text": "", "rid": p.get("rid") or ""})
            p.setdefault("regions", []).append(ev["id"])
            d["history"].append(ev)
            kept = []                                  # a section that began on a removed line moves to the next line left, or goes
            for sec in d["outline"]["sections"]:
                if sec["page"] == n and sec["line"] in here:
                    after = [i for i in order[order.index(sec["line"]):] if i in left]
                    if not after and not sec.get("locked"):
                        continue
                    sec["line"] = after[0] if after else (left[-1] if left else sec["line"])
                kept.append(sec)
            d["outline"]["sections"] = kept
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 409
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/pages/<int:n>/lines/insert")
    def insert_lines(doc_id, n):
        """Put removed lines back where they were (undo). Each item is {"at": position on the page, "line": the line}."""
        body = request.get_json(force=True) or {}
        who = settings.who
        items = [x for x in (body.get("items") or [])[:2000] if isinstance(x, dict) and isinstance(x.get("line"), dict)]

        def change(d):
            p = d["pages"][n - 1]
            if body.get("rid") is not None and (p.get("rid") or "") != body["rid"]:
                return "This page has been transcribed again since, so that step no longer applies."
            have = {x["id"] for x in p["lines"]}
            back = []
            for it in sorted(items, key=lambda x: int(x.get("at") or 0)):
                ln = package._line(it["line"], 0)
                if not ln["id"] or not ln["text"] or ln["id"] in have:
                    continue
                p["lines"].insert(max(0, min(len(p["lines"]), int(it.get("at") or 0))), ln)
                have.add(ln["id"])
                back.append(ln)
            if back:
                ev = new_event(who, "region", page=n, rev=p.get("rev"),
                               data={"box": None, "lines": [dict(x) for x in back], "removed": [], "from": "",
                                     "text": " / ".join(x["text"] for x in back)[:1000], "rid": p.get("rid") or ""})
                p.setdefault("regions", []).append(ev["id"])
                d["history"].append(ev)
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 409
        return send_doc(doc_id)

    LINE_STATES = ("ok", "flag", "fixed", "kept", "edited")

    def fmt_indent(v):
        try:
            return max(0, min(4, int(v)))
        except (TypeError, ValueError):
            return 0

    @app.post("/api/docs/<doc_id>/pages/<int:n>/lines/<int:lid>/split")
    def split_line(doc_id, n, lid):
        """A line break typed inside a line: the words before it stay, the words after it become a line of their own
        that starts a new paragraph. The new line shares the old one's place on the scan (its own is not known)."""
        body = request.get_json(force=True) or {}
        who = settings.who
        left, right = (" ".join(str(body.get(k) or "").split())[:1000] for k in ("left", "right"))
        made = {}

        def change(d):
            p = d["pages"][n - 1]
            ln = next((x for x in p["lines"] if x["id"] == lid), None)
            right_ = right or ("…" if body.get("blank") else "")     # a new, empty entry to type in: a placeholder to replace
            if ln is None or not left or not right_:
                return "That line cannot be split there."
            was = ln["text"]
            new = dict(ln, id=max(x["id"] for x in p["lines"]) + 1, draft=right_, text=right_, status="edited", suggest=None,
                       role="item" if body.get("role") == "item" else "para", indent=int(ln.get("indent") or 0) if body.get("role") == "item" else 0, box_ok=False)
            for k in ("pin", "anchor", "cap", "grp"):
                new.pop(k, None)
            ln.update(text=left, status="edited")
            p["lines"].insert(p["lines"].index(ln) + 1, new)
            ev = new_event(who, "region", page=n, rev=p.get("rev"),
                           data={"box": None, "lines": [dict(ln), dict(new)], "removed": [lid], "from": was[:1000],
                                 "text": f"{left} / {right_}"[:1000], "rid": p.get("rid") or ""})
            p.setdefault("regions", []).append(ev["id"])
            d["history"].append(ev)
            made["id"] = new["id"]
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 409
        return send_doc(doc_id, made=made["id"])

    @app.post("/api/docs/<doc_id>/pages/<int:n>/lines/<int:lid>/carve")
    def carve_line(doc_id, n, lid):
        """Part of a line made a marginal note: the words from start to end (character places in the line's text)
        become a note of their own, its number standing where they were cut out; the words before and after stay
        in the text, as one line or two."""
        body = request.get_json(force=True) or {}
        who = settings.who
        made = {}

        def change(d):
            p = d["pages"][n - 1]
            ln = next((x for x in p["lines"] if x["id"] == lid), None)
            if ln is None or ln.get("role") == "margin":
                return "Only part of a line of the text can be made a note."
            text = ln["text"]
            try:
                a, b = sorted((max(0, min(len(text), int(body.get("start")))), max(0, min(len(text), int(body.get("end"))))))
            except (TypeError, ValueError):
                return "Select the words to make a note."
            part, left, right = text[a:b].strip(), text[:a].rstrip(), text[b:].lstrip()
            if left and right and not any(ch.isalnum() for ch in right):
                left, right = left + right, ""                 # a comma or full stop left over stays with its line
            mark_at = len(text[:a].rstrip())
            if not part:
                return "Select the words to make a note."
            if not left and not right:
                return "That is the whole line: make the line a marginal note instead."
            top = max(x["id"] for x in p["lines"])
            at = p["lines"].index(ln)
            note = dict(ln, id=top + 1, draft=part, text=part, status="edited", suggest=None, role="margin", indent=0, box_ok=False,
                        grp="c" + secrets.token_hex(3))
            note.pop("pin", None)
            news = [note]
            if left:
                was = dict(ln)
                ln.update(text=left, status="edited")
                note["anchor"] = {"line": ln["id"], "at": mark_at}
                if right:
                    rest = dict(was, id=top + 2, draft=right, text=right, status="edited", suggest=None, role="text", indent=0, box_ok=False)
                    p["lines"].insert(at + 1, rest)
                    news.append(rest)
                p["lines"].insert(at + 1, note)
            else:
                ln.update(text=right, status="edited")
                note["anchor"] = {"line": ln["id"], "at": 0}
                p["lines"].insert(at, note)
            ev = new_event(who, "region", page=n, rev=p.get("rev"),
                           data={"box": None, "lines": [dict(ln)] + [dict(x) for x in news], "removed": [lid], "from": text[:1000],
                                 "text": f"{left} [{part}] {right}"[:1000], "rid": p.get("rid") or ""})
            p.setdefault("regions", []).append(ev["id"])
            d["history"].append(ev)
            made["ids"] = [x["id"] for x in news]
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 409
        return send_doc(doc_id, made=made["ids"])

    def change_line(d, n, lid, body, who):
        """One decision on one line. "set" puts a text and status back exactly: it is how undo and redo are done."""
        p = d["pages"][n - 1]
        action = body.get("action")
        ln = next((x for x in p["lines"] if x["id"] == lid), None)
        if ln is None:
            raise KeyError(lid)
        before = (ln["text"], ln["status"], ln.get("role"), ln.get("indent") or 0)
        if action == "accept" and ln.get("suggest"):
            ln["text"], ln["status"] = ln["suggest"]["text"], "fixed"
        elif action == "keep":
            ln["text"], ln["status"] = ln["draft"], "kept"
        elif action in ("edit", "restore"):
            text = " ".join(str(body.get("text") or "").split())
            if text:
                ln["text"], ln["status"] = text[:1000], "edited"
        elif action == "set":
            text = " ".join(str(body.get("text") or "").split())
            if text and body.get("status") in LINE_STATES:
                ln["text"], ln["status"] = text[:1000], body["status"]
                if body.get("role") in ROLES:
                    ln["role"], ln["indent"] = body["role"], fmt_indent(body.get("indent"))
        elif action == "format":                       # where the line stands in the layout: a new paragraph, an indentation
            if body.get("role") in ROLES:
                ln["role"] = body["role"]
                ln["grp"] = str(body.get("grp") or "")[:24] if body["role"] == "margin" else ""
                if body["role"] != "margin":
                    ln.pop("pin", None)
                    ln.pop("anchor", None)
            if body.get("indent") is not None:
                ln["indent"] = fmt_indent(body.get("indent"))
        elif action == "anchor":                       # where a marginal note's number stands in the text: a line, and a place in it
            if ln.get("role") == "margin":
                target = next((x for x in p["lines"] if x["id"] == body.get("line") and x.get("role") != "margin"), None)
                was = ln.get("anchor")
                if target is None:
                    ln.pop("anchor", None)
                else:
                    try:
                        at = max(0, min(len(target["text"]), int(body.get("at"))))
                    except (TypeError, ValueError):
                        at = None
                    ln["anchor"] = {"line": target["id"], "at": at}
                if ln.get("anchor") != was:
                    d["history"].append(new_event(who, "anchor", page=n, line=lid, rev=p.get("rev"),
                                                  data={"anchor": ln.get("anchor"), "from": was, "rid": p.get("rid") or ""}))
        elif action == "reopen":
            ln["text"] = ln["draft"]
            ln["status"] = "flag" if (ln.get("suggest") or "[unclear]" in ln["draft"].lower()) else "ok"
        if (ln["text"], ln["status"], ln.get("role"), ln.get("indent") or 0) != before:
            d["history"].append(new_event(who, "line", page=n, line=lid, rev=p.get("rev"),
                                          data={"action": action, "text": ln["text"], "status": ln["status"], "role": ln.get("role"),
                                                "indent": ln.get("indent") or 0, "from": before[0], "rid": p.get("rid") or ""}))

    @app.post("/api/docs/<doc_id>/pages/<int:n>/lines/<int:lid>")
    def line_action(doc_id, n, lid):
        body = request.get_json(force=True) or {}
        who = settings.who
        store.mutate(doc_id, lambda d: change_line(d, n, lid, body, who))
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/pages/<int:n>/lines")
    def lines_action(doc_id, n):
        """Several lines of a page at once: every suggestion accepted, or a step undone. All of it or none."""
        body = request.get_json(force=True) or {}
        who = settings.who
        changes = [c for c in (body.get("changes") or []) if isinstance(c, dict)][:2000]

        def change(d):
            p = d["pages"][n - 1]
            if body.get("rid") is not None and (p.get("rid") or "") != body["rid"]:
                return "This page has been transcribed again since, so that step no longer applies."
            have = {x["id"] for x in p["lines"]}
            if any(c.get("id") not in have for c in changes):
                return "This page has changed since, so that step no longer applies."
            for c in changes:
                change_line(d, n, c["id"], c, who)
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 409
        return send_doc(doc_id)

    # -- structure
    @app.put("/api/docs/<doc_id>/outline")
    def save_outline(doc_id):
        body = request.get_json(force=True) or {}
        who = settings.who

        def change(d):
            secs = outline.clean_user_sections(body.get("sections"), d)
            if secs == d["outline"].get("sections"):
                return
            d["outline"]["sections"] = secs
            if d["outline"].get("state") in ("none", "error"):
                d["outline"].update(state="ready", error="")
            d["outline"]["at"] = new_event(who, "x")["t"]
            d["history"].append(new_event(who, "outline", data={"sections": secs, "source": "user"}))
        store.mutate(doc_id, change)
        return send_doc(doc_id)

    @app.post("/api/docs/<doc_id>/outline/build")
    def build_outline(doc_id):
        body = request.get_json(silent=True) or {}

        def change(d):
            if isinstance(body.get("prompt"), str):
                d["outline"]["prompt"] = " ".join(body["prompt"].split())[:600]
            if not any(p.get("lines") for p in d["pages"]):
                return "No page has been transcribed yet, so there is nothing to work a structure out from."
            if d["outline"].get("state") != "working":
                # keep: every section there is stays as it is, and the model only adds what is missing
                d["outline"].update(state="queued", error="", note="", qat=time.time(), keep=bool(body.get("keep")), scenes=bool(body.get("scenes")), part=0, parts=0, sub=0, subs=0, started=0, resume=None, paused=False,
                                    # written anew: the list is emptied (but for what is locked) and fills as the model answers
                                    live=None if body.get("keep") or body.get("scenes") else [dict(x) for x in d["outline"].get("sections") or [] if x.get("locked")],
                                    cleared=not (body.get("keep") or body.get("scenes")))
        problem = store.mutate(doc_id, change)
        if problem:
            return jsonify(error=problem), 400
        engine.poke()
        return send_doc(doc_id)

    # -- export
    @app.get("/api/docs/<doc_id>/preview")
    def preview(doc_id):
        doc = store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        n = max(1, min(len(doc["pages"]) or 1, request.args.get("page", 1, type=int)))
        page = doc["pages"][n - 1] if doc["pages"] else {"lines": []}
        plain = request.args.get("plain") == "1"
        secs = exporter.sections_by_place(doc).get(n)
        people = sorted({e["who"] for e in doc["history"] if e.get("who")})
        earlier = sum(exporter.note_count(q) for q in doc["pages"][:n - 1])
        sheets = None
        if request.args.get("all") == "1":           # the whole document, page by page, for the scrolling preview
            figs = request.args.get("figs") or "inline"
            sheets = [dict(sh, w=p.get("w") or 0, h=p.get("h") or 0, layer=exporter.text_layer(p, plain)) for sh, p in
                      zip(exporter.document_blocks(doc, request.args.get("layout") or "reflow", plain, "[{}]", figs), doc["pages"])]
        return jsonify(blocks=exporter.page_blocks(page, request.args.get("layout") or "reflow", plain, secs, earlier), page=n, sheets=sheets,
                       pages=len(doc["pages"]), unreviewed=exporter.unreviewed_count(doc), name=doc["name"],
                       contents=exporter.contents(doc), 
                       period=bool((doc.get("options") or {}).get("period")) or schemas.abbr_on(doc.get("options")),
                       ready=sum(1 for p in doc["pages"] if p.get("state") == "ready"),
                       changes=sum(1 for e in doc["history"] if e.get("kind") in ("line", "checked", "outline", "rename")),
                       people=people, index=[{"type": exporter.type_title(t), "rows": rows} for t, rows in exporter.index_entries(doc)], figures=[{"num": it["num"], "page": it["page"], "id": it["fig"]["id"], "caption": it["fig"].get("caption") or "",
                                                "from": it["fig"].get("caption_from") or ""} for it in figexport.doc_figures(doc)])

    @app.post("/api/docs/<doc_id>/export")
    def do_export(doc_id):
        doc = store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        body = request.get_json(force=True) or {}
        fmt = body.get("format") or "md"
        try:
            source = bool(body.get("source")) or fmt == "traslado"
            if source:                      # the share itself is part of the history that travels
                ev = new_event(settings.who, "shared", data={"pages_ready": sum(1 for p in doc["pages"] if p.get("state") == "ready")})
                store.mutate(doc_id, lambda d: d["history"].append(ev))
                doc = store.get(doc_id)
            data, name, mime = exporter.export(doc, store, fmt, body.get("layout") or "reflow",
                                               bool(body.get("mark", True)), bool(body.get("images")),
                                               bool(body.get("plain")), settings.who, source=source, figs=body.get("figs") or "inline", index=body.get("index", True) is not False,
                                               toc=[x for x in (body.get("toc") or []) if x in (1, 2, 3)] if isinstance(body.get("toc"), list) else ())
        except Exception:
            log.exception("export failed")
            return jsonify(error="The export could not be written."), 500
        win = app.native["window"]
        if win is None:
            return send_file(io.BytesIO(data), mimetype=mime, as_attachment=True, download_name=name)
        import webview
        got = win.create_file_dialog(webview.SAVE_DIALOG, directory=str(Path.home() / "Documents"), save_filename=name)
        path = got[0] if isinstance(got, (list, tuple)) and got else (got if isinstance(got, str) else "")
        if not path:
            return jsonify(cancelled=True)
        try:
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            return jsonify(error=f"Could not save there ({e.strerror or 'error'})."), 500
        saved_paths.add(path)
        return jsonify(saved=path)

    @app.post("/api/licenses/open")
    def licenses_open():
        """Show the folder with the licences of the bundled software in the file manager."""
        from .paths import licenses_dir
        d = str(licenses_dir())
        try:
            if IS_MAC:
                subprocess.Popen(["open", d])
            elif os.name == "nt":
                os.startfile(d)                                # noqa: S606 (a folder inside the app, not user input)
            else:
                subprocess.Popen(["xdg-open", d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return jsonify(ok=True, path=d)
        except Exception:
            return jsonify(ok=False, path=d)

    @app.post("/api/reveal")
    def reveal():
        path = (request.get_json(force=True) or {}).get("path")
        if path in saved_paths and os.path.exists(path):
            if IS_MAC:
                subprocess.Popen(["open", "-R", path])
                return jsonify(ok=True)
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
                return jsonify(ok=True)
        return jsonify(ok=False)

    return app


class ServerThread(threading.Thread):
    """Flask on 127.0.0.1 in a background thread, so the window can own the main thread."""

    def __init__(self, app, port=0):
        super().__init__(name="traslado-http", daemon=True)
        from werkzeug.serving import make_server
        self.srv = make_server("127.0.0.1", port, app, threaded=True)
        self.port = self.srv.server_port
        self.url = f"http://127.0.0.1:{self.port}/"

    def run(self):
        self.srv.serve_forever()

    def stop(self):
        self.srv.shutdown()

    def wait_ready(self, timeout=10):
        import time
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                urllib.request.urlopen(self.url + "static/app.css", timeout=1).close()
                return True
            except Exception:
                time.sleep(0.1)
        return False
