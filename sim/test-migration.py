#!/usr/bin/env python3
"""Exercise the runbook's fish commands on a synthetic Samba installation."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BLOCKS = re.findall(r"```fish\n(.*?)```", (ROOT / "docs/migration.md").read_text(), re.S)


def block(prefix):
    command, = [text for text in BLOCKS if text.startswith(prefix)]
    return command


class Migration(unittest.TestCase):
    def test_fish_syntax(self):
        for commands in BLOCKS:
            subprocess.run(["fish", "--no-config", "-n", "-c", commands], check=True)

    def test_private_comparison(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            private = root / ".config/infra"
            private.mkdir(parents=True, mode=0o700)
            key = private / "vault-password"
            key.write_text(secrets.token_hex(32))
            key.chmod(0o600)
            sentinel = secrets.token_hex(24)
            payload = private / "input"
            payload.write_text(f"SMB_PASSWORD={sentinel}\n")
            payload.chmod(0o600)
            env = {k: v for k, v in os.environ.items() if not k.startswith("ANSIBLE_")}
            env.update(HOME=folder, private=str(private))
            encrypt = block("set pass ~/.config/infra/vault-password\nset out ")
            compare = block("test -s $private/input")
            for attempt in (encrypt, "\n".join(encrypt.splitlines()[:2])):
                result = subprocess.run(["fish", "--no-config", "-c",
                                         "umask 077\n" + attempt + "\nand " + compare],
                                        cwd=root, env=env, capture_output=True, text=True)
                self.assertNotIn(sentinel, result.stdout + result.stderr)
                self.assertEqual(result.returncode, 0 if attempt == encrypt else 1, result.stderr)
                self.assertEqual("matched" in result.stdout, attempt == encrypt)
                check = private / "check"
                self.assertEqual(stat.S_IMODE(check.stat().st_mode), 0o600)
                check.unlink()
                payload.write_text("SMB_PASSWORD=different\n")

    def test_interrupted_switch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            safe = root / "private"
            safe.mkdir(mode=0o700)
            old = root / "home/operator/src/infra/deployments/samba"
            new = root / "opt/infra/samba"
            old.mkdir(parents=True)
            public = ROOT / "deployments/samba"
            for name in ("compose.yaml", "smb.conf"):
                shutil.copyfile(public / name, old / name)
            env = old / ".env"
            env.write_text("SMB_PASSWORD=synthetic-rehearsal-value\n")
            env.chmod(0o600)
            policy = root / "etc/ssh/sshd_config.d/10-infra.conf"
            policy.parent.mkdir(parents=True)
            policy.write_text("# prior local repair\n")
            policy.chmod(0o640)
            os.setxattr(policy, "user.rehearsal", b"before")
            data = root / "media/backup/samba/document"
            data.parent.mkdir(parents=True)
            data.write_text("persistent")
            files = [policy, env, old / "compose.yaml", old / "smb.conf"]

            def metadata(file):
                s = file.stat()
                return (file.read_bytes(), s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode),
                        {key: os.getxattr(file, key) for key in os.listxattr(file)})

            before = [metadata(file) for file in files]
            # Only the stub may handle Docker. No daemon, host checkout or network.
            stub = root / "docker"
            stub.write_text(r"""#!/usr/bin/env python3
import json, os, pathlib, sys
here = pathlib.Path.cwd()
args = sys.argv[1:]
expected = ['compose', '--project-directory', str(here), '-p', 'samba', '-f', 'compose.yaml']
assert args[:len(expected)] == expected
assert here == pathlib.Path(os.environ['OLD'])
assert (here / '.env').read_text() == 'SMB_PASSWORD=synthetic-rehearsal-value\n'
assert './smb.conf:' in (here / 'compose.yaml').read_text()
tail = args[len(expected):]
if tail == ['config', '--quiet']:
    sys.exit(0)
assert tail == ['up', '-d', '--no-build', '--pull', 'never', '--force-recreate', '--no-deps', 'samba']
state = pathlib.Path(os.environ['STATE'])
current = json.loads(state.read_text())
current['samba'] = str(here / 'smb.conf')
state.write_text(json.dumps(current))
""")
            stub.chmod(0o700)
            state = root / "state.json"
            baseline = {"samba": str(old / "smb.conf"), "ionic": "stopped"}
            state.write_text(json.dumps(baseline))
            variables = dict(os.environ, PATH=f"{root}:/usr/bin:/bin", OLD=str(old),
                             STATE=str(state), safe=str(safe))

            def run(script, cwd=root, success=True, stdin=""):
                result = subprocess.run(["fish", "--no-config", "-c", script], cwd=cwd,
                                        env=variables, capture_output=True, text=True, input=stdin)
                self.assertNotIn("synthetic-rehearsal-value", result.stdout + result.stderr)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return result.stdout + result.stderr

            save = block("set archive ")
            setup = "\n".join(save.splitlines()[:2]) + "\n"
            paths = " ".join(str(file.relative_to(root)) for file in files)
            run("umask 077\nset paths " + paths + "\n" + save)
            archive = safe / "before.tar"
            self.assertEqual(stat.S_IMODE(archive.stat().st_mode), 0o600)
            self.assertFalse(new.exists())
            new.mkdir(parents=True)
            shutil.copy2(env, new / ".env")
            candidate = root / "candidate"
            candidate.mkdir()
            for name in ("compose.yaml", "smb.conf"):
                shutil.copyfile(public / name, candidate / name)
            inspect = [sys.executable, ROOT / "ansible/playbooks/files/compose-inputs.py",
                       new, candidate, "", ""]
            shutil.copyfile(candidate / "compose.yaml", new / "compose.yaml")
            (new / "compose.yaml").chmod(0o644)
            plan = subprocess.check_output(inspect, text=True)
            self.assertEqual(json.loads(plan)["changed"], ["smb.conf"])
            self.assertEqual(json.loads(state.read_text()), baseline)
            shutil.copyfile(candidate / "smb.conf", new / "smb.conf")
            (new / "smb.conf").chmod(0o644)
            self.assertEqual(json.loads(subprocess.check_output(inspect))["changed"], [])
            state.write_text(json.dumps({**baseline, "samba": str(new / "smb.conf")}))
            policy.write_text("# replaced\n")
            policy.chmod(0o644)
            os.setxattr(policy, "user.rehearsal", b"changed")
            env.unlink()
            check = setup + "tar $attrs -df $archive"
            self.assertIn("10-infra.conf", run(check, success=False))
            recover = setup + block("sha256sum -c ")
            original = archive.read_bytes()
            archive.write_bytes(original + b"corruption")
            self.assertIn("FAILED", run(recover, success=False))
            self.assertFalse(env.exists())
            archive.write_bytes(original)
            run(recover)
            self.assertEqual([metadata(file) for file in files], before)
            validate = block("read -P 'Recorded absolute")
            rollback = validate + "and " + block("test (pwd -P)")
            run(rollback, cwd=new, success=False, stdin=f"{old}\n")
            self.assertEqual(json.loads(state.read_text())["samba"], str(new / "smb.conf"))
            self.assertIn("recreated", run(rollback, cwd=old, stdin=f"{old}\n"))
            self.assertEqual(json.loads(state.read_text()), baseline)
            new.rename(safe / "quarantined")
            self.assertFalse(new.exists())
            self.assertEqual(data.read_text(), "persistent")
            run(check)


if __name__ == "__main__":
    unittest.main()
