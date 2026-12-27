"""Session folders and their manifest.json."""
import glob
import os
import platform

from .common import (
    CLASSES, KEEP_LIST_MAX, MAX_SCAN, iso, makedirs, now, parse_iso, read_json, root_dir, run,
    safe_id, tree_size, write_json,
)


def session_dirs(root=None):
    return sorted(d for d in glob.glob(os.path.join(root or root_dir(), "*", "sessions", "*"))
                  if os.path.isdir(d))


def find_session(agent, sid, root=None):
    hits = glob.glob(os.path.join(root or root_dir(), agent, "sessions", "*_" + glob.escape(sid)))
    return sorted(hits)[0] if hits else None


def new_session_path(agent, sid):
    return os.path.join(root_dir(), agent, "sessions", f"{now():%Y-%m-%d}_{sid}")


def manifests(root=None):
    """[(session_dir, manifest)] for every session in the main root."""
    out = []
    for d in session_dirs(root):
        mf = os.path.join(d, "manifest.json")
        if os.path.isfile(mf):
            try:
                out.append((d, read_json(mf)))
            except Exception:
                pass
    return out


def manifest_resources(m):
    """The recorded resources. Agents write manifests by hand: skip entries that aren't objects."""
    return [r for r in m.get("resources") or [] if isinstance(r, dict)]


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
