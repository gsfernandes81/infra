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
        if "/proc/sys/kernel/random/boot_id" in cmd:
            boot = "new" if sent.exists() and fault != "stale" else "old"
            if sent.exists() and fault == "slow" and not (root / "retry").exists():
                (root / "retry").touch()
                boot = "old"
            log(boot)
            return 0, boot.encode(), b""
        if "hostname -s" in cmd:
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
            inventory.write_text("[fleet]\none\ntwo\n[leap]\none\n[control]\nlocalhost\n")
            play = ANSIBLE / f"playbooks/hosts/{operation}.yml"
            if fault == "stale":
                # Bound the upstream action's real retry loop only in this fixture.
                for name in ("_power-targets.yml", "_identity.yml"):
                    (root / name).write_bytes(play.with_name(name).read_bytes())
                source = play.read_text()
                self.assertIn("reboot_timeout: 900", source)
                play = root / play.name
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
        for limit in (None, "all", "fleet", "leap", "o*", "one,two,missing", "one,localhost", "one,one"):
            with self.subTest(limit=limit):
                calls, _ = self.play("shutdown", limit, failure="comma-separated fleet")
                self.assertFalse(calls)

    def test_preflight(self):
        for fault, reason in (("wrong", "Unexpected host identity"), ("platform", "Unexpected host identity"),
                              ("offline", "fixture offline")):
            calls, _ = self.play("reboot", fault=fault, failure=reason)
            self.assertCountEqual(calls, ["one identity", "two identity"])

    def test_missing_preflight(self):
        calls, _ = self.play("shutdown", "fleet", "--skip-tags", "always", failure="power_selection")
        self.assertFalse(calls)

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
