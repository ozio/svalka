#!/usr/bin/env python3
"""Svalka SessionStart hook — macOS, Linux, Windows. Python 3.8+, stdlib only.

Usage: <python> svalka-hook.py <agent>     (the hook's JSON payload on stdin)

Tells the agent its session folder and the state of the disks. Creates nothing:
session folders are created lazily by the agent on first write. If the session
folder already exists (resume), bumps manifest.json's last_active.
Never fails the host session: on any error it prints nothing and exits 0.
"""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys

GIB = 1024 ** 3
IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


# ---------------------------------------------------------------- volumes.toml

def load_toml(path):
    with open(path, "rb") as f:
        data = f.read()
    try:
        import tomllib  # 3.11+
        return tomllib.loads(data.decode("utf-8"))
    except ImportError:
        return _mini_toml(data.decode("utf-8"))


def _mini_toml(text):
    """Just enough TOML for volumes.toml: [[volume]] tables of strings / string arrays."""
    vols, cur, buf = [], None, ""
    for raw in text.splitlines():
        line = buf + raw
        stripped = re.sub(r'\s+#[^"\']*$', "", line).strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.count("[") > stripped.count("]") and "=" in stripped:
            buf = stripped + " "          # multi-line array
            continue
        buf = ""
        if stripped == "[[volume]]":
            cur = {}
            vols.append(cur)
            continue
        m = re.match(r'([A-Za-z0-9_]+)\s*=\s*(.+)$', stripped)
        if not m or cur is None:
            continue
        key, val = m.group(1), m.group(2).strip()
        strings = re.findall(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'', val)
        items = [a.replace('\\"', '"').replace("\\\\", "\\") if a else b for a, b in strings]
        cur[key] = items if val.startswith("[") else (items[0] if items else val)
    return {"volume": vols}


# ---------------------------------------------------------------- mounts per OS

def run(cmd, timeout=3):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout,
                              text=True, errors="replace").stdout
    except Exception:
        return ""


def mount_for_uuid(uuid):
    """Current mount point of the volume with this UUID/GUID, or None."""
    if not uuid:
        return None
    if IS_MAC:
        import plistlib
        try:
            out = subprocess.run(["diskutil", "info", "-plist", uuid],
                                 capture_output=True, timeout=3).stdout
            return plistlib.loads(out).get("MountPoint") or None
        except Exception:
            return None
    if IS_WIN:
        # `mountvol` lists "\\?\Volume{GUID}\" followed by its mount paths.
        want = uuid.strip("{}").lower()
        cur = None
        for line in run(["mountvol"]).splitlines():
            line = line.strip()
            m = re.match(r'\\\\\?\\Volume\{([0-9a-fA-F-]+)\}\\', line)
            if m:
                cur = m.group(1).lower()
            elif cur == want and re.match(r'^[A-Za-z]:\\', line):
                return line
        return None
    # Linux: /dev/disk/by-uuid/<uuid> -> device -> mount point
    dev = os.path.realpath(os.path.join("/dev/disk/by-uuid", uuid))
    if os.path.exists(dev):
        for src, target in linux_mounts():
            if os.path.realpath(src) == dev:
                return target
    return None


def linux_mounts():
    out = []
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    target = parts[1].replace("\\040", " ")
                    out.append((parts[0], target))
    except OSError:
        pass
    return out


def other_mounts():
    """Mounted volumes other than the system one, as paths."""
    if IS_MAC:
        return [mp for mp in sorted(glob.glob("/Volumes/*"))
                if os.path.ismount(mp) and os.path.realpath(mp) != "/"]
    if IS_WIN:
        sysdrive = os.environ.get("SystemDrive", "C:").upper().rstrip("\\") + "\\"
        drives = getattr(os, "listdrives", None)
        letters = drives() if drives else [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                                            if os.path.exists(f"{c}:\\")]
        return [d for d in letters if d.upper() != sysdrive]
    skip = ("/proc", "/sys", "/dev", "/snap", "/var/lib", "/boot", "/efi")
    res = []
    for src, target in linux_mounts():
        if not src.startswith("/dev/") or src.startswith("/dev/loop"):
            continue
        if target == "/" or target.startswith(skip) or target in ("/home", "/var", "/usr", "/tmp"):
            continue
        if target.startswith("/run/") and not target.startswith("/run/media/"):
            continue
        res.append(target)
    return sorted(set(res))


# ---------------------------------------------------------------- main

def free_gib(path):
    try:
        return shutil.disk_usage(path).free / GIB
    except OSError:
        return None


def resolve_volume(v):
    root = os.path.expanduser(v.get("root", ""))
    parent = os.path.dirname(root.rstrip("/\\")) or root
    # An external disk's mount folder can outlive the disk (stale /Volumes/X): require a real mount.
    if root and os.path.isdir(parent) and (v.get("kind") != "external" or os.path.ismount(parent)):
        return root
    mp = mount_for_uuid(v.get("uuid"))
    return os.path.join(mp, ".agents-artifacts") if mp else None


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    agent = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        payload = {}
    sid = str(payload.get("session_id") or "").strip() if isinstance(payload, dict) else ""
    sid = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", sid)     # safe as a folder name everywhere

    root = os.path.expanduser(os.environ.get("AGENTS_ARTIFACTS") or "~/.agents-artifacts")
    now = datetime.datetime.now().astimezone()

    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as f:
            version = " v" + f.read().strip()
    except OSError:
        version = ""

    session_dir = None
    if sid:
        existing = sorted(glob.glob(os.path.join(root, agent, "sessions", "*_" + glob.escape(sid))))
        if existing:
            session_dir = existing[0]
            mf = os.path.join(session_dir, "manifest.json")
            if os.path.isfile(mf):
                data = read_json(mf)
                data["last_active"] = now.isoformat(timespec="seconds")
                tmp = mf + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, mf)
        else:
            session_dir = os.path.join(root, agent, "sessions", f"{now:%Y-%m-%d}_{sid}")

    lines = [f"Svalka{version} ({os.path.join(root, 'README.md')}):"]
    if session_dir:
        state = "exists" if os.path.isdir(session_dir) else "not created yet, create on first write"
        lines.append(f"- this session's folder: {session_dir} ({state})")
    else:
        lines.append("- session id unknown: use "
                     + os.path.join(root, agent, "sessions", "<today>_<HHMMSS>-<rand>"))

    try:
        vols = load_toml(os.path.join(root, "volumes.toml")).get("volume", [])
    except Exception:
        vols = []

    seen, disk_lines = set(), []
    for v in vols:
        vid, kind = v.get("id", "?"), v.get("kind", "?")
        vroot = resolve_volume(v)
        if not vroot:
            disk_lines.append(f"  - {vid} ({kind}): not mounted")
            continue
        base = os.path.dirname(vroot.rstrip("/\\")) or vroot
        seen.add(os.path.normcase(os.path.realpath(base)))
        fg = free_gib(base)
        free = f"{fg:.0f}G free" if fg is not None else "free space unknown"
        disk_lines.append(f"  - {vid} ({kind}): {vroot}, {free}")

    for mp in other_mounts():
        if os.path.normcase(os.path.realpath(mp)) in seen:
            continue
        try:
            usage = shutil.disk_usage(mp)
        except OSError:
            continue
        if usage.total >= GIB:
            disk_lines.append(f"  - unregistered: {mp}, {usage.free / GIB:.0f}G free")

    if disk_lines:
        lines.append("- disks:")
        lines.extend(disk_lines)

    sys.stdout.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart",
        "additionalContext": "\n".join(lines),
    }}) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
