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
        address = subprocess.check_output(
            ["sh", "../leap/read-carry", "restore-address", "group_vars/all.yml"],
            cwd=ANSIBLE, text=True).strip()
        self.assertEqual(address, inventory["_meta"]["hostvars"]["zero"]["tailnet_addresses"]["three"])
        assigned = set()
        for host in inventory["containerized"]["hosts"]:
            names = inventory["_meta"]["hostvars"][host]["compose_deployments"]
            carried = subprocess.check_output(
                ["sh", "../leap/read-carry", "deployments", f"host_vars/{host}.yml"],
                cwd=ANSIBLE, text=True).splitlines()
            self.assertEqual(names, carried)
            for name in names:
                self.assertNotIn(name, assigned)
                compose = ANSIBLE.parent / "deployments" / name / "compose.yaml"
                mounts = json.loads(subprocess.check_output(
                    ["yq", "-o=json", '.["x-required-mounts"]', compose]))
                self.assertIsInstance(mounts, list, name)
                for mount in mounts:
                    self.assertTrue(mount.startswith("/"), name)
                assigned.add(name)

    def test_stick_refuses_invalid_placement(self):
        for text in ("", "compose_deployments: []", "compose_deployments:\n  - ../other",
                     "compose_deployments: [dev, dev]", "compose_deployments: [dev, true]",
                     "compose_deployments: [dev]\ncompose_deployments: [other]",
                     "compose_deployments: [dev]\n---\ncompose_deployments: [other]"):
            result = subprocess.run(["sh", "../leap/read-carry", "deployments", "-"],
                                    cwd=ANSIBLE, text=True, input=text, capture_output=True)
            self.assertNotEqual(result.returncode, 0, text)
            self.assertEqual(result.stdout, "", text)

    def test_restore_address(self):
        for value in ("null", "not-an-ip", "100.1.2.256", "100.1.2.3, three: 100.1.2.4"):
            result = subprocess.run(["sh", "../leap/read-carry", "restore-address", "-"],
                                    cwd=ANSIBLE, text=True, capture_output=True,
                                    input=f"tailnet_addresses: {{three: {value}}}\n")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")

    def test_carry_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "deployments/books"
            project.mkdir(parents=True)
            (project / "compose.yaml").touch()
            (project / ".env").write_text(f"OR3_SECRETS={root}/.or3-dev-secrets\n")
            (root / ".books-secrets").mkdir()
            check = ["sh", "../leap/check-carry", tmp, tmp, "books"]
            missing = subprocess.run(check, cwd=ANSIBLE, text=True, capture_output=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("missing or invalid secrets directory", missing.stderr)
            (root / ".or3-dev-secrets").mkdir()
            approved = subprocess.check_output(check, cwd=ANSIBLE, text=True).splitlines()
            self.assertCountEqual(approved, [".books-secrets", ".or3-dev-secrets"])
            for extra in (root / ".other-secrets", root / "deployments/other/.env"):
                extra.parent.mkdir(parents=True, exist_ok=True)
                if extra.name.endswith("-secrets"):
                    extra.mkdir()
                else:
                    extra.touch()
                result = subprocess.run(check, cwd=ANSIBLE, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(extra), result.stderr)
                if extra.is_dir():
                    extra.rmdir()
                else:
                    extra.unlink()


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
                "\n" for host in ("zero", "one")) +
            "[fleet:children]\ncontainerized\n")
        self.placements = {}
        self.place("one", "books")
        self.place("zero", "immich")
        for tool, body in {
            "mountpoint": 'test -e "$ROOT/mounted"',
            "docker": r'''
if [ -e "$ROOT/prune" ]; then
  case "$*" in
    'compose config --images') test "$PWD" = "$ROOT/live/books"; echo installed ;;
    'image inspect '*pending) echo sha256:aaaaaaaaaaaa ;;
    'image inspect '*installed) echo sha256:bbbbbbbbbbbb ;;
    'images --no-trunc '*) printf 'sha256:aaaaaaaaaaaa pending latest 5MB\nsha256:bbbbbbbbbbbb installed latest 4MB\nsha256:cccccccccccc unused latest 2MB\n' ;;
    'ps -aq '*|'system df') : ;;
    *) echo "$*" >> "$ROOT/writes"; exit 1 ;;
  esac
  exit 0
fi
if [ -e "$ROOT/deploy" ]; then
  case " $* " in
    *" compose version --short "*) echo 5.6.1 ;;
    *" compose version "*) echo '{"version":"5.6.1"}' ;;
    *" version "*) echo '{"Server":{"ApiVersion":"1.47"}}' ;;
    *" config --images "*) echo books ;;
    *" image inspect "*) echo present ;;
    *" config "*)
      if [ -e "$ROOT/config-error" ]; then echo private-synthetic-sentinel >&2; exit 1; fi
      if [ -e "$ROOT/oneshot" ]; then
        echo '{"services":{"web":{"depends_on":{"init":{"condition":"service_completed_successfully"}}},"init":{"container_name":"books-init"}}}'
      else echo '{"services":{}}'; fi ;;
    *" inspect "*FinishedAt*) echo yesterday ;;
    *" up "*)
      test ! -e "$ROOT/noop" || exit 0
      echo '{"id":"Container books-web","status":"working","text":"Recreate"}' >&2
      case "$*" in *--dry-run*) ;; *) echo up >> "$ROOT/writes" ;; esac ;;
    *" images "*) echo '[]' ;;
    *" ps "*"--format json "*)
      id=old
      grep -q '^up$' "$ROOT/writes" && id=new
      echo "{\"Name\":\"books-web\",\"ID\":\"$id\"}"
      echo '{"Name":"books-db","ID":"same"}' ;;
    *" ps "*"--no-trunc "*"{{.ID}}"*) printf 'old\nsame\n' ;;
    *" ps "*"{{.Status}}"*)
      if [ -e "$ROOT/unhealthy" ]; then echo 'books-web Up 2 minutes (unhealthy)'; exit 0; fi
      if [ -e "$ROOT/oneshot" ]; then echo 'books-init Exited (0)'; fi
      printf 'books-web Up 1 minute\nbooks-db Up 1 minute\n' ;;
    *) echo "unexpected $*" >&2; exit 1 ;;
  esac
  exit 0
fi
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
    if [ -e "$ROOT/fail-start" ]; then echo "failed ${PWD##*/}" >> "$ROOT/writes"; exit 1; fi
    test "$PWD" = "$ROOT/live/books"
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
        mounts = ["/media/immich"] if name == "immich" else []
        (folder / "compose.yaml").write_text(json.dumps({"name": name, "x-required-mounts": mounts}))
        (self.root / "live" / name).mkdir(parents=True, exist_ok=True)
        variables = self.root / "host_vars"
        variables.mkdir(exist_ok=True)
        self.placements.setdefault(host, []).append(name)
        (variables / f"{host}.yml").write_text(json.dumps({"compose_deployments": self.placements[host]}))

    def play(self, action, *args, failure=None, expected_write="", **options):
        variables = dict(ansible_root=str(ANSIBLE), control_checkout=str(self.root), ansible_become=False, compose_root=str(self.root / "live"), **options)
        before = self.log.read_text()
        run = subprocess.run(
            ["ansible-playbook", "-i", self.inventory, f"playbooks/containers/{action}.yml",
             "-e", json.dumps(variables), *args], cwd=ANSIBLE, text=True, timeout=480,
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
        self.play("start", "--check", deployment="books")
        self.play("start", deployment="books")  # no answer
        self.assertEqual(self.log.read_text(), "")
        self.play("start", deployment="books", assume_yes=True)
        self.play("start", deployment="books", assume_yes=True)
        self.play("stop", deployment="books", services="web", assume_yes=True)
        self.assertEqual(self.log.read_text(), "compose start web\ncompose stop web\n")

    def test_stop_after_first_failure(self):
        self.place('one', 'later')
        (self.root / 'fail-start').touch()
        self.play('start', '--limit', 'one', assume_yes=True,
                  failure='Start the selected services in books', expected_write='failed books\n')

    def test_selection(self):
        self.play("stop", "--limit", "containerized", failure="Use --limit")
        self.play("stop", "--limit", "one", deployment="books", failure="Use --limit")
        self.play("stop", failure="Say which")
        self.play("stop", deployment="books", start=True, failure="containers/start")
        self.play("start", deployment="absent", failure="No unique")
        self.play("stop", deployment="books", services="web,typo", failure="Unknown or missing")
        (self.root / "partial").touch()
        self.play("start", deployment="books", failure="Missing containers for books")
        (self.root / "empty").touch()
        self.play("start", deployment="books", failure="No containers to start")
        self.place("zero", "books")
        self.play("stop", deployment="books", failure="Invalid placement")

    def test_changed_id(self):
        (self.root / "replace").touch()
        self.play("start", deployment="books", assume_yes=True,
                  failure="missing, recreated", expected_write="compose start web\n")

    def test_deploy_reports_module_containers(self):
        (self.root / "deploy").touch()
        output = self.play("deploy", deployment="books", assume_yes=True)
        self.assertEqual(self.log.read_text(), "up\n", output)
        self.assertIn("recreated ['books-web']; unchanged ['books-db']", " ".join(output.split()))

    def test_preview_decline_and_rerun(self):
        (self.root / 'deploy').touch()
        live = self.root / 'live/books/compose.yaml'
        live.write_text('old')
        for flags in [('--check', '--diff'), ()]:
            output = self.play('deploy', *flags, deployment='books')
            self.assertIn('Replacing bind inputs', output)
            self.assertEqual(live.read_text(), 'old')
            self.assertEqual(self.log.read_text(), '')
        (self.root / 'noop').touch()
        self.play('deploy', deployment='books', assume_yes=True)
        self.assertEqual(live.read_bytes(), (self.root / 'deployments/books/compose.yaml').read_bytes())
        self.assertIn('changed=0', self.play('deploy', deployment='books', assume_yes=True))
        self.assertEqual(self.log.read_text(), '')

    def test_prune_pending_and_installed(self):
        (self.root / 'prune').touch()
        (self.root / 'deployments/books/compose.yaml').write_text('name: books\nservices: {web: {image: pending}}\n')
        self.play('prune-images', '--limit', 'one', '--check', failure='Missing ')
        (self.root / 'live/books/compose.yaml').touch()
        output = self.play('prune-images', '--limit', 'one', '--check')
        for image in ('pending', 'installed'):
            self.assertIn(image + ':latest', output)
        self.assertEqual(output.count('(compose)'), 2, output)
        self.assertIn('unused:latest', output)

    def test_files_only_preserves_stopped(self):
        (self.root / 'deploy').touch()
        (self.root / 'live/books').rmdir()
        output = self.play('deploy', deployment='books', files_only=True, assume_yes=True)
        self.assertIn('files delivered', output)
        self.assertIn('-e recreate=true', output)
        self.assertTrue((self.root / 'live/books/compose.yaml').is_file())
        self.assertEqual(self.log.read_text(), '')
        (self.root / 'noop').touch()
        self.assertIn('changed=0', self.play('deploy', '--check', deployment='books'))
        forced = self.play('deploy', '--check', deployment='books', recreate=True)
        self.assertIn('forced recreation requested', forced)
        self.assertRegex(forced, r'changed=[1-9]')

    def test_deploy_validation_and_health(self):
        (self.root / 'deploy').touch()
        bad = self.root / 'config-error'
        bad.touch()
        output = self.play('deploy', '--diff', '-v', deployment='books', assume_yes=True,
                           failure='Cannot list Compose services')
        self.assertNotIn('private-synthetic-sentinel', output)
        self.assertFalse((self.root / 'live/books/compose.yaml').exists())
        bad.unlink()
        for flag, failure in [('unhealthy', 'Not up after the redeploy'), ('oneshot', 'did not run in this up')]:
            (self.root / flag).touch()
            self.play('deploy', deployment='books', assume_yes=True, failure=failure, expected_write='up\n')
            (self.root / flag).unlink()

    def test_deploy_scope(self):
        self.play("deploy", deployment="books", services="web", failure="Omit --limit")
        self.play("deploy", deployment="all", assume_yes=True, failure="refused with all")
        self.play("bring-up", deployment="books", target="one", failure="Omit --limit")

    def test_deploy_order(self):
        with self.inventory.open("a") as inventory:
            inventory.write("[containerized]\nfour ansible_connection=local\n")
        self.place("four", "new")
        (self.root / "host_vars/zero.yml").write_text("compose_deploy_order: -1\ncompose_deployments: [immich]\n")
        self.git("add", "deployments", "host_vars")
        self.git("-c", "user.name=Sim", "-c", "user.email=sim@example.invalid", "commit", "-qm", "new host")
        output = self.play("deploy", "--check", deployment="all", failure="Cannot verify /media/immich")
        self.assertIn("zero/immich, four/new, one/books", output)

    def test_missing_storage_declaration(self):
        (self.root / "deployments/books/compose.yaml").write_text("services: {}\n")
        self.play("start", deployment="books", failure="Check x-required-mounts")

    def test_recovery_requires_immich_on_zero(self):
        (self.root / "host_vars/zero.yml").write_text("compose_deployments: []\n")
        self.play("start-immich", failure="Immich assigned to zero")

    def test_storage(self):
        for action, options in [
            ("start-immich", {}),
            ("deploy", {"deployment": "immich"}),
        ]:
            self.play(action, failure="Cannot verify /media/immich", **options)
        self.play("start", "--limit", "zero", failure="Cannot verify /media/immich")
        (self.root / "mounted").touch()
        self.play("start-immich", "--check")
        self.play("start-immich")
        self.assertEqual(self.log.read_text().splitlines(), [
            "start immich_redis", "start immich_postgres",
            "start immich_machine_learning", "start immich_server"])
        ordered = self.log.read_text()
        self.log.write_text("")
        self.play("start", "--limit", "zero", assume_yes=True)
        self.assertEqual(self.log.read_text(), ordered)


if __name__ == "__main__":
    unittest.main()
