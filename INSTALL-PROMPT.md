# Install / upgrade prompt

Two ways to install. Both end in the same procedure,
[`skills/svalka/INSTALL.md`](skills/svalka/INSTALL.md), which an agent runs for you: it
shows a full diff and changes nothing until you say "ok".

## With the skills CLI

```bash
npx skills add ozio/svalka -g
```

Then tell your agent: "install Svalka". Upgrading: `npx skills update` (or run the `add`
command again), then "upgrade Svalka".

## By pasting a prompt

Paste everything below the line into Claude Code (or another agent) on the target machine.

---

Install or upgrade Svalka on this computer: a convention shared by all AI agents about where
to put the files they create. Repository: https://github.com/ozio/svalka.

Clone it into `~/.agents-artifacts/shared/cache/svalka` (or `git pull` there if it exists)
and check out the latest `v*` tag. If the repository is unreachable, tell me and stop.
Then read `skills/svalka/INSTALL.md` in full and follow it, using `skills/svalka/` as the
kit folder and the clone's `CHANGELOG.md` for upgrade notes.
