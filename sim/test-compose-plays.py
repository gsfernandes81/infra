"""Exercise the public Compose plays with local inventory and stub executables."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ANSIBLE = Path(__file__).resolve().parents[1] / "ansible"


class Placement(unittest.TestCase):
    def test_stick_and_inventory_agree(self):
        inventory = json.loads(subprocess.check_output(
            ["ansible-inventory", "--list"], cwd=ANSIBLE))
        assigned = set()
        for host in inventory["containerized"]["hosts"]:
            names = inventory["_meta"]["hostvars"][host]["compose_deployments"]
            carried = subprocess.check_output(
                ["awk", "-f", "../leap/compose-deployments.awk", f"host_vars/{host}.yml"],
                cwd=ANSIBLE, text=True).splitlines()
            self.assertEqual(names, carried)
            for name in names:
                self.assertNotIn(name, assigned)
                self.assertTrue((ANSIBLE.parent / "deployments" / name / "compose.yaml").is_file(), name)
                assigned.add(name)

    def test_stick_refuses_invalid_placement(self):
        for text in ("", "compose_deployments: [dev]", "compose_deployments:\n  - ../other",
                     "compose_deployments:\n  - dev\n  - dev", "compose_deployments:\n  - dev\nbad:"):
            result = subprocess.run(["awk", "-f", "../leap/compose-deployments.awk"],
                                    cwd=ANSIBLE, text=True, input=text, capture_output=True)
            self.assertEqual(result.returncode, 1, text)


class Compose(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "writes"
        self.log.touch()
        self.inventory = self.root / "inventory"
        self.inventory.write_text(
            "[fleet]\n[containerized]\n" + "".join(
                f"{host} ansible_connection=local ansible_python_interpreter={sys.executable} "
                f"infra_checkout={self.root}\n" for host in ("zero", "one")) +
            "[fleet:children]\ncontainerized\n")
        self.placements = {}
        self.place("one", "books")
        self.place("zero", "immich")
        for tool, body in {
            "mountpoint": 'test -e "$ROOT/mounted"',
            "docker": r'''
case "$1 $2" in
  "compose ps")
    test ! -e "$ROOT/empty" || exit 0
    if [ "${PWD##*/}" = immich ]; then
      for name in redis postgres machine_learning server; do
        state=exited
        grep -q "^start immich_$name$" "$ROOT/writes" && state=running
        echo "$name immich_$name id_$name $state ok"
      done
      exit 0
    fi
    state=exited
    test ! -e "$ROOT/running" || state=running
    id=abc
    if [ -e "$ROOT/replace" ] && [ "$state" = running ]; then id=def; fi
    echo "web books-web $id $state ok"
    echo "init books-init xyz exited ok"
    ;;
  "compose config")
    if [ "$3" = --services ]; then
      if [ "${PWD##*/}" = immich ]; then
        printf 'redis\npostgres\nmachine_learning\nserver\n'
      else
        printf 'web\ninit\n'
        if [ -e "$ROOT/partial" ]; then echo missing; fi
      fi
    else
      echo '{"services":{"web":{"depends_on":{"init":{"condition":"service_completed_successfully"}}},"init":{"container_name":"books-init"}}}'
    fi ;;
  "compose start"|"compose stop")
    test "$PWD" = "$ROOT/deployments/books"
    echo "$*" >> "$ROOT/writes"
    if [ "$2" = start ]; then touch "$ROOT/running"; else rm "$ROOT/running"; fi ;;
  "ps "*) : ;;
  "inspect "*)
    case "$*" in *Health*) echo healthy ;; *) echo exited ;; esac ;;
  "start "*) echo "$*" >> "$ROOT/writes" ;;
  *) echo "unexpected $*" >> "$ROOT/writes"; exit 1 ;;
esac
''',
        }.items():
            path = self.root / tool
            path.write_text("#!/bin/sh\nset -e\n" + body + "\n")
            path.chmod(0o755)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.git("add", "deployments", "host_vars")
        self.git("-c", "user.name=Sim", "-c", "user.email=sim@example.invalid", "commit", "-qm", "placements")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def place(self, host, name):
        folder = self.root / "deployments" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "compose.yaml").touch()
        variables = self.root / "host_vars"
        variables.mkdir(exist_ok=True)
        self.placements.setdefault(host, []).append(name)
        (variables / f"{host}.yml").write_text(json.dumps({"compose_deployments": self.placements[host]}))

    def play(self, action, *args, failure=None, expected_write="", **options):
        variables = dict(control_checkout=str(self.root), ansible_become=False, **options)
        before = self.log.read_text()
        run = subprocess.run(
            ["ansible-playbook", "-i", self.inventory, f"playbooks/server-{action}.yml",
             "-e", json.dumps(variables), *args], cwd=ANSIBLE, text=True, timeout=90,
            env=dict(os.environ, ROOT=str(self.root), PATH=f"{self.root}:{os.environ['PATH']}"),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if failure:
            self.assertNotEqual(run.returncode, 0, run.stdout)
            self.assertIn(failure, run.stdout)
        else:
            self.assertEqual(run.returncode, 0, run.stdout)
        if failure or "--check" in args:
            self.assertEqual(before + expected_write, self.log.read_text(), run.stdout)
        return run.stdout

    def test_start_stop(self):
        self.play("start-deployments", "--check", deployment="books")
        self.play("start-deployments", deployment="books")  # no answer
        self.assertEqual(self.log.read_text(), "")
        self.play("start-deployments", deployment="books", assume_yes=True)
        self.play("start-deployments", deployment="books", assume_yes=True)
        self.play("stop-deployments", deployment="books", services="web", assume_yes=True)
        self.assertEqual(self.log.read_text(), "compose start web\ncompose stop web\n")

    def test_selection(self):
        self.play("stop-deployments", "--limit", "containerized", failure="Use --limit")
        self.play("stop-deployments", "--limit", "one", deployment="books", failure="Use --limit")
        self.play("stop-deployments", failure="Say which")
        self.play("stop-deployments", deployment="books", start=True, failure="server-start-deployments")
        self.play("start-deployments", deployment="absent", failure="No unique")
        self.play("stop-deployments", deployment="books", services="web,typo", failure="Unknown or missing")
        (self.root / "partial").touch()
        self.play("start-deployments", deployment="books", failure="Missing containers for books")
        (self.root / "empty").touch()
        self.play("start-deployments", deployment="books", failure="No containers to start")
        self.place("zero", "books")
        self.play("stop-deployments", deployment="books", failure="Invalid placement")

    def test_changed_id(self):
        (self.root / "replace").touch()
        self.play("start-deployments", deployment="books", assume_yes=True,
                  failure="missing, recreated", expected_write="compose start web\n")

    def test_deploy_scope(self):
        self.play("deploy-compose", deployment="books", services="web", failure="Omit --limit")
        self.play("deploy-compose", deployment="all", assume_yes=True, failure="refused with all")
        self.play("bring-up-deployment", deployment="books", target="one", failure="Omit --limit")

    def test_storage(self):
        for action, options in [
            ("start-immich", {}),
            ("deploy-compose", {"deployment": "immich"}),
        ]:
            self.play(action, failure="Cannot verify /media/immich", **options)
        self.play("start-deployments", "--limit", "zero", failure="Cannot verify /media/immich")
        (self.root / "mounted").touch()
        self.play("start-immich", "--check")
        self.play("start-immich")
        self.assertEqual(self.log.read_text().splitlines(), [
            "start immich_redis", "start immich_postgres",
            "start immich_machine_learning", "start immich_server"])
        ordered = self.log.read_text()
        self.log.write_text("")
        self.play("start-deployments", "--limit", "zero", assume_yes=True)
        self.assertEqual(self.log.read_text(), ordered)


if __name__ == "__main__":
    unittest.main()
