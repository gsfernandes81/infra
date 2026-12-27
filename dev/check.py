"""Read rendered Compose privately on stdin. Never print its environment."""
import json
from pathlib import Path
import sys

if sys.argv[1:] == ['--context']:
    inputs = ['entrypoint.sh', 'dev-health', 'dev-setup', 'ssh_config', 'sshd_config',
              'github_token.py', 'gh', 'install-gitleaks']
    if (Path('.dockerignore').read_text().splitlines() != ['*', *('!' + f for f in inputs)]
            or Path('Dockerfile.dockerignore').exists()
            or any(not Path(f).is_file() or Path(f).is_symlink() or Path(f).stat().st_nlink != 1
                   for f in inputs + ['Dockerfile', '.dockerignore'])):
        sys.exit('Unsafe dev build context')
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
