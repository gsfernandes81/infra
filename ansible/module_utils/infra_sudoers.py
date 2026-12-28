"""Check the active sudo policy without exposing validator output."""

import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys


VENDOR = Path("/usr/etc/sudoers")
VISUDO = "/usr/sbin/visudo"


def check(*args):
    return subprocess.run(args, capture_output=True, env=dict(os.environ, LC_ALL="C"))


def packaged_policy():
    # Leap 16.1 ships a read-only 0444 policy (bsc#1249447). Check the
    # installed RPM's file record as well as the actual inode and bytes.
    if 'ID="opensuse-leap"' not in Path("/etc/os-release").read_text().splitlines():
        return False
    meta = VENDOR.lstat()
    if (meta.st_mode, meta.st_uid, meta.st_gid, meta.st_nlink) != (stat.S_IFREG | 0o444, 0, 0, 1):
        return False
    digest = hashlib.sha256(VENDOR.read_bytes()).hexdigest()
    rpm = check("/usr/bin/rpm", "-q", "--dump", "sudo")
    if rpm.returncode or rpm.stderr:
        return False
    records = [line.split() for line in rpm.stdout.splitlines() if line.startswith(b"/usr/etc/sudoers ")]
    return len(records) == 1 and records[0][3:7] == [digest.encode(), b"0100444", b"root", b"root"]


def validate_sudoers_policy():
    result = check(VISUDO, "-c")
    if result.returncode == 0:
        return
    # Default-path visudo checks ownership and mode of every parsed include.
    # Explicit -f alone would silently drop those checks.
    if (result.returncode == 1
            and result.stderr == b"/usr/etc/sudoers: bad permissions, should be mode 0440\n"
            and packaged_policy()):
        explicit = check(VISUDO, "-cf", str(VENDOR))
        if (explicit.returncode == 0 and not explicit.stderr
                and explicit.stdout == b"/usr/etc/sudoers: parsed OK\n" + result.stdout):
            return
    raise ValueError("full sudo policy validation failed")


if __name__ == "__main__":
    try:
        validate_sudoers_policy()
    except (ValueError, OSError):
        sys.exit("Full sudo policy validation failed")
    print("Full sudo policy validated")
