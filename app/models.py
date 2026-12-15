"""Finding models on this machine for the server the app starts itself.

The search itself is the Squeezer's (find_models: .gguf files in the usual folders, plus what Ollama has pulled).
What is added here is app glue: a vision model needs its image projector, which is often a second file
(mmproj-*.gguf next to the model, or a separate layer of an Ollama model), and llama-server must be given it."""
import json
import os
import re

from .vendor import squeezer as sqz


def _ollama_roots():
    return [r for r in (os.environ.get("OLLAMA_MODELS"), os.path.join(os.path.expanduser("~"), ".ollama", "models"))
            if r and os.path.isdir(r)]


def _ollama_projectors():
    """{real path of a model blob: path of its projector blob} for every Ollama model that has one."""
    out = {}
    for root in _ollama_roots():
        man = os.path.join(root, "manifests")
        if not os.path.isdir(man):
            continue
        for dp, _dns, fns in os.walk(man):
            for fn in fns:
                try:
                    with open(os.path.join(dp, fn), encoding="utf-8") as f:
                        layers = json.load(f).get("layers") or []
                except (OSError, ValueError):
                    continue
                blob = lambda ly: os.path.join(root, "blobs", str(ly["digest"]).replace(":", "-"))
                model = next((ly for ly in layers if str(ly.get("mediaType", "")).endswith("image.model") and ly.get("digest")), None)
                proj = next((ly for ly in layers if str(ly.get("mediaType", "")).endswith("image.projector") and ly.get("digest")), None)
                if model and proj and os.path.isfile(blob(proj)):
                    out[os.path.realpath(blob(model))] = blob(proj)
    return out


def projector_for(model_path, ollama=None):
    """The image projector that goes with a model file, or '' when none is found (some models carry it inside
    the main file; the connection test then shows whether images work)."""
    if not model_path:
        return ""
    real = os.path.realpath(model_path)
    ollama = _ollama_projectors() if ollama is None else ollama
    if real in ollama:
        return ollama[real]
    folder = os.path.dirname(model_path)
    try:
        cands = [f for f in os.listdir(folder) if f.lower().endswith(".gguf") and "mmproj" in f.lower()]
    except OSError:
        return ""
    if not cands:
        return ""
    if len(cands) == 1:
        return os.path.join(folder, cands[0])
    stem = re.sub(r"[-._](q\d\w*|f16|bf16|fp16)(\.gguf)?$", "", os.path.basename(model_path).lower().removesuffix(".gguf"))
    words = set(re.split(r"[-._]+", stem))
    best = max(cands, key=lambda c: len(words & set(re.split(r"[-._]+", c.lower()))))
    return os.path.join(folder, best)


def list_models(extra_dirs=None):
    """-> [{name, path, size_gb, source, mmproj}] biggest first. Call with the working directory set somewhere
    small: the search also looks in the current folder."""
    # Traslado's own downloads are always looked at: before 0.35 they were not, so a model it had downloaded was
    # missing from the list of models to compare, and from Settings' list once another model was chosen
    from .paths import data_dir
    own = str(data_dir() / "models")
    try:
        found = sqz.find_models({"model_dirs": list(extra_dirs or []) + [own]})
    except Exception:
        found = []
    oll = _ollama_projectors()
    out = []
    for m in found:
        out.append({"name": m["name"], "path": m["path"], "size_gb": round(m["size"] / 2 ** 30, 1),
                    "source": "Ollama" if m["source"] == "ollama" else os.path.dirname(m["path"]),
                    "mmproj": projector_for(m["path"], oll)})
    return sorted(out, key=lambda m: -m["size_gb"])
