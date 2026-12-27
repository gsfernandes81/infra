"""Disposable index and local Ansible target; no system Python packages required."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "ansible/filter_plugins/service_vault.py"
NAME = "deployments/samba/env.vault"


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.manifest = self.root / "vault/manifest.json"
        self.file = self.root / "vault" / NAME
        self.file.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps([NAME]))


class Index(Fixture):
    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.inner = b"a"*64 + b"\n" + b"b"*64 + b"\n" + b"c"*32
        self.good = self.envelope(self.inner)
        self.file.write_bytes(self.good)

    @staticmethod
    def envelope(inner):
        return b"$ANSIBLE_VAULT;1.1;AES256\n" + textwrap.fill(inner.hex(), 80).encode() + b"\n"

    def scan(self, ok=False):
        result = subprocess.run([sys.executable, "-S", PLUGIN], cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, 0 if ok else 1)
        if not ok:
            self.assertIn(b"invalid Vault", result.stderr)

    def test_index_only(self):
        self.git("add", ".")
        self.manifest.unlink()
        self.file.write_bytes(b"plaintext")
        self.scan(ok=True)
        self.git("add", ".")
        self.manifest.write_text(json.dumps([NAME]))
        self.file.write_bytes(self.good)
        self.scan()
        self.git("add", "vault/deployments")
        self.scan()

    def test_malformed(self):
        for bad in [b"", b"plain", self.good.replace(b"1.1", b"1.2"), self.good + b"x",
                    self.good[:-2] + b"\n", self.envelope(b"00"), self.envelope(self.inner[2:]),
                    self.envelope(self.inner.replace(b"bb", b"b")), self.envelope(self.inner[:-32]),
                    self.envelope(self.inner[:-2]), self.envelope(self.inner.replace(b"c", b"x"))]:
            self.file.write_bytes(bad)
            self.git("add", ".")
            self.scan()

    def test_paths_and_manifest(self):
        for name, data in [("vault/other", b"plain"), ("other", self.good),
                           ("other.yml", b"key: " + b"!vault |\n  " + self.good),
                           ("vault/bad.vault", self.good)]:
            path = self.root / name
            path.write_bytes(data)
            self.git("add", ".")
            self.scan()
            path.unlink()
        for data in ["{}", "bad", '["../other"]', json.dumps([NAME, NAME])]:
            self.manifest.write_text(data)
            self.git("add", ".")
            self.scan()
        self.manifest.write_text(json.dumps([NAME]))
        self.file.unlink()
        self.file.symlink_to(self.manifest)
        self.git("add", ".")
        self.scan()


class Delivery(Fixture):
    def setUp(self):
        super().setUp()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("ANSIBLE_")}
        self.env.update(HOME=str(self.root), ANSIBLE_NOCOLOR="1",
                        ANSIBLE_LOCAL_TEMP=str(self.root / "local"),
                        ANSIBLE_REMOTE_TEMP=str(self.root / "remote"))
        self.key = self.root / "key"
        self.secret = secrets.token_hex(32).encode()
        self.payload = b"VALUE=" + self.secret + b"  \n\n"
        self.key.write_text(secrets.token_hex(32))
        self.key.chmod(0o600)
        subprocess.run(["ansible-vault", "encrypt", "--vault-password-file", self.key,
                        "--output", self.file, "-"], cwd=self.root, env=self.env,
                       input=self.payload, capture_output=True, check=True)

        # Use a private copy with only filesystem root and numeric IDs remapped.
        self.dest = self.root / "target/samba/.env"
        self.dest.parent.mkdir(parents=True)
        plugin = self.root / PLUGIN.relative_to(ROOT)
        plugin.parent.mkdir(parents=True)
        plugin.write_text(PLUGIN.read_text().replace("/opt/infra/", f"{self.root}/target/")
                          .replace('owner = "0"', f'owner = "{os.getuid()}"')
                          .replace('p != Path("/")', 'ROOT in p.parents'))
        role = self.root / "roles/vault_delivery"
        shutil.copytree(ROOT / "ansible/roles/vault_delivery", role)
        tasks = role / "tasks/main.yml"
        tasks.write_text(tasks.read_text().replace("uid != 0", f"uid != {os.getuid()}")
                         .replace('group: "{{ _credential.owner }}"', f'group: "{os.getgid()}"'))
        self.env["ANSIBLE_FILTER_PLUGINS"] = str(plugin.parent)
        (self.root / "inventory").write_text(
            "[fleet]\nfixture ansible_connection=local ansible_become=false\n[containerized]\nfixture\n")
        (self.root / "play.yml").write_text("""
- hosts: fixture
  gather_facts: false
  roles: [vault_delivery]
""")

    def deliver(self, *, error=None, check=False, key=True, public=False, **variables):
        extra = dict(vault_name=NAME, compose_deployments=["samba"])
        extra.update(variables)
        args = ["ansible-playbook", "-i", "inventory", "play.yml", "-vvv", "--diff",
                "-e", json.dumps(extra)]
        if public:
            args.extend(["--limit", "fixture"])
        if check:
            args.append("--check")
        if key:
            args.extend(["--vault-password-file", self.key])
        result = subprocess.run(args, cwd=self.root, env=self.env, capture_output=True, stdin=subprocess.DEVNULL, timeout=480)
        log = result.stdout + result.stderr
        for value in [self.secret, self.key.read_bytes(), b"OLD_" + self.secret]:
            if value in log:
                self.fail("credential in output")
        for directory in ("local", "remote"):
            self.assertFalse(any(p.is_file() for p in (self.root / directory).rglob("*")))
        if error:
            self.assertEqual(result.returncode, 2)
            self.assertIn(error, log.split(b"TASK [")[-1])
        else:
            self.assertEqual(result.returncode, 0, log[-1500:])
        return log

    def test_install_preserve_rotate(self):
        self.assertIn(b"changed=1", self.deliver(check=True))
        self.assertFalse(self.dest.exists())
        self.assertIn(b"changed=1", self.deliver())
        self.assertTrue(self.dest.read_bytes() == self.payload)
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o600)
        self.assertIn(b"changed=0", self.deliver())
        old = b"OLD_" + self.secret
        self.dest.write_bytes(old)
        self.deliver(error=b"Existing credential differs")
        self.deliver(check=True, error=b"Existing credential differs")
        self.assertTrue(self.dest.read_bytes() == old)
        self.deliver(vault_rotate=True)
        self.assertTrue(self.dest.read_bytes() == self.payload)
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])

    def test_compose_entrypoint(self):
        playbooks = self.root / 'playbooks'
        shutil.copytree(ROOT / 'ansible/playbooks/_shared', playbooks / '_shared')
        (playbooks / 'containers').mkdir()
        shutil.copy(ROOT / 'ansible/playbooks/containers/credential.yml', playbooks / 'containers')
        (self.root / 'play.yml').write_text('- import_playbook: playbooks/containers/credential.yml\n')
        self.env['ANSIBLE_ROLES_PATH'] = str(self.root / 'roles')
        self.dest.parent.rmdir()
        self.dest.parent.parent.rmdir()
        self.deliver(check=True, public=True)
        self.assertFalse(self.dest.parent.exists())
        self.deliver(public=True)
        self.assertEqual(self.dest.read_bytes(), self.payload)
        old = b'OLD_' + self.secret
        self.dest.write_bytes(old)
        self.deliver(public=True, error=b'Existing credential differs')
        self.deliver(public=True, vault_rotate=True)
        self.assertTrue(self.dest.read_bytes() == old)

    def test_key_and_source(self):
        self.deliver(key=False, error=b"Install ")
        self.key.write_text(secrets.token_hex(32))
        self.deliver(error=b"Install ")
        self.file.write_bytes(self.payload)
        self.deliver(error=b"invalid whole-file Vault envelope")
        self.file.parent.rename(self.root / "other")
        self.file.parent.symlink_to(self.root / "other")
        self.deliver(error=b"unsafe Vault source")
        self.assertFalse(self.dest.exists())

    def test_wrong_target(self):
        self.deliver(vault_name="../other", error=b"unapproved credential")
        self.deliver(compose_deployments=[], error=b"unique deployment owner")
        self.deliver(_credential={"dest": "/unexpected"}, error=b"reviewed mapping")
        self.assertFalse(self.dest.exists())

    def test_unsafe_destination(self):
        self.dest.symlink_to(self.key)
        self.deliver(vault_rotate=True, error=b"single-link regular file")
        self.dest.unlink()
        self.dest.mkdir()
        self.deliver(vault_rotate=True, error=b"single-link regular file")
        self.dest.parent.rename(self.root / "outside")
        self.dest.parent.symlink_to(self.root / "outside")
        self.deliver(vault_rotate=True, error=b"root-owned directories")


if __name__ == "__main__":
    unittest.main()
