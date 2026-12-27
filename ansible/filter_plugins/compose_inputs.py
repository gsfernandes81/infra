"""Only public, tracked build and runtime inputs cross this boundary."""
from pathlib import Path
import subprocess


DEV = ['Dockerfile', '.dockerignore', 'Makefile', 'check.py', 'entrypoint.sh',
       'dev-health', 'dev-setup', 'ssh_config', 'sshd_config', 'github_token.py',
       'gh', 'install-gitleaks']


def compose_inputs(root, name):
    root = Path(root).resolve()
    folder = root / ('dev' if name == 'dev' else 'deployments/' + name)
    if (root / 'deployments' / name).resolve() != folder:
        raise ValueError('unexpected deployment symlink')
    files = ['compose.yaml']
    if name == 'immich':
        files.append('compose.override.yaml')
    if name == 'samba':
        files.append('smb.conf')
    if name in ('dev', 'calibre-web', 'send2ereader', 'garmin-mcp'):
        files.append('cloudflared.yml')
    if name == 'dev':
        files.extend(DEV)
        if (folder / '.dockerignore').read_text().splitlines() != ['*', *('!' + f for f in DEV[4:])]:
            raise ValueError('unexpected dev build allowlist')
    for f in files:
        path = folder / f
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError('unsafe deployment input')
    subprocess.run(['git', 'ls-files', '--error-unmatch', '--', *files], cwd=folder,
                   stdout=subprocess.DEVNULL, check=True)
    return files


class FilterModule:
    def filters(self):
        return {'compose_inputs': compose_inputs}
