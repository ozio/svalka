# Install / upgrade prompt

Paste everything below the line into Claude Code (or another agent) on the machine that
needs Svalka. The same prompt works for a fresh install and for an upgrade.

---

Install or upgrade Svalka on this computer: a convention shared by all AI agents about where
to put the files they create. Repository: https://github.com/ozio/svalka.

**0. Get the kit.** If you are already in a clone of the repository, use it. Otherwise
clone it into `~/.agents-artifacts/shared/cache/svalka` (or `git pull` there) and check out
the latest `v*` tag. If the repository is unreachable, tell me and stop.

Read `VERSION`, `CHANGELOG.md` and everything in `kit/` in full:
- `kit/README.md`: the full rules (source of truth), including the "Platforms" section
  with macOS, Linux and Windows specifics;
- `kit/rules-snippet.md`: the block for agents' global instructions, between
  `<!-- svalka:begin … -->` and `<!-- svalka:end -->`;
- `kit/volumes.example.toml`: disk registry template;
- `kit/hooks/svalka-hook.py`: the SessionStart hook, one for all three OSes (Python 3.8+,
  stdlib only).

**1. Pick the mode.** Does `~/.agents-artifacts/VERSION` exist?
- No: **install**, steps 2–5.
- Yes, and it is older than the repository's `VERSION`: **upgrade**. Read the
  `CHANGELOG.md` sections newer than the installed version and do only what their
  "Upgrade" lines say. Then refresh `README.md`, the hook and the rules blocks (steps 2, 4,
  5) without touching `volumes.toml` or session data. Finally write the new version to
  `VERSION`.
- Same version: say it's up to date and check that the hook and the rules blocks are in
  place.

**2. Root.** `~/.agents-artifacts` (on Windows `%USERPROFILE%\.agents-artifacts`) with
`shared/` and `bin/`. Copy `kit/README.md` there as is (OS specifics are already in
"Platforms") and write `VERSION`. Follow "Platforms" for this OS in all the steps below.

**3. Disk registry** (install only): `volumes.toml` from the template. The system disk is
`internal`. Show me the other disks as a list (name, path, size, free space, internal or
external) and ask which to add. For each one we record what it is *not* for. Don't touch
my files on any disk outside `.agents-artifacts`.

**4. Hook.** Copy `kit/hooks/svalka-hook.py` to `<root>/bin/svalka-hook.py`. Find Python
3.8+ (full path to the interpreter, see "Platforms"). If there is no Python, tell me and
offer to install it, and skip the hook for now: the rules in the agents' instructions are
enough.

Test the hook against a temporary root (`AGENTS_ARTIFACTS=<tmp>`): a new session, an
existing session (`last_active` must update), garbage on stdin (output without a session
id, exit code 0). Stdout must be a single JSON
`{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"…"}}`.
If something misbehaves on this OS (disks not listed, a disk not found by `uuid`), fix it
locally and offer to send the fix to the repository.

Hook command for agent configs: `<python> <root>/bin/svalka-hook.py <agent>` with absolute
paths (on Windows: forward slashes and double quotes, see "Platforms").

**5. Agents.** Find which are installed: Claude Code, Codex, Grok, Qwen, Gemini. For each:
- put the block from `kit/rules-snippet.md` into its global instructions file
  (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.grok/AGENTS.md`, `~/.qwen/QWEN.md`,
  `~/.gemini/GEMINI.md`). If a `svalka:begin … svalka:end` block is already there, replace
  it as a whole; otherwise append it to the end. Leave the rest of the file alone;
- Claude Code: the hook in `hooks.SessionStart` in `~/.claude/settings.json` (keep other
  hooks; replace an existing Svalka entry, a command containing `svalka-hook`, instead of
  adding a duplicate); the root and the roots of external disks from the registry in
  `permissions.additionalDirectories`;
- Codex: the hook in `SessionStart` wherever its other hooks live (`~/.codex/hooks.json` or
  `[hooks]` in `config.toml`). Write permissions are needed only if `sandbox_mode` is not
  `danger-full-access`. Remind me that a new or changed hook has to be approved in Codex
  with `/hooks`;
- no hook for the others; the instructions are enough.

**6. How to work.** First read everything you are going to change and show me the full
diff. Apply only after my "ok". Before editing any existing config, copy it to
`*.bak.svalka-<date>`. After applying, check that the JSON and TOML are valid and run the
installed hook with a test `session_id`.

Finish with a short report: version (before → after), what was created, what was changed,
where the backups are, what is left for me to do.
