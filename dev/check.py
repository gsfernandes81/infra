"""Read rendered Compose privately on stdin. Never print its environment."""
import json
from pathlib import Path
import sys

services = json.load(sys.stdin)["services"]
if "cloudflared" in services and services["cloudflared"]["command"][-1] == "run":
    sys.exit("Set HUB_TUNNEL_ID before enabling the tunnel profile")
for service in services.values():
    for mount in service.get("volumes", []):
        if mount["type"] == "bind":
            path = Path(mount["source"])
            if not path.is_file() or not path.stat().st_size:
                sys.exit(f"Missing or empty bind input: {path}")
