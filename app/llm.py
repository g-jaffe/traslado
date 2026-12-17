"""Talking to the model: any OpenAI-compatible chat endpoint, used as fast as that endpoint allows.

What a server can do is found by asking it once (probe), and each structured call then takes the best path:

  grammar      llama.cpp's llama-server (and anything else that honours a GBNF `grammar`): the Squeezer's compact
               grammar - one-line JSON, hard limits - plus thinking off. With the model's MTP drafts switched on
               at the server, this is the fastest measured setup.
  json_schema  servers with an ordinary JSON-schema response format (Ollama, LM Studio, vLLM): the schema is sent
               as response_format. Short keys still work here; the grammar does not.
  free         anything else: the schema is only in the prompt and the answer is parsed leniently.

Every answer comes back through Squeezer.parse(), so the caller always gets validated data with ordinary keys.
"""
import base64
import http.client
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from .vendor import squeezer as sqz

log = logging.getLogger("traslado.llm")

GRAMMAR_PROBE_WORD = "zq7"       # an answer no model gives by chance: proves the grammar was enforced


# ------------------------------------------------------------------------------------------- fitting the context
# How many characters of transcription go into one token. Numbered lines of early modern Spanish ("12.7: ...")
# come to about 2.4 with the models tried, well under the 3 to 4 of ordinary prose. It is measured with the
# server's own tokenizer when it has one (Client.measure) and lowered whenever a call turns out not to fit.
FIT = {"cpt": 2.4}


def cpt():
    return FIT["cpt"]


def overflow(err):
    """Did the server refuse a call because it was longer than its context? -> (tokens asked, tokens there are),
    either of which may be 0 when the message does not say, or None for any other error."""
    e = str(err)
    low = e.lower()
    if not ("context" in low and ("exceed" in low or "maximum" in low or "too long" in low or "too large" in low)):
        return None
    m = re.search(r"request \((\d+) tokens\).*?context size \((\d+) tokens\)", e)
    if m:
        return int(m.group(1)), int(m.group(2))
    have = re.search(r"(?:context (?:length|size|window)[^\d]{0,24})(\d{3,})", low)
    asked = re.search(r"(?:requested|resulted in|request(?:ed)? of|you requested)[^\d]{0,24}(\d{3,})", low)
    return (int(asked.group(1)) if asked else 0), (int(have.group(1)) if have else 0)


def tighten(over):
    """A call did not fit: assume fewer characters per token from now on, by what the server said (or a quarter
    less when it gave no numbers). Never below 1."""
    asked, have = over
    by = (have / asked) * 0.85 if asked and have and asked > have else 0.75
    FIT["cpt"] = max(1.0, round(FIT["cpt"] * min(by, 0.9), 3))
    return FIT["cpt"]


class LLMError(Exception):
    """A call that produced no usable answer. The message is safe to show to the user. `retryable` is True when
    the server could not be reached at all (asleep, restarting, off the network): the same call may work later."""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def _unreachable(err):
    e = str(err)
    return any(w in e for w in ("URLError", "ConnectionRefused", "ConnectionReset", "RemoteDisconnected", "timed out",
                                "TimeoutError", "BrokenPipe", "HTTP 502", "HTTP 503", "HTTP 504", "IncompleteRead"))


def normalize_url(url):
    u = (url or "").strip().rstrip("/")
    if u and "://" not in u:
        u = "http://" + u
    for tail in ("/chat/completions", "/v1"):
        if u.endswith(tail):
            u = u[:-len(tail)].rstrip("/")
    return u


# On Windows, shutting a connection down does not wake a thread that is waiting to read from it: the wait ends
# only when the server next sends something, so a call "given up" there ran to its end (the Windows build's check
# caught this). Closing the socket itself does wake it. HARD_CLOSE turns that on.
HARD_CLOSE = os.name == "nt"


def _cut(sk):
    """End a connection from another thread, so that a read waiting on it returns at once."""
    try:
        sk.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    if HARD_CLOSE:
        try:
            # detach first: the socket object then no longer owns the handle, so the normal clean-up of the call
            # cannot close the same handle a second time (by then it might belong to another connection)
            socket.close(sk.detach())
        except (OSError, ValueError):
            pass


def _opener(socks):
    """A urllib opener that notes the socket of each connection it makes in `socks`, so that a call in
    progress can be cut from another thread."""
    class Conn(http.client.HTTPConnection):
        def connect(self):
            super().connect()
            socks.append(self.sock)

    class SConn(http.client.HTTPSConnection):
        def connect(self):
            super().connect()
            socks.append(self.sock)

    class Plain(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(Conn, req)

    class Secure(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(SConn, req, context=self._context)

    return urllib.request.build_opener(Plain, Secure)


class Client:
    def __init__(self, url, key=None, model=None, caps=None, timeout=900):
        self.url = normalize_url(url)
        self.key = key or None
        self.model = model or None
        self.caps = dict(caps or {})
        self.timeout = timeout
        self._squeezers = {}
        self._tok_cache = {}
        self._lock = threading.Lock()

    # -- plumbing
    def _headers(self, stream=False):
        hd = {"Content-Type": "application/json"}
        if stream:
            hd["Accept"] = "text/event-stream"
        if self.key:
            hd["Authorization"] = "Bearer " + self.key
        return hd

    def _json(self, path, body=None, timeout=30):
        rq = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                                    headers=self._headers())
        with urllib.request.urlopen(rq, timeout=timeout) as r:
            return json.loads(r.read() or b"null")

    def list_models(self):
        try:
            m = self._json("/v1/models", timeout=15)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise LLMError("The server refused the access key.")
            raise LLMError(f"The server answered with an error (HTTP {e.code}).")
        except Exception as e:
            raise LLMError(f"No answer from {self.url} ({type(e).__name__}). Check the address and that the server is running.",
                           retryable=True)
        return [x.get("id") for x in (m or {}).get("data") or [] if x.get("id")]

    # -- one streamed call
    def chat(self, messages, extra=None, max_tokens=1024, stop=None, guard=True, on_text=None):
        """-> {text, error, finish, runaway, out_tokens, prompt_tokens, read_s, write_s, total_s, draft}.
        The stream is cut early when the model starts repeating itself (guard) or `stop` is set.

        With `stop`, the call runs in a thread of its own and this returns within about a second of `stop` being
        set, whatever the connection does. Cutting the connection normally ends the call at once, but how fast a
        waiting read notices differs between systems (on Windows it could take seconds), and the person who asked
        for something else should not wait on that. A call left behind ends by itself when its connection dies."""
        if stop is None:
            return self._chat(messages, extra, max_tokens, None, guard, on_text)
        box, left = {}, threading.Event()
        tell = None if on_text is None else (lambda text: None if left.is_set() else on_text(text))
        t0 = time.perf_counter()
        th = threading.Thread(target=lambda: box.update(r=self._chat(messages, extra, max_tokens, stop, guard, tell)),
                              name="traslado-call", daemon=True)
        th.start()
        while th.is_alive():
            th.join(0.05)
            if stop.is_set() and th.is_alive():
                th.join(0.8)                       # the cut connection normally ends it well within this
                if th.is_alive():
                    left.set()
                    took = time.perf_counter() - t0
                    return {"text": "", "error": "stopped", "finish": None, "runaway": "", "total_s": took, "read_s": took,
                            "write_s": 0.0, "out_tokens": 0, "prompt_tokens": None, "draft": None}
        return box["r"]

    def _chat(self, messages, extra=None, max_tokens=1024, stop=None, guard=True, on_text=None):
        """The call itself (see chat)."""
        body = {"model": self.model or "default", "messages": messages, "max_tokens": max_tokens, "temperature": 0,
                "stream": True, "stream_options": {"include_usage": True}}
        body.update(extra or {})
        out = {"text": "", "error": None, "finish": None, "runaway": "", "usage": {}, "timings": {}}
        t0 = time.perf_counter()
        t_first, pieces = None, 0
        try:
            done = threading.Event()
            if stop is not None and stop.is_set():
                raise RuntimeError("given up before it began")      # reported as "stopped" below; nothing is sent
            rq = urllib.request.Request(self.url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                        headers=self._headers(stream=True))
            socks = []
            if stop is not None:
                # A call can be given up at any moment, also while the server is still reading the image and
                # has sent nothing yet: a watcher closes the connection, which ends the wait here and lets the
                # server drop the work.
                def watch():
                    cut = set()
                    while not done.wait(0.05):
                        if stop.is_set():
                            # Keep at it until the call has ended: the connection may not be made yet when the
                            # call is given up (then there was nothing to cut, and the call ran to its end).
                            for sk in list(socks):
                                if id(sk) not in cut:
                                    cut.add(id(sk))
                                    _cut(sk)
                threading.Thread(target=watch, name="traslado-call-watch", daemon=True).start()
            with _opener(socks).open(rq, timeout=self.timeout) as r:
                for raw in r:
                    if stop is not None and stop.is_set():
                        out["error"] = "stopped"
                        break
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        j = json.loads(data)
                    except ValueError:
                        continue
                    if j.get("error"):
                        e = j["error"]
                        out["error"] = str(e.get("message") if isinstance(e, dict) else e)[:300]
                        break
                    if j.get("usage"):
                        out["usage"] = j["usage"]
                    if j.get("timings"):
                        out["timings"] = j["timings"]
                    for ch in j.get("choices") or []:
                        d = (ch.get("delta") or {}).get("content")
                        if d:
                            if t_first is None:
                                t_first = time.perf_counter()
                            out["text"] += d
                            pieces += 1
                            if on_text is not None and pieces % 4 == 0:
                                on_text(out["text"])       # the answer so far, for showing it as it is written
                            if guard and pieces % 24 == 0:
                                unit = sqz.runaway_text(out["text"])
                                if unit:
                                    out["runaway"] = unit
                                    break
                        if ch.get("finish_reason"):
                            out["finish"] = ch["finish_reason"]
                    if out["runaway"]:
                        break
        except urllib.error.HTTPError as e:
            detail = e.read()[:400].decode("utf-8", "replace")
            try:
                dj = json.loads(detail)
                detail = (dj.get("error") or {}).get("message") if isinstance(dj.get("error"), dict) else dj.get("error") or detail
            except ValueError:
                pass
            out["error"] = f"HTTP {e.code}: {str(detail)[:240]}"
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"[:300]
        finally:
            done.set()
        if stop is not None and stop.is_set() and not out["finish"]:
            out["error"] = "stopped"
        t1 = time.perf_counter()
        tm, us = out.pop("timings"), out.pop("usage")
        out["total_s"] = t1 - t0
        ttft = (t_first - t0) if t_first else out["total_s"]
        out["read_s"] = tm["prompt_ms"] / 1000 if tm.get("prompt_ms") is not None else ttft
        out["write_s"] = tm["predicted_ms"] / 1000 if tm.get("predicted_ms") is not None else max(0.0, out["total_s"] - ttft)
        out["out_tokens"] = tm.get("predicted_n") or us.get("completion_tokens") or pieces
        out["prompt_tokens"] = tm.get("prompt_n") or us.get("prompt_tokens")
        out["draft"] = tm.get("draft_n")
        return out

    # -- what can this server do?
    def probe(self):
        """Ask the server what it supports. Sets and returns self.caps. Raises LLMError when it cannot be reached."""
        ids = self.list_models()
        if not self.model:
            self.model = ids[0] if ids else "default"
        caps = {"kind": "openai-compatible", "grammar": False, "json_schema": False, "thinking_kw": False,
                "tokenize": False, "models": ids[:50]}
        try:
            p = self._json("/props", timeout=8)
            if isinstance(p, dict) and ("default_generation_settings" in p or "chat_template" in p):
                caps["kind"] = "llama.cpp"
                caps["n_ctx"] = (p.get("default_generation_settings") or {}).get("n_ctx")
        except Exception:
            pass
        quiet = {"chat_template_kwargs": {"enable_thinking": False}}
        hello = [{"role": "user", "content": "Say hello."}]
        r = self.chat(hello, dict(quiet), 8, guard=False)
        if r["error"]:
            r2 = self.chat(hello, {}, 8, guard=False)
            if r2["error"]:
                raise LLMError(self._friendly(r2["error"]))
        else:
            caps["thinking_kw"] = True
        base = dict(quiet) if caps["thinking_kw"] else {}
        g = self.chat(hello, dict(base, grammar=f'root ::= "{GRAMMAR_PROBE_WORD}"'), 12, guard=False)
        caps["grammar"] = (not g["error"]) and g["text"].strip() == GRAMMAR_PROBE_WORD
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
        j = self.chat([{"role": "user", "content": 'Answer {"ok": true} as JSON.'}],
                      dict(base, response_format={"type": "json_schema",
                                                  "json_schema": {"name": "answer", "schema": schema, "strict": True}}),
                      48, guard=False)
        try:
            caps["json_schema"] = (not j["error"]) and isinstance(json.loads(_strip_wrapping(j["text"])), dict)
        except ValueError:
            caps["json_schema"] = False
        try:
            caps["tokenize"] = isinstance(self._json("/tokenize", {"content": "hello world"}, 8).get("tokens"), list)
        except Exception:
            caps["tokenize"] = False
        self.caps = caps
        return caps

    def _friendly(self, err):
        e = str(err)
        if "HTTP 401" in e or "HTTP 403" in e:
            return "The server refused the access key."
        if "HTTP 404" in e:
            return "The server has no chat endpoint at this address, or does not know this model."
        if _unreachable(e):
            return f"No answer from {self.url}. Check the address and that the server is running."
        return "The server returned an error: " + e[:200]

    def measure(self, sample):
        """Count a sample of the text with the server's tokenizer and set the characters-per-token figure from it
        (a little under what was measured). Without a tokenizer, or if it fails, the figure stays as it is."""
        sample = (sample or "")[:6000]
        if len(sample) < 400 or not self.caps.get("tokenize"):
            return cpt()
        try:
            n = len(self._json("/tokenize", {"content": sample}, 20).get("tokens") or [])
        except Exception:
            return cpt()
        if n > 20:
            FIT["cpt"] = max(1.0, min(4.0, round(len(sample) / n * 0.9, 3)))
        return cpt()

    def count_tokens(self, texts):
        """Token counts with the server's own tokenizer, for the Squeezer's short_keys='auto'."""
        out = []
        for t in texts:
            if t not in self._tok_cache:
                self._tok_cache[t] = len(self._json("/tokenize", {"content": t}, 20).get("tokens") or [])
            out.append(self._tok_cache[t])
        return out

    # -- structured calls
    @property
    def mode(self):
        return "grammar" if self.caps.get("grammar") else "json_schema" if self.caps.get("json_schema") else "free"

    def squeezer(self, name, schema, short_keys=False):
        """One Squeezer per schema and setting, built once and reused."""
        fmt = "compact" if self.mode == "grammar" else "json"
        key = (name, fmt, bool(short_keys))
        with self._lock:
            if key not in self._squeezers:
                tok = self.count_tokens if (short_keys and self.caps.get("tokenize")) else None
                self._squeezers[key] = sqz.Squeezer(schema, fmt, "auto" if short_keys else "off", tok)
            return self._squeezers[key]

    def structured(self, name, schema, instruction, image_jpeg=None, tail=None, system=None, short_keys=False,
                   max_tokens=4096, stop=None, on_text=None, on_part=None):
        """One structured answer. The fixed text (instruction, schema, format note) goes first, then the image,
        then the part that changes per call, so a server with a prompt cache re-reads as little as possible.
        -> (data with ordinary keys, info about the call). Raises LLMError."""
        sq = self.squeezer(name, schema, short_keys)
        mode = self.mode
        if on_part is not None and on_text is None:
            # `on_part(data)`: the answer so far, as data, each time one more item of its list is complete (for
            # showing a long list as it is written; the data is not checked, and the last word is the return value)
            had = [0]

            def on_text(text):
                n = text.count("}") + text.count('",')
                if n == had[0]:
                    return
                had[0] = n
                data = _so_far(sq, text)
                if data is not None:
                    try:
                        on_part(data)
                    except Exception:
                        log.debug("%s: the answer so far could not be shown", name, exc_info=True)
        note = sq.note or ""
        if mode != "grammar":
            note = (note + "\n" if note else "") + "Answer with the JSON object only, on one line."
        head = (f"{instruction}\n\nJSON SCHEMA:\n"
                f"{json.dumps(sq.wire_schema, ensure_ascii=False, separators=(',', ':'))}\n\n{note}")
        content = [{"type": "text", "text": head}]
        if image_jpeg is not None:
            b64 = base64.b64encode(image_jpeg).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}})
        if tail:
            content.append({"type": "text", "text": tail})
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
        extra = {}
        if mode == "grammar":
            extra.update(sq.request())
        elif mode == "json_schema":
            extra["response_format"] = {"type": "json_schema",
                                        "json_schema": {"name": "answer", "schema": sq.wire_schema, "strict": True}}
        if self.caps.get("thinking_kw"):
            extra["chat_template_kwargs"] = {"enable_thinking": False}
        info = {"mode": mode, "attempts": 0, "out_tokens": 0, "write_s": 0.0, "read_s": 0.0, "total_s": 0.0,
                "short_keys": len(sq.keys)}
        problem = "no answer"
        for attempt in range(2):
            ex = dict(extra)
            if attempt and self.caps.get("kind") == "llama.cpp":
                ex.update(sqz.DRY)                     # only on a retry: a faithful transcription may repeat itself
            r = self.chat(messages, ex, max_tokens, stop, on_text=on_text)
            info["attempts"] += 1
            for k in ("out_tokens", "write_s", "read_s", "total_s"):
                info[k] += r.get(k) or 0
            if r["error"] == "stopped":
                raise LLMError("stopped")
            if r["error"]:
                if not attempt and _refused_json(r["error"]) and "response_format" in extra:
                    # A proxy (LiteLLM, some hosted servers) checks the model's JSON itself and answers with an
                    # error when it does not follow the schema. Once more without the server's format: the
                    # answer is checked here instead, with the same repairs as for servers with no format.
                    problem = "the server found the answer did not follow the format"
                    log.warning("%s: the server refused the model's JSON; again without response_format", name)
                    extra.pop("response_format", None)
                    mode = info["mode"] = "free"
                    continue
                raise LLMError(self._friendly(r["error"]), retryable=_unreachable(r["error"]))
            if r["runaway"]:
                problem = "the model got stuck repeating itself"
                log.warning("%s: runaway text, attempt %d", name, attempt + 1)
                continue
            if r["finish"] == "length":
                problem = "the answer was longer than the limit"
                continue
            try:
                text = r["text"] if mode == "grammar" else _strip_wrapping(r["text"])
                return sq.parse(text), info
            except Exception as e:                     # ValueError, or pydantic's error when a model class is used
                problem = "the answer did not follow the format"
                log.warning("%s: unparsable answer, attempt %d (%s)", name, attempt + 1, str(e)[:160])
        raise LLMError(f"The model's answer could not be used: {problem}.")


def _so_far(sq, text):
    """An answer still being written -> its data up to the last complete item of its list, or None."""
    text = text or ""
    a, b, c = text.find("{"), text.rfind("}"), text.rfind('",')
    if a < 0:
        return None
    tries = []
    if c > max(a, b):
        tries.append(text[a:c + 1] + "]}")                  # a list of plain strings: up to the last one finished
    if b > a:
        tries += [text[a:b + 1] + "]}", text[a:b + 1]]
    for t in tries:
        try:
            data = sq.parse(t)
            return data if isinstance(data, dict) else None
        except Exception:
            continue
    return None


def _refused_json(error):
    """The server's error says the model's answer was not valid JSON (or did not fit the schema)."""
    e = str(error or "").lower()
    return any(w in e for w in ("valid json", "invalid json", "json_validate", "jsondecodeerror", "does not match schema",
                                "failed to parse", "schema validation"))


def _strip_wrapping(text):
    """For servers that do not constrain the output: drop a <think> block and code fences, keep the outermost {...}."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    a, b = t.find("{"), t.rfind("}")
    return t[a:b + 1] if a >= 0 and b > a else t
