"""Read rendered Compose privately on stdin. Never print its environment."""
import json
import os
from pathlib import Path
import re
import sys

if sys.argv[1:] == ['--context']:
    inputs = ['entrypoint.sh', 'dev-health', 'dev-setup', 'ssh_config', 'sshd_config',
              'github_token.py', 'gh', 'install-gitleaks']
    if (Path('.dockerignore').read_text().splitlines() != ['*', *('!' + f for f in inputs)]
            or Path('Dockerfile.dockerignore').exists()
            or any(not Path(f).is_file() or Path(f).is_symlink() or Path(f).stat().st_nlink != 1
                   for f in inputs + ['Dockerfile', '.dockerignore'])):
        sys.exit('Unsafe dev build context')
    # make build and dev/start.yml can run independently of the deploy play.
    if set(os.environ).intersection({'COMPOSE_PROJECT_NAME', 'COMPOSE_FILE', 'COMPOSE_PROFILES',
                                     'COMPOSE_ENV_FILES', 'COMPOSE_DISABLE_ENV_FILE'}):
        sys.exit('Unexpected inherited Compose override')
    env = Path('.env')
    if env.is_symlink():
        sys.exit('Unsafe dev environment file')
    if env.exists():
        seen = set()
        for line in env.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            assignment = re.fullmatch(r'\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=(.*)', line)
            if not assignment:
                sys.exit('Expected simple dev environment assignments')
            key, value = assignment.groups()
            if key in seen or (key.startswith(('COMPOSE_', 'DOCKER_', 'BUILDX_', 'BUILDKIT_'))
                               and not (key == 'COMPOSE_PROFILES' and value in ('', 'tunnel'))):
                sys.exit('Unexpected dev build override or duplicate assignment')
            seen.add(key)
    sys.exit(0)

services = json.load(sys.stdin)["services"]
if "cloudflared" in services and services["cloudflared"]["command"][-1] == "run":
    sys.exit("Set HUB_TUNNEL_ID before enabling the tunnel profile")
for service in services.values():
    for mount in service.get("volumes", []):
        if mount["type"] == "bind":
            path = Path(mount["source"])
            if not path.is_file() or not path.stat().st_size:
                sys.exit(f"Missing or empty bind input: {path}")
