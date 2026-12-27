"""Resources outside the folders: marks, adapters, svalka.py res / sim."""
import json
import os
import re
import shutil

from .common import IS_MAC, iso, opt, run, safe_id, tree_size
from .sessions import manifest_resources, manifests, parse_session, save_manifest, session_manifest


# Artifacts that can't live in a folder (simulators, containers, processes, branches, cloud
# things) are recorded in the session manifest under "resources" and carry a mark that
# proves Svalka made them. Kinds with an adapter below are verified and cleaned up
# automatically; every other kind is only reported, with the cleanup hint the agent wrote.
# How to add an adapter: docs/RESOURCE-KINDS.md in the Svalka repository.

RES_PREFIX = "svalka-"


RES_LIFETIMES = ("tmp", "work", "keep")


def slug(s, n=24):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")[:n] or "x"


def res_name(agent, sid, purpose):
    """The mark for systems that only have names: svalka-<agent>-<sid8>-<purpose>."""
    return f"{RES_PREFIX}{slug(agent, 12)}-{safe_id(sid)[:8].lower()}-{slug(purpose)}"


def parse_res_name(name):
    m = re.match(r"^svalka-([a-z0-9]+)-([a-z0-9_]{1,8})-", str(name or ""))
    return (m.group(1), m.group(2)) if m else (None, None)


class SimctlAdapter:
    """iOS / watchOS / tvOS / visionOS simulators (macOS, Xcode). Exact and deterministic:
    a simulator is touched only if its UDID is recorded and its name still carries the mark."""
    kind = "simctl"

    def available(self):
        return IS_MAC and bool(shutil.which("xcrun"))

    def devices(self):
        code, out = run(["xcrun", "simctl", "list", "devices", "-j"], timeout=30)
        if code != 0:
            return None
        devs = {}
        for runtime, items in json.loads(out).get("devices", {}).items():
            for d in items:
                devs[d["udid"]] = dict(d, runtime=runtime)
        return devs

    def status(self, r, devs=None):
        devs = self.devices() if devs is None else devs
        if devs is None:
            return "unknown"
        d = devs.get(r.get("id"))
        if not d:
            return "gone"
        if d.get("name") != r.get("name") or not d.get("name", "").startswith(RES_PREFIX):
            return "mismatch"                 # renamed or reused: never touch it
        return "alive"

    def size(self, r, devs=None):
        devs = self.devices() if devs is None else devs
        d = (devs or {}).get(r.get("id")) or {}
        p = d.get("dataPath")
        p = os.path.dirname(p) if p and os.path.basename(p) == "data" else p
        return tree_size(p)[0] if p and os.path.isdir(p) else 0

    def delete(self, r):
        run(["xcrun", "simctl", "shutdown", r["id"]], timeout=60)
        code, _ = run(["xcrun", "simctl", "delete", r["id"]], timeout=120)
        return code == 0

    snapshot = devices

    def marked(self, devs=None):
        devs = self.devices() if devs is None else devs
        return [{"kind": self.kind, "id": u, "name": d["name"]}
                for u, d in (devs or {}).items() if d.get("name", "").startswith(RES_PREFIX)]

    def create(self, name, device_type, runtime=None):
        cmd = ["xcrun", "simctl", "create", name, device_type] + ([runtime] if runtime else [])
        code, out = run(cmd, timeout=120)
        return out.strip() if code == 0 and out.strip() else None


ADAPTERS = {a.kind: a for a in (SimctlAdapter(),)}


def record_resource(agent, sid, res):
    d, m = session_manifest(agent, sid)
    if m is None:
        raise SystemExit(f"can't read the manifest in {d}")
    lst = [r for r in manifest_resources(m) if r.get("id") != res["id"] or r.get("kind") != res["kind"]]
    res.setdefault("created", iso())
    lst.append(res)
    m["resources"] = lst
    save_manifest(d, m)
    return d


def cmd_res(args):
    sub = args[0] if args else "ls"
    rest = args[1:]
    if sub == "add":
        agent, sid = parse_session(opt(rest, "--session"))
        kind, rid = opt(rest, "--kind"), opt(rest, "--id")
        if not kind or not rid:
            raise SystemExit("usage: svalka.py res add --session A/ID --kind K --id ID [--name N] "
                             "[--lifetime tmp|work|keep] [--note TEXT] [--cleanup CMD]")
        lifetime = opt(rest, "--lifetime", "work")
        if lifetime not in RES_LIFETIMES:
            raise SystemExit("--lifetime must be tmp, work or keep")
        res = {"kind": kind, "id": rid, "lifetime": lifetime}
        for k in ("name", "note", "cleanup"):
            if opt(rest, "--" + k):
                res[k] = opt(rest, "--" + k)
        d = record_resource(agent, sid, res)
        print(f"recorded {kind} {rid} in {os.path.join(d, 'manifest.json')}")
        return 0
    if sub == "name":
        agent, sid = parse_session(opt(rest, "--session"))
        print(res_name(agent, sid, opt(rest, "--purpose", "res")))
        return 0
    if sub == "rm":
        agent, sid = parse_session(opt(rest, "--session"))
        rid = opt(rest, "--id")
        d, m = session_manifest(agent, sid, create=False)
        for r in manifest_resources(m or {}):
            if r.get("id") == rid and not r.get("removed"):
                a = ADAPTERS.get(r.get("kind"))
                if a and a.available():
                    st = a.status(r)
                    if st == "alive" and not a.delete(r):
                        raise SystemExit(f"could not delete {r['kind']} {rid}")
                    if st == "mismatch":
                        raise SystemExit(f"{r['kind']} {rid} no longer carries the Svalka mark; not touching it")
                r["removed"] = iso()
                save_manifest(d, m)
                print(f"removed {r.get('kind')} {rid}")
                return 0
        raise SystemExit(f"no live resource {rid} in that session")
    # ls
    show_all = "--all" in rest
    cache = {}
    for d, m in manifests():
        for r in manifest_resources(m):
            if r.get("removed") and not show_all:
                continue
            a = ADAPTERS.get(r.get("kind"))
            if r.get("removed"):
                st = "removed"
            elif a and a.available():
                if a.kind not in cache:
                    cache[a.kind] = a.snapshot()
                st = a.status(r, cache[a.kind])
            else:
                st = "manual"
            dead = " [session cleaned]" if m.get("state") == "dead" else ""
            print(f"{r.get('kind'):10} {st:14} {r.get('lifetime', '?'):5} {r.get('name') or r.get('id')}"
                  f"  ({m.get('agent')}/{str(m.get('session_id'))[:8]}{dead})"
                  + (f"\n    {r['note']}" if r.get("note") else "")
                  + (f"\n    cleanup: {r['cleanup']}" if r.get("cleanup") and st not in ("removed", "gone") else ""))
    return 0


def cmd_sim(args):
    """svalka.py sim create --session A/ID --type "iPhone 17" [--runtime ID] [--purpose P] [--lifetime L]"""
    if not args or args[0] != "create":
        print(cmd_sim.__doc__)
        return 2
    rest = args[1:]
    a = ADAPTERS["simctl"]
    if not a.available():
        raise SystemExit("simctl is only available on macOS with Xcode")
    agent, sid = parse_session(opt(rest, "--session"))
    devtype = opt(rest, "--type")
    if not devtype:
        raise SystemExit("--type is required, e.g. \"iPhone 17\" (xcrun simctl list devicetypes)")
    purpose = opt(rest, "--purpose", devtype)
    lifetime = opt(rest, "--lifetime", "work")
    name = res_name(agent, sid, purpose)
    udid = a.create(name, devtype, opt(rest, "--runtime"))
    if not udid:
        raise SystemExit("xcrun simctl create failed")
    record_resource(agent, sid, {"kind": "simctl", "id": udid, "name": name, "lifetime": lifetime,
                                 "note": opt(rest, "--note", f"{devtype} simulator")})
    print(udid)
    return 0
