# Svalka

**One dump for all your agents.** (*Svalka* is Russian for "dump".) Claude, Codex, Grok,
Qwen, Gemini: everything they produce (reports, plans, dumps, downloads, drafts, git
worktrees) goes to one place with a clear structure, instead of getting lost in `/tmp`,
scratchpads and random folders.

```
~/.svalka/
├── README.md               the rules (agents read them)
├── VERSION
├── volumes.toml            disk registry
├── bin/                    hooks + CLI (macOS, Linux, Windows): svalka.py, svalkalib/
├── gc.log                  what cleanup removed
├── shared/                 shared by all agents
├── claude/
│   ├── shared/             shared by all Claude sessions
│   └── sessions/
│       └── 2026-12-01_3f9c2a7e…/
│           ├── manifest.json   task, project, machine, files, parent session
│           ├── tmp/        can be deleted at any moment
│           ├── cache/      can be deleted, but costly to rebuild
│           ├── work/       lives while the session lives
│           ├── worktrees/  this session's git worktrees
│           └── keep/       results, never deleted automatically
└── codex/ …
```

## Why

- **Nothing gets lost.** Every agent knows where to put a file and where to look for
  another agent's.
- **Cleanup is automatic and safe.** Lifetime is visible in the path. Deleted a chat?
  Its session is cleaned down to `keep/`. `tmp/` goes after a day, `work/` two weeks after
  the last activity, `cache/` when the disk runs low. `keep/` is never touched, and git
  worktrees are removed only through git and only when nothing is unpushed.
- **Agents remember each other's work.** At session start an agent sees the latest
  sessions of *any* agent in the same project, with their task and results:
  "yesterday Codex wrote `keep/plan.md` for the JWT migration".
- **Delegation leaves a trail.** One line, `svalka-parent: claude/<id>`, in a task handed to
  another agent links the two sessions. Works with any tool that passes text between
  agents.
- **Works across disks and machines.** A 4 TB external drive for dumps, the internal one
  for what matters; every manifest records its `machine`. The agent decides where things
  go; the registry only says what a disk is *not* for.
- **Not just files.** Simulators, emulators, containers, processes, branches, cloud
  resources are marked (`svalka-<agent>-<sid>-…` or a `svalka.session` label) and recorded
  in the manifest with a lifetime. iOS simulators are created and cleaned up exactly by
  Svalka itself; other kinds are listed with their cleanup command.
  [Adding a new kind](docs/RESOURCE-KINDS.md).
- **Private.** Roots are `700`: dumps and logs often contain secrets.

## How it works

| Part | What it does |
|---|---|
| **Rules** (`skills/svalka/README.md` → `~/.svalka/README.md`) | The full convention: scopes, lifetime classes, manifest, delegation, cleanup, disks, permissions, platform notes. |
| **Rules block** (`skills/svalka/rules-snippet.md`) | A short summary inserted into each agent's global instructions (`CLAUDE.md`, `AGENTS.md`, `QWEN.md`, `GEMINI.md`). Wrapped in `svalka:begin/end` markers, so an upgrade replaces it as a whole. |
| **Hooks** (`svalka.py hook start / prompt / end`) | Session start: tells the agent its folder, the disks, earlier sessions in this project, the line to use for delegation; runs cleanup in the background. Prompt: picks up `svalka-parent:`. Turn end: keeps `manifest.json` current (activity, inventory, `keep/` files). |
| **CLI** (`svalka.py ls / find / du / gc / doctor`) | Recent sessions, search by meaning, space by disk / agent / class, cleanup (dry run by default), installation check. |
| **Resources** (`svalka.py res …`, `sim create`) | Artifacts that aren't files: marking rules for any platform, records in the manifest, exact cleanup for kinds with an adapter (iOS simulators today). |
| **Skill** (`skills/svalka/SKILL.md`) | Lets agents load the rules on demand and install or upgrade Svalka themselves. |
| **Disk registry** (`volumes.toml`) | Disk kind (`internal` is always there, `external` may disappear), UUID, `not_for`, optional `min_free_gb`. |

One Python program (`bin/svalka.py` and a module per command in `bin/svalkalib/`), 3.8+,
stdlib only, for macOS, Linux and Windows.

What the hook adds to the agent's context:

```
Svalka v0.2.0, rules: ~/.svalka/README.md
- this session: claude/3f9c…, folder ~/.svalka/claude/sessions/2026-12-02_3f9c… (not created yet, create on first write)
- when delegating to another agent, add the line `svalka-parent: claude/3f9c…` to its task
- disks:
  - internal (internal): ~/.svalka, 138G free
  - archive (external): /Volumes/Archive/.svalka, 1975G free
- earlier sessions in this project (~/Projects/foo), newest first; read their manifest.json / keep/ when relevant:
  - codex 2026-12-01 "Migrate auth to JWT: plan" → ~/.svalka/codex/sessions/2026-12-01_01a2… (keep/plan.md)
```

## Install

```bash
npx skills add ozio/svalka -g
```

Then tell your agent "install Svalka". Without the skills CLI, paste the prompt from
[`INSTALL-PROMPT.md`](INSTALL-PROMPT.md). Either way the agent follows
[`skills/svalka/INSTALL.md`](skills/svalka/INSTALL.md): it asks which disks to register,
shows the full diff, and changes nothing until you say "ok". It backs up every config it
touches and tests the hooks. In Codex, approve the new hooks once with `/hooks`.

**Upgrading:** `npx skills update`, then "upgrade Svalka". The agent compares
`~/.svalka/VERSION` with the skill's, follows the "Upgrade" notes in
[`CHANGELOG.md`](CHANGELOG.md) for the versions in between, and leaves the disk registry and
session data alone.

## macOS, Linux, Windows

The convention is the same everywhere; only details differ: where external disks show up,
how to get a volume's UUID, which Python to call, exFAT/FAT32 limits, long paths and
forbidden characters on Windows, Time Machine on macOS. All of it is in the
[Platforms](skills/svalka/README.md#platforms) section, which both agents and the installer follow.

## Adding a disk

Tell an agent "add disk X to Svalka", or follow "Adding a disk" in
[`skills/svalka/README.md`](skills/svalka/README.md#adding-a-disk): create `.svalka` on the disk,
record its UUID and `not_for` in `volumes.toml`, allow agents to write there.

## Versioning

[SemVer](https://semver.org/). The current version is in [`skills/svalka/VERSION`](skills/svalka/VERSION); history and
upgrade notes are in [`CHANGELOG.md`](CHANGELOG.md). Every release gets a `vX.Y.Z` tag and
a GitHub Release.

- **MAJOR**: the folder layout or manifest format changes incompatibly; needs migration.
- **MINOR**: new rules, folders, fields or hook output that old installs can pick up.
- **PATCH**: wording, hook fixes, docs.

While the version is 0.x, incompatible changes bump MINOR.

One command cuts a release:

```bash
scripts/release.sh minor   # or major / patch
```

It bumps `VERSION`, stamps the version into the rules block marker, turns
`## [Unreleased]` in `CHANGELOG.md` into the new version's section, then commits, tags and
creates the GitHub Release.

## Repository

```
README.md                  this file
INSTALL-PROMPT.md          install without the skills CLI
CHANGELOG.md               history and upgrade notes
skills/svalka/             the skill (what `npx skills add` installs)
  SKILL.md                 entry point for agents
  INSTALL.md               install / upgrade procedure
  README.md                the rules (installed as ~/.svalka/README.md)
  VERSION                  current version
  bin/svalka.py            hooks + CLI, entry point
  bin/svalkalib/           its code: common, volumes, sessions, one module per command
  rules-snippet.md         block for agents' global instructions
  volumes.example.toml     disk registry template
docs/RESOURCE-KINDS.md     how to add a new kind of resource
scripts/release.sh         cut a release
```

## Roadmap

- Adapters for more resource kinds: Android emulators, Docker, processes
  (see [docs/RESOURCE-KINDS.md](docs/RESOURCE-KINDS.md)).
- Syncing `keep/` between machines.
