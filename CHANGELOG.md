# Changelog

Svalka uses [Semantic Versioning](https://semver.org/):

- **MAJOR** — the layout or the manifest format changes incompatibly (an existing
  installation has to be migrated: folders moved, manifests rewritten).
- **MINOR** — new rules, folders, manifest fields or hook output that old installations can
  simply pick up.
- **PATCH** — wording, fixes in the hook, docs.

Every entry says what an agent must do to upgrade an existing installation: end each
release with an `**Upgrade:**` line (`scripts/release.sh` refuses to release without one).
Write upcoming changes under `[Unreleased]`.

## [Unreleased]

## [0.1.0] — 2026-12-02

First release.

- Root `~/.agents-artifacts` with scopes `shared/`, `<agent>/shared/`,
  `<agent>/sessions/<YYYY-MM-DD>_<id>/`.
- Lifetime classes `tmp/`, `cache/`, `work/`, `worktrees/`, `keep/`.
- `manifest.json` per session, always on the internal disk.
- Disk registry `volumes.toml` (`internal` / `external`, `not_for`), procedure for adding a disk.
- SessionStart hook `kit/hooks/svalka-hook.py` for Claude Code and Codex: one script for
  macOS, Linux and Windows (Python 3.8+, stdlib only). Finds disks by UUID / volume GUID,
  ignores stale mount folders of unplugged disks, sanitizes session ids for Windows names.
- "Platforms" section: mount points, volume ids, interpreters, filesystems of external
  disks, Windows path and encoding rules, Linux and macOS specifics.
- Rules block for global agent instructions, wrapped in `svalka:begin` / `svalka:end` markers.
- Install / upgrade prompt and `scripts/release.sh`.

**Upgrade:** fresh install.
