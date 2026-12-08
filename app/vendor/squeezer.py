#!/usr/bin/env python3
"""
squeezer - efficient structured generation for local LLMs.

A local model reads far faster than it writes, so the cheapest way to speed up structured (JSON) answers is to
make the model write fewer tokens for the same answer. squeezer does that without changing what is answered:

  SchemaSqueezer   a GBNF grammar for a JSON Schema in a compact form. 'compact' = JSON on one line (no newline
                   or indentation tokens); 'relaxed' = also no quotes around keys and enum values. The server
                   enforces it while the model writes; maxLength / maxItems become hard limits.
  KeyCodec         short keys: long field names become 1-2 letter keys (with a one-line legend for the model)
                   and are expanded back afterwards. 'auto' shortens only keys that cost extra tokens, measured
                   with the model's own tokenizer when one is given.
  Squeezer         the two together behind one object: .grammar, .note (the lines to add to your prompt),
                   .request() (the extra request fields) and .parse(text) -> the answer as ordinary data,
                   keys expanded, types restored, validated.
  loads / coerce   parse JSON or its relaxed form; put values back to the schema's types.
  runaway_text     spots a model stuck repeating itself, so a stream can be cut early.
  validate         a small JSON Schema validator (no dependencies).

Library use (works with llama.cpp's llama-server and anything else that accepts a GBNF `grammar`):

    from squeezer import Squeezer
    sq = Squeezer(MyPydanticModel)              # or a JSON Schema dict; format='compact', short_keys='off'
    body = {"messages": [{"role": "user", "content": prompt + "\\n" + sq.note}], **sq.request()}
    answer = sq.parse(text_from_the_server)     # a validated MyPydanticModel (or a dict for a plain schema)

Benchmark (this same file):

    python squeezer.py bench                 # finds llama-server; asks for a model the first time and remembers it
    python squeezer.py bench --model qwen    # another model for this run (file, name or part of a name)
    python squeezer.py bench --pick-model    # choose a new default from the list
    python squeezer.py models                # the models found on this machine (--set NAME / --pick / --dir FOLDER)
    python squeezer.py bench --server http://127.0.0.1:9000     # use a server that is already running
    python squeezer.py bench --server URL --schema my_schema.json --input @my_text.txt
    python squeezer.py grammar my_schema.json            # print the grammar for a schema
    python squeezer.py selftest                          # no server needed

Comparison with other engines (this same file; installs what it needs into a private environment):

    python squeezer.py compare               # Outlines, XGrammar, llguidance, fast-forwarding, llama-server
                                             # (also with n-gram speculative decoding), Ollama and vLLM,
                                             # all on the same model and the same tasks
    python squeezer.py compare --yes --skip vllm
    python squeezer.py compare --engines endpoint --endpoint http://host:8000/v1    # any OpenAI-compatible server

The benchmark runs short extraction tasks under several conditions - two controls (no structured generation
at all; the server's ordinary JSON-schema mode) and the squeezed forms - and writes a report with tables and
figures: tokens written, time writing, time reading the prompt, total time, validity and agreement.

The library part needs only the Python standard library. The benchmark's figures need matplotlib; pydantic
is only needed if you pass pydantic models.
"""
import argparse
import base64
import csv
import difflib
import glob
import html
import importlib.util
import json
import os
import platform
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

__version__ = "0.7.0"
__all__ = ["Squeezer", "SchemaSqueezer", "KeyCodec", "loads", "coerce", "validate", "inline_refs", "schema_keys",
           "to_schema", "runaway_text", "Runaway", "DRY", "SQUEEZE_NOTE"]


# =====================================================================================================================
# LIBRARY
# =====================================================================================================================
def to_schema(obj):
    """A JSON Schema dict from: a dict, a pydantic model class (v2 or v1), or a path to a .json file."""
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, (str, os.PathLike)):
        with open(obj, encoding="utf-8") as f:
            return json.load(f)
    for attr in ("model_json_schema", "schema"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            return fn()
    raise TypeError("schema: a JSON Schema dict, a pydantic model class or a path to a .json file")


def inline_refs(sch):
    """A copy of a JSON Schema with every $ref replaced by its definition. Recursive schemas raise ValueError."""
    defs = {**(sch.get("definitions") or {}), **(sch.get("$defs") or {})} if isinstance(sch, dict) else {}

    def go(s, stack):
        if isinstance(s, list):
            return [go(x, stack) for x in s]
        if not isinstance(s, dict):
            return s
        if "$ref" in s:
            name = str(s["$ref"]).rsplit("/", 1)[-1]
            if name in stack:
                raise ValueError(f"recursive schema ({name})")
            if name not in defs:
                raise ValueError(f"unknown $ref {s['$ref']}")
            merged = {**defs[name], **{k: v for k, v in s.items() if k != "$ref"}}
            return go(merged, stack | {name})
        return {k: go(v, stack) for k, v in s.items() if k not in ("$defs", "definitions")}
    return go(sch, frozenset())


def schema_keys(sch, out=None, depth=0):
    """Every property name in a JSON Schema (all levels, $refs followed), in order of first appearance."""
    if out is None:
        try:
            sch = inline_refs(sch)
        except ValueError:
            pass
        out = []
    if isinstance(sch, dict) and depth < 12:
        for k, v in (sch.get("properties") or {}).items():
            if k not in out:
                out.append(k)
            schema_keys(v, out, depth + 1)
        for k in ("items", "additionalProperties"):
            if isinstance(sch.get(k), dict):
                schema_keys(sch[k], out, depth + 1)
        for k in ("anyOf", "oneOf", "allOf"):
            for x in sch.get(k) or []:
                schema_keys(x, out, depth + 1)
    return out


class KeyCodec:
    """Short keys. mode 'auto' shortens only keys that cost more tokens than a short one - measured with
    `tokenizer` (a function: list of strings -> list of token counts) when given, else estimated; 'all'
    shortens every key of 3+ characters."""
    POOL = [chr(c) for c in range(65, 91)] + [chr(a) + chr(b) for a in range(65, 91) for b in range(97, 123)]

    def __init__(self, schema, mode="auto", tokenizer=None):
        keys = schema_keys(schema)
        pool = [c for c in self.POOL if c not in set(keys)]
        self.measured = False
        if mode == "all":
            pick = [k for k in keys if len(k) >= 3]
        else:
            cnt = None
            if tokenizer is not None:
                try:
                    cnt = tokenizer([f'"{k}":' for k in keys] + [f'"{c}":' for c in pool[:2]])
                except Exception:
                    cnt = None
            if cnt and len(cnt) == len(keys) + 2:
                base = max(cnt[-2:])
                pick = [k for k, n in zip(keys, cnt) if n - base >= 1]
                self.measured = True
            else:                                  # no tokenizer: '_' words and long words are several tokens
                pick = [k for k in keys if "_" in k or len(k) >= 9]
        self.map = {k: pool[i] for i, k in enumerate(pick[:len(pool)])}
        self.inv = {v: k for k, v in self.map.items()}

    def enc_schema(self, sch):
        if isinstance(sch, list):
            return [self.enc_schema(x) for x in sch]
        if not isinstance(sch, dict):
            return sch
        out = {}
        for k, v in sch.items():
            if k == "properties" and isinstance(v, dict):
                out[k] = {self.map.get(pk, pk): self.enc_schema(pv) for pk, pv in v.items()}
            elif k == "required" and isinstance(v, list):
                out[k] = [self.map.get(x, x) for x in v]
            else:
                out[k] = self.enc_schema(v)
        return out

    def enc(self, v):
        if isinstance(v, dict):
            return {self.map.get(k, k): self.enc(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self.enc(x) for x in v]
        return v

    def dec(self, v):
        if isinstance(v, dict):
            return {self.inv.get(k, k): self.dec(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self.dec(x) for x in v]
        return v

    def legend(self):
        if not self.map:
            return ""
        return ("SHORT KEYS: the field names in your JSON answer are shortened - write these short keys: "
                + " ".join(f"{v}={k}" for k, v in self.map.items()))


SQUEEZE_NOTE = {
    "compact": "FORMAT: write the JSON on ONE line - no spaces, newlines or indentation between items.",
    "relaxed": ("FORMAT: write it on ONE line as compact JSON WITHOUT quotes around keys and fixed values "
                "(name:value); text fields stay in \"double quotes\". Example: {a:[\"first\",\"second\"],b:neutral,c:0.5}"),
}


class SchemaSqueezer:
    """GBNF for one JSON Schema ($refs inlined) in the 'compact' or 'relaxed' form."""
    MAX_BOUNDED_STR = 400     # a longer maxLength (or none) is an unbounded string: huge bounded repeats are slow
    MAX_BOUNDED_ITEMS = 64

    def __init__(self, schema, mode="compact"):
        self.mode = "relaxed" if mode == "relaxed" else "compact"
        self.rules = {}
        self.n = 0
        self._base()
        self.rules["root"] = self.node(schema or {}, "root")

    def _base(self):
        R = self.rules
        R["jchar"] = r'[^"\\\x00-\x1f] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F])'
        R["jstr"] = r'"\"" jchar* "\""'
        R["num"] = r'"-"? ([0-9] | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [-+]? [0-9]+)?'
        R["int"] = r'"-"? ([0-9] | [1-9] [0-9]*)'
        R["bool"] = r'"true" | "false"'
        R["bchar"] = r'[^"{}\[\],\n\\]'
        R["bare"] = r'[^"{}\[\],\n\\ ] bchar*'
        R["key"] = r'[A-Za-z_] [A-Za-z0-9_]*'
        R["anyval"] = 'anyobj | anyarr | num | bool | "null" | ' + ("jstr" if self.mode == "compact" else "jstr | bare")
        R["anypair"] = ('jstr ":" anyval' if self.mode == "compact" else '(key | jstr) ":" anyval')
        R["anyobj"] = r'"{" (anypair ("," anypair)*)? "}"'
        R["anyarr"] = r'"[" (anyval ("," anyval)*)? "]"'

    def _new(self, hint, body):
        self.n += 1
        name = re.sub(r"[^a-z0-9]+", "-", hint.lower()).strip("-")[:24] + f"-{self.n}"
        self.rules[name] = body
        return name

    @staticmethod
    def lit(s):
        return json.dumps(s)

    def keylit(self, k):
        if self.mode == "compact" or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            return self.lit(json.dumps(k) + ":")
        return self.lit(k + ":")

    def bare_ok(self, v):
        """May this fixed string value be written without quotes in the relaxed form?"""
        return (self.mode == "relaxed" and isinstance(v, str)
                and bool(re.fullmatch(r'[^"{}\[\],\n\\ :][^"{}\[\],\n\\]*', v))
                and v not in ("true", "false", "null") and not re.fullmatch(r"-?\d+(\.\d+)?([eE][-+]?\d+)?", v))

    def strlit(self, v):
        return self.lit(v) if self.bare_ok(v) else self.lit(json.dumps(v))

    def node(self, sch, hint):
        """A grammar expression for a value of this schema (rules for sub-parts are added as it goes)."""
        if not isinstance(sch, dict) or not sch:
            return "anyval"
        for k in ("anyOf", "oneOf"):
            if isinstance(sch.get(k), list) and sch[k]:
                return "(" + " | ".join(self.node(x, hint) for x in sch[k]) + ")"
        if isinstance(sch.get("allOf"), list) and len(sch["allOf"]) == 1:
            return self.node({**sch["allOf"][0], **{k: v for k, v in sch.items() if k != "allOf"}}, hint)
        if "const" in sch:
            v = sch["const"]
            return self.strlit(v) if isinstance(v, str) else self.lit(json.dumps(v))
        if isinstance(sch.get("enum"), list) and sch["enum"]:
            return "(" + " | ".join(self.strlit(v) if isinstance(v, str) else self.lit(json.dumps(v))
                                    for v in sch["enum"]) + ")"
        t = sch.get("type")
        if isinstance(t, list):
            return "(" + " | ".join(self.node(dict(sch, type=x), hint) for x in t if x != "null") + \
                (' | "null"' if "null" in t else "") + ")"
        if t == "string":
            mx = sch.get("maxLength")
            if isinstance(mx, int) and 0 < mx <= self.MAX_BOUNDED_STR:
                return f'("\\"" jchar{{0,{mx}}} "\\"")'
            return "jstr"                         # free text stays quoted (a comma would end a bare one)
        if t == "integer":
            return "int"
        if t == "number":
            return "num"
        if t == "boolean":
            return "bool"
        if t == "null":
            return '"null"'
        if t == "array" or "items" in sch:
            its = sch.get("items") or {}
            it = self.node(its, hint + "-item")
            itn = it if re.fullmatch(r"[a-z0-9-]+", it) else self._new(hint + "-item", it)
            mn = sch.get("minItems") if isinstance(sch.get("minItems"), int) else 0
            mx = sch.get("maxItems") if isinstance(sch.get("maxItems"), int) else None
            lo = max(0, mn - 1)
            if mx is not None and mx < 1:
                return self._new(hint + "-arr", '"[" "]"')
            if mx is not None and mx <= self.MAX_BOUNDED_ITEMS:
                rep = f'("," {itn}){{{lo},{mx - 1}}}'
            else:
                rep = f'("," {itn}){{{lo},}}' if lo else f'("," {itn})*'
            inner = f"{itn} {rep}"
            return self._new(hint + "-arr", f'"[" {inner} "]"' if mn >= 1 else f'"[" ({inner})? "]"')
        props = sch.get("properties")
        if t == "object" or isinstance(props, dict):
            if not isinstance(props, dict) or not props:
                return "anyobj"
            req = set(sch.get("required") or [])
            keys = list(props)
            pv = {k: self.node(props[k], f"{hint}-{k}") for k in keys}
            rest, first = {len(keys): None}, {len(keys): None}
            if sch.get("additionalProperties") is True:        # known fields first, then any others
                rest[len(keys)] = self._new(f"{hint}-x", '("," anypair)*')
                first[len(keys)] = self._new(f"{hint}-x", '(anypair ("," anypair)*)?')
            for i in range(len(keys) - 1, -1, -1):
                k = keys[i]
                item = f"{self.keylit(k)} {pv[k]}"
                rn = rest[i + 1]
                if k in req:
                    rest[i] = self._new(f"{hint}-r", f'"," {item}' + (f" {rn}" if rn else ""))
                else:
                    rest[i] = self._new(f"{hint}-r", f'("," {item})?' + (f" {rn}" if rn else ""))
                fn = first[i + 1]
                if k in req:
                    first[i] = self._new(f"{hint}-f", item + (f" {rn}" if rn else ""))
                else:
                    alt = item + (f" {rn}" if rn else "")
                    first[i] = self._new(f"{hint}-f", f"{alt} | {fn}" if fn else f"({alt})?")
            return self._new(hint + "-obj", f'"{{" {first[0]} "}}"')
        return "anyval"

    def grammar(self):
        return "\n".join(f"{k} ::= {v}" for k, v in [("root", self.rules["root"])] +
                         [(k, v) for k, v in self.rules.items() if k != "root"])

    def dumps(self, value, schema):
        """Write a value the way this grammar expects it (the encoder twin of `loads`) - for tests and for
        counting what an answer costs in each form."""
        if self.mode == "compact":
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

        def go(v, sch):
            sch = sch if isinstance(sch, dict) else {}
            for k in ("anyOf", "oneOf"):
                if isinstance(sch.get(k), list):
                    non = [b for b in sch[k] if isinstance(b, dict) and b.get("type") != "null"]
                    sch = non[0] if len(non) == 1 else {}
            if isinstance(v, dict):
                props = sch.get("properties") or {}
                return "{" + ",".join((k if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) else json.dumps(k)) + ":"
                                      + go(x, props.get(k)) for k, x in v.items()) + "}"
            if isinstance(v, list):
                return "[" + ",".join(go(x, sch.get("items")) for x in v) + "]"
            if isinstance(v, str) and ("enum" in sch or "const" in sch) and self.bare_ok(v):
                return v
            return json.dumps(v, ensure_ascii=False)
        return go(value, schema)


def loads(text):
    """Parse JSON or its relaxed form (bare keys and bare fixed values, any spacing) -> Python values."""
    s_ = str(text)
    i = 0
    n = len(s_)

    def ws():
        nonlocal i
        while i < n and s_[i] in " \t\r\n":
            i += 1

    def qstr():
        nonlocal i
        j = i
        i += 1
        while i < n:
            if s_[i] == "\\":
                i += 2
                continue
            if s_[i] == '"':
                i += 1
                return json.loads(s_[j:i])
            i += 1
        raise ValueError("unterminated string")

    def val():
        nonlocal i
        ws()
        if i >= n:
            raise ValueError("unexpected end")
        c = s_[i]
        if c == "{":
            i += 1
            out = {}
            ws()
            if i < n and s_[i] == "}":
                i += 1
                return out
            while True:
                ws()
                if i < n and s_[i] == '"':
                    k = qstr()
                else:
                    j = i
                    while i < n and s_[i] not in ":,}":
                        i += 1
                    k = s_[j:i].strip()
                ws()
                if i >= n or s_[i] != ":":
                    raise ValueError(f"':' expected at {i}")
                i += 1
                out[k] = val()
                ws()
                if i < n and s_[i] == ",":
                    i += 1
                    continue
                if i < n and s_[i] == "}":
                    i += 1
                    return out
                raise ValueError(f"',' or '}}' expected at {i}")
        if c == "[":
            i += 1
            out = []
            ws()
            if i < n and s_[i] == "]":
                i += 1
                return out
            while True:
                out.append(val())
                ws()
                if i < n and s_[i] == ",":
                    i += 1
                    continue
                if i < n and s_[i] == "]":
                    i += 1
                    return out
                raise ValueError(f"',' or ']' expected at {i}")
        if c == '"':
            return qstr()
        j = i
        while i < n and s_[i] not in ",]}\n":
            i += 1
        tok = s_[j:i].strip()
        if tok in ("true", "false"):
            return tok == "true"
        if tok == "null":
            return None
        if re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?", tok):
            return float(tok) if any(ch in tok for ch in ".eE") else int(tok)
        return tok
    v = val()
    ws()
    if i < n:
        raise ValueError(f"extra text at {i}")
    return v


def coerce(v, sch):
    """Values back to the schema's types (a bare 100 in a string field -> '100', '3' in a number -> 3).
    sch must have its $refs inlined."""
    if not isinstance(sch, dict):
        return v
    for k in ("anyOf", "oneOf"):
        if isinstance(sch.get(k), list):
            non = [b for b in sch[k] if isinstance(b, dict) and b.get("type") != "null"]
            return coerce(v, non[0]) if len(non) == 1 and v is not None else v
    t = sch.get("type")
    if t is None and isinstance(sch.get("enum"), list) and sch["enum"] and all(isinstance(e, str) for e in sch["enum"]):
        t = "string"
    if t == "string" and not isinstance(v, str) and v is not None and not isinstance(v, (dict, list)):
        return ("true" if v is True else "false" if v is False else
                str(int(v)) if isinstance(v, float) and v == int(v) else str(v))
    if t in ("number", "integer") and isinstance(v, str):
        try:
            return float(v) if t == "number" else int(float(v))
        except ValueError:
            return v
    if isinstance(v, dict) and isinstance(sch.get("properties"), dict):
        return {k: coerce(x, sch["properties"].get(k, {})) for k, x in v.items()}
    if isinstance(v, list) and isinstance(sch.get("items"), dict):
        return [coerce(x, sch["items"]) for x in v]
    return v


def validate(v, sch, path="$"):
    """A small JSON Schema check -> list of problems (empty = valid). Covers type, enum, const, required,
    properties, items, min/max, minItems/maxItems, minLength/maxLength, anyOf/oneOf. sch: $refs inlined."""
    errs = []
    if not isinstance(sch, dict) or not sch:
        return errs
    for k in ("anyOf", "oneOf"):
        if isinstance(sch.get(k), list) and sch[k]:
            if not any(not validate(v, b, path) for b in sch[k]):
                errs.append(f"{path}: matches none of the allowed forms")
            return errs
    if "const" in sch and v != sch["const"]:
        errs.append(f"{path}: must be {sch['const']!r}")
    if isinstance(sch.get("enum"), list) and v not in sch["enum"]:
        errs.append(f"{path}: {v!r} is not one of {sch['enum']}")
    t = sch.get("type")
    ts = t if isinstance(t, list) else [t] if t else []
    ok = {"string": isinstance(v, str), "integer": isinstance(v, int) and not isinstance(v, bool),
          "number": isinstance(v, (int, float)) and not isinstance(v, bool), "boolean": isinstance(v, bool),
          "null": v is None, "array": isinstance(v, list), "object": isinstance(v, dict)}
    if ts and not any(ok.get(x, True) for x in ts):
        errs.append(f"{path}: expected {'/'.join(ts)}, got {type(v).__name__}")
        return errs
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(sch.get("minimum"), (int, float)) and v < sch["minimum"]:
            errs.append(f"{path}: below {sch['minimum']}")
        if isinstance(sch.get("maximum"), (int, float)) and v > sch["maximum"]:
            errs.append(f"{path}: above {sch['maximum']}")
    if isinstance(v, str):
        if isinstance(sch.get("maxLength"), int) and len(v) > sch["maxLength"]:
            errs.append(f"{path}: longer than {sch['maxLength']}")
        if isinstance(sch.get("minLength"), int) and len(v) < sch["minLength"]:
            errs.append(f"{path}: shorter than {sch['minLength']}")
    if isinstance(v, list):
        if isinstance(sch.get("maxItems"), int) and len(v) > sch["maxItems"]:
            errs.append(f"{path}: more than {sch['maxItems']} items")
        if isinstance(sch.get("minItems"), int) and len(v) < sch["minItems"]:
            errs.append(f"{path}: fewer than {sch['minItems']} items")
        if isinstance(sch.get("items"), dict):
            for i, x in enumerate(v):
                errs += validate(x, sch["items"], f"{path}[{i}]")
    if isinstance(v, dict):
        props = sch.get("properties") or {}
        for k in sch.get("required") or []:
            if k not in v:
                errs.append(f"{path}.{k}: missing")
        for k, x in v.items():
            if k in props:
                errs += validate(x, props[k], f"{path}.{k}")
            elif sch.get("additionalProperties") is False:
                errs.append(f"{path}.{k}: not in the schema")
    return errs


class Runaway(Exception):
    """The model kept repeating the same piece of text."""


def runaway_text(text, min_reps=6, min_span=150):
    """Does the end of text repeat one unit (3..120 chars) at least min_reps times over min_span chars?
    -> the unit, or ''. Call it on a stream every so often and stop the request when it fires."""
    tail = text[-900:]
    n = len(tail)
    if n < min_span:
        return ""
    for p in range(3, 121):
        unit = tail[n - p:]
        k, i = 0, n - p
        while i - p >= 0 and tail[i - p:i] == unit:
            k += 1
            i -= p
        if k + 1 >= min_reps and (k + 1) * p >= min_span:
            return unit
    return ""


# llama.cpp's DRY sampler: a penalty that grows with the length of a repeated run; structural JSON repeats are
# short, so they stay allowed (dry_allowed_length 3). Add to a request body with body.update(DRY).
DRY = {"dry_multiplier": 0.8, "dry_base": 1.75, "dry_allowed_length": 3, "dry_penalty_last_n": 512,
       "repeat_penalty": 1.05, "repeat_last_n": 128}


class Squeezer:
    """One schema, squeezed: the grammar to send, the note for the prompt, and the way back.

        sq = Squeezer(schema_or_pydantic_model, format="compact", short_keys="off", tokenizer=None)
        sq.grammar        GBNF text (send it as the request's `grammar`)
        sq.note           lines to add to the prompt (the format, and the short-key legend if any)
        sq.wire_schema    the schema as the model writes it (short keys applied) - show THIS one in the prompt
        sq.request()      {'grammar': ...} to merge into the request body
        sq.parse(text)    -> validated answer: a pydantic instance if a model was given, else a dict
        sq.decode(text)   -> the dict only (keys expanded, types restored), not validated

    format: 'compact' | 'relaxed' | 'json' (no grammar: use the server's own JSON-schema mode; short keys and
    parse() still work).   short_keys: 'off' | 'auto' | 'all'.
    tokenizer: function(list of strings) -> list of token counts, for short_keys='auto'."""

    def __init__(self, schema, format="compact", short_keys="off", tokenizer=None):
        self.model = schema if not isinstance(schema, (dict, str, os.PathLike)) else None
        self.schema = to_schema(schema)
        self.flat = inline_refs(self.schema)
        self.format = format if format in ("compact", "relaxed") else "json"
        self.codec = None
        if short_keys in ("auto", "all"):
            c = KeyCodec(self.schema, short_keys, tokenizer)
            self.codec = c if c.map else None
        self.wire_schema = self.codec.enc_schema(self.flat) if self.codec else self.flat
        self.squeezer = SchemaSqueezer(self.wire_schema, self.format) if self.format != "json" else None
        self.grammar = self.squeezer.grammar() if self.squeezer else None
        self.note = "\n".join(x for x in ((self.codec.legend() if self.codec else ""),
                                          (SQUEEZE_NOTE[self.format] if self.squeezer else "")) if x)

    @property
    def keys(self):
        return dict(self.codec.map) if self.codec else {}

    def request(self):
        if self.grammar:
            return {"grammar": self.grammar}
        return {"response_format": {"type": "json_schema",
                                    "json_schema": {"name": "answer", "schema": self.wire_schema, "strict": True}}}

    def encode(self, data):
        """An answer (ordinary keys) -> the text the model would write in this form."""
        d = self.codec.enc(data) if self.codec else data
        if self.squeezer:
            return self.squeezer.dumps(d, self.wire_schema)
        return json.dumps(d, ensure_ascii=False, indent=2)

    def decode(self, text):
        v = loads(text)
        if self.codec:
            v = self.codec.dec(v)
        return coerce(v, self.flat)

    def parse(self, text):
        v = self.decode(text)
        if self.model is not None:
            fn = getattr(self.model, "model_validate", None) or getattr(self.model, "parse_obj")
            return fn(v)
        errs = validate(v, self.flat)
        if errs:
            raise ValueError("; ".join(errs[:6]))
        return v


# =====================================================================================================================
# BENCHMARK
# =====================================================================================================================
def _obj(props, required=None, **kw):
    return dict({"type": "object", "properties": props, "required": list(required or props)}, **kw)


def _arr(items, **kw):
    return dict({"type": "array", "items": items}, **kw)


def _s(desc="", **kw):
    return dict({"type": "string"}, **({"description": desc} if desc else {}), **kw)


def _enum(*vals, desc=""):
    return dict({"type": "string", "enum": list(vals)}, **({"description": desc} if desc else {}))


BUILTIN_TASKS = [
    {"name": "classify", "about": "tiny flat answer (little to squeeze)",
     "instruction": "Classify this support message.",
     "input": ("Hi, I was charged twice for my subscription this month and I'd like one of the charges refunded. "
               "I've been a customer for three years and this is the first problem I've had."),
     "schema": _obj({"category": _enum("billing", "technical", "account", "shipping", "other"),
                     "sentiment": _enum("positive", "neutral", "negative"),
                     "urgency": {"type": "integer", "minimum": 1, "maximum": 5},
                     "needs_human": {"type": "boolean"}})},
    {"name": "contact", "about": "flat extraction with enums",
     "instruction": "Extract the sender's contact details and what they want.",
     "input": ("From: Dana Whitfield <dana.whitfield@northlake-labs.example>\nSubject: Quote for 40 seats\n\n"
               "Hello, I'm the operations lead at Northlake Labs. We're a team of about 40 and want pricing for "
               "the annual plan before our budget review on the 14th. Could someone call me on 555-0142 "
               "tomorrow afternoon? Thanks, Dana"),
     "schema": _obj({"full_name": _s(), "email_address": _s(), "phone_number": _s(), "company_name": _s(),
                     "job_title": _s(maxLength=60),
                     "request_type": _enum("quote", "support", "complaint", "partnership", "other"),
                     "team_size": {"type": "integer", "minimum": 0},
                     "wants_callback": {"type": "boolean"},
                     "deadline_mentioned": _s("as written in the message, or an empty string", maxLength=60)})},
    {"name": "review", "about": "lists of short strings plus a list of small objects",
     "instruction": "Analyze this product review.",
     "input": ("I've had the Trailmark 2 backpack for two months of daily commuting and one weekend hike. The "
               "padding on the straps is excellent and the laptop sleeve fits my 16-inch machine with room to "
               "spare. The side pockets are too shallow, though - my water bottle fell out twice - and the "
               "zipper on the top pocket already catches. For the price I expected better hardware. Still, "
               "it's the most comfortable pack I've owned and I'd buy it again if they fixed the zippers."),
     "schema": _obj({"product_name": _s(maxLength=60),
                     "overall_sentiment": _enum("positive", "neutral", "negative", "mixed"),
                     "star_rating": {"type": "integer", "minimum": 1, "maximum": 5},
                     "pros": _arr(_s(maxLength=80), maxItems=5), "cons": _arr(_s(maxLength=80), maxItems=5),
                     "aspects": _arr(_obj({"aspect_name": _enum("comfort", "capacity", "durability", "price", "design"),
                                           "aspect_sentiment": _enum("positive", "neutral", "negative"),
                                           "evidence_quote": _s(maxLength=120)}), maxItems=6),
                     "would_recommend": {"type": "boolean"},
                     "one_line_summary": _s(maxLength=160)})},
    {"name": "recipe", "about": "nested lists of objects (keys repeat in every item)",
     "instruction": "Turn this recipe into structured data.",
     "input": ("Weeknight tomato soup (serves 4, about 35 minutes). Warm 2 tablespoons of olive oil in a pot and "
               "soften 1 chopped onion with 2 cloves of garlic for 5 minutes. Add 800 grams of canned tomatoes, "
               "500 millilitres of vegetable stock and 1 teaspoon of sugar; simmer for 20 minutes. Blend until "
               "smooth, stir in 100 millilitres of cream if you like, and season with salt and pepper. Serve "
               "with bread."),
     "schema": _obj({"recipe_title": _s(maxLength=80), "servings": {"type": "integer", "minimum": 1},
                     "total_minutes": {"type": "integer", "minimum": 0},
                     "difficulty_level": _enum("easy", "medium", "hard"),
                     "ingredients": _arr(_obj({"ingredient_name": _s(maxLength=40),
                                               "quantity": {"type": "number", "minimum": 0},
                                               "measurement_unit": _enum("gram", "millilitre", "teaspoon", "tablespoon",
                                                                         "piece", "clove", "pinch"),
                                               "is_optional": {"type": "boolean"}}), maxItems=16),
                     "steps": _arr(_obj({"step_number": {"type": "integer", "minimum": 1},
                                         "instruction_text": _s(maxLength=160),
                                         "duration_minutes": {"type": "integer", "minimum": 0}}), maxItems=10),
                     "dietary_tags": _arr(_enum("vegetarian", "vegan", "gluten_free", "dairy_free", "nut_free"),
                                          maxItems=5)})},
    {"name": "meeting", "about": "long snake_case keys repeated across a list",
     "instruction": "Extract the decisions and action items from these meeting notes.",
     "input": ("Notes, product sync. We agreed to ship the export feature in the March release and to drop the "
               "legacy importer. Priya will write the migration guide by Friday; it depends on Tom finishing "
               "the API changes, which he estimates at 12 hours and wants done by Wednesday. Lena takes the "
               "pricing page update, low priority, about 3 hours, no date yet. Marcus must renew the signing "
               "certificate before the 28th - urgent, roughly 1 hour. Next sync is on the 21st."),
     "schema": _obj({"decisions_made": _arr(_s(maxLength=120), maxItems=6),
                     "action_items": _arr(_obj({
                         "item_number": {"type": "integer", "minimum": 1},
                         "owner_name": _s(maxLength=40), "task_description": _s(maxLength=120),
                         "due_date_text": _s("as written, or an empty string", maxLength=40),
                         "priority_level": _enum("low", "normal", "high", "urgent"),
                         "estimated_hours": {"type": "number", "minimum": 0},
                         "depends_on_item_numbers": _arr({"type": "integer", "minimum": 1}, maxItems=4)}), maxItems=8),
                     "next_meeting_date_text": _s(maxLength=40)})},
    {"name": "scene", "about": "deep nesting: objects inside lists inside objects",
     "instruction": "Describe the state of this scene as structured data.",
     "input": ("The lighthouse keeper, Maren, stood in the lamp room holding a brass lantern and a coil of rope; "
               "her oilskin coat was soaked. Below, on the stairs, the boy Tobias waited with an empty bucket, "
               "shivering and frightened. A storm was coming in from the north, the lamp was unlit, and the "
               "only ways out were the stairs down and the gallery door."),
     "schema": _obj({"location": _obj({"place_name": _s(maxLength=60),
                                       "weather_condition": _enum("clear", "rain", "storm", "fog", "snow"),
                                       "available_exits": _arr(_s(maxLength=40), maxItems=6)}),
                     "characters": _arr(_obj({
                         "character_name": _s(maxLength=40), "role_description": _s(maxLength=60),
                         "emotional_state": _enum("calm", "afraid", "angry", "determined", "sad", "curious"),
                         "held_items": _arr(_obj({"item_name": _s(maxLength=40),
                                                  "item_condition": _enum("good", "worn", "wet", "empty", "broken")}),
                                            maxItems=5)}), maxItems=5),
                     "open_problems": _arr(_s(maxLength=100), maxItems=4)})},
]

CONDITIONS = {   # name: (format, short_keys, dry, what it is)
    "free":              ("free", "off", False, "control - no structured generation: the schema is only in the prompt"),
    "json_schema":       ("json", "off", False, "control - the server's ordinary JSON-schema mode"),
    "compact":           ("compact", "off", False, "one-line JSON held to a grammar"),
    "compact+short":     ("compact", "auto", False, "compact, long keys shortened"),
    "relaxed":           ("relaxed", "off", False, "compact, no quotes around keys and fixed values"),
    "relaxed+short":     ("relaxed", "auto", False, "relaxed, long keys shortened"),
    "compact+allshort":  ("compact", "all", False, "compact, every key of 3+ letters shortened"),
    "compact+dry":       ("compact", "off", True, "compact with the DRY sampler"),
}
DEFAULT_CONDITIONS = ["free", "json_schema", "compact", "compact+short", "relaxed+short"]
CONTROLS = ("json_schema", "free")
SYSTEM = "You turn text into structured data. Answer with one JSON object that follows the schema. No commentary."


def _http(url, body=None, timeout=30, key=None):
    hd = {"Content-Type": "application/json"}
    if key:
        hd["Authorization"] = "Bearer " + key
    rq = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers=hd)
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


class Server:
    """An OpenAI-compatible chat server with GBNF grammar support (llama.cpp's llama-server; llama-cpp-python's
    server also works). Finds out what it can do, and measures every call."""

    def __init__(self, url, key=None, model=None, thinking=False, timeout=600):
        self.url = url.rstrip("/")
        self.url = self.url[:-3] if self.url.endswith("/v1") else self.url
        self.key, self.model, self.thinking, self.timeout = key, model, thinking, timeout
        self.kind, self.proc, self.info = "openai-compatible", None, {}
        self.tok_path, self.schema_style, self.tok_cache = None, None, {}
        self.fresh, self.nonce = True, 0

    # -- start / stop a llama-server of our own
    @classmethod
    def launch(cls, exe, model, ctx=8192, ngl=99, extra="", log=None, **kw):
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            port = so.getsockname()[1]
        cmd = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx), "-ngl", str(ngl)] \
            + shlex.split(extra, posix=(os.name != "nt"))
        print(f"Starting llama-server on port {port} ...", flush=True)
        sink = subprocess.DEVNULL
        if log:
            sink = open(log, "a", encoding="utf-8")
            sink.write("\n$ llama-server " + " ".join(cmd[3:]) + "\n")
            sink.flush()
        proc = subprocess.Popen(cmd, stdout=sink, stderr=subprocess.STDOUT if log else subprocess.DEVNULL)
        srv = cls(f"http://127.0.0.1:{port}", **kw)
        srv.proc = proc
        t0 = time.time()
        while time.time() - t0 < 600:
            if proc.poll() is not None:
                raise SystemExit("llama-server exited while starting - check the model path and its options "
                                 "(run the same command by hand to see its output)")
            for path in ("/health", "/v1/models"):             # /health: 503 while the model loads, 200 when ready
                try:
                    with urllib.request.urlopen(srv.url + path, timeout=2) as r:
                        if r.status == 200:
                            print(f"  ready in {time.time() - t0:.0f} s", flush=True)
                            return srv
                except urllib.error.HTTPError as e:
                    if e.code == 503:
                        break                                  # loading: don't fall through to /v1/models
                except Exception:
                    break
            time.sleep(1)
        proc.terminate()
        raise SystemExit("llama-server did not become ready within 10 minutes")

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(15)
            except Exception:
                self.proc.kill()

    # -- what is this server?
    def probe(self):
        try:
            m = _http(self.url + "/v1/models", timeout=10, key=self.key)
        except Exception as e:
            raise SystemExit(f"No answer from {self.url}/v1/models ({type(e).__name__}: {e}).\n"
                             "Start llama-server first (or pass --llama-server and --model to have it started).")
        ids = [x.get("id") for x in (m or {}).get("data") or [] if x.get("id")]
        self.model = self.model or (ids[0] if ids else "default")
        try:
            p = _http(self.url + "/props", timeout=5, key=self.key)
            if isinstance(p, dict) and ("default_generation_settings" in p or "chat_template" in p):
                self.kind = "llama.cpp"
                self.info["n_ctx"] = (p.get("default_generation_settings") or {}).get("n_ctx")
                self.info["build"] = p.get("build_info")
        except Exception:
            pass
        for path, body, pick in (("/tokenize", {"content": "hello world"}, lambda j: j.get("tokens")),
                                 ("/extras/tokenize", {"input": "hello world", "model": self.model},
                                  lambda j: j.get("tokens"))):
            try:
                if isinstance(pick(_http(self.url + path, body, 10, self.key)), list):
                    self.tok_path = path
                    break
            except Exception:
                continue
        g = self.call([{"role": "user", "content": "Say yes or no."}], {"grammar": 'root ::= "yes" | "no"'}, 8)
        if g["error"] or g["text"].strip() not in ("yes", "no"):
            raise SystemExit("This server did not honour a GBNF `grammar` in the request, which the squeezed forms "
                             f"need ({g['error'] or 'it answered: ' + g['text'][:60]!r}). Use llama.cpp's llama-server.")
        probe_schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
        for style in ("json_schema", "json_object+schema"):
            r = self.call([{"role": "user", "content": 'Answer {"ok": true} as JSON.'}],
                          self.schema_request(probe_schema, style), 24)
            try:
                if not r["error"] and isinstance(json.loads(r["text"]), dict):
                    self.schema_style = style
                    break
            except ValueError:
                continue
        return self

    def schema_request(self, schema, style=None):
        style = style or self.schema_style
        if style == "json_object+schema":
            return {"response_format": {"type": "json_object", "schema": schema}}
        return {"response_format": {"type": "json_schema",
                                    "json_schema": {"name": "answer", "schema": schema, "strict": True}}}

    def count(self, texts):
        """Token counts with the loaded model's own tokenizer (None if the server has no tokenize route)."""
        if not self.tok_path:
            return None
        out = []
        for t in texts:
            if t not in self.tok_cache:
                body = {"content": t} if self.tok_path == "/tokenize" else {"input": t, "model": self.model}
                self.tok_cache[t] = len(_http(self.url + self.tok_path, body, 30, self.key).get("tokens") or [])
            out.append(self.tok_cache[t])
        return out

    # -- one measured call (streamed, so reading and writing can be told apart on any server)
    def call(self, messages, extra=None, max_tokens=1024, temperature=0.0, seed=None):
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                "stream": True, "stream_options": {"include_usage": True}}
        if seed is not None:
            body["seed"] = seed
        if self.kind == "llama.cpp":
            body["cache_prompt"] = False                       # every call reads its whole prompt
            if not self.thinking:
                body["chat_template_kwargs"] = {"enable_thinking": False}
        elif self.fresh and messages:                          # no switch for the prompt cache here: a different first
            self.nonce += 1                                    #   line per call makes the server read it all again
            tag = f"[request {os.getpid() % 1000}-{self.nonce}-{int(time.time() * 1000) % 100000}]\n"
            messages = [dict(messages[0], content=tag + str(messages[0].get("content") or ""))] + list(messages[1:])
            body["messages"] = messages
        body.update(extra or {})
        hd = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.key:
            hd["Authorization"] = "Bearer " + self.key
        out = {"text": "", "error": None, "pieces": 0, "usage": {}, "timings": {}, "finish": None}
        t0 = time.perf_counter()
        t_first = None
        try:
            rq = urllib.request.Request(self.url + "/v1/chat/completions", data=json.dumps(body).encode(), headers=hd)
            with urllib.request.urlopen(rq, timeout=self.timeout) as r:
                for raw in r:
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
                        out["error"] = str(j["error"])[:300]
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
                            out["pieces"] += 1
                        if ch.get("finish_reason"):
                            out["finish"] = ch["finish_reason"]
        except urllib.error.HTTPError as e:
            out["error"] = f"HTTP {e.code}: {e.read()[:300].decode('utf-8', 'replace')}"
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
        t1 = time.perf_counter()
        tm, us = out["timings"], out["usage"]
        out["total_s"] = t1 - t0
        ttft = (t_first - t0) if t_first else out["total_s"]
        out["read_s"] = tm["prompt_ms"] / 1000 if tm.get("prompt_ms") is not None else ttft
        out["write_s"] = tm["predicted_ms"] / 1000 if tm.get("predicted_ms") is not None else max(0.0, out["total_s"] - ttft)
        out["out_tokens"] = tm.get("predicted_n") or us.get("completion_tokens") or out["pieces"]
        out["prompt_tokens"] = tm.get("prompt_n") or us.get("prompt_tokens")
        out["timing_source"] = "server" if tm.get("predicted_ms") is not None else "client (first token / last token)"
        return out


# ---------------------------------------------------------------------------------------------------------------------
# finding llama-server and the models on this machine; the saved defaults (~/.squeezer/config.json)
CONFIG_DIR = os.environ.get("SQUEEZER_HOME") or os.path.join(os.path.expanduser("~"), ".squeezer")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")


def load_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)


def _exe_in(path):
    """A llama-server executable from a file or folder path, or None."""
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    if path and os.path.isdir(path):
        path = os.path.join(path, name)
    return path if path and os.path.isfile(path) else None


def find_llama_server(cfg=None, explicit=None):
    """-> (path, where it was found) or (None, None). Order: the given path, the saved one, $LLAMA_SERVER /
    $LLAMA_CPP_DIR, PATH, then the usual install and build folders."""
    cfg = cfg or {}
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    for path, why in ((explicit, "given"), (cfg.get("llama_server"), "saved default"),
                      (os.environ.get("LLAMA_SERVER"), "$LLAMA_SERVER"), (os.environ.get("LLAMA_CPP_DIR"), "$LLAMA_CPP_DIR")):
        e = _exe_in(os.path.expanduser(path)) if path else None
        if e:
            return e, why
        if path and why == "given":
            raise SystemExit(f"No llama-server at {path}")
    e = shutil.which("llama-server")
    if e:
        return e, "PATH"
    home, here = os.path.expanduser("~"), os.getcwd()
    pats = []
    pats += [os.path.join(INSTALL_DIR, "*", name), os.path.join(INSTALL_DIR, "*", "*", name), os.path.join(INSTALL_DIR, "*", "*", "*", name)]
    for base in (here, os.path.dirname(os.path.abspath(__file__)), home):
        pats += [os.path.join(base, name), os.path.join(base, "llama*", name), os.path.join(base, "llama*", "bin", name),
                 os.path.join(base, "llama*", "build", "bin", name), os.path.join(base, "llama*", "build", "bin", "Release", name),
                 os.path.join(base, "*", "llama*", "build", "bin", name), os.path.join(base, "*", "llama*", "build", "bin", "Release", name),
                 os.path.join(base, "*", "llama*", name)]
    if os.name == "nt":
        la, pf = os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", r"C:\Program Files")
        pats += [os.path.join(la, "Microsoft", "WinGet", "Packages", "*llama*", name),
                 os.path.join(la, "Microsoft", "WinGet", "Packages", "*llama*", "*", name),
                 os.path.join(la, "Microsoft", "WinGet", "Links", name),
                 os.path.join(la, "Programs", "llama*", name), os.path.join(pf, "llama*", name), os.path.join(pf, "llama*", "bin", name)]
        for d in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            root = d + ":\\"
            if os.path.isdir(root):
                pats += [os.path.join(root, "llama*", name), os.path.join(root, "llama*", "*", name),
                         os.path.join(root, "llama*", "build", "bin", "Release", name),
                         os.path.join(root, "*", "llama*", name), os.path.join(root, "*", "llama*", "build", "bin", "Release", name)]
    else:
        pats += [os.path.join(d, name) for d in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", os.path.join(home, ".local", "bin"),
                                                  "/opt/llama.cpp/bin", "/opt/llama.cpp/build/bin")]
    hits = []
    for pat in pats:
        try:
            hits += [h for h in glob.glob(pat) if os.path.isfile(h)]
        except OSError:
            pass
    if hits:
        best = max(set(hits), key=os.path.getmtime)               # several builds: the newest
        return best, "found on this machine"
    return None, None


def model_dirs(cfg=None):
    home = os.path.expanduser("~")
    la = os.environ.get("LOCALAPPDATA", "")
    out = list((cfg or {}).get("model_dirs") or [])
    for v in ("LLAMA_MODELS", "LLAMA_CACHE", "HF_HUB_CACHE"):
        if os.environ.get(v):
            out.append(os.environ[v])
    out += [os.path.join(os.getcwd(), "models"), os.getcwd(), os.path.join(home, "models"), os.path.join(home, "llama.cpp", "models"),
            os.path.join(home, ".cache", "llama.cpp"), os.path.join(home, "Library", "Caches", "llama.cpp"),
            os.path.join(la, "llama.cpp") if la else "", os.path.join(home, ".cache", "huggingface", "hub"),
            os.path.join(home, ".lmstudio", "models"), os.path.join(home, ".cache", "lm-studio", "models")]
    seen, res = set(), []
    for d in out:
        d = os.path.abspath(os.path.expanduser(d)) if d else ""
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            res.append(d)
    return res


def find_models(cfg=None):
    """The models llama-server could load: .gguf files in the usual folders (and the saved ones), plus the
    models Ollama has pulled. -> [{name, path, size, source}], biggest last. Projector (mmproj) files and the
    later parts of split files are left out."""
    found = {}

    def add(path, name, source):
        try:
            real = os.path.realpath(path)
            size = os.path.getsize(real)
        except OSError:
            return
        if size < 20 * 2 ** 20 or real in found:
            return
        found[real] = {"name": name, "path": path, "size": size, "source": source}
    for root in model_dirs(cfg):
        base_depth = root.rstrip(os.sep).count(os.sep)
        for dp, dns, fns in os.walk(root, followlinks=True):
            if dp.count(os.sep) - base_depth >= 6:
                dns[:] = []
            dns[:] = [d for d in dns if d not in ("node_modules", ".git", "__pycache__", "blobs")]
            for fn in fns:
                low = fn.lower()
                if not low.endswith(".gguf") or "mmproj" in low:
                    continue
                m = re.search(r"-(\d{5})-of-\d{5}\.gguf$", low)
                if m and m.group(1) != "00001":
                    continue
                add(os.path.join(dp, fn), fn[:-5], root)
    for oroot in (os.environ.get("OLLAMA_MODELS"), os.path.join(os.path.expanduser("~"), ".ollama", "models")):
        man = os.path.join(oroot, "manifests") if oroot else ""
        if not man or not os.path.isdir(man):
            continue
        for dp, _dns, fns in os.walk(man):
            for fn in fns:
                try:
                    with open(os.path.join(dp, fn), encoding="utf-8") as f:
                        layers = json.load(f).get("layers") or []
                except (OSError, ValueError):
                    continue
                for ly in layers:
                    if str(ly.get("mediaType", "")).endswith("image.model") and ly.get("digest"):
                        blob = os.path.join(oroot, "blobs", str(ly["digest"]).replace(":", "-"))
                        add(blob, f"{os.path.basename(dp)}:{fn}", "ollama")
    return sorted(found.values(), key=lambda m: (m["size"], m["name"]))


def show_models(models, default=None):
    if not models:
        print("  (none found)")
    for i, m in enumerate(models):
        star = "*" if default and os.path.realpath(m["path"]) == os.path.realpath(default) else " "
        print(f" {star}{i + 1:>3}  {m['name'][:58]:<58} {m['size'] / 2 ** 30:6.1f} GB  {m['source'] if m['source'] == 'ollama' else os.path.dirname(m['path'])}")


def resolve_model(spec, models):
    """A model from: a file path, its number in the list, its name, or a part of its name (if only one matches)."""
    p = os.path.expanduser(spec)
    if os.path.isfile(p):
        return p
    if spec.isdigit() and 1 <= int(spec) <= len(models):
        return models[int(spec) - 1]["path"]
    low = spec.lower()
    hits = [m for m in models if m["name"].lower() == low] or [m for m in models if low in m["name"].lower()]
    if len(hits) == 1:
        return hits[0]["path"]
    if not hits:
        raise SystemExit(f"No model matches {spec!r}. See: python squeezer.py models")
    raise SystemExit(f"{spec!r} matches {len(hits)} models - be more specific:\n  " + "\n  ".join(m["name"] for m in hits[:12]))


def pick_model(models, cfg, why="Models on this machine"):
    """Show the list and ask. The choice is saved as the default."""
    if not models:
        raise SystemExit("No .gguf models found. Give one with --model FILE.gguf, or add a folder:\n"
                         "  python squeezer.py models --dir FOLDER")
    if not sys.stdin.isatty():
        print(why + ":")
        show_models(models, cfg.get("model"))
        raise SystemExit("\nNo default model is saved and this isn't an interactive terminal. Choose one with:\n"
                         "  python squeezer.py models --set NAME_OR_NUMBER      (or pass --model to bench)")
    print(why + ":")
    show_models(models, cfg.get("model"))
    while True:
        a = input(f"Which one? [1-{len(models)}, or part of a name; Enter = {len(models)}] ").strip() or str(len(models))
        try:
            path = resolve_model(a, models)
            break
        except SystemExit as e:
            print(" ", str(e).split("\n")[0])
    cfg["model"] = path
    save_config(cfg)
    print(f"Saved as the default model ({CONFIG_FILE}).")
    return path


def default_model(cfg, models=None):
    """The saved default if its file is still there, else None."""
    m = cfg.get("model")
    return m if m and os.path.isfile(m) else None


def server_answers(url):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/v1/models", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def cmd_models(args):
    cfg = load_config()
    if args.dir:
        d = os.path.abspath(os.path.expanduser(args.dir))
        if not os.path.isdir(d):
            raise SystemExit(f"Not a folder: {d}")
        cfg["model_dirs"] = sorted(set((cfg.get("model_dirs") or []) + [d]))
        save_config(cfg)
        print(f"Added {d} to the folders searched for models.")
    models = find_models(cfg)
    if args.set:
        cfg["model"] = resolve_model(args.set, models)
        save_config(cfg)
        print(f"Default model: {cfg['model']}")
        return
    if args.pick:
        pick_model(models, cfg)
        return
    print("Models on this machine (* = default):")
    show_models(models, default_model(cfg))
    print("\nSet the default:  python squeezer.py models --set NAME_OR_NUMBER   |   choose from the list:  --pick"
          "\nSearch another folder too:  python squeezer.py models --dir FOLDER")


def cmd_config(args):
    cfg = load_config()
    changed = False
    if args.llama_server:
        e = _exe_in(os.path.expanduser(args.llama_server))
        if not e:
            raise SystemExit(f"No llama-server at {args.llama_server}")
        cfg["llama_server"], changed = e, True
    if args.model:
        cfg["model"], changed = resolve_model(args.model, find_models(cfg)), True
    if args.reset:
        cfg, changed = {}, True
    if changed:
        save_config(cfg)
    exe, why = find_llama_server(cfg)
    print(f"Config file:   {CONFIG_FILE}")
    print(f"llama-server:  {exe or 'not found'}" + (f"  ({why})" if exe else "  - set it: python squeezer.py config --llama-server PATH"))
    print(f"Default model: {default_model(cfg) or ('(saved file is gone: ' + cfg['model'] + ')' if cfg.get('model') else 'none yet - you are asked on the first bench run')}")
    print("Model folders: " + "; ".join(model_dirs(cfg)))



# ---------------------------------------------------------------------------------------------------------------------
# installing llama.cpp: there is no one place it lives (winget, Homebrew, an unpacked release zip or a source build
# all put it somewhere else), so when none is found squeezer can fetch the official release build into its own folder
LLAMA_REPO = "ggml-org/llama.cpp"
INSTALL_DIR = os.path.join(CONFIG_DIR, "llama.cpp")


def _get(url, timeout=60):
    rq = urllib.request.Request(url, headers={"User-Agent": "squeezer/" + __version__, "Accept": "application/vnd.github+json, text/html"})
    return urllib.request.urlopen(rq, timeout=timeout)


def _release(tag=None):
    """(tag, {asset name: url}) of one release: the newest (tag None) or a given one. GitHub API, else the web page."""
    try:
        with _get(f"https://api.github.com/repos/{LLAMA_REPO}/releases/" + (f"tags/{tag}" if tag else "latest")) as r:
            j = json.loads(r.read())
        assets = {a["name"]: a["browser_download_url"] for a in j.get("assets") or []}
        if j.get("tag_name") and assets:
            return j["tag_name"], assets
    except Exception:
        pass
    if not tag:
        with _get(f"https://github.com/{LLAMA_REPO}/releases/latest") as r:      # redirects to .../releases/tag/<tag>
            tag = r.geturl().rstrip("/").rsplit("/", 1)[-1]
    with _get(f"https://github.com/{LLAMA_REPO}/releases/expanded_assets/{tag}") as r:
        page = r.read().decode("utf-8", "replace")
    links = re.findall(r'href="(/' + re.escape(LLAMA_REPO) + r'/releases/download/[^"]+)"', page)
    return tag, {u.rsplit("/", 1)[-1]: "https://github.com" + u for u in links}


def latest_release():
    """-> (tag, {asset name: download url}) of the newest llama.cpp release that has ready-made builds. The
    numbered release (v0.x) only carries a pointer (nightly-tag.txt) to the build release (bNNNN) with the files."""
    has_builds = lambda a: any("-bin-" in n for n in a)
    tag, assets = _release()
    if has_builds(assets):
        return tag, assets
    if "nightly-tag.txt" in assets:
        with _get(assets["nightly-tag.txt"]) as r:
            ptr = r.read().decode("utf-8", "replace").strip().split()[0]
        tag, assets = _release(ptr)
        if has_builds(assets):
            return tag, assets
    with _get(f"https://api.github.com/repos/{LLAMA_REPO}/releases?per_page=15") as r:      # last resort: look back
        for rel in json.loads(r.read()):
            assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets") or []}
            if has_builds(assets):
                return rel["tag_name"], assets
    raise RuntimeError("no release with ready-made builds found")


def gpu_cuda_version():
    """The CUDA version the installed NVIDIA driver supports (e.g. 12.8), or None without an NVIDIA GPU."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe], capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return None
    m = re.search(r"CUDA Version:\s*([\d.]+)", out)
    return float(m.group(1)) if m else 0.0


def pick_assets(names, backend="auto", system=None, machine=None, cuda=None):
    """Which release files fit this machine -> (backend used, [file names], note). backend: auto | cuda | vulkan | cpu.
    cuda: the CUDA version the NVIDIA driver supports (None = no NVIDIA GPU)."""
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    arch = "arm64" if ("arm" in machine or "aarch64" in machine) else "x64"
    osn = {"windows": "win", "darwin": "macos"}.get(system, "ubuntu")
    arc = r"\.(zip|tar\.gz|tgz)$"

    def first(*pats):
        for pat in pats:
            hit = sorted(n for n in names if re.search(pat + arc, n))
            if hit:
                return hit[0]
        return None
    if osn == "macos":
        f = first(rf"bin-macos-{arch}")
        return ("metal", [f], "") if f else (None, [], f"no macOS {arch} build in this release")
    note = ""
    if backend == "cuda" or (backend == "auto" and cuda is not None):
        vers = {}
        for n in names:
            m = re.search(rf"^llama-.*bin-{osn}-cuda-([\d.]+)-{arch}{arc}", n)
            if m:
                vers[float(m.group(1))] = (n, m.group(1))
        if vers:
            ok = [v for v in vers if not cuda or v <= cuda + 1e-6]             # the newest the driver supports
            main, vs = vers[max(ok) if ok else min(vers)]
            rt = next((n for n in names if re.search(rf"^cudart-.*{osn}-cuda-{re.escape(vs)}-{arch}{arc}", n)), None)
            return "cuda", [main] + ([rt] if rt else []), (
                "" if ok else f"your driver reports CUDA {cuda:g}; the oldest build is for {vs} - update the NVIDIA "
                              "driver if it doesn't start")
        note = "no CUDA build for this machine in this release; "
    if backend in ("vulkan", "cuda") or (backend == "auto" and (cuda is not None or osn == "win" or shutil.which("vulkaninfo"))):
        f = first(rf"bin-{osn}-vulkan-{arch}")
        if f:
            return "vulkan", [f], note + "Vulkan build (GPU through the graphics driver"             + (")" if osn == "win" else "; needs the Vulkan loader, libvulkan1)")
    f = first(rf"bin-{osn}-cpu-{arch}", rf"bin-{osn}-{arch}")
    return ("cpu", [f], note + "CPU build") if f else (None, [], f"no {system} {arch} build in this release")


def _download(url, dest):
    with _get(url, timeout=120) as r, open(dest + ".part", "wb") as f:
        total, done, last = int(r.headers.get("Content-Length") or 0), 0, 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if time.time() - last > 1:
                last = time.time()
                print(f"\r  {os.path.basename(dest)}: {done >> 20} MB" + (f" of {total >> 20} MB" if total else ""), end="", flush=True)
    os.replace(dest + ".part", dest)
    print(f"\r  {os.path.basename(dest)}: {done >> 20} MB - done" + " " * 20, flush=True)


def _extract(archive, dest):
    root = os.path.realpath(dest)
    if archive.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if not os.path.realpath(os.path.join(dest, n)).startswith(root):
                    raise RuntimeError("unsafe path in the archive")
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                if not os.path.realpath(os.path.join(dest, m.name)).startswith(root):
                    raise RuntimeError("unsafe path in the archive")
            t.extractall(dest)


def install_llama(cfg, backend="auto"):
    """Download llama.cpp's newest official release build for this machine into ~/.squeezer/llama.cpp/<tag> and
    remember its llama-server. -> its path."""
    print("Looking up the newest llama.cpp release ...", flush=True)
    try:
        tag, assets = latest_release()
    except Exception as e:
        raise SystemExit(f"Couldn't reach GitHub ({type(e).__name__}: {e}). Install llama.cpp yourself "
                         f"(https://github.com/{LLAMA_REPO}/releases) and run: python squeezer.py config --llama-server PATH")
    used, files, note = pick_assets(list(assets), backend, cuda=gpu_cuda_version())
    files = [f for f in files if f]
    if not files:
        raise SystemExit(f"No ready-made build for this machine ({note}). Build or install llama.cpp yourself and "
                         "run: python squeezer.py config --llama-server PATH")
    dest = os.path.join(INSTALL_DIR, tag)
    os.makedirs(dest, exist_ok=True)
    print(f"llama.cpp {tag}, {used} build" + (f" - {note}" if note else "") + f"\n  into {dest}")
    for fn in files:
        arc = os.path.join(dest, fn)
        _download(assets[fn], arc)
        _extract(arc, dest)
        os.remove(arc)
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    exe = next((os.path.join(dp, name) for dp, _d, fns in os.walk(dest) if name in fns), None)
    if not exe:
        raise SystemExit(f"The download has no {name} in it - see {dest}")
    if os.name != "nt":
        for fn in os.listdir(os.path.dirname(exe)):                    # zip files don't keep the executable bit
            fp = os.path.join(os.path.dirname(exe), fn)
            if os.path.isfile(fp) and not os.path.islink(fp):
                os.chmod(fp, os.stat(fp).st_mode | 0o755)
    cfg["llama_server"] = exe
    save_config(cfg)
    print(f"Installed: {exe}  (saved as the default llama-server)")
    return exe


def offer_install(cfg):
    """No llama-server anywhere: ask whether to fetch it."""
    how = {"Windows": "winget install llama.cpp", "Darwin": "brew install llama.cpp"}.get(platform.system(), "brew install llama.cpp, or a source build")
    msg = ("llama-server wasn't found on this machine (it has no fixed install location, so squeezer looked in "
           "PATH and the usual folders).")
    if not sys.stdin.isatty():
        raise SystemExit(msg + "\n  Download the official build:   python squeezer.py install-llama"
                               "\n  Or point to yours (remembered): python squeezer.py config --llama-server PATH"
                               "\n  Or use a running server:        python squeezer.py bench --server URL")
    print(msg)
    a = input(f"Download the official llama.cpp release build for this machine into {INSTALL_DIR}? [Y/n] ").strip().lower()
    if a in ("", "y", "yes"):
        return install_llama(cfg)
    raise SystemExit(f"Not installed. Other ways: {how}; then run again, or: python squeezer.py config --llama-server PATH")


def cmd_install(args):
    cfg = load_config()
    exe, why = find_llama_server(cfg)
    if exe and not args.force:
        print(f"llama-server is already here: {exe}  ({why}).  Use --force to download the newest release anyway.")
        return
    install_llama(cfg, args.backend)


def free_parse(text):
    """Best effort for the unconstrained control: drop <think> blocks and code fences, take the outermost {...}."""
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object in the answer")
    return json.loads(t[a:b + 1])


def layout_chars(text):
    """Whitespace outside of strings: the newlines, indentation and spaces that only lay the JSON out."""
    n, in_str, esc = 0, False, False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in " \t\r\n":
            n += 1
    return n


def agreement(a, b, sch):
    """How alike two answers are -> (fixed, text), each 0..1 or None. fixed: enum values, booleans, numbers and
    the structure itself (same keys, same list lengths) must match exactly. text: free-text fields by similarity."""
    fixed, text = [], []
    scores = fixed

    def go(x, y, s):
        s = s if isinstance(s, dict) else {}
        if isinstance(x, dict) and isinstance(y, dict):
            for k in set(x) | set(y):
                if k in x and k in y:
                    go(x[k], y[k], (s.get("properties") or {}).get(k))
                else:
                    scores.append(0.0)
        elif isinstance(x, list) and isinstance(y, list):
            for i in range(max(len(x), len(y))):
                if i < len(x) and i < len(y):
                    go(x[i], y[i], s.get("items"))
                else:
                    scores.append(0.0)
        elif isinstance(x, bool) or isinstance(y, bool) or x is None or y is None:
            scores.append(1.0 if x == y else 0.0)
        elif isinstance(x, (int, float)) and isinstance(y, (int, float)):
            scores.append(1.0 if abs(x - y) <= 1e-9 * max(1.0, abs(x), abs(y)) else 0.0)
        elif isinstance(x, str) and isinstance(y, str):
            if "enum" in s or "const" in s:
                scores.append(1.0 if x == y else 0.0)
            else:
                text.append(difflib.SequenceMatcher(None, x.lower().strip(), y.lower().strip()).ratio())
        else:
            scores.append(0.0)
    go(a, b, sch)
    return (sum(fixed) / len(fixed) if fixed else None), (sum(text) / len(text) if text else None)


def load_schema_arg(spec):
    """'file.json' | 'file.py' (RESPONSE_MODEL, or the only pydantic model) | 'file.py:ClassName' -> JSON Schema."""
    path, _, cls = spec.partition(":") if not re.match(r"^[A-Za-z]:[\\/]", spec) else (spec, "", "")
    if re.match(r"^[A-Za-z]:[\\/]", spec) and spec.count(":") > 1:
        path, cls = spec.rsplit(":", 1)
    if path.lower().endswith(".py"):
        sp = importlib.util.spec_from_file_location("squeezer_user_schema", path)
        mod = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(mod)
        model = getattr(mod, cls) if cls else getattr(mod, "RESPONSE_MODEL", None)
        if model is None:
            cands = [v for v in vars(mod).values() if isinstance(v, type) and hasattr(v, "model_json_schema")
                     and v.__module__ == mod.__name__]
            if not cands:
                raise SystemExit(f"{path}: no RESPONSE_MODEL and no pydantic model found (use file.py:ClassName)")
            model = cands[-1]
        return to_schema(model)
    return to_schema(path)


def text_arg(v):
    if v and v.startswith("@"):
        with open(v[1:], encoding="utf-8") as f:
            return f.read()
    return v


def build_tasks(args):
    tasks = []
    want = (args.builtin or "all").lower()
    if args.only_custom:
        want = "none"
    if want != "none":
        names = None if want == "all" else {x.strip() for x in want.split(",")}
        tasks += [dict(t) for t in BUILTIN_TASKS if names is None or t["name"] in names]
        if args.quick and names is None:
            tasks = [t for t in tasks if t["name"] in ("classify", "review", "meeting")]
    if args.tasks:
        with open(args.tasks, encoding="utf-8") as f:
            for i, t in enumerate(json.load(f)):
                sch = t["schema"]
                tasks.append({"name": t.get("name") or f"custom{i + 1}", "about": t.get("about", "custom task"),
                              "instruction": t.get("instruction") or "Extract the structured data.",
                              "input": text_arg(t.get("input") or ""),
                              "schema": load_schema_arg(sch) if isinstance(sch, str) else sch})
    if args.schema:
        if not args.input:
            raise SystemExit("--schema needs --input (the text to extract from; @file reads a file)")
        tasks.append({"name": args.name or "custom", "about": "your schema",
                      "instruction": args.instruction or "Extract the structured data.",
                      "input": text_arg(args.input), "schema": load_schema_arg(args.schema)})
    if not tasks:
        raise SystemExit("No tasks: give --schema/--input or --tasks, or leave the built-in ones on.")
    for t in tasks:
        t["flat"] = inline_refs(t["schema"])
    return tasks


def messages_for(task, cond, sq):
    """The same instruction, input and schema for every condition; only the format lines differ."""
    fmt = CONDITIONS[cond][0]
    shown = sq.wire_schema if sq is not None else task["flat"]
    tail = sq.note if sq is not None and sq.note else ""
    if fmt == "free":
        tail = "Answer with the JSON object only."
    user = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
            f"{json.dumps(shown, ensure_ascii=False, separators=(',', ':'))}" + (f"\n\n{tail}" if tail else ""))
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def run_one(srv, task, cond, args, tokenizer):
    fmt, short, dry, _ = CONDITIONS[cond]
    sq, extra, build_ms = None, {}, 0.0
    t0 = time.perf_counter()
    if fmt in ("compact", "relaxed"):
        sq = Squeezer(task["schema"], fmt, short, tokenizer)
        extra = sq.request()
    elif fmt == "json":
        sq = Squeezer(task["schema"], "json", short, tokenizer)
        extra = srv.schema_request(sq.wire_schema)
    build_ms = (time.perf_counter() - t0) * 1000
    if dry:
        extra.update(DRY)
    msgs = messages_for(task, cond, sq)
    r = srv.call(msgs, extra, args.max_tokens, args.temperature, args.seed)
    rec = {"task": task["name"], "condition": cond, "prompt": msgs[-1]["content"], "text": r["text"], "error": r["error"], "finish": r["finish"],
           "out_tokens": r["out_tokens"], "prompt_tokens": r["prompt_tokens"], "read_s": r["read_s"],
           "write_s": r["write_s"], "total_s": r["total_s"], "chars": len(r["text"]), "build_ms": build_ms,
           "layout_chars": layout_chars(r["text"].strip()),
           "timing_source": r["timing_source"], "short_keys": len(sq.keys) if sq else 0,
           "grammar_chars": len(sq.grammar) if sq and sq.grammar else 0, "parsed": False, "valid": False,
           "data": None, "problem": None}
    if r["error"]:
        rec["problem"] = r["error"]
        return rec
    try:
        data = free_parse(r["text"]) if fmt == "free" else sq.decode(r["text"])
        rec["parsed"] = True
        errs = validate(data, task["flat"])
        rec["valid"], rec["data"] = not errs, data
        rec["problem"] = "; ".join(errs[:3]) if errs else None
    except Exception as e:
        rec["problem"] = f"did not parse: {e}"[:200]
        if r["finish"] == "length":
            rec["problem"] = "cut off at max tokens"
    return rec


# ---------------------------------------------------------------------------------------------------------------------
# statistics
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def summarize(recs, tasks, conds):
    """Per task and condition, then per condition as the mean over tasks (every task counts the same)."""
    cell = {}
    for t in tasks:
        ref = next((r["data"] for r in recs if r["task"] == t["name"] and r["condition"] == "json_schema" and r["valid"]), None)
        for c in conds:
            rs = [r for r in recs if r["task"] == t["name"] and r["condition"] == c]
            ok = [r for r in rs if r["valid"]]
            done = [r for r in rs if not r["error"]]
            cell[(t["name"], c)] = {
                "n": len(rs), "valid": len(ok), "parsed": sum(1 for r in rs if r["parsed"]),
                "out_tokens": _mean([r["out_tokens"] for r in ok]), "prompt_tokens": _mean([r["prompt_tokens"] for r in ok]),
                "read_s": _mean([r["read_s"] for r in ok]), "write_s": _mean([r["write_s"] for r in ok]),
                "total_s": _mean([r["total_s"] for r in ok]),
                "tok_s": (sum(r["out_tokens"] for r in ok) / sum(r["write_s"] for r in ok)) if ok and sum(r["write_s"] for r in ok) > 0 else None,
                "spent_s": sum(r["total_s"] for r in done),
                "layout": _mean([r["layout_chars"] / max(1, r["chars"]) for r in ok]),
                "agree": _mean([agreement(r["data"], ref, t["flat"])[0] for r in ok]) if ref is not None else None,
                "agree_text": _mean([agreement(r["data"], ref, t["flat"])[1] for r in ok]) if ref is not None else None,
                "problems": [r["problem"] for r in rs if r["problem"]][:3],
            }
    # the overall means use the SAME tasks for every condition: those where each condition gave a valid answer.
    # A condition that fails on too many tasks is left out of that requirement (and averaged over its own valid ones).
    nvalid = {c: sum(1 for t in tasks if cell[(t["name"], c)]["valid"]) for c in conds}
    need = [c for c in conds if nvalid[c] == len(tasks)] or [max(conds, key=lambda c: nvalid[c])]
    common = [t["name"] for t in tasks if all(cell[(t["name"], c)]["valid"] for c in need)]
    overall = {}
    for c in conds:
        cs = [cell[(t["name"], c)] for t in tasks]
        n, v = sum(x["n"] for x in cs), sum(x["valid"] for x in cs)
        use = [cell[(tn, c)] for tn in common] if c in need else [x for x in cs if x["valid"]]
        overall[c] = {"n": n, "valid": v, "valid_rate": v / n if n else None, "own_tasks": c not in need,
                      "tasks_used": len(use),
                      **{k: _mean([x[k] for x in use]) for k in ("out_tokens", "prompt_tokens", "read_s", "write_s",
                                                                   "total_s", "tok_s", "agree", "agree_text", "layout")},
                      "per_valid_s": (sum(x["spent_s"] for x in cs) / v) if v else None}
    overall_note = {"common": common, "need": need, "all": [t["name"] for t in tasks]}
    # like-for-like: only the tasks where both the condition and the control produced valid answers
    versus = {}
    for base in CONTROLS:
        if base not in conds:
            continue
        for c in conds:
            if c == base:
                continue
            pairs = [(cell[(t["name"], c)], cell[(t["name"], base)]) for t in tasks
                     if cell[(t["name"], c)]["valid"] and cell[(t["name"], base)]["valid"]]
            if not pairs:
                continue
            d = {"tasks": len(pairs)}
            for k in ("out_tokens", "write_s", "read_s", "total_s"):
                a, b = sum(p[0][k] for p in pairs), sum(p[1][k] for p in pairs)
                d[k + "_saved"] = 1 - a / b if b else None          # share saved
                d[k + "_x"] = b / a if a else None                  # times faster / fewer
            versus[(c, base)] = d
    summarize.note = overall_note
    return cell, overall, versus


def encodings_table(srv, recs, tasks, tokenizer):
    """The SAME answer (the json_schema control's) written in each form, counted with the model's tokenizer:
    what the format alone costs, with sampling differences taken out."""
    forms = [("indented JSON", "json", "off"), ("compact", "compact", "off"), ("compact+short", "compact", "auto"),
             ("relaxed", "relaxed", "off"), ("relaxed+short", "relaxed", "auto")]
    rows = []
    for t in tasks:
        ref = next((r["data"] for r in recs if r["task"] == t["name"] and r["condition"] == "json_schema" and r["valid"]), None) \
            or next((r["data"] for r in recs if r["task"] == t["name"] and r["valid"]), None)
        if ref is None:
            continue
        row = {"task": t["name"]}
        for label, fmt, short in forms:
            text = Squeezer(t["schema"], fmt, short, tokenizer).encode(ref)
            n = srv.count([text])
            row[label] = n[0] if n else round(len(text) / 3.6)
        rows.append(row)
    return [f[0] for f in forms], rows, bool(srv.tok_path)


# ---------------------------------------------------------------------------------------------------------------------
# report
def f1(x, unit=""):
    return "–" if x is None else f"{x:.1f}{unit}"


def f2(x, unit=""):
    return "–" if x is None else f"{x:.2f}{unit}"


def saved(x, less="less"):
    """A share saved, written from the reader's side: '38% fewer' / '12% more'."""
    if x is None:
        return "–"
    return f"{x * 100:.0f}% {less}" if x >= 0 else f"{-x * 100:.0f}% more"


def pc(x):
    return "–" if x is None else f"{x * 100:.0f}%"


def md_table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    return "\n".join(out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def findings(overall, versus, conds, enc):
    """The summary in sentences, worked out from the numbers."""
    out = []
    sq = [c for c in conds if c not in CONTROLS]
    full = [c for c in sq if overall[c]["valid_rate"] == 1.0 and ("json_schema" not in overall or
                                                                  (overall[c]["agree"] or 0) >= 0.9)]
    pool = full or [c for c in sq if overall[c]["valid"]]
    if "json_schema" in conds and pool and overall["json_schema"]["valid"]:
        best = max(pool, key=lambda c: (versus.get((c, "json_schema")) or {}).get("total_s_x") or 0)
        v = versus.get((best, "json_schema"))
        if v and (v["total_s_x"] or 0) < 1.05:
            out.append(f"No squeezed form was meaningfully faster than the server's JSON-schema mode in this run "
                       f"(the best fully valid one, **{best}**: {f2(v['total_s_x'])}× in total time, "
                       f"{f2(v['out_tokens_x'])}× in tokens).")
        elif v:
            out.append(f"**{best}** is the fastest form that kept every answer valid"
                       + (" and close to the control's answers" if full else "") + f": it wrote "
                       f"{saved(v['out_tokens_saved'], 'fewer')} tokens than the server's JSON-schema mode, spent "
                       f"{saved(v['write_s_saved'])} time writing ({f2(v['write_s_x'])}× faster) and "
                       f"{saved(v['total_s_saved'])} time in total ({f2(v['total_s_x'])}× faster).")
        if v:
            lay = overall["json_schema"].get("layout")
            if lay is not None and lay < 0.03 and (v["out_tokens_saved"] or 0) < 0.1:
                out.append("In this run the model already wrote its JSON-schema answers on one line (layout whitespace "
                           f"{lay * 100:.0f}% of the characters), so the compact form had nothing to remove. Models "
                           "and prompts differ in this: many indent their JSON, and then compact saves a great deal. "
                           "The format-cost line below shows what indented answers would cost.")
            elif lay is not None and lay >= 0.03:
                out.append(f"In JSON-schema mode {lay * 100:.0f}% of the answer's characters were layout whitespace "
                           "(newlines and indentation) - that is what the compact form removes.")
            wr = overall["json_schema"]["write_s"], overall["json_schema"]["total_s"]
            if wr[0] and wr[1]:
                out.append(f"Writing is {wr[0] / wr[1] * 100:.0f}% of the control's time per answer on this "
                           "machine; the rest is reading the prompt, which squeezing doesn't shorten. The "
                           "saving in total time grows with longer answers and shrinks with longer prompts.")
    for c in sq:
        o = overall[c]
        if o["valid_rate"] is not None and o["valid_rate"] < 1:
            out.append(f"**{c}** produced {o['valid']} valid answers out of {o['n']} - check its rows before using it.")
        elif o["agree"] is not None and o["agree"] < 0.9:
            out.append(f"**{c}** answered validly, but its fixed fields (enum values, numbers, list lengths) agree "
                       f"only {o['agree'] * 100:.0f}% with the control's - with this model the format changes the "
                       "answer, not just its spelling. Compare the answers in results.json before relying on it.")
    if "free" in conds:
        o = overall["free"]
        if o["valid_rate"] is not None:
            out.append(f"Without structured generation (**free**) {o['valid']} of {o['n']} answers were valid"
                       + (f", at {f1(o['per_valid_s'], ' s')} per valid answer once the failures are paid for."
                          if o["valid"] and o["valid_rate"] < 1 else "."))
    a, b = overall.get("json_schema", {}).get("tok_s"), overall.get("compact", {}).get("tok_s")
    if a and b:
        out.append(f"Writing speed: {f1(a)} tokens/s in JSON-schema mode, {f1(b)} tokens/s under the compact grammar "
                   + ("- about the same, so the time saved comes from writing fewer tokens." if abs(a - b) / a < 0.1
                      else "- the grammar itself changes the per-token speed here, on top of the token count."))
    if enc and enc[1]:
        heads, rows, real = enc
        tot = {h: sum(r[h] for r in rows) for h in heads}
        out.append(f"Format cost alone (the same answers re-written in each form, {'counted with the model tokenizer' if real else 'estimated from length'}): "
                   + ", ".join(f"{h} {tot[h]}" for h in heads) + " tokens in total.")
    return out


PALETTE = {"control": "#9aa0a6", "squeezed": "#257de0", "s1": "#257de0", "s2": "#f47230", "s3": "#00b894",
           "ink": "#191919", "ink2": "#666666", "grid": "#e6e6e6"}


def make_figures(out_dir, cell, overall, versus, tasks, conds, enc):
    """PNG figures (needs matplotlib) -> [(file name, caption)]."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return [], "matplotlib is not installed - figures skipped (pip install matplotlib)"
    P = PALETTE
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": P["grid"], "axes.labelcolor": P["ink2"],
                         "xtick.color": P["ink2"], "ytick.color": P["ink2"], "text.color": P["ink"],
                         "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 11,
                         "axes.titleweight": "bold", "axes.titlelocation": "left", "figure.dpi": 130,
                         "savefig.bbox": "tight", "font.family": "DejaVu Sans"})
    figs = []
    col = lambda c: P["control"] if c in CONTROLS else P["squeezed"]
    live = [c for c in conds if overall[c]["valid"]]
    star = lambda c: c + (" †" if overall[c]["own_tasks"] else "")

    def hbar(ax, names, vals, colors, fmt):
        y = list(range(len(names)))[::-1]
        ax.barh(y, vals, color=colors, height=0.56, edgecolor="white", linewidth=2)
        ax.set_yticks(y)
        ax.set_yticklabels(names)
        ax.xaxis.grid(True, color=P["grid"], linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        mx = max(vals) if vals else 1
        for yi, v in zip(y, vals):
            ax.text(v + mx * 0.012, yi, fmt(v), va="center", ha="left", color=P["ink"], fontsize=9)
        ax.set_xlim(0, (mx or 1) * (1.14 if all(vals) else 1.5))

    def note(fig):
        fig.text(0.01, -0.02, "grey = controls (no squeezing), blue = squeezed forms · mean over tasks, valid answers only",
                 fontsize=8, color=P["ink2"], ha="left", va="top")

    if live:                                                   # 1 tokens written
        fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(live) + 1.3))
        hbar(ax, [star(c) for c in live], [overall[c]["out_tokens"] or 0 for c in live], [col(c) for c in live], lambda v: f"{v:.0f}")
        ax.set_title("Tokens written per answer")
        ax.set_xlabel("tokens")
        note(fig)
        if any(overall[c]["own_tasks"] for c in live):
            fig.text(0.01, -0.07, "† too few valid answers to share the common tasks: averaged over its own", fontsize=8,
                     color=P["ink2"], ha="left", va="top")
        fig.savefig(os.path.join(out_dir, "fig1_tokens.png"))
        plt.close(fig)
        figs.append(("fig1_tokens.png", "Tokens written per answer, by condition."))

        fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(live) + 1.6))     # 2 time: reading + writing
        y = list(range(len(live)))[::-1]
        rd = [overall[c]["read_s"] or 0 for c in live]
        wr = [overall[c]["write_s"] or 0 for c in live]
        ax.barh(y, rd, color=P["s1"], height=0.56, edgecolor="white", linewidth=2, label="reading the prompt")
        ax.barh(y, wr, left=rd, color=P["s2"], height=0.56, edgecolor="white", linewidth=2, label="writing the answer")
        ax.set_yticks(y)
        ax.set_yticklabels([star(c) for c in live])
        ax.xaxis.grid(True, color=P["grid"], linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        mx = max(a + b for a, b in zip(rd, wr)) or 1
        for yi, a, b in zip(y, rd, wr):
            ax.text(a + b + mx * 0.012, yi, f"{a + b:.2f} s  (write {b:.2f})", va="center", ha="left", fontsize=9)
        ax.set_xlim(0, mx * 1.3)
        ax.set_title("Time per answer: reading the prompt + writing the answer")
        ax.set_xlabel("seconds")
        ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(0, -0.2 - 0.25 / max(1, len(live))), ncol=2, fontsize=9)
        fig.savefig(os.path.join(out_dir, "fig2_time.png"))
        plt.close(fig)
        figs.append(("fig2_time.png", "Where the time goes: prompt reading and answer writing, stacked."))

    base = "json_schema" if "json_schema" in conds else ("free" if "free" in conds else None)
    sq = [c for c in live if c not in CONTROLS and (c, base) in versus] if base else []
    if sq:                                                     # 3 savings vs the control
        import numpy as np
        fig, ax = plt.subplots(figsize=(7.2, 3.6))
        x = np.arange(len(sq))
        series = [("tokens written", "out_tokens_saved", P["s1"]), ("write time", "write_s_saved", P["s2"]),
                  ("total time", "total_s_saved", P["s3"])]
        for i, (lab, key, color) in enumerate(series):
            vals = [(versus[(c, base)][key] or 0) * 100 for c in sq]
            bars = ax.bar(x + (i - 1) * 0.26, vals, 0.24, color=color, edgecolor="white", linewidth=2, label=lab)
            for b_, v in zip(bars, vals):
                ax.text(b_.get_x() + b_.get_width() / 2, v + (1.2 if v >= 0 else -1.2), f"{v:.0f}%",
                        ha="center", va="bottom" if v >= 0 else "top", fontsize=8.5)
        ax.axhline(0, color=P["ink2"], linewidth=0.8)
        ax.set_xticks(x)
        ax.set_xticklabels(sq)
        ax.yaxis.grid(True, color=P["grid"], linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        lo_, hi_ = ax.get_ylim()
        ax.set_ylim(lo_ - (6 if lo_ < 0 else 0), hi_ + 8)
        ax.set_ylabel(f"saved vs {base} (%)")
        ax.set_title(f"What squeezing saves, against the {base} control")
        ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=3, fontsize=9)
        fig.savefig(os.path.join(out_dir, "fig3_savings.png"))
        plt.close(fig)
        figs.append(("fig3_savings.png", f"Share of tokens, write time and total time saved against {base} "
                                         "(same tasks, valid answers; below zero = cost more)."))

    if live and len(tasks) > 1:                                # 4 per task small multiples
        import math
        n = len(tasks)
        cols_ = min(3, n)
        rows_ = math.ceil(n / cols_)
        fig, axes = plt.subplots(rows_, cols_, figsize=(3.5 * cols_, 0.36 * len(live) * rows_ + 1.1 * rows_ + 0.4),
                                 squeeze=False)
        for i, t in enumerate(tasks):
            ax = axes[i // cols_][i % cols_]
            vals = [cell[(t["name"], c)]["out_tokens"] or 0 for c in live]      # every panel keeps every condition
            hbar(ax, live, vals, [col(c) for c in live], lambda v: f"{v:.0f}" if v else "no valid answer")
            ax.set_title(t["name"], fontsize=10)
            ax.tick_params(labelsize=8)
            if i % cols_:
                ax.set_yticklabels([])
        for j in range(n, rows_ * cols_):
            axes[j // cols_][j % cols_].axis("off")
        fig.suptitle("Tokens written, per task", x=0.01, ha="left", fontweight="bold", fontsize=11)
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        fig.savefig(os.path.join(out_dir, "fig4_tasks.png"))
        plt.close(fig)
        figs.append(("fig4_tasks.png", "Tokens written per task: the gain depends on the answer's shape "
                                       "(nesting and repeated keys gain most; tiny flat answers gain least)."))

    if enc and enc[1]:                                         # 5 format cost of the same answer
        heads, rows, real = enc
        tot = [sum(r[h] for r in rows) for h in heads]
        fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(heads) + 1.3))
        hbar(ax, heads, tot, [P["control"]] + [P["squeezed"]] * (len(heads) - 1), lambda v: f"{v:.0f}")
        ax.set_title("The same answers written in each form (format cost only)")
        ax.set_xlabel("tokens, all tasks together" + ("" if real else " (estimated from length)"))
        fig.savefig(os.path.join(out_dir, "fig5_formats.png"))
        plt.close(fig)
        figs.append(("fig5_formats.png", "Sampling differences removed: one set of answers, re-encoded in each "
                                         "form and counted with the model's tokenizer."))
    return figs, None


def write_report(out_dir, meta, recs, tasks, conds, cell, overall, versus, enc, figs, fig_note):
    L = [f"# squeezer benchmark - {meta['time']}", "",
         f"Model **{meta['model']}** on {meta['server_kind']} · {len(tasks)} tasks × {len(conds)} conditions × "
         f"{meta['repeats']} run(s) · temperature {meta['temperature']} · max {meta['max_tokens']} tokens · "
         f"timings from the {meta['timing_source']}", "", "## Findings", ""]
    L += [f"- {x}" for x in findings(overall, versus, conds, enc)] or ["- (nothing valid to compare)"]
    L += ["", "## Conditions", "", md_table(["condition", "what it is"], [[c, CONDITIONS[c][3]] for c in conds]), "",
          "## Overall (mean over tasks, valid answers)", "",
          md_table(["condition", "valid", "tokens written", "write s", "read s", "total s", "tokens/s",
                    "s per valid answer", "layout whitespace", "same fixed values", "text similarity"],
                   [[c + (" †" if o["own_tasks"] else ""), f"{o['valid']}/{o['n']}", f1(o["out_tokens"]), f2(o["write_s"]),
                     f2(o["read_s"]), f2(o["total_s"]), f1(o["tok_s"]), f2(o["per_valid_s"]), pc(o["layout"]),
                     pc(o["agree"]), pc(o["agree_text"])] for c, o in overall.items()]), "",
          f"The means use the same {len(summarize.note['common'])} of {len(tasks)} tasks for every condition "
          f"({', '.join(summarize.note['common']) or 'none'}): the ones every condition answered validly."
          + (" † answered too few tasks validly to be held to that; its row averages its own valid tasks, so "
             "don't compare it across rows - use the like-for-like tables below." if any(o["own_tasks"] for o in overall.values()) else ""), "",
          "*layout whitespace* = the share of an answer's characters that are newlines, indentation and spaces "
          "outside of strings - what the compact form removes. "
          "*s per valid answer* = all the time spent in a condition divided by its valid answers, so failed "
          "answers are paid for. *same fixed values* and *text similarity* compare each answer with the "
          "json_schema control's answer for the same task: enum values, booleans, numbers and list lengths "
          "must match exactly; free text is scored by similarity (wording differs between runs even when the "
          "content is the same).", ""]
    for base in CONTROLS:
        rows = [[c, v["tasks"], saved(v["out_tokens_saved"], "fewer"), f2(v["out_tokens_x"], "×"), saved(v["write_s_saved"]),
                 f2(v["write_s_x"], "×"), saved(v["total_s_saved"]), f2(v["total_s_x"], "×")]
                for (c, b), v in versus.items() if b == base]
        if rows:
            L += [f"## Savings against the `{base}` control (like for like: tasks valid in both)", "",
                  md_table(["condition", "tasks", "tokens", "", "write time", "", "total time", ""], rows), ""]
    L += ["<!--EXPLORER-->", "", "## Per task", ""]
    for t in tasks:
        L += [f"### {t['name']} - {t['about']}", "",
              md_table(["condition", "valid", "tokens written", "prompt tokens", "write s", "read s", "total s",
                        "same fixed values", "text similarity"],
                       [[c, f"{x['valid']}/{x['n']}", f1(x["out_tokens"]), f1(x["prompt_tokens"]), f2(x["write_s"]),
                         f2(x["read_s"]), f2(x["total_s"]), pc(x["agree"]), pc(x["agree_text"])]
                        for c in conds for x in [cell[(t["name"], c)]]]), ""]
        probs = [f"`{c}`: {p}" for c in conds for p in cell[(t["name"], c)]["problems"][:1]]
        if probs:
            L += ["Problems: " + " · ".join(probs), ""]
    if enc and enc[1]:
        heads, rows, real = enc
        L += ["## The same answer in each form (format cost only)", "",
              "The json_schema control's answer for each task, re-written in every form and counted "
              + ("with the model's own tokenizer." if real else "by length (this server has no tokenize route)."), "",
              md_table(["task"] + heads, [[r["task"]] + [r[h] for h in heads] for r in rows]
                       + [["**all**"] + [f"**{sum(r[h] for r in rows)}**" for h in heads]]), ""]
    ex = next((t for t in tasks if cell.get((t["name"], "json_schema"), {}).get("valid") and cell.get((t["name"], "compact"), {}).get("valid")), None)
    if ex:
        a = next(r for r in recs if r["task"] == ex["name"] and r["condition"] == "json_schema" and r["valid"])
        b = next(r for r in recs if r["task"] == ex["name"] and r["condition"] == "compact" and r["valid"])
        L += [f"## Example - task `{ex['name']}` as the model wrote it", "",
              f"**json_schema** - {a['out_tokens']} tokens, wrote for {a['write_s']:.2f} s, {a['total_s']:.2f} s in total", "",
              "```json", a["text"].strip()[:2500], "```", "",
              f"**compact** - {b['out_tokens']} tokens, wrote for {b['write_s']:.2f} s, {b['total_s']:.2f} s in total", "",
              "```", b["text"].strip()[:2500], "```", ""]
    if figs:
        L += ["## Figures", ""] + [f"![{cap}]({fn})\n\n{cap}\n" for fn, cap in figs]
    elif fig_note:
        L += ["## Figures", "", fig_note, ""]
    L += ["## How to read this", "",
          "- **read s** is the time before the first token (the model reading the prompt); **write s** is the time "
          "spent generating. The prompt cache is switched off (llama.cpp) or defeated with a different first line "
          "per call (other servers), so every call reads its whole prompt.",
          "- The squeezed forms add one or two lines to the prompt (the format note, the short-key legend), which "
          "is why their prompt can be a few tokens longer.",
          "- Runs are interleaved (the order rotates per task and run) so heat or background load doesn't favour one condition.",
          "- Token counts differ between conditions for two reasons: the format, and the model wording its "
          "answer differently (even at temperature 0 a different prompt line can change the wording). The "
          "*format cost only* table separates the two.",
          "- A few short tasks on one machine: treat differences of a few percent as noise; raise `--repeats` to tighten them.", ""]
    md = "\n".join(L)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(out_dir, "report.html"), "w", encoding="utf-8") as f:
        f.write(md_to_html(md, out_dir, meta, recs))
    return md


EXPLORER_HTML = r'''<h2>Compare generations</h2>
<p>Every call of this run. Pick one to see its numbers, the prompt it was given and what the model wrote - or two, side by side.</p>
<div id="xp">
 <div class="xbar"><div class="seg"><button id="xm1" class="on">Show one</button><button id="xm2">Compare two</button></div></div>
 <div class="xsel" id="xselA"><b>A</b><label>task <select data-k="task"></select></label><label>condition <select data-k="condition"></select></label><label>run <select data-k="rep"></select></label></div>
 <div class="xsel" id="xselB" hidden><b>B</b><label>task <select data-k="task"></select></label><label>condition <select data-k="condition"></select></label><label>run <select data-k="rep"></select></label></div>
 <div class="tw"><table id="xstats"></table></div>
 <div id="xtexts" class="xcols"></div>
</div>
<script>
(function(){
const RUNS = __RUNS__;
const $ = s => document.querySelector(s), esc = s => String(s ?? '').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const uniq = a => [...new Set(a)];
let two = false;
const sel = {A: {}, B: {}};
function options(side){
  const box = $('#xsel' + side), S = sel[side];
  const tasks = uniq(RUNS.map(r => r.task));
  if (!tasks.includes(S.task)) S.task = tasks[0];
  const conds = uniq(RUNS.filter(r => r.task === S.task).map(r => r.condition));
  if (!conds.includes(S.condition)) S.condition = conds[0];
  const reps = uniq(RUNS.filter(r => r.task === S.task && r.condition === S.condition).map(r => r.rep));
  if (!reps.includes(S.rep)) S.rep = reps[0];
  const fill = (k, vals, lab) => { const e = box.querySelector(`[data-k=${k}]`);
    e.innerHTML = vals.map(v => `<option value="${esc(v)}"${String(v) === String(S[k]) ? ' selected' : ''}>${esc(lab ? lab(v) : v)}</option>`).join(''); };
  fill('task', tasks); fill('condition', conds); fill('rep', reps, v => 'run ' + (v + 1));
}
const pick = side => RUNS.find(r => r.task === sel[side].task && r.condition === sel[side].condition && r.rep === sel[side].rep);
const n = (x, d) => x == null ? '–' : (+x).toFixed(d);
const ROWS = [
  ['valid answer', r => r.valid ? 'yes' : 'no' + (r.problem ? ' - ' + r.problem : ''), null],
  ['tokens written', r => n(r.out_tokens, 0), r => r.out_tokens],
  ['write time (s)', r => n(r.write_s, 2), r => r.write_s],
  ['read time (s)', r => n(r.read_s, 2), r => r.read_s],
  ['total time (s)', r => n(r.total_s, 2), r => r.total_s],
  ['tokens per second', r => r.write_s ? n(r.out_tokens / r.write_s, 1) : '–', r => r.write_s ? r.out_tokens / r.write_s : null],
  ['prompt tokens', r => n(r.prompt_tokens, 0), r => r.prompt_tokens],
  ['characters written', r => n(r.chars, 0), r => r.chars],
  ['layout whitespace', r => r.chars ? n(100 * r.layout_chars / r.chars, 0) + '%' : '–', null],
  ['keys shortened', r => n(r.short_keys, 0), null],
  ['grammar size (chars)', r => r.grammar_chars ? n(r.grammar_chars, 0) : 'none', null],
  ['stopped because', r => esc(r.finish || '–'), null],
];
function pretty(r){ if (r.data == null) return null; try { return JSON.stringify(r.data, null, 2); } catch (e) { return null; } }
function diffKeys(a, b, path, out){
  if (a && b && typeof a === 'object' && typeof b === 'object'){
    for (const k of uniq(Object.keys(a).concat(Object.keys(b)))) diffKeys(a[k], b[k], path ? path + (Array.isArray(a) ? `[${k}]` : '.' + k) : k, out);
  } else if (JSON.stringify(a) !== JSON.stringify(b)) out.push(path);
  return out;
}
function col(side, r){
  const p = pretty(r);
  return `<div class="xcol"><h3>${two ? side + ': ' : ''}${esc(r.task)} · ${esc(r.condition)} · run ${r.rep + 1}</h3>
   <h4>What the model wrote <span>${n(r.out_tokens, 0)} tokens, ${n(r.chars, 0)} characters</span></h4><pre>${esc(r.text) || '<i>(nothing)</i>'}</pre>
   ${r.error ? `<p class="bad">Error: ${esc(r.error)}</p>` : ''}
   ${p ? `<details><summary>The answer after decoding (keys expanded, as your code receives it)</summary><pre>${esc(p)}</pre></details>` : ''}
   <details><summary>The prompt it was given${r.prompt_tokens != null ? ` <span>${n(r.prompt_tokens, 0)} tokens</span>` : ''}</summary><pre>${esc(r.prompt || '(not recorded)')}</pre></details></div>`;
}
function render(){
  options('A'); if (two) options('B');
  $('#xselB').hidden = !two; $('#xm1').className = two ? '' : 'on'; $('#xm2').className = two ? 'on' : '';
  const a = pick('A'), b = two ? pick('B') : null;
  if (!a) return;
  let h = '<thead><tr><th></th><th>' + (two ? 'A · ' : '') + esc(a.condition) + '</th>' + (b ? `<th>B · ${esc(b.condition)}</th><th>B against A</th>` : '') + '</tr></thead><tbody>';
  for (const [label, show, num] of ROWS){
    let d = '';
    if (b && num){ const x = num(a), y = num(b);
      if (x && y != null){ const pc = (y / x - 1) * 100; d = Math.abs(pc) < 0.5 ? 'same' : (pc > 0 ? '+' : '−') + Math.abs(pc).toFixed(0) + '%' + (label.includes('second') ? '' : ` (${(x / y).toFixed(2)}×)`); } }
    h += `<tr><td>${label}</td><td>${show(a)}</td>` + (b ? `<td>${show(b)}</td><td>${d}</td>` : '') + '</tr>';
  }
  if (b && a.data != null && b.data != null && a.task === b.task){
    const df = diffKeys(a.data, b.data, '', []);
    h += `<tr><td>fields that differ</td><td colspan="3" class="wrap">${df.length ? df.length + ': ' + esc(df.slice(0, 14).join(', ')) + (df.length > 14 ? ' …' : '') : 'none - the two answers are identical after decoding'}</td></tr>`;
  }
  $('#xstats').innerHTML = h + '</tbody>';
  $('#xtexts').className = 'xcols' + (b ? ' two' : '');
  $('#xtexts').innerHTML = col('A', a) + (b ? col('B', b) : '');
}
for (const side of ['A', 'B'])
  $('#xsel' + side).addEventListener('change', e => { const k = e.target.dataset.k; sel[side][k] = k === 'rep' ? +e.target.value : e.target.value; render(); });
$('#xm1').onclick = () => { two = false; render(); };
$('#xm2').onclick = () => { two = true;
  if (!sel.B.task){ sel.B = Object.assign({}, sel.A);
    const conds = uniq(RUNS.filter(r => r.task === sel.A.task).map(r => r.condition));
    sel.B.condition = conds.includes('compact') && sel.A.condition !== 'compact' ? 'compact' : (conds.find(c => c !== sel.A.condition) || sel.A.condition); }
  render(); };
const t0 = RUNS.find(r => r.condition === 'json_schema' && r.valid) || RUNS[0];
if (t0) sel.A = {task: t0.task, condition: t0.condition, rep: t0.rep};
render();
})();
</script>'''

EXPLORER_CSS = (".xbar{margin:10px 0}.seg{display:inline-flex;border:1px solid #c9c9c9;border-radius:8px;overflow:hidden}"
                ".seg button{border:0;background:transparent;color:inherit;font:inherit;padding:6px 14px;cursor:pointer}"
                ".seg button.on{background:#257de0;color:#fff}.xsel{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;margin:8px 0}"
                ".xsel b{width:16px}.xsel label{color:#666;font-size:13px}.xsel select{font:inherit;padding:5px 8px;border-radius:6px;"
                "border:1px solid #c9c9c9;background:transparent;color:inherit;margin-left:4px;max-width:100%}"
                "#xstats td:first-child{color:#666}#xstats td.wrap{white-space:normal;text-align:left}"
                ".xcols{display:grid;grid-template-columns:1fr;gap:18px;margin-top:8px}.xcols.two{grid-template-columns:1fr 1fr}"
                ".xcol{min-width:0}.xcol h4{font-size:13px;margin:12px 0 4px}.xcol h4 span,.xcol summary span{font-weight:400;color:#666;margin-left:6px}"
                ".xcol pre{max-height:420px;overflow:auto}.xcol details{margin:8px 0}.xcol summary{cursor:pointer;font-size:13px}.bad{color:#c23a2f}"
                "@media(max-width:760px){.xcols.two{grid-template-columns:1fr}}"
                "@media(prefers-color-scheme:dark){.seg,.xsel select{border-color:#555}.xsel select option{background:#262626}"
                ".xsel label,#xstats td:first-child,.xcol h4 span,.xcol summary span{color:#9c9c9c}}")


def explorer_html(recs):
    keep = ("task", "condition", "rep", "valid", "problem", "error", "finish", "out_tokens", "prompt_tokens", "read_s",
            "write_s", "total_s", "chars", "layout_chars", "short_keys", "grammar_chars", "text", "prompt", "data")
    runs = [{k: r.get(k) for k in keep} for r in recs]
    blob = json.dumps(runs, ensure_ascii=False, default=str).replace("</", "<\\/")
    return EXPLORER_HTML.replace("__RUNS__", blob)


def md_to_html(md, out_dir, meta, recs=None):
    """Enough markdown for this report -> one self-contained HTML file (figures embedded)."""
    def inline(s):
        s = html.escape(s, quote=False)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<i>\1</i>", s)
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    out, lines, i = [], md.split("\n"), 0
    while i < len(lines):
        ln = lines[i]
        if ln.strip() == "<!--EXPLORER-->":
            if recs:
                out.append(explorer_html(recs))
            i += 1
            continue
        if ln.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append("<pre>" + html.escape("\n".join(lines[i + 1:j])) + "</pre>")
            i = j + 1
            continue
        m = re.match(r"!\[(.*?)\]\((.+?)\)", ln)
        if m:
            p = os.path.join(out_dir, m.group(2))
            if os.path.exists(p):
                with open(p, "rb") as f:
                    out.append(f'<figure><img alt="{html.escape(m.group(1))}" src="data:image/png;base64,'
                               f'{base64.b64encode(f.read()).decode()}"></figure>')
            i += 1
            continue
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[-| ]+\|$", lines[i + 1]):
            head = [c.strip() for c in ln.strip("|").split("|")]
            j, body = i + 2, []
            while j < len(lines) and lines[j].startswith("|"):
                body.append([c.strip() for c in lines[j].strip("|").split("|")])
                j += 1
            out.append('<div class="tw"><table' + (' class="txt"' if len(head) == 2 else '') + '><thead><tr>' + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body) + "</tbody></table></div>")
            i = j
            continue
        m = re.match(r"^(#{1,3}) (.*)", ln)
        if m:
            out.append(f"<h{len(m.group(1))}>{inline(m.group(2))}</h{len(m.group(1))}>")
        elif ln.startswith("- "):
            j, items = i, []
            while j < len(lines) and lines[j].startswith("- "):
                items.append(f"<li>{inline(lines[j][2:])}</li>")
                j += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            i = j
            continue
        elif ln.strip():
            out.append(f"<p>{inline(ln)}</p>")
        i += 1
    css = ("body{font:15px/1.55 system-ui,-apple-system,'Segoe UI',sans-serif;color:#191919;background:#fff;max-width:980px;"
           "margin:0 auto;padding:28px 20px 60px}h1{font-size:24px}h2{font-size:18px;margin-top:34px;border-bottom:1px solid #e6e6e6;"
           "padding-bottom:6px}h3{font-size:15px;margin-top:22px}table{border-collapse:collapse;font-size:13.5px;width:100%}"
           "th,td{padding:6px 10px;border-bottom:1px solid #e6e6e6;text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}table.txt th,table.txt td{text-align:left;white-space:normal}"
           "td:nth-child(2):not(:last-child){}thead th{color:#666;font-weight:600;border-bottom:2px solid #d0d0d0}.tw{overflow-x:auto}"
           "pre{background:#f5f5f3;padding:12px 14px;border-radius:8px;overflow-x:auto;font-size:12.5px;white-space:pre-wrap;word-break:break-word}"
           "code{background:#f0f0ee;padding:1px 5px;border-radius:4px;font-size:.92em}figure{margin:18px 0}img{max-width:100%}"
           "li{margin:5px 0}p{margin:10px 0}"
           "@media(prefers-color-scheme:dark){body{background:#191919;color:#efefef}pre,code{background:#262626}"
           "th,td{border-color:#333}thead th{color:#9c9c9c;border-color:#444}h2{border-color:#333}figure{background:#fff;border-radius:8px;padding:8px}}")
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>squeezer benchmark - {html.escape(meta['model'])}</title><style>{css}{EXPLORER_CSS}</style>" + "\n".join(out) + "</html>")


def print_table(overall, versus):
    hdr = f"{'condition':<18}{'valid':>7}{'tokens':>8}{'write s':>9}{'read s':>8}{'total s':>9}{'tok/s':>7}{'agree':>7}   vs json_schema"
    print("\n" + hdr + "\n" + "-" * (len(hdr) + 14))
    for c, o in overall.items():
        v = versus.get((c, "json_schema"))
        tail = (f"tokens {saved(v['out_tokens_saved'], 'fewer')}, write {f2(v['write_s_x'])}x, total {f2(v['total_s_x'])}x" if v else "")
        print(f"{(c + ('*' if o['own_tasks'] else '')):<18}{o['valid']:>4}/{o['n']:<2}{f1(o['out_tokens']):>8}{f2(o['write_s']):>9}{f2(o['read_s']):>8}"
              f"{f2(o['total_s']):>9}{f1(o['tok_s']):>7}{('-' if o['agree'] is None else format(o['agree'] * 100, '.0f') + '%'):>7}   {tail}")


def cmd_bench(args):
    conds = [c.strip() for c in (args.conditions or ",".join(DEFAULT_CONDITIONS)).split(",") if c.strip()]
    bad = [c for c in conds if c not in CONDITIONS]
    if bad:
        raise SystemExit(f"Unknown condition(s) {bad}. Choose from: {', '.join(CONDITIONS)}")
    if args.no_controls:
        conds = [c for c in conds if c not in CONTROLS]
    tasks = build_tasks(args)
    cfg = load_config()
    default_url = "http://127.0.0.1:8080"
    own = bool(args.llama_server or args.model_spec or args.pick_model)
    if not own and not args.server:                           # nothing said: use what runs, else start our own
        if server_answers(default_url):
            print(f"Using the server already running at {default_url} (pass --model or --pick-model to start your own).")
            args.server = default_url
        else:
            own = True
    if own:
        exe, why = find_llama_server(cfg, args.llama_server)
        if not exe:
            exe, why = offer_install(cfg), "just installed"
        print(f"llama-server: {exe}  ({why})")
        if cfg.get("llama_server") != exe:
            cfg["llama_server"] = exe
            save_config(cfg)
        if args.model_spec:
            model = resolve_model(args.model_spec, find_models(cfg))
            if args.set_default:
                cfg["model"] = model
                save_config(cfg)
                print("Saved as the default model.")
        elif args.pick_model:
            model = pick_model(find_models(cfg), cfg)
        else:
            model = default_model(cfg) or pick_model(
                find_models(cfg), cfg, "No default model yet - choose one (it is remembered). Models on this machine")
        print(f"Model: {model}")
        srv, mtp_on = launch_llama(exe, model, args.ctx, args.ngl, args.server_args or "", cfg, args.mtp,
                                   key=args.api_key, thinking=args.thinking, timeout=args.timeout)
        if mtp_on:
            print("  multi-token-prediction drafts are on (this model carries them): faster writing, same answers. "
                  "--mtp off turns them off.")
    else:
        srv = Server(args.server, args.api_key, args.model_name, args.thinking, args.timeout)
    try:
        srv.probe()
        if "json_schema" in conds and not srv.schema_style:
            print("NOTE: this server has no JSON-schema response format - the json_schema control is skipped.")
            conds = [c for c in conds if c != "json_schema"]
        tokenizer = srv.count if srv.tok_path else None
        print(f"Server: {srv.kind} at {srv.url} · model {os.path.basename(str(srv.model))} · "
              f"tokenizer route: {srv.tok_path or 'none (short keys are estimated)'}")
        print(f"{len(tasks)} tasks × {len(conds)} conditions × {args.repeats} run(s) = "
              f"{len(tasks) * len(conds) * args.repeats} calls\nWarm-up ...", flush=True)
        srv.call(messages_for(tasks[0], conds[0] if CONDITIONS[conds[0]][0] == "free" else "free", None), {}, 16)
        recs, k, total, t_all = [], 0, len(tasks) * len(conds) * args.repeats, time.time()
        for rep in range(args.repeats):
            for i, t in enumerate(tasks):
                rot = (i + rep) % len(conds)
                for c in conds[rot:] + conds[:rot]:
                    k += 1
                    r = run_one(srv, t, c, args, tokenizer)
                    r["rep"] = rep
                    recs.append(r)
                    left = (time.time() - t_all) / k * (total - k)
                    print(f"  [{k:>3}/{total}] {t['name']:<10} {c:<17} "
                          + (f"{r['out_tokens'] or 0:>5} tok  write {r['write_s']:6.2f} s  total {r['total_s']:6.2f} s  "
                             + ("ok" if r["valid"] else "INVALID: " + str(r["problem"])[:60]) if not r["error"]
                             else "ERROR " + r["error"][:80]) + f"   (~{left:.0f} s left)", flush=True)
        cell, overall, versus = summarize(recs, tasks, conds)
        enc = encodings_table(srv, recs, tasks, tokenizer)
    finally:
        srv.stop()
    out_dir = args.out or f"squeezer_bench_{time.strftime('%Y%m%d_%H%M%S')}"
    os.makedirs(out_dir, exist_ok=True)
    meta = {"time": time.strftime("%Y-%m-%d %H:%M"), "model": os.path.basename(str(srv.model)), "server_kind": srv.kind,
            "repeats": args.repeats, "temperature": args.temperature, "max_tokens": args.max_tokens,
            "timing_source": recs[0]["timing_source"] if recs else "?", "squeezer": __version__,
            "conditions": conds, "tasks": [t["name"] for t in tasks], "server_info": srv.info}
    figs, fig_note = make_figures(out_dir, cell, overall, versus, tasks, conds, enc)
    md = write_report(out_dir, meta, recs, tasks, conds, cell, overall, versus, enc, figs, fig_note)
    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "overall": overall,
                   "versus": {f"{c} vs {b}": v for (c, b), v in versus.items()},
                   "per_task": {f"{t}|{c}": v for (t, c), v in cell.items()},
                   "encodings": {"forms": enc[0], "rows": enc[1], "model_tokenizer": enc[2]},
                   "runs": recs}, f, indent=1, ensure_ascii=False, default=str)
    with open(os.path.join(out_dir, "runs.csv"), "w", newline="", encoding="utf-8") as f:
        cols = ["task", "condition", "rep", "valid", "parsed", "out_tokens", "prompt_tokens", "read_s", "write_s",
                "total_s", "chars", "short_keys", "grammar_chars", "build_ms", "finish", "problem"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(recs)
    print_table(overall, versus)
    print("\nFindings")
    for x in findings(overall, versus, conds, enc):
        print("  - " + re.sub(r"\*\*|`", "", x))
    if fig_note:
        print("\n" + fig_note)
    print(f"\nReport: {os.path.join(out_dir, 'report.html')}  (also summary.md, results.json, runs.csv"
          + (f", {len(figs)} figures" if figs else "") + ")")
    return out_dir


def cmd_grammar(args):
    sq = Squeezer(load_schema_arg(args.schema), args.format, args.short_keys)
    if sq.note:
        print("# add to the prompt:\n# " + sq.note.replace("\n", "\n# ") + "\n")
    print(sq.grammar)


def cmd_selftest(_args):
    """Round trips on the built-in schemas - no server needed."""
    sample = {"string": "text", "integer": 3, "number": 1.5, "boolean": True}

    def fake(s):
        if "enum" in s:
            return s["enum"][-1]
        if s.get("type") == "object":
            return {k: fake(v) for k, v in s["properties"].items()}
        if s.get("type") == "array":
            return [fake(s["items"]) for _ in range(2)]
        return sample[s["type"]]
    n = 0
    for t in BUILTIN_TASKS:
        want = fake(t["schema"])
        assert not validate(want, t["schema"]), validate(want, t["schema"])
        for fmt in ("json", "compact", "relaxed"):
            for short in ("off", "auto", "all"):
                sq = Squeezer(t["schema"], fmt, short)
                assert sq.parse(sq.encode(want)) == want, (t["name"], fmt, short)
                if sq.grammar:
                    assert sq.grammar.startswith("root ::=")
                n += 1
    assert loads('{a:[x y,"q,r"],b:true,c:-1.5e3,d:null}') == {"a": ["x y", "q,r"], "b": True, "c": -1500.0, "d": None}
    assert runaway_text("ab" * 200) and not runaway_text("the quick brown fox " + "x" * 10)
    assert validate({"urgency": 9}, BUILTIN_TASKS[0]["schema"])
    print(f"selftest ok: {n} schema × format × short-key round trips")


# =====================================================================================================================
# COMPARE - the same tasks through other engines and other ways of decoding
# =====================================================================================================================
COMPARE_ENV = os.path.join(CONFIG_DIR, "compare-env")
MODELS_DIR = os.path.join(CONFIG_DIR, "models")
DEFAULT_GGUF = ("qwen2.5-1.5b-instruct-q4_k_m.gguf",
                "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf", "1.1 GB")
VLLM_MODEL_MAC, VLLM_MODEL_OTHER = "mlx-community/Qwen2.5-1.5B-Instruct-4bit", "Qwen/Qwen2.5-1.5B-Instruct"
VLLM_MODEL_MAC_FALLBACK = "Qwen/Qwen3.5-0.8B"                   # the model vllm-metal's own examples start with
GROUPS = {"inproc": "llama.cpp, in this process", "server": "llama-server", "ollama": "Ollama", "vllm": "vLLM server",
          "endpoint": "Your endpoint"}
# name: (group, kind, what it is). The first engine of a group that is marked control is what the others are compared with.
ENGINES = {
    "free":                       ("inproc", "free", "no constraint at all: the schema is only in the prompt"),
    "llama.cpp schema":           ("inproc", "gbnf-schema", "llama.cpp's own JSON-schema grammar, its usual whitespace rule (control)"),
    "outlines":                   ("inproc", "outlines", "Outlines with its defaults"),
    "xgrammar":                   ("inproc", "xgr:any", "XGrammar as vLLM sets it by default (whitespace allowed)"),
    "xgrammar no-ws":             ("inproc", "xgr:tight", "XGrammar as vLLM sets it with disable_any_whitespace"),
    "guidance":                   ("inproc", "llg:flex", "llguidance as vLLM sets it by default (whitespace allowed)"),
    "guidance no-ws":             ("inproc", "llg:tight", "llguidance as vLLM sets it with disable_any_whitespace"),
    "guidance + ff":              ("inproc", "llg:flex:ff", "llguidance, forced tokens added in one batch (fast-forward)"),
    "guidance no-ws + ff":        ("inproc", "llg:tight:ff", "llguidance without whitespace, forced tokens fast-forwarded"),
    "outlines no-ws":             ("inproc", "outlines:tight", "Outlines with its whitespace setting set to none"),
    "outlines llguidance":        ("inproc", "outlines:llg", "Outlines with its llguidance backend in place of its own"),
    "guidance library":           ("inproc", "glib:off", "the Guidance library itself on llama.cpp, no whitespace, fast-forwarding off"),
    "guidance library + ff":      ("inproc", "glib:ff", "the Guidance library with its own fast-forwarding on (its default)"),
    "squeezer compact":           ("inproc", "sq:compact:off", "squeezer grammar, ordinary keys"),
    "squeezer compact+short":     ("inproc", "sq:compact:auto", "squeezer grammar, short keys"),
    "squeezer relaxed+short":     ("inproc", "sq:relaxed:auto", "squeezer relaxed form, short keys"),
    "server: json_schema":        ("server", "json_schema", "llama-server's ordinary JSON-schema mode (control)"),
    "server: compact":            ("server", "compact", "squeezer grammar sent to llama-server"),
    "server: compact+short":      ("server", "compact+short", "squeezer grammar and short keys on llama-server"),
    "server: relaxed+short":      ("server", "relaxed+short", "squeezer relaxed form and short keys on llama-server"),
    "server+ngram: json_schema":  ("server", "spec:json_schema", "JSON-schema mode with draft-free speculative decoding (n-gram lookup)"),
    "server+ngram: compact":      ("server", "spec:compact", "squeezer grammar with n-gram speculative decoding"),
    "server+ngram: compact+short": ("server", "spec:compact+short", "squeezer grammar, short keys and n-gram speculative decoding"),
    "ollama: free":               ("ollama", "free", "Ollama with the schema only in the prompt"),
    "ollama: json_schema":        ("ollama", "json", "Ollama's structured output: the schema in `format` (control)"),
    "ollama: short keys":         ("ollama", "shortjson", "Ollama's structured output with squeezer short keys (Ollama takes no grammar)"),
    "ollama: json_schema, no drafts": ("ollama", "nodraft:json", "the same structured output with Ollama's drafts turned off (draft_num_predict 0)"),
    "server+mtp: json_schema":    ("server", "mtp:json_schema", "JSON-schema mode with the model's own multi-token-prediction drafts (--spec-type draft-mtp)"),
    "server+mtp: compact+short":  ("server", "mtp:compact+short", "squeezer grammar and short keys with multi-token-prediction drafts"),
    "server+mtp: relaxed+short":  ("server", "mtp:relaxed+short", "squeezer relaxed form and short keys with multi-token-prediction drafts"),
    "server+ff: compact":         ("server", "ilv", "compact JSON with fast-forwarding done from this side: forced text is sent as prompt, only values are generated"),
    "server+mtp: compact":        ("server", "mtp:compact", "squeezer grammar with multi-token-prediction drafts"),
    "server+mtp+ff: compact":     ("server", "mtp:ilv", "fast-forwarding and multi-token-prediction drafts together"),
    "instructor: json_schema":    ("server", "lib:instructor:json", "Instructor in JSON_SCHEMA mode against llama-server"),
    "instructor: tools":          ("server", "lib:instructor:tools", "Instructor in TOOLS mode (a tool call) against llama-server"),
    "outlines client: json_schema": ("server", "lib:outlines:json", "Outlines used as a client of llama-server (it sends the schema; the server constrains)"),
    "instructor+mtp: json_schema": ("server", "mtp:lib:instructor:json", "Instructor in JSON_SCHEMA mode against llama-server with MTP drafts on"),
    "instructor+mtp: squeezer grammar": ("server", "mtp:lib:instructor:grammar", "Instructor with the squeezer's compact grammar passed through as an extra request field, MTP drafts on"),
    "outlines client+mtp: json_schema": ("server", "mtp:lib:outlines:json", "Outlines as a client of llama-server with MTP drafts on"),
    "server+mtp+ngram: json_schema": ("server", "mtpng:json_schema", "JSON-schema mode with both kinds of drafts: multi-token prediction and n-gram lookup"),
    "server+mtp+ngram: compact+short": ("server", "mtpng:compact+short", "squeezer grammar and short keys with both kinds of drafts"),
    "vllm: json_schema":          ("vllm", "json", "vLLM's ordinary JSON-schema mode (control)"),
    "vllm: compact":              ("vllm", "sq:compact:off", "squeezer grammar sent to vLLM (its default backend)"),
    "vllm: compact+short":        ("vllm", "sq:compact:auto", "squeezer grammar and short keys on vLLM (default backend)"),
    "vllm: relaxed+short":        ("vllm", "sq:relaxed:auto", "squeezer relaxed form and short keys on vLLM (default backend)"),
    "vllm no-ws: json_schema":    ("vllm", "nows:json", "vLLM's JSON-schema mode with disable_any_whitespace"),
    "vllm no-ws: short keys":     ("vllm", "nows:shortjson", "the same with squeezer short keys: no custom grammar needed"),
    "vllm guidance: compact":     ("vllm", "gd:sq:compact:off", "squeezer grammar on vLLM's guidance backend"),
    "vllm guidance: compact+short": ("vllm", "gd:sq:compact:auto", "squeezer grammar and short keys on vLLM's guidance backend"),
    "vllm guidance: relaxed+short": ("vllm", "gd:sq:relaxed:auto", "squeezer relaxed form and short keys on vLLM's guidance backend"),
    "vllm mtp: json_schema":      ("vllm", "mtp:json", "vLLM with multi-token-prediction drafts: JSON-schema mode, guidance backend, no whitespace"),
    "vllm mtp: short keys":       ("vllm", "mtp:shortjson", "the same with squeezer short keys"),
    "vllm mtp: compact+short":    ("vllm", "mtp:sq:compact:auto", "squeezer grammar and short keys on vLLM with multi-token-prediction drafts"),
    "vllm mtp: relaxed+short":    ("vllm", "mtp:sq:relaxed:auto", "squeezer relaxed form and short keys on vLLM with multi-token-prediction drafts"),
    "vllm ngram: json_schema":    ("vllm", "ng:json", "vLLM with n-gram drafts: JSON-schema mode, guidance backend, no whitespace"),
    "vllm ngram: compact+short":  ("vllm", "ng:sq:compact:auto", "squeezer grammar and short keys on vLLM with n-gram drafts"),
    "endpoint: free":             ("endpoint", "free", "your endpoint with the schema only in the prompt"),
    "endpoint: json_schema":      ("endpoint", "json", "your endpoint's JSON-schema mode (control)"),
    "endpoint: short keys":       ("endpoint", "shortjson", "its JSON-schema mode with squeezer short keys"),
    "endpoint: compact":          ("endpoint", "sq:compact:off", "squeezer grammar, if the endpoint takes one"),
    "endpoint: compact+short":    ("endpoint", "sq:compact:auto", "squeezer grammar and short keys, if the endpoint takes a grammar"),
    "endpoint: relaxed+short":    ("endpoint", "sq:relaxed:auto", "squeezer relaxed form and short keys, if the endpoint takes a grammar"),
}
PRESETS = {   # shorthand for --engines
    "drafts": ["server: json_schema", "server: compact+short", "server: relaxed+short",
               "server+mtp: json_schema", "server+mtp: compact+short", "server+mtp: relaxed+short",
               "server+mtp+ngram: json_schema", "server+mtp+ngram: compact+short",
               "ollama: json_schema", "ollama: short keys",
               "vllm: json_schema", "vllm no-ws: json_schema", "vllm no-ws: short keys",
               "vllm guidance: compact+short", "vllm guidance: relaxed+short",
               "vllm mtp: json_schema", "vllm mtp: short keys", "vllm mtp: compact+short", "vllm mtp: relaxed+short"],
}
PRESETS["round2"] = ["llama.cpp schema", "guidance no-ws", "guidance no-ws + ff", "guidance library", "guidance library + ff",
                     "squeezer compact+short",
                     "ollama: json_schema", "ollama: json_schema, no drafts",
                     "vllm: json_schema", "vllm no-ws: json_schema", "vllm guidance: compact+short",
                     "vllm ngram: json_schema", "vllm ngram: compact+short"]
PRESETS["round3"] = ["server: json_schema", "server: compact", "server: compact+short", "server+ff: compact",
                     "server+mtp: json_schema", "server+mtp: compact", "server+mtp: compact+short", "server+mtp+ff: compact"]
PRESETS["libs"] = ["llama.cpp schema", "guidance no-ws", "outlines", "outlines no-ws", "outlines llguidance", "guidance library + ff",
                   "server: json_schema", "server: compact", "instructor: json_schema", "instructor: tools",
                   "outlines client: json_schema",
                   "server+mtp: json_schema", "server+mtp: compact", "server+mtp: compact+short",
                   "instructor+mtp: json_schema", "instructor+mtp: squeezer grammar", "outlines client+mtp: json_schema"]
GROUP_CONTROL = {"inproc": "llama.cpp schema", "server": "server: json_schema", "ollama": "ollama: json_schema",
                 "vllm": "vllm: json_schema", "endpoint": "endpoint: json_schema"}
LLAMACPP_SPACE = r'space ::= | " " | "\n"{1,2} [ \t]{0,20}'           # llama.cpp's current converter rules, for the
LLAMACPP_CHAR = r'char ::= [^"\\\x7F\x00-\x1F] | [\\] (["\\bfnrt] | "u" [0-9a-fA-F]{4})'   # binding's older converter


def _say(msg=""):
    print(msg, flush=True)


def _ask(question, yes):
    """A yes/no question; --yes answers it; without a terminal the answer is no."""
    if yes:
        _say(question + " yes (--yes)")
        return True
    if not sys.stdin.isatty():
        _say(question + " no (not a terminal; pass --yes to allow installs)")
        return False
    return input(question + " [Y/n] ").strip().lower() in ("", "y", "yes")


def _ram_gb():
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
    except (ValueError, OSError, AttributeError):
        return 0.0


def _rss_gb(pid):
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
        return int(out.strip() or 0) / 2 ** 20
    except Exception:
        return 0.0


def _chip():
    try:
        if platform.system() == "Darwin":
            return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        pass
    return ""


def _is_apple_silicon():
    return platform.system() == "Darwin" and platform.machine() == "arm64"


# ---------------------------------------------------------------------------------------------------------------------
# setting up: a private Python environment for the engines, so nothing is installed into yours
def _env_python():
    return os.path.join(COMPARE_ENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(COMPARE_ENV, "bin", "python")


def _base_python():
    """A Python to build the environment from: 3.12 / 3.11 / 3.10 if present (most ready-made wheels), else this one."""
    for name in ("python3.12", "python3.11", "python3.10"):
        p = shutil.which(name)
        if p:
            return p
    return sys.executable


def _has_modules(py, names):
    code = "import importlib.util,json;print(json.dumps({n:bool(importlib.util.find_spec(n)) for n in %r}))" % (list(names),)
    try:
        out = subprocess.run([py, "-c", code], capture_output=True, text=True, timeout=120).stdout
        return json.loads(out.strip().splitlines()[-1])
    except Exception:
        return {n: False for n in names}


def _pip(py, pkgs, log, env=None):
    cmd = [py, "-m", "pip", "install", "--disable-pip-version-check"] + pkgs
    with open(log, "a", encoding="utf-8") as f:
        f.write("\n$ " + " ".join(cmd) + "\n")
        f.flush()
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, env=env).returncode == 0


def _install_llama_cpp_python(py, log):
    """The llama.cpp binding: a ready-made wheel where one exists (Metal on a Mac), else built from source."""
    base = "https://abetlen.github.io/llama-cpp-python/whl/"
    index = base + ("metal" if platform.system() == "Darwin" else "cpu")
    if _pip(py, ["llama-cpp-python", "--only-binary=:all:", "--extra-index-url", index], log):
        return True
    _say("    no ready-made wheel for this Python - building from source (a few minutes; needs a C++ compiler"
         + (": xcode-select --install" if platform.system() == "Darwin" else "") + ")")
    env = dict(os.environ)
    if platform.system() == "Darwin":
        env["CMAKE_ARGS"] = (env.get("CMAKE_ARGS", "") + " -DGGML_METAL=on").strip()
    return _pip(py, ["llama-cpp-python"], log, env)


PY_ENGINES = [   # (module, pip packages or installer, what for)
    ("numpy", ["numpy"], "everything"),
    ("matplotlib", ["matplotlib"], "the report's figures"),
    ("pydantic", ["pydantic"], "pydantic schemas"),
    ("llama_cpp", _install_llama_cpp_python, "the in-process llama.cpp engines"),
    ("llguidance", ["llguidance"], "llguidance (vLLM's 'guidance' backend) and fast-forwarding"),
    ("xgrammar", ["xgrammar"], "XGrammar (vLLM's default backend)"),
    ("outlines", ["outlines", "numba"], "Outlines"),
    ("guidance", ["guidance"], "the Guidance library (its own fast-forwarding)"),
    ("instructor", ["instructor", "openai"], "Instructor"),
]


def compare_setup(args):
    """Make (or reuse) the private environment and install what is missing. -> its python."""
    py = _env_python()
    if not os.path.isfile(py):
        base = _base_python()
        _say(f"Engines go into a private Python environment so nothing is installed into yours:\n  {COMPARE_ENV}")
        if not _ask(f"Create it (from {os.path.basename(base)}) and install the engines there?", args.yes):
            raise SystemExit("Nothing installed. To use the Python you run this with as it is: add --no-install")
        os.makedirs(CONFIG_DIR, exist_ok=True)
        if subprocess.run([base, "-m", "venv", COMPARE_ENV]).returncode != 0:
            raise SystemExit(f"Could not create the environment with {base} -m venv")
        subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade", "pip"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = os.path.join(COMPARE_ENV, "install.log")
    have = _has_modules(py, [m for m, _p, _w in PY_ENGINES])
    missing = [(m, p, w) for m, p, w in PY_ENGINES if not have.get(m)]
    if missing:
        _say("To install into it: " + ", ".join(m for m, _p, _w in missing) + f"   (log: {log})")
        for m, how, what in missing:
            _say(f"  installing {m} - {what} ...")
            ok = how(py, log) if callable(how) else _pip(py, how, log)
            if not ok:
                _say(f"    FAILED - what needs {m} is skipped. See the end of {log}")
    return py


def _brew():
    return shutil.which("brew") if platform.system() == "Darwin" else None


def ensure_llama_server(args, cfg):
    """-> (path, note) or (None, why not)."""
    try:
        exe, why = find_llama_server(cfg, args.llama_server)
    except SystemExit as e:
        return None, str(e)
    if exe:
        return exe, why
    if args.no_install:
        return None, "llama-server not found and --no-install given"
    if _brew():
        if _ask("llama-server was not found. Install it with Homebrew (brew install llama.cpp)?", args.yes):
            if subprocess.run([_brew(), "install", "llama.cpp"]).returncode == 0:
                exe, why = find_llama_server(cfg)
                if exe:
                    return exe, "installed with Homebrew"
            _say("  Homebrew did not install it; trying llama.cpp's release download instead")
    if _ask(f"Download llama.cpp's official release build into {INSTALL_DIR}?", args.yes):
        try:
            return install_llama(cfg), "downloaded"
        except SystemExit as e:
            return None, str(e).splitlines()[0]
    return None, "llama-server not found, and installing it was declined"


def find_vllm(args, cfg):
    home = os.path.expanduser("~")
    for p in (args.vllm, cfg.get("vllm"), shutil.which("vllm"), os.path.join(home, ".venv-vllm-metal", "bin", "vllm"),
              "/opt/homebrew/bin/vllm", "/usr/local/bin/vllm", os.path.join(COMPARE_ENV, "bin", "vllm")):
        if p and os.path.isfile(os.path.expanduser(p)):
            return os.path.expanduser(p)
    return None


def ensure_vllm(args, cfg):
    """-> (path to the vllm command, note) or (None, why not). On a Mac this is vllm-metal (Apple Silicon, macOS 15+)."""
    exe = find_vllm(args, cfg)
    if exe:
        return exe, "found"
    if args.no_install:
        return None, "vllm not found and --no-install given"
    if platform.system() == "Darwin":
        if not _is_apple_silicon():
            return None, "vLLM on a Mac needs Apple Silicon (vllm-metal); this is an Intel Mac"
        ver = tuple(int(x) for x in (platform.mac_ver()[0] or "0").split(".")[:1])
        if ver and ver[0] < 15:
            return None, f"vllm-metal needs macOS 15 or later; this is macOS {platform.mac_ver()[0]}"
        if _brew():
            if not _ask("vLLM was not found. Install vllm-metal with Homebrew (taps vllm-project/vllm-metal)?", args.yes):
                return None, "installing vLLM was declined"
            ok = subprocess.run([_brew(), "tap", "vllm-project/vllm-metal", "https://github.com/vllm-project/vllm-metal"]).returncode == 0 \
                and subprocess.run([_brew(), "install", "vllm-project/vllm-metal/vllm-metal"]).returncode == 0
            exe = find_vllm(args, cfg)
            if ok and exe:
                return exe, "installed with Homebrew (vllm-metal)"
            _say("\nHomebrew could not install vllm-metal (its output is above).")
            lead = "Try vllm-metal's own installer instead? It makes ~/.venv-vllm-metal and does not use Homebrew."
        else:
            lead = "vLLM was not found and Homebrew is not installed. Run vllm-metal's own installer?"
        cmd = "curl -fsSL https://raw.githubusercontent.com/vllm-project/vllm-metal/main/install.sh | bash -s -- --stable"
        if not _ask(f"{lead}\n  {cmd}\n ", args.yes):
            return None, "vllm-metal could not be installed with Homebrew, and its own installer was declined" if _brew() \
                else "installing vLLM was declined"
        ok = subprocess.run(["bash", "-c", cmd]).returncode == 0
        exe = find_vllm(args, cfg)
        return (exe, "installed with vllm-metal's installer") if exe else \
            (None, "vllm-metal's installer did not produce a vllm command" + ("" if ok else " (it reported an error)"))
    if platform.system() == "Linux" and shutil.which("nvidia-smi"):
        if not _ask("vLLM was not found. Install it with pip into the private environment (several GB)?", args.yes):
            return None, "installing vLLM was declined"
        if _pip(_env_python(), ["vllm"], os.path.join(COMPARE_ENV, "install.log")):
            exe = find_vllm(args, cfg)
            if exe:
                return exe, "installed with pip"
        return None, "pip could not install vllm - see install.log in the private environment"
    return None, "no vLLM build for this machine (it needs Apple Silicon with macOS 15+, or Linux with an NVIDIA GPU)"


def ensure_gguf(args, cfg):
    if args.model_spec:
        return resolve_model(args.model_spec, find_models(cfg))
    m = default_model(cfg)
    if m:
        return m
    dest = os.path.join(MODELS_DIR, DEFAULT_GGUF[0])
    if os.path.isfile(dest):
        return dest
    models = find_models(cfg)
    if models and sys.stdin.isatty() and not args.yes:
        return pick_model(models, cfg, "No default model yet - choose one (it is remembered). Models on this machine")
    if args.no_install or not _ask(f"No model chosen. Download a small test model ({DEFAULT_GGUF[0]}, {DEFAULT_GGUF[2]})?", args.yes):
        raise SystemExit("No model. Pass one: --model path/to/model.gguf")
    os.makedirs(MODELS_DIR, exist_ok=True)
    _download(DEFAULT_GGUF[1], dest)
    return dest


# ---------------------------------------------------------------------------------------------------------------------
# the in-process worker: one llama.cpp model, one greedy decoding loop, and a different constraint per engine
def _compare_worker(job_file):
    import ctypes
    import numpy as np
    import llama_cpp
    from llama_cpp import Llama
    with open(job_file, encoding="utf-8") as f:
        job = json.load(f)
    if job.get("lib") == "guidance":
        return _guidance_lib_worker(job)
    llm = Llama(job["model"], n_ctx=job["ctx"], n_gpu_layers=job["ngl"], n_threads=job.get("threads") or None,
                n_batch=512, verbose=False, seed=1)
    vocab = llama_cpp.llama_model_get_vocab(llm.model)
    nv = llama_cpp.llama_vocab_n_tokens(vocab)
    eog = [t for t in range(nv) if llama_cpp.llama_vocab_is_eog(vocab, t)] if nv < 400000 else [llm.token_eos()]
    eog_set = set(eog)

    def tok_count(texts):
        return [len(llm.tokenize(t.encode("utf-8"), add_bos=False, special=False)) for t in texts]

    def prompt_tokens(msgs):
        from llama_cpp.llama_chat_format import Jinja2ChatFormatter
        tpl = (llm.metadata or {}).get("tokenizer.chat_template")
        if tpl:
            def piece(t):
                try:
                    return llm._model.token_get_text(t) if t is not None and t >= 0 else ""
                except Exception:
                    return ""
            try:
                r = Jinja2ChatFormatter(template=tpl, eos_token=piece(llm.token_eos()),
                                        bos_token=piece(llm.token_bos()))(messages=msgs, enable_thinking=False)
                return llm.tokenize(r.prompt.encode("utf-8"), add_bos=not r.added_special, special=True)
            except Exception:
                pass
        text = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in msgs) + "<|im_start|>assistant\n"
        return llm.tokenize(text.encode("utf-8"), add_bos=False, special=True)

    def last_logits():
        return np.ctypeslib.as_array(llama_cpp.llama_get_logits_ith(llm.ctx, -1), shape=(nv,))

    def sync():
        """GPU backends (Metal) return from eval before the work is finished; wait for it, so that reading the
        prompt, running the model and checking the constraint are each timed as what they are."""
        try:
            llama_cpp.llama_synchronize(llm.ctx)
        except Exception:
            llama_cpp.llama_get_logits_ith(llm.ctx, -1)

    class Free:
        def forced(self):
            return []

        def pick(self, logits, toks):
            return int(np.argmax(logits))

        def accept(self, tk):
            pass

        def done(self):
            return False

    class Gbnf(Free):
        """llama.cpp's own grammar sampler, the way llama-server uses it: test the favourite token first, and only
        run the grammar over the whole vocabulary when that one is not allowed."""
        def __init__(self, grammar):
            self.s = llama_cpp.llama_sampler_init_grammar(vocab, grammar.encode("utf-8"), b"root")
            if not self.s:
                raise ValueError("llama.cpp could not parse the grammar")
            self.one = (llama_cpp.llama_token_data * 1)()
            self.full = np.zeros(nv, dtype=np.dtype([("id", np.intc), ("logit", np.single), ("p", np.single)], align=True))
            self.full["id"] = np.arange(nv, dtype=np.intc)

        def pick(self, logits, toks):
            tk = int(np.argmax(logits))
            self.one[0].id, self.one[0].logit, self.one[0].p = tk, 1.0, 0.0
            arr = llama_cpp.llama_token_data_array(data=self.one, size=1, selected=-1, sorted=False)
            llama_cpp.llama_sampler_apply(self.s, ctypes.byref(arr))
            if self.one[0].logit == -np.inf:
                self.full["logit"] = logits
                arr = llama_cpp.llama_token_data_array(data=self.full.ctypes.data_as(llama_cpp.llama_token_data_p),
                                                       size=nv, selected=-1, sorted=False)
                llama_cpp.llama_sampler_apply(self.s, ctypes.byref(arr))
                tk = int(self.full["id"][int(np.argmax(self.full["logit"]))])
            return tk

        def accept(self, tk):
            llama_cpp.llama_sampler_accept(self.s, tk)

        def __del__(self):
            try:
                llama_cpp.llama_sampler_free(self.s)
            except Exception:
                pass

    shared = {}

    class Llg(Free):
        def __init__(self, schema, flexible, ff):
            import llguidance
            import llguidance.llamacpp
            import llguidance.numpy
            if "llg" not in shared:
                shared["llg"] = llguidance.llamacpp.lltokenizer_from_vocab(vocab)
            self.np_ = llguidance.numpy
            g = llguidance.LLMatcher.grammar_from_json_schema(json.dumps(schema), defaults={"whitespace_flexible": flexible})
            self.m = llguidance.LLMatcher(shared["llg"], g)
            err = self.m.get_error()
            if err:
                raise ValueError(err)
            self.mask = self.np_.allocate_token_bitmask(1, shared["llg"].vocab_size)
            self.ff = ff

        def forced(self):
            if not self.ff:
                return []
            ff = list(self.m.compute_ff_tokens())
            if ff:
                self.m.consume_tokens(ff)
            return ff

        def pick(self, logits, toks):
            lg = np.array(logits, dtype=np.float32)
            self.np_.fill_next_token_bitmask(self.m, self.mask, 0)
            self.np_.apply_token_bitmask_inplace(lg, self.mask[0])
            return int(np.argmax(lg))

        def accept(self, tk):
            self.m.consume_token(tk)

        def done(self):
            return self.m.is_stopped()

    class Xgr(Free):
        def __init__(self, schema, any_ws):
            import xgrammar as xgr
            if "xgr" not in shared:
                buf = ctypes.create_string_buffer(8192)
                pieces = []
                for i in range(nv):
                    n = llama_cpp.llama_token_to_piece(vocab, i, buf, 8192, 0, False)
                    pieces.append(bytes(buf[:max(n, 0)]))
                info = xgr.TokenizerInfo(pieces, vocab_type=xgr.VocabType.RAW, vocab_size=nv, stop_token_ids=eog)
                shared["xgr"] = xgr.GrammarCompiler(info)
            self.xgr = xgr
            cg = shared["xgr"].compile_json_schema(json.dumps(schema), any_whitespace=any_ws,
                                                   separators=None if any_ws else (",", ":"))
            self.m = xgr.GrammarMatcher(cg)
            self.mask = xgr.allocate_token_bitmask(1, nv)

        def pick(self, logits, toks):
            import torch
            lg = np.array(logits, dtype=np.float32)
            self.m.fill_next_token_bitmask(self.mask, 0)
            self.xgr.apply_token_bitmask_inplace(torch.from_numpy(lg).unsqueeze(0), self.mask)
            return int(np.argmax(lg))

        def accept(self, tk):
            if not self.m.accept_token(tk):
                raise RuntimeError("xgrammar rejected a token it had allowed")

        def done(self):
            return self.m.is_terminated()

    class Outl(Free):
        def __init__(self, schema, variant=""):
            import outlines
            from outlines.types import JsonSchema
            if "outlines" not in shared:
                shared["outlines"] = outlines.from_llamacpp(llm)
            js = JsonSchema(json.dumps(schema), whitespace_pattern="") if variant == "tight" else JsonSchema(json.dumps(schema))
            self.p = outlines.Generator(shared["outlines"], js, **({"backend": "llguidance"} if variant == "llg" else {})).logits_processor
            self.p.reset()
            self.p(np.array([0], dtype=np.int64), np.zeros(nv, dtype=np.float32))   # first use compiles: keep that
            self.p.reset()                                                           #   out of the writing time

        def pick(self, logits, toks):
            lg = self.p(np.array(toks, dtype=np.int64), np.array(logits, dtype=np.float32))
            return int(np.argmax(np.asarray(lg).reshape(-1)))

    def llamacpp_schema_grammar(schema):
        from llama_cpp.llama_grammar import json_schema_to_gbnf
        g = json_schema_to_gbnf(json.dumps(schema))
        return "\n".join(LLAMACPP_SPACE if ln.startswith("space ::=") else LLAMACPP_CHAR if ln.startswith("char ::=") else ln
                         for ln in g.splitlines())

    def run(task, name, rep):
        kind = ENGINES[name][1]
        flat = task["flat"]
        sq, tail, shown, gchars = None, "", flat, 0
        rec = {"task": task["name"], "condition": name, "group": "inproc", "rep": rep, "text": "", "error": None,
               "finish": None, "valid": False, "parsed": False, "problem": None, "data": None, "out_tokens": 0,
               "prompt_tokens": 0, "read_s": 0.0, "write_s": 0.0, "total_s": 0.0, "constraint_s": 0.0, "passes": 0,
               "forced": 0, "build_ms": 0.0, "chars": 0, "layout_chars": 0, "short_keys": 0, "grammar_chars": 0,
               "timing_source": "in process", "prompt": ""}
        try:
            t0 = time.perf_counter()
            if kind == "free":
                con, tail = Free(), "Answer with the JSON object only."
            elif kind == "gbnf-schema":
                g = llamacpp_schema_grammar(flat)
                con, gchars = Gbnf(g), len(g)
            elif kind.startswith("outlines"):
                con = Outl(flat, kind.split(":")[1] if ":" in kind else "")
            elif kind.startswith("xgr"):
                con = Xgr(flat, kind == "xgr:any")
            elif kind.startswith("llg"):
                con = Llg(flat, ":flex" in kind, kind.endswith(":ff"))
            else:
                _, fmt, short = kind.split(":")
                sq = Squeezer(task["schema"], fmt, short, tok_count)
                con, tail, shown, gchars = Gbnf(sq.grammar), sq.note, sq.wire_schema, len(sq.grammar)
            rec["build_ms"] = (time.perf_counter() - t0) * 1000
            rec["grammar_chars"], rec["short_keys"] = gchars, len(sq.keys) if sq else 0
            user = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
                    f"{json.dumps(shown, ensure_ascii=False, separators=(',', ':'))}" + (f"\n\n{tail}" if tail else ""))
            rec["prompt"] = user
            pt = prompt_tokens([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
            limit = max(16, min(job["max_tokens"], job["ctx"] - len(pt) - 8))
            llm.reset()
            t0 = time.perf_counter()
            llm.eval(pt)
            sync()
            t1 = time.perf_counter()
            out, toks, fin = [], list(pt), "length"
            while len(out) < limit:
                a = time.perf_counter()
                ff = con.forced()
                rec["constraint_s"] += time.perf_counter() - a
                if ff:
                    ff = ff[:limit - len(out)]
                    llm.eval(ff)
                    sync()
                    out += ff
                    toks += ff
                    rec["forced"] += len(ff)
                    rec["passes"] += 1
                    continue
                if con.done():
                    fin = "stop"
                    break
                a = time.perf_counter()
                tk = con.pick(last_logits(), toks)
                rec["constraint_s"] += time.perf_counter() - a
                if tk in eog_set:
                    fin = "stop"
                    break
                a = time.perf_counter()
                con.accept(tk)
                rec["constraint_s"] += time.perf_counter() - a
                llm.eval([tk])
                sync()
                out.append(tk)
                toks.append(tk)
                rec["passes"] += 1
            t2 = time.perf_counter()
            text = llm.detokenize(out).decode("utf-8", "replace")
            rec.update(text=text, finish=fin, out_tokens=len(out), prompt_tokens=len(pt), read_s=t1 - t0,
                       write_s=t2 - t1, total_s=t2 - t0, chars=len(text), layout_chars=layout_chars(text.strip()))
        except Exception as e:
            rec["error"] = rec["problem"] = f"{type(e).__name__}: {e}"[:300]
            return rec
        try:
            data = free_parse(text) if kind == "free" else sq.decode(text) if sq else json.loads(text)
            rec["parsed"] = True
            errs = validate(data, flat)
            rec["valid"], rec["data"] = not errs, data
            rec["problem"] = "; ".join(errs[:3]) if errs else None
        except Exception as e:
            rec["problem"] = "cut off at max tokens" if fin == "length" else f"did not parse: {e}"[:200]
        return rec

    tasks = {t["name"]: t for t in job["tasks"]}
    done = set()
    if os.path.exists(job["out"]):
        with open(job["out"], encoding="utf-8") as f:
            done = {(r["task"], r["condition"], r["rep"]) for r in map(json.loads, f)}
    if job.get("warm"):
        llm.reset()
        llm.eval(llm.tokenize(b"Hello", add_bos=True)[:8])
    with open(job["out"], "a", encoding="utf-8") as f:
        for tname, ename, rep in job["pairs"]:
            if (tname, ename, rep) in done:
                continue
            rec = run(tasks[tname], ename, rep)
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            f.flush()


def _guidance_lib_worker(job):
    """The Guidance library end to end (its own model loading, prompt handling and decoding loop), once with
    fast-forwarding off and once with it on. One model load per setting."""
    import warnings
    warnings.filterwarnings("ignore")
    from guidance import models, system, user, assistant
    from guidance import json as gjson
    tasks = {t["name"]: t for t in job["tasks"]}
    done = set()
    if os.path.exists(job["out"]):
        with open(job["out"], encoding="utf-8") as f:
            done = {(r["task"], r["condition"], r["rep"]) for r in map(json.loads, f)}
    todo = [tuple(x) for x in job["pairs"] if tuple(x) not in done]
    with open(job["out"], "a", encoding="utf-8") as f:
        for ename in dict.fromkeys(e for _t, e, _r in todo):
            ff = ENGINES[ename][1].endswith(":ff")
            kw = {"n_ctx": job["ctx"], "n_gpu_layers": job["ngl"], "verbose": False}
            if job.get("threads"):
                kw["n_threads"] = job["threads"]
            base = models.LlamaCpp(job["model"], echo=False, enable_ff_tokens=ff, enable_backtrack=ff,
                                   enable_monitoring=False, **kw)
            for tname, e, rep in todo:
                if e != ename:
                    continue
                task = tasks[tname]
                flat = task["flat"]
                rec = _fail_rec(tname, ename, rep, None)
                rec.update(timing_source="in process (library)")
                user_text = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
                             f"{json.dumps(flat, ensure_ascii=False, separators=(',', ':'))}")
                rec["prompt"] = user_text
                try:
                    try:                                       # start every task with an empty cache: models with
                        import llama_cpp                       #   recurrent layers cannot drop part of a cached prompt,
                        eng = base._interpreter.engine         #   which the library otherwise does between prompts
                        llama_cpp.llama_memory_clear(llama_cpp.llama_get_memory(eng.model_obj.ctx), True)
                        eng._cached_token_ids = []
                    except Exception:
                        pass
                    u0 = base._get_usage()
                    t0 = time.perf_counter()
                    with system():
                        lm = base + SYSTEM
                    with user():
                        lm += user_text
                    t1 = time.perf_counter()
                    with assistant():
                        lm += gjson(name="out", schema=flat, temperature=0.0, max_tokens=job["max_tokens"],
                                    separators=(",", ":"))
                    t2 = time.perf_counter()
                    text = lm["out"] or ""
                    u = lm._get_usage()
                    d = lambda k: (getattr(u, k, 0) or 0) - (getattr(u0, k, 0) or 0)
                    ttft = (getattr(u, "ttft_ms", 0) or 0) / 1000
                    rec.update(text=text, finish="stop", out_tokens=d("output_tokens"), passes=d("forward_passes"),
                               forced=d("ff_tokens"), read_s=(t1 - t0) + min(ttft, t2 - t1), write_s=max(0.0, (t2 - t1) - ttft),
                               total_s=t2 - t0, chars=len(text), layout_chars=layout_chars(text.strip()),
                               constraint_s=sum(getattr(u, "mask_times_ms", None) or []) / 1000)
                    if rec["out_tokens"] >= job["max_tokens"]:
                        rec["finish"] = "length"
                    data = json.loads(text)
                    rec["parsed"] = True
                    errs = validate(data, flat)
                    rec["valid"], rec["data"] = not errs, data
                    rec["problem"] = "; ".join(errs[:3]) if errs else None
                except Exception as ex:
                    if not rec["text"]:
                        rec["error"] = f"{type(ex).__name__}: {ex}"[:300]
                    rec["problem"] = rec["error"] or ("cut off at max tokens" if rec["finish"] == "length"
                                                      else f"did not parse: {ex}"[:200])
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                f.flush()
            del base


def _fail_rec(tname, ename, rep, why):
    return {"task": tname, "condition": ename, "group": ENGINES[ename][0], "rep": rep, "text": "", "error": why, "finish": "error",
            "valid": False, "parsed": False, "problem": why, "data": None, "out_tokens": 0, "prompt_tokens": 0,
            "read_s": 0.0, "write_s": 0.0, "total_s": 0.0, "constraint_s": 0.0, "passes": 0, "forced": 0, "build_ms": 0.0,
            "chars": 0, "layout_chars": 0, "short_keys": 0, "grammar_chars": 0, "timing_source": "-", "prompt": ""}


def _line(r):
    if r.get("error"):
        return f"  {r['task']:<10} {r['condition']:<26} FAILED: {str(r['error'])[:70]}"
    return (f"  {r['task']:<10} {r['condition']:<26} {r['out_tokens']:>5} tok  write {r['write_s']:6.2f} s  "
            f"total {r['total_s']:6.2f} s  " + ("ok" if r["valid"] else "INVALID: " + str(r["problem"])[:50]))


def run_inproc(py, script, job, pairs, mem_limit_gb, call_timeout):
    """Run the worker; if it dies (a crash, or stopped by the memory or time guard), mark the call it was on as
    failed and start it again for the rest. -> records in the order asked."""
    out = job["out"]
    pending = list(pairs)
    recs, extra = [], []
    job_file = out + ".job.json"

    def read():
        if not os.path.exists(out):
            return []
        with open(out, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    shown, stalls = 0, 0
    while pending:
        with open(job_file, "w", encoding="utf-8") as f:
            json.dump(dict(job, pairs=pending), f)
        proc = subprocess.Popen([py, script, "compare", "--_worker", job_file], stdout=subprocess.DEVNULL,
                                stderr=open(out + ".stderr.log", "a"))
        why, last, n_last = None, time.time(), len(read())
        n_first = n_last
        while proc.poll() is None:
            time.sleep(1.0)
            recs = read()
            for r in recs[shown:]:
                _say(_line(r))
            shown = len(recs)
            if len(recs) != n_last:
                n_last, last = len(recs), time.time()
            if mem_limit_gb and _rss_gb(proc.pid) > mem_limit_gb:
                why = f"stopped: used more than {mem_limit_gb:.0f} GB of memory building its constraint"
            elif time.time() - last > call_timeout:
                why = f"stopped: no answer within {call_timeout:.0f} s"
            if why:
                proc.kill()
                proc.wait()
        recs = read()
        for r in recs[shown:]:
            _say(_line(r))
        shown = len(recs)
        done = {(r["task"], r["condition"], r["rep"]) for r in recs} | {(r["task"], r["condition"], r["rep"]) for r in extra}
        pending = [p for p in pending if tuple(p) not in done]
        if not pending:
            break
        if proc.returncode == 0 and not why:
            why = "the worker ended without answering"
        why = why or f"the engine crashed (exit code {proc.returncode})"
        stalls = stalls + 1 if len(recs) == n_first else 0
        gone = pending if stalls >= 3 else pending[:1]           # the call it was on when it died; all, if it can't start
        if stalls >= 3:
            try:
                with open(out + ".stderr.log", encoding="utf-8", errors="replace") as f:
                    tail = [x.strip() for x in f.read().splitlines() if x.strip()][-1:]
                why += " - " + tail[0][:160] if tail else ""
            except OSError:
                pass
        for t, e, rep in gone:
            fr = _fail_rec(t, e, rep, why)
            extra.append(fr)
            _say(_line(fr))
        pending = pending[len(gone):]
    by = {(r["task"], r["condition"], r["rep"]): r for r in recs + extra}
    return [by[tuple(p)] for p in pairs if tuple(p) in by]


# ---------------------------------------------------------------------------------------------------------------------
# the two real servers
def _server_rec(srv, group, name, task, sq, extra, free, args, alt_extra=None):
    """One measured call to a server -> a record in the compare shape."""
    shown = sq.wire_schema if sq is not None else task["flat"]
    tail = "Answer with the JSON object only." if free else (sq.note if sq is not None and sq.note else "")
    user = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
            f"{json.dumps(shown, ensure_ascii=False, separators=(',', ':'))}" + (f"\n\n{tail}" if tail else ""))
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    r = srv.call(msgs, extra, args.max_tokens, 0.0, 1)
    if r["error"] and alt_extra is not None and "HTTP 4" in r["error"]:
        r = srv.call(msgs, alt_extra, args.max_tokens, 0.0, 1)
    rec = _fail_rec(task["name"], name, 0, None)
    rec.update(group=group, error=r["error"], problem=r["error"], finish=r["finish"], text=r["text"], prompt=user,
               out_tokens=r["out_tokens"] or 0, prompt_tokens=r["prompt_tokens"] or 0, read_s=r["read_s"],
               write_s=r["write_s"], total_s=r["total_s"], chars=len(r["text"]), layout_chars=layout_chars(r["text"].strip()),
               timing_source=r["timing_source"], short_keys=len(sq.keys) if sq else 0,
               grammar_chars=len(sq.grammar) if sq and sq.grammar else 0, passes=r["out_tokens"] or 0)
    if r["error"]:
        return rec
    try:
        data = free_parse(r["text"]) if free else sq.decode(r["text"])
        rec["parsed"] = True
        errs = validate(data, task["flat"])
        rec["valid"], rec["data"] = not errs, data
        rec["problem"] = "; ".join(errs[:3]) if errs else None
    except Exception as e:
        rec["problem"] = "cut off at max tokens" if r["finish"] == "length" else f"did not parse: {e}"[:200]
    return rec


def launch_llama(exe, model, ctx, ngl, extra, cfg, mtp="auto", **kw):
    """Start llama-server, with the model's own multi-token-prediction drafts when it has them.
    Whether a model has them is found by trying once, and remembered in the config. -> (server, drafts on?)"""
    extra = extra or ""
    if mtp == "off" or "--spec-type" in extra:
        return Server.launch(exe, model, ctx, ngl, extra, **kw), False
    try:
        helptext = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=60).stdout
    except Exception:
        helptext = ""
    key = os.path.realpath(model)
    known = (cfg.get("mtp") or {}).get(key)
    if "draft-mtp" not in helptext:
        if mtp == "on":
            raise SystemExit("This llama-server build has no draft-mtp speculative type (--mtp on). Update llama.cpp.")
        return Server.launch(exe, model, ctx, ngl, extra, **kw), False
    if mtp == "auto" and known is False:
        return Server.launch(exe, model, ctx, ngl, extra, **kw), False
    try:
        srv = Server.launch(exe, model, ctx, ngl, (extra + " --spec-type draft-mtp").strip(), **kw)
        ok = True
    except SystemExit:
        if mtp == "on":
            raise SystemExit("llama-server would not start with --spec-type draft-mtp: this model has no "
                             "multi-token-prediction drafts (--mtp on).")
        print("  (this model has no multi-token-prediction drafts; starting without them)", flush=True)
        srv, ok = Server.launch(exe, model, ctx, ngl, extra, **kw), False
    if known is not ok:
        cfg.setdefault("mtp", {})[key] = ok
        try:
            save_config(cfg)
        except Exception:
            pass
    return srv, ok


# -- fast-forwarding against a stock llama-server: forced text goes in as prompt, only the values are generated
class _CutOff(Exception):
    pass


class Interleaver:
    """Writes compact JSON for a schema by alternating two kinds of step against llama-server's /completion:
    forced text (braces, key names, opening quotes: whatever the schema leaves no choice about) is appended to the
    prompt and read in one batch, and each value is generated under a small grammar that ends with whatever may
    follow it. Tokens are only ever appended, so the server's prompt cache continues where the last request stopped."""

    def __init__(self, srv, prompt_tokens, max_tokens, seed=1):
        self.srv, self.toks, self.n_prompt = srv, list(prompt_tokens), len(prompt_tokens)
        self.max_tokens, self.seed = max_tokens, seed
        self.text, self.pending, self.carry = "", "", ""
        self.requests = self.forced = self.generated = self.batches = 0
        self.read_s = self.gen_s = self.forced_s = 0.0
        self.first = True
        self.last_len = -1
        self.lit_cache = {}

    def _tokens(self, text):
        """-> [(token id, its text or None)] for a piece of forced text."""
        if text not in self.lit_cache:
            r = _http(self.srv.url + "/tokenize", {"content": text, "add_special": False, "parse_special": False,
                                                   "with_pieces": True}, 30, self.srv.key)
            out = []
            for t in r.get("tokens") or []:
                if isinstance(t, dict):
                    out.append((t.get("id"), t.get("piece") if isinstance(t.get("piece"), str) else None))
                else:
                    out.append((t, None))
            self.lit_cache[text] = out
        return self.lit_cache[text]

    def emit(self, s):
        self.pending += s

    def _flush(self, final=False):
        """Hand the forced text to the server as prompt - except its last token, which is left for the model to
        write (under the grammar), so that it can merge it with the start of the value the way it normally would.
        Forcing right up to the boundary makes token splits the model rarely saw, and that changes its answers."""
        if not self.pending:
            return
        ts = self._tokens(self.pending)
        keep = ""
        if not final and len(ts) >= 2 and all(p is not None for _i, p in ts) and "".join(p for _i, p in ts) == self.pending \
                and ts[-1][1]:
            keep = ts[-1][1]
            ts = ts[:-1]
        self.toks += [i for i, _p in ts]
        self.forced += len(ts)
        self.batches += 1
        self.text += self.pending[:len(self.pending) - len(keep)]
        self.pending, self.carry = "", keep

    def left(self):
        return self.max_tokens - (len(self.toks) - self.n_prompt)

    def _call(self, grammar):
        if self.left() <= 0:
            raise _CutOff()
        body = {"prompt": self.toks, "n_predict": self.left(), "temperature": 0.0, "seed": self.seed, "grammar": grammar,
                "cache_prompt": not self.first, "return_tokens": True, "stream": False}
        r = _http(self.srv.url + "/completion", body, self.srv.timeout, self.srv.key)
        tm = r.get("timings") or {}
        if self.first:
            self.read_s += (tm.get("prompt_ms") or 0) / 1000
        else:
            self.forced_s += (tm.get("prompt_ms") or 0) / 1000
        self.gen_s += (tm.get("predicted_ms") or 0) / 1000
        self.first = False
        self.requests += 1
        out = r.get("content") or ""
        ts = list(r.get("tokens") or [])
        if ts and r.get("stop_type") == "eos":                 # the list ends with the end-of-text token: not part of the answer
            ts.pop()
        if out and not ts:
            ts = [i for i, _p in self._tokens(out)]
        self.toks += ts
        self.generated += len(ts)
        self.text += out
        self.last_len = len(self.toks)
        if r.get("stop_type") == "limit" or r.get("stopped_limit") is True or r.get("truncated") is True:
            raise _CutOff()
        return out

    def gen(self, expr, rules, followers, or_else=()):
        """Generate `expr` then one of `followers` (or, instead of both, one of `or_else`). -> what ended it."""
        self._flush()
        fs = [f for f in followers if f]
        tail = (" (" + " | ".join(json.dumps(f) for f in fs) + ")" + ("?" if len(fs) < len(followers) else "")) if fs else ""
        root = f"({expr}){tail}" if expr else tail.strip()
        if or_else:
            root = (root + " | " if root else "") + " | ".join(json.dumps(x) for x in or_else)
        carry, self.carry = self.carry, ""
        if carry:
            root = json.dumps(carry) + f" ({root})"
        out = self._call("\n".join([f"root ::= {root}"] + [f"{k} ::= {v}" for k, v in rules.items() if k != "root"]))
        if out[len(carry):] in or_else:
            return out[len(carry):], True
        hit = max((f for f in followers if out.endswith(f)), key=len, default=None)
        if hit is None:
            raise ValueError("an answer did not end where its grammar ends")
        return hit, False

    def pick(self, options):
        """One of these literals comes next: forced if there is only one, else the model chooses."""
        if len(options) == 1:
            self.emit(options[0])
            return options[0]
        return self.gen("", {}, options)[0]

    @staticmethod
    def _plain(sch, kind):
        """A schema this walker opens up itself (an object with named fields, or an array), not a one-request value."""
        if not isinstance(sch, dict) or isinstance(sch.get("type"), list) \
                or any(k in sch for k in ("anyOf", "oneOf", "allOf", "enum", "const")):
            return False
        if kind == "object":
            return isinstance(sch.get("properties"), dict) and bool(sch["properties"]) \
                and sch.get("additionalProperties") is not True
        return sch.get("type") == "array" or "items" in sch

    @classmethod
    def lead(cls, sch):
        """The characters every value of this schema starts with. They are written together with whatever comes
        before the value (a key, a comma), so the model can use the merged tokens it knows: `":"`, `,{"`, `":[`."""
        if not isinstance(sch, dict):
            return ""
        if cls._plain(sch, "object"):
            return '{"' if any(k in sch["properties"] for k in (sch.get("required") or [])) else "{"
        if cls._plain(sch, "array"):
            return "["
        vals = [sch["const"]] if "const" in sch else sch.get("enum") if isinstance(sch.get("enum"), list) else None
        if vals:
            return '"' if all(isinstance(v, str) for v in vals) else ""
        if sch.get("type") == "string" and not any(k in sch for k in ("anyOf", "oneOf", "allOf")):
            return '"'
        return ""

    def value(self, sch, followers, pre=""):
        """Write a value for this schema (its first characters `pre` are already written) and then one of
        `followers`. -> the follower written."""
        sch = sch if isinstance(sch, dict) else {}
        if self._plain(sch, "object"):
            return self.obj(sch, followers, pre)
        if self._plain(sch, "array"):
            return self.arr(sch, followers, pre)
        vals = [sch["const"]] if "const" in sch else sch.get("enum") if isinstance(sch.get("enum"), list) else None
        if vals and len(vals) == 1:
            self.emit(json.dumps(vals[0], ensure_ascii=False)[len(pre):])
            return self.pick(followers)
        sq = SchemaSqueezer(sch, "compact")
        expr = sq.rules["root"]
        if pre == '"' and vals:
            expr = "(" + " | ".join(json.dumps(json.dumps(v, ensure_ascii=False)[1:]) for v in vals) + ")"
        elif pre == '"':
            mx = sch.get("maxLength")
            expr = (f'jchar{{0,{mx}}} "\\""' if isinstance(mx, int) and 0 < mx <= SchemaSqueezer.MAX_BOUNDED_STR
                    else 'jchar* "\\""')
        return self.gen(expr, sq.rules, followers)[0]

    def obj(self, sch, followers, pre=""):
        props, req = sch["properties"], set(sch.get("required") or [])
        keys = list(props)
        lit = lambda k: json.dumps(keys[k], ensure_ascii=False) + ":"
        closes = ["}" + f for f in followers]
        quoted = pre.endswith('"')                             # the first key's opening quote is already written
        if not pre:
            self.emit("{")

        def options(start):                                    # keys that may come next; may the object close here?
            cand = []
            for k in range(start, len(keys)):
                cand.append(k)
                if keys[k] in req:
                    return cand, False
            return cand, True
        cand, may_close = options(0)
        opts = [lit(k)[1:] if quoted else lit(k) for k in cand]
        got = self.pick(opts + (closes if may_close and not quoted else []))
        if got not in opts:
            return got[1:]
        j = cand[opts.index(got)]
        while True:
            lead = self.lead(props[keys[j]])
            self.emit(lead)
            cand, may_close = options(j + 1)
            forced_next = len(cand) == 1 and not may_close      # exactly one key can follow: the model writes only `,"`
            after = [',"'] if forced_next else ["," + lit(k) for k in cand] + (closes if may_close else [])
            got = self.value(props[keys[j]], after, lead)
            if may_close and got in closes:
                return got[1:]
            if forced_next:
                j = cand[0]
                self.emit(lit(j)[1:])
            else:
                j = next(k for k in cand if "," + lit(k) == got)

    def arr(self, sch, followers, pre=""):
        its = sch.get("items") if isinstance(sch.get("items"), dict) else {}
        mn = sch.get("minItems") if isinstance(sch.get("minItems"), int) else 0
        mx = sch.get("maxItems") if isinstance(sch.get("maxItems"), int) else None
        close = ["]" + f for f in followers]
        lead = self.lead(its)
        more = "," + lead                                      # another item: its comma and its first characters

        def after(n):                                          # what may follow the n-th item
            return [more] if n < mn else close if (mx is not None and n >= mx) else [more] + close
        if not pre:
            self.emit("[")
        if mx is not None and mx < 1:
            return self.pick(close)[1:]
        if mn >= 1:
            self.emit(lead)
            got = self.value(its, after(1), lead)
        elif self._plain(its, "object") or self._plain(its, "array"):   # may be empty: "]" or the start of a first item
            got = self.pick(close + [lead])
            if got != lead:
                return got[1:]
            got = self.value(its, after(1), lead)
        else:                                                  # may be empty: "]" or a whole first item, in one request
            sq = SchemaSqueezer(its, "compact")
            got, empty = self.gen(sq.rules["root"], sq.rules, after(1), or_else=close)
            if empty:
                return got[1:]
        n = 1
        while got == more:
            n += 1
            got = self.value(its, after(n), lead)
        return got[1:]

    def run(self, schema):
        try:
            self.value(schema, [""])
            self._flush(final=True)
            return self.text, "stop"
        except _CutOff:
            return self.text + self.carry + self.pending, "length"


def _interleaved_rec(srv, group, name, task, args):
    """One answer written by the Interleaver -> a record in the compare shape."""
    flat = task["flat"]
    user = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
            f"{json.dumps(flat, ensure_ascii=False, separators=(',', ':'))}")
    rec = _fail_rec(task["name"], name, 0, None)
    rec.update(group=group, prompt=user, timing_source="server, summed over requests")
    try:
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
        tpl = _http(srv.url + "/apply-template", {"messages": msgs, "chat_template_kwargs": {"enable_thinking": False}}, 30, srv.key)
        tk = _http(srv.url + "/tokenize", {"content": tpl["prompt"], "add_special": True, "parse_special": True}, 30, srv.key)
        ptoks = [t if isinstance(t, int) else t.get("id") for t in tk.get("tokens") or []]
        it = Interleaver(srv, ptoks, args.max_tokens)
        t0 = time.perf_counter()
        text, fin = it.run(flat)
        wall = time.perf_counter() - t0
    except Exception as e:
        rec["error"] = rec["problem"] = f"{type(e).__name__}: {e}"[:300]
        return rec
    rec.update(text=text, finish=fin, out_tokens=len(it.toks) - it.n_prompt, prompt_tokens=it.n_prompt, forced=it.forced,
               passes=it.generated + it.batches, read_s=it.read_s, write_s=wall - it.read_s, total_s=wall,
               constraint_s=max(0.0, wall - it.read_s - it.gen_s - it.forced_s), chars=len(text),
               layout_chars=layout_chars(text.strip()), requests=it.requests)
    try:
        data = json.loads(text)
        rec["parsed"] = True
        errs = validate(data, flat)
        rec["valid"], rec["data"] = not errs, data
        rec["problem"] = "; ".join(errs[:3]) if errs else None
    except Exception as e:
        rec["problem"] = "cut off at max tokens" if fin == "length" else f"did not parse: {e}"[:200]
    return rec


# -- other libraries pointed at the same llama-server: what do they send, and what comes back?
def pydantic_from_schema(schema, name="Answer"):
    """A pydantic model for a JSON Schema (the subset the built-in tasks use: objects, arrays, strings, numbers,
    booleans, enums, with their limits). Libraries such as Instructor take a model, not a schema."""
    import typing
    import pydantic
    n = [0]

    def typ(sch, hint):
        sch = sch if isinstance(sch, dict) else {}
        kw = {}
        if sch.get("description"):
            kw["description"] = sch["description"]
        if isinstance(sch.get("enum"), list) and sch["enum"]:
            return typing.Literal[tuple(sch["enum"])], kw
        if "const" in sch:
            return typing.Literal[sch["const"]], kw
        t = sch.get("type")
        if t == "string":
            for a, b in (("maxLength", "max_length"), ("minLength", "min_length")):
                if isinstance(sch.get(a), int):
                    kw[b] = sch[a]
            return str, kw
        if t in ("integer", "number"):
            for a, b in (("minimum", "ge"), ("maximum", "le")):
                if isinstance(sch.get(a), (int, float)):
                    kw[b] = sch[a]
            return (int if t == "integer" else float), kw
        if t == "boolean":
            return bool, kw
        if t == "array" or "items" in sch:
            it, _k = typ(sch.get("items") or {}, hint + "Item")
            for a, b in (("maxItems", "max_length"), ("minItems", "min_length")):
                if isinstance(sch.get(a), int):
                    kw[b] = sch[a]
            return typing.List[it], kw
        if t == "object" or isinstance(sch.get("properties"), dict):
            props, req = sch.get("properties") or {}, set(sch.get("required") or [])
            fields = {}
            for k, v in props.items():
                ft, fk = typ(v, hint + "".join(w.capitalize() for w in re.split(r"[^A-Za-z0-9]+", k)))
                fields[k] = (ft, pydantic.Field(..., **fk)) if k in req else (typing.Optional[ft], pydantic.Field(None, **fk))
            n[0] += 1
            return pydantic.create_model(hint if n[0] == 1 else f"{hint}{n[0]}", **fields), kw
        return typing.Any, kw
    model, _ = typ(schema, name)
    return model


def _library_rec(srv, name, task, lib, variant, args):
    """One answer obtained through another library talking to this server -> a record in the compare shape.
    The HTTP traffic is watched, so tokens, server timings and the number of calls are the server's own."""
    import httpx
    import openai
    flat = task["flat"]
    user = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
            f"{json.dumps(flat, ensure_ascii=False, separators=(',', ':'))}")
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    rec = _fail_rec(task["name"], name, 0, None)
    rec.update(group="server", prompt=user, timing_source="server (watched over HTTP)")
    seen = {"calls": 0, "prompt_ms": 0.0, "predicted_ms": 0.0, "out": 0, "prompt_n": 0, "text": "", "sent": ""}

    def on_request(rq):
        try:
            body = json.loads(rq.content or b"{}")
            how = [k for k in ("response_format", "tools", "grammar") if body.get(k)]
            if isinstance(body.get("response_format"), dict):
                how[how.index("response_format")] = "response_format=" + str(body["response_format"].get("type"))
            seen["sent"] = ", ".join(how) or "nothing but the prompt"
        except Exception:
            pass

    def on_response(resp):
        try:
            resp.read()
            j = json.loads(resp.content)
        except Exception:
            return
        if not isinstance(j, dict) or "choices" not in j:
            return
        seen["calls"] += 1
        tm, us = j.get("timings") or {}, j.get("usage") or {}
        seen["prompt_ms"] += tm.get("prompt_ms") or 0
        seen["predicted_ms"] += tm.get("predicted_ms") or 0
        seen["out"] += tm.get("predicted_n") or us.get("completion_tokens") or 0
        seen["prompt_n"] = tm.get("prompt_n") or us.get("prompt_tokens") or seen["prompt_n"]
        msg = (j["choices"][0] or {}).get("message") or {}
        calls = msg.get("tool_calls") or []
        seen["text"] = msg.get("content") or (calls[0]["function"]["arguments"] if calls else "") or ""
    hc = httpx.Client(event_hooks={"request": [on_request], "response": [on_response]}, timeout=srv.timeout)
    oa = openai.OpenAI(base_url=srv.url + "/v1", api_key=srv.key or "none", http_client=hc, max_retries=0)
    extra = {"cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}}
    data = None
    t0 = time.perf_counter()
    try:
        if lib == "instructor":
            import instructor
            mode = {"json": instructor.Mode.JSON_SCHEMA, "tools": instructor.Mode.TOOLS, "grammar": instructor.Mode.MD_JSON}[variant]
            if variant == "grammar":                           # the squeezer's grammar, passed through as an extra field
                extra["grammar"] = Squeezer(task["schema"], "compact", "off").grammar
            client = instructor.from_openai(oa, mode=mode)
            obj = client.chat.completions.create(model=srv.model, messages=msgs, response_model=pydantic_from_schema(flat),
                                                 max_retries=2, temperature=0.0, seed=1, max_tokens=args.max_tokens,
                                                 extra_body=extra)
            data = obj.model_dump(mode="json", exclude_none=True)
        elif lib == "outlines":
            import outlines
            from outlines.inputs import Chat
            from outlines.types import JsonSchema
            model = outlines.from_openai(oa, srv.model)
            out = model(Chat(msgs), JsonSchema(json.dumps(flat)), temperature=0.0, seed=1, max_tokens=args.max_tokens,
                        extra_body=extra)
            data = json.loads(out)
    except Exception as e:
        rec["error"] = rec["problem"] = f"{type(e).__name__}: {e}"[:300].replace("\n", " ")
    wall = time.perf_counter() - t0
    hc.close()
    text = seen["text"]
    rec.update(text=text, finish="stop", out_tokens=seen["out"], passes=seen["out"], prompt_tokens=seen["prompt_n"],
               read_s=seen["prompt_ms"] / 1000, write_s=seen["predicted_ms"] / 1000, total_s=wall, chars=len(text),
               layout_chars=layout_chars(text.strip()), requests=seen["calls"], sent=seen["sent"])
    if seen["calls"] and rec["error"]:
        rec["error"] = None                                    # it answered; what went wrong is in `problem`
    if data is not None:
        errs = validate(data, flat)
        rec.update(parsed=True, valid=not errs, data=data, problem="; ".join(errs[:3]) if errs else None)
    return rec


def _llama_log_facts(log_path):
    """A few lines from llama-server's own log that explain its speed: what was put on the GPU, and how."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return ""
    out = []
    for pat in (r"offloaded \d+/\d+ layers to GPU", r"n_slots = \d+", r"flash_attn\s*=\s*\w+", r"n_batch\s*=\s*\d+",
                r"using device [^\n]{0,60}", r"n_threads = \d+[^\n]{0,30}"):
        m = re.search(pat, text)
        if m:
            out.append(m.group(0).strip())
    return "; ".join(out)


def run_llama_server(exe, model, tasks, names, args, status, out_dir=None, runtimes=None):
    recs = []
    log = os.path.join(out_dir, "llama_server.log") if out_dir else None
    try:
        helptext = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=60).stdout
    except Exception:
        helptext = ""
    plain = [n for n in names if not ENGINES[n][1].startswith(("spec:", "mtp:", "mtpng:"))]
    spec = [n for n in names if ENGINES[n][1].startswith("spec:")]
    mtp = [n for n in names if ENGINES[n][1].startswith("mtp:")]
    both = [n for n in names if ENGINES[n][1].startswith("mtpng:")]
    if "--spec-type" not in helptext:
        for n in spec + mtp + both:
            status[n] = "skipped: this llama-server build has no --spec-type option"
        spec, mtp, both = [], [], []
    elif (mtp or both) and "draft-mtp" not in helptext:
        for n in mtp + both:
            status[n] = "skipped: this llama-server build has no draft-mtp speculative type"
        mtp, both = [], []
    if "--spec-ngram-simple-size-n" in helptext:
        spec_args = "--spec-type ngram-simple --spec-ngram-simple-size-n 3 --spec-ngram-simple-size-m 8"
    elif "--spec-ngram-size-n" in helptext:
        spec_args = "--spec-type ngram-simple --spec-ngram-size-n 3 --spec-ngram-size-m 8"
    else:
        spec_args = "--spec-type ngram-simple"
    for label, group_names, extra_args in (("", plain, ""), (" with n-gram speculative decoding", spec, spec_args),
                                           (" with multi-token-prediction drafts", mtp, "--spec-type draft-mtp"),
                                           (" with multi-token-prediction and n-gram drafts", both,
                                            spec_args.replace("--spec-type ngram-simple", "--spec-type draft-mtp,ngram-simple"))):
        if not group_names:
            continue
        _say(f"\nllama-server{label}")
        try:
            srv = Server.launch(exe, model, args.ctx, args.ngl, ((args.server_args or "") + " " + extra_args).strip(),
                                log=log, timeout=args.call_timeout)
        except SystemExit as e:
            why = str(e).splitlines()[0][:120]
            try:
                with open(log, encoding="utf-8", errors="replace") as f:
                    errs = [x.strip() for x in f.read().splitlines() if re.search(r"\b(error|failed|unsupported|not supported)\b", x, re.I)]
                real = [e for e in errs if "exiting" not in e] or errs
                last = re.sub(r"^[\d.]+\s+[A-Z]\s+", "", real[-1]) if real else ""
                why = "llama-server would not start: " + last[:200] if errs else why
            except (OSError, TypeError):
                pass
            for n in group_names:
                status[n] = "failed: " + why
            continue
        if runtimes is not None and log and not label:
            facts = _llama_log_facts(log)
            if facts:
                runtimes["llama-server"] = (runtimes.get("llama-server", "") + " · " + facts).strip(" ·")
        try:
            srv.probe()
            tokenizer = srv.count if srv.tok_path else None
            srv.call([{"role": "user", "content": "Say hello."}], {}, 8)
            for rep in range(args.repeats):
                for i, t in enumerate(tasks):
                    k = (i + rep) % len(group_names)
                    for n in group_names[k:] + group_names[:k]:
                        cond = ENGINES[n][1].split(":")[-1]
                        if "lib:" in ENGINES[n][1]:
                            _l, lib, variant = ENGINES[n][1].split("lib:")[0], *ENGINES[n][1].split("lib:")[1].split(":")
                            if not importlib.util.find_spec(lib) or not importlib.util.find_spec("openai"):
                                rec = _fail_rec(t["name"], n, rep, f"{lib} (or openai) is not installed")
                                rec["group"] = "server"
                            else:
                                rec = _library_rec(srv, n, t, lib, variant, args)
                        elif cond == "ilv":
                            rec = _interleaved_rec(srv, "server", n, t, args)
                        else:
                            fmt, short, _dry, _w = CONDITIONS[cond]
                            sq = Squeezer(t["schema"], fmt if fmt != "json" else "json", short, tokenizer)
                            extra = sq.request() if sq.grammar else srv.schema_request(sq.wire_schema)
                            rec = _server_rec(srv, "server", n, t, sq, extra, False, args)
                        rec["rep"] = rep
                        recs.append(rec)
                        _say(_line(rec))
            for n in group_names:
                status[n] = "ran"
        except SystemExit as e:
            for n in group_names:
                status[n] = "failed: " + str(e).splitlines()[0][:120]
        finally:
            srv.stop()
    return recs


def _struct_row(srv, group, name, task, kind, grammar_field, args, base=None, tokenizer=None):
    """One call for a row kind: free | json | shortjson | sq:<format>:<short keys>."""
    base = base or {}
    if kind == "free":
        return _server_rec(srv, group, name, task, Squeezer(task["schema"], "json", "off"), dict(base), True, args)
    if kind in ("json", "shortjson"):
        sq = Squeezer(task["schema"], "json", "auto" if kind == "shortjson" else "off", tokenizer)
        return _server_rec(srv, group, name, task, sq, dict(base, **srv.schema_request(sq.wire_schema)), False, args,
                           alt_extra=dict(base, guided_json=sq.wire_schema) if group == "vllm" else None)
    _, fmt, short = kind.split(":")
    sq = Squeezer(task["schema"], fmt, short, tokenizer)
    return _server_rec(srv, group, name, task, sq, dict(base, **grammar_field(sq.grammar)), False, args)


def _probe_grammar(srv, base=None):
    """Which request field makes this server hold its output to a grammar we send? -> (make(gbnf) -> fields, label)
    or (None, None). Tried: llama.cpp's `grammar`, vLLM's `structured_outputs.grammar` and older `guided_grammar`,
    each with our GBNF, then with the same grammar rewritten as Lark (what llguidance takes)."""
    base = base or {}
    try:
        from llguidance.gbnf_to_lark import gbnf_to_lark
    except Exception:
        gbnf_to_lark = None
    fields = [("grammar", lambda g: {"grammar": g}),
              ("structured_outputs.grammar", lambda g: {"structured_outputs": {"grammar": g}}),
              ("guided_grammar", lambda g: {"guided_grammar": g})]
    forms = [("", lambda g: g)] + ([(" as Lark", gbnf_to_lark)] if gbnf_to_lark else [])
    msgs = [{"role": "user", "content": "Is water wet? Explain in one sentence."}]
    for flabel, conv in forms:
        for name, make in fields:
            try:
                r = srv.call(msgs, dict(base, **make(conv('root ::= "yes" | "no"'))), 8)
            except Exception:
                continue
            if not r["error"] and r["text"].strip() in ("yes", "no"):
                return (lambda g, make=make, conv=conv: make(conv(g))), name + flabel
    return None, None


def _hf_json(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "squeezer"}), timeout=20) as r:
            return json.loads(r.read())
    except Exception:
        return None


def vllm_model_for(name):
    """The same model in the form vLLM loads: an MLX 4-bit build on a Mac, the original weights elsewhere.
    `name` is an Ollama name (qwen3.8:27b) or a GGUF file name. -> (Hugging Face id or None, download GB or None)."""
    n = os.path.basename(str(name)).lower()
    n = n[:-5] if n.endswith(".gguf") else n
    if ":" in n:                                               # Ollama: family:tag, the tag starts with the size
        fam, tag = n.split(":", 1)
        m = re.match(r"(\d+(?:\.\d+)?[bm])", tag)
        term = fam + ("-" + m.group(1) if m else "")
    else:
        term = re.sub(r"[-._](q\d[\w]*|f16|bf16|fp16|i1|imatrix)(-.*)?$", "", n)
        term = re.sub(r"[-._]gguf$", "", term)
    if not re.search(r"[a-z]", term) or term.startswith("sha256"):
        return None, None
    q = urllib.parse.quote(term)
    mac = platform.system() == "Darwin"
    hits = _hf_json(f"https://huggingface.co/api/models?search={q}&limit=50" + ("&author=mlx-community" if mac
                                                                                else "&sort=downloads&direction=-1")) or []
    ids = [h.get("id", "") for h in hits]
    tail = lambda i: i.split("/", 1)[-1].lower()
    if mac:
        pick = [i for i in ids if tail(i) == term + "-4bit"] or \
            sorted([i for i in ids if tail(i).startswith(term) and tail(i).endswith("-4bit")], key=len)
    else:
        pick = [i for i in ids if tail(i) == term]
    if not pick:
        return None, None
    info = _hf_json(f"https://huggingface.co/api/models/{pick[0]}?blobs=true") or {}
    size = sum(s.get("size") or 0 for s in info.get("siblings") or []) / 2 ** 30
    return pick[0], (size or None)


def vllm_drafter_for(model_id):
    """The multi-token-prediction drafter that goes with an MLX build, when it is published separately
    (mlx-community/X-4bit -> mlx-community/X-MTP-4bit). -> Hugging Face id or None."""
    m = re.match(r"^(mlx-community/.+?)-(\d+bit)$", str(model_id))
    if not m:
        return None
    cand = f"{m.group(1)}-MTP-{m.group(2)}"
    return cand if _hf_json(f"https://huggingface.co/api/models/{cand}") else None


def _launch_vllm(exe, model, extra, log_path, wait_s):
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    cmd = [exe, "serve", model, "--host", "127.0.0.1", "--port", str(port)] + extra
    _say("  starting: " + " ".join(cmd[1:]) + "   (the first start downloads the model)")
    log = open(log_path, "a", encoding="utf-8")
    log.write("\n$ " + " ".join(cmd) + "\n")
    log.flush()
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
    url, t0 = f"http://127.0.0.1:{port}", time.time()
    while time.time() - t0 < wait_s:
        if proc.poll() is not None:
            why = ""
            try:
                with open(log_path, encoding="utf-8", errors="replace") as f:
                    errs = [x.strip() for x in f.read().splitlines() if re.search(r"^\w*(Error|Exception): ", x.strip())]
                why = ": " + errs[0][:220] if errs else ""
                why = why if not errs or len(errs) == 1 else ": " + min(errs, key=lambda e: e.startswith("RuntimeError"))[:220]
            except OSError:
                pass
            return None, f"vllm exited while starting (exit code {proc.returncode}){why} - see {os.path.basename(log_path)}"
        if server_answers(url):
            srv = Server(url, model=model, timeout=900)
            srv.proc, srv.kind, srv.schema_style = proc, "vllm", "json_schema"
            _say(f"  ready in {time.time() - t0:.0f} s")
            return srv, None
        time.sleep(2)
    proc.terminate()
    return None, f"vllm did not become ready within {wait_s / 60:.0f} minutes - see {os.path.basename(log_path)}"


def run_vllm(exe, models, tasks, names, args, status, out_dir, model_gb=None):
    """-> (records, the model that ran). `models` are tried in order until one starts. Two starts: vLLM as it comes
    (its JSON-schema mode; squeezer grammars through its default backend), then with the guidance backend and
    disable_any_whitespace (its JSON-schema mode again, with and without short keys; squeezer grammars again)."""
    recs, model = [], models[0]
    log_path = os.path.join(out_dir, "vllm_server.log")
    extra = shlex.split(args.vllm_args or "")
    if platform.system() == "Darwin" and "--gpu-memory-utilization" not in extra:
        ram = _ram_gb()                                        # unified memory: room for the model, the rest stays free
        share = min(0.9, max(0.5, (1.4 * (model_gb or 0) + 3) / ram)) if ram else 0.5
        extra += ["--gpu-memory-utilization", f"{share:.2f}"]
        auto_share = True
    else:
        auto_share = False
    if auto_share:
        pass
    if "--max-model-len" not in extra:                          # else vLLM reserves memory for the model's full
        extra += ["--max-model-len", str(args.ctx)]            #   context (hundreds of thousands of tokens) and refuses
    quiet = {"chat_template_kwargs": {"enable_thinking": False}}
    flag = "--structured-outputs-config."
    first = [n for n in names if not ENGINES[n][1].startswith(("nows:", "gd:", "mtp:", "ng:"))]
    fourth = [n for n in names if ENGINES[n][1].startswith("ng:")]
    second = [n for n in names if ENGINES[n][1].startswith(("nows:", "gd:"))]
    third = [n for n in names if ENGINES[n][1].startswith("mtp:")]
    tight = [[flag + "backend", "guidance", flag + "disable_any_whitespace", "true"],
             [flag + "backend=guidance", flag + "disable_any_whitespace=True"]]
    variants = [("", first, [extra]),
                (" with the guidance backend and disable_any_whitespace", second, [extra + t for t in tight])]
    if third:                                                  # the drafter: its own small repo on a Mac, else the model's own heads
        drafter = vllm_drafter_for(models[0])
        confs = ([{"method": "mtp", "model": drafter, "num_speculative_tokens": 3},
                  {"method": "qwen3_5_mtp", "model": drafter, "num_speculative_tokens": 3}] if drafter else []) \
            + [{"method": "mtp", "num_speculative_tokens": 3}]
        variants.append((" with multi-token-prediction drafts (guidance backend, no whitespace)", third,
                         [extra + tight[0] + ["--speculative-config", json.dumps(c)] for c in confs]))
    if fourth:
        ng = {"method": "ngram", "num_speculative_tokens": 4, "prompt_lookup_max": 4, "prompt_lookup_min": 2}
        variants.append((" with n-gram drafts (guidance backend, no whitespace)", fourth,
                         [extra + t + ["--speculative-config", json.dumps(ng)] for t in tight]))
    for label, group_names, launches in variants:
        if not group_names:
            continue
        _say(f"\nvLLM{label}")
        srv, why = None, None
        for m in ([model] if recs else models):                  # once a model has run, stay with it
            for la in launches:
                for _try in range(4):
                    srv, why = _launch_vllm(exe, m, la, log_path, args.vllm_wait)
                    if srv or not (auto_share and "KV cache" in (why or "") and "--gpu-memory-utilization" in la):
                        break
                    i = la.index("--gpu-memory-utilization") + 1   # vLLM said its cache does not fit: give it more
                    now = float(la[i])
                    if now >= 0.9:
                        break
                    up = f"{min(0.9, now + 0.07):.2f}"
                    _say(f"  vLLM needs more memory for its cache: --gpu-memory-utilization {now:.2f} -> {up}")
                    for other in [x for _l, _g, ls in variants for x in ls]:   # keep every later launch line in step
                        if "--gpu-memory-utilization" in other:
                            other[other.index("--gpu-memory-utilization") + 1] = up
                    extra[extra.index("--gpu-memory-utilization") + 1] = up
                if srv:
                    break
            if srv:
                model = m
                if "--speculative-config" in la:
                    _say("  drafts configured as " + la[la.index("--speculative-config") + 1])
                break
            _say(f"  {m}: {why}")
        if not srv:
            for n in group_names:
                status[n] = "failed: " + why
            continue
        try:
            srv.call([{"role": "user", "content": "Say hello."}], dict(quiet), 8)
            field, flabel = _probe_grammar(srv, quiet)
            needs = [n for n in group_names if "sq:" in ENGINES[n][1]]
            if needs and field is None:
                for n in needs:
                    status[n] = "skipped: this vLLM did not hold its output to a grammar sent in the request"
                group_names = [n for n in group_names if n not in needs]
                _say("  a custom grammar was not honoured here - those rows are skipped")
            elif needs:
                _say(f"  custom grammars go in `{flabel}`")
            for rep in range(args.repeats):
                for i, t in enumerate(tasks):
                    k = (i + rep) % max(1, len(group_names))
                    for n in group_names[k:] + group_names[:k]:
                        kind = ENGINES[n][1].split(":", 1)[1] if ENGINES[n][1].startswith(("nows:", "gd:", "mtp:", "ng:")) else ENGINES[n][1]
                        rec = _struct_row(srv, "vllm", n, t, kind, field, args, quiet)
                        rec["rep"] = rep
                        recs.append(rec)
                        _say(_line(rec))
            for n in group_names:
                bad = [r for r in recs if r["condition"] == n and r["error"]]
                status[n] = "ran" if not bad else "failed: " + str(bad[0]["error"])[:120]
        finally:
            srv.stop()
    return recs, model


# -- Ollama: its own API, so the timings are the server's own
def _ollama_url():
    h = (os.environ.get("OLLAMA_HOST") or "127.0.0.1:11434").strip()
    h = h if "://" in h else "http://" + h
    return h.rstrip("/").replace("://0.0.0.0", "://127.0.0.1")


def _ollama_up(url):
    try:
        with urllib.request.urlopen(url + "/api/version", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def ollama_unload(url, only=None):
    """Ask a running Ollama to let go of the models it has loaded, so the memory is free for the next engine."""
    try:
        loaded = [m.get("name") for m in (_http(url + "/api/ps", timeout=5) or {}).get("models") or []]
    except Exception:
        return []
    done = []
    for m in loaded:
        if m and (only is None or m == only):
            try:
                _http(url + "/api/generate", {"model": m, "keep_alive": 0}, timeout=60)
                done.append(m)
            except Exception:
                pass
    return done


def run_ollama(model, tasks, names, args, status, runtimes=None):
    recs, url, started = [], _ollama_url(), None
    runtimes = runtimes if runtimes is not None else {}
    if not _ollama_up(url):
        exe = shutil.which("ollama")
        if not exe:
            for n in names:
                status[n] = "skipped: Ollama is not running and the `ollama` command was not found"
            return recs
        _say("  starting `ollama serve`")
        started = subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < 60 and not _ollama_up(url):
            time.sleep(1)
    try:
        try:
            _http(url + "/api/show", {"model": model}, timeout=20)
        except Exception as e:
            for n in names:
                status[n] = f"skipped: Ollama does not have the model `{model}` ({type(e).__name__}) - pass --ollama-model"
            return recs
        state = {"think": False, "n": 0}

        def call(task, name, kind):
            nodraft = kind.startswith("nodraft:")
            kind = kind.split(":", 1)[1] if nodraft else kind
            sq = Squeezer(task["schema"], "json", "auto" if kind == "shortjson" else "off")
            shown = sq.wire_schema
            tail = "Answer with the JSON object only." if kind == "free" else (sq.note or "")
            user = (f"{task['instruction']}\n\nINPUT:\n{task['input']}\n\nJSON SCHEMA:\n"
                    f"{json.dumps(shown, ensure_ascii=False, separators=(',', ':'))}" + (f"\n\n{tail}" if tail else ""))
            state["n"] += 1                                    # a different first line, so the prompt is read again
            tag = f"[request {os.getpid() % 1000}-{state['n']}-{int(time.time() * 1000) % 100000}]\n"
            body = {"model": model, "stream": False, "keep_alive": "10m",
                    "messages": [{"role": "system", "content": tag + SYSTEM}, {"role": "user", "content": user}],
                    "options": {"temperature": 0, "seed": 1, "num_predict": args.max_tokens, "num_ctx": args.ctx}}
            if kind != "free":
                body["format"] = shown
            if nodraft:
                body["options"]["draft_num_predict"] = 0
            rec = _fail_rec(task["name"], name, 0, None)
            rec.update(group="ollama", prompt=user, timing_source="server", short_keys=len(sq.keys))
            t0 = time.perf_counter()
            r, err = None, None
            for attempt in range(2):
                b = dict(body, think=False) if state["think"] is False else body
                try:
                    r, err = _http(url + "/api/chat", b, timeout=args.call_timeout), None
                    break
                except urllib.error.HTTPError as e:
                    err = f"HTTP {e.code}: {e.read()[:300].decode('utf-8', 'replace')}"
                    if "think" in err.lower() and state["think"] is False:
                        state["think"] = None                  # this model has no thinking switch: leave the field out
                        continue
                    break
                except Exception as e:
                    err = f"{type(e).__name__}: {e}"
                    break
            wall = time.perf_counter() - t0
            if err or not r:
                rec.update(error=err or "no answer", problem=err or "no answer")
                return rec
            text = (r.get("message") or {}).get("content") or ""
            rec.update(text=text, finish="length" if r.get("done_reason") == "length" else "stop",
                       out_tokens=r.get("eval_count") or 0, prompt_tokens=r.get("prompt_eval_count") or 0,
                       read_s=(r.get("prompt_eval_duration") or 0) / 1e9, write_s=(r.get("eval_duration") or 0) / 1e9,
                       chars=len(text), layout_chars=layout_chars(text.strip()), passes=r.get("eval_count") or 0)
            rec["total_s"] = rec["read_s"] + rec["write_s"] if rec["write_s"] else wall
            try:
                data = free_parse(text) if kind == "free" else sq.decode(text)
                rec["parsed"] = True
                errs = validate(data, task["flat"])
                rec["valid"], rec["data"] = not errs, data
                rec["problem"] = "; ".join(errs[:3]) if errs else None
            except Exception as e:
                rec["problem"] = "cut off at max tokens" if rec["finish"] == "length" else f"did not parse: {e}"[:200]
            return rec

        _say("  loading the model ...")
        try:
            _http(url + "/api/chat", {"model": model, "stream": False, "messages": [{"role": "user", "content": "hi"}],
                                      "options": {"num_predict": 4, "num_ctx": args.ctx}}, timeout=args.call_timeout)
        except Exception:
            pass
        try:                                                   # what Ollama says it is running, and where
            ver = (_http(url + "/api/version", timeout=5) or {}).get("version")
            ps = next((m for m in (_http(url + "/api/ps", timeout=5) or {}).get("models") or [] if m.get("name") == model), {})
            det = ps.get("details") or {}
            size, vram = ps.get("size") or 0, ps.get("size_vram") or 0
            runtimes["Ollama"] = (f"version {ver}" + (f", format {det.get('format')}" if det.get("format") else "")
                                  + (f", {det.get('quantization_level')}" if det.get("quantization_level") else "")
                                  + (f", {100 * vram / size:.0f}% on the GPU" if size else "")
                                  + (f", context {ps.get('context_length')}" if ps.get("context_length") else ""))
        except Exception:
            pass
        for rep in range(args.repeats):
            for i, t in enumerate(tasks):
                k = (i + rep) % len(names)
                for n in names[k:] + names[:k]:
                    rec = call(t, n, ENGINES[n][1])
                    rec["rep"] = rep
                    recs.append(rec)
                    _say(_line(rec))
        for n in names:
            bad = [r for r in recs if r["condition"] == n and r["error"]]
            status[n] = "ran" if not bad else "failed: " + str(bad[0]["error"])[:120]
    finally:
        ollama_unload(url, model)
        if started is not None:
            started.terminate()
    return recs


def run_endpoint(tasks, names, args, status):
    """Any OpenAI-compatible chat endpoint you point it at. The grammar rows run only if the endpoint is found to
    hold its output to a grammar sent in the request."""
    recs = []
    key = args.endpoint_key or os.environ.get("SQUEEZER_API_KEY") or os.environ.get("OPENAI_API_KEY")
    srv = Server(args.endpoint, key, args.endpoint_model, timeout=args.call_timeout)
    try:
        base = json.loads(args.endpoint_extra) if args.endpoint_extra else {}
        if not isinstance(base, dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        raise SystemExit(f"--endpoint-extra must be a JSON object, e.g. '{{\"top_p\": 1}}' ({e})")
    if not srv.model:
        try:
            ids = [x.get("id") for x in (_http(srv.url + "/v1/models", timeout=15, key=key) or {}).get("data") or []]
            srv.model = next((i for i in ids if i), None)
        except Exception:
            pass
    if not srv.model:
        for n in names:
            status[n] = "skipped: the endpoint did not list a model - pass --endpoint-model"
        return recs, None
    srv.kind, srv.schema_style = "endpoint", "json_schema"
    r = srv.call([{"role": "user", "content": "Say hello."}], dict(base), 8)
    if r["error"]:
        for n in names:
            status[n] = "failed: " + str(r["error"])[:120]
        return recs, srv.model
    field, flabel = _probe_grammar(srv, base)
    needs = [n for n in names if ENGINES[n][1].startswith("sq:")]
    if needs and field is None:
        for n in needs:
            status[n] = "skipped: the endpoint did not hold its output to a grammar sent in the request"
        names = [n for n in names if n not in needs]
        _say("  no custom-grammar support found here - the grammar rows are skipped; the short-key row still runs")
    elif needs:
        _say(f"  custom grammars go in `{flabel}`")
    for rep in range(args.repeats):
        for i, t in enumerate(tasks):
            k = (i + rep) % max(1, len(names))
            for n in names[k:] + names[:k]:
                rec = _struct_row(srv, "endpoint", n, t, ENGINES[n][1], field, args, base)
                rec["rep"] = rep
                recs.append(rec)
                _say(_line(rec))
    for n in names:
        bad = [r for r in recs if r["condition"] == n and r["error"]]
        status[n] = "ran" if not bad else "failed: " + str(bad[0]["error"])[:120]
    return recs, srv.model


# ---------------------------------------------------------------------------------------------------------------------
# the comparison report
def compare_stats(recs, tasks, names):
    """Per engine: its own means over valid answers, and like-for-like ratios against its group's control."""
    flat = {t["name"]: t["flat"] for t in tasks}
    cell = {}
    for r in recs:
        cell.setdefault((r["task"], r["condition"]), []).append(r)

    def mean_of(rs, k):
        vs = [r[k] for r in rs if r["valid"] and r.get(k) is not None]
        return sum(vs) / len(vs) if vs else None

    def gmean(xs):
        xs = [x for x in xs if x and x > 0]
        return statistics.geometric_mean(xs) if xs else None
    out = {}
    for n in names:
        rs = [r for r in recs if r["condition"] == n]
        if not rs:
            continue
        ctrl = GROUP_CONTROL[ENGINES[n][0]]
        tx, wx, ttx, fx, sx = [], [], [], [], []
        for t in tasks:
            a, b = cell.get((t["name"], ctrl)), cell.get((t["name"], n))
            if not a or not b or not all(r["valid"] for r in a) or not all(r["valid"] for r in b):
                continue
            at, bt = mean_of(a, "out_tokens"), mean_of(b, "out_tokens")
            if at and bt:
                tx.append(at / bt)
                wx.append(mean_of(a, "write_s") / max(mean_of(b, "write_s"), 1e-9))
                ttx.append(mean_of(a, "total_s") / max(mean_of(b, "total_s"), 1e-9))
            f, s = agreement(a[0]["data"], b[0]["data"], flat[t["name"]])
            if f is not None:
                fx.append(f)
            if s is not None:
                sx.append(s)
        val = [r for r in rs if r["valid"]]
        toks, wr = sum(r["out_tokens"] for r in val), sum(r["write_s"] for r in val)
        out[n] = {"group": ENGINES[n][0], "n": len(rs), "valid": len(val), "out_tokens": mean_of(rs, "out_tokens"),
                  "passes": mean_of(rs, "passes"), "forced": mean_of(rs, "forced"), "write_s": mean_of(rs, "write_s"),
                  "read_s": mean_of(rs, "read_s"), "total_s": mean_of(rs, "total_s"),
                  "ms_tok": 1000 * wr / toks if toks else None,
                  "constraint_ms_tok": 1000 * sum(r.get("constraint_s") or 0 for r in val) / toks if toks else None,
                  "build_ms": mean_of(rs, "build_ms"),
                  "tokens_x": gmean(tx), "write_x": gmean(wx), "total_x": gmean(ttx), "pairs": len(tx),
                  "fixed": sum(fx) / len(fx) if fx else None, "text": sum(sx) / len(sx) if sx else None,
                  "is_control": n == ctrl,
                  "problems": sorted({str(r["problem"])[:110] for r in rs if not r["valid"] and r["problem"]})[:3]}
    return out


def compare_findings(st, status, meta):
    out = []

    def x(v, good="faster", bad="slower"):
        return "-" if v is None else f"{v:.2f}× {good}" if v >= 1 else f"{1 / v:.2f}× {bad}"
    for g, title in GROUPS.items():
        full = [(n, o) for n, o in st.items() if o["group"] == g and o["valid"] == o["n"] and o["total_x"] and not o["is_control"]
                and n.split(": ")[-1] != "free" and (o["fixed"] is None or o["fixed"] >= 0.8)]
        if full:
            n, o = max(full, key=lambda kv: kv[1]["total_x"])
            out.append(f"**{title}:** fastest in total with every answer valid and at least 80% of fixed values unchanged: "
                       f"`{n}` - {x(o['tokens_x'], 'fewer tokens', 'more tokens')} than `{GROUP_CONTROL[g]}`, "
                       f"writing {x(o['write_x'])}, total {x(o['total_x'])}.")
    slow = [(n, o) for n, o in st.items() if o["group"] in ("vllm", "endpoint") and "sq:" in ENGINES[n][1]
            and o["ms_tok"] and st.get(GROUP_CONTROL[o["group"]], {}).get("ms_tok")]
    for g in ("vllm", "endpoint"):
        mine = [(n, o) for n, o in slow if o["group"] == g]
        if mine:
            c = st[GROUP_CONTROL[g]]["ms_tok"]
            worst = max(o["ms_tok"] for _n, o in mine)
            best = min(mine, key=lambda kv: kv[1]["ms_tok"])
            if worst > 1.3 * c:
                out.append(f"**Custom grammars cost time per token on {GROUPS[g]}:** {c:.0f} ms per token in its own JSON-schema "
                           f"mode, up to {worst:.0f} ms with a squeezer grammar (best: `{best[0]}` at {best[1]['ms_tok']:.0f} ms). "
                           "Fewer tokens only pays off there if the per-token cost stays close.")
    for a, b in (("guidance no-ws", "guidance no-ws + ff"), ("guidance", "guidance + ff"), ("guidance library", "guidance library + ff"),
                 ("server: compact", "server+ff: compact"), ("server+mtp: compact", "server+mtp+ff: compact")):
        if a in st and b in st and st[a]["out_tokens"] and st[b]["out_tokens"] and st[b]["passes"]:
            oa, ob = st[a], st[b]
            out.append(f"**Fast-forwarding** (`{b}` against `{a}`): {ob['forced'] or 0:.0f} of {ob['out_tokens']:.0f} tokens per "
                       f"answer were forced and added in batches, so the model ran {ob['passes']:.0f} steps where it wrote "
                       f"{ob['out_tokens']:.0f} tokens; writing took {f2(ob['write_s'])} s against {f2(oa['write_s'])} s."
                       + (" The two wrote different numbers of tokens, so the forced text also changed the answer on some tasks."
                          if abs(oa["out_tokens"] - ob["out_tokens"]) > 0.02 * oa["out_tokens"] else ""))
    if "squeezer compact+short" in st and "guidance no-ws + ff" in st:
        a, b = st["squeezer compact+short"], st["guidance no-ws + ff"]
        if a["write_s"] and b["write_s"]:
            out.append(f"**Short keys against fast-forwarding:** `squeezer compact+short` wrote for {f2(a['write_s'])} s per answer "
                       f"({a['passes'] or 0:.0f} steps), `guidance no-ws + ff` for {f2(b['write_s'])} s ({b['passes'] or 0:.0f} steps). "
                       "Fast-forwarding keeps the real key names; short keys keep the context shorter.")
    for a, b in (("server: json_schema", "server+ngram: json_schema"), ("server: compact", "server+ngram: compact"),
                 ("server: compact+short", "server+ngram: compact+short"),
                 ("server: json_schema", "server+mtp: json_schema"), ("server: compact+short", "server+mtp: compact+short"),
                 ("server: compact", "server+mtp: compact"),
                 ("server: relaxed+short", "server+mtp: relaxed+short"),
                 ("server+mtp: json_schema", "server+mtp+ngram: json_schema"),
                 ("server+mtp: compact+short", "server+mtp+ngram: compact+short"),
                 ("vllm no-ws: json_schema", "vllm mtp: json_schema"), ("vllm no-ws: short keys", "vllm mtp: short keys"),
                 ("vllm guidance: compact+short", "vllm mtp: compact+short"),
                 ("vllm guidance: relaxed+short", "vllm mtp: relaxed+short"),
                 ("vllm no-ws: json_schema", "vllm ngram: json_schema"), ("vllm guidance: compact+short", "vllm ngram: compact+short"),
                 ("ollama: json_schema, no drafts", "ollama: json_schema")):
        if a in st and b in st and st[a]["write_s"] and st[b]["write_s"]:
            r = st[a]["write_s"] / st[b]["write_s"]
            what = "Adding n-gram drafts to MTP" if "+mtp+ngram" in b else "Multi-token-prediction drafts" if "mtp" in b \
                else "Ollama's own drafts" if b == "ollama: json_schema" else "N-gram speculative decoding"
            out.append(f"**{what}** (`{b}`): writing was {r:.2f}× the speed of `{a}` "
                       f"({'faster' if r > 1.03 else 'slower' if r < 0.97 else 'about the same'}), "
                       f"{st[b]['valid']}/{st[b]['n']} answers valid.")
    for n, o in st.items():
        if o["valid"] < o["n"]:
            out.append(f"`{n}` gave {o['n'] - o['valid']} of {o['n']} answers that were missing or not valid"
                       + (f" ({o['problems'][0]})" if o["problems"] else "") + ".")
    low = [(n, o) for n, o in st.items() if o["fixed"] is not None and o["fixed"] < 0.8 and not o["is_control"]]
    if low:
        out.append("Fixed values (numbers, enum choices, list lengths) matched the group's control less than 80% of the time for: "
                   + ", ".join(f"`{n}` ({o['fixed'] * 100:.0f}%)" for n, o in low)
                   + ". That measures how much the answer moved, not which answer is right - check the answers side by side below.")
    why = {}
    for n, s in status.items():
        if not s.startswith("ran"):
            why.setdefault(s, []).append(n)
    for s, ns in why.items():
        out.append(", ".join(f"`{n}`" for n in ns) + f" - {s}.")
    if meta.get("vllm_model"):
        out.append((f"vLLM ran the same model in its own format (`{meta['vllm_model']}`): the weights match, the "
                    "quantisation does not, so small differences in answers are expected." if meta.get("vllm_same_model")
                    else f"vLLM ran a different model (`{meta['vllm_model']}`): compare its rows with each other only."))
    out.append("Each group is a different runtime. Ratios against the group's own control are the fair comparison; "
               "the table across runtimes shows absolute speed for the same model.")
    return out


def compare_figures(out_dir, st):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return [], "matplotlib is not installed - figures skipped"
    P = PALETTE
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": P["grid"], "axes.labelcolor": P["ink2"], "xtick.color": P["ink2"],
                         "ytick.color": P["ink2"], "text.color": P["ink"], "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left", "figure.dpi": 130,
                         "savefig.bbox": "tight", "font.family": "DejaVu Sans"})
    gcol = {"inproc": P["s1"], "server": P["s2"], "vllm": P["s3"], "ollama": "#7c5cd6", "endpoint": "#b8860b"}
    live = [n for n, o in st.items() if o["valid"] and o["out_tokens"]]
    figs = []
    if not live:
        return figs, None
    groups_here = [g for g in GROUPS if any(st[n]["group"] == g for n in live)]

    def bars(key, title, xlabel, fmt, fname, cap, names=None, second=None):
        names = names or live
        fig, ax = plt.subplots(figsize=(7.6, 0.42 * len(names) + 1.5))
        y = list(range(len(names)))[::-1]
        vals = [st[n][key] or 0 for n in names]
        cols = [P["control"] if st[n]["is_control"] or n == "free" else gcol[st[n]["group"]] for n in names]
        ax.barh(y, vals, color=cols, height=0.58, edgecolor="white", linewidth=2)
        if second:
            v2 = [st[n][second] or 0 for n in names]
            ax.barh(y, v2, color="none", height=0.58, edgecolor=P["ink"], linewidth=1.1)
        ax.set_yticks(y)
        ax.set_yticklabels(names)
        ax.xaxis.grid(True, color=P["grid"], linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        mx = max(vals + ([max(v2)] if second else [])) or 1
        for i, (yi, v) in enumerate(zip(y, vals)):
            far = max(v, v2[i]) if second else v
            lab = fmt(v) if not second or abs(v2[i] - v) < 0.5 else f"{fmt(v)} steps · {fmt(v2[i])} tokens"
            ax.text(far + mx * 0.012, yi, lab, va="center", ha="left", fontsize=9)
        ax.set_xlim(0, mx * (1.34 if second else 1.16))
        ax.set_title(title)
        ax.set_xlabel(xlabel)
        from matplotlib.patches import Patch
        hs = [Patch(color=P["control"], label="controls")] + [Patch(color=gcol[g], label=GROUPS[g]) for g in groups_here
                                                              if any(st[n]["group"] == g for n in names)]
        if second:
            hs.append(Patch(facecolor="none", edgecolor=P["ink"], label="tokens written (outline)"))
        ax.legend(handles=hs, loc="upper left", bbox_to_anchor=(0, -0.62 / (0.42 * len(names) + 0.2)), ncol=min(4, len(hs)),
                  frameon=False, fontsize=8.5, borderaxespad=0)
        fig.savefig(os.path.join(out_dir, fname))
        plt.close(fig)
        figs.append((fname, cap))

    bars("out_tokens", "Tokens written per answer", "tokens (mean over valid answers)", lambda v: f"{v:.0f}",
         "cmp1_tokens.png", "Tokens written per answer. Comparable across all engines.")
    bars("write_s", "Time spent writing per answer", "seconds (mean over valid answers)", lambda v: f"{v:.2f}",
         "cmp2_write.png", "Time spent writing. Compare bars of the same colour only: the colours are different runtimes.")
    inp = [n for n in live if st[n]["group"] == "inproc" and st[n]["passes"]]
    if inp:
        bars("passes", "Model steps per answer (in-process engines)", "forward passes; the outline shows tokens written",
             lambda v: f"{v:.0f}", "cmp3_steps.png",
             "Steps the model ran per answer, against tokens written (outline). They differ only where forced tokens "
             "were fast-forwarded in batches.", names=inp, second="out_tokens")
    return figs, None


def compare_report(out_dir, meta, recs, tasks, names, status):
    st = compare_stats(recs, tasks, names)
    figs, fig_note = compare_figures(out_dir, st)
    pct = lambda v: "-" if v is None else f"{v * 100:.0f}%"

    def x(v, good, bad):
        return "-" if v is None else f"{v:.2f}× {good}" if v >= 1 else f"{1 / v:.2f}× {bad}"
    md = [f"# Structured generation: engines compared", "",
          f"{meta['time']} · {meta['machine']} · model `{meta['model']}`"
          + (f" · vLLM model `{meta['vllm_model']}`" if meta.get("vllm_model") else "")
          + f" · {len(tasks)} tasks × {meta['repeats']} run(s) · greedy decoding (temperature 0) · squeezer {__version__}", "",
          "Every engine gets the same instruction, input and schema. Only the thing that holds the output to the schema "
          "changes, so differences in tokens come from the format each engine makes the model write.", "", "## Findings", ""]
    md += ["- " + f for f in compare_findings(st, status, meta)]
    for g, title in GROUPS.items():
        here = [n for n in names if n in st and st[n]["group"] == g]
        if not here:
            continue
        md += ["", f"## {title}", ""]
        if g == "inproc":
            md += ["One model loaded through llama-cpp-python and one greedy decoding loop for every engine, so the only "
                   "differences are the tokens each engine allows and what its checking costs. `steps` is how many times "
                   "the model ran; it is lower than `tokens` only where forced tokens were fast-forwarded. `check` is the "
                   "time the engine spent deciding which tokens are allowed; `setup` is the time to build the constraint "
                   "for a schema, which is not part of the writing time.", ""]
        elif g == "server":
            md += ["The real `llama-server`, with its own timings. This is the row to trust for squeezer speed on llama.cpp.", ""]
        elif g == "ollama":
            md += ["Ollama through its own API, with its own timings. It takes a JSON schema but no grammar, so the only "
                   "squeezer method that applies is short keys inside its structured output.", ""]
        elif g == "vllm":
            md += ["A real vLLM server, started twice: as it comes, and with the guidance backend and "
                   "`disable_any_whitespace`. Squeezer grammars go in its custom-grammar field; short keys are estimated "
                   "without the model's tokenizer here. Timings are measured from this side (first token to last).", ""]
        else:
            md += [f"`{meta.get('endpoint')}` · model `{meta.get('endpoint_model')}`. Timings are measured from this side "
                   "(first token to last), so they include the network.", ""]
        head = ["engine", "valid", "tokens", "steps", "write s", "total s", "ms / token", "check ms / token", "setup ms",
                "tokens vs control", "writing vs control", "total vs control", "same fixed values", "text similarity"]
        rows = []
        for n in here:
            o = st[n]
            rows.append([f"`{n}`" + (" (control)" if o["is_control"] else ""), f"{o['valid']}/{o['n']}", f1(o["out_tokens"]),
                         f1(o["passes"]) if g == "inproc" else "-", f2(o["write_s"]), f2(o["total_s"]), f1(o["ms_tok"]),
                         f2(o["constraint_ms_tok"]) if g == "inproc" else "-", f1(o["build_ms"]) if g == "inproc" else "-",
                         "-" if o["is_control"] else x(o["tokens_x"], "fewer", "more"),
                         "-" if o["is_control"] else x(o["write_x"], "faster", "slower"),
                         "-" if o["is_control"] else x(o["total_x"], "faster", "slower"), "-" if o["is_control"] else pct(o["fixed"]),
                         "-" if o["is_control"] else pct(o["text"])])
        md += [md_table(head, rows), "",
               f"The last five columns compare with `{GROUP_CONTROL[g]}` on the tasks where both answered validly "
               "(geometric mean of per-task ratios). Other columns are plain means over that engine's valid answers."]
    groups_ran = [g for g in GROUPS if any(o["group"] == g for o in st.values())]
    if len(groups_ran) > 1:
        rows = []
        for g in groups_ran:
            ctrl = st.get(GROUP_CONTROL[g])
            ok = [(n, o) for n, o in st.items() if o["group"] == g and o["valid"] == o["n"] and o["total_s"]
                  and not o["is_control"] and n.split(": ")[-1] != "free" and (o["fixed"] is None or o["fixed"] >= 0.8)]
            best = min(ok, key=lambda kv: kv[1]["total_s"]) if ok else None
            for label, n, o in (("its usual mode", GROUP_CONTROL[g], ctrl), ("fastest valid method", best[0] if best else None, best[1] if best else None)):
                if o and o["valid"]:
                    rows.append([GROUPS[g], label, f"`{n}`", f1(o["out_tokens"]), f1(1000 / o["ms_tok"]) if o["ms_tok"] else "-",
                                 f2(o["read_s"]), f2(o["write_s"]), f2(o["total_s"])])
        md += ["", "## Across runtimes", "",
               "Absolute numbers per answer for each runtime: its ordinary structured mode, and the fastest method that kept "
               "every answer valid with at least 80% of fixed values unchanged.", "",
               md_table(["runtime", "", "engine", "tokens", "tokens / s", "read s", "write s", "total s"], rows), "",
               "Runtimes differ in quantisation, prompt caching and how time is measured (server-side for llama.cpp and Ollama, "
               "from this side for vLLM and endpoints), so read differences of a few percent as nothing."]
    md += ["", "## Figures", ""]
    for fn, cap in figs:
        md += [f"![{cap}]({fn})", "", f"*{cap}*", ""]
    if fig_note:
        md += [fig_note, ""]
    md += ["## Compare generations", "", "Pick any single call to see what the model was given and what it wrote, or two side by side.",
           "", "<!--EXPLORER-->", "", "## What ran", ""]
    if meta.get("runtimes"):
        md += [f"- **{k}:** {v}" for k, v in meta["runtimes"].items()] + [""]
    md += [
           md_table(["engine", "runtime", "what it is", "status"],
                    [[f"`{n}`", GROUPS[ENGINES[n][0]], ENGINES[n][2], status.get(n, "not selected")] for n in ENGINES]), "",
           "## How to read this", "",
           "- **Tokens** are counted by each runtime for what the model wrote. Fewer tokens is the saving every method here is after.",
           "- **Same fixed values** and **text similarity** say how far an engine's answers moved from its group's control. "
           "The control is not ground truth: a low figure means *different*, not *worse*.",
           "- **In-process timings** use one loop for all engines, with llama.cpp's grammar checked the way llama-server does it "
           "(the favourite token first, the full vocabulary only when that one is refused).",
           "- **Fast-forwarding** here is a straightforward implementation on top of llguidance: forced tokens are evaluated in one "
           "batch, like a short piece of prompt.",
           "- One small model and a handful of tasks: treat differences of a few percent as noise, and rerun with your own "
           "model and schema (`--model`, `--schema`, `--input`) before deciding anything.", ""]
    text = "\n".join(md)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text)
    with open(os.path.join(out_dir, "report.html"), "w", encoding="utf-8") as f:
        f.write(md_to_html(text, out_dir, meta, recs))
    return st


def cmd_compare(args):
    if args._worker:
        return _compare_worker(args._worker)
    script = os.path.abspath(__file__)
    if not args.no_install and not args._inner:
        py = compare_setup(args)
        if args.setup_only:
            cfg = load_config()
            for label, (path, note) in (("llama-server", ensure_llama_server(args, cfg)), ("vllm", ensure_vllm(args, cfg))):
                _say(f"{label}: {path or 'not available'}  ({note})")
            _say("Set up. Run again without --setup-only to compare.")
            return
        cmd = [py, script] + sys.argv[1:] + ["--_inner"]
        if os.name == "nt":
            sys.exit(subprocess.run(cmd).returncode)
        os.execv(py, cmd)
    cfg = load_config()
    tasks = build_tasks(args)
    want = [x.strip() for x in (args.engines or "all").split(",") if x.strip()]
    want = [y for x in want for y in PRESETS.get(x, [x])]
    skip = {x.strip() for x in (args.skip or "").split(",") if x.strip()}
    names = [n for n, (g, _k, _w) in ENGINES.items()
             if (want == ["all"] or n in want or g in want) and n not in skip and g not in skip]
    bad = [w for w in want if w != "all" and w not in ENGINES and w not in GROUPS]
    if bad or not names:
        raise SystemExit(f"Unknown engine(s) {bad or want}. Groups: {', '.join(GROUPS)}. Engines: {', '.join(ENGINES)}")
    out_dir = args.out or f"squeezer_compare_{time.strftime('%Y%m%d_%H%M%S')}"
    os.makedirs(out_dir, exist_ok=True)
    status, recs, runtimes = {}, [], {}
    have = {m: bool(importlib.util.find_spec(m)) for m in ("llama_cpp", "llguidance", "xgrammar", "outlines", "numpy", "guidance")}
    need = {"llg": "llguidance", "xgr": "xgrammar", "outlines": "outlines", "glib": "guidance"}
    local = [n for n in names if ENGINES[n][0] in ("inproc", "server", "ollama", "vllm")]
    if not args.endpoint:
        for n in [n for n in names if ENGINES[n][0] == "endpoint"]:
            status[n] = "not run: no --endpoint given"
    model = ensure_gguf(args, cfg) if local else None
    shown, from_ollama = os.path.basename(str(model)), False
    if model:
        try:
            real = os.path.realpath(model)
            hit = next((m for m in find_models(cfg) if os.path.realpath(m["path"]) == real), None)
        except Exception:
            hit = None
        from_ollama = bool(hit and hit.get("source") == "ollama")
        shown = hit["name"] if hit and (from_ollama or shown.startswith("sha256-")) else shown[:40]
        _say(f"Model: {shown}")
        if any(ENGINES[n][0] != "ollama" for n in local) and _ollama_up(_ollama_url()):
            freed = ollama_unload(_ollama_url())                # a model Ollama still holds would crowd the others out
            if freed:
                _say("  asked Ollama to unload " + ", ".join(freed) + " so the memory is free (it reloads on next use)")
    inproc = []
    for n in [n for n in names if ENGINES[n][0] == "inproc"]:
        mod = need.get(ENGINES[n][1].split(":")[0])
        if not (have["llama_cpp"] and have["numpy"]):
            status[n] = "skipped: llama-cpp-python is not installed"
        elif mod and not have[mod]:
            status[n] = f"skipped: {mod} is not installed"
        else:
            inproc.append(n)
    ram = _ram_gb()
    try:
        model_gb = os.path.getsize(model) / 2 ** 30
    except (OSError, TypeError):
        model_gb = 0.0
    mem_limit = args.mem_limit_gb or (min(model_gb + 8.0, max(ram * 0.75, model_gb + 3.0)) if ram else 0.0)
    job = {"model": model, "ctx": args.ctx, "ngl": args.ngl, "threads": args.threads, "max_tokens": args.max_tokens,
           "tasks": tasks, "warm": True}
    if inproc:
        _say(f"\nIn-process engines ({len(inproc)}) × {len(tasks)} tasks × {args.repeats} run(s)"
             + (f" · memory guard {mem_limit:.0f} GB" if mem_limit else ""))
        glib = [n for n in inproc if ENGINES[n][1].startswith("glib:")]
        outl = [n for n in inproc if ENGINES[n][1].startswith("outlines")]
        rest = [n for n in inproc if n not in outl and n not in glib]
        pairs = [(t["name"], n, rep) for rep in range(args.repeats) for i, t in enumerate(tasks)
                 for n in (rest[(i + rep) % len(rest):] + rest[:(i + rep) % len(rest)])]
        if pairs:
            recs += run_inproc(sys.executable, script, dict(job, out=os.path.join(out_dir, "inproc.jsonl")), pairs,
                               mem_limit, args.call_timeout)
        if glib:                                              # the library loads the model itself, once per setting
            _say("\nGuidance library (in its own process)")
            for k, n in enumerate(glib):                      # one process per setting: each loads the model once
                pairs = [(t["name"], n, rep) for rep in range(args.repeats) for t in tasks]
                recs += run_inproc(sys.executable, script,
                                   dict(job, out=os.path.join(out_dir, f"guidance_lib{k + 1}.jsonl"), lib="guidance"),
                                   pairs, mem_limit, args.call_timeout)
        if outl:                                              # on its own: it can use a great deal of memory on some schemas
            _say("\nOutlines (in its own process)")
            pairs = [(t["name"], n, rep) for rep in range(args.repeats) for t in tasks for n in outl]
            recs += run_inproc(sys.executable, script, dict(job, out=os.path.join(out_dir, "outlines.jsonl")), pairs,
                               mem_limit, args.call_timeout)
        for n in inproc:
            mine = [r for r in recs if r["condition"] == n]
            status[n] = "ran" if any(not r["error"] for r in mine) else "failed: " + str(mine[0]["error"] if mine else "no answer")[:120]
    srv_names = [n for n in names if ENGINES[n][0] == "server"]
    if srv_names:
        exe, note = ensure_llama_server(args, cfg)
        if exe:
            _say(f"\nllama-server: {exe}  ({note})")
            try:
                v = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
                runtimes["llama-server"] = " ".join((v.stderr + v.stdout).split())[:160]
            except Exception:
                pass
            recs += run_llama_server(exe, model, tasks, srv_names, args, status, out_dir, runtimes)
        else:
            for n in srv_names:
                status[n] = "skipped: " + note
    oll_names = [n for n in names if ENGINES[n][0] == "ollama"]
    ollama_model = None
    if oll_names:
        ollama_model = args.ollama_model or (shown if from_ollama else None)
        if not ollama_model:
            for n in oll_names:
                status[n] = "skipped: the llama.cpp model is not one of Ollama's - pass --ollama-model NAME"
            _say("\nOllama skipped: pass --ollama-model NAME (the model above is not one Ollama pulled)")
        else:
            _say(f"\nOllama · model {ollama_model}" + (" (the same file as the llama.cpp engines)" if from_ollama and not args.ollama_model else ""))
            recs += run_ollama(ollama_model, tasks, oll_names, args, status, runtimes)
    vllm_names = [n for n in names if ENGINES[n][0] == "vllm"]
    vllm_model, vllm_same = None, False
    if vllm_names:
        exe, note = ensure_vllm(args, cfg)
        cands, gb = [], None
        if exe and args.vllm_model:
            cands = [args.vllm_model]
        elif exe:
            match, gb = vllm_model_for(shown)
            if match:
                size = f"about {gb:.0f} GB" if gb else "size unknown"
                _say(f"\nvLLM cannot load a GGUF file, so it needs its own copy of the same model: {match} ({size}).")
                if _ask("Use it? vLLM downloads it on first start (kept in the Hugging Face cache).", args.yes):
                    cands, vllm_same = [match], True
                else:
                    note = "its copy of the model was declined - pass --vllm-model to choose another"
            else:
                _say(f"\nNo build of `{shown}` for vLLM was found on Hugging Face; using a small stand-in model. "
                     "Pass --vllm-model ID to choose the right one.")
                cands = [VLLM_MODEL_MAC, VLLM_MODEL_MAC_FALLBACK] if platform.system() == "Darwin" else [VLLM_MODEL_OTHER]
        if cands:
            _say(f"\nvllm: {exe}  ({note}) · model {cands[0]}" + (f" (else {cands[1]})" if len(cands) > 1 else ""))
            more, vllm_model = run_vllm(exe, cands, tasks, vllm_names, args, status, out_dir, gb)
            recs += more
        else:
            _say(f"\nvLLM skipped: {note}")
            for n in vllm_names:
                status[n] = "skipped: " + note
    end_names = [n for n in names if ENGINES[n][0] == "endpoint"] if args.endpoint else []
    endpoint_model = None
    if end_names:
        _say(f"\nYour endpoint: {args.endpoint}")
        more, endpoint_model = run_endpoint(tasks, end_names, args, status)
        recs += more
    for r in recs:
        r.setdefault("rep", 0)
    meta = {"time": time.strftime("%Y-%m-%d %H:%M"), "model": shown if model else (endpoint_model or "-"),
            "vllm_model": vllm_model if any(r["group"] == "vllm" for r in recs) else None, "vllm_same_model": vllm_same,
            "ollama_model": ollama_model if any(r["group"] == "ollama" for r in recs) else None,
            "endpoint": args.endpoint if end_names else None, "endpoint_model": endpoint_model,
            "repeats": args.repeats, "max_tokens": args.max_tokens,
            "machine": (_chip() or f"{platform.system()} {platform.machine()}") + (f", {ram:.0f} GB" if ram else ""),
            "python": platform.python_version(), "squeezer": __version__, "tasks": [t["name"] for t in tasks],
            "engines": names, "status": status, "runtimes": runtimes}
    st = compare_report(out_dir, meta, recs, tasks, names, status)
    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "engines": st, "runs": recs}, f, indent=1, ensure_ascii=False, default=str)
    _say(f"\n{'engine':<28}{'valid':>7}{'tokens':>8}{'steps':>7}{'write s':>9}{'total s':>9}   vs its control")
    _say("-" * 96)
    for n in names:
        o = st.get(n)
        if not o:
            _say(f"{n:<28}  {status.get(n, '')[:64]}")
            continue
        r = lambda v, good, bad: f"{v:.2f}x {good}" if v >= 1 else f"{1 / v:.2f}x {bad}"
        tail = "" if o["is_control"] or not o["tokens_x"] else \
            f"tokens {r(o['tokens_x'], 'fewer', 'more')}, writing {r(o['write_x'], 'faster', 'slower')}"
        _say(f"{n:<28}{o['valid']:>4}/{o['n']:<2}{f1(o['out_tokens']):>8}{f1(o['passes']):>7}{f2(o['write_s']):>9}{f2(o['total_s']):>9}   {tail}")
    _say(f"\nReport: {os.path.join(out_dir, 'report.html')}  (also summary.md, results.json)")
    return out_dir


def main(argv=None):
    ap = argparse.ArgumentParser(prog="squeezer", description="Efficient structured generation for local LLMs.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("Library use")[0])
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    b = sub.add_parser("bench", help="run the benchmark and write a report")
    g = b.add_argument_group("server (default: use one running on port 8080, else find llama-server and start it "
                             "with your default model)")
    g.add_argument("--server", help="use this running OpenAI-compatible server with GBNF grammar support")
    g.add_argument("--model-name", help="model name to send (default: the server's first model)")
    g.add_argument("--api-key")
    g.add_argument("--llama-server", help="path to llama-server (default: found automatically and remembered)")
    g.add_argument("--model", dest="model_spec", help="model for this run: a .gguf file, or a name / part of a name / "
                                                      "number from `squeezer.py models`")
    g.add_argument("--set-default", action="store_true", help="with --model: also save it as the default")
    g.add_argument("--pick-model", action="store_true", help="choose from the list of models now (saved as the default)")
    g.add_argument("--ctx", type=int, default=8192, help="context size, with --llama-server (default %(default)s)")
    g.add_argument("--ngl", type=int, default=99, help="GPU layers, with --llama-server (default %(default)s)")
    g.add_argument("--server-args", help='more llama-server options, e.g. "--flash-attn on"')
    g.add_argument("--mtp", choices=["auto", "on", "off"], default="auto",
                   help="the model's own multi-token-prediction drafts (llama-server --spec-type draft-mtp): auto (default) "
                        "uses them when this build and this model have them; they speed up writing and change no answers")
    g.add_argument("--thinking", action="store_true", help="leave the model's thinking on (default: switched off on llama.cpp)")
    g.add_argument("--timeout", type=float, default=600, help="seconds per call (default %(default)s)")
    g = b.add_argument_group("what to run")
    g.add_argument("--conditions", help=f"comma-separated (default {','.join(DEFAULT_CONDITIONS)}); all: {', '.join(CONDITIONS)}")
    g.add_argument("--no-controls", action="store_true", help="skip the two controls (free, json_schema)")
    g.add_argument("--repeats", type=int, default=2, help="runs per task and condition (default %(default)s)")
    g.add_argument("--quick", action="store_true", help="three built-in tasks instead of six")
    g.add_argument("--temperature", type=float, default=0.0, help="default 0: differences then come from the format, not from sampling")
    g.add_argument("--max-tokens", type=int, default=1024)
    g.add_argument("--seed", type=int, default=1)
    g = b.add_argument_group("your own schema")
    g.add_argument("--schema", help="a JSON Schema file (.json), or a pydantic file (.py or file.py:ClassName)")
    g.add_argument("--input", help="the text for --schema; @file reads it from a file")
    g.add_argument("--instruction", help='what to do with the input (default "Extract the structured data.")')
    g.add_argument("--name", help="a name for the custom task in the report")
    g.add_argument("--tasks", help="a JSON file with several tasks: [{name, instruction, input, schema}]; schema inline or a path")
    g.add_argument("--builtin", help="built-in tasks to keep: all (default), none, or names: " + ",".join(t["name"] for t in BUILTIN_TASKS))
    g.add_argument("--only-custom", action="store_true", help="same as --builtin none")
    b.add_argument("--out", help="report folder (default squeezer_bench_<time>)")
    b.set_defaults(fn=cmd_bench)
    cm = sub.add_parser("compare", help="run the same tasks through other engines (Outlines, XGrammar, llguidance, "
                                        "fast-forwarding, llama-server, vLLM) and write a report")
    g = cm.add_argument_group("what to run")
    g.add_argument("--engines", help="comma-separated engines, groups or presets (default all). Presets: "
                                     + ", ".join(PRESETS) + " (the draft / speculative-decoding study). Groups: " + ", ".join(GROUPS)
                                     + ". Engines: " + ", ".join(ENGINES))
    g.add_argument("--skip", help="engines or groups to leave out, e.g. --skip vllm,outlines")
    g.add_argument("--repeats", type=int, default=1, help="runs per task and engine (default %(default)s; decoding is greedy, "
                                                          "so repeats only steady the timings)")
    g.add_argument("--quick", action="store_true", help="three built-in tasks instead of six")
    g.add_argument("--max-tokens", type=int, default=1024)
    g = cm.add_argument_group("models and servers")
    g.add_argument("--model", dest="model_spec", help="the GGUF model for the llama.cpp engines: a file, or a name from "
                                                      "`squeezer.py models` (default: your saved default, else a small test model)")
    g.add_argument("--vllm-model", help="the model vLLM serves, as a Hugging Face id (default: the same model as --model, "
                                        "looked up on Hugging Face - an MLX 4-bit build on a Mac)")
    g.add_argument("--ollama-model", help="the model Ollama runs (default: the same model, when --model is one Ollama pulled)")
    g.add_argument("--endpoint", help="also test an OpenAI-compatible endpoint: its base URL, e.g. http://host:8000/v1")
    g.add_argument("--endpoint-model", help="the model name to ask the endpoint for (default: the first it lists)")
    g.add_argument("--endpoint-key", help="its API key (default: $SQUEEZER_API_KEY, then $OPENAI_API_KEY); never written anywhere")
    g.add_argument("--endpoint-extra", help="more request fields for the endpoint, as JSON, e.g. '{\"top_p\": 1}'")
    g.add_argument("--llama-server", help="path to llama-server (default: found automatically)")
    g.add_argument("--vllm", help="path to the vllm command (default: found automatically)")
    g.add_argument("--ctx", type=int, default=8192, help="context size (default %(default)s)")
    g.add_argument("--ngl", type=int, default=99, help="GPU layers for llama.cpp (default %(default)s; 0 = CPU only)")
    g.add_argument("--threads", type=int, help="CPU threads for the in-process engines (default: llama.cpp's choice)")
    g.add_argument("--server-args", help="more llama-server options")
    g.add_argument("--vllm-args", help='more `vllm serve` options, e.g. "--gpu-memory-utilization 0.5"')
    g.add_argument("--vllm-wait", type=float, default=5400, help="seconds to wait for vLLM to start, model download "
                                                                  "included (default %(default)s)")
    g = cm.add_argument_group("installing")
    g.add_argument("--yes", "-y", action="store_true", help="answer yes to every install question")
    g.add_argument("--no-install", action="store_true", help="install nothing; use this Python and whatever is on the machine")
    g.add_argument("--setup-only", action="store_true", help="install what is missing, then stop")
    g = cm.add_argument_group("safety")
    g.add_argument("--mem-limit-gb", type=float, help="stop an in-process engine that uses more memory than this while "
                                                      "building its constraint (default: model size + 8 GB, within 75%% of RAM)")
    g.add_argument("--call-timeout", type=float, default=900, help="seconds without an answer before an engine is stopped "
                                                                   "(default %(default)s)")
    g = cm.add_argument_group("your own schema")
    g.add_argument("--schema", help="a JSON Schema file (.json), or a pydantic file (.py or file.py:ClassName)")
    g.add_argument("--input", help="the text for --schema; @file reads it from a file")
    g.add_argument("--instruction", help='what to do with the input (default "Extract the structured data.")')
    g.add_argument("--name", help="a name for the custom task in the report")
    g.add_argument("--tasks", help="a JSON file with several tasks: [{name, instruction, input, schema}]")
    g.add_argument("--builtin", help="built-in tasks to keep: all (default), none, or names: " + ",".join(t["name"] for t in BUILTIN_TASKS))
    g.add_argument("--only-custom", action="store_true", help="same as --builtin none")
    cm.add_argument("--out", help="report folder (default squeezer_compare_<time>)")
    cm.add_argument("--_worker", help=argparse.SUPPRESS)
    cm.add_argument("--_inner", action="store_true", help=argparse.SUPPRESS)
    cm.set_defaults(fn=cmd_compare)
    gp = sub.add_parser("grammar", help="print the grammar for a schema")
    gp.add_argument("schema")
    gp.add_argument("--format", choices=("compact", "relaxed"), default="compact")
    gp.add_argument("--short-keys", choices=("off", "auto", "all"), default="off")
    gp.set_defaults(fn=cmd_grammar)
    mp = sub.add_parser("models", help="list the models on this machine; set or pick the default")
    mp.add_argument("--pick", action="store_true", help="choose from the list (saved as the default)")
    mp.add_argument("--set", metavar="NAME", help="set the default: a .gguf file, a name, part of a name, or a number from the list")
    mp.add_argument("--dir", metavar="FOLDER", help="also search this folder for .gguf files (remembered)")
    mp.set_defaults(fn=cmd_models)
    cp = sub.add_parser("config", help="show or change the saved defaults")
    cp.add_argument("--llama-server", metavar="PATH", help="where llama-server is (file or folder)")
    cp.add_argument("--model", metavar="NAME", help="the default model (same forms as models --set)")
    cp.add_argument("--reset", action="store_true", help="forget the saved defaults")
    cp.set_defaults(fn=cmd_config)
    ip = sub.add_parser("install-llama", help="download llama.cpp's official release build for this machine")
    ip.add_argument("--backend", choices=("auto", "cuda", "vulkan", "cpu"), default="auto",
                    help="auto: CUDA with an NVIDIA GPU, Metal on macOS, else Vulkan or CPU")
    ip.add_argument("--force", action="store_true", help="download even if a llama-server was found")
    ip.set_defaults(fn=cmd_install)
    st = sub.add_parser("selftest", help="round-trip checks, no server needed")
    st.set_defaults(fn=cmd_selftest)
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_help()
        return 0
    args.fn(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
