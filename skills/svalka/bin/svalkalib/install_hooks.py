"""svalka.py install-hooks: Svalka's hooks in each agent's config."""
import json
import os
import re
import shutil
import sys

from .common import IS_WIN, now, opt, read_text, root_dir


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
