"""Where this copy of Traslado is published: "owner/name" on GitHub, where the app looks for newer versions
(Settings has the switch). Empty: the app never looks.

The address itself is in app/repo_address.py, which packaging/setup_repo.sh writes (and packaging/release.sh
puts back from the git remote if it is missing). It is kept apart from this file on purpose: this file comes with
every copy of the source, so an update unpacked over a project folder replaced it with an empty address, and the
installers built after that never looked for updates. repo_address.py is not part of the source that is passed
around, so nothing overwrites it. It is an address, not a secret; no key or token belongs in either file."""
try:
    from .repo_address import REPO
except ImportError:
    REPO = ""
REPO = REPO if isinstance(REPO, str) else ""
