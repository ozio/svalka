"""Constants and small helpers shared by every command."""
import datetime
import json
import os
import re
import subprocess
import sys


GIB = 1024 ** 3


IS_WIN = sys.platform.startswith("win")


IS_MAC = sys.platform == "darwin"


CLASSES = ("tmp", "cache", "work", "worktrees", "keep")


TMP_MAX_AGE = 24 * 3600                 # tmp/ entries older than this go


WORK_DAYS = 14                          # work/ and worktrees/ go this long after last_active


STALE_DAYS = 30                         # sessions with no known transcript: clean after this


CACHE_MIN_FREE_GB = 20                  # cache/ is trimmed when a disk has less free space


CACHE_MIN_FREE_PCT = 5                  # ... than max(this many GB, this % of the disk)


GC_EVERY = 6 * 3600                     # background gc from `hook start` at most this often


DEAD_GRACE = 3600                       # a session must be idle this long to count as dead


MAX_SCAN = 20000                        # files scanned per session when syncing a manifest


KEEP_LIST_MAX = 50


ROOT_NAME = ".svalka"                   # the root folder, in the home folder and on each disk


LEGACY_ROOT_NAME = ".agents-artifacts"  # before 0.4.0; `svalka.py migrate-root` moves it


def root_dir():
    return os.path.normpath(os.path.expanduser(os.environ.get("SVALKA_ROOT") or "~/" + ROOT_NAME))


def now():
    return datetime.datetime.now().astimezone()


def iso(dt=None):
    return (dt or now()).isoformat(timespec="seconds")


def parse_iso(s):
    try:
        return datetime.datetime.fromisoformat(str(s)).timestamp()
    except Exception:
        return None


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def read_json(path):
    with open(path, encoding="utf-8-sig") as f:   # PowerShell writes UTF-8 with a BOM
        return json.load(f)


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def version():
    for p in (os.path.join(root_dir(), "VERSION"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "VERSION")):
        try:
            return read_text(p).strip()
        except OSError:
            pass
    return "?"


def safe_id(s):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "").strip())


def run(cmd, timeout=3, cwd=None):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, text=True,
                           errors="replace", cwd=cwd)
        return p.returncode, p.stdout
    except Exception:
        return -1, ""


def ensure_private(path):
    """Only the owner may read Svalka roots (dumps and reports can hold secrets). POSIX only:
    on Windows the user profile is private already; see README → Platforms for other disks."""
    if IS_WIN:
        return
    try:
        if os.stat(path).st_mode & 0o077:
            os.chmod(path, 0o700)
    except OSError:
        pass


def makedirs(path):
    os.makedirs(path, mode=0o700, exist_ok=True)


def human(n):
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if unit in ("B", "K") else f"{n:.1f}{unit}"
        n /= 1024


def tree_size(path, limit=None):
    """(bytes, files, truncated) of a folder, without following symlinks."""
    total = count = 0
    for dirpath, dirnames, filenames in os.walk(path):
        for name in filenames:
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_size
            except OSError:
                pass
            count += 1
            if limit and count >= limit:
                return total, count, True
    return total, count, False


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
    return default
