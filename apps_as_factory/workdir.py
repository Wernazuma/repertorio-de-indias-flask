"""Single source of truth for the ephemeral working directory.

User uploads and every derived file are pure scratch: the authoritative copy lives
in the private ARCA-data GitHub repo (see enciclopedia/data_sink.py), and the server
keeps files only while it is actively processing them. So the working dir is an
OS-temp location OUTSIDE the repo, disposable at any time (a restart just re-hydrates
from the stash) — never the tracked data/uploads folder.

Override with the ARCA_WORK_DIR env var (e.g. a tmpfs mount) if desired.
"""
import os
import re
import shutil
import tempfile
import time

WORK_UPLOADS = (os.environ.get("ARCA_WORK_DIR")
                or os.path.join(tempfile.gettempdir(), "arca_work", "uploads"))


def ensure():
    """Create the working dir (idempotent). Returns the path."""
    os.makedirs(WORK_UPLOADS, exist_ok=True)
    return WORK_UPLOADS


# Abandoned runs are removed after this many days without any change, the same
# period the GitHub stash uses (data_sink.STASH_TTL_DAYS).
MAX_AGE_DAYS = 30

# "<prefix><suffix>" names the app writes. Anything else in the folder is not ours
# and is never deleted. The bare ".csv" / ".geojson" come last so that
# "x_cleaned.csv" is read as run "x", not as run "x_cleaned".
_RUN_FILE = re.compile(
    r"^(?P<prefix>.+?)(?:"
    r"_(?:formatted|cleaned|processing|field_definitions|territory_results"
    r"|original_results|results|undo)\.csv"
    r"|_(?:domain|metadata|bibliography|token|status)\.txt"
    r"|_(?:constraints|undo|missing_sent)\.json|_status\.json(?:\..*tmp)?"
    r"|_(?:phase1a_complete|phase1b_complete|reviewed)\.flag"
    r"|\.csv|\.geojson)$")


def _newest_mtime(path):
    """Latest modification time of a file, or of a folder and all it contains."""
    newest = os.path.getmtime(path)
    for root, _dirs, files in os.walk(path):
        for name in files:
            newest = max(newest, os.path.getmtime(os.path.join(root, name)))
    return newest


def sweep(days=MAX_AGE_DAYS, folder=None):
    """Delete the files of runs untouched for ``days`` days; returns the paths removed.

    Age is judged per RUN, by its most recently changed file, so an old upload is
    kept while work on it continues. Never raises: tidying must not break the app."""
    folder = folder or WORK_UPLOADS
    cutoff = time.time() - days * 86400
    removed = []
    try:
        entries = []                       # (path, name, prefix)
        for name in os.listdir(folder):
            m = _RUN_FILE.match(name)
            path = os.path.join(folder, name)
            if m and os.path.isfile(path):
                entries.append((path, name, m.group("prefix")))
        results = os.path.join(folder, "results")
        if os.path.isdir(results):
            for name in os.listdir(results):
                path = os.path.join(results, name)
                if os.path.isdir(path):
                    entries.append((path, name, name))

        newest = {}
        for path, _name, prefix in entries:
            newest[prefix] = max(newest.get(prefix, 0), _newest_mtime(path))
        # Spare every name that begins with an active prefix: a prefix may itself
        # end in a suffix word ("censo_results"), making its files ambiguous.
        active = tuple(p for p, t in newest.items() if t >= cutoff)
        for path, name, _prefix in entries:
            if name.startswith(active):
                continue
            try:
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                removed.append(path)
            except OSError:
                pass
    except OSError:
        pass
    return removed
