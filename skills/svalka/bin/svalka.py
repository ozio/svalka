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
                                                           (before 0.4.0) to .svalka
  svalka.py version
"""
import importlib
import os
import sys

sys.dont_write_bytecode = True               # keep the skill and root folders free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# command -> (module in svalkalib/, function); modules are imported only when their command runs
COMMANDS = {
    "ls": ("listing", "cmd_ls"),
    "find": ("listing", "cmd_find"),
    "du": ("listing", "cmd_du"),
    "gc": ("gc", "cmd_gc"),
    "doctor": ("doctor", "cmd_doctor"),
    "install-hooks": ("install_hooks", "cmd_install_hooks"),
    "migrate-root": ("migrate", "cmd_migrate_root"),
    "res": ("resources", "cmd_res"),
    "sim": ("resources", "cmd_sim"),
}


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
            from svalkalib.hooks import cmd_hook
            cmd_hook(rest)
        except Exception:
            pass
        if rest[:1] == ["end"]:
            sys.stdout.write("{}\n")          # some agents require JSON from Stop hooks
        return 0
    if cmd == "version":
        from svalkalib.common import version
        print(version())
        return 0
    if cmd not in COMMANDS:
        print(__doc__)
        return 2
    module, fn = COMMANDS[cmd]
    return getattr(importlib.import_module("svalkalib." + module), fn)(rest) or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
