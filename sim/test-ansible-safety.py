"""Exercise the real plays with local Git repositories and stub inventory."""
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
        self.assertIn("Require exactly one named", guard("hosts/update-leap", "alpha"))
        guard("hosts/setup-leap", "gamma", "Use --limit")


if __name__ == "__main__":
    unittest.main()
