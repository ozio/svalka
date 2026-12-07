# Installing or upgrading Svalka

Follow this when the user asked to install, upgrade or repair Svalka. "This folder" is the
folder this file is in (the installed skill, or `skills/svalka/` in a clone of
https://github.com/ozio/svalka).

## 0. Read first

Read in full: `VERSION`, `README.md` (especially "Platforms" for this OS),
`rules-snippet.md`, `volumes.example.toml`, and skim `bin/svalka.py` and `bin/svalkalib/`. If a clone of the
repository is at hand, read `CHANGELOG.md` too; otherwise fetch it from
https://raw.githubusercontent.com/ozio/svalka/main/CHANGELOG.md when upgrading.

## 1. Pick the mode

Does `~/.svalka/VERSION` exist? (Before 0.4.0 the root was `~/.agents-artifacts`: if only
that one exists, it is an upgrade.)

- **No: install**, steps 2–6.
- **Older than this folder's `VERSION`: upgrade.** Read the `CHANGELOG.md` sections newer
  than the installed version and do what their "Upgrade" lines say. Then refresh
  `README.md`, `bin/`, the hooks and the rules blocks (steps 2, 4, 5), leaving
  `volumes.toml` and session data alone. Write the new `VERSION` last.
- **Same version:** run `svalka.py doctor` and fix what it reports.

## 2. Root

`~/.svalka` (on Windows `%USERPROFILE%\.svalka`) with `shared/` and
`bin/`, private to the user (README → "Permissions"; on macOS/Linux `chmod 700`). Copy
`README.md` and `VERSION` there.

## 3. Disk registry (install only)

`volumes.toml` from `volumes.example.toml`. The system disk is `internal`. Show the user
the other disks as a list (name, path, size, free space, filesystem, internal or external)
and ask which to add; follow README → "Adding a disk" for each. For each disk we record
what it is *not* for. Never touch the user's files outside `.svalka`.

## 4. Script

Copy the whole `bin/` folder (`svalka.py` and `svalkalib/`) to `<root>/bin/`, replacing
what is there. Find Python 3.8+ and use its absolute
path everywhere below (README → "Platforms"). No Python: tell the user, offer to install
it, and skip the hooks for now; the rules in the agents' instructions still work.

Test against a temporary root before touching any config (set `SVALKA_ROOT=<tmp>` and
copy a `volumes.toml` whose internal `root` is that temporary folder):

- `hook start <agent>` with `{"session_id":"t1","cwd":"<some dir>"}` prints one JSON with
  `hookSpecificOutput.additionalContext`;
- `hook prompt <agent>` with a prompt containing `svalka-parent: claude/x` creates the
  session folder with `parent_session`;
- `hook end <agent>` updates `last_active` and lists `keep/` files;
- garbage on stdin: exit code 0;
- `gc` (dry run), `ls`, `doctor` run without errors.

If something misbehaves on this OS (disks not listed, a disk not found by `uuid`), fix it
locally and offer to send the fix upstream.

## 5. Agents

Find which agents are installed (Claude Code, Codex, Grok, Qwen, Gemini, others).

**Rules block, every agent.** Put `rules-snippet.md` into its global instructions file:
`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.grok/AGENTS.md`, `~/.qwen/QWEN.md`,
`~/.gemini/GEMINI.md`. If a `svalka:begin … svalka:end` block is there, replace it as a
whole; otherwise append. Leave the rest of the file alone.

**Hooks.** `svalka.py install-hooks --python <absolute python>` shows what it would add to
every installed agent's config; with `--apply` it writes it (backups first). It keeps all
other hooks and replaces old Svalka entries instead of duplicating them; `--remove` takes
them out. Each hook is `<python> <root>/bin/svalka.py hook <event> <agent>`:

| Svalka event | Claude Code | Codex | Qwen Code | Gemini CLI |
|---|---|---|---|---|
| `start` | `SessionStart` | `SessionStart` | `SessionStart` | `SessionStart` |
| `prompt` | `UserPromptSubmit` | `UserPromptSubmit` | `UserPromptSubmit` | `BeforeAgent` |
| `end` | `Stop`, `SessionEnd` | `Stop` | `Stop`, `SessionEnd` | `AfterAgent`, `SessionEnd` |
| config | `~/.claude/settings.json` | `~/.codex/hooks.json` | `~/.qwen/settings.json` | `~/.gemini/settings.json` |

- **Grok** gets no hooks of its own: it runs the hooks in `~/.claude/settings.json` by
  itself (unless `[compat.claude] hooks = false` in its config), and `svalka.py` recognises
  its sessions. Grok never shows SessionStart output to the model, so for Grok the rules
  block is what matters.
- **Codex** skips new or changed hooks until the user approves them with `/hooks`. Tell
  them.
- **Claude Code:** also add the root and the roots of external disks to
  `permissions.additionalDirectories` in `~/.claude/settings.json`. Codex needs write
  permissions only if `sandbox_mode` is not `danger-full-access`.
- Other agents: the rules block is enough.

## 6. How to work

First read everything you are going to change and show the user the full diff. Apply only
after they say ok. Before editing any existing config, copy it to `*.bak.svalka-<date>`.
After applying, check that the JSON and TOML are valid, run the installed hooks with a
test `session_id` against the real root and remove the test session folder, and run
`svalka.py doctor`.

Finish with a short report: version (before → after), what was created, what was changed,
where the backups are, what is left for the user to do.
