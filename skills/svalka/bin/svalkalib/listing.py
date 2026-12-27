"""svalka.py ls / find / du."""
import datetime
import glob
import os

from .common import CLASSES, human, opt, tree_size
from .resources import ADAPTERS
from .sessions import last_active_ts, manifest_resources, manifests
from .volumes import free_gib, mounted_roots


def rows(filter_fn=None):
    out = [(last_active_ts(m, d), d, m) for d, m in manifests() if not filter_fn or filter_fn(d, m)]
    out.sort(key=lambda r: r[0], reverse=True)
    return out


def print_rows(rs):
    if not rs:
        print("no sessions")
    for ts, d, m in rs:
        when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        proj = m.get("project") or os.path.basename(m.get("cwd") or "") or "-"
        task = (m.get("task") or "").strip().replace("\n", " ")[:70]
        flag = " [cleaned]" if m.get("state") == "dead" else ""
        print(f"{when}  {m.get('agent', '?'):7} {proj[:20]:20} {task}{flag}\n    {d}")


def cmd_ls(args):
    n = int(opt(args, "-n", "20"))
    agent, proj = opt(args, "--agent"), opt(args, "--project")
    show_all = "--all" in args

    def keep(d, m):
        if agent and m.get("agent") != agent:
            return False
        where = " ".join(str(m.get(k) or "") for k in ("project", "project_root", "cwd")).lower()
        if proj and proj.lower() not in where:
            return False
        return show_all or m.get("state") != "dead"
    print_rows(rows(keep)[:n])


def cmd_find(args):
    q = " ".join(a for a in args if not a.startswith("-")).lower()
    if not q:
        print("usage: svalka.py find TEXT")
        return 2

    def match(d, m):
        hay = [m.get(k) for k in ("task", "project", "project_root", "cwd", "parent_session", "session_id")]
        for f in m.get("files") or []:
            if isinstance(f, dict):
                hay += [f.get("path"), f.get("note"), f.get("volume")]
        return q in " ".join(str(h) for h in hay if h).lower()
    print_rows(rows(match))


def cmd_du(args):
    for vid, kind, r, _ in mounted_roots():
        if not os.path.isdir(r):
            continue
        fg = free_gib(r)
        print(f"{vid} ({kind}) {r}" + (f", {fg:.0f}G free" if fg is not None else ""))
        for scope_dir in sorted(glob.glob(os.path.join(r, "*"))):
            name = os.path.basename(scope_dir)
            if not os.path.isdir(scope_dir) or name == "bin":
                continue
            per = dict.fromkeys(CLASSES, 0)
            scopes = [scope_dir] if name == "shared" else \
                [os.path.join(scope_dir, "shared")] + glob.glob(os.path.join(scope_dir, "sessions", "*"))
            for scope in scopes:
                if not os.path.isdir(scope):
                    continue
                for e in os.scandir(scope):
                    if e.name in per and e.is_dir(follow_symlinks=False):
                        per[e.name] += tree_size(e.path)[0]
            total = sum(per.values())
            if total:
                parts = "  ".join(f"{c} {human(b)}" for c, b in per.items() if b)
                print(f"  {name:10} {human(total):>8}   {parts}")
        if vid != "internal":
            continue
        for kind, a in ADAPTERS.items():
            if not a.available():
                continue
            snap = a.snapshot()
            live = [r for _, m in manifests() for r in manifest_resources(m)
                    if r.get("kind") == kind and not r.get("removed") and a.status(r, snap) == "alive"]
            if live:
                print(f"  resources: {len(live)} {kind}, {human(sum(a.size(r, snap) for r in live))} outside the root")
