# Svalka

**One dump for all your agents.** (*Svalka* is Russian for "dump".) Claude, Codex, Grok,
Qwen, Gemini: everything they produce (reports, plans, dumps, downloads, drafts, git
worktrees) goes to one place with a clear structure, instead of getting lost in `/tmp`,
scratchpads and random folders.

```
~/.agents-artifacts/
├── README.md               the rules (agents read them)
├── VERSION
├── volumes.toml            disk registry
├── bin/svalka-hook.py      SessionStart hook (macOS, Linux, Windows)
├── shared/                 shared by all agents
├── claude/
│   ├── shared/             shared by all Claude sessions
│   └── sessions/
│       └── 2026-12-01_3f9c2a7e…/
│           ├── manifest.json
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
- **Cleanup is safe.** Lifetime is visible in the path: wipe `tmp/` freely, never touch
  `keep/`.
- **Works across disks.** A 4 TB external drive for dumps, the internal one for what
  matters. The agent decides where things go; the registry only says what a disk is
  *not* for.
- **Leaves a trail.** Every session has a `manifest.json`: the task, the project, who
  delegated it, which files it made and where they are, even on a disk that is unplugged
  right now.

## How it works

| Part | What it does |
|---|---|
| **Rules** (`kit/README.md` → `~/.agents-artifacts/README.md`) | The full convention: scopes, lifetime classes, manifest, disks, worktrees, search, platform notes. |
| **Rules block** (`kit/rules-snippet.md`) | A short summary inserted into each agent's global instructions (`CLAUDE.md`, `AGENTS.md`, `QWEN.md`, `GEMINI.md`). Wrapped in `svalka:begin/end` markers, so an upgrade replaces it as a whole. |
| **Hook** (`kit/hooks/svalka-hook.py`) | At session start in Claude Code or Codex, tells the agent its session folder and the state of the disks. One script for macOS, Linux and Windows: Python 3.8+, stdlib only. Creates nothing; the agent makes the folder on first write. |
| **Disk registry** (`volumes.toml`) | Disk kind (`internal` is always there, `external` may disappear), UUID, `not_for`. Disks outside the registry are allowed; they just need to be registered. |

What the hook adds to the agent's context:

```
Svalka v0.1.0 (~/.agents-artifacts/README.md):
- this session's folder: ~/.agents-artifacts/claude/sessions/2026-12-01_3f9c… (not created yet, create on first write)
- disks:
  - internal (internal): ~/.agents-artifacts, 138G free
  - archive (external): /Volumes/Archive/.agents-artifacts, 1975G free
```

## Install

An agent installs Svalka, so it adapts to the OS, the agents it finds and the disks.

1. Open Claude Code (or another agent) on the target machine.
2. Paste the contents of [`INSTALL-PROMPT.md`](INSTALL-PROMPT.md) (everything below the line).
3. Answer the question about disks, review the diff, say "ok".

The agent backs up configs, shows every change before applying it and tests the hook.
In Codex, approve the new hook once with `/hooks`.

**Upgrading** uses the same prompt. The agent compares `~/.agents-artifacts/VERSION` with
the repository's version, reads the "Upgrade" notes in [`CHANGELOG.md`](CHANGELOG.md) for
the versions in between and does only that. It leaves the disk registry and session data
alone.

## macOS, Linux, Windows

The convention is the same everywhere; only details differ: where external disks show up,
how to get a volume's UUID, which Python to call, exFAT/FAT32 limits, long paths and
forbidden characters on Windows, Time Machine on macOS. All of it is in the
[Platforms](kit/README.md#platforms) section, which both agents and the installer follow.

## Adding a disk

Tell an agent "add disk X to Svalka", or follow "Adding a disk" in
[`kit/README.md`](kit/README.md#adding-a-disk): create `.agents-artifacts` on the disk,
record its UUID and `not_for` in `volumes.toml`, allow agents to write there.

## Versioning

[SemVer](https://semver.org/). The current version is in [`VERSION`](VERSION); history and
upgrade notes are in [`CHANGELOG.md`](CHANGELOG.md). Every release gets a `vX.Y.Z` tag and
a GitHub Release.

- **MAJOR**: the folder layout or manifest format changes incompatibly; needs migration.
- **MINOR**: new rules, folders, fields or hook output that old installs can pick up.
- **PATCH**: wording, hook fixes, docs.

One command cuts a release:

```bash
scripts/release.sh minor   # or major / patch
```

It bumps `VERSION`, stamps the version into the rules block marker, turns
`## [Unreleased]` in `CHANGELOG.md` into the new version's section, then commits, tags and
creates the GitHub Release.

## Repository

```
README.md              this file
INSTALL-PROMPT.md      install / upgrade prompt
VERSION                current version
CHANGELOG.md           history and upgrade notes
kit/
  README.md            the rules (installed as ~/.agents-artifacts/README.md)
  rules-snippet.md     block for agents' global instructions
  volumes.example.toml disk registry template
  hooks/svalka-hook.py SessionStart hook for all OSes
scripts/release.sh     cut a release
```

## Roadmap

- Cleaner: `tmp/` older than a day; `cache/` under disk pressure, least recently used
  first; `work/` and `worktrees/` N days after `last_active` (worktrees only via
  `git worktree remove`, and only with nothing uncommitted or unpushed).
- Test the hook live on Linux and Windows (so far tested on macOS only).
- `svalka find`: search manifests across all disks.
