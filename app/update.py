"""Is there a newer Traslado? Asks GitHub for the latest release of the repository in app/repo.py.

One small request, no account and no key: it sends nothing about the user or their documents. It runs once when
the app starts (and when asked), only if a repository is set and the switch in Settings is on. A private
repository answers "not found" without a login, so updates need a public one."""
import json
import logging
import os
import platform
import re
import threading
import time
import urllib.error
import urllib.request

from . import __version__, repo
from .download import _context
from .paths import machine_arch

log = logging.getLogger("traslado.update")
API = "https://api.github.com/repos/{}/releases/latest"


def parse(v):
    """'v0.26.0' -> (0, 26, 0). Anything that is not numbers and dots -> ()."""
    m = re.match(r"^v?(\d+(?:\.\d+)*)$", str(v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def newer(found, mine=__version__):
    a, b = parse(found), parse(mine)
    return bool(a) and bool(b) and a > b


def valid_repo(r):
    return bool(re.match(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$", r or ""))


def pick_asset(assets, system=None, arch=None):
    """The installer for this computer among a release's files -> {name, url, size} or None."""
    system = (system or platform.system()).lower()
    arch = arch or machine_arch()
    if system == "darwin":
        want = lambda n: n.endswith(f"-{arch}.dmg")
    elif system == "windows":
        want = lambda n: n.lower().endswith("-setup.exe")
    else:
        return None
    for a in assets or []:
        name, url = str(a.get("name") or ""), str(a.get("browser_download_url") or "")
        if want(name) and url.startswith("https://github.com/"):
            return {"name": name, "url": url, "size": int(a.get("size") or 0)}
    return None


class Updates:
    def __init__(self, settings, repo_name=None, api=API, fetch=None):
        # the two environment variables are for trying the notice out against a stand-in server
        self.settings, self.fetch = settings, fetch or self._fetch
        self.api = os.environ.get("TRASLADO_UPDATE_API") or api
        self.repo = (os.environ.get("TRASLADO_REPO") or repo.REPO) if repo_name is None else repo_name
        self.lock = threading.Lock()
        self.found, self.error, self.at, self.busy = None, "", 0.0, False

    def enabled(self):
        return valid_repo(self.repo) and bool(self.settings.get().get("check_updates", True))

    def _fetch(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": "Traslado/" + __version__,
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15, context=_context()) as r:
            return json.load(r)

    def check(self):
        """Ask now. Never raises: the answer, or the reason there is none, is in state()."""
        if not valid_repo(self.repo):
            return self.state()
        with self.lock:
            if self.busy:
                return self.state()
            self.busy = True
        found, error = None, ""
        try:
            rel = self.fetch(self.api.format(self.repo))
            tag = str(rel.get("tag_name") or "")
            page = str(rel.get("html_url") or "")
            if not page.startswith("https://github.com/"):
                page = f"https://github.com/{self.repo}/releases/latest"
            if newer(tag):
                found = {"version": ".".join(map(str, parse(tag))), "page": page,
                         "notes": str(rel.get("body") or "").strip()[:4000], "asset": pick_asset(rel.get("assets"))}
        except urllib.error.HTTPError as e:
            error = ("No release has been published yet, or the repository is private." if e.code == 404
                     else f"GitHub answered {e.code}.")
        except Exception as e:                                  # offline, a timeout, an answer that is not JSON
            error = "GitHub could not be reached." if isinstance(e, OSError) else "GitHub's answer could not be read."
            log.info("update check: %r", e)
        with self.lock:
            self.found, self.error, self.at, self.busy = found, error, time.time(), False
        return self.state()

    def check_soon(self):
        if self.enabled():
            threading.Thread(target=self.check, name="update-check", daemon=True).start()

    def state(self):
        s = self.settings.get()
        with self.lock:
            f = self.found
            return {"repo": self.repo if valid_repo(self.repo) else "", "on": bool(s.get("check_updates", True)),
                    "current": __version__, "checked": self.at, "busy": self.busy, "error": self.error,
                    "found": f, "show": bool(f and f["version"] != s.get("update_skip"))}

    def link(self, which):
        """The address to open for the found version: its installer, or its page. None when there is none."""
        with self.lock:
            f = self.found
        if not f:
            return None
        if which == "asset" and f.get("asset"):
            return f["asset"]["url"]
        return f["page"]
