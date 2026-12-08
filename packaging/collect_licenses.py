"""Gather the licence texts of everything that goes into the app, to be shipped inside it.

    python packaging/collect_licenses.py            # run with the Python environment the app is built from

Several of the licences ask that their text travels with any copy of the software. This walks the packages the
app needs (requirements.txt and everything those pull in), copies each one's own licence files out of its
installed metadata, and adds Python's. The build scripts run it before PyInstaller; the recipe puts the result
in the app's "licenses" folder, next to THIRD_PARTY_NOTICES.md. llama.cpp's licence is in the app's llama folder.

Result: packaging/build/licenses/<package>-<version>/..., and INDEX.txt listing what each package declares.
A package with no licence file in its metadata is listed in INDEX.txt as such, and the script says so."""
import os
import re
import shutil
import sys
import sysconfig
from importlib import metadata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "build", "licenses")
LICENCE_FILE = re.compile(r"(^|/)(licen[cs]e|copying|notice|authors|copyright)[^/]*$|/licenses/", re.I)
BUILD_ONLY = {"pip", "setuptools", "wheel", "altgraph", "macholib", "pefile", "pywin32-ctypes"}     # never in the app


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def wanted():
    """The names in requirements.txt and, through them, everything they need on this computer."""
    first = []
    for row in open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8"):
        row = row.split("#", 1)[0].strip()
        if row:
            first.append(norm(re.split(r"[<>=!~;\[ ]", row, maxsplit=1)[0]))
    first.append("pyinstaller")                    # its bootloader is the program that starts the app
    seen, todo = {}, list(first)
    while todo:
        name = todo.pop()
        if name in seen or name in BUILD_ONLY:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            seen[name] = None                      # optional, or not for this system
            continue
        seen[name] = dist
        for req in dist.requires or []:
            if "extra ==" in req:
                continue                           # an optional extra the app did not ask for
            todo.append(norm(re.split(r"[<>=!~;\[ (]", req.strip(), maxsplit=1)[0]))
    return {k: v for k, v in seen.items() if v is not None}


def declared(dist):
    md = dist.metadata
    said = md.get("License-Expression") or md.get("License") or ""
    if not said or len(said) > 120:                # some packages paste the whole text there
        said = "; ".join(c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::")) or said[:120]
    return " ".join(said.split()) or "not declared in the package's metadata"


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    rows, bare = [], []
    for name, dist in sorted(wanted().items()):
        folder = os.path.join(OUT, f"{name}-{dist.version}")
        n = 0
        for f in dist.files or []:
            rel = str(f).replace("\\", "/")
            if ".dist-info/" not in rel or not LICENCE_FILE.search(rel.split(".dist-info", 1)[1]):
                continue
            src = dist.locate_file(f)
            if os.path.isfile(src):
                os.makedirs(folder, exist_ok=True)
                shutil.copy2(src, os.path.join(folder, rel.split(".dist-info/", 1)[1].replace("/", "__")))
                n += 1
        if not n:
            bare.append(name)
        home = dist.metadata.get("Home-page") or next((u.split(",", 1)[1].strip() for u in dist.metadata.get_all("Project-URL") or [] if "," in u), "")
        rows.append(f"{name} {dist.version}\n    declared licence: {declared(dist)}\n    {home}\n    "
                    + (f"{n} licence file(s) in {name}-{dist.version}/" if n else "no licence file in the package's metadata: see its home page"))
    # Python itself
    py = next((p for p in (os.path.join(sysconfig.get_paths()["stdlib"], "LICENSE.txt"), os.path.join(sys.base_prefix, "LICENSE.txt"),
                           os.path.join(sys.base_prefix, "LICENSE")) if os.path.isfile(p)), None)
    os.makedirs(os.path.join(OUT, "python"), exist_ok=True)
    if py:
        shutil.copy2(py, os.path.join(OUT, "python", "LICENSE.txt"))
    else:
        import builtins
        with open(os.path.join(OUT, "python", "LICENSE.txt"), "w", encoding="utf-8") as f:
            f.write(str(getattr(builtins, "license", "")) + "\n\nPython Software Foundation License: https://docs.python.org/3/license.html\n")
    rows.insert(0, f"python {sys.version.split()[0]}\n    declared licence: Python Software Foundation License\n    https://www.python.org\n    python/LICENSE.txt")
    with open(os.path.join(OUT, "INDEX.txt"), "w", encoding="utf-8") as f:
        f.write("The software inside this copy of Traslado, with the licence each part declares.\n"
                "Their texts are in the folders next to this file. See also THIRD_PARTY_NOTICES.md.\n\n" + "\n\n".join(rows) + "\n")
    print(f"  licences of {len(rows)} parts in {os.path.relpath(OUT, ROOT)}" + (f"  (no licence file in the metadata of: {', '.join(bare)})" if bare else ""))


if __name__ == "__main__":
    main()
