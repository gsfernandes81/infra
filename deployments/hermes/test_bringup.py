import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[2]
PLAY = ROOT / "ansible/playbooks/server-bring-up-hermes.yml"


class BringUp(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.project = self.base / "deployments/hermes"
        self.project.mkdir(parents=True)
        (self.project / "compose.yaml").write_bytes((Path(__file__).parent / "compose.yaml").read_bytes())
        link = self.base / "hosts/one/hermes"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.project)
        (self.base / "inventory").write_text(
            f"[fleet]\none ansible_connection=local infra_checkout={self.base}\n[containerized]\none\n"
        )
        self.stub("git", """
case "$*" in
    *rev-parse*) echo 1111111111111111111111111111111111111111;;
    *pull*) echo "Already up to date.";;
    *status*) exit 0;;
    *) exit 1;;
esac""")
        self.stub("docker", """
case "$*" in
    "compose version --short") echo 5.6.1;;
    "volume ls"*) if test -d "$STUB/data"; then echo "$STUB/data"; fi;;
    "compose config --format json") echo '{}';;
    *) exit 1;;
esac""")
        self.stub("tailscale", """
case "$*" in
    "status --json") echo '{"Self":{"DNSName":"one.example.ts.net."},"BackendState":"Running"}';;
    "serve status --json") cat "$STUB/routes";;
    *) exit 1;;
esac""")

    def stub(self, name, body):
        path = self.base / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def check(self, routes, failure=None):
        (self.base / "routes").write_text(json.dumps(routes))
        variables = dict(ansible_become=False, control_checkout=str(self.base),
                         ansible_python_interpreter=sys.executable)
        result = subprocess.run(
            ["ansible-playbook", "-i", "inventory", str(PLAY), "--check", "-e", json.dumps(variables)],
            cwd=self.base, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90,
            env={**os.environ, "STUB": str(self.base), "PATH": f"{self.base}:{os.environ['PATH']}"},
        )
        self.assertNotIn("sk-or-stub", result.stdout)
        if failure:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(failure, result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("one/hermes: the plan waits", result.stdout)

    def test_empty(self):
        self.check(None)
        self.assertFalse((self.project / ".env").exists())

    def test_existing(self):
        webapp = self.base / "data/webapp"
        webapp.mkdir(parents=True)
        (webapp / "sign-in-registration.json").write_text("{}")
        env = self.project / ".env"
        env.write_text("HERMES_URL=https://one.example.ts.net\nOPENROUTER_API_KEY=sk-or-stub\n")
        env.chmod(0o600)
        web = {"Handlers": {"/": {"Proxy": "http://127.0.0.1:9120"}}}
        self.check({"TCP": {"443": {"HTTPS": True}}, "Web": {"one.example.ts.net:443": web}})

    def test_conflict(self):
        self.check({"TCP": {"443": {"HTTPS": True}}}, "Existing Serve or Funnel configuration differs")

    def test_funnel(self):
        self.check({"AllowFunnel": {"one.example.ts.net:443": True}},
                   "Existing Serve or Funnel configuration differs")


if __name__ == "__main__":
    unittest.main()
