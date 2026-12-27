"""Exercise sidecar creation with disposable controller and local API stand-ins."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Tunnel(unittest.TestCase):
    def test_capture(self):
        api = runpy.run_path(str(ROOT / 'sim/cloudflare/mock_api.py'))
        state = api['STATE']
        server = api['ThreadingHTTPServer'](('127.0.0.1', 0), api['Handler'])
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        private = home / '.config/infra'
        private.mkdir(parents=True, mode=0o700)
        token = home / 'token'
        token.write_text(api['TOKEN'])
        token.chmod(0o600)
        target = home / 'target.json'
        inventory = home / 'inventory'
        inventory.write_text('[fleet]\nsim ansible_connection=local\n[containerized]\nsim\n')
        project = 'deployments/garmin-mcp'
        shutil.copytree(ROOT / project, home / project, ignore=shutil.ignore_patterns('.env', '*.json'))
        for args in [('init', '-q'), ('add', 'deployments')]:
            subprocess.run(['git', *args], cwd=home, check=True)
        subprocess.run(['git', '-c', 'user.name=Sim', '-c', 'user.email=sim@example.invalid',
                        'commit', '-qm', 'public files'], cwd=home, check=True)

        def play(create=False, check=False, failure=None):
            extra = dict(control_checkout=str(home), ansible_become=False, deployment='garmin-mcp',
                         compose_deployments=['garmin-mcp'], dns_zone='gsrpi.uk',
                         cf_api_token_file=str(token), cf_creds_path=str(target), new_tunnel=create,
                         cf_api=f'http://127.0.0.1:{server.server_port}/client/v4')
            cmd = ['ansible-playbook', '-i', inventory, 'playbooks/cloudflare/deployment-tunnel.yml',
                   '-e', json.dumps(extra), '--diff', '-v']
            run = subprocess.run(cmd + (['--check'] if check else []), cwd=ROOT / 'ansible',
                                 env=dict(os.environ, HOME=str(home), NO_PROXY='127.0.0.1'),
                                 text=True, capture_output=True, timeout=480)
            log = run.stdout + run.stderr
            for secret in [api['TOKEN'], *state['tunnel_secrets'].values()]:
                if secret in log:
                    self.fail('credential in output')
            if failure:
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(failure, log[-2500:])
            else:
                self.assertEqual(run.returncode, 0, log[-2000:])

        play(check=True)
        play(failure='Missing installed tunnel.json')
        self.assertFalse(state['tunnels'])
        self.assertFalse(list(private.iterdir()))
        play(create=True)
        self.assertFalse(target.exists())
        directory, = private.iterdir()
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        for f in ('secret', 'tunnel.json'):
            self.assertEqual((directory / f).stat().st_mode & 0o777, 0o600)
        data = json.loads((directory / 'tunnel.json').read_text())
        self.assertTrue(data['TunnelSecret'] == (directory / 'secret').read_text() == state['tunnel_secrets'][data['TunnelID']])
        shutil.copy(directory / 'tunnel.json', target)
        play()
        self.assertEqual(len(state['tunnels']), 1)
        self.assertEqual(len(state['dns_writes']), 1)


if __name__ == '__main__':
    unittest.main()
