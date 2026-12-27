"""svalka.py gc: cleanup of dead and idle sessions, tmp/, cache/ and resources."""
import glob
import os
import shutil
import stat
import sys
import time

from .common import (
    CACHE_MIN_FREE_GB, CACHE_MIN_FREE_PCT, DEAD_GRACE, GIB, IS_WIN, STALE_DAYS, TMP_MAX_AGE, WORK_DAYS,
    ensure_private, iso, read_json, root_dir, run, tree_size, write_json,
)
from .resources import ADAPTERS, parse_res_name
from .sessions import last_active_ts, manifest_resources, manifests, save_manifest, session_dirs
from .volumes import mounted_roots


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
    if apply:
        check_removed(path, plan)


def check_removed(path, plan):
    """The log must not claim a removal that didn't happen: turn the last entry into 'failed'."""
    if os.path.lexists(path):
        plan[-1] = ("failed", path, plan[-1][2] + "; not (fully) removed: files in use or no access")


def delete_tree(path):
    """rmtree that goes on after errors and, on Windows, clears read-only flags (.git/objects)."""
    def retry(func, p, _exc):
        if IS_WIN and func in (os.unlink, os.remove, os.rmdir) and not os.path.islink(p):
            try:
                os.chmod(p, stat.S_IWRITE)
                func(p)
            except OSError:
                pass
    shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": retry})


def rm(path, plan, why, apply):
    for action, planned, _ in plan:              # already covered by a removed parent
        if action in ("remove", "failed") and (path == planned or path.startswith(planned.rstrip("/\\") + os.sep)):
            return
    plan.append(("remove", path, why))
    if apply:
        if os.path.isdir(path) and not os.path.islink(path):
            delete_tree(path)
        else:
            try:
                os.remove(path)
            except OSError:
                pass
        check_removed(path, plan)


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
    try:
        gc_resources(states, idle_rel, plan, apply, notes)
    except Exception as e:                       # the files are already gone: still write gc.log
        notes.append(f"resources skipped: {e!r}")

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


def gc_resources(states, idle_rel, plan, apply, notes):
    """Resources of dead / idle sessions, and marked resources nobody recorded."""
    rel_of = {}
    caches = {}
    for d, m in manifests():
        rel = os.path.relpath(d, root_dir())
        rel_of[(m.get("agent"), str(m.get("session_id") or "")[:8].lower())] = (rel, d, m)
        idle = time.time() - last_active_ts(m, d)
        changed = False
        for r in manifest_resources(m):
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
        recorded = {r.get("id") for _, m in manifests() for r in manifest_resources(m)}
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
