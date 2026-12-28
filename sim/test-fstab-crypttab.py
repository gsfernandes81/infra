"""Exercise native tables and the standalone recovery program without privilege."""

import os
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "ansible/module_utils"))
import infra_fstab_crypttab as storage

IMAGE = "# image\n/dev/root / btrfs defaults 0 0\n/dev/boot /boot/efi vfat defaults 0 0\n"
LOCAL = "# private-local\n/dev/local none swap defaults 0 0\n"
MAPPER = "disk-a LABEL=a none luks,noauto\n"
MOUNT = "/dev/mapper/disk-a /media/data btrfs noauto,nofail,x-systemd.after=systemd-cryptsetup@disk\\x2da.service 0 0\n"


def native(host):
    folder = REPO / "hosts" / host / "leap"
    crypt = folder / "system/crypttab"
    return (folder / "fstab.append").read_text(), crypt.read_text() if crypt.exists() else None


class Tables(unittest.TestCase):
    def test_adopt_and_repeat(self):
        for host in ("zero", "one", "three"):
            block, crypt = native(host)
            known = {line.split()[0][5:] for line in block.splitlines() if line.startswith("UUID=")}
            for fresh in (True, False):
                live = IMAGE + ("" if fresh else block) + LOCAL
                full, before, after = storage.plan(live, None if fresh else crypt, block, crypt)
                self.assertEqual(full, IMAGE + LOCAL + after)
                self.assertEqual(before, "" if fresh else block)
                self.assertNotIn("private-local", after)
                storage.validate(crypt or "", full, known, {})
                self.assertEqual(storage.plan(full, crypt, block, crypt), (full, after, after))

    def test_change_and_retire(self):
        full = storage.plan(IMAGE, None, MOUNT, MAPPER)[0] + LOCAL
        changed = MOUNT.replace("disk-a", "disk-b").replace("2da", "2db")
        crypt = MAPPER.replace("disk-a", "disk-b")
        updated = storage.plan(full, MAPPER, changed, crypt)[0]
        storage.validate(crypt, updated, set(), {})
        self.assertNotIn("disk-a", updated)
        retired = storage.plan(updated, crypt, "", "")[0]
        self.assertEqual(retired, IMAGE + storage.marker("", "") + storage.END + LOCAL)
        storage.validate("", retired, set(), {})

    def test_optional_local_fields(self):
        short = "/dev/root\t/ btrfs defaults\n/dev/boot /boot/efi vfat defaults 0\n"
        full = storage.plan(short, None, MOUNT, MAPPER)[0]
        self.assertTrue(full.startswith(short))
        storage.validate(MAPPER, full, set(), {})
        self.assertEqual(storage.plan(full, MAPPER, MOUNT, MAPPER)[0], full)
        for row in short.splitlines(keepends=True):
            with self.assertRaisesRegex(ValueError, "wrong field count"):
                storage.plan(IMAGE, None, row, None)

    def test_refuse_drift(self):
        full = storage.plan(IMAGE, None, MOUNT, MAPPER)[0]
        for live, current, reason in (
            (IMAGE, "unexpected", "unrecognised crypttab"),
            (IMAGE + MOUNT * 2, MAPPER, "ambiguous"),
            (IMAGE + MOUNT.replace(" ", "\t"), MAPPER, "altered"),
            (IMAGE + MOUNT.replace("/data", "//data/"), MAPPER, "altered"),
            (full.replace("noauto", "auto"), MAPPER, "changed locally"),
            (full, None, "changed locally"),
            (full, MAPPER + "# private\n", "changed locally"),
            (full + storage.END, MAPPER, "ambiguous"),
            (full.replace(storage.END, ""), MAPPER, "ambiguous"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                storage.plan(live, current, MOUNT, MAPPER)

    def test_invalid(self):
        storage.validate(MAPPER, MOUNT, set(), {})
        for crypt, mount, reason in (
            (MAPPER * 2, MOUNT, "duplicate mapper"),
            (MAPPER.replace("noauto", "auto"), MOUNT, "mapping requires"),
            (MAPPER, MOUNT * 2, "duplicate mount"),
            ("", LOCAL * 2, "duplicate mount or swap"),
            (MAPPER, MOUNT.replace("disk-a", "unknown"), "unknown mapper"),
            (MAPPER, MOUNT.replace("\\x2d", "-"), "cryptsetup dependency"),
            (MAPPER, MOUNT.replace("2da", "2db"), "cryptsetup dependency"),
            (MAPPER, MOUNT.replace("nofail", "fail"), "encryption requires"),
            (MAPPER, MOUNT.replace("nofail", "nofail,auto"), "encryption requires"),
            ("", "UUID=absent /data ext4 nofail 0 0\n", "unresolved automatic UUID"),
            ("", "FILL-FROM-disk /data ext4 defaults 0 0\n", "placeholder"),
            ("", "/dev/root / ext4\n", "field count"),
            ("", "/dev/root / ext4 defaults 0 bad\n", "pass number"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                storage.validate(crypt, mount, set(), {})

    def test_ambiguous_options(self):
        for option in (r"\141uto", r"a\165to", r"\146ail", r"x-systemd.\141utomount",
                       r"comment=x\054auto", r"comment=x\x2cauto", r"comment=x\,auto",
                       r"comment=x\000", r"comment=x\134054auto", "auto=yes", '"auto"', 'comment="a,auto,b"',
                       'comment="a,auto"', r"x-systemd.after=\163ystemd-cryptsetup@missing.service"):
            with self.subTest(table="fstab", option=option), self.assertRaisesRegex(ValueError, "ambiguous option"):
                storage.validate(MAPPER, f"/dev/mapper/disk-a /data btrfs noauto,nofail,{option} 0 0\n", set(), {})
            with self.subTest(table="crypttab", option=option), self.assertRaisesRegex(ValueError, "ambiguous option"):
                storage.validate(f"disk-a LABEL=a none luks,noauto,{option}\n", MOUNT, set(), {})
        with self.assertRaisesRegex(ValueError, "ambiguous option"):
            storage.validate(MAPPER, '/dev/mapper/disk-a /data btrfs comment="a,noauto,nofail,b"\n', set(), {})

    def test_native_option_values(self):
        crypt = MAPPER + "next LABEL=b none luks,noauto,x-systemd.after=systemd-cryptsetup@disk\\x2da.service\n"
        opts = r'subvol=/my\040files,context="system_u:object_r:container_file_t:s0:c1,c2"'
        block = MOUNT.replace("nofail,", f"nofail,{opts},")
        full = storage.plan(IMAGE, None, block, crypt)[0]
        storage.validate(crypt, full, set(), {})
        self.assertIn(block, full)

    def test_mapper_aliases(self):
        for source in ("/dev//mapper/disk-a", "/dev/./mapper/disk-a", r"/dev/\155apper/disk-a",
                       r"\057dev/mapper/disk\055a", "//dev/mapper/disk-a", r"/dev/\x6dapper/disk-a"):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, "encryption requires"):
                    storage.validate(MAPPER, f"{source} /data btrfs defaults\n", set(), {})
                with self.assertRaisesRegex(ValueError, "unknown mapper"):
                    storage.validate("", f"{source} /data btrfs noauto,nofail\n", set(), {})
                with self.assertRaisesRegex(ValueError, "cyclic"):
                    storage.validate(f"disk-a {source} none luks,noauto\n", "", set(), {})
                storage.validate(MAPPER, MOUNT.replace("/dev/mapper/disk-a", source), set(), {})

    def test_encrypted_source_aliases(self):
        primary = MOUNT.replace("/dev/mapper/disk-a", "UUID=abc")
        for source in (r"/dev//disk/./by-uuid/ABC", r"/dev/disk/by-\165uid/abc", r"UUID=\141bc"):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, "encryption requires"):
                    storage.validate(MAPPER, primary + f"{source} /other btrfs defaults\n", {"abc"}, {})
                with self.assertRaisesRegex(ValueError, "duplicate encrypted device"):
                    storage.validate(f"a UUID=abc none noauto\nb {source} none noauto\n", "", set(), {})
        with self.assertRaisesRegex(ValueError, "duplicate encrypted device"):
            storage.validate(MAPPER + "b /dev/disk/by-label/a none noauto\n", "", set(), {})
        self.assertEqual(storage.source_key(r"LABEL=my\040disk"), storage.source_key(r"/dev/disk/by-label/my\x20disk"))
        for source in (r"/dev/other/../mapper/disk-a", r"/dev/mapper/disk-a\000extra"):
            with self.assertRaisesRegex(ValueError, "ambiguous storage source"):
                storage.validate(MAPPER, f"{source} /data btrfs defaults\n", set(), {})
        local = r"/images/my\040disk /mnt/my\040disk ext4 loop" + "\n"
        full = storage.plan(local, None, MOUNT, MAPPER)[0]
        storage.validate(MAPPER, full, set(), {})
        self.assertTrue(full.startswith(local))

    def test_encrypted_boot_targets(self):
        for option in ("x-systemd.wanted-by=local-fs.target", "x-systemd.required-by=multi-user.target",
                       "x-systemd.wanted-by=media-immich.mount", "x-systemd.wanted-by",
                       "X-systemd.wanted-by=multi-user.target", "x-systemd.required_by=multi-user.target",
                       'comment="a,x-systemd.wanted-by=local-fs.target,b"'):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "activation|ambiguous option"):
                storage.validate(MAPPER, MOUNT.replace("nofail,", f"nofail,{option},"), set(), {})
        local = "/dev/local /data ext4 x-systemd.wanted-by=local-fs.target 0 0\n"
        storage.validate(MAPPER, MOUNT + local, set(), {})
        with self.assertRaisesRegex(ValueError, "mapping activation"):
            storage.validate(MAPPER.replace("noauto", "noauto,x-systemd.required-by=multi-user.target"),
                             MOUNT, set(), {})

    def test_legacy_automount(self):
        alias = "comment=systemd.automount"
        for host, targets in (("three", ["/media/backup"]), ("zero", ["/media/immich", "/media/syncthing", "/mnt"])):
            block, crypt = native(host)
            rows = block.splitlines(keepends=True)
            known = {row.split()[0][5:] for row in rows if row.startswith("UUID=")}
            storage.validate(crypt, block, known, {})
            for target in targets:
                row = next(line for line in rows if line.split()[1] == target)
                for option in (alias, alias + ",ro", alias + "=yes", alias + "=", 'comment="systemd.automount"',
                               r"comment=systemd.\141utomount", r"comment=\x73ystemd.automount",
                               'context="a,comment=systemd.automount,b"', r"comment=a\054comment=systemd.automount",
                               "x-systemd.automount"):
                    changed = block.replace(row, row.replace(" 0 0", f",{option} 0 0"))
                    with self.subTest(host=host, target=target, option=option), self.assertRaisesRegex(
                            ValueError, "encryption requires|ambiguous option"):
                        storage.validate(crypt, changed, known, {})
                for option in ("comment=systemd.automounter", "comment=other", r"comment=my\040disk"):
                    changed = block.replace(row, row.replace("nofail,", f"nofail,{option},"))
                    storage.validate(crypt, changed, known, {})
        storage.validate("", f"/dev/local /data ext4 noauto,{alias}\n", set(), {})

    def test_array_activation(self):
        block, crypt = native("zero")
        rows = block.splitlines(keepends=True)
        source = rows[0].split()[0]
        expected = {"/media/immich": {"source": source, "mappers": ["WXB2D76H9RCN", "WX12D96442JJ"]}}
        known = {row.split()[0][5:] for row in rows[3:]}
        wanted = "x-systemd.wanted-by=media-immich.mount"
        requires = "x-systemd.requires-mounts-for=/media/immich"
        boot = "x-systemd.required-by=multi-user.target"
        storage.validate(crypt, block, known, expected)
        storage.validate(crypt, block.replace(requires + "," + wanted, wanted + "," + requires), known, expected)
        storage.validate(crypt, block.replace(rows[1], ""), known, expected)
        for change in ("x-systemd.wanted-by=multi-user.target", boot, wanted + "," + boot,
                       boot + "," + wanted, wanted + "," + wanted, wanted + "," + requires,
                       "x-systemd.required-by=media-immich.mount", 'x-systemd.wanted-by="media-immich.mount"',
                       r"x-systemd.wanted-by=media\055immich.mount", r"x-systemd.\167anted-by=media-immich.mount"):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "activation|ambiguous option"):
                storage.validate(crypt, block.replace(wanted, change), known, expected)
        for change in (block.replace(wanted + ",", ""), block.replace(requires + ",", ""),
                       block.replace(requires, requires + "/other"),
                       block.replace("/media/syncthing", "/other"),
                       block.replace(rows[1], rows[1].replace(source, "UUID=other")),
                       block.replace(wanted + ",", "").replace(rows[2], rows[2].replace("nofail,", f"nofail,{wanted},")),
                       block.replace(rows[2], rows[2].replace("nofail,", f"nofail,{wanted},")),
                       block.replace(rows[0], rows[0].replace("nofail,", f"nofail,{boot},"))):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "activation"):
                storage.validate(crypt, change, known, expected)

    def test_array(self):
        block, crypt = native("zero")
        rows = block.splitlines()
        expected = {"/media/immich": {"source": rows[0].split()[0], "mappers": ["WXB2D76H9RCN", "WX12D96442JJ"]}}
        known = {row.split()[0][5:] for row in rows[3:]}
        storage.validate(crypt, block, known, expected)
        for index in (0, 1, 2):
            for option in ("noauto,", "nofail,"):
                bad = block.replace(rows[index], rows[index].replace(option, ""))
                with self.assertRaisesRegex(ValueError, "encryption requires"):
                    storage.validate(crypt, bad, known, expected)
        dep = "x-systemd.after=systemd-cryptsetup@WXB2D76H9RCN.service"
        with self.assertRaisesRegex(ValueError, "incomplete encrypted"):
            storage.validate(crypt, block.replace(dep + ",", ""), known, expected)
        with self.assertRaisesRegex(ValueError, "cryptsetup dependency"):
            storage.validate(crypt.replace(dep, dep.replace("9RCN", "9RCX")), block, known, expected)
        with self.assertRaisesRegex(ValueError, "cyclic"):
            storage.validate(crypt.replace(dep, dep.replace("WXB2D76H9RCN", "WX12D96442JJ")), block, known, expected)


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("etc", "root"):
            (self.root / name).mkdir(mode=0o700)
        self.tx = storage.Transaction(self.root)
        self.file = self.root / "etc/fstab"
        self.file.write_text(IMAGE + LOCAL)
        self.file.chmod(0o640)
        os.setxattr(self.file, "user.fixture", b"fixture")
        self.old = self.tx.snapshot()
        self.new = {
            "crypttab": {**self.old["fstab"], "text": MAPPER, "mode": 0o644, "attrs": {}},
            "fstab": {**self.old["fstab"], "text": IMAGE + MOUNT + LOCAL, "mode": 0o600},
        }
        self.cli = self.root / "recover.py"
        shutil.copy(storage.__file__, self.cli)

    def offline(self, *args, success=True):
        result = subprocess.run([sys.executable, "-I", self.cli, "--root", self.root, *args],
                                text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("private-local", result.stdout + result.stderr)
        return result.stdout

    def interrupt(self, after):
        replace = storage.replace

        def stop(path, state):
            replace(path, state)
            if path.name == after:
                raise KeyboardInterrupt

        with self.tx, patch.object(storage, "replace", stop), self.assertRaises(KeyboardInterrupt):
            self.tx.apply(self.old, self.new, lambda: None)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.tx.clear()
        self.assertEqual(stat.S_IMODE(self.tx.pending.stat().st_mode), 0o700)
        backup, = self.tx.pending.iterdir()
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)

    def test_interruptions(self):
        for name in storage.TABLES:
            self.interrupt(name)
            status = self.offline("inspect")
            self.assertIn("crypttab new", status)
            self.assertIn("fstab old" if name == "crypttab" else "fstab new", status)
            self.assertIn("Restored and verified", self.offline("restore"))
            self.assertEqual(self.tx.snapshot(), self.old)
            self.tx.clear()

    def test_postcheck_and_rollback_failure(self):
        def fail():
            raise OSError

        with self.tx, self.assertRaisesRegex(ValueError, "restored originals"):
            self.tx.apply(self.old, self.new, fail)
        self.assertEqual(self.tx.snapshot(), self.old)
        replace = storage.replace

        def broken(path, state):
            if state is None:
                raise OSError
            replace(path, state)

        with self.tx, patch.object(storage, "replace", broken), self.assertRaisesRegex(ValueError, "rollback incomplete"):
            self.tx.apply(self.old, self.new, fail)
        self.assertIn("fstab old", self.offline("inspect"))
        self.offline("restore")
        self.assertEqual(self.tx.snapshot(), self.old)

    def test_completed(self):
        with self.tx:
            backup = Path(self.tx.apply(self.old, self.new, lambda: None))
        self.assertEqual(self.tx.snapshot(), self.new)
        self.offline("restore", "--backup", backup.name)
        self.assertEqual(self.tx.snapshot(), self.old)
        self.offline("restore", "--backup", backup.name, success=False)

    def test_conflict_and_damage(self):
        self.interrupt("fstab")
        self.file.write_text("manual repair\n")
        self.offline("restore", success=False)
        self.assertEqual(self.file.read_text(), "manual repair\n")
        backup, = self.tx.pending.iterdir()
        backup.chmod(0o644)
        self.offline("inspect", success=False)
        backup.chmod(0o600)
        backup.write_text("{}")
        self.offline("inspect", success=False)
        self.assertTrue(self.tx.pending.exists())

    def test_lock_and_symlink(self):
        with self.tx, self.assertRaises(BlockingIOError), storage.Transaction(self.root):
            self.fail()
        (self.root / "etc/crypttab").symlink_to(self.file)
        with self.assertRaisesRegex(ValueError, "unsafe table"):
            self.tx.snapshot()

    def test_module(self):
        # Use the same module entry point with no controller Python packages.
        imports = {"ansible.module_utils.basic": SimpleNamespace(AnsibleModule=None),
                   "ansible.module_utils.infra_fstab_crypttab": storage}
        with patch.dict(sys.modules, imports):
            code = runpy.run_path(REPO / "ansible/library/fstab_crypttab.py")
        configure = code["configure"]
        code["desired"].__defaults__ = (os.getuid(), os.getgid())
        (self.root / "proc/self").mkdir(parents=True)
        mounts = self.root / "proc/self/mountinfo"
        mounts.write_text("1 2 3 4 5 6 - selinuxfs selinuxfs rw\n")
        block, crypt = native("three")
        params = {"fstab": block, "crypttab": crypt, "encrypted": {}}
        module = SimpleNamespace(params=params, check_mode=True, _diff=True, selinux_enabled=lambda: False)
        with self.assertRaisesRegex(ValueError, "SELinux is active"):
            configure(module, self.root)
        mounts.write_text("")
        params["crypttab"] = crypt.replace("0644", "0666")
        with self.assertRaisesRegex(ValueError, "unexpected tracked crypttab header"):
            configure(module, self.root)
        params["crypttab"] = crypt
        preview = configure(module, self.root)
        self.assertEqual(preview["tables"], ["crypttab", "fstab"])
        self.assertNotIn("private-local", str(preview))
        self.assertEqual(self.tx.snapshot(), self.old)
        self.assertFalse(list(self.tx.home.iterdir()))
        module.check_mode = False
        result = configure(module, self.root)
        self.assertEqual(preview["diff"], result["diff"])
        self.assertFalse(configure(module, self.root)["changed"])
        params["fstab"] = block.replace("WXB2D76N8PYJ", "disk\\x2da").replace("/mapper/disk\\x2da", "/mapper/disk-a")
        params["crypttab"] = crypt.replace("WXB2D76N8PYJ", "disk-a")
        self.assertEqual(configure(module, self.root)["tables"], ["crypttab", "fstab"])
        params["crypttab"] = "".join(line + "\n" for line in crypt.splitlines() if line.startswith("#"))
        params["fstab"] = "UUID=abc /media/disk btrfs nofail 0 0\n"
        with self.assertRaisesRegex(ValueError, "unresolved automatic UUID"):
            configure(module, self.root)
        (self.root / "sys/fs/btrfs/abc").mkdir(parents=True)
        self.assertTrue(configure(module, self.root)["changed"])
        self.assertNotIn("disk-a", self.file.read_text())
        self.assertNotIn("disk-a", (self.tx.etc / "crypttab").read_text())
        self.assertTrue(self.file.read_text().startswith(IMAGE + LOCAL))


if __name__ == "__main__":
    unittest.main()
