# Svalka — one place for everything agents produce

Installed version: `~/.agents-artifacts/VERSION`. Changes between versions: `CHANGELOG.md`
in the Svalka repository.

Svalka is the shared convention for where AI agents (Claude, Codex, Grok, Qwen, Gemini, …)
put the files they create, and where to look for them later. Every agent on this machine
follows it, so nothing gets lost in random temp folders.

Main root: `~/.agents-artifacts` (also `$AGENTS_ARTIFACTS` when set). It lives on the
internal disk and is always available.

## Layout

The same layout is used on every disk that has a `.agents-artifacts/` folder:

```
<root>/
  README.md                        # this file (main root only)
  VERSION                          # installed Svalka version (main root only)
  volumes.toml                     # registry of disks (main root only)
  bin/svalka-hook.py               # SessionStart hook (main root only)
  shared/                          # for all agents
  <agent>/                         # claude, codex, grok, qwen, gemini, …
    shared/                        # for every session of this agent
    sessions/<YYYY-MM-DD>_<id>/    # one session
      manifest.json
```

Pick the narrowest scope that fits: a session's own files go in its session folder;
something this agent will reuse across sessions goes in `<agent>/shared/`; something any
agent may need goes in `shared/`.

Session folder: if a SessionStart hook gave you its path, use exactly that. Otherwise use
`<agent>/sessions/<today>_<your session id>/`; if you don't know your session id, use
`<today>_<HHMMSS>-<4 random chars>` and write it in the manifest. On resume, reuse the
existing folder that ends with your id instead of creating a new one with today's date.
Create folders lazily, only when you actually write something.

## Lifetime classes

Inside every scope (`shared/`, `<agent>/shared/`, a session folder) files are sorted by
how long they need to live. This is what makes cleanup safe:

| Folder       | Meaning                                                        | Cleanup                                      |
|--------------|----------------------------------------------------------------|----------------------------------------------|
| `tmp/`       | Can be deleted at any moment, nobody will notice               | First; anything older than a day             |
| `cache/`     | Can be deleted, but rebuilding costs time/traffic (downloads, models, build caches) | Under disk pressure, least recently used first |
| `work/`      | Sessions only: needed while the session is alive               | N days after the session's `last_active`     |
| `worktrees/` | Sessions only: git worktrees this session created              | Like `work/`, but only via git (see below)   |
| `keep/`      | Results worth keeping: reports, plans, deliverables            | Never automatically, only by hand            |

Cleanup order under disk pressure: `tmp` → `cache` → stale `work`/`worktrees`. `keep/` and
`manifest.json` are never removed automatically; when a dead session is cleaned up, they
are what remains of it.

You decide which class a file belongs to. When unsure between two, pick the longer-lived one.

## manifest.json

Every session folder has one, in the **main root** (internal disk), even if the session's
files went to other disks. Create it when you first write to the session folder and keep
it current:

```json
{
  "agent": "claude",
  "session_id": "…",
  "created": "2026-12-01T14:30:00+09:00",
  "last_active": "2026-12-01T15:10:00+09:00",
  "cwd": "~/Projects/foo",
  "project": "foo",
  "task": "One line: what this session is doing",
  "parent_session": null,
  "files": [
    {"path": "keep/report.md", "note": "final report"},
    {"path": "cache/dump.sql.gz", "volume": "archive", "size": "38G", "note": "prod dump"}
  ],
  "worktrees": [
    {"path": "worktrees/foo-fix-login", "repo": "~/Projects/foo", "branch": "fix-login"}
  ]
}
```

- `parent_session`: when another agent delegated this task to you (e.g. through AbobaAI),
  `"<agent>/<session id>"` of the delegating session, if you know it.
- `files`: list notable files. A file on any disk other than the main root **must** be
  listed with its `volume` id (or its absolute path for an unregistered disk), so it can be
  found later even when that disk is unplugged.
- `worktrees`: every git worktree this session created, wherever it lives.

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

1. Create the root on the disk: a `.agents-artifacts` folder at the top of the volume.
2. Get the volume's id (see "Platforms": UUID on macOS/Linux, volume GUID on Windows)
   and its filesystem.
3. Add an entry to `~/.agents-artifacts/volumes.toml`:
   ```toml
   [[volume]]
   id = "archive"                       # short, unique, used in manifests
   uuid = "…"                           # from step 2
   root = "/Volumes/<Name>/.agents-artifacts"   # Windows: 'D:\.agents-artifacts' (single quotes!)
   kind = "external"                    # "internal" = always mounted, "external" = may disappear
   not_for = ["anything a running session depends on"]
   note = "4 TB HDD, exFAT, slow; good for dumps and datasets"
   ```
   Put the filesystem in `note`: it decides what the disk can hold (see "Platforms").
4. Let agents write there without prompts:
   - Claude: add the root to `permissions.additionalDirectories` in `~/.claude/settings.json`.
   - Codex: nothing while `sandbox_mode = "danger-full-access"`; otherwise add it to
     `sandbox_workspace_write.writable_roots` in `~/.codex/config.toml`.
   - Grok / Qwen / Gemini: add it to their trusted folders if they ask.

## Platforms

Svalka is the same on macOS, Linux and Windows; only these details differ. Paths in this
README use `~` and `/`; on Windows `~` is `%USERPROFILE%`, and `/` works in most tools.

| | macOS | Linux | Windows |
|---|---|---|---|
| Main root | `~/.agents-artifacts` | `~/.agents-artifacts` | `%USERPROFILE%\.agents-artifacts` |
| External disks appear at | `/Volumes/<Name>` | `/media/$USER/<Label>`, `/run/media/$USER/<Label>`, `/mnt/…` | a drive letter `D:\`, or a folder mount |
| Volume id for `uuid` | `diskutil info /Volumes/<Name>` → "Volume UUID" | `findmnt -no UUID <mountpoint>` or `lsblk -f` | `mountvol` → the `\\?\Volume{GUID}\` above the drive, or `(Get-Volume -DriveLetter D).UniqueId`; store the GUID |
| Free space | `df -h` | `df -h` | `Get-PSDrive -PSProvider FileSystem` |
| Hook interpreter | `/opt/homebrew/bin/python3` or `/usr/bin/python3` | `/usr/bin/python3` | full path to `python.exe` (or `py -3`) |

**Hook.** `bin/svalka-hook.py` is one script for all three, Python 3.8+, stdlib only.
Register it with an explicit interpreter, not by its shebang:
`<python> <root>/bin/svalka-hook.py <agent>`. On Windows write the paths with forward slashes
and in double quotes, which works whether the agent runs hooks through cmd, PowerShell or
Git Bash: `"C:/Python312/python.exe" "C:/Users/me/.agents-artifacts/bin/svalka-hook.py" claude`.

**Filesystems of external disks.**
- exFAT / FAT32 (common on drives shared with Windows): no symlinks, no permissions or exec
  bit; FAT32 also caps a file at 4 GB. Don't keep git worktrees or anything that needs
  symlinks there.
- NTFS on macOS is read-only without extra drivers; on Linux it needs `ntfs3`/`ntfs-3g`.
- APFS / HFS+ are unreadable on Windows and Linux without extra tools; ext4 is unreadable on
  macOS and Windows. If a disk moves between machines, say so in its `note`.
- Default filesystems on macOS (APFS) and Windows (NTFS) are case-insensitive: never rely on
  two names that differ only by case.

**Windows specifics.**
- Names can't contain `< > : " / \ | ? *` and can't end with a dot or space; the hook
  sanitizes session ids, do the same for any name you invent. Dates in folder names are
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
- Time Machine backs up `~/.agents-artifacts` including `tmp/` and `cache/`. Excluding them
  (`tmutil addexclusion`) is the user's call: suggest it, don't do it.
- A `/Volumes/<Name>` folder can exist while the disk is unplugged (a stale leftover);
  trust `uuid`, not the folder.

## Git worktrees

- A worktree only one session needs goes to `<session>/worktrees/<repo>-<branch>/`.
- Record every worktree you create in the manifest (`path`, `repo`, `branch`), including
  ones a tool created elsewhere (Claude app, Codex, AbobaAI edit mode create their own).
- Never `rm -rf` a worktree. Remove it with `git -C <repo> worktree remove <path>`, and
  only when it has no uncommitted changes and no unpushed commits; otherwise leave it and
  report it as dangling.

## Finding things

- By session: `ls ~/.agents-artifacts/*/sessions/`.
- By meaning: search manifests, e.g.
  `grep -l '"project": "foo"' ~/.agents-artifacts/*/sessions/*/manifest.json`
  or `jq -r 'select(.task|test("dump";"i")) | input_filename' ~/.agents-artifacts/*/sessions/*/manifest.json`.
  PowerShell: `Get-ChildItem ~\.agents-artifacts\*\sessions\*\manifest.json | Select-String '"project": "foo"'`.
- Files on other disks: the manifest's `volume` + `volumes.toml` give the path; if that
  disk isn't mounted, say so instead of "not found".
