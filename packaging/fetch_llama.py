#!/usr/bin/env python3
"""Fetch llama.cpp's official release build (macOS or Windows), to be shipped inside the app.

    python packaging/fetch_llama.py                 # the build for this Mac's processor
    python packaging/fetch_llama.py --arch x64      # the Intel build
    python packaging/fetch_llama.py --tag b1234     # a specific release instead of the newest
    python packaging/fetch_llama.py --os win --backend vulkan    # the Windows build (vulkan | cuda | cpu)

Windows: the Vulkan build runs on NVIDIA, AMD and Intel graphics and is small, so it is the default. The CUDA
build is faster on NVIDIA cards but adds NVIDIA's runtime libraries (several hundred MB) and runs on nothing else.

Result: packaging/build/llama/<arch>/ (Windows: win-<arch>/) holding llama-server, the libraries it loads, the licence and a VERSION
file. Only what the server needs is kept. The release lookup and download are the Squeezer's own (latest_release,
pick_assets), so the app ships exactly the build the benchmarks were run with when the same tag is given.

The release must have the draft-mtp speculative type for the drafts speed-up; the script says whether it does
when it can run the binary (that is, when the build matches this machine).
"""
import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app", "vendor"))
import squeezer as sqz                                     # noqa: E402


def look_back(win, arch, backend, pages=4):
    """-> (tag, assets, backend used, files, note) of the newest llama.cpp release with a build for this target,
    looking through the last pages x 30 releases."""
    import json
    for page in range(1, pages + 1):
        with sqz._get(f"https://api.github.com/repos/{sqz.LLAMA_REPO}/releases?per_page=30&page={page}") as r:
            releases = json.loads(r.read())
        for rel in releases:
            assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets") or []}
            if not any("-bin-" in n for n in assets):
                continue
            used, files, note = sqz.pick_assets(list(assets), backend=backend if win else "auto", system="windows" if win else "darwin",
                                                machine="arm64" if arch == "arm64" else "x86_64")
            files = [f for f in files if f]
            if files:
                return rel["tag_name"], assets, used, files, note
        if not releases:
            break
    raise SystemExit(f"No {'Windows' if win else 'macOS'} {arch} build in the last {pages * 30} llama.cpp releases. "
                     "Give an older release with --tag, or build llama.cpp for this processor yourself.")


def build_from_source(tag, arch, dest, exe_name="llama-server", jobs=None):
    """Build llama-server for a Mac from the source of release `tag` -> 0. One self-contained program (no libraries
    beside it). Intel: without Metal, as llama.cpp's own Intel builds were (Metal on Intel Macs' graphics is slower
    than the processor, or does not work). Needs git and cmake, which a Mac with Xcode's tools and Homebrew has."""
    for tool in ("git", "cmake"):
        if not shutil.which(tool):
            raise SystemExit(f"No ready-made macOS {arch} build in release {tag}, and {tool} is not installed to build one "
                             f"(brew install {tool}).")
    print(f"  no ready-made macOS {arch} build in release {tag}: building llama-server from its source (some minutes)", flush=True)
    work = tempfile.mkdtemp(prefix="llama-src-")
    try:
        src, out = os.path.join(work, "llama.cpp"), os.path.join(work, "build")
        subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", tag, f"https://github.com/{sqz.LLAMA_REPO}.git", src], check=True)
        cfg = ["cmake", "-S", src, "-B", out, "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DLLAMA_CURL=OFF", "-DLLAMA_OPENSSL=OFF",
               "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_TOOLS=ON", "-DLLAMA_BUILD_SERVER=ON", "-DGGML_NATIVE=OFF"]
        if sys.platform == "darwin":
            cfg += [f"-DCMAKE_OSX_ARCHITECTURES={'arm64' if arch == 'arm64' else 'x86_64'}", "-DCMAKE_OSX_DEPLOYMENT_TARGET=12.0",
                    f"-DGGML_METAL={'ON' if arch == 'arm64' else 'OFF'}"]
        subprocess.run(cfg, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["cmake", "--build", out, "--config", "Release", "--target", "llama-server", "-j", str(jobs or os.cpu_count() or 4)],
                       check=True, stdout=subprocess.DEVNULL)
        built = next((os.path.join(dp, exe_name) for dp, _d, fns in os.walk(out) if exe_name in fns), None)
        if not built:
            raise SystemExit("The build finished without a llama-server in it.")
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        shutil.copy2(built, os.path.join(dest, exe_name))
        os.chmod(os.path.join(dest, exe_name), 0o755)
        for fn in os.listdir(src):
            if fn.upper().startswith("LICENSE") and os.path.isfile(os.path.join(src, fn)):
                shutil.copy2(os.path.join(src, fn), os.path.join(dest, fn))
        with open(os.path.join(dest, "VERSION"), "w") as f:
            f.write(f"llama.cpp {tag} macos-{arch} (built from source)\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    exe = os.path.join(dest, exe_name)
    print(f"llama.cpp {tag} ({arch}), built from source: {os.path.getsize(exe) / 2 ** 20:.0f} MB -> {dest}")
    try:
        text = (lambda r: r.stdout + r.stderr)(subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=60))
        print("  draft-mtp (MTP drafts): " + ("available" if "draft-mtp" in text else "NOT in this build"))
        print("  --mmproj (image input): " + ("available" if "--mmproj" in text else "NOT in this build"))
    except Exception:
        print("  (this build is for another kind of computer, so it was not run here)")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", choices=("arm64", "x64"), help="default: this machine's")
    ap.add_argument("--tag", help="a llama.cpp release tag (default: the newest with ready-made builds)")
    ap.add_argument("--os", dest="osname", choices=("mac", "win"), help="default: this machine's")
    ap.add_argument("--backend", choices=("vulkan", "cuda", "cpu"), default="vulkan", help="Windows only")
    ap.add_argument("--force", action="store_true", help="fetch even if the folder is already filled")
    args = ap.parse_args()
    m = platform.machine().lower()
    arch = args.arch or ("arm64" if ("arm" in m or "aarch64" in m) else "x64")
    win = (args.osname or ("win" if os.name == "nt" else "mac")) == "win"
    exe_name = "llama-server.exe" if win else "llama-server"
    dest = os.path.join(HERE, "build", "llama", ("win-" if win else "") + arch)
    if os.path.isfile(os.path.join(dest, exe_name)) and not args.force:
        print(f"already there: {dest}  (--force to fetch again)")
        return 0
    print("Looking up the llama.cpp release ...", flush=True)
    tag, assets = sqz._release(args.tag) if args.tag else sqz.latest_release()
    used, files, note = sqz.pick_assets(list(assets), backend=args.backend if win else "auto",
                                        system="windows" if win else "darwin",
                                        machine="arm64" if arch == "arm64" else "x86_64")
    files = [f for f in files if f]
    if not files and not win:
        # llama.cpp stopped publishing ready-made Intel Mac builds (none since late 2026), so there the server is
        # built from the release's source, on this Mac: the same release as the Apple Silicon app carries.
        return build_from_source(tag, arch, dest, exe_name)
    if not files and not args.tag:
        newest = tag
        tag, assets, used, files, note = look_back(win, arch, args.backend)
        print(f"  release {newest} has no Windows {arch} build: using {tag}, the newest that has one")
    if not files:
        raise SystemExit(f"No {'Windows' if win else 'macOS'} {arch} build in release {tag} ({note}).")
    if win and used != args.backend:
        print(f"  no {args.backend} build in this release: using the {used} one ({note})")
    work = tempfile.mkdtemp(prefix="llama-fetch-")
    try:
        for fn in files:
            arc = os.path.join(work, fn)
            sqz._download(assets[fn], arc)
            sqz._extract(arc, work)
            os.remove(arc)
        src = next((dp for dp, _d, fns in os.walk(work) if exe_name in fns), None)
        if not src:
            raise SystemExit(f"The download has no {exe_name} in it.")
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        kept = 0
        if win:                                            # the CUDA runtime unpacks next to, not inside, the build
            for dp, _d, fns in os.walk(work):
                for fn in fns:
                    if fn.lower().endswith(".dll") and dp != src and not os.path.exists(os.path.join(src, fn)):
                        shutil.copy2(os.path.join(dp, fn), os.path.join(src, fn))
        for fn in sorted(os.listdir(src)):
            p = os.path.join(src, fn)
            if win:
                if fn == exe_name or fn.lower().endswith(".dll") or fn.upper().startswith("LICENSE"):
                    shutil.copy2(p, os.path.join(dest, fn))
                    kept += 1
                continue
            if fn == "llama-server" or fn.endswith(".dylib") or fn.upper().startswith("LICENSE"):
                if os.path.islink(p):
                    os.symlink(os.readlink(p), os.path.join(dest, fn))
                else:
                    shutil.copy2(p, os.path.join(dest, fn))
                    if not fn.upper().startswith("LICENSE"):
                        os.chmod(os.path.join(dest, fn), 0o755)
                kept += 1
        with open(os.path.join(dest, "VERSION"), "w") as f:
            f.write(f"llama.cpp {tag} {'win-' + used if win else 'macos'}-{arch}\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    size = sum(os.path.getsize(os.path.join(dest, f)) for f in os.listdir(dest) if not os.path.islink(os.path.join(dest, f)))
    print(f"llama.cpp {tag} ({arch}): {kept} files, {size / 2 ** 20:.0f} MB -> {dest}")
    exe = os.path.join(dest, exe_name)
    try:
        helptext = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=60)
        text = helptext.stdout + helptext.stderr
        print("  draft-mtp (MTP drafts): " + ("available" if "draft-mtp" in text else "NOT in this build - choose a newer --tag"))
        print("  --mmproj (image input): " + ("available" if "--mmproj" in text else "NOT in this build"))
    except Exception:
        print("  (this build is for another kind of computer, so it was not run here)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
