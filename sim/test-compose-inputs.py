"""No daemon, external application checkout, Vault key or privilege required."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / 'ansible/playbooks/files/compose-inputs.py'
select = runpy.run_path(str(ROOT / 'ansible/filter_plugins/compose_inputs.py'))['compose_inputs']


class Inputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.candidate = self.root / 'candidate'
        self.candidate.mkdir()
        self.env = 'VALUE=private-synthetic-sentinel\n'

    def project(self, name):
        self.dest = self.root / 'live' / name
        self.dest.mkdir(parents=True)
        for f in select(ROOT, name):
            shutil.copyfile(ROOT / 'deployments' / name / f, self.candidate / f)

    def environment(self, extra=''):
        path = self.dest / '.env'
        path.write_text(self.env + extra)
        path.chmod(0o600)

    def inspect(self, failure=None, **overrides):
        result = subprocess.run([sys.executable, INPUTS, self.dest, self.candidate,
                                 '/home/sim/src/garmin-mcp', 'https://test.invalid'],
                                text=True, capture_output=True,
                                env=dict(os.environ, DOCKER_HOST='unix:///nonexistent', **overrides))
        self.assertNotIn('private-synthetic-sentinel', result.stdout + result.stderr)
        if failure:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(failure, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_render_candidates_without_daemon(self):
        for name in ('immich', 'garmin-mcp', 'dev', 'calibre-web', 'send2ereader', 'samba',
                     'syncthing', 'syncthing-three', 'torrents'):
            with self.subTest(name=name):
                self.project(name)
                self.environment("""TUNNEL_ID=fixture
HUB_TUNNEL_ID=fixture
HUB_GITHUB_APP_ID=123
HUB_SECRETS=/home/fixture/hub
OR3_SECRETS=/home/fixture/or3
COMPOSE_PROFILES=tunnel
GIT_USER_NAME=sim
GIT_USER_EMAIL=sim@example.invalid
SMB_PASSWORD=fixture
MCP_BEARER_TOKEN=fixture
MCP_CONSENT_SECRET=fixture
PUBLIC_BASE_URL=https://sim.invalid
SRC_ROOT=/home/fixture/src
CALIBRE_CONFIG=/media/calibre/config
CALIBRE_LIBRARY=/media/calibre/library
PUID=1000
PGID=1000
TZ=UTC
UPLOAD_LOCATION=/media/immich/data
DB_DATA_LOCATION=/media/immich/db
DB_PASSWORD=fixture
DB_DATABASE_NAME=sim
DB_USERNAME=sim
""")
                args = ['docker', 'compose', '--project-directory', self.dest, '-f', self.candidate / 'compose.yaml']
                if name == 'immich':
                    args.extend(['-f', self.candidate / 'compose.override.yaml'])
                env = dict(PATH=os.environ['PATH'], HOME=str(self.root), DOCKER_HOST='unix:///nonexistent')
                rendered = subprocess.run(args + ['config', '--format', 'json'], cwd=self.dest,
                                          env=env, capture_output=True, check=True)
                config = json.loads(rendered.stdout)
                self.assertEqual(config['name'], name)
                services = config['services']
                binds = {v['target']: v for service in services.values() for v in service.get('volumes', [])
                         if v['type'] == 'bind'}
                expected = {}
                if name == 'immich':
                    self.assertEqual(config['volumes']['server-cache']['name'], 'immich_server-cache')
                    self.assertNotIn('/cache', binds)
                    self.assertEqual(binds['/data']['source'], '/media/immich/data')
                    self.assertEqual(binds['/var/lib/postgresql/data']['source'], '/media/immich/db')
                if name == 'garmin-mcp':
                    self.assertEqual(config['volumes']['garmin-tokens']['name'], 'garmin-mcp_garmin-tokens')
                    self.assertEqual(services[name]['build']['context'], '/home/fixture/src/garmin-mcp')
                if name == 'dev':
                    self.assertEqual(config['volumes']['src']['name'], 'dev_src')
                    self.assertEqual(config['volumes']['or3-ssh-host']['name'], 'or3-dev_or3-ssh-host')
                    self.assertEqual(services['cloudflared']['user'], '1001:1001')
                    self.assertEqual(services['cloudflared']['network_mode'], 'service:dev')
                    self.assertFalse(services['dev'].get('ports'))
                if name in ('dev', 'calibre-web', 'send2ereader', 'garmin-mcp'):
                    expected = {'/etc/cloudflared/creds.json': 'tunnel.json',
                                '/etc/cloudflared/config.yml': 'cloudflared.yml'}
                if name == 'samba':
                    expected = {'/etc/samba/smb.conf': 'smb.conf'}
                for target, source in expected.items():
                    self.assertEqual(binds[target]['source'], str(self.dest / source))
                    self.assertTrue(binds[target]['read_only'])
                    self.assertEqual(binds[target]['bind']['selinux'], 'z')
                shutil.rmtree(self.candidate)
                self.candidate.mkdir()

    def test_dev_context(self):
        self.project('dev')
        for override in ('COMPOSE_PROFILES=build', 'COMPOSE_PROFILES=tunnel,build',
                         'export COMPOSE_PROJECT_NAME=other', 'COMPOSE_FILE=other.yaml',
                         'COMPOSE_BAKE=true', 'BUILDX_BAKE_FILE=other', 'DOCKER_CONTEXT=other'):
            self.environment(override + '\n')
            self.inspect('Unexpected Compose override')
        self.environment()
        self.inspect('Unexpected inherited Compose override', COMPOSE_PROFILES='tunnel')
        self.inspect('Unexpected inherited Compose override', COMPOSE_PROJECT_NAME='other')
        self.inspect('Require absolute external dev secret directories')
        keys = self.root / 'external'
        keys.mkdir()
        self.environment(f'HUB_SECRETS={keys}\nOR3_SECRETS={keys}\n'
                         'GIT_USER_NAME=sim\nGIT_USER_EMAIL=sim@example.invalid\nHUB_GITHUB_APP_ID=123\n')
        for name in ('authorized_keys', 'github-app.pem', 'id_ed25519_or3ecr_m'):
            (keys / name).write_text('fixture')
            (keys / name).chmod(0o640)
        inspect = runpy.run_path(str(INPUTS))['inspect']
        regular = inspect.__globals__['regular']

        def remap(path):
            info = regular(path)
            if path.parent == keys:
                return SimpleNamespace(st_uid=1000, st_gid=1001, st_size=info.st_size, st_mode=info.st_mode)
            return info

        inspect.__globals__['regular'] = remap
        self.assertIn('Dockerfile', inspect(self.dest, self.candidate, '-', '-')['changed'])
        with patch.dict(os.environ, HUB_SECRETS='/other'):
            with self.assertRaisesRegex(SystemExit, 'Unexpected effective Compose bind'):
                inspect(self.dest, self.candidate, '-', '-')
        (keys / 'github-app.pem').chmod(0o600)
        with self.assertRaisesRegex(SystemExit, 'Check dev bind'):
            inspect(self.dest, self.candidate, '-', '-')
        self.assertFalse((self.candidate / '.env').exists())
        self.assertFalse((self.candidate / 'tunnel.json').exists())
        args = [sys.executable, 'check.py', '--context']
        subprocess.run(args, cwd=self.candidate, check=True)
        env = self.candidate / '.env'
        for value in ('COMPOSE_PROFILES=tunnel', 'COMPOSE_PROFILES='):
            env.write_text(value + '\n')
            subprocess.run(args, cwd=self.candidate, check=True)
        for value in ('COMPOSE_PROFILES=build', 'COMPOSE_PROJECT_NAME=other', 'COMPOSE_FILE=other.yaml',
                      'BUILDX_BAKE_FILE=other', 'COMPOSE_PROFILES=\nCOMPOSE_PROFILES=tunnel'):
            env.write_text(self.env + value + '\n')
            bad = subprocess.run(args, cwd=self.candidate, text=True, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('Unexpected dev build override', bad.stderr)
            self.assertNotIn('private-synthetic-sentinel', bad.stderr)
        env.unlink()
        (self.candidate / 'Dockerfile.dockerignore').touch()
        bad = subprocess.run(args, cwd=self.candidate, text=True, capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn('Unsafe dev build context', bad.stderr)
        (self.candidate / 'Dockerfile.dockerignore').unlink()
        (self.candidate / '.dockerignore').write_text('*\n!.env\n')
        self.assertNotEqual(subprocess.run(args, cwd=self.candidate, capture_output=True).returncode, 0)

    def test_immich(self):
        self.project('immich')
        self.inspect('Missing credential')
        self.environment('UPLOAD_LOCATION=./data\nDB_DATA_LOCATION=/media/immich/db\n')
        self.inspect('mounted absolute path')
        for upload, db in [('data', 'data/'), ('data', 'data/db'), ('db/uploads', 'db'),
                           ('data', 'data/./db'), ('data', 'db/../other'), ('.', 'db')]:
            self.environment(f'UPLOAD_LOCATION=/media/immich/{upload}\nDB_DATA_LOCATION=/media/immich/{db}\n')
            self.inspect('mounted absolute path' if '..' in db or upload == '.' else 'must be separate')
        self.environment('UPLOAD_LOCATION=/media/immich/photos/library\nDB_DATA_LOCATION=/media/immich/postgres/data\n')
        self.inspect()
        for key in ('UPLOAD_LOCATION', 'DB_DATA_LOCATION'):
            self.inspect('Unexpected effective Compose bind', **{key: '/media/immich/other'})
        self.environment('UPLOAD_LOCATION=/media/immich/data\nDB_DATA_LOCATION=/media/immich/db\n')
        self.assertEqual(self.inspect()['changed'], ['compose.override.yaml', 'compose.yaml'])
        self.assertIn('server-cache:/cache', (self.candidate / 'compose.override.yaml').read_text())
        (self.dest / '.env').chmod(0o644)
        self.inspect('credential ownership')

    def test_calibre(self):
        self.project('calibre-web')
        for config, library in [('typo', 'library'), ('config', 'typo'), ('library', 'config'),
                                ('config', 'config'), ('config/child', 'library')]:
            self.environment(f'CALIBRE_CONFIG=/media/calibre/{config}\nCALIBRE_LIBRARY=/media/calibre/{library}\n')
            self.inspect('Expected exact Calibre mounts')
        self.environment('CALIBRE_CONFIG=/media/calibre/config\nCALIBRE_LIBRARY=/media/calibre/library\n'
                         'PUID=1000\nPGID=1000\nTZ=UTC\nTUNNEL_ID=fixture\n')
        self.inspect('Missing credential: tunnel.json')
        for key in ('CALIBRE_CONFIG', 'CALIBRE_LIBRARY'):
            self.inspect('Unexpected effective Compose bind', **{key: '/media/calibre/other'})

    def test_storage_symlinks(self):
        check = runpy.run_path(str(INPUTS))['storage_binds']
        media = self.root / 'media'
        (media / 'calibre').mkdir(parents=True)
        (media / 'immich').mkdir()
        lstat = Path.lstat

        def mapped(path):
            return lstat(self.root / path.relative_to('/')) if path.is_relative_to('/media') else lstat(path)

        with patch.object(Path, 'lstat', mapped):
            for name, env, links in [
                ('calibre-web', dict(CALIBRE_CONFIG='/media/calibre/config', CALIBRE_LIBRARY='/media/calibre/library'),
                 ['calibre/config', 'calibre/library']),
                ('immich', dict(UPLOAD_LOCATION='/media/immich/photos/data', DB_DATA_LOCATION='/media/immich/db'),
                 ['immich/photos', 'immich/db']),
            ]:
                check(name, env)
                for link in links:
                    (media / link).symlink_to(self.root)
                    with self.assertRaisesRegex(SystemExit, 'symlink'):
                        check(name, env)
                    (media / link).unlink()

    def test_samba(self):
        self.project('samba')
        self.environment('COMPOSE_PROJECT_NAME=other\n')
        self.inspect('Unexpected Compose override')
        self.environment()
        self.assertIn('smb.conf', self.inspect()['changed'])
        (self.dest / 'smb.conf').symlink_to(self.dest / '.env')
        self.inspect('Unsafe deployment file')
        (self.dest / 'smb.conf').unlink()
        (self.dest / 'compose.override.yaml').touch()
        self.inspect('Unexpected deployment files')

    def test_inherited_sidecar_overrides(self):
        for name in ('garmin-mcp', 'calibre-web', 'send2ereader', 'dev'):
            with self.subTest(name=name):
                self.project(name)
                key = 'HUB_TUNNEL_ID' if name == 'dev' else 'TUNNEL_ID'
                self.environment(f'{key}=installed-private-synthetic-sentinel\n' +
                                 ('COMPOSE_PROFILES=tunnel\n' if name == 'dev' else ''))
                self.inspect('Conflicting inherited Compose variable: ' + key,
                             **{key: 'inherited-private-synthetic-sentinel'})
                shutil.rmtree(self.candidate)
                self.candidate.mkdir()

    def test_garmin(self):
        self.project('garmin-mcp')
        self.environment('GARMIN_PASSWORD=private-synthetic-sentinel\n')
        self.inspect('Remove Garmin login credentials')
        self.environment('SRC_ROOT=/other\nPUBLIC_BASE_URL=https://test.invalid\n')
        self.inspect('Stale Garmin')
        self.environment('SRC_ROOT=/home/sim/src\nPUBLIC_BASE_URL=https://test.invalid\nTUNNEL_ID=sim\n')
        for key in ('SRC_ROOT', 'PUBLIC_BASE_URL'):
            for value in ('', 'private-synthetic-sentinel'):
                self.inspect('Conflicting inherited Compose variable: ' + key, **{key: value})
        self.inspect('Missing credential: tunnel.json')
        tunnel = self.dest / 'tunnel.json'
        tunnel.touch(mode=0o600)
        # Remap only the sidecar UID/GID for a non-root filesystem.
        inspect = runpy.run_path(str(INPUTS))['inspect']
        private = inspect.__globals__['private']
        inspect.__globals__['private'] = lambda p, uid, gid=None: private(p, os.getuid(), os.getgid())
        for identity in ('stale', 'sim'):
            tunnel.write_text(json.dumps(dict(AccountTag='fixture', TunnelSecret='private-synthetic-sentinel', TunnelID=identity)))
            args = self.dest, self.candidate, '/home/sim/src/garmin-mcp', 'https://test.invalid'
            if identity == 'stale':
                with self.assertRaisesRegex(SystemExit, 'Stale or incomplete tunnel'):
                    inspect(*args)
            else:
                with patch.dict(os.environ, SRC_ROOT='/home/sim/src', PUBLIC_BASE_URL='https://test.invalid',
                                TUNNEL_ID='sim'):
                    self.assertEqual(inspect(*args)['changed'], ['cloudflared.yml', 'compose.yaml'])
        self.assertIn('garmin-tokens:/data/garminconnect', (self.candidate / 'compose.yaml').read_text())


if __name__ == '__main__':
    unittest.main()
