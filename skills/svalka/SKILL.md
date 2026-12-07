---
name: svalka
description: Where AI agents put the files they create and find each other's files. Use when saving anything outside a project's repository (reports, plans, dumps, downloads, scratch files, git worktrees), when creating simulators, emulators, containers or other resources that outlive a command, when looking for output of earlier agent sessions, when cleaning up agent files, when delegating a task to another agent, or to install, upgrade or check Svalka (~/.svalka).
---

# Svalka

Svalka is a shared convention: every agent on this machine keeps the files it produces in
`~/.svalka`, sorted by scope (all agents / this agent / this session) and by
lifetime (`tmp`, `cache`, `work`, `worktrees`, `keep`), with a `manifest.json` per session.

## If Svalka is installed

`~/.svalka/VERSION` exists. (`~/.agents-artifacts/VERSION` instead means a version older
than 0.4.0: offer to upgrade, see below.) Then:

1. Read `~/.svalka/README.md` (the full rules) before your first write there.
2. Use the session folder the Svalka hook gave you at session start. Without a hook:
   `~/.svalka/<agent>/sessions/<YYYY-MM-DD>_<session id>/`.
3. Fill your part of `manifest.json`: `task`, a `note` per `keep/` file, files on other
   disks, git worktrees, and `resources`: anything you create that isn't a file
   (simulators, containers, processes, branches…), marked as README → "Resources outside
   the folders" says. Create iOS simulators with `svalka.py sim create`.
4. Use the CLI: `<python> ~/.svalka/bin/svalka.py ls | find TEXT | du | gc | doctor`.

If the installed `VERSION` is older than [VERSION](VERSION) next to this file, tell the
user and offer to upgrade by following [INSTALL.md](INSTALL.md).

## If Svalka is not installed

Tell the user what Svalka is in two sentences and offer to install it. If they agree,
follow [INSTALL.md](INSTALL.md) in this folder: it shows a full diff before changing
anything and applies it only after the user says ok.

## Files in this skill

- [README.md](README.md): the rules, installed as `~/.svalka/README.md`.
- [INSTALL.md](INSTALL.md): install / upgrade procedure.
- [bin/svalka.py](bin/svalka.py): hooks and CLI, Python 3.8+, stdlib only; its code is in
  [bin/svalkalib/](bin/svalkalib/), a module per command.
- [rules-snippet.md](rules-snippet.md): block for agents' global instructions.
- [volumes.example.toml](volumes.example.toml): disk registry template.
- [VERSION](VERSION).
