#!/usr/bin/env python3
"""Check private inputs locally. Return only public file names and directory state."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


def require(test, reason):
    if not test:
        sys.exit(reason)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Unsafe deployment file')
    return info


def private(path, uid, gid=None):
    require(path.exists(), 'Missing credential: ' + path.name)
    info = regular(path)
    require(info.st_uid == uid and info.st_gid == (uid if gid is None else gid) and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_size, 'Check credential ownership, size and mode: ' + path.name)
    return path.read_text()


def storage_binds(name, env):
    if name == 'calibre-web':
        binds = {('calibre-web', '/config'): '/media/calibre/config',
                 ('calibre-web', '/books'): '/media/calibre/library'}
        require(env.get('CALIBRE_CONFIG') == binds[name, '/config'] and
                env.get('CALIBRE_LIBRARY') == binds[name, '/books'], 'Expected exact Calibre mounts')
    else:
        upload = env.get('UPLOAD_LOCATION', '')
        db = env.get('DB_DATA_LOCATION', '')
        binds = {('immich-server', '/data'): upload, ('database', '/var/lib/postgresql/data'): db}
        for value in binds.values():
            require(re.fullmatch(r'/media/immich/[A-Za-z0-9_./-]+', value)
                    and '..' not in Path(value).parts and Path('/media/immich') in Path(value).parents,
                    'Expected mounted absolute path')
        require(not Path(upload).is_relative_to(db) and not Path(db).is_relative_to(upload),
                'Immich upload and database directories must be separate')
    for value in binds.values():
        path = Path(value)
        for component in [*reversed(path.parents), path]:
            try:
                info = component.lstat()
            except FileNotFoundError:
                break  # A new Immich directory can be created on the guarded mount.
            require(stat.S_ISDIR(info.st_mode), 'Unsafe storage directory or symlink')
    return binds


def check_rendered(dest, candidate, env, binds):
    # Shell variables outrank .env. Keep both config and diagnostics private.
    cmd = ['docker', 'compose', '--project-directory', dest, '-f', candidate / 'compose.yaml']
    if dest.name == 'immich':
        cmd.extend(['-f', candidate / 'compose.override.yaml'])
    result = subprocess.run(cmd + ['config', '--format', 'json'], cwd=dest, capture_output=True)
    require(result.returncode == 0, 'Cannot render candidate Compose configuration')
    config = json.loads(result.stdout)
    require(config.get('name') == dest.name, 'Unexpected effective Compose identity')
    services = config.get('services', {})
    if dest.name == 'dev':
        require(('cloudflared' in services) == (env.get('COMPOSE_PROFILES') == 'tunnel'),
                'Unexpected effective dev profile')
    for (service, target), source in binds.items():
        volumes = services.get(service, {}).get('volumes', [])
        require([v.get('source') for v in volumes if v.get('target') == target and v.get('type') == 'bind']
                == [str(Path(source))], 'Unexpected effective Compose bind')


def inspect(dest, candidate, garmin_src, garmin_url):
    uid, gid = os.geteuid(), os.getegid()
    name = dest.name
    directories = []
    for folder in [dest.parent.parent, dest.parent, dest]:
        if not os.path.lexists(folder):
            require(folder != dest.parent.parent, 'Missing installation parent')
            directories.append(str(folder))
            continue
        info = folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022,
                'Unsafe deployment directory')
    changed = []
    allowed = {'.env', 'tunnel.json'}
    for path in candidate.iterdir():
        allowed.add(path.name)
        live = dest / path.name
        if os.path.lexists(live):
            info = regular(live)
            if (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (uid, gid, 0o644) and live.read_bytes() == path.read_bytes():
                continue
        changed.append(path.name)
    observed = {}
    if dest.exists():
        require(all(p.name in allowed for p in dest.iterdir()),
                'Unexpected deployment files; review overrides and build inputs')
        # Detect intervening edits while the operator is reading the plan. Keep
        # only transient inode metadata; never hash or emit credential contents.
        for path in dest.iterdir():
            info = regular(path)
            observed[path.name] = [info.st_ino, info.st_ctime_ns]
    env = {}
    if name in ('samba', 'immich', 'dev', 'calibre-web', 'garmin-mcp', 'send2ereader', 'torrents') or os.path.lexists(dest / '.env'):
        for line in private(dest / '.env', uid, gid).splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            match = re.fullmatch(r'\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=(.*)', line)
            require(match, 'Use one simple assignment per environment line')
            key, value = match.groups()
            require(key not in env and (not key.startswith(('COMPOSE_', 'DOCKER_', 'BUILDX_', 'BUILDKIT_')) or
                    (name == 'dev' and key == 'COMPOSE_PROFILES' and value in ('', 'tunnel'))),
                    'Unexpected Compose override or duplicate assignment')
            env[key] = value.strip()
    require(not {'COMPOSE_FILE', 'COMPOSE_PROJECT_NAME', 'COMPOSE_ENV_FILES', 'COMPOSE_DISABLE_ENV_FILE',
                 'COMPOSE_PROFILES'}.intersection(os.environ), 'Unexpected inherited Compose override')
    # Compose gives inherited values precedence over the installed assignments.
    protected = ['SRC_ROOT', 'PUBLIC_BASE_URL'] if name == 'garmin-mcp' else []
    tunnel_key = None
    if (candidate / 'cloudflared.yml').exists() and (name != 'dev' or env.get('COMPOSE_PROFILES')):
        tunnel_key = 'HUB_TUNNEL_ID' if name == 'dev' else 'TUNNEL_ID'
        protected.append(tunnel_key)
    for key in protected:
        require(key not in os.environ or os.environ[key] == env.get(key),
                'Conflicting inherited Compose variable: ' + key)
    binds = {}
    if name == 'dev':
        # The workspace and its token helper both run as 1001:1001. Docker resolves
        # the parent directories as root; the bind itself must be readable by 1001.
        external = {
            'HUB_SECRETS': [
                ('authorized_keys', 'dev', '/run/dev-keys'),
                ('github-app.pem', 'github', '/run/github-app.pem'),
            ],
            'OR3_SECRETS': [
                ('authorized_keys', 'dev', '/run/or3-keys'),
                ('id_ed25519_or3ecr_m', 'dev', '/run/vessel-key'),
            ],
        }
        for key, entries in external.items():
            folder = Path(env.get(key, ''))
            require(folder.is_absolute() and folder.resolve() == folder and not folder.is_relative_to(dest),
                    'Require absolute external dev secret directories')
            for filename, service, target in entries:
                binds[service, target] = folder / filename
                info = regular(folder / filename)
                read = 0o400 if info.st_uid == 1001 else 0o040 if info.st_gid == 1001 else 0
                require(info.st_size and info.st_mode & read and not info.st_mode & 0o007,
                        'Check dev bind size, owner and permissions for UID/GID 1001')
    if name == 'garmin-mcp':
        require(not {'GARMIN_PASSWORD', 'GARMIN_EMAIL'}.intersection(env), 'Remove Garmin login credentials')
        require(env.get('SRC_ROOT', '') + '/garmin-mcp' == garmin_src and env.get('PUBLIC_BASE_URL') == garmin_url,
                'Stale Garmin source path or public URL')
    if name in ('immich', 'calibre-web'):
        binds = storage_binds(name, env)
    if binds:
        check_rendered(dest, candidate, env, binds)
    if tunnel_key:
        tunnel = json.loads(private(dest / 'tunnel.json', 1001 if name == 'dev' else 65532))
        require(tunnel.get('TunnelSecret') and tunnel.get('AccountTag') and tunnel.get('TunnelID')
                and tunnel['TunnelID'] == env.get(tunnel_key), 'Stale or incomplete tunnel credentials')
    return dict(changed=sorted(changed), directories=directories, uid=uid, gid=gid, observed=observed)


if __name__ == '__main__':
    try:
        print(json.dumps(inspect(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])))
    except (OSError, ValueError, TypeError, AttributeError):
        sys.exit('Unreadable or malformed deployment input')
