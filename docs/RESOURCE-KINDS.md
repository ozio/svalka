# Adding a resource kind

How to teach Svalka a new kind of artifact that can't live in a folder: an Android emulator,
Docker containers, background processes, cloud resources, anything else. Read this before
writing an adapter or changing how an existing kind is handled. It is for people and agents
working on Svalka itself, not for agents using it (they follow
[`skills/svalka/README.md`](../skills/svalka/README.md) → "Resources outside the folders").

## The model

A **resource** is something an agent session creates outside the Svalka folders that should
go away when the session does, or be kept on purpose. Svalka tracks it in two places, and
both are required:

1. **The mark** on the resource itself: a label/tag `svalka.session=<agent>/<session id>`, or
   a name `svalka-<agent>-<sid8>-<purpose>` where the system has only names. The mark proves
   Svalka made it. Without the mark, nothing is ever deleted automatically.
2. **The record** in the session's `manifest.json` → `resources[]`:
   `{kind, id, name, lifetime, note, cleanup, created, removed?, flagged?}`. The record says
   what it is for and how long it should live.

Every kind works at one of two levels:

| Level | What Svalka does | Needs |
|---|---|---|
| **Reported** (default for any `kind`) | `res ls` lists it; `gc` shows it once as "manual" with its `cleanup` command when its session is cleaned or idle; `doctor` warns while it's still recorded | nothing: agents follow the marking rules and `res add` |
| **Managed** | `gc` verifies and deletes it, finds marked-but-unrecorded ones, `du` counts its size | an adapter in `svalka.py` |

Start every new kind at the **reported** level: add a marking convention to the table in
the skill README. Write an adapter only when cleanup can be made exact and safe.

## When a kind may become managed

All of these must hold. If one doesn't, keep it reported.

1. **Stable id.** The system gives each instance an id that is never reused for something
   else (UDID, container id, ARN). PIDs and names alone don't qualify: a PID needs its start
   time too, a name needs the mark.
2. **Verifiable mark.** You can read the mark back from the live resource cheaply (a label,
   the name prefix). Deletion re-checks it every time; a resource that lost its mark
   (renamed, reused) is reported as `mismatch` and never touched.
3. **Exact, idempotent delete.** One command removes exactly that instance, and running it
   on something already gone is harmless.
4. **Local and free.** Deleting it can't cost money or data elsewhere. Cloud resources,
   anything billed, anything shared with other people: always reported only, whatever the
   API offers.
5. **Cheap listing.** One call lists the instances (with marks) in a few seconds. `gc` runs
   in the background every 6 hours and must stay light.

## Writing an adapter

Adapters live in `skills/svalka/bin/svalka.py`, section "resources", registered in
`ADAPTERS`. Stdlib only, Python 3.8+, all three OSes (return `False` from `available()`
where the system doesn't exist). Interface, following `SimctlAdapter`:

```python
class FooAdapter:
    kind = "foo"                       # what agents put in manifest "kind"

    def available(self) -> bool        # the tool exists on this machine
    def snapshot(self) -> dict | None  # one listing call: {id: info}; None if it failed
    def status(self, r, snap=None)     # "alive" | "gone" | "mismatch" | "unknown"
    def size(self, r, snap=None) -> int        # bytes on disk, 0 if unknown
    def delete(self, r) -> bool        # remove exactly this instance; idempotent
    def marked(self, snap=None) -> list        # [{kind, id, name}] carrying the mark
```

Rules:

- `status` is the safety gate. Return `"alive"` only when the id exists **and** the mark is
  still on it. `"unknown"` (listing failed) must never lead to deletion.
- `delete` takes the record, never a command string from the manifest. Recorded `cleanup`
  commands are for people; Svalka never runs them.
- Timeouts on every external call (`run(cmd, timeout=…)`); a hung tool must not hang `gc`.
- `marked()` lets `gc` handle resources an agent made but never recorded: removed only if
  the session id in the mark belongs to a dead session, otherwise reported.
- If the system needs a creation helper to get marking right (as simulators do), add a
  subcommand like `svalka.py sim create` that marks, records and prints the id in one step,
  and tell agents in the skill README to always use it.

## Checklist for a new kind

- [ ] Marking convention added to the table in `skills/svalka/README.md` → "Resources
      outside the folders" (reported level), with the `kind` name agents should use.
- [ ] For managed: adapter written, registered in `ADAPTERS`, all five conditions above hold.
- [ ] For managed: creation helper if marking by hand is error-prone; documented in the
      skill README and in `rules-snippet.md` if agents need it often.
- [ ] Tested on a real instance in a temporary root (`AGENTS_ARTIFACTS=<tmp>`):
      create → `res ls` alive → session dead → `gc` dry run → `gc --apply` deletes it;
      `keep` lifetime survives; a renamed/unmarked one is `mismatch` and survives;
      a marked-but-unrecorded one is removed only when its session is dead;
      an already-deleted one is marked `removed` without errors. Clean up every test
      instance afterwards.
- [ ] Tested where the tool is missing: `available()` is false and nothing breaks.
- [ ] `CHANGELOG.md` entry; a new managed kind is a **MINOR** release. Its "Upgrade" line
      says to copy `svalka.py` and refresh the README and rules block.
