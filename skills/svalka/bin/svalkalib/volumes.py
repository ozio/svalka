"""Disks: volumes.toml, mount points, the roots that are mounted now."""
import glob
import os
import re
import shutil
import subprocess

from .common import GIB, IS_MAC, IS_WIN, ROOT_NAME, read_text, root_dir, run


def load_toml(path):
    text = read_text(path)
    try:
        import tomllib  # 3.11+
        return tomllib.loads(text)
    except ImportError:
        return _mini_toml(text)


def _mini_toml(text):
    """Just enough TOML for volumes.toml: [[volume]] tables of strings / string arrays."""
    vols, cur, buf = [], None, ""
    for raw in text.splitlines():
        line = buf + raw
        stripped = re.sub(r'\s+#[^"\']*$', "", line).strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.count("[") > stripped.count("]") and "=" in stripped:
            buf = stripped + " "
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


def volumes():
    try:
        return load_toml(os.path.join(root_dir(), "volumes.toml")).get("volume", [])
    except Exception:
        return []


def linux_mounts():
    out = []
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    out.append((parts[0], parts[1].replace("\\040", " ")))
    except OSError:
        pass
    return out


def mount_for_uuid(uuid):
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
        # accept a bare GUID, {GUID} or the full \\?\Volume{GUID}\ path
        g = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", uuid)
        want, cur = (g.group(0).lower() if g else uuid.strip("{}").lower()), None
        for line in run(["mountvol"])[1].splitlines():
            line = line.strip()
            m = re.match(r'\\\\\?\\Volume\{([0-9a-fA-F-]+)\}\\', line)
            if m:
                cur = m.group(1).lower()
            elif cur == want and re.match(r'^[A-Za-z]:\\', line):
                return line
        return None
    dev = os.path.realpath(os.path.join("/dev/disk/by-uuid", uuid))
    if os.path.exists(dev):
        for src, target in linux_mounts():
            if os.path.realpath(src) == dev:
                return target
    return None


def other_mounts():
    if IS_MAC:
        return [mp for mp in sorted(glob.glob("/Volumes/*"))
                if os.path.ismount(mp) and os.path.realpath(mp) != "/"]
    if IS_WIN:
        sysdrive = os.environ.get("SystemDrive", "C:").upper().rstrip("\\") + "\\"
        lister = getattr(os, "listdrives", None)
        letters = lister() if lister else [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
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


def resolve_volume(v):
    """Current root path of a registered volume, or None if it isn't mounted."""
    root = os.path.normpath(os.path.expanduser(v["root"])) if v.get("root") else ""
    parent = os.path.dirname(root.rstrip("/\\")) or root
    # An external disk's mount folder can outlive the disk (stale /Volumes/X): require a real mount.
    if root and os.path.isdir(parent) and (v.get("kind") != "external" or os.path.ismount(parent)):
        return root
    mp = mount_for_uuid(v.get("uuid"))
    return os.path.join(mp, os.path.basename(root.rstrip("/\\")) or ROOT_NAME) if mp else None


def mounted_roots():
    """[(id, kind, root, volume entry)] of mounted roots; the main root first."""
    main = root_dir()
    vols = volumes()
    main_v = next((v for v in vols if os.path.normcase(os.path.realpath(os.path.expanduser(v.get("root", "")))) ==
                   os.path.normcase(os.path.realpath(main))), {})
    res, seen = [("internal", "internal", main, main_v)], {os.path.normcase(os.path.realpath(main))}
    for v in vols:
        r = resolve_volume(v)
        if r and os.path.normcase(os.path.realpath(r)) not in seen:
            seen.add(os.path.normcase(os.path.realpath(r)))
            res.append((v.get("id", "?"), v.get("kind", "?"), r, v))
    return res


def free_gib(path):
    try:
        return shutil.disk_usage(path).free / GIB
    except OSError:
        return None
