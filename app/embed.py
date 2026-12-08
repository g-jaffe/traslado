"""Search by meaning with an embedding model.

Every few lines of the transcription are turned into a vector once; a question is turned into a vector too, and
the passages whose vectors lie closest to it are the answer. It takes a moment to prepare a document and then
answers at once, unlike asking the language model to read the whole text for every question.

The model is multilingual (Qwen3-Embedding 0.6B: over a hundred languages, Spanish among them), so a question
in one language finds passages in another. Where it comes from, in this order:
  1. an embedding server whose address is set in the settings (any OpenAI-compatible /v1/embeddings);
  2. the server the app already talks to, if it answers /v1/embeddings;
  3. the llama.cpp inside the app, started a second time with the embedding model, which is offered for
     download (0.6 GB) the first time it is needed.

The vectors of a document are kept in its folder (search.npz) and brought up to date page by page: only pages
whose text changed are done again."""
import hashlib
import json
import logging
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

import numpy as np

from . import download
from .llama_runtime import find_llama_server

log = logging.getLogger("traslado.embed")

EMBED_MODEL = {
    "label": "Qwen3-Embedding 0.6B",
    "repo": "Qwen/Qwen3-Embedding-0.6B-GGUF",
    "files": [{"name": "Qwen3-Embedding-0.6B-Q8_0.gguf", "role": "model", "gb": 0.64}],
    "needs": "about 1 GB of memory",
}
QUERY_PREFIX = "Instruct: Given a question, retrieve the passages of a manuscript transcription that answer it or speak of it\nQuery: "
END = "<|endoftext|>"              # this model reads the vector off its last token, which must be this one
LINES, STRIDE, MAX_CHARS = 5, 3, 900


class Unavailable(Exception):
    pass


def chunks(page):
    """One page -> [(first line id, the text of a few lines)], overlapping, so no passage is cut at a bad place."""
    lines = [ln for ln in page.get("lines") or [] if (ln.get("text") or "").strip()]
    out = []
    for i in range(0, max(1, len(lines)), STRIDE):
        part = lines[i:i + LINES]
        if not part:
            break
        out.append((part[0]["id"], " ".join(ln["text"].strip() for ln in part)[:MAX_CHARS]))
        if i + LINES >= len(lines):
            break
    return out


def page_sig(page):
    return hashlib.sha1("\n".join((ln.get("text") or "") for ln in page.get("lines") or []).encode("utf-8")).hexdigest()[:16]


class Embedder:
    def __init__(self, settings, key=None):
        self.settings, self.key = settings, key
        self.lock = threading.Lock()
        self.proc, self.url = None, None
        self.works = {}                                        # server address -> does it answer /embeddings?
        self.downloader = download.Downloader(model=EMBED_MODEL)

    # -- where the vectors come from
    def _post(self, base, texts, timeout=120):
        body = json.dumps({"input": texts, "model": (self.settings.get().get("embed") or {}).get("model") or "embedding"}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        key = self.key() if self.key else None
        if key:
            headers["Authorization"] = "Bearer " + key
        root = base.rstrip("/")
        for tail in ("/embeddings", "/v1"):                    # the address with or without /v1, as people write it
            if root.endswith(tail):
                root = root[:-len(tail)]
        req = urllib.request.Request(root + "/v1/embeddings", data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
        rows = sorted(data.get("data") or [], key=lambda x: x.get("index", 0))
        vecs = np.array([x["embedding"] for x in rows], dtype=np.float32)
        if vecs.ndim != 2 or len(vecs) != len(texts):
            raise ValueError("the server did not return one vector per text")
        norm = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / np.maximum(norm, 1e-9)

    def _probe(self, base):
        if base not in self.works:
            try:
                self._post(base, ["hola" + END], timeout=20)
                self.works[base] = True
            except Exception:
                self.works[base] = False
        return self.works[base]

    def model_path(self):
        own = (self.settings.get().get("embed") or {}).get("model_path") or ""
        if own and os.path.isfile(own):
            return own
        p = self.downloader.paths()["model"]
        return p if os.path.isfile(p) else ""

    def _managed(self):
        """The app's own llama.cpp, running the embedding model -> its address, or None."""
        with self.lock:
            if self.proc is not None and self.proc.poll() is None and self.url:
                return self.url
            exe, model = find_llama_server()[0], self.model_path()
            if not exe or not model:
                return None
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            extra = {}
            if os.name == "nt":
                extra["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            cmd = [exe, "-m", model, "--embedding", "--pooling", "last", "--host", "127.0.0.1", "--port", str(port),
                   "-c", "8192", "-ub", "8192", "-ngl", "99"]
            self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **extra)
            url = f"http://127.0.0.1:{port}"
            for _ in range(240):
                if self.proc.poll() is not None:
                    self.proc = None
                    return None
                try:
                    with urllib.request.urlopen(url + "/health", timeout=2) as r:
                        if r.status == 200:
                            self.url = url + "/v1"
                            return self.url
                except Exception:
                    time.sleep(0.5)
            return None

    def base(self):
        """-> (address, what it is) or raises Unavailable saying what to do."""
        s = self.settings.get()
        own = ((s.get("embed") or {}).get("url") or "").strip()
        if own:
            if self._probe(own):
                return own, "the embedding server in Settings"
            raise Unavailable(f"The embedding server in Settings ({own}) does not answer. Check the address and that it was started with --embedding.")
        be = s.get("backend") or {}
        if be.get("mode") in ("remote", "local") and be.get("url") and self._probe(be["url"]):
            return be["url"], "the model server"
        url = self._managed()
        if url:
            return url, "the app's own engine"
        if find_llama_server()[0] and not self.model_path():
            raise Unavailable("download")
        raise Unavailable("Search by meaning needs an embedding model, and none is running. Start one, for example "
                          "llama-server -m Qwen3-Embedding-0.6B-Q8_0.gguf --embedding --pooling last --port 8081, and put its "
                          "address (http://…:8081/v1) under Search in Settings.")

    def embed(self, texts, query=False):
        base, _what = self.base()
        out = []
        for i in range(0, len(texts), 16):
            part = [(QUERY_PREFIX if query else "") + t + END for t in texts[i:i + 16]]
            out.append(self._post(base, part))
        return np.concatenate(out) if out else np.zeros((0, 1), dtype=np.float32)

    def name(self):
        s = self.settings.get()
        return ((s.get("embed") or {}).get("url") or "") + "|" + ((s.get("backend") or {}).get("url") or "") + "|" + os.path.basename(self.model_path())

    def close(self):
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.terminate()
            self.proc, self.url = None, None
        self.downloader.cancel()


class Index:
    """The vectors of the documents, built in the background and asked from the interface."""

    def __init__(self, store, embedder):
        self.store, self.embedder = store, embedder
        self.lock = threading.Lock()
        self.jobs = {}                                         # doc id -> {"state", "done", "total", "error"}

    def path(self, doc_id):
        return os.path.join(str(self.store.dir(doc_id)), "search.npz")

    def _load(self, doc_id):
        try:
            with np.load(self.path(doc_id), allow_pickle=False) as z:
                return {"vecs": z["vecs"], "page": z["page"], "line": z["line"], "sigs": json.loads(str(z["sigs"])),
                        "name": str(z["name"]), "texts": json.loads(str(z["texts"]))}
        except Exception:
            return None

    def stale(self, doc, have):
        """The pages whose vectors are missing or older than their text."""
        if have is None or have["name"] != self.embedder.name():
            return [p["n"] for p in doc["pages"] if p.get("lines")]
        return [p["n"] for p in doc["pages"] if p.get("lines") and have["sigs"].get(str(p["n"])) != page_sig(p)]

    def _build(self, doc_id):
        job = self.jobs[doc_id]
        try:
            doc = self.store.get(doc_id)
            have = self._load(doc_id)
            todo = set(self.stale(doc, have))
            fresh = have is None or have["name"] != self.embedder.name()
            keep = None if fresh else [k for k in range(len(have["page"])) if int(have["page"][k]) not in todo and int(have["page"][k]) <= len(doc["pages"])]
            vecs = [] if fresh else [have["vecs"][keep]]
            pages = [] if fresh else [int(have["page"][k]) for k in keep]
            lines = [] if fresh else [int(have["line"][k]) for k in keep]
            texts = [] if fresh else [have["texts"][k] for k in keep]
            sigs = {} if fresh else {k: v for k, v in have["sigs"].items() if int(k) not in todo}
            job.update(total=len(todo), done=0)
            for n in sorted(todo):
                p = doc["pages"][n - 1]
                ch = chunks(p)
                if ch:
                    vecs.append(self.embedder.embed([t for _i, t in ch]))
                    pages += [n] * len(ch)
                    lines += [i for i, _t in ch]
                    texts += [t for _i, t in ch]
                sigs[str(n)] = page_sig(p)
                job["done"] += 1
            allv = np.concatenate([v for v in vecs if len(v)]) if any(len(v) for v in vecs) else np.zeros((0, 1), dtype=np.float32)
            tmp = self.path(doc_id) + ".tmp.npz"
            np.savez(tmp, vecs=allv, page=np.array(pages, dtype=np.int32), line=np.array(lines, dtype=np.int32),
                     sigs=json.dumps(sigs), name=self.embedder.name(), texts=json.dumps(texts, ensure_ascii=False))
            os.replace(tmp, self.path(doc_id))
            job.update(state="ready")
        except Unavailable as e:
            job.update(state="unavailable", error=str(e))
        except Exception as e:
            log.exception("building the search index failed")
            job.update(state="error", error=f"The search could not be prepared: {getattr(e, 'reason', None) or e}")

    def find(self, doc_id, query, limit=10):
        """-> {"state": "indexing" | "ready" | "unavailable" | "error", ...}; with "ready", the `limit` pages most
        like the question, best first, each with its similarity (1 is identical in meaning, 0 unrelated)."""
        doc = self.store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        with self.lock:
            job = self.jobs.get(doc_id)
            if job and job["state"] == "indexing":
                return dict(job)
            have = self._load(doc_id)
            if self.stale(doc, have):
                if job and job["state"] in ("unavailable", "error") and time.time() - job.get("at", 0) < 3:
                    return dict(job)
                job = self.jobs[doc_id] = {"state": "indexing", "done": 0, "total": 0, "error": "", "at": time.time()}
                threading.Thread(target=self._build, args=(doc_id,), name="traslado-index", daemon=True).start()
                return dict(job)
        try:
            q = self.embedder.embed([" ".join(str(query).split())[:600]], query=True)[0]
        except Unavailable as e:
            return {"state": "unavailable", "error": str(e)}
        except Exception as e:
            return {"state": "error", "error": f"The search did not go through: {getattr(e, 'reason', None) or e}"}
        if not len(have["vecs"]):
            return {"state": "ready", "hits": []}
        score = have["vecs"] @ q
        best = {}
        for k in np.argsort(-score):
            n = int(have["page"][k])
            if n not in best:
                best[n] = {"page": n, "score": round(float(score[k]), 3), "line": int(have["line"][k]), "why": have["texts"][k][:160]}
        # the top few by similarity, and no more: with a real model every page scores something, so a cut-off
        # relative to the best would let most of the document through
        hits = sorted(best.values(), key=lambda h: -h["score"])[:max(1, min(50, int(limit)))]
        for rank, h in enumerate(hits):
            h["rank"] = rank + 1
        return {"state": "ready", "hits": hits, "pages": len(have["sigs"])}
