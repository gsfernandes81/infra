"""Offline checks for three's proposed split mounts. No mount or policy changes."""

import ctypes as c
import errno
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIX = HERE / "three-layout"
LEAP = ROOT / "hosts/three/leap"
RECEIVER = ROOT / "ansible/roles/backup/files/receiver"
sys.path.insert(0, str(ROOT / "ansible/module_utils"))
import infra_fstab_crypttab as storage

PRIMARY = "/media/immich-backup"
CONTAINERS = ["/media/samba", "/media/syncthing"]
TABLE = (FIX / "fstab").read_text()
CRYPT = (LEAP / "system/crypttab").read_text()
ENCRYPTED = {PRIMARY: {"source": "/dev/mapper/WXB2D76N8PYJ", "mappers": ["WXB2D76N8PYJ"]}}


def unit(path):
    return subprocess.check_output(["systemd-escape", "-p", "--suffix=mount", path],
                                   text=True).strip()


def contexts(rules, paths):
    """Run libselinux's file backend with a private, empty base policy."""
    class Option(c.Structure):
        _fields_ = [("type", c.c_int), ("value", c.c_char_p)]

    lib = c.CDLL("libselinux.so.1", use_errno=True)
    lib.selabel_open.restype = c.c_void_p
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "file_contexts"
        base.touch()
        base.with_suffix(".local").write_text("\n".join(rules) + "\n")
        # SELABEL_CTX_FILE = 0, SELABEL_OPT_PATH = 3 (selinux/label.h).
        handle = c.c_void_p(lib.selabel_open(0, c.byref(Option(3, bytes(base))), 1))
        if not handle:
            raise OSError(c.get_errno(), "selabel_open")
        result = {}
        try:
            for path in paths:
                label = c.c_char_p()
                if lib.selabel_lookup_raw(handle, c.byref(label), path.encode(), 0):
                    if c.get_errno() != errno.ENOENT:
                        raise OSError(c.get_errno(), path)
                    result[path] = None
                else:
                    result[path] = label.value.decode().split(":")[2]
                    lib.freecon(label)
        finally:
            lib.selabel_close(handle)
        return result


class Layout(unittest.TestCase):
    def test_labels(self):
        snaps = PRIMARY + "/current/.snapshots"
        expected = {
            "/media/samba/share": "container_file_t",
            "/media/syncthing": "container_file_t",
            "/media/syncthing/config": "container_file_t",
            PRIMARY: "mnt_t",
            PRIMARY + "/last-pulled": "mnt_t",
            PRIMARY + "/state/pulled.new": "mnt_t",
            PRIMARY + "/current": "mnt_t",
            PRIMARY + "/current/pgdata/PG_VERSION": "mnt_t",
            PRIMARY + "/current/.snapshots-old": "mnt_t",
            snaps: "snapperd_data_t",
            snaps + "/30": "snapperd_data_t",
            snaps + "/30/info.xml": "snapperd_data_t",
            snaps + "/30/snapshot": None,
            snaps + "/30/snapshot/pgdata/PG_VERSION": None,
            "/media/immich-backup-old": None,
            "/media/backup": None,
        }
        rules = (FIX / "file_contexts.local").read_text().splitlines()
        for order in (rules, rules[::-1]):
            self.assertEqual(contexts(order, expected), expected)

        # Show the ordering hazard in the original broad pair of local rules.
        broad = [r"/media/(.*/)?\.snapshots(/.*)? system_u:object_r:snapperd_data_t:s0",
                 PRIMARY + "(/.*)? system_u:object_r:mnt_t:s0"]
        self.assertEqual(contexts(broad, [snaps])[snaps], "mnt_t")
        self.assertEqual(contexts(broad[::-1], [snaps])[snaps], "snapperd_data_t")

    def test_table_transition(self):
        old = (LEAP / "fstab.append").read_text()
        live = storage.plan("", CRYPT, old, CRYPT)[0]
        updated = storage.plan(live, CRYPT, TABLE, CRYPT)[0]
        storage.validate(CRYPT, updated, set(), ENCRYPTED)
        self.assertEqual(storage.plan(updated, CRYPT, TABLE, CRYPT)[0], updated)
        self.assertEqual(storage.plan(updated, CRYPT, old, CRYPT)[0], live)
        self.assertNotIn("context=", updated)
        self.assertEqual(TABLE.count("x-systemd.after="), 1)
        rows = {row.split()[1]: row for row in TABLE.splitlines()}
        self.assertEqual(set(rows), {PRIMARY, *CONTAINERS})
        for path, row in rows.items():
            self.assertEqual(row.split()[0], ENCRYPTED[PRIMARY]["source"])
            self.assertIn("subvol=" + Path(path).name, row.split()[3].split(","))
            for bad in ("auto", "noauto,x-systemd.automount", "noauto,x-systemd.wanted-by=local-fs.target"):
                with self.subTest(path=path, bad=bad), self.assertRaisesRegex(
                        ValueError, "encryption requires|mount activation"):
                    storage.validate(CRYPT, TABLE.replace(row, row.replace("noauto", bad)), set(), ENCRYPTED)

    def test_units(self):
        primary = unit(PRIMARY)
        wants = (FIX / "primary.conf").read_text()
        self.assertEqual(wants.splitlines()[0], "[Unit]")
        self.assertCountEqual(wants.split("Wants=", 1)[1].split(),
                              [*map(unit, CONTAINERS), "docker.service",
                               "backup-pull.timer", "backup-scrub.timer"])
        follower = (FIX / "follow-backup.conf").read_text()
        docker = (FIX / "docker.conf").read_text()
        for text, mounts in ((follower, [PRIMARY]), (docker, CONTAINERS)):
            for key in ("After", "PartOf", "ConditionPathIsMountPoint"):
                values = [value for line in text.splitlines() if line.startswith(key + "=")
                          for value in line.split("=", 1)[1].split()]
                self.assertCountEqual(values, mounts if key.startswith("Condition") else list(map(unit, mounts)))
            self.assertNotRegex(text, r"(?m)^(Wants|Requires.*|BindsTo)=")

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            def dropin(name, text):
                d = folder / (name + ".d")
                d.mkdir()
                (d / "fixture.conf").write_text(text)

            # Model generator output. systemd-fstab-generator skips block devices
            # in this container. Verify unit ordering with inert service bodies.
            for row in TABLE.splitlines():
                source, path, fs, options, *_ = row.split()
                mount = unit(path)
                (folder / mount).write_text(f"[Mount]\nWhat={source}\nWhere={path}\n"
                                            f"Type={fs}\nOptions={options}\n")
                dropin(mount, wants if path == PRIMARY else follower)
            for timer in ("backup-pull.timer", "backup-scrub.timer"):
                text = (RECEIVER / timer).read_text().replace("PartOf=media-backup.mount", "")
                (folder / timer).write_text(text)
                dropin(timer, follower)
            for service in ("docker", "backup-pull", "backup-scrub"):
                (folder / (service + ".service")).write_text("[Service]\nExecStart=/bin/true\n")
            dropin("docker.service", docker)

            def verify():
                return subprocess.run(["systemd-analyze", "verify", "--man=no", "--generators=no",
                                       str(folder / primary)], text=True, capture_output=True,
                                      env=dict(os.environ, SYSTEMD_UNIT_PATH=tmp + ":", LC_ALL="C"))

            result = verify()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            # verify can exit zero after dropping jobs to break a cycle.
            (folder / "docker.service.d/fixture.conf").write_text(docker + f"Before={primary}\n")
            self.assertIn("ordering cycle", verify().stderr)


if __name__ == "__main__":
    unittest.main()
