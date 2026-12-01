<!-- svalka:begin v0.3.1 — managed block, replace as a whole on upgrade -->
## Svalka: where to put files you create

All agents on this machine put the files they produce (reports, plans, dumps, downloads,
scratch files, git worktrees) under `~/.agents-artifacts` ("Svalka"), not in random temp
folders. Full rules: `~/.agents-artifacts/README.md`; read it before your first write there.

- Scopes: `shared/` (all agents), `<agent>/shared/` (this agent, all sessions),
  `<agent>/sessions/<YYYY-MM-DD>_<session id>/` (this session). Use the session folder the
  Svalka hook gave you, if any.
- Lifetime classes inside each scope: `tmp/` (gone after a day), `cache/` (trimmed when the
  disk is low), `work/` (gone 14 days after the session's last activity, or when its
  conversation is deleted), `worktrees/`, `keep/` (never auto-deleted). Results the user
  may want later go to `keep/`. When unsure, pick the longer-lived class.
- `manifest.json` in the session folder: hooks fill most of it. You set `task` (one line a
  person would recognise in a month) right after your first write, add a `note` to each
  `keep/` file, and list any file on another disk (`volume`, `size`) and every git
  worktree you create.
- Things that can't be files (simulators, emulators, containers, processes, branches, cloud
  resources): mark them (`svalka-<agent>-<sid8>-<purpose>` or a `svalka.session` label) and
  record them in the manifest's `resources` with a lifetime. iOS simulators: create them
  with `svalka.py sim create`, which does both.
- Delegating to another agent: put the line `svalka-parent: <agent>/<session id>` (the
  hook shows it) in its task.
- The hook lists earlier sessions in this project; read their `keep/` before redoing work.
- Disks: `~/.agents-artifacts/volumes.toml` says which disks are internal or external and
  what each is not for; decide the rest yourself. Unlisted disks are allowed, then register
  them (README → "Adding a disk"). Never keep anything a running session depends on on an
  external disk.
- Remove git worktrees only with `git worktree remove`, never `rm -rf`, and only when
  nothing is uncommitted or unpushed.
- These rules don't apply to files that belong in a project's repository, or to a location
  the user named.
<!-- svalka:end -->
