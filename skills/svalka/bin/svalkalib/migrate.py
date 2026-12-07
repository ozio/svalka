"""svalka.py migrate-root: moves pre-0.4 roots (.agents-artifacts) to .svalka."""
import glob
import os
import shutil
import sys

from .common import LEGACY_ROOT_NAME, ROOT_NAME, now, read_text, root_dir, run, write_json
from .sessions import manifests
from .volumes import load_toml, resolve_volume


def rewrite_strings(x, pairs):
    if isinstance(x, str):
        for old, new in pairs:
            if x == old or x.startswith(old + os.sep) or x.startswith(old + "/"):
                x = new + x[len(old):]
            else:
                x = x.replace(old + os.sep, new + os.sep)
        return x
    if isinstance(x, list):
        return [rewrite_strings(i, pairs) for i in x]
    if isinstance(x, dict):
        return {k: rewrite_strings(v, pairs) for k, v in x.items()}
    return x


def cmd_migrate_root(args):
    """Move roots named .agents-artifacts (before 0.4.0) to .svalka: the main root and the
    root on every registered disk that is mounted; rewrite volumes.toml and the paths in
    manifests; repair git worktrees. Dry run unless --apply."""
    apply = "--apply" in args
    home_old = os.path.normpath(os.path.expanduser("~/" + LEGACY_ROOT_NAME))
    home_new = os.path.normpath(os.path.expanduser("~/" + ROOT_NAME))
    custom = os.environ.get("SVALKA_ROOT")
    moves, problems = [], []

    def is_real_dir(p):
        return os.path.isdir(p) and not os.path.islink(p)

    if custom:
        print(f"main root is set by the environment ({custom}): not moved")
    elif is_real_dir(home_old):
        if os.path.exists(home_new):
            problems.append(f"both {home_old} and {home_new} exist: merge them by hand first")
        else:
            moves.append((home_old, home_new))
    main_now = home_old if moves else root_dir()
    vt = os.path.join(main_now, "volumes.toml")
    vols = []
    try:
        vols = load_toml(vt).get("volume", []) if os.path.isfile(vt) else []
    except Exception as e:
        problems.append(f"volumes.toml: {e}")
    for v in vols:
        r = resolve_volume(v)
        if not r:
            print(f"disk {v.get('id')} is not mounted: run migrate-root again when it is")
            continue
        parent = os.path.dirname(r.rstrip("/\\"))
        old, new = os.path.join(parent, LEGACY_ROOT_NAME), os.path.join(parent, ROOT_NAME)
        same_as_home = os.path.normcase(os.path.realpath(old)) == os.path.normcase(os.path.realpath(home_old))
        if not is_real_dir(old) or same_as_home:
            continue
        if os.path.exists(new):
            problems.append(f"both {old} and {new} exist: merge them by hand first")
        else:
            moves.append((old, new))
    for p in problems:
        print("STOP  " + p)
    if problems:
        return 1

    vt_text = read_text(vt) if os.path.isfile(vt) else ""
    vt_new = vt_text.replace(LEGACY_ROOT_NAME, ROOT_NAME)
    changed_m = [d for d, m in manifests(main_now) if rewrite_strings(m, moves) != m]
    worktrees = []
    for old, _ in moves:
        for pat in (("*", "sessions", "*", "worktrees", "*", ".git"), ("*", "shared", "worktrees", "*", ".git"),
                    ("shared", "worktrees", "*", ".git")):
            worktrees += [os.path.dirname(g) for g in glob.glob(os.path.join(old, *pat)) if os.path.isfile(g)]

    if not moves and vt_new == vt_text:
        print("nothing to migrate")
        return 0
    for old, new in moves:
        print(f"move  {old} -> {new}")
    if vt_new != vt_text:
        print(f"edit  volumes.toml: {LEGACY_ROOT_NAME} -> {ROOT_NAME}")
    if changed_m:
        print(f"edit  paths in {len(changed_m)} manifests")
    if worktrees:
        print(f"git   worktree repair in {len(worktrees)} worktrees")
    if not apply:
        print("\nrun with --apply to do it")
        return 0

    done = []
    for old, new in moves:
        try:
            os.rename(old, new)
        except OSError as e:
            print(f"FAIL  {old} -> {new}: {e}")
            continue
        done.append((old, new))
    if vt_new != vt_text:
        vt_now = os.path.join(root_dir(), "volumes.toml")
        shutil.copy2(vt_now, f"{vt_now}.bak.svalka-{now():%Y%m%dT%H%M%S}")
        with open(vt_now, "w", encoding="utf-8") as f:
            f.write(vt_new)
    n = 0
    for d, m in manifests():
        m2 = rewrite_strings(m, done)
        if m2 != m:
            write_json(os.path.join(d, "manifest.json"), m2)
            n += 1
    fixed = 0
    for wt in worktrees:
        for old, new in done:
            if wt.startswith(old + os.sep):
                wt = new + wt[len(old):]
        if run(["git", "-C", wt, "worktree", "repair"], timeout=30)[0] == 0:
            fixed += 1
        else:
            print(f"FAIL  git worktree repair in {wt}")
    print(f"\nmoved {len(done)} roots, rewrote {n} manifests, repaired {fixed} of {len(worktrees)} worktrees")
    py = sys.executable if " " not in sys.executable else f'"{sys.executable}"'
    print("Now: copy the skill's README.md, VERSION and bin/ (svalka.py and svalkalib/) into the new root; "
          f"`{py} {os.path.join(root_dir(), 'bin', 'svalka.py')} install-hooks --python <python> --apply`; "
          "replace the rules block in every agent's instructions; in ~/.claude/settings.json "
          f"change {LEGACY_ROOT_NAME} to {ROOT_NAME} in permissions.additionalDirectories; run doctor.")
    return 0
