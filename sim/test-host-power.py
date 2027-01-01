"""Exercise the installed reboot and shutdown actions over an inert transport."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ANSIBLE = Path(__file__).resolve().parents[1] / "ansible"

# No shell, network or module execution. Ansible pipelines setup, find and
# command; the power actions issue their remaining requests directly.
TRANSPORT = r'''
import json
import os
import shlex
from pathlib import Path
from ansible.errors import AnsibleConnectionFailure
from ansible.plugins.connection import ConnectionBase

class Connection(ConnectionBase):
    transport = "fixture"
    has_pipelining = True

    def is_pipelining_enabled(self, wrap_async=False):
        return True

    def _connect(self):
        return self

    def close(self):
        pass

    def reset(self):
        pass

    def put_file(self, *args):
        raise AssertionError("unexpected transfer")

    fetch_file = put_file

    def exec_command(self, cmd, in_data=None, sudoable=True):
        host = self._play_context.remote_addr
        fault = os.environ["FAULT"]
        alpine = host == "two"
        root = Path(os.environ["FIXTURE"])
        sent = root / host

        def log(event):
            with (root / "calls").open("a") as out:
                print(host, event, file=out)

        def reply(**data):
            return 0, json.dumps(data).encode(), b""

        if in_data:
            if b"os-release" in in_data:
                log("identity")
                if fault == "offline" and alpine:
                    raise AnsibleConnectionFailure("fixture offline")
                if (fault == "wrong" and alpine) or (fault == "swapped" and sent.exists()):
                    host = "other"
                platform = "alpine\nopenrc" if alpine else "opensuse-leap\nsystemd"
                if fault == "platform" and alpine:
                    platform = "alpine\nsystemd"
                return reply(rc=0, stdout=host + "\n" + platform, stderr="")
            if b"gather_subset" in in_data:
                return reply(ansible_facts=dict(ansible_distribution="Alpine" if alpine else "openSUSE Leap",
                                                ansible_distribution_version="3", ansible_os_family="Linux"))
            if b"patterns" in in_data:
                for name in ("poweroff", "reboot", "shutdown"):
                    if ('"' + name + '"').encode() in in_data:
                        log("find " + name)
                        return reply(files=[dict(path="/sbin/" + name)])
            raise AssertionError("unexpected module")
        if "/root/infra-storage.pending" in cmd:
            assert not alpine
            assert "test -e /root/infra-storage.pending || test -L /root/infra-storage.pending" in cmd
            if fault.startswith("storage"):
                log("storage")
                count = (root / "calls").read_text().splitlines().count(host + " storage")
                if fault == f"storage-{host}-{count}":
                    return 1, b"", b"Incomplete storage transaction; inspect offline"
            return 0, b"", b""
        if "fixture-update" in cmd:
            log("update")
            return 0, b"", b""
        if "systemd-run --on-active" in cmd:
            log("snapshot reboot")
            return 0, b"", b""
        if "/proc/sys/kernel/random/boot_id" in cmd:
            boot = "new" if sent.exists() and fault != "stale" else "old"
            if sent.exists() and fault == "slow" and not (root / "retry").exists():
                (root / "retry").touch()
                boot = "old"
            log(boot)
            return 0, boot.encode(), b""
        if "hostname -s" in cmd or "systemctl is-system-running" in cmd:
            log("connected")
            return 0, host.encode(), b""
        if "/sbin/" in cmd:
            log("attempt " + shlex.split(cmd)[-1].strip())
            if fault == "failed":
                return 1, b"", b"fixture refused"
            sent.touch()
            if fault == "drop":
                raise AnsibleConnectionFailure("lost during request")
            return 0, b"", b""
        raise AssertionError(cmd)
'''


class Power(unittest.TestCase):
    def play(self, operation, limit="one,two", *args, fault="", failure=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "fixture.py").write_text(TRANSPORT)
            (root / "calls").touch()
            inventory = root / "inventory"
            inventory.write_text("[fleet]\none\ntwo\nthree\n[leap]\none\nthree\n[control]\nlocalhost\n")
            play = ANSIBLE / f"playbooks/hosts/{operation}.yml"
            (root / "_storage-ready.yml").write_bytes(play.with_name("_storage-ready.yml").read_bytes())
            if operation == "snapshot":
                # Exercise the setup reboot boundary without waiting for a real connection.
                tasks = play.with_name("_leap-reboot.yml").read_text()
                start = tasks.index('- name: "If rebooting: read the boot')
                end = tasks.index('- name: "If rebooting: wait for it to answer')
                (root / "boundary.yml").write_text(tasks[start:end])
                play = root / "snapshot.yml"
                play.write_text("- hosts: leap\n  gather_facts: false\n  vars: {reboot_for: [snapshot]}\n"
                                "  tasks:\n    - ansible.builtin.import_tasks: boundary.yml\n")
            if operation == "update-leap" and fault != "storage-one-1":
                # Keep the pre-update and pre-reboot guards around a stub update.
                source = play.read_text()
                start = source.index("    - ansible.builtin.import_tasks: _storage-ready", source.index("Warn about update downtime"))
                update = source.index("    - name: Install the update recipes")
                restart = source.index("    - ansible.builtin.import_tasks: _storage-ready", update)
                end = source.index("    - name: Prove the ways in")
                play = root / "update.yml"
                play.write_text("- hosts: leap\n  gather_facts: false\n  tasks:\n" + source[start:update]
                                + "    - ansible.builtin.raw: fixture-update\n" + source[restart:end])
            if fault == "stale":
                # Bound the upstream action's real retry loop only in this fixture.
                (root / '_shared').symlink_to(ANSIBLE / 'playbooks/_shared')
                hosts = root / 'hosts'
                hosts.mkdir()
                for name in ('_power-targets.yml', '_identity.yml', '_storage-ready.yml'):
                    (hosts / name).write_bytes(play.with_name(name).read_bytes())
                source = play.read_text()
                self.assertIn("reboot_timeout: 900", source)
                play = hosts / play.name
                play.write_text(source.replace("reboot_timeout: 900", "reboot_timeout: 1"))
            command = ["ansible-playbook", "-i", str(inventory), str(play),
                       "-e", '{"ansible_connection":"fixture","ansible_become":false}', *args]
            if limit:
                command.extend(["--limit", limit])
            result = subprocess.run(command, cwd=ANSIBLE, stdin=subprocess.DEVNULL, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
                                    env=dict(os.environ, ANSIBLE_CONNECTION_PLUGINS=directory,
                                             FIXTURE=directory, FAULT=fault, ANSIBLE_CONFIG=str(ANSIBLE / "ansible.cfg")))
            if failure:
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(failure, result.stdout)
            else:
                self.assertEqual(result.returncode, 0, result.stdout)
            return (root / "calls").read_text().splitlines(), result.stdout

    def test_selection(self):
        for limit, hosts in ((None, ['one', 'two', 'three']), ('fleet', ['one', 'two', 'three']),
                             ('leap', ['one', 'three']), ('o*', ['one']), ('one,localhost', ['one'])):
            with self.subTest(limit=limit):
                calls, _ = self.play('shutdown', limit)
                self.assertEqual([row.split()[0] for row in calls if ' attempt ' in row], hosts)

    def test_preflight(self):
        for fault, reason in (("wrong", "Unexpected host identity"), ("platform", "Unexpected host identity"),
                              ("offline", "fixture offline")):
            calls, _ = self.play("reboot", fault=fault, failure=reason)
            self.assertCountEqual(calls, ["one identity", "two identity"])

    def test_missing_preflight(self):
        calls, _ = self.play("shutdown", "fleet", "--skip-tags", "always", failure="host_identity")
        self.assertFalse(calls)

    def test_storage_marker(self):
        # Run only the read-only probe against a disposable stand-in for /root.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            guard = (ANSIBLE / "playbooks/hosts/_storage-ready.yml").read_text()
            (root / "guard.yml").write_text(guard.replace("/root", directory))
            play = root / "probe.yml"
            play.write_text("- hosts: localhost\n  gather_facts: false\n  tasks:\n"
                            "    - ansible.builtin.import_tasks: guard.yml\n")
            marker = root / "infra-storage.pending"
            for kind in ("absent", "directory", "dangling"):
                if kind == "directory":
                    marker.mkdir()
                elif kind == "dangling":
                    marker.rmdir()
                    marker.symlink_to(root / "missing")
                result = subprocess.run(
                    ["ansible-playbook", "-i", "localhost,", "-c", "local", "--check",
                     "-e", '{"ansible_become":false}', str(play)], cwd=root,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=45)
                if kind == "absent":
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertIn("changed=0", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn("Incomplete storage transaction; inspect offline", result.stdout)

    def test_storage_preflight(self):
        for op in ("reboot", "shutdown"):
            for args in ((), ("--check",)):
                calls, _ = self.play(op, "one,two,three", *args, fault="storage-three-1",
                                     failure="Incomplete storage transaction")
                self.assertCountEqual(calls, ["one identity", "two identity", "three identity",
                                              "one storage", "three storage"])
            calls, _ = self.play(op, fault="storage-one-2", failure="Incomplete storage transaction")
            self.assertCountEqual(calls, ["one identity", "two identity", "one storage", "one storage"])

    def test_maintenance_boundaries(self):
        for args in ((), ("--check",)):
            calls, _ = self.play("update-leap", "one", *args, fault="storage-one-1",
                                 failure="Incomplete storage transaction")
            self.assertEqual(calls, ["one storage"])
        calls, _ = self.play("update-leap", "one", fault="storage-one-2", failure="Incomplete storage transaction")
        self.assertEqual(calls, ["one storage", "one update", "one storage"])
        calls, _ = self.play("update-leap", "one", fault="storage-clear")
        self.assertEqual(calls[:4], ["one storage", "one update", "one storage", "one old"])
        self.assertEqual(calls[-2:], ["one new", "one connected"])
        calls, _ = self.play("snapshot", "one", fault="storage-one-1", failure="Incomplete storage transaction")
        self.assertEqual(calls, ["one old", "one storage"])
        calls, _ = self.play("snapshot", "one", fault="storage-clear")
        self.assertEqual(calls, ["one old", "one storage", "one snapshot reboot"])

    def test_preview(self):
        for op in ("reboot", "shutdown"):
            calls, output = self.play(op, "one,two", "--check", "--diff")
            self.assertCountEqual(calls, ["one identity", "two identity"] +
                                  (["one find shutdown", "two find poweroff"] if op == "shutdown" else []))
            self.assertEqual(output.count("changed=1"), 2)

    def test_reboot(self):
        calls, _ = self.play("reboot", fault="slow")
        self.assertCountEqual(calls[:2], ["one identity", "two identity"])
        self.assertEqual(calls[2:4], ["one old", "one find shutdown"])
        self.assertIn("one attempt /sbin/shutdown -r 0", calls[4])
        self.assertEqual(calls[5:], ["one old", "one new", "one connected", "one identity", "two old",
                                     "two find reboot", "two attempt /sbin/reboot", "two new",
                                     "two connected", "two identity"])

    def test_stale_boot_stops(self):
        calls, _ = self.play("reboot", fault="stale", failure="Timed out waiting for last boot time check")
        self.assertEqual(calls[2], "one old")
        self.assertIn("one attempt /sbin/shutdown -r 0", calls[4])
        self.assertEqual(set(calls[5:]), {"one old"})
        self.assertEqual([row for row in calls if row.startswith("two ")], ["two identity"])

    def test_failure_stops(self):
        for op, fault in (("reboot", "failed"), ("shutdown", "failed"), ("reboot", "swapped")):
            calls, _ = self.play(op, fault=fault, failure="Unexpected host identity" if fault == "swapped"
                                 else "fixture refused")
            self.assertTrue(any(row.startswith("one attempt") for row in calls))
            self.assertEqual([row for row in calls if row.startswith("two ")], ["two identity"])

    def test_shutdown(self):
        calls, output = self.play("shutdown")
        self.assertCountEqual(calls[:2], ["one identity", "two identity"])
        self.assertEqual(calls[2], "one find shutdown")
        self.assertIn("one attempt /sbin/shutdown -h 0", calls[3])
        self.assertEqual(calls[4:], ["two find poweroff", "two attempt /sbin/poweroff"])
        self.assertIn("does not prove power-off", output)
        calls, output = self.play("shutdown", "two", fault="drop")
        self.assertEqual(calls[-1], "two attempt /sbin/poweroff")
        self.assertIn("does not prove power-off", output)


if __name__ == "__main__":
    unittest.main()
