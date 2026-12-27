"""Exercise the real plays with local Git repositories and a stub installer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PLAYS = Path(__file__).resolve().parents[1] / "ansible/playbooks"
INSTALL = "hosts/install-system-files.yml"
SYNC = "hosts/sync.yml"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


class Guide(unittest.TestCase):
    def test_public_plays_are_linked(self):
        guide = (PLAYS.parent / "README.md").read_text()
        for play in PLAYS.rglob("[!_]*.yml"):
            self.assertIn(f"](playbooks/{play.relative_to(PLAYS)})", guide, play.name)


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
        installer = self.control / "bin/install-system-file"
        installer.parent.mkdir()
        installer.write_text("""#!/bin/sh
host=${PWD##*/}
if [ "$1" = --list ]; then
    echo hosts/$host/system/a
    echo hosts/$host/system/b
elif [ "$2" = --commit ]; then
    echo "$1" >> "../$host.installed"
elif [ -f ../refuse ] && [ "$host:$1" = beta:a ]; then
    echo 'stub validator refused a' >&2
    exit 1
else
    echo pending
fi
""")
        installer.chmod(0o755)
        git(self.control, "add", "bin")
        git(self.control, "commit", "-qm", "installer")
        self.inventory = self.root / "inventory"
        lines = ["[fleet]"]
        for host in ("alpha", "beta"):
            git(self.root, "clone", "-q", str(self.control), host)
            lines.append(f"{host} ansible_connection=local ansible_python_interpreter={sys.executable} "
                         f"infra_checkout={self.root / host}")
        self.inventory.write_text("\n".join(lines) + "\n")
        self.beta = self.root / "beta"

    def play(self, *args, name=INSTALL, failure=None):
        variables = dict(control_checkout=str(self.control), ansible_become=False)
        result = subprocess.run(
            ["ansible-playbook", "-i", self.inventory, PLAYS / name, "-e", json.dumps(variables), *args],
            cwd=self.root, env=dict(os.environ, ANSIBLE_NOCOLOR="1", ANSIBLE_PIPELINING="1",
                                    ANSIBLE_ROLES_PATH=str(PLAYS.parent / "roles")),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        if failure:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(failure, result.stdout)
            self.assertEqual(list(self.root.glob("*.installed")), [], result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def test_fleet_scope(self):
        for name in [INSTALL, SYNC, "storage/unlock.yml"]:
            self.play("-e", "target=alpha", name=name, failure="Use --limit")

    def test_clean(self):
        self.play("--check")
        self.assertFalse(list(self.root.glob("*.installed")))
        self.play()
        for host in ("alpha", "beta"):
            self.assertEqual((self.root / f"{host}.installed").read_text(), "a\nb\n")

    def test_dirty(self):
        (self.beta / "bin/untracked").touch()
        self.play(failure="bin/untracked")
        self.play("--limit", "alpha")
        self.assertEqual((self.root / "alpha.installed").read_text(), "a\nb\n")

    def test_dirty_backup_sources(self):
        for checkout in (self.control, self.beta):
            path = checkout / "ansible/roles/backup/files/receiver/backup-pull"
            path.parent.mkdir(parents=True)
            path.touch()
            self.play(failure="?? ansible/roles/backup/files/")
            path.unlink()

    def test_unreachable(self):
        # OpenSSH reports connection failure as 255; 1 means a remote command failed.
        ssh = self.root / "ssh"
        ssh.write_text("#!/bin/sh\nexit 255\n")
        ssh.chmod(0o755)
        self.inventory.write_text(self.inventory.read_text().replace(
            "beta ansible_connection=local", f"beta ansible_connection=ssh ansible_ssh_executable={ssh}"))
        self.play(failure="UNREACHABLE")

    def test_refusal(self):
        (self.root / "refuse").touch()
        for args in [[], ["--check"]]:
            output = self.play(*args, failure="beta: preview failed for a")
            self.assertIn("stub validator refused a", output)

    def test_sync_before_preview(self):
        old = git(self.beta, "rev-parse", "HEAD")
        git(self.control, "commit", "--allow-empty", "-qm", "reviewed")
        self.play("--check", failure="hosts/sync.yml")
        self.play("--check", "--limit", "beta", name=SYNC, failure="hosts/sync.yml")
        self.assertEqual(git(self.beta, "rev-parse", "HEAD"), old)
        self.assertFalse((self.beta / ".git/FETCH_HEAD").exists())
        self.play("--limit", "beta", name=SYNC)
        self.assertEqual(git(self.beta, "rev-parse", "HEAD"), git(self.control, "rev-parse", "HEAD"))
        self.assertEqual(git(self.root / "alpha", "rev-parse", "HEAD"), old)
        self.play("--check", "--limit", "beta")
        self.assertFalse(list(self.root.glob("*.installed")))
        self.play()
        self.assertEqual(git(self.root / "alpha", "rev-parse", "HEAD"), git(self.control, "rev-parse", "HEAD"))

    def test_unreviewed_origin(self):
        old = git(self.beta, "rev-parse", "HEAD")
        git(self.root, "clone", "-q", str(self.control), "other")
        git(self.root / "other", "-c", "user.name=Sim", "-c", "user.email=sim@example.invalid",
            "commit", "--allow-empty", "-qm", "newer")
        git(self.beta, "remote", "set-url", "origin", str(self.root / "other"))
        self.play(name=SYNC, failure="but the controller reviewed")
        self.assertEqual(git(self.beta, "rev-parse", "HEAD"), old)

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
            return self.play("--tags", "always", *selection, *args,
                             "-e", "ntfy_url=stub ntfy_test=n", name=f"{play}.yml",
                             failure=failure)

        for play in ("hosts/setup-leap", "hosts/update-leap", "cloudflare/host-tunnel", "storage/create-restore-key",
                     "storage/store-backup-ntfy-url", "dev/start", "containers/prune-images"):
            with self.subTest(play=play):
                guard(play, "leap", "Use --limit")
        guard("hosts/update-leap", "gamma", "Use --limit")
        guard("hosts/update-leap", None, "Use --limit")
        guard("hosts/update-leap", "alpha", "Use --limit", "-e", "target=beta")
        guard("hosts/update-leap", "a*", "Use --limit")
        guard("runners/server", "alpha", "Expected one permitted inventory hostname", "-e", "target=alpha")
        guard("hosts/setup-leap", "alpha", "Missing hosts/alpha/leap/MOVED")
        moved = self.control / "hosts/alpha/leap/MOVED"
        moved.parent.mkdir(parents=True)
        moved.touch()
        for play in ("hosts/setup-leap", "hosts/update-leap"):
            self.assertIn("Require exactly one named", guard(play, "alpha"))


if __name__ == "__main__":
    unittest.main()
