#!/usr/bin/env python3
"""Svalka: one place for everything AI agents produce.

Python 3.8+, stdlib only, macOS / Linux / Windows. Rules: <root>/README.md.

Hooks (stdin: the agent's hook JSON; they never fail the host session):
  svalka.py hook start  <agent>   SessionStart: session folder, disks, earlier sessions in
                                  this project, delegation; runs a throttled background gc
  svalka.py hook prompt <agent>   UserPromptSubmit: picks up a `svalka-parent:` line
  svalka.py hook end    <agent>   Stop / SessionEnd: syncs the session's manifest.json

Commands:
  svalka.py ls [-n N] [--agent A] [--project P] [--all]   recent sessions
  svalka.py find TEXT                                      search manifests
  svalka.py du                                             disk usage by disk / agent / class
  svalka.py gc [--apply] [--quiet]                         clean up (dry run by default)
  svalka.py doctor                                         check the installation
  svalka.py res ls [--all]                                 resources outside the folders
  svalka.py res add --session A/ID --kind K --id ID [--name N] [--lifetime tmp|work|keep]
                    [--note TEXT] [--cleanup CMD]          record one
  svalka.py res name --session A/ID --purpose P            the mark to name a resource with
  svalka.py res rm --session A/ID --id ID                  delete (adapter kinds) and mark removed
  svalka.py sim create --session A/ID --type "iPhone 17" [--runtime R] [--purpose P] [--lifetime L]
                                                           marked, recorded iOS simulator
  svalka.py install-hooks [--apply] [--remove] [--python P] [--agents a,b]
                                                           add Svalka hooks to installed agents
  svalka.py migrate-root [--apply]                         move roots named .agents-artifacts
                                                           (before 1.0.0) to .svalka
  svalka.py version
"""
import datetime
import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time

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
PARENT_RE = re.compile(r"(?im)^\s*svalka-parent:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.:-]+)\s*$")


# ================================================================ basics

ROOT_NAME = ".svalka"                   # the root folder, in the home folder and on each disk
LEGACY_ROOT_NAME = ".agents-artifacts"  # before 1.0.0; `svalka.py migrate-root` moves it


def root_dir():
    env = os.environ.get("SVALKA_ROOT") or os.environ.get("AGENTS_ARTIFACTS")
    if env:
        return os.path.normpath(os.path.expanduser(env))
    new, old = (os.path.normpath(os.path.expanduser("~/" + n)) for n in (ROOT_NAME, LEGACY_ROOT_NAME))
    # An installation not yet migrated keeps working where it is until `migrate-root`.
    if not os.path.exists(new) and os.path.isdir(old) and not os.path.islink(old):
        return old
    return new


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
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def version():
    for p in (os.path.join(root_dir(), "VERSION"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "VERSION")):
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


# ================================================================ volumes.toml

def load_toml(path):
    text = read_text(path)
    try:
        import tomllib  # 3.11+
        return tomllib.loads(text)
    except ImportError:
        return _mini_toml(text)


def _mini_toml(text):
    """Just enough TOML for volumes.toml: [[volume]] tables of strings / string arrays."""
    vols, cur, buf = [], None, ""
    for raw in text.splitlines():
        line = buf + raw
        stripped = re.sub(r'\s+#[^"\']*$', "", line).strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.count("[") > stripped.count("]") and "=" in stripped:
            buf = stripped + " "
            continue
        buf = ""
        if stripped == "[[volume]]":
            cur = {}
            vols.append(cur)
            continue
        m = re.match(r'([A-Za-z0-9_]+)\s*=\s*(.+)$', stripped)
        if not m or cur is None:
            continue
        key, val = m.group(1), m.group(2).strip()
        strings = re.findall(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'', val)
        items = [a.replace('\\"', '"').replace("\\\\", "\\") if a else b for a, b in strings]
        cur[key] = items if val.startswith("[") else (items[0] if items else val)
    return {"volume": vols}


def volumes():
    try:
        return load_toml(os.path.join(root_dir(), "volumes.toml")).get("volume", [])
    except Exception:
        return []


def linux_mounts():
    out = []
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    out.append((parts[0], parts[1].replace("\\040", " ")))
    except OSError:
        pass
    return out


def mount_for_uuid(uuid):
    if not uuid:
        return None
    if IS_MAC:
        import plistlib
        try:
            out = subprocess.run(["diskutil", "info", "-plist", uuid],
                                 capture_output=True, timeout=3).stdout
            return plistlib.loads(out).get("MountPoint") or None
        except Exception:
            return None
    if IS_WIN:
        # accept a bare GUID, {GUID} or the full \\?\Volume{GUID}\ path
        g = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", uuid)
        want, cur = (g.group(0).lower() if g else uuid.strip("{}").lower()), None
        for line in run(["mountvol"])[1].splitlines():
            line = line.strip()
            m = re.match(r'\\\\\?\\Volume\{([0-9a-fA-F-]+)\}\\', line)
            if m:
                cur = m.group(1).lower()
            elif cur == want and re.match(r'^[A-Za-z]:\\', line):
                return line
        return None
    dev = os.path.realpath(os.path.join("/dev/disk/by-uuid", uuid))
    if os.path.exists(dev):
        for src, target in linux_mounts():
            if os.path.realpath(src) == dev:
                return target
    return None


def other_mounts():
    if IS_MAC:
        return [mp for mp in sorted(glob.glob("/Volumes/*"))
                if os.path.ismount(mp) and os.path.realpath(mp) != "/"]
    if IS_WIN:
        sysdrive = os.environ.get("SystemDrive", "C:").upper().rstrip("\\") + "\\"
        lister = getattr(os, "listdrives", None)
        letters = lister() if lister else [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                                           if os.path.exists(f"{c}:\\")]
        return [d for d in letters if d.upper() != sysdrive]
    skip = ("/proc", "/sys", "/dev", "/snap", "/var/lib", "/boot", "/efi")
    res = []
    for src, target in linux_mounts():
        if not src.startswith("/dev/") or src.startswith("/dev/loop"):
            continue
        if target == "/" or target.startswith(skip) or target in ("/home", "/var", "/usr", "/tmp"):
            continue
        if target.startswith("/run/") and not target.startswith("/run/media/"):
            continue
        res.append(target)
    return sorted(set(res))


def resolve_volume(v):
    """Current root path of a registered volume, or None if it isn't mounted."""
    root = os.path.normpath(os.path.expanduser(v["root"])) if v.get("root") else ""
    parent = os.path.dirname(root.rstrip("/\\")) or root
    # An external disk's mount folder can outlive the disk (stale /Volumes/X): require a real mount.
    if root and os.path.isdir(parent) and (v.get("kind") != "external" or os.path.ismount(parent)):
        return root
    mp = mount_for_uuid(v.get("uuid"))
    return os.path.join(mp, os.path.basename(root.rstrip("/\\")) or ROOT_NAME) if mp else None


def mounted_roots():
    """[(id, kind, root, volume entry)] of mounted roots; the main root first."""
    main = root_dir()
    vols = volumes()
    main_v = next((v for v in vols if os.path.normcase(os.path.realpath(os.path.expanduser(v.get("root", "")))) ==
                   os.path.normcase(os.path.realpath(main))), {})
    res, seen = [("internal", "internal", main, main_v)], {os.path.normcase(os.path.realpath(main))}
    for v in vols:
        r = resolve_volume(v)
        if r and os.path.normcase(os.path.realpath(r)) not in seen:
            seen.add(os.path.normcase(os.path.realpath(r)))
            res.append((v.get("id", "?"), v.get("kind", "?"), r, v))
    return res


def free_gib(path):
    try:
        return shutil.disk_usage(path).free / GIB
    except OSError:
        return None


# ================================================================ sessions

def session_dirs(root=None):
    return sorted(d for d in glob.glob(os.path.join(root or root_dir(), "*", "sessions", "*"))
                  if os.path.isdir(d))


def find_session(agent, sid, root=None):
    hits = glob.glob(os.path.join(root or root_dir(), agent, "sessions", "*_" + glob.escape(sid)))
    return sorted(hits)[0] if hits else None


def new_session_path(agent, sid):
    return os.path.join(root_dir(), agent, "sessions", f"{now():%Y-%m-%d}_{sid}")


def manifests():
    """[(session_dir, manifest)] for every session in the main root."""
    out = []
    for d in session_dirs():
        mf = os.path.join(d, "manifest.json")
        if os.path.isfile(mf):
            try:
                out.append((d, read_json(mf)))
            except Exception:
                pass
    return out


def project_root(cwd):
    if not cwd or not os.path.isdir(cwd):
        return cwd or None
    code, out = run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], timeout=2)
    top = out.strip() if code == 0 else ""
    return os.path.normpath(top) if top else os.path.normpath(cwd)


def last_active_ts(m, d):
    ts = parse_iso(m.get("last_active"))
    if ts is None:
        try:
            ts = os.path.getmtime(os.path.join(d, "manifest.json"))
        except OSError:
            ts = 0
    return ts


def sync_manifest(d, agent, payload, create=False):
    """Fill in the fields hooks own; leave the agent's (task, notes, parent_session) alone."""
    mf = os.path.join(d, "manifest.json")
    if os.path.isfile(mf):
        try:
            m = read_json(mf)
        except Exception:
            return None                       # never clobber a manifest we can't parse
    elif create or os.path.isdir(d):
        m = {}
    else:
        return None
    makedirs(d)
    sid = safe_id(payload.get("session_id")) or m.get("session_id")
    cwd = payload.get("cwd") or m.get("cwd")
    m.setdefault("agent", agent)
    if sid:
        m.setdefault("session_id", sid)
    m.setdefault("created", iso())
    m["last_active"] = iso()
    if cwd:
        m["cwd"] = cwd
        if not m.get("project_root"):
            m["project_root"] = project_root(cwd)
        m.setdefault("project", os.path.basename(m["project_root"] or cwd))
    if payload.get("transcript_path"):
        m["transcript_path"] = payload["transcript_path"]
    m.setdefault("machine", platform.node())
    m.setdefault("task", "")
    m.setdefault("parent_session", None)

    # Inventory per lifetime class; every file in keep/ gets listed in `files`.
    inv, scanned = {}, 0
    for cls in CLASSES:
        p = os.path.join(d, cls)
        if os.path.isdir(p):
            size, count, cut = tree_size(p, limit=max(MAX_SCAN - scanned, 1))
            scanned += count
            inv[cls] = {"files": count, "bytes": size}
            if cut:
                inv[cls]["truncated"] = True
    m["inventory"] = inv
    files = [f for f in (m.get("files") or []) if isinstance(f, dict)]
    known = {f.get("path") for f in files}
    added = 0
    for dirpath, _, names in os.walk(os.path.join(d, "keep")):
        for n in sorted(names):
            rel = os.path.relpath(os.path.join(dirpath, n), d).replace("\\", "/")
            if rel not in known and added < KEEP_LIST_MAX:
                files.append({"path": rel})
                known.add(rel)
                added += 1
    for f in files:                            # flag listed local files that are gone
        if f.get("path") and not f.get("volume") and not os.path.isabs(f["path"]):
            if os.path.exists(os.path.join(d, f["path"])):
                f.pop("missing", None)
            else:
                f["missing"] = True
    m["files"] = files
    m.setdefault("worktrees", [])
    write_json(mf, m)
    return m


# ================================================================ hooks

HOST_EVENT = {}                          # the event name the agent sent, echoed back


def emit(event, text):
    if text:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": HOST_EVENT.get("name") or event, "additionalContext": text}}) + "\n")


AGENT_DIRS = {".claude": "claude", ".codex": "codex", ".grok": "grok", ".qwen": "qwen",
              ".gemini": "gemini", ".cursor": "cursor"}


def detect_agent(arg, payload):
    """The agent named in the hook command, unless the transcript says otherwise: Grok, for
    one, also runs the hooks it finds in ~/.claude/settings.json."""
    parts = re.split(r"[\\/]", str(payload.get("transcript_path") or ""))
    for part in parts:
        if part in AGENT_DIRS:
            return AGENT_DIRS[part]
    if arg == "claude" and any(k.startswith("GROK_") for k in os.environ):
        return "grok"
    return arg


def disk_lines():
    lines, seen = [], set()
    for v in volumes():
        vid, kind = v.get("id", "?"), v.get("kind", "?")
        r = resolve_volume(v)
        if not r:
            lines.append(f"  - {vid} ({kind}): not mounted")
            continue
        base = os.path.dirname(r.rstrip("/\\")) or r
        seen.add(os.path.normcase(os.path.realpath(base)))
        fg = free_gib(base)
        lines.append(f"  - {vid} ({kind}): {r}, " + (f"{fg:.0f}G free" if fg is not None else "free space unknown"))
    for mp in other_mounts():
        if os.path.normcase(os.path.realpath(mp)) in seen:
            continue
        try:
            u = shutil.disk_usage(mp)
        except OSError:
            continue
        if u.total >= GIB:
            lines.append(f"  - unregistered: {mp}, {u.free / GIB:.0f}G free")
    return lines


def earlier_in_project(proj, cwd, exclude_dir, limit=5):
    wanted = {os.path.normcase(os.path.normpath(x)) for x in (proj, cwd) if x}
    if not wanted:
        return []
    hits = []
    for d, m in manifests():
        if exclude_dir and os.path.normcase(d) == os.path.normcase(exclude_dir):
            continue
        if m.get("state") == "dead" and not any(str(f.get("path", "")).startswith("keep/")
                                                for f in m.get("files") or [] if isinstance(f, dict)):
            continue
        mp = m.get("project_root") or m.get("cwd") or ""
        if mp and os.path.normcase(os.path.normpath(mp)) in wanted:
            hits.append((last_active_ts(m, d), d, m))
    hits.sort(key=lambda h: h[0], reverse=True)
    out = []
    for ts, d, m in hits[:limit]:
        when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        task = (m.get("task") or "no task recorded").strip().replace("\n", " ")[:100]
        keep = [f["path"] for f in (m.get("files") or [])
                if isinstance(f, dict) and str(f.get("path", "")).startswith("keep/")
                and not f.get("missing")][:3]
        line = f"  - {m.get('agent', '?')} {when} \"{task}\" → {d}"
        if keep:
            line += " (" + ", ".join(keep) + ")"
        out.append(line)
    return out


def maybe_background_gc():
    stamp = os.path.join(root_dir(), ".gc-last")
    try:
        if time.time() - os.path.getmtime(stamp) < GC_EVERY:
            return
    except OSError:
        pass
    try:
        makedirs(root_dir())
        ensure_private(root_dir())
        with open(stamp, "w", encoding="utf-8") as f:
            f.write(iso() + "\n")
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if IS_WIN:
            kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "gc", "--apply", "--quiet"], **kw)
    except Exception:
        pass


def hook_start(agent, payload):
    sid = safe_id(payload.get("session_id"))
    cwd = payload.get("cwd") or os.getcwd()
    proj = project_root(cwd)
    parent = os.environ.get("SVALKA_PARENT", "").strip()

    d = find_session(agent, sid) if sid else None
    if d:
        sync_manifest(d, agent, payload)
    elif sid:
        d = new_session_path(agent, sid)
        if parent:                              # delegated work: create now to keep the link
            m = sync_manifest(d, agent, payload, create=True)
            if m is not None and not m.get("parent_session"):
                m["parent_session"] = parent
                write_json(os.path.join(d, "manifest.json"), m)

    ensure_private(root_dir())
    lines = [f"Svalka v{version()}, rules: {os.path.join(root_dir(), 'README.md')}"]
    if d:
        state = "exists" if os.path.isdir(d) else "not created yet, create on first write"
        lines.append(f"- this session: {agent}/{sid}, folder {d} ({state})")
        lines.append(f"- when delegating to another agent, add the line `svalka-parent: {agent}/{sid}` to its task")
    else:
        lines.append("- session id unknown: use "
                     + os.path.join(root_dir(), agent, "sessions", "<today>_<HHMMSS>-<rand>"))
    if parent:
        lines.append(f"- delegated by {parent} (parent_session is set): put results in your own folder")
    disks = disk_lines()
    if disks:
        lines.append("- disks:")
        lines.extend(disks)
    earlier = earlier_in_project(proj, cwd, d)
    if earlier:
        lines.append(f"- earlier sessions in this project ({proj}), newest first; "
                     "read their manifest.json / keep/ when relevant:")
        lines.extend(earlier)
    emit("SessionStart", "\n".join(lines))
    maybe_background_gc()


def hook_prompt(agent, payload):
    m = PARENT_RE.search(str(payload.get("prompt") or ""))
    sid = safe_id(payload.get("session_id"))
    if not m or not sid:
        return
    parent = m.group(1)
    d = find_session(agent, sid) or new_session_path(agent, sid)
    man = sync_manifest(d, agent, payload, create=True)
    if man is None:
        return
    if man.get("parent_session") != parent:
        man["parent_session"] = parent
        write_json(os.path.join(d, "manifest.json"), man)
    pagent, _, psid = parent.partition("/")
    pdir = find_session(pagent, safe_id(psid))
    emit("UserPromptSubmit",
         f"Svalka: this task was delegated by {parent}; your session folder {d} records it as "
         f"parent_session. Put your results there (deliverables in keep/)."
         + (f" The parent's folder: {pdir}" if pdir else ""))


def hook_end(agent, payload):
    sid = safe_id(payload.get("session_id"))
    d = find_session(agent, sid) if sid else None
    if d:
        sync_manifest(d, agent, payload)


def cmd_hook(args):
    if len(args) < 2:
        return
    event, agent = args[0], args[1]
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}
    HOST_EVENT["name"] = payload.get("hook_event_name")
    agent = detect_agent(agent, payload)
    {"start": hook_start, "prompt": hook_prompt, "end": hook_end}.get(event, lambda *a: None)(agent, payload)


# ================================================================ gc

def transcript_state(m):
    """'alive', 'gone' or 'unknown' for the agent conversation behind a session."""
    tp = m.get("transcript_path")
    if not tp:
        return "unknown"
    if os.path.exists(tp):
        return "alive"
    base = os.path.basename(tp)
    # Archived (not deleted) conversations move elsewhere: look for the same file name.
    for pat in ("~/.codex/archived_sessions/**/" + base, "~/.claude/projects/*/" + base):
        if glob.glob(os.path.expanduser(pat), recursive=True):
            return "alive"
    # No transcripts folder at all: the agent moved or was removed, we can't tell.
    top = os.path.dirname(os.path.dirname(tp))
    try:
        if not any(os.scandir(top)):
            return "unknown"
    except OSError:
        return "unknown"
    return "gone"


def worktree_is_clean(path):
    code, out = run(["git", "-C", path, "status", "--porcelain"], timeout=10)
    if code != 0 or out.strip():
        return False
    code, out = run(["git", "-C", path, "log", "--oneline", "@{upstream}..HEAD"], timeout=10)
    if code == 0:
        return not out.strip()
    code, out = run(["git", "-C", path, "log", "--oneline", "HEAD", "--not", "--remotes"], timeout=10)
    return code == 0 and not out.strip()


def remove_worktree(path, plan, apply):
    if not worktree_is_clean(path):
        plan.append(("keep", path, "worktree has uncommitted or unpushed work"))
        return
    code, common = run(["git", "-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir"])
    repo = os.path.dirname(common.strip()) if code == 0 and common.strip() else None
    plan.append(("remove", path, "clean worktree, via git worktree remove"))
    if apply and repo:
        run(["git", "-C", repo, "worktree", "remove", path], timeout=30)


def rm(path, plan, why, apply):
    for action, planned, _ in plan:              # already covered by a removed parent
        if action == "remove" and (path == planned or path.startswith(planned.rstrip("/\\") + os.sep)):
            return
    plan.append(("remove", path, why))
    if apply:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.remove(path)
            except OSError:
                pass


def clean_session_dir(d, plan, apply, why):
    """Remove everything except keep/ and manifest.json; git worktrees only via git."""
    for e in sorted(os.listdir(d)):
        p = os.path.join(d, e)
        if e in ("keep", "manifest.json"):
            continue
        if e == "worktrees" and os.path.isdir(p):
            clean_worktrees(p, plan, apply, why)
            continue
        rm(p, plan, why, apply)


def clean_worktrees(folder, plan, apply, why="session cleaned"):
    for w in sorted(os.listdir(folder)):
        wp = os.path.join(folder, w)
        if os.path.exists(os.path.join(wp, ".git")):
            remove_worktree(wp, plan, apply)
        else:
            rm(wp, plan, why, apply)


def trim_cache(root, vol, plan, apply):
    """Delete cache/ entries, least recently used first, until the disk has enough free space."""
    base = os.path.dirname(root.rstrip("/\\")) or root
    try:
        usage = shutil.disk_usage(root if os.path.isdir(root) else base)
    except OSError:
        return
    try:
        floor = float(vol.get("min_free_gb")) * GIB
    except (TypeError, ValueError):
        floor = max(CACHE_MIN_FREE_GB * GIB, usage.total * CACHE_MIN_FREE_PCT / 100)
    if usage.free >= floor:
        return
    entries = []
    caches = set(glob.glob(os.path.join(root, "cache")) + glob.glob(os.path.join(root, "*", "cache"))
                 + glob.glob(os.path.join(root, "*", "shared", "cache"))
                 + glob.glob(os.path.join(root, "*", "sessions", "*", "cache")))
    for c in caches:
        try:
            for e in os.scandir(c):
                st = e.stat(follow_symlinks=False)
                size = tree_size(e.path)[0] if e.is_dir(follow_symlinks=False) else st.st_size
                entries.append((max(st.st_atime, st.st_mtime), size, e.path))
        except OSError:
            pass
    freed, need = 0, floor - usage.free
    for _, size, path in sorted(entries):
        if freed >= need:
            break
        rm(path, plan, f"cache, disk below {floor / GIB:.0f}G free (least recently used)", apply)
        freed += size


def old_entries(folder, max_age):
    cutoff = time.time() - max_age
    out = []
    try:
        for e in os.scandir(folder):
            try:
                if e.stat(follow_symlinks=False).st_mtime < cutoff:
                    out.append(e.path)
            except OSError:
                pass
    except OSError:
        pass
    return out


def cmd_gc(args):
    apply, quiet = "--apply" in args, "--quiet" in args
    plan, notes = [], []
    all_m = manifests()

    # 1. Which sessions are dead (decided from manifests in the main root).
    states = {}
    for d, m in all_m:
        if m.get("state") == "dead":
            states[os.path.relpath(d, root_dir())] = ("dead", m.get("cleaned_reason") or "dead")
            continue
        idle = time.time() - last_active_ts(m, d)
        t = transcript_state(m)
        if t == "gone" and idle > DEAD_GRACE:
            states[os.path.relpath(d, root_dir())] = ("dead", "conversation deleted")
        elif t == "unknown" and idle > STALE_DAYS * 86400:
            states[os.path.relpath(d, root_dir())] = ("dead", f"idle over {STALE_DAYS} days")
    tracked = sum(1 for _, m in all_m if m.get("transcript_path"))
    deleted = sum(1 for s in states.values() if s[1] == "conversation deleted")
    if deleted > 5 and deleted > 0.5 * max(tracked, 1):
        notes.append(f"refusing to treat {deleted} of {tracked} sessions as deleted at once; "
                     "check whether the agents' transcripts moved")
        states = {k: v for k, v in states.items() if v[1] != "conversation deleted"}

    idle_rel = {os.path.relpath(d, root_dir()) for d, m in all_m
                if time.time() - last_active_ts(m, d) > WORK_DAYS * 86400}
    for vid, kind, r, vol in mounted_roots():
        ensure_private(r)
        for d in session_dirs(r):
            rel = os.path.relpath(d, r)
            # 2. Dead sessions: everything but keep/ and manifest.json, on every mounted disk.
            if rel in states:
                clean_session_dir(d, plan, apply, states[rel][1])
            # 3. Idle sessions: work/ and worktrees/ go WORK_DAYS after last_active.
            elif rel in idle_rel:
                for e in ("work", "worktrees"):
                    p = os.path.join(d, e)
                    if os.path.isdir(p):
                        clean_worktrees(p, plan, apply) if e == "worktrees" else \
                            rm(p, plan, f"idle over {WORK_DAYS} days", apply)
        # 4. tmp/ entries older than a day, in every scope.
        tmps = set(glob.glob(os.path.join(r, "tmp")) + glob.glob(os.path.join(r, "*", "tmp"))
                   + glob.glob(os.path.join(r, "*", "shared", "tmp"))
                   + glob.glob(os.path.join(r, "*", "sessions", "*", "tmp")))
        for tmp in sorted(tmps):
            for p in old_entries(tmp, TMP_MAX_AGE):
                rm(p, plan, "tmp older than a day", apply)
        # 5. cache/ under disk pressure, least recently used first.
        trim_cache(r, vol, plan, apply)

    # 6. Resources outside the folders (simulators, containers, …).
    gc_resources(states, idle_rel, plan, apply, notes)

    if apply:
        for d, m in all_m:
            rel = os.path.relpath(d, root_dir())
            if rel in states and m.get("state") != "dead":
                try:
                    m = read_json(os.path.join(d, "manifest.json"))   # resources may have changed
                except Exception:
                    continue
                m["state"], m["cleaned"], m["cleaned_reason"] = "dead", iso(), states[rel][1]
                try:
                    write_json(os.path.join(d, "manifest.json"), m)
                except OSError:
                    pass
        try:
            with open(os.path.join(root_dir(), "gc.log"), "a", encoding="utf-8") as f:
                for action, path, why in plan:
                    f.write(f"{iso()}\t{action}\t{path}\t{why}\n")
                for n in notes:
                    f.write(f"{iso()}\tnote\t-\t{n}\n")
        except OSError:
            pass
    if quiet:
        return
    for action, path, why in plan:
        print(f"{'' if apply else '[dry run] '}{action}: {path}  ({why})")
    for n in notes:
        print("note: " + n)
    if not plan:
        print("nothing to clean")
    elif not apply:
        print("\nrun with --apply to do it")


# ================================================================ ls / find / du

def rows(filter_fn=None):
    out = [(last_active_ts(m, d), d, m) for d, m in manifests() if not filter_fn or filter_fn(d, m)]
    out.sort(key=lambda r: r[0], reverse=True)
    return out


def print_rows(rs):
    if not rs:
        print("no sessions")
    for ts, d, m in rs:
        when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        proj = m.get("project") or os.path.basename(m.get("cwd") or "") or "-"
        task = (m.get("task") or "").strip().replace("\n", " ")[:70]
        flag = " [cleaned]" if m.get("state") == "dead" else ""
        print(f"{when}  {m.get('agent', '?'):7} {proj[:20]:20} {task}{flag}\n    {d}")


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
    return default


def cmd_ls(args):
    n = int(opt(args, "-n", "20"))
    agent, proj = opt(args, "--agent"), opt(args, "--project")
    show_all = "--all" in args

    def keep(d, m):
        if agent and m.get("agent") != agent:
            return False
        where = " ".join(str(m.get(k) or "") for k in ("project", "project_root", "cwd")).lower()
        if proj and proj.lower() not in where:
            return False
        return show_all or m.get("state") != "dead"
    print_rows(rows(keep)[:n])


def cmd_find(args):
    q = " ".join(a for a in args if not a.startswith("-")).lower()
    if not q:
        print("usage: svalka.py find TEXT")
        return 2

    def match(d, m):
        hay = [m.get(k) for k in ("task", "project", "project_root", "cwd", "parent_session", "session_id")]
        for f in m.get("files") or []:
            if isinstance(f, dict):
                hay += [f.get("path"), f.get("note"), f.get("volume")]
        return q in " ".join(str(h) for h in hay if h).lower()
    print_rows(rows(match))


def cmd_du(args):
    for vid, kind, r, _ in mounted_roots():
        if not os.path.isdir(r):
            continue
        fg = free_gib(r)
        print(f"{vid} ({kind}) {r}" + (f", {fg:.0f}G free" if fg is not None else ""))
        for scope_dir in sorted(glob.glob(os.path.join(r, "*"))):
            name = os.path.basename(scope_dir)
            if not os.path.isdir(scope_dir) or name == "bin":
                continue
            per = dict.fromkeys(CLASSES, 0)
            scopes = [scope_dir] if name == "shared" else \
                [os.path.join(scope_dir, "shared")] + glob.glob(os.path.join(scope_dir, "sessions", "*"))
            for scope in scopes:
                if not os.path.isdir(scope):
                    continue
                for e in os.scandir(scope):
                    if e.name in per and e.is_dir(follow_symlinks=False):
                        per[e.name] += tree_size(e.path)[0]
            total = sum(per.values())
            if total:
                parts = "  ".join(f"{c} {human(b)}" for c, b in per.items() if b)
                print(f"  {name:10} {human(total):>8}   {parts}")
        if vid != "internal":
            continue
        for kind, a in ADAPTERS.items():
            if not a.available():
                continue
            snap = a.snapshot()
            live = [r for _, m in manifests() for r in m.get("resources") or []
                    if r.get("kind") == kind and not r.get("removed") and a.status(r, snap) == "alive"]
            if live:
                print(f"  resources: {len(live)} {kind}, {human(sum(a.size(r, snap) for r in live))} outside the root")


# ================================================================ doctor

AGENT_RULE_FILES = {
    "claude": "~/.claude/CLAUDE.md", "codex": "~/.codex/AGENTS.md", "grok": "~/.grok/AGENTS.md",
    "qwen": "~/.qwen/QWEN.md", "gemini": "~/.gemini/GEMINI.md",
}
HOOK_CONFIGS = {"claude": ["~/.claude/settings.json"],
                "codex": ["~/.codex/hooks.json", "~/.codex/config.toml"],
                "qwen": ["~/.qwen/settings.json"], "gemini": ["~/.gemini/settings.json"]}


def cmd_doctor(args):
    counts = {"ok": 0, "warn": 0}

    def say(level, msg):
        counts["ok" if level == "ok" else "warn"] += level != "--"
        print(f"  {level:5} {msg}")

    r, v = root_dir(), version()
    print(f"Svalka {v} at {r} (python {platform.python_version()}, {platform.system()})")
    say("ok" if os.path.isdir(r) else "WARN", "root exists" if os.path.isdir(r) else "root is missing")
    legacy = os.path.normpath(os.path.expanduser("~/" + LEGACY_ROOT_NAME))
    if os.path.islink(legacy):
        say("--", f"{legacy} is a link to the new root (remove it once no session from before the move runs)")
    elif os.path.isdir(legacy):
        say("WARN", f"{legacy} is the pre-1.0 root; move it: svalka.py migrate-root --apply")
    has_readme = os.path.isfile(os.path.join(r, "README.md"))
    say("ok" if has_readme else "WARN", "README.md present" if has_readme else "README.md missing")
    if not IS_WIN:
        for _, _, vr, _ in mounted_roots():
            try:
                mode = os.stat(vr).st_mode & 0o777
            except OSError:
                continue
            if mode & 0o077:
                say("WARN", f"{vr} is readable by others ({oct(mode)}); fix: chmod 700 '{vr}'")
            else:
                say("ok", f"{vr} is private ({oct(mode)})")

    try:
        vs = load_toml(os.path.join(r, "volumes.toml")).get("volume", [])
        say("ok", f"volumes.toml parses ({len(vs)} disks)")
        for vol in vs:
            vr = resolve_volume(vol)
            if vr and os.path.isdir(vr):
                say("ok", f"disk {vol.get('id')} at {vr}")
            elif vol.get("kind") == "external":
                say("--", f"disk {vol.get('id')} not mounted (external)")
            else:
                say("WARN", f"disk {vol.get('id')} ({vol.get('kind')}) not available")
    except Exception as e:
        say("WARN", f"volumes.toml: {e}")

    for agent, path in AGENT_RULE_FILES.items():
        p = os.path.expanduser(path)
        if not os.path.isdir(os.path.dirname(p)):
            continue
        try:
            text = read_text(p)
        except OSError:
            say("WARN", f"{agent}: {path} missing, no Svalka rules")
            continue
        m = re.search(r"<!-- svalka:begin v([0-9.]+)", text)
        if LEGACY_ROOT_NAME in text:
            say("WARN", f"{agent}: {path} still mentions {LEGACY_ROOT_NAME}")
        if not m:
            say("WARN", f"{agent}: no svalka rules block in {path}")
        elif m.group(1).split(".")[:2] != v.split(".")[:2]:   # patch releases don't touch the rules
            say("WARN", f"{agent}: rules block v{m.group(1)} in {path}, installed v{v}")
        else:
            say("ok", f"{agent}: rules block v{v}")

    for agent, paths in HOOK_CONFIGS.items():
        text, seen = "", []
        for path in paths:
            try:
                text += read_text(os.path.expanduser(path))
                seen.append(path)
            except OSError:
                pass
        if not seen:
            continue
        if LEGACY_ROOT_NAME in text:
            say("WARN", f"{agent}: {', '.join(seen)} still point at {LEGACY_ROOT_NAME}; rerun install-hooks --apply")
        events = {e for e in ("start", "prompt", "end") if re.search(rf"svalka\.py(?:\\?[\"'])?\s+hook {e}\b", text)}
        missing = {"start", "prompt", "end"} - events
        if not events:
            say("WARN", f"{agent}: no svalka hooks in {', '.join(seen)}")
        elif missing:
            say("WARN", f"{agent}: svalka hooks missing: {', '.join(sorted(missing))}")
        else:
            say("ok", f"{agent}: hooks start / prompt / end")

    broken = missing_files = gone_wt = 0
    for d in session_dirs():
        mf = os.path.join(d, "manifest.json")
        if not os.path.isfile(mf):
            continue
        try:
            m = read_json(mf)
        except Exception:
            broken += 1
            say("WARN", f"unreadable manifest: {mf}")
            continue
        missing_files += sum(1 for f in m.get("files") or [] if isinstance(f, dict) and f.get("missing"))
        for w in m.get("worktrees") or []:
            wp = w.get("path") if isinstance(w, dict) else None
            if wp and not os.path.isabs(wp):
                wp = os.path.join(d, wp)
            if wp and not os.path.exists(wp) and m.get("state") != "dead":
                gone_wt += 1
                say("WARN", f"worktree recorded but gone: {wp}")
    if not broken:
        say("ok", "all manifests readable")
    manual_dead = [r for _, m in manifests() if m.get("state") == "dead"
                   for r in m.get("resources") or [] if not r.get("removed") and r.get("lifetime") != "keep"
                   and not (ADAPTERS.get(r.get("kind")) and ADAPTERS[r["kind"]].available())]
    for r in manual_dead:
        say("WARN", f"resource of a cleaned session still recorded: {r.get('kind')} {r.get('name') or r.get('id')}"
                    + (f" (cleanup: {r['cleanup']})" if r.get("cleanup") else ""))
    for kind, a in ADAPTERS.items():
        if not a.available():
            continue
        snap = a.snapshot()
        recorded = {r.get("id") for _, m in manifests() for r in m.get("resources") or []}
        for r in a.marked(snap):
            if r["id"] not in recorded:
                say("WARN", f"unrecorded {kind} with the Svalka mark: {r['name']} ({r['id']})")
    if missing_files:
        say("--", f"{missing_files} files listed in manifests no longer exist")
    print(f"\n{counts['ok']} ok, {counts['warn']} warnings")
    return 1 if counts["warn"] else 0


# ================================================================ resources
#
# Artifacts that can't live in a folder (simulators, containers, processes, branches, cloud
# things) are recorded in the session manifest under "resources" and carry a mark that
# proves Svalka made them. Kinds with an adapter below are verified and cleaned up
# automatically; every other kind is only reported, with the cleanup hint the agent wrote.
# How to add an adapter: docs/RESOURCE-KINDS.md in the Svalka repository.

RES_PREFIX = "svalka-"
RES_LIFETIMES = ("tmp", "work", "keep")


def slug(s, n=24):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")[:n] or "x"


def res_name(agent, sid, purpose):
    """The mark for systems that only have names: svalka-<agent>-<sid8>-<purpose>."""
    return f"{RES_PREFIX}{slug(agent, 12)}-{safe_id(sid)[:8].lower()}-{slug(purpose)}"


def parse_res_name(name):
    m = re.match(r"^svalka-([a-z0-9]+)-([a-z0-9_]{1,8})-", str(name or ""))
    return (m.group(1), m.group(2)) if m else (None, None)


class SimctlAdapter:
    """iOS / watchOS / tvOS / visionOS simulators (macOS, Xcode). Exact and deterministic:
    a simulator is touched only if its UDID is recorded and its name still carries the mark."""
    kind = "simctl"

    def available(self):
        return IS_MAC and bool(shutil.which("xcrun"))

    def devices(self):
        code, out = run(["xcrun", "simctl", "list", "devices", "-j"], timeout=30)
        if code != 0:
            return None
        devs = {}
        for runtime, items in json.loads(out).get("devices", {}).items():
            for d in items:
                devs[d["udid"]] = dict(d, runtime=runtime)
        return devs

    def status(self, r, devs=None):
        devs = self.devices() if devs is None else devs
        if devs is None:
            return "unknown"
        d = devs.get(r.get("id"))
        if not d:
            return "gone"
        if d.get("name") != r.get("name") or not d.get("name", "").startswith(RES_PREFIX):
            return "mismatch"                 # renamed or reused: never touch it
        return "alive"

    def size(self, r, devs=None):
        devs = self.devices() if devs is None else devs
        d = (devs or {}).get(r.get("id")) or {}
        p = d.get("dataPath")
        p = os.path.dirname(p) if p and os.path.basename(p) == "data" else p
        return tree_size(p)[0] if p and os.path.isdir(p) else 0

    def delete(self, r):
        run(["xcrun", "simctl", "shutdown", r["id"]], timeout=60)
        code, _ = run(["xcrun", "simctl", "delete", r["id"]], timeout=120)
        return code == 0

    snapshot = devices

    def marked(self, devs=None):
        devs = self.devices() if devs is None else devs
        return [{"kind": self.kind, "id": u, "name": d["name"]}
                for u, d in (devs or {}).items() if d.get("name", "").startswith(RES_PREFIX)]

    def create(self, name, device_type, runtime=None):
        cmd = ["xcrun", "simctl", "create", name, device_type] + ([runtime] if runtime else [])
        code, out = run(cmd, timeout=120)
        return out.strip() if code == 0 and out.strip() else None


ADAPTERS = {a.kind: a for a in (SimctlAdapter(),)}


def parse_session(spec):
    agent, _, sid = str(spec or "").partition("/")
    if not agent or not sid:
        raise SystemExit("--session must look like <agent>/<session id>")
    return agent, safe_id(sid)


def session_manifest(agent, sid, create=True):
    d = find_session(agent, sid) or new_session_path(agent, sid)
    m = sync_manifest(d, agent, {"session_id": sid}, create=create)
    return d, m


def save_manifest(d, m):
    write_json(os.path.join(d, "manifest.json"), m)


def record_resource(agent, sid, res):
    d, m = session_manifest(agent, sid)
    if m is None:
        raise SystemExit(f"can't read the manifest in {d}")
    lst = [r for r in m.get("resources") or [] if r.get("id") != res["id"] or r.get("kind") != res["kind"]]
    res.setdefault("created", iso())
    lst.append(res)
    m["resources"] = lst
    save_manifest(d, m)
    return d


def cmd_res(args):
    sub = args[0] if args else "ls"
    rest = args[1:]
    if sub == "add":
        agent, sid = parse_session(opt(rest, "--session"))
        kind, rid = opt(rest, "--kind"), opt(rest, "--id")
        if not kind or not rid:
            raise SystemExit("usage: svalka.py res add --session A/ID --kind K --id ID [--name N] "
                             "[--lifetime tmp|work|keep] [--note TEXT] [--cleanup CMD]")
        lifetime = opt(rest, "--lifetime", "work")
        if lifetime not in RES_LIFETIMES:
            raise SystemExit("--lifetime must be tmp, work or keep")
        res = {"kind": kind, "id": rid, "lifetime": lifetime}
        for k in ("name", "note", "cleanup"):
            if opt(rest, "--" + k):
                res[k] = opt(rest, "--" + k)
        d = record_resource(agent, sid, res)
        print(f"recorded {kind} {rid} in {os.path.join(d, 'manifest.json')}")
        return 0
    if sub == "name":
        agent, sid = parse_session(opt(rest, "--session"))
        print(res_name(agent, sid, opt(rest, "--purpose", "res")))
        return 0
    if sub == "rm":
        agent, sid = parse_session(opt(rest, "--session"))
        rid = opt(rest, "--id")
        d, m = session_manifest(agent, sid, create=False)
        for r in (m or {}).get("resources") or []:
            if r.get("id") == rid and not r.get("removed"):
                a = ADAPTERS.get(r.get("kind"))
                if a and a.available():
                    st = a.status(r)
                    if st == "alive" and not a.delete(r):
                        raise SystemExit(f"could not delete {r['kind']} {rid}")
                    if st == "mismatch":
                        raise SystemExit(f"{r['kind']} {rid} no longer carries the Svalka mark; not touching it")
                r["removed"] = iso()
                save_manifest(d, m)
                print(f"removed {r.get('kind')} {rid}")
                return 0
        raise SystemExit(f"no live resource {rid} in that session")
    # ls
    show_all = "--all" in rest
    cache = {}
    for d, m in manifests():
        for r in m.get("resources") or []:
            if r.get("removed") and not show_all:
                continue
            a = ADAPTERS.get(r.get("kind"))
            if r.get("removed"):
                st = "removed"
            elif a and a.available():
                if a.kind not in cache:
                    cache[a.kind] = a.snapshot()
                st = a.status(r, cache[a.kind])
            else:
                st = "manual"
            dead = " [session cleaned]" if m.get("state") == "dead" else ""
            print(f"{r.get('kind'):10} {st:14} {r.get('lifetime', '?'):5} {r.get('name') or r.get('id')}"
                  f"  ({m.get('agent')}/{str(m.get('session_id'))[:8]}{dead})"
                  + (f"\n    {r['note']}" if r.get("note") else "")
                  + (f"\n    cleanup: {r['cleanup']}" if r.get("cleanup") and st not in ("removed", "gone") else ""))
    return 0


def cmd_sim(args):
    """svalka.py sim create --session A/ID --type "iPhone 17" [--runtime ID] [--purpose P] [--lifetime L]"""
    if not args or args[0] != "create":
        print(cmd_sim.__doc__)
        return 2
    rest = args[1:]
    a = ADAPTERS["simctl"]
    if not a.available():
        raise SystemExit("simctl is only available on macOS with Xcode")
    agent, sid = parse_session(opt(rest, "--session"))
    devtype = opt(rest, "--type")
    if not devtype:
        raise SystemExit("--type is required, e.g. \"iPhone 17\" (xcrun simctl list devicetypes)")
    purpose = opt(rest, "--purpose", devtype)
    lifetime = opt(rest, "--lifetime", "work")
    name = res_name(agent, sid, purpose)
    udid = a.create(name, devtype, opt(rest, "--runtime"))
    if not udid:
        raise SystemExit("xcrun simctl create failed")
    record_resource(agent, sid, {"kind": "simctl", "id": udid, "name": name, "lifetime": lifetime,
                                 "note": opt(rest, "--note", f"{devtype} simulator")})
    print(udid)
    return 0


def gc_resources(states, idle_rel, plan, apply, notes):
    """Resources of dead / idle sessions, and marked resources nobody recorded."""
    rel_of = {}
    caches = {}
    for d, m in manifests():
        rel = os.path.relpath(d, root_dir())
        rel_of[(m.get("agent"), str(m.get("session_id") or "")[:8].lower())] = (rel, d, m)
        idle = time.time() - last_active_ts(m, d)
        changed = False
        for r in m.get("resources") or []:
            if r.get("removed") or r.get("lifetime") == "keep":
                continue
            lt = r.get("lifetime", "work")
            why = None
            if rel in states:
                why = states[rel][1]
            elif rel in idle_rel:
                why = f"idle over {WORK_DAYS} days"
            elif lt == "tmp" and idle > TMP_MAX_AGE:
                why = "tmp resource, idle over a day"
            if not why:
                continue
            a = ADAPTERS.get(r.get("kind"))
            label = f"{r.get('kind')}:{r.get('name') or r.get('id')}"
            if not (a and a.available()):
                if not r.get("flagged"):              # report a manual resource once
                    plan.append(("manual", label, why + (f"; cleanup: {r['cleanup']}" if r.get("cleanup") else "")))
                    if apply:
                        r["flagged"] = iso()
                        changed = True
                continue
            if a.kind not in caches:
                caches[a.kind] = a.snapshot()
            st = a.status(r, caches[a.kind])
            if st == "gone":
                r["removed"] = iso()
                changed = True
            elif st == "mismatch":
                plan.append(("keep", label, "no longer carries the Svalka mark"))
            elif st == "alive":
                plan.append(("remove", label, why))
                if apply and a.delete(r):
                    r["removed"] = iso()
                    changed = True
        if changed and apply:
            try:
                save_manifest(d, m)
            except OSError:
                pass
    # Marked but unrecorded (an agent died before writing the manifest).
    for kind, a in ADAPTERS.items():
        if not a.available():
            continue
        if kind not in caches:
            caches[kind] = a.snapshot()
        recorded = {r.get("id") for _, m in manifests() for r in m.get("resources") or []}
        for r in a.marked(caches[kind]):
            if r["id"] in recorded:
                continue
            agent, sid8 = parse_res_name(r["name"])
            owner = rel_of.get((agent, (sid8 or "").lower()))
            label = f"{kind}:{r['name']}"
            if owner and owner[0] in states:
                plan.append(("remove", label, "unrecorded, its session is dead"))
                if apply:
                    a.delete(r)
            else:
                notes.append(f"unrecorded {label}: " + ("session alive, left alone" if owner else
                                                        "no matching session; delete by hand if unneeded"))


# ================================================================ install-hooks

# Where each agent keeps hooks, and which of its events run which Svalka hook. All of these
# use Claude Code's shape: {"hooks": {"<Event>": [{"hooks": [{"type": "command", ...}]}]}}.
# Grok is left out on purpose: it runs the hooks in ~/.claude/settings.json itself (its
# SessionStart output never reaches the model), and detect_agent() tells its sessions apart.
HOOK_TARGETS = {
    "claude": ("~/.claude/settings.json",
               {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "end", "SessionEnd": "end"}),
    "codex": ("~/.codex/hooks.json",
              {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "end"}),
    "qwen": ("~/.qwen/settings.json",
             {"SessionStart": "start", "UserPromptSubmit": "prompt", "Stop": "end", "SessionEnd": "end"}),
    "gemini": ("~/.gemini/settings.json",
               {"SessionStart": "start", "BeforeAgent": "prompt", "AfterAgent": "end", "SessionEnd": "end"}),
}


def hook_command(python, script, event, agent):
    q = (lambda x: '"' + x.replace("\\", "/") + '"') if IS_WIN else \
        (lambda x: "'" + x.replace("'", "'\\''") + "'" if re.search(r"[^\w@%+=:,./-]", x) else x)
    return f"{q(python)} {q(script)} hook {event} {agent}"


def merged_hooks(config, agent, events, python, script, remove=False):
    cfg = json.loads(json.dumps(config))          # deep copy
    hooks = cfg.setdefault("hooks", {})
    for host_event in list(hooks) + [e for e in events if e not in hooks]:
        groups = hooks.get(host_event) or []
        # drop our old entries (any command that runs svalka.py)
        kept = []
        for g in groups:
            inner = [h for h in g.get("hooks", []) if "svalka" not in str(h.get("command", ""))]
            if inner or not g.get("hooks"):
                kept.append({**g, "hooks": inner} if g.get("hooks") else g)
        if host_event in events and not remove:
            h = {"type": "command", "command": hook_command(python, script, events[host_event], agent)}
            if agent in ("claude", "codex"):          # seconds there; others differ, keep their default
                h["timeout"] = 10
            kept.append({"hooks": [h]})
        if kept:
            hooks[host_event] = kept
        else:
            hooks.pop(host_event, None)
    if not hooks:
        cfg.pop("hooks", None)
    return cfg


def cmd_install_hooks(args):
    """Add (or with --remove, take out) Svalka's hooks in every installed agent's config.
    Dry run unless --apply; other hooks are left as they are; backups before writing."""
    import difflib
    apply, remove = "--apply" in args, "--remove" in args
    python = opt(args, "--python", sys.executable)
    script = os.path.join(root_dir(), "bin", "svalka.py")
    only = opt(args, "--agents")
    changed = 0
    for agent, (path, events) in HOOK_TARGETS.items():
        if only and agent not in only.split(","):
            continue
        p = os.path.expanduser(path)
        if not (os.path.exists(p) or shutil.which(agent)):
            continue                                  # agent not installed here
        try:
            before_text = read_text(p) if os.path.exists(p) else "{}"
            before = json.loads(before_text or "{}")
        except Exception as e:
            print(f"{agent}: can't parse {path} ({e}); skipped")
            continue
        after = merged_hooks(before, agent, events, python, script, remove)
        if after == before:
            print(f"{agent}: {path} already up to date")
            continue
        changed += 1
        after_text = json.dumps(after, ensure_ascii=False, indent=2) + "\n"
        print(f"{agent}: {path}")
        sys.stdout.writelines(difflib.unified_diff(
            json.dumps(before, ensure_ascii=False, indent=2).splitlines(True) if before else [],
            after_text.splitlines(True), fromfile=path, tofile=path, n=2))
        if apply:
            if os.path.exists(p):
                shutil.copy2(p, f"{p}.bak.svalka-{now():%Y%m%dT%H%M%S}")
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(after_text)
            os.replace(tmp, p)
    if changed and not apply:
        print("\nrun with --apply to write these (backups are made first)")
    if changed and apply and "codex" in [a for a in HOOK_TARGETS if not only or a in only.split(",")]:
        print("Codex: approve the new hooks with /hooks")
    return 0


# ================================================================ migrate-root

def make_link(link, target):
    """A link at the old root's path, so sessions started before the move keep working."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except OSError:
        pass
    if IS_WIN:                                    # symlinks need a privilege; junctions don't
        return run(["cmd", "/c", "mklink", "/J", link, target], timeout=10)[0] == 0 and os.path.exists(link)
    return False


def rewrite_strings(x, pairs):
    if isinstance(x, str):
        for old, new in pairs:
            if x == old or x.startswith(old + os.sep) or x.startswith(old + "/"):
                x = new + x[len(old):]
            else:
                x = x.replace(old + os.sep, new + os.sep)
        return x
    if isinstance(x, list):
        return [rewrite_strings(i, pairs) for i in x]
    if isinstance(x, dict):
        return {k: rewrite_strings(v, pairs) for k, v in x.items()}
    return x


def cmd_migrate_root(args):
    """Move roots named .agents-artifacts (before 1.0.0) to .svalka: the main root and the
    root on every registered disk that is mounted; rewrite volumes.toml and the paths in
    manifests; repair git worktrees; leave a link at each old path for sessions still
    running. Dry run unless --apply."""
    apply = "--apply" in args
    home_old = os.path.normpath(os.path.expanduser("~/" + LEGACY_ROOT_NAME))
    home_new = os.path.normpath(os.path.expanduser("~/" + ROOT_NAME))
    custom = os.environ.get("SVALKA_ROOT") or os.environ.get("AGENTS_ARTIFACTS")
    moves, problems = [], []

    def is_real_dir(p):
        return os.path.isdir(p) and not os.path.islink(p)

    if custom:
        print(f"main root is set by the environment ({custom}): not moved")
    elif is_real_dir(home_old):
        if os.path.exists(home_new):
            problems.append(f"both {home_old} and {home_new} exist: merge them by hand first")
        else:
            moves.append((home_old, home_new))
    main_now = root_dir()
    vt = os.path.join(main_now, "volumes.toml")
    vols = []
    try:
        vols = load_toml(vt).get("volume", []) if os.path.isfile(vt) else []
    except Exception as e:
        problems.append(f"volumes.toml: {e}")
    for v in vols:
        r = resolve_volume(v)
        if not r:
            print(f"disk {v.get('id')} is not mounted: run migrate-root again when it is")
            continue
        parent = os.path.dirname(r.rstrip("/\\"))
        old, new = os.path.join(parent, LEGACY_ROOT_NAME), os.path.join(parent, ROOT_NAME)
        if not is_real_dir(old) or os.path.normcase(os.path.realpath(old)) == os.path.normcase(os.path.realpath(home_old)):
            continue
        if os.path.exists(new):
            problems.append(f"both {old} and {new} exist: merge them by hand first")
        else:
            moves.append((old, new))
    for p in problems:
        print("STOP  " + p)
    if problems:
        return 1

    vt_text = read_text(vt) if os.path.isfile(vt) else ""
    vt_new = vt_text.replace(LEGACY_ROOT_NAME, ROOT_NAME)
    changed_m = [d for d, m in manifests() if rewrite_strings(m, moves) != m]
    worktrees = []
    for old, _ in moves:
        for pat in (("*", "sessions", "*", "worktrees", "*", ".git"), ("*", "shared", "worktrees", "*", ".git"),
                    ("shared", "worktrees", "*", ".git")):
            worktrees += [os.path.dirname(g) for g in glob.glob(os.path.join(old, *pat)) if os.path.isfile(g)]

    if not moves and vt_new == vt_text:
        print("nothing to migrate")
        return 0
    for old, new in moves:
        print(f"move  {old} -> {new}  (and leave a link at the old path)")
    if vt_new != vt_text:
        print(f"edit  volumes.toml: {LEGACY_ROOT_NAME} -> {ROOT_NAME}")
    if changed_m:
        print(f"edit  paths in {len(changed_m)} manifests")
    if worktrees:
        print(f"git   worktree repair in {len(worktrees)} worktrees")
    if not apply:
        print("\nrun with --apply to do it")
        return 0

    done = []
    for old, new in moves:
        try:
            os.rename(old, new)
        except OSError as e:
            print(f"FAIL  {old} -> {new}: {e}")
            continue
        done.append((old, new))
        if not make_link(old, new):
            print(f"note  no link left at {old}: sessions started before the move write to a new folder there")
    if vt_new != vt_text:
        vt_now = os.path.join(root_dir(), "volumes.toml")
        shutil.copy2(vt_now, f"{vt_now}.bak.svalka-{now():%Y%m%dT%H%M%S}")
        with open(vt_now, "w", encoding="utf-8") as f:
            f.write(vt_new)
    n = 0
    for d, m in manifests():
        m2 = rewrite_strings(m, done)
        if m2 != m:
            write_json(os.path.join(d, "manifest.json"), m2)
            n += 1
    fixed = 0
    for wt in worktrees:
        for old, new in done:
            if wt.startswith(old + os.sep):
                wt = new + wt[len(old):]
        if run(["git", "-C", wt, "worktree", "repair"], timeout=30)[0] == 0:
            fixed += 1
        else:
            print(f"FAIL  git worktree repair in {wt}")
    print(f"\nmoved {len(done)} roots, rewrote {n} manifests, repaired {fixed} of {len(worktrees)} worktrees")
    py = sys.executable if " " not in sys.executable else f'"{sys.executable}"'
    print("Then: copy the skill's README.md, VERSION and bin/svalka.py into the new root; "
          f"`{py} {os.path.join(root_dir(), 'bin', 'svalka.py')} install-hooks --python <python> --apply`; "
          "replace the rules block in every agent's instructions; in ~/.claude/settings.json "
          f"change {LEGACY_ROOT_NAME} to {ROOT_NAME} in permissions.additionalDirectories; run doctor.")
    return 0


# ================================================================ main

def main(argv):
    # Windows consoles and pipes often default to a legacy code page; never crash on output.
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "hook":
        try:
            cmd_hook(rest)
        except Exception:
            pass
        if rest[:1] == ["end"]:
            sys.stdout.write("{}\n")          # some agents require JSON from Stop hooks
        return 0
    fn = {"ls": cmd_ls, "find": cmd_find, "du": cmd_du, "gc": cmd_gc, "doctor": cmd_doctor,
          "install-hooks": cmd_install_hooks, "migrate-root": cmd_migrate_root, "res": cmd_res, "sim": cmd_sim,
          "version": lambda a: print(version())}.get(cmd)
    if not fn:
        print(__doc__)
        return 2
    return fn(rest) or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
