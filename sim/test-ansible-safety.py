"""Exercise the real plays with local Git repositories and a stub installer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PLAYS = Path(__file__).resolve().parents[1] / "ansible/playbooks"
INSTALL = "server-install-system-files.yml"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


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
            cwd=self.root, env=dict(os.environ, ANSIBLE_NOCOLOR="1"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        if failure:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(failure, result.stdout)
            self.assertEqual(list(self.root.glob("*.installed")), [], result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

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

    def test_unreachable(self):
        self.inventory.write_text(self.inventory.read_text().replace(
            "beta ansible_connection=local", "beta ansible_connection=ssh ansible_ssh_executable=/bin/false"))
        self.play(failure="UNREACHABLE")

    def test_refusal(self):
        (self.root / "refuse").touch()
        for args in [[], ["--check"]]:
            output = self.play(*args, failure="beta: preview failed for a")
            self.assertIn("stub validator refused a", output)


if __name__ == "__main__":
    unittest.main()
