<!-- svalka:begin v0.1.0 — managed block, replace as a whole on upgrade -->
## Svalka: where to put files you create

All agents on this machine put the files they produce (reports, plans, dumps, downloads,
scratch files, git worktrees) under `~/.agents-artifacts` ("Svalka"), not in random temp
folders. Full rules: `~/.agents-artifacts/README.md`; read it before your first write there.

- Scopes: `shared/` (all agents), `<agent>/shared/` (this agent, all sessions),
  `<agent>/sessions/<YYYY-MM-DD>_<session id>/` (this session). Use the session path a
  SessionStart hook gave you, if any.
- Lifetime classes inside each scope: `tmp/` (delete any time), `cache/` (deletable but
  costly to rebuild), `work/` (lives while the session lives), `worktrees/`, `keep/`
  (never auto-deleted). When unsure, pick the longer-lived one.
- Each session folder has a `manifest.json` on the internal disk: task, cwd, project,
  parent session, notable files, worktrees. Files on any other disk must be listed there.
- Disks: `~/.agents-artifacts/volumes.toml` says which disks are internal or external and
  what each is not for; decide the rest yourself. Unlisted disks are allowed, then register
  them (README → "Adding a disk"). Never keep anything a running session depends on on an
  external disk.
- Remove git worktrees only with `git worktree remove`, never `rm -rf`, and only when
  nothing is uncommitted or unpushed.
- These rules don't apply to files that belong in a project's repository, or to a location
  the user named.
<!-- svalka:end -->
