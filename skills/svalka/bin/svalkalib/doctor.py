"""svalka.py doctor: checks the installation."""
import os
import platform
import re

from .common import IS_WIN, LEGACY_ROOT_NAME, read_json, read_text, root_dir, version
from .resources import ADAPTERS
from .sessions import manifest_resources, manifests, session_dirs
from .volumes import load_toml, mounted_roots, resolve_volume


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
    if os.path.isdir(legacy) and not os.path.islink(legacy):
        say("WARN", f"{legacy} is the pre-0.4 root; move it: svalka.py migrate-root --apply")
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
                   for r in manifest_resources(m) if not r.get("removed") and r.get("lifetime") != "keep"
                   and not (ADAPTERS.get(r.get("kind")) and ADAPTERS[r["kind"]].available())]
    for r in manual_dead:
        say("WARN", f"resource of a cleaned session still recorded: {r.get('kind')} {r.get('name') or r.get('id')}"
                    + (f" (cleanup: {r['cleanup']})" if r.get("cleanup") else ""))
    for kind, a in ADAPTERS.items():
        if not a.available():
            continue
        snap = a.snapshot()
        recorded = {r.get("id") for _, m in manifests() for r in manifest_resources(m)}
        for r in a.marked(snap):
            if r["id"] not in recorded:
                say("WARN", f"unrecorded {kind} with the Svalka mark: {r['name']} ({r['id']})")
    if missing_files:
        say("--", f"{missing_files} files listed in manifests no longer exist")
    print(f"\n{counts['ok']} ok, {counts['warn']} warnings")
    return 1 if counts["warn"] else 0
