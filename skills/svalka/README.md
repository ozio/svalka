# Svalka — one place for everything agents produce

Installed version: `~/.svalka/VERSION`. Changes between versions: `CHANGELOG.md`
in the Svalka repository.

Svalka is the shared convention for where AI agents (Claude, Codex, Grok, Qwen, Gemini, …)
put the files they create, and where to look for them later. Every agent on this machine
follows it, so nothing gets lost in random temp folders.

Main root: `~/.svalka` (also `$SVALKA_ROOT` when set). It lives on the
internal disk and is always available. Only its owner can read it (mode `700`, see
"Permissions").

## Layout

The same layout is used on every disk that has a `.svalka/` folder:

```
<root>/
  README.md                        # this file (main root only)
  VERSION                          # installed Svalka version (main root only)
  volumes.toml                     # registry of disks (main root only)
  bin/svalka.py                    # hooks and CLI, entry point (main root only)
  bin/svalkalib/                   # its code, a module per command (main root only)
  gc.log                           # what cleanup removed (main root only)
  shared/                          # for all agents
  <agent>/                         # claude, codex, grok, qwen, gemini, …
    shared/                        # for every session of this agent
    sessions/<YYYY-MM-DD>_<id>/    # one session
      manifest.json
```

Pick the narrowest scope that fits: a session's own files go in its session folder;
something this agent will reuse across sessions goes in `<agent>/shared/`; something any
agent may need goes in `shared/`.

Session folder: if a hook gave you its path, use exactly that. Otherwise use
`<agent>/sessions/<today>_<your session id>/`; if you don't know your session id, use
`<today>_<HHMMSS>-<4 random chars>`. On resume, reuse the existing folder that ends with
your id instead of creating a new one with today's date. Create folders lazily, only when
you actually write something.

## Lifetime classes

Inside every scope (`shared/`, `<agent>/shared/`, a session folder) files are sorted by
how long they need to live. This is what makes cleanup safe:

| Folder       | Put here                                                         | Cleanup (`svalka.py gc`)                                   |
|--------------|------------------------------------------------------------------|------------------------------------------------------------|
| `tmp/`       | Scratch nobody will miss: intermediate output, test runs         | Entries older than a day                                   |
| `cache/`     | Deletable but costly to rebuild: downloads, models, build caches | When the disk runs low on space, least recently used first |
| `work/`      | Sessions only: what the session needs while it is alive          | 14 days after `last_active`, or when the conversation is deleted |
| `worktrees/` | Sessions only: git worktrees this session created                | Same as `work/`, but only via git (see "Git worktrees")    |
| `keep/`      | Results: reports, plans, deliverables, anything the user may want later | Never automatically                                 |

`keep/` and `manifest.json` are never removed automatically; after cleanup they are what
remains of a session. You decide which class a file belongs to. When unsure between two,
pick the longer-lived one.

## manifest.json

Every session folder has one, in the **main root** (internal disk), even if the session's
files went to other disks. Hooks maintain most of it; you own three things. (The comments
below only explain the example; the file is plain JSON.)

```json
{
  "agent": "claude",                          // hooks
  "session_id": "…",                          // hooks
  "machine": "my-laptop",                     // hooks
  "created": "2026-12-01T14:30:00+09:00",     // hooks
  "last_active": "2026-12-01T15:10:00+09:00", // hooks, on every turn
  "cwd": "~/Projects/foo",                    // hooks
  "project_root": "~/Projects/foo",           // hooks: git top level of cwd, or cwd
  "project": "foo",                           // hooks
  "transcript_path": "…/3f9c….jsonl",         // hooks: tells cleanup the conversation still exists
  "inventory": {"keep": {"files": 2, "bytes": 5120}, "work": {"files": 40, "bytes": 1048576}},  // hooks
  "task": "Migrate auth to JWT: plan and first PR",  // YOU
  "parent_session": null,                     // hooks from `svalka-parent:`; else YOU
  "files": [                                  // hooks list keep/ files; YOU add notes and other disks
    {"path": "keep/plan.md", "note": "migration plan, approved by the user"},
    {"path": "cache/dump.sql.gz", "volume": "archive", "size": "38G", "note": "prod dump, 2026-11-30"}
  ],
  "worktrees": [                              // YOU
    {"path": "worktrees/foo-fix-login", "repo": "~/Projects/foo", "branch": "fix-login"}
  ],
  "resources": [                              // YOU, or `svalka.py sim create` / `res add`
    {"kind": "simctl", "id": "C2CD57AA-…", "name": "svalka-claude-3f9c2a7e-login-screen", "lifetime": "work"}
  ]
}
```

Your part, every time:

- **`task`**: set it right after your first write to the session folder, as one line a
  person would recognise in a list a month later ("Migrate auth to JWT: plan and first
  PR", not "help the user"). Update it if the task changes.
- **`files`**: hooks add every file in `keep/` by themselves. Add a `note` to each one
  (what it is, its state: draft / final / superseded). Any file outside the main root
  **must** be listed with its `volume` id (or its absolute path for an unregistered disk)
  and `size`, so it can be found when that disk is unplugged.
- **`worktrees`**: every git worktree you create, wherever it lives, with `repo` and
  `branch`; also ones a tool created for you elsewhere.
- **`resources`**: everything you create that isn't a file in a folder; see "Resources
  outside the folders".

Edit the manifest as JSON (read, change, write back); never drop fields you didn't set.
`missing: true` on a file means hooks found it gone.

## Delegation

When you hand a task to another agent (any tool, any vendor), put this line in the task:

```
svalka-parent: <your agent>/<your session id>
```

The SessionStart hook shows you this line ready to copy. The other agent's prompt hook
picks it up, creates its session folder and records `parent_session`; its results stay in
its own folder, and `svalka.py find <your session id>` lists every child session. A tool
that starts agents can set the environment variable `SVALKA_PARENT=<agent>/<session id>`
instead. If you were given such a line and your hooks didn't record it, set
`parent_session` yourself.

## Earlier sessions in a project

The SessionStart hook lists the latest sessions of any agent with the same project root
(git top level, or cwd), with their `task` and `keep/` files. When one looks relevant,
read its `manifest.json` and `keep/` before redoing work. This is why `task` and notes
matter.

## Resources outside the folders

Some artifacts can't be files in a folder: simulators and emulators, containers, background
processes, branches, terminal sessions, cloud resources. They are still the session's
artifacts. Three rules, for any platform:

1. **Mark it when you create it**, so its owner can be proved later:
   - systems with labels or tags: `svalka.session=<agent>/<session id>` (and
     `svalka.lifetime=<class>` if you like);
   - systems with names only: `svalka-<agent>-<first 8 chars of session id>-<purpose>`.
     `svalka.py res name --session <agent>/<id> --purpose <what>` prints it.
2. **Record it in the manifest right away**, in `resources`:
   ```json
   {"kind": "docker", "id": "3fa2c1…", "name": "svalka-claude-3f9c2a7e-postgres",
    "lifetime": "work", "note": "postgres for the API tests",
    "cleanup": "docker rm -f 3fa2c1…"}
   ```
   `svalka.py res add --session <agent>/<id> --kind K --id ID [--name N] [--lifetime L]
   [--note TEXT] [--cleanup CMD]` does it for you. `kind` is a short lower-case name of the
   system; `id` is the system's own stable id (UDID, container id, PID, branch name, ARN);
   `cleanup` is the exact command a person would run to remove it.
3. **Pick a lifetime**: `tmp` (remove after a day of inactivity), `work` (remove with the
   session: conversation deleted or 14 days idle), `keep` (never automatically: an emulator
   the user keeps testing on, a deployed preview they asked for).

Never mark, record or remove resources you didn't create. When you remove one yourself, run
`svalka.py res rm --session … --id …` (or set `"removed": "<time>"` on it).

**Kinds Svalka cleans up itself** (exactly, after checking the mark is still there):

| kind | create with | checked by | removed by |
|---|---|---|---|
| `simctl` (iOS, watchOS, tvOS, visionOS simulators, macOS) | `svalka.py sim create --session <agent>/<id> --type "iPhone 17" [--runtime …] [--purpose …] [--lifetime …]` | UDID exists and the name still starts with `svalka-` | `simctl shutdown` + `simctl delete` |

Always create simulators with `svalka.py sim create`: it names, records and returns the
UDID in one step. A simulator that was renamed, or reused for something else, loses the mark
and is never touched.

**Every other kind** is listed by `svalka.py res ls`, shown by `gc` as "manual" with its
`cleanup` command once its session is gone, and flagged by `doctor`; a person (or an agent
asked to) removes it. Marking conventions for common ones:

| kind | mark |
|---|---|
| `avd` (Android emulator) | AVD name `svalka-<agent>-<sid8>-<purpose>` |
| `docker` (container, image, volume, network) | `--label svalka.session=<agent>/<id>`; name with the prefix too |
| `process` (dev server, watcher) | record `id` = PID plus `"started": "<time>"` and the port in `note`; PIDs get reused |
| `tmux` / `screen` | session name with the prefix |
| `git-branch` | `svalka/<sid8>/<purpose>`; `id` = branch name, `note` = repo path |
| `launchd` / `cron` / `systemd` | label or unit name with the prefix; always `lifetime: keep` unless told otherwise |
| cloud (VMs, buckets, previews, DNS) | provider tags `svalka-session=<agent>/<id>`; tell the user, `lifetime: keep` unless told otherwise; it costs money |

## Cleanup

`svalka.py gc` (dry run) / `svalka.py gc --apply`. The SessionStart hook also runs it in
the background at most every 6 hours. Removals are logged to `gc.log`; `failed` there means
that something is still in place.

- **Conversation deleted** (its `transcript_path` is gone and not archived, and the
  session has been idle for an hour): everything except `keep/` and `manifest.json`; the
  manifest gets `state: "dead"`.
- **No transcript known and idle over 30 days**: the same.
- **Idle over 14 days**: `work/` and `worktrees/`.
- **Any scope**: `tmp/` entries older than a day.
- **Disk low on space** (below the volume's `min_free_gb`, default the larger of 20 GB and
  5% of the disk): `cache/` entries, least recently used first, until there is enough.
- Git worktrees are removed only with `git worktree remove`, and only when nothing is
  uncommitted or unpushed; otherwise they stay and are reported.
- **Resources** (see above): `simctl` ones are removed with their session or lifetime
  (`tmp` after a day idle, `work` with `work/`); other kinds are reported once as "manual".
  Marked simulators that no manifest lists are removed if the session in their name is
  dead, otherwise only reported.
- Safety: if more than half of the tracked sessions look deleted at once (an agent moved
  its transcripts), cleanup refuses and notes it in `gc.log`.

Delete things by hand only inside `tmp/`, or when the user asks.

## Commands

```
svalka.py ls [-n N] [--agent A] [--project P] [--all]   recent sessions
svalka.py find TEXT                                      search tasks, projects, notes, files
svalka.py du                                             space by disk / agent / class
svalka.py gc [--apply]                                   cleanup, dry run by default
svalka.py doctor                                         check the installation
svalka.py install-hooks [--apply] [--remove]             add Svalka hooks to installed agents
svalka.py migrate-root [--apply]                         move pre-0.4 roots (.agents-artifacts)
svalka.py res ls [--all] | add | name | rm               resources outside the folders
svalka.py sim create --session A/ID --type "iPhone 17"   marked, recorded iOS simulator
```

Run them as `<python> ~/.svalka/bin/svalka.py …`.

## Disks

`volumes.toml` describes known disks: whether a disk is always there (`internal`) or can
disappear (`external`), and what it is **not** for. It does not tell you what to put
where; use your judgment from the disk's kind, free space and notes.

- Disks missing from the registry are not forbidden. If you put something on one, follow
  "Adding a disk" below (or at least record the absolute path in the manifest and tell the
  user).
- Never put on an `external` disk anything the session cannot continue without: it may be
  unplugged mid-session.
- If the main root's disk is low on space, prefer an external disk for large files, and
  tell the user if no suitable disk is mounted rather than failing silently.
- Mount points move (`/Volumes/X` → `/Volumes/X 1`, `/media/$USER/X`, another drive
  letter), so a disk is identified by its `uuid`; see "Platforms" for how to look it up.

### Adding a disk

1. Create the root on the disk: a `.svalka` folder at the top of the volume,
   private to the user (see "Permissions").
2. Get the volume's id (see "Platforms": UUID on macOS/Linux, volume GUID on Windows)
   and its filesystem.
3. Add an entry to `~/.svalka/volumes.toml`:
   ```toml
   [[volume]]
   id = "archive"                       # short, unique, used in manifests
   uuid = "…"                           # from step 2
   root = "/Volumes/<Name>/.svalka"   # Windows: 'D:\.svalka' (single quotes!)
   kind = "external"                    # "internal" = always mounted, "external" = may disappear
   not_for = ["anything a running session depends on"]
   min_free_gb = "100"                  # optional: trim cache/ below this
   note = "4 TB HDD, exFAT, slow; good for dumps and datasets"
   ```
   Put the filesystem in `note`: it decides what the disk can hold (see "Platforms").
4. Let agents write there without prompts:
   - Claude: add the root to `permissions.additionalDirectories` in `~/.claude/settings.json`.
   - Codex: nothing while `sandbox_mode = "danger-full-access"`; otherwise add it to
     `sandbox_workspace_write.writable_roots` in `~/.codex/config.toml`.
   - Grok / Qwen / Gemini: add it to their trusted folders if they ask.
5. Run `svalka.py doctor`.

## Permissions

Dumps, logs and reports often hold secrets, so every Svalka root is readable only by its
owner.

- macOS / Linux: `chmod 700` on each root; `svalka.py` creates folders as `700` and fixes
  a root that is open to others. `doctor` warns about it.
- Windows: the main root is inside the user profile, which is private already. A root on
  another drive inherits that drive's permissions (often readable by all users); make it
  private with
  `icacls D:\.svalka /inheritance:r /grant:r "%USERNAME%:(OI)(CI)F" "SYSTEM:(OI)(CI)F"`.
  Suggest this to the user; don't run it unasked.
- exFAT / FAT32 have no permissions at all: don't put secrets on such disks.

## Platforms

Svalka is the same on macOS, Linux and Windows; only these details differ. Paths in this
README use `~` and `/`; on Windows `~` is `%USERPROFILE%`, and `/` works in most tools.

| | macOS | Linux | Windows |
|---|---|---|---|
| Main root | `~/.svalka` | `~/.svalka` | `%USERPROFILE%\.svalka` |
| External disks appear at | `/Volumes/<Name>` | `/media/$USER/<Label>`, `/run/media/$USER/<Label>`, `/mnt/…` | a drive letter `D:\`, or a folder mount |
| Volume id for `uuid` | `diskutil info /Volumes/<Name>` → "Volume UUID" | `findmnt -no UUID <mountpoint>` or `lsblk -f` | `mountvol` → the `\\?\Volume{GUID}\` above the drive, or `(Get-Volume -DriveLetter D).UniqueId`; store the GUID |
| Free space | `df -h` | `df -h` | `Get-PSDrive -PSProvider FileSystem` |
| Python for `svalka.py` | `/opt/homebrew/bin/python3` or `/usr/bin/python3` | `/usr/bin/python3` | full path to `python.exe` (or `py -3`) |

**Hooks.** `bin/svalka.py` (with its code in `bin/svalkalib/`) is the same for all three,
Python 3.8+, stdlib only. Register
it with an explicit interpreter, not by its shebang: `<python> <root>/bin/svalka.py hook
start <agent>` (and `hook prompt`, `hook end`); `svalka.py install-hooks --python <python>`
writes these for every installed agent. On Windows write the paths with forward
slashes and in double quotes, which works whether the agent runs hooks through cmd,
PowerShell or Git Bash:
`"C:/Python312/python.exe" "C:/Users/me/.svalka/bin/svalka.py" hook start claude`.

**Filesystems of external disks.**
- exFAT / FAT32 (common on drives shared with Windows): no symlinks, no permissions or exec
  bit; FAT32 also caps a file at 4 GB. Don't keep git worktrees, secrets or anything that
  needs symlinks there.
- NTFS on macOS is read-only without extra drivers; on Linux it needs `ntfs3`/`ntfs-3g`.
- APFS / HFS+ are unreadable on Windows and Linux without extra tools; ext4 is unreadable on
  macOS and Windows. If a disk moves between machines, say so in its `note`.
- Default filesystems on macOS (APFS) and Windows (NTFS) are case-insensitive: never rely on
  two names that differ only by case.

**Windows specifics.**
- Names can't contain `< > : " / \ | ? *` and can't end with a dot or space; hooks
  sanitize session ids, do the same for any name you invent. Dates in folder names are
  `YYYY-MM-DD`, never with `:`.
- Paths over 260 characters break many tools. Keep names short, especially under
  `worktrees/`; enable `git config --global core.longpaths true`.
- Write text files as UTF-8 explicitly (`encoding="utf-8"`, `Out-File -Encoding utf8`): the
  default code page may not be UTF-8.
- To point the main root at another disk, use a junction (`mklink /J`), not a symlink
  (symlinks need admin or Developer Mode).
- A leading dot doesn't hide a folder; `attrib +h` does, if wanted.
- Windows Defender and Search indexing slow down big `tmp/` and `cache/` folders. Excluding
  them is the user's call: suggest it, don't do it.

**Linux specifics.**
- Removable disks are often mounted only while the user is logged in, under
  `/run/media/$USER` or `/media/$USER`, and may be `noexec`: don't run binaries from there.
- On a server with no desktop, external disks are usually in `/etc/fstab` under `/mnt`; a
  disk listed there with `nofail` can still be absent.

**macOS specifics.**
- Time Machine backs up `~/.svalka` including `tmp/` and `cache/`. Excluding them
  (`tmutil addexclusion`) is the user's call: suggest it, don't do it.
- A `/Volumes/<Name>` folder can exist while the disk is unplugged (a stale leftover);
  trust `uuid`, not the folder.

## Git worktrees

- A worktree only one session needs goes to `<session>/worktrees/<repo>-<branch>/`.
- Record every worktree you create in the manifest (`path`, `repo`, `branch`), including
  ones a tool created for you elsewhere.
- Never `rm -rf` a worktree. Remove it with `git -C <repo> worktree remove <path>`, and
  only when it has no uncommitted changes and no unpushed commits; otherwise leave it and
  report it.

## Finding things

- `svalka.py ls`, `svalka.py find TEXT`: sessions by recency or by meaning.
- Files on other disks: the manifest's `volume` + `volumes.toml` give the path; if that
  disk isn't mounted, say so instead of "not found".
- Without Python: `grep -l 'foo' ~/.svalka/*/sessions/*/manifest.json`;
  PowerShell: `Get-ChildItem ~\.svalka\*\sessions\*\manifest.json | Select-String 'foo'`.
