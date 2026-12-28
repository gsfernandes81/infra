"""Exercise the real plays with local Git repositories and stub inventory."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PLAYS = Path(__file__).resolve().parents[1] / "ansible/playbooks"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


class Guide(unittest.TestCase):
    def test_public_plays_are_linked(self):
        guide = (PLAYS.parent / "README.md").read_text()
        for play in PLAYS.rglob("[!_]*.yml"):
            self.assertIn(f"](playbooks/{play.relative_to(PLAYS)})", guide, play.name)


class Unlock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        for folder in ("root", "etc", "mapper", "systemd/system", "playbooks/files"):
            (root / folder).mkdir(parents=True, mode=0o700)
        self.pending = root / "root/infra-storage.pending"
        self.opened = root / "mapper/disk"
        self.calls = root / "calls"
        self.calls.touch()
        (root / "mounts").touch()
        (root / "etc/crypttab").write_text("disk UUID=stub none luks,noauto\n")
        (root / "etc/fstab").write_text("/dev/mapper/disk /data btrfs noauto 0 0\n")
        # Use only synthetic paths and commands, even for helpers launched by the play.
        script = (PLAYS / "files/unlock-volumes.sh").read_text()
        for old, new in (("/root", "root"), ("/etc", "etc"), ("/dev/mapper", "mapper"),
                         ("/proc/self/mounts", "mounts"), ("/run/systemd", "systemd"),
                         ("/usr/lib/systemd/systemd-reply-password /lib/systemd/systemd-reply-password", "reply"),
                         ("systemctl", "ctl"), ("systemd-escape", "escape"), ("journalctl", "journal")):
            self.assertIn(old, script)
            script = script.replace(old, str(root / new))
        script = script.replace("os.geteuid() != 0", f"os.geteuid() != {os.geteuid()}")
        script = script.replace("home.st_uid != 0", f"home.st_uid != {os.geteuid()}")
        self.helper = root / "playbooks/files/unlock-volumes.sh"
        self.helper.write_text(script)
        for command in ("ctl", "escape", "reply", "journal"):
            stub = root / command
            stub.write_text(f"""#!/bin/sh
cd {root} || exit 1
case "${{0##*/}} $1" in
    'escape -p') echo data.mount ;;
    escape*) echo systemd-cryptsetup@disk.service ;;
    'ctl show')
        case $3 in
            After) echo systemd-cryptsetup@disk.service ;;
            LoadState) echo loaded ;;
            ActiveState) echo active ;;
        esac ;;
    'ctl reset-failed'|'ctl start')
        # The writer must still be excluded after the Python probe exits.
        {sys.executable} -I -c '
import fcntl, os
try:
    fcntl.flock(os.open("etc", os.O_DIRECTORY), fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit(0)
raise SystemExit(1)' </dev/null || exit 1
        echo "$*" >> calls
        if [ "$2" = data.mount ]; then
            echo '{root}/mapper/disk /data btrfs rw 0 0' > mounts
        elif [ "$1" = start ]; then
            touch mapper/disk
        fi
        if [ -f late ] && [ "$(cat late)" = "$1" ]; then
            ln -s missing root/infra-storage.pending
        fi ;;
    *) echo unexpected >> calls; exit 1 ;;
esac
""")
            stub.chmod(0o700)

    def play(self, *args, failure=False):
        inventory = self.root / "inventory"
        inventory.write_text(f"[fleet]\nalpha ansible_connection=local ansible_python_interpreter={sys.executable}\n")
        sentinel = "synthetic-unlock-input"
        result = subprocess.run(
            [sys.executable, "-I", Path(__file__).parent / "microos/host/play-prompts.py",
             "ansible-playbook", "-i", inventory, PLAYS / "storage/unlock.yml", "--limit", "alpha",
             "-e", json.dumps(dict(ansible_root=str(self.root), ansible_become=False)), *args],
            cwd=self.root, env=dict(os.environ, ANSIBLE_NOCOLOR="1", ANSIBLE_PIPELINING="1",
                                    SIM_ANSWERS=json.dumps({"/data on alpha": sentinel})),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        self.assertFalse(sentinel in result.stdout, "passphrase in play output")
        self.assertEqual(result.returncode != 0, failure, result.stdout)
        return result.stdout

    def test_preflight(self):
        self.pending.mkdir()
        out = self.play("--check")
        self.assertIn("DRY RUN: locked", out)
        self.assertNotIn("prompted:", out)
        out = self.play(failure=True)
        self.assertIn("Incomplete storage transaction; inspect offline", out)
        self.assertNotIn("prompted:", out)
        self.pending.rmdir()
        self.pending.symlink_to("missing")
        self.opened.touch()
        out = self.play(failure=True)
        self.assertIn("Incomplete storage transaction; inspect offline", out)
        self.assertNotIn("prompted:", out)
        self.assertEqual(self.calls.read_text(), "")

    def test_clear(self):
        out = self.play("-vvv")
        self.assertIn("prompted: /data on alpha", out)
        self.assertIn("unlocked, and mounted", out)
        self.assertTrue(self.opened.exists())
        self.assertIn("start data.mount", self.calls.read_text())
        self.calls.write_text("")
        (self.root / "mounts").write_text("")
        out = self.play()
        self.assertNotIn("prompted:", out)
        self.assertIn("was open; mounted", out)
        self.assertIn("start data.mount", self.calls.read_text())

    def test_late_marker(self):
        late = self.root / "late"
        late.write_text("reset-failed")
        out = self.play(failure=True)
        self.assertIn("prompted: /data on alpha", out)
        self.assertIn("storage busy, incomplete or unverifiable", out)
        self.assertEqual(self.calls.read_text(), "reset-failed systemd-cryptsetup@disk.service\n")
        self.assertFalse(self.opened.exists())
        self.pending.unlink()
        self.opened.touch()
        late.write_text("start")
        out = self.play(failure=True)
        self.assertIn("storage busy, incomplete or unverifiable", out)
        self.assertIn("start --no-block", self.calls.read_text())
        self.assertNotIn("start data.mount", self.calls.read_text())
        self.assertEqual((self.root / "mounts").read_text(), "")

    def test_helper_refuses_before_first_mutation(self):
        self.opened.touch()

        def refused(reason):
            for args in (("unlock", "disk"), ("mount", "/data", "disk")):
                result = subprocess.run(["sh", self.helper, *args], input="stub\n", text=True,
                                        capture_output=True, check=True)
                self.assertIn("result=failed\nreason=storage busy, incomplete or unverifiable", result.stdout)
                self.assertIn(reason, result.stderr)
                self.assertEqual(self.calls.read_text(), "")

        self.pending.mkdir()
        refused("Incomplete storage transaction")
        self.pending.rmdir()
        self.pending.symlink_to("missing")
        refused("Incomplete storage transaction")
        self.pending.unlink()
        self.pending.parent.chmod(0o777)
        refused("Cannot verify storage recovery directory")
        self.pending.parent.chmod(0o700)
        fd = os.open(self.root / "etc", os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        refused("Storage transaction in progress")


class Safety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.control = self.root / "control"
        self.control.mkdir()
        git(self.control, "init", "-q", "-b", "main")
        git(self.control, "config", "user.name", "Sim")
        git(self.control, "config", "user.email", "sim@example.invalid")
        git(self.control, "commit", "--allow-empty", "-qm", "controller")
        self.inventory = self.root / "inventory"
        lines = ["[fleet]"]
        for host in ("alpha", "beta"):
            lines.append(f"{host} ansible_connection=local ansible_python_interpreter={sys.executable}")
        self.inventory.write_text("\n".join(lines) + "\n")
        self.beta = self.root / "beta"
        git(self.root, "clone", "-q", str(self.control), "beta")

    def play(self, *args, name, failure=None):
        variables = dict(control_checkout=str(self.control), ansible_become=False)
        result = subprocess.run(
            ["ansible-playbook", "-i", self.inventory, PLAYS / name, "-e", json.dumps(variables), *args],
            cwd=self.root, env=dict(os.environ, ANSIBLE_NOCOLOR="1", ANSIBLE_PIPELINING="1",
                                    ANSIBLE_LIBRARY=str(PLAYS.parent / "library"),
                                    ANSIBLE_ROLES_PATH=str(PLAYS.parent / "roles")),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        if failure:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(failure, result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def test_fleet_scope(self):
        self.play("-e", "target=alpha", name="storage/unlock.yml", failure="Use --limit")

    def test_standalone_source_check(self):
        pins = self.root / "pins"
        source = pins / "beta/SOURCE"
        source.parent.mkdir(parents=True)
        url = "https://example.invalid/beta"
        git(self.beta, "remote", "set-url", "origin", url)
        source.write_text(f"{url} {git(self.beta, 'rev-parse', 'HEAD')}\n")

        def check(status, expected):
            result = subprocess.run([PLAYS.parents[1] / "bin/check-sources", pins, self.root],
                                    cwd=self.root, capture_output=True, text=True)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertIn(expected, result.stdout)
            self.assertNotIn("sentinel", result.stdout + result.stderr)

        check(0, "beta: ok")
        (self.beta / "edit").touch()
        check(1, "DIRTY")
        (self.beta / "edit").unlink()
        git(self.beta, "remote", "set-url", "origin", url + "/sentinel")
        check(1, "mismatched origin")
        git(self.beta, "remote", "set-url", "origin", url)
        source.write_text(f"{url} deadbeef\n")
        check(1, "DRIFT")
        source.write_text(f"{url} malformed\n")
        check(1, "MALFORMED")
        source.write_text(f"{url}\n")
        check(0, "registry-deployed")
        source.rename(pins / "beta/disabled")
        check(1, "no SOURCE files")
        source.write_text(f"{url} deadbeef\n")
        source.parent.rename(pins / "missing")
        check(1, "no git checkout")

    def test_inventory_preview(self):
        # Stop before data collection; only the controller Git checks are under test.
        source = (PLAYS / "hosts/inventory.yml").read_text()
        preflight, marker, _ = source.partition("    - name: Read the listening TCP sockets")
        self.assertTrue(marker)
        stub = self.root / "inventory.yml"
        stub.write_text(preflight.replace("gather_facts: true", "gather_facts: false"))
        git(self.control, "remote", "add", "origin", str(self.beta))
        self.play("--check", name=stub)
        git(self.control, "commit", "--allow-empty", "-qm", "ahead")
        self.play("--check", name=stub, failure="Reconcile any difference")
        self.assertFalse((self.control / ".git/FETCH_HEAD").exists())
        self.assertEqual(git(self.control, "branch", "-r"), "")

    def test_limited_targets(self):
        with self.inventory.open("a") as inventory:
            inventory.write("[containerized:children]\nfleet\n[leap:children]\nfleet\n[other]\ngamma ansible_connection=local\n")
        # Only run always-tagged guards. No workload or secrets are needed.
        def guard(play, limit, failure=None, *args):
            selection = ["--limit", limit] if limit else []
            return self.play("--tags", "always", *selection, *args, name=f"{play}.yml",
                             failure=failure)

        for play in ("hosts/setup-leap", "hosts/update-leap", "cloudflare/host-tunnel", "storage/create-restore-key",
                     "cloudflare/host-credential", "storage/store-backup-ntfy-url", "dev/start", "containers/prune-images"):
            with self.subTest(play=play):
                guard(play, "leap", "Use --limit")
        guard("hosts/update-leap", "gamma", "Use --limit")
        guard("hosts/update-leap", None, "Use --limit")
        guard("hosts/update-leap", "alpha", "Use --limit", "-e", "target=beta")
        guard("hosts/update-leap", "a*", "Use --limit")
        guard("runners/server", "alpha", "Expected one permitted inventory hostname", "-e", "target=alpha")
        self.assertIn("Require exactly one named", guard("hosts/update-leap", "alpha"))
        guard("hosts/setup-leap", "gamma", "Use --limit")


if __name__ == "__main__":
    unittest.main()
