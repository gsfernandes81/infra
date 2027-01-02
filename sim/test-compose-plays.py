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
    def test_inventory_placement_and_mounts(self):
        inventory = json.loads(subprocess.check_output(
            ["ansible-inventory", "--list"], cwd=ANSIBLE))
        assigned = set()
        for host in inventory["containerized"]["hosts"]:
            names = inventory["_meta"]["hostvars"][host]["compose_deployments"]
            for name in names:
                self.assertNotIn(name, assigned)
                compose = ANSIBLE.parent / "deployments" / name / "compose.yaml"
                mounts = json.loads(subprocess.check_output(
                    ["yq", "-o=json", '.["x-required-mounts"]', compose]))
                self.assertIsInstance(mounts, list, name)
                for mount in mounts:
                    self.assertTrue(mount.startswith("/"), name)
                assigned.add(name)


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
if [ "$*" = 'compose config --format json' ]; then
  python3 - <<'PY'
import json
config = json.load(open('compose.yaml'))
config['private'] = 'private-synthetic-sentinel'
config['services'] = {'web': {'depends_on': {'init': {'condition': 'service_completed_successfully'}}},
                      'init': {'container_name': 'books-init'}}
print(json.dumps(config))
PY
  exit 0
fi
if [ -e "$ROOT/prune" ]; then
  case "$*" in
    'compose config --images') test "$PWD" = "$ROOT/live/books"; echo installed ;;
    'image inspect '*pending) echo sha256:aaaaaaaaaaaa ;;
    'image inspect '*installed) echo sha256:bbbbbbbbbbbb ;;
    'images --no-trunc '*) printf 'sha256:aaaaaaaaaaaa pending latest 5MB\nsha256:bbbbbbbbbbbb installed latest 4MB\nsha256:cccccccccccc unused latest 2MB\n' ;;
    'ps -aq '*|'system df') : ;;
    'image rm unused:latest'|'builder prune -af --filter until=168h'|'image prune -f') echo "$*" >> "$ROOT/writes" ;;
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
      case "$*" in
        *"$ROOT/live/music"*) echo '{"name":"music","services":{"web":{"container_name":"music-web"}}}'; exit 0 ;;
      esac
      if [ -e "$ROOT/oneshot" ]; then
        echo '{"name":"books","services":{"web":{"container_name":"books-web","depends_on":{"init":{"condition":"service_completed_successfully"}}},"init":{"container_name":"books-init"}}}'
      else echo '{"name":"books","private":"private-synthetic-sentinel","services":{"web":{"container_name":"books-web"},"db":{"container_name":"books-db"}}}'; fi ;;
    *" inspect "*FinishedAt*)
      if [ -e "$ROOT/fresh" ]; then wc -l < "$ROOT/writes"; else echo yesterday; fi ;;
    *" up "*)
      case "$*" in *"$ROOT/live/music"*) exit 0 ;; esac
      test ! -e "$ROOT/noop" || exit 0
      echo '{"id":"Container books-web","status":"working","text":"Recreate"}' >&2
      case "$*" in *--dry-run*) ;; *) echo up >> "$ROOT/writes" ;; esac ;;
    *" images "*) echo '[]' ;;
    *" ps "*"--format json "*)
      id=old
      grep -q '^up$' "$ROOT/writes" && id=new
      echo "{\"Name\":\"books-web\",\"ID\":\"$id\"}"
      if [ -e "$ROOT/omit-both" ]; then exit 0; fi
      echo '{"Name":"books-db","ID":"same"}' ;;
    *" ps "*"--no-trunc "*"{{.ID}}"*) printf 'old\nsame\n' ;;
    *" ps "*"{{.Status}}"*)
      if [ -e "$ROOT/unhealthy" ]; then echo 'books-web Up 2 minutes (unhealthy)'; exit 0; fi
      if [ -e "$ROOT/oneshot" ] && [ ! -e "$ROOT/omit-init" ]; then
        if [ -e "$ROOT/running-init" ]; then echo 'books-init Up 1 minute'; else echo 'books-init Exited (0)'; fi
      fi
      if [ -e "$ROOT/paused" ]; then echo 'books-web Up 1 minute (Paused)'; else echo 'books-web Up 1 minute (healthy)'; fi
      if [ ! -e "$ROOT/omit-db" ] && [ ! -e "$ROOT/omit-both" ]; then echo 'books-db Up 1 minute'; fi ;;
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
        (self.root / "live" / name / "compose.yaml").write_bytes((folder / "compose.yaml").read_bytes())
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
        self.assertNotIn('private-synthetic-sentinel', run.stdout)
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
        self.assertEqual(self.log.read_text(), "")
        self.play("start", deployment="books")
        self.play("start", deployment="books")
        self.play("stop", "--check", deployment="books", services="web")
        self.play("stop", deployment="books", services="web")
        self.assertEqual(self.log.read_text(), "compose start web\ncompose stop web\n")

    def test_stop_after_first_failure(self):
        self.place('one', 'later')
        (self.root / 'fail-start').touch()
        self.play('start', '--limit', 'one',
                  failure='Start the selected services in books', expected_write='failed books\n')

    def test_selection(self):
        for args in ((), ('--limit', 'containerized')):
            out = self.play('stop', '--check', *args)
            self.assertIn('ok: [one]', out)
            self.assertIn('ok: [zero]', out)
            self.assertIn('books', out)
            self.assertIn('immich', out)
        self.play('stop', '--limit', 'o*', deployment='books')
        self.play('start', '--limit', 'zero', deployment='books')
        self.assertEqual(self.log.read_text(), '')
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
        self.play("start", deployment="books",
                  failure="missing, recreated", expected_write="compose start web\n")

    def test_deploy_reports_module_containers(self):
        (self.root / "deploy").touch()
        output = self.play("deploy", deployment="books")
        self.assertEqual(self.log.read_text(), "up\n", output)
        self.assertIn("recreated ['books-web']; unchanged ['books-db']", " ".join(output.split()))

    def test_deploy_paused_status(self):
        (self.root / 'deploy').touch()
        paused = self.root / 'paused'
        paused.touch()
        output = self.play('deploy', deployment='books',
                           failure='books-web is paused', expected_write='up\n')
        self.assertNotIn('all containers up', output)
        paused.unlink()
        output = self.play('deploy', deployment='books')
        self.assertIn('books: all containers up', output)
        self.assertEqual(self.log.read_text(), 'up\nup\n')

    def test_deploy_incomplete_status(self):
        (self.root / 'deploy').touch()
        for flag in ('omit-db', 'omit-both'):
            (self.root / flag).touch()
            output = self.play('deploy', '-v', '--diff', deployment='books',
                               failure='books-db missing or duplicate status', expected_write='up\n')
            self.assertNotIn('all containers up', output)
            (self.root / flag).unlink()

    def test_deploy_oneshot_coverage(self):
        for flag in ('deploy', 'oneshot', 'fresh'):
            (self.root / flag).touch()
        for flag, failure in [('omit-init', 'books-init missing or duplicate status'),
                              ('running-init', 'books-init did not exit successfully')]:
            (self.root / flag).touch()
            self.play('deploy', deployment='books', failure=failure, expected_write='up\n')
            (self.root / flag).unlink()
        output = self.play('deploy', deployment='books')
        self.assertIn('books-init ran and exited 0', output)

    def test_preview_apply_and_rerun(self):
        (self.root / 'deploy').touch()
        live = self.root / 'live/books/compose.yaml'
        live.write_text('old')
        output = self.play('deploy', '--check', '--diff', deployment='books')
        self.assertIn('Replacing bind inputs', output)
        self.assertIn('possible outage', output)
        self.assertEqual(live.read_text(), 'old')
        self.assertEqual(self.log.read_text(), '')
        (self.root / 'noop').touch()
        self.play('deploy', deployment='books')
        self.assertEqual(live.read_bytes(), (self.root / 'deployments/books/compose.yaml').read_bytes())
        self.assertIn('changed=0', self.play('deploy', deployment='books'))
        self.assertEqual(self.log.read_text(), '')

    def test_prune_pending_and_installed(self):
        (self.root / 'live/books/compose.yaml').unlink()
        (self.root / 'prune').touch()
        (self.root / 'deployments/books/compose.yaml').write_text('name: books\nservices: {web: {image: pending}}\n')
        self.play('prune-images', '--limit', 'one', '--check', failure='Missing ')
        (self.root / 'live/books/compose.yaml').touch()
        output = self.play('prune-images', '--limit', 'one', '--check')
        for image in ('pending', 'installed'):
            self.assertIn(image + ':latest', output)
        self.assertEqual(output.count('(compose)'), 2, output)
        self.assertIn('unused:latest', output)
        self.play('prune-images', '--limit', 'one')
        self.assertEqual(self.log.read_text().splitlines(), [
            'image rm unused:latest', 'builder prune -af --filter until=168h', 'image prune -f'])

    def test_files_only_preserves_stopped(self):
        (self.root / 'deploy').touch()
        (self.root / 'live/books/compose.yaml').unlink()
        (self.root / 'live/books').rmdir()
        output = self.play('deploy', deployment='books', files_only=True)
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
        (self.root / 'live/books/compose.yaml').unlink()
        bad = self.root / 'config-error'
        bad.touch()
        output = self.play('deploy', '--diff', '-v', deployment='books',
                           failure='Cannot list Compose services')
        self.assertNotIn('private-synthetic-sentinel', output)
        self.assertFalse((self.root / 'live/books/compose.yaml').exists())
        bad.unlink()
        for flag, failure in [('unhealthy', 'Not up after the redeploy'), ('oneshot', 'did not run in this up')]:
            (self.root / flag).touch()
            self.play('deploy', deployment='books', failure=failure, expected_write='up\n')
            (self.root / flag).unlink()

    def test_deploy_scope(self):
        self.play("deploy", deployment="books", services="web", failure="Omit --limit")
        self.play("deploy", deployment="all", recreate=True, failure="each require a single deployment")
        self.play("deploy", deployment="all", files_only=True, failure="each require a single deployment")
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

    def test_deploy_all_apply_and_rerun(self):
        self.placements['zero'] = []
        self.place('zero', 'music')
        self.git('add', 'deployments', 'host_vars')
        self.git('-c', 'user.name=Sim', '-c', 'user.email=sim@example.invalid', 'commit', '-qm', 'two projects')
        (self.root / 'deploy').touch()
        output = self.play('deploy', '--check', deployment='all')
        self.assertIn('one/books: plan only (--check)', output)
        self.assertIn('zero/music: nothing to change', output)
        output = self.play('deploy', deployment='all')
        self.assertIn('one/books: redeployed', output)
        self.assertIn('zero/music: nothing to change', output)
        (self.root / 'noop').touch()
        output = self.play('deploy', deployment='all')
        self.assertIn('changed=0', output)
        self.assertEqual(self.log.read_text(), 'up\n')

    def test_missing_storage_declaration(self):
        (self.root / "deployments/books/compose.yaml").write_text("services: {}\n")
        self.play("start", deployment="books", failure="Check x-required-mounts")

    def test_installed_mount_drift(self):
        live = self.root / 'live/books/compose.yaml'
        for mounts in (['/media/old'], 'relative', None):
            config = {'name': 'books'}
            if mounts is not None:
                config['x-required-mounts'] = mounts
            live.write_text(json.dumps(config))
            self.play('start', '-v', '--diff', deployment='books',
                      failure='Reconcile installed Compose files')
        live.write_text(json.dumps({'name': 'books', 'x-required-mounts': ['/media/old']}))
        (self.root / 'running').touch()
        self.play('stop', deployment='books')
        self.assertEqual(self.log.read_text(), 'compose stop web\n')
        (self.root / 'deploy').touch()
        self.play('deploy', '--check', deployment='books')
        self.assertEqual(json.loads(live.read_text())['x-required-mounts'], ['/media/old'])

    def test_installed_immich_drift(self):
        (self.root / 'mounted').touch()
        live = self.root / 'live/immich/compose.yaml'
        live.write_text(json.dumps({'name': 'immich', 'x-required-mounts': []}))
        self.play('start-immich', failure='Reconcile installed Compose files')
        self.play('start', '--limit', 'zero', '--check', failure='Reconcile installed Compose files')
        live.unlink()
        live.symlink_to(self.root / 'deployments/immich/compose.yaml')
        self.play('start-immich', failure='Reconcile installed Compose files')

    def test_dev_start_storage(self):
        self.place('one', 'dev')
        live = self.root / 'live/dev'
        (live / 'Makefile').touch()
        self.play('../dev/start', '--limit', 'one', '--check')
        (live / 'compose.yaml').write_text(json.dumps({'name': 'dev', 'x-required-mounts': ['/media/old']}))
        self.play('../dev/start', '--limit', 'one', '--check', failure='Reconcile installed Compose files')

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
        self.play("start", "--limit", "zero")
        self.assertEqual(self.log.read_text(), ordered)


if __name__ == "__main__":
    unittest.main()
