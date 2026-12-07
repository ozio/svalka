"""svalka.py hook start / prompt / end."""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

from .common import (
    GC_EVERY, GIB, IS_WIN, ensure_private, iso, makedirs, root_dir, safe_id, version, write_json,
)
from .sessions import (
    find_session, last_active_ts, manifests, new_session_path, project_root, sync_manifest,
)
from .volumes import free_gib, other_mounts, resolve_volume, volumes


PARENT_RE = re.compile(r"(?im)^\s*svalka-parent:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.:-]+)\s*$")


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
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "svalka.py")
        subprocess.Popen([sys.executable, script, "gc", "--apply", "--quiet"], **kw)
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
