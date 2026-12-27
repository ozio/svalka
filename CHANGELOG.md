# Changelog

Svalka uses [Semantic Versioning](https://semver.org/):

- **MAJOR** — the layout or the manifest format changes incompatibly (an existing
  installation has to be migrated: folders moved, manifests rewritten).
- **MINOR** — new rules, folders, manifest fields or hook output that old installations can
  simply pick up.
- **PATCH** — wording, fixes in the hook, docs.

While the version is 0.x, incompatible changes bump MINOR instead of MAJOR.

Every entry says what an agent must do to upgrade an existing installation: end each
release with an `**Upgrade:**` line (`scripts/release.sh` refuses to release without one).
Write upcoming changes under `[Unreleased]`.

## [Unreleased]

## [0.4.3] — 2026-12-28

- `gc`, `doctor`, `du` and `res` no longer crash on a manifest whose `resources` holds
  something other than an object (a `null`, for example): such entries are skipped. `gc
  --apply` crashed after it had removed files but before it wrote `gc.log`, so the log stayed
  empty and cleaned sessions were not marked.
- `gc` writes `gc.log` even when the resources step fails; the failure is logged as a note.
- Manifests that start with a UTF-8 BOM (PowerShell writes one) are read like any other.
  Before, `gc` never cleaned these sessions and hooks did not update their manifests.
- Windows: `gc` removes read-only files too, so a `work/` with a git clone in it goes away
  completely.
- `gc.log` says `failed` instead of `remove` when something is still there after the removal.

**Upgrade:** replace `<root>/bin/svalkalib/` with the skill's `bin/svalkalib/` and copy
`README.md` and `VERSION` to the root.

## [0.4.2] — 2026-12-08

- `bin/svalka.py` is split up: it stays the entry point (hooks and every command run it as
  before), and its code is in `bin/svalkalib/`: `common`, `volumes`, `sessions` and a module
  per command (`hooks`, `gc`, `listing` for ls / find / du, `doctor`, `resources` for res /
  sim, `install_hooks`, `migrate`). A command loads only its own modules. No change in
  behaviour or output.

**Upgrade:** replace `<root>/bin/` with the skill's `bin/` folder (`svalka.py` and
`svalkalib/`) and copy `VERSION` to the root.

## [0.4.1] — 2026-12-08

- No fallbacks to the pre-0.4 root: the script always uses `~/.svalka` (or `SVALKA_ROOT`),
  `AGENTS_ARTIFACTS` is no longer read, and `migrate-root` leaves no links at the old paths.

**Upgrade:** from 0.4.0: copy `bin/svalka.py` to `~/.svalka/bin/svalka.py` and `VERSION` to
`~/.svalka`; remove the links `~/.agents-artifacts` and `<disk>/.agents-artifacts` left by
0.4.0. From 0.3.x (this replaces the 0.4.0 Upgrade line): run the skill's own
`<python> <skill folder>/bin/svalka.py migrate-root`, show the user the plan, then run it with
`--apply`. Right after that, copy `README.md`, `VERSION` and `bin/svalka.py` into `~/.svalka`
and run `svalka.py install-hooks --python <python> --apply` (until then the old hooks fail).
Codex: approve with `/hooks`. Replace the rules block in every agent's instructions; in
`~/.claude/settings.json` change `.agents-artifacts` to `.svalka` in
`permissions.additionalDirectories`; run `doctor`.

## [0.4.0] — 2026-12-08

- **The root is now `~/.svalka`** (and `.svalka` at the top of every registered disk), not
  `.agents-artifacts`. The environment variable is `SVALKA_ROOT`; `AGENTS_ARTIFACTS` still
  works.
- `svalka.py migrate-root [--apply]` moves an existing installation: the main root and the
  root on every mounted registered disk, `.agents-artifacts` → `.svalka`; rewrites
  `volumes.toml` and the paths in manifests; runs `git worktree repair` in the worktrees
  inside; leaves a link at each old path so sessions started before the move keep working.
  Dry run by default. Run it again for a disk that was unplugged.
- Until it is migrated, an old installation keeps working where it is: with no `~/.svalka`,
  the script uses `~/.agents-artifacts`.
- `doctor` warns about an unmigrated root and about rules blocks or hook configs that still
  mention `.agents-artifacts`.

**Upgrade:** copy the skill's `bin/svalka.py` over `~/.agents-artifacts/bin/svalka.py` and run
`<python> ~/.agents-artifacts/bin/svalka.py migrate-root` (show the user the plan), then with
`--apply`. Then copy `README.md`, `VERSION` and `bin/svalka.py` into `~/.svalka`; run
`svalka.py install-hooks --python <python> --apply` (Codex: approve with `/hooks`); replace the
rules block in every agent's instructions; in `~/.claude/settings.json` change
`.agents-artifacts` to `.svalka` in `permissions.additionalDirectories`; run `doctor`. Remove
the links at the old paths once no session started before the move is running.

## [0.3.1] — 2026-12-02

- `doctor` finds hooks whose command quotes the script path (Windows: `\"…svalka.py\"`).
- `doctor` compares the rules block by MAJOR.MINOR only: patch releases don't change the
  rules, so they no longer require refreshing every agent's instructions.
- Volume roots from `volumes.toml` are normalised (no mixed slashes on Windows).

**Upgrade:** copy `skills/svalka/bin/svalka.py` to `<root>/bin/svalka.py` and `VERSION` to
the root.

## [0.3.0] — 2026-12-02

- **Resources outside the folders.** Simulators, emulators, containers, processes, branches,
  cloud resources: marked (`svalka-<agent>-<sid8>-<purpose>` or `svalka.session` label) and
  recorded in the manifest's new `resources` list with a lifetime (`tmp` / `work` /
  `keep`). Platform-neutral marking rules in the skill README.
- **iOS simulators, managed exactly:** `svalka.py sim create` names, records and returns the
  UDID; `gc` deletes them with their session or lifetime after re-checking the mark;
  renamed ones are never touched; marked-but-unrecorded ones go only if their session is
  dead; `du` counts their size.
- `svalka.py res ls | add | name | rm`. Kinds without an adapter are reported once by `gc`
  as "manual" with their cleanup command and flagged by `doctor`.
- `docs/RESOURCE-KINDS.md`: rules for adding new kinds (reported vs managed, the five
  conditions for automatic cleanup, adapter interface, test checklist).

**Upgrade:** copy `skills/svalka/bin/svalka.py`, `README.md` and `VERSION` to the root;
replace the rules block in every agent's global instructions with the new
`rules-snippet.md`; run `svalka.py doctor`.

## [0.2.1] — 2026-12-02

- Windows: `uuid` may be a bare GUID, `{GUID}` or the full `\\?\Volume{GUID}\` path.
- Windows: output never crashes on a legacy code page (UTF-8 for pipes, replacement
  characters on consoles); `ls` / `find` with Cyrillic tasks over SSH work.
- `install-hooks` touches an agent only when its config file exists or its CLI is on PATH,
  not merely because its folder exists; hook events keep a stable order in diffs.
- The root path is normalised (no mixed slashes on Windows).

**Upgrade:** copy `skills/svalka/bin/svalka.py` to `<root>/bin/svalka.py` and `VERSION` to
the root.

## [0.2.0] — 2026-12-02

- **Skill.** The kit moved to `skills/svalka/` with a `SKILL.md`, so
  `npx skills add ozio/svalka -g` installs it; `INSTALL.md` there is the install / upgrade
  procedure. `kit/` is gone; `VERSION` lives in `skills/svalka/`.
- **One script, `bin/svalka.py`,** replaces `svalka-hook.py`: hooks `start` / `prompt` /
  `end` and commands `ls`, `find`, `du`, `gc`, `doctor`, `install-hooks`.
- **Manifests maintain themselves.** The `end` hook (Stop / SessionEnd) keeps
  `last_active`, `inventory`, `transcript_path`, `machine`, `project_root` current and lists
  every `keep/` file. Agents own `task`, notes, files on other disks and worktrees; the
  rules say exactly when and how.
- **Cleanup.** Deleted conversation → everything but `keep/` and the manifest; `work/` and
  `worktrees/` 14 days after the last activity; `tmp/` after a day; `cache/` when a disk is
  low (`min_free_gb`), least recently used first; worktrees only via git when nothing is
  unpushed. Runs in the background from the SessionStart hook every 6 hours; `gc.log`.
- **Memory across agents.** The SessionStart hook lists the latest sessions of any agent in
  the same project with their task and `keep/` files.
- **Delegation.** A `svalka-parent: <agent>/<id>` line in a task (or `SVALKA_PARENT`) links
  the child session to its parent.
- **Hooks for more agents.** `install-hooks` merges Svalka's hooks into Claude Code, Codex,
  Qwen Code and Gemini CLI configs without touching other hooks. Grok runs the Claude Code
  hooks itself; its sessions are recognised.
- **Permissions.** Roots are `700`; `doctor` warns otherwise. Windows notes in README.
- `machine` in every manifest.

**Upgrade:** copy `skills/svalka/README.md` and `VERSION` to the root and
`skills/svalka/bin/svalka.py` to `<root>/bin/svalka.py`; delete `<root>/bin/svalka-hook.py`;
`chmod 700` the root (macOS / Linux); run `svalka.py install-hooks --python <python>` and,
after the user's ok, `--apply` (it replaces the old `svalka-hook.py` entries); replace the
rules block in every agent's global instructions with the new `rules-snippet.md`; run
`svalka.py doctor`. Codex will ask to approve the changed hooks in `/hooks`.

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
