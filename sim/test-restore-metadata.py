"""Exercise the fleet rsync modules locally with distinguishable synthetic labels."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
FILES = HERE.parent / "ansible/roles/backup/files"
LABEL = "user.test_label_"


def rehearse(test, root):
    shim = root / "xattr.so"
    subprocess.run(["cc", "-Wall", "-Wextra", "-shared", "-fPIC", "-o", shim,
                    HERE / "restore-xattr.c", "-ldl"], check=True)
    shell = root / "local-shell"
    shell.write_text('#!/bin/sh\nexec rsync --server --daemon --config="$MODULE" .\n')
    shell.chmod(0o700)

    def transfer(module, path, remote, dest, *options, deny="", candidate=False):
        config = root / "rsyncd.conf"
        lines = (FILES / module).read_text().splitlines()
        test.assertEqual(sum(line.startswith("path = ") for line in lines), 1)
        if candidate:
            # Filter the receiver's native attribute before fake-super decoding.
            lines.append("filter = -x security.selinux")
        config.write_text("".join(f"path = {path}\n" if line.startswith("path = ")
                                  else line + "\n" for line in lines))
        env = dict(os.environ, MODULE=str(config), LD_PRELOAD=str(shim),
                   DENY_LABEL_WRITE=deny, LC_ALL="C")
        return subprocess.run(["rsync", "-aHAX", "--numeric-ids", *options,
                               "-e", shell, f"fixture::{remote}", dest],
                              env=env, capture_output=True, text=True)

    src = root / "sender/1/snapshot"
    src.mkdir(parents=True)
    sample = src / "marker"
    sample.write_bytes(b"synthetic sample\n")
    os.setxattr(sample, LABEL, b"source")
    os.setxattr(sample, "user.control", b"ordinary")
    backup = root / "media/immich-backup"
    current = backup / "current"
    current.mkdir(parents=True)
    def pull():
        result = transfer("sender/rsyncd-backup.conf", root / "sender",
                          "snapshots/1/snapshot/", current, "--fake-super", "--munge-links",
                          "--delete", "--inplace", "--exclude=/.snapshots", "--filter=P /.snapshots")
        test.assertEqual(result.returncode, 0, result.stderr)

    pull()
    stored = current / "marker"
    encoded = "user.rsync.security.selinux"
    test.assertEqual(os.getxattr(stored, encoded), b"source")
    os.setxattr(stored, LABEL, b"receiver")
    # A plain copy stands in for a snapshot; check the next pull protects it.
    snapshot = current / ".snapshots/1/snapshot/marker"
    snapshot.parent.mkdir(parents=True)
    shutil.copy2(stored, snapshot)
    sample.write_bytes(b"next sender version\n")
    pull()
    test.assertEqual(stored.read_bytes(), sample.read_bytes())
    test.assertEqual(os.getxattr(stored, LABEL), b"receiver")
    test.assertEqual(os.getxattr(stored, encoded), b"source")
    test.assertEqual(snapshot.read_bytes(), b"synthetic sample\n")

    def restore(name, *, candidate=False, deny="", status=0):
        dest = root / name
        # --super selects rsync's privileged xattr handling without elevating uid.
        result = transfer("receiver/rsyncd-restore.conf", backup, "immich/current/.snapshots/1/snapshot/marker",
                          dest, "--super", deny=deny, candidate=candidate)
        test.assertEqual(result.returncode, status, result.stderr)
        if status:
            test.assertIn("security.selinux", result.stderr)
            test.assertIn("Permission denied", result.stderr)
        test.assertEqual(dest.read_bytes(), snapshot.read_bytes())
        test.assertEqual(os.getxattr(dest, "user.control"), b"ordinary")
        return dest

    restore("native-denied", deny="receiver", status=23)
    recovered = restore("filtered", candidate=True, deny="receiver")
    test.assertEqual(os.getxattr(recovered, LABEL), b"source")
    restore("source-denied", candidate=True, deny="source", status=23)

    # A legacy backup without a saved label can still produce a successful copy.
    os.removexattr(snapshot, encoded)
    test.assertEqual(os.getxattr(restore("legacy"), LABEL), b"receiver")
    test.assertNotIn(LABEL, os.listxattr(restore("legacy-filtered", candidate=True)))


class RestoreMetadata(unittest.TestCase):
    def test_label_provenance(self):
        self.assertNotEqual(os.geteuid(), 0, "run this fixture without privileges")
        with tempfile.TemporaryDirectory() as directory:
            rehearse(self, Path(directory))


if __name__ == "__main__":
    unittest.main()
