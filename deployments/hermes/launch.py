import ipaddress
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

import yaml


def check_budget(data):
    limit = data.get("limit")
    if (type(limit) not in (float, int) or not 0 < limit <= 10
            or data.get("limit_reset", "unknown") is not None
            or data.get("is_management_key") is not False
            or data.get("is_provisioning_key")):
        raise SystemExit("Require a dedicated non-management key with a non-resetting limit of at most $10")


def install_soul(home, source):
    if not source.is_file():
        return
    target = home / "SOUL.md"
    content = source.read_bytes()
    if target.exists():
        old = target.read_bytes()
        if old == content:
            return
        backup = home / "SOUL.md.original"
        if not backup.exists():
            backup.write_bytes(old)
    tmp = home / "SOUL.md.new"
    tmp.write_bytes(content)
    tmp.replace(target)


def configure(home, url, proxy):
    if not re.fullmatch(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", url):
        raise SystemExit("Expected the Tailscale HTTPS origin without a trailing slash")
    path = home / "config.yaml"
    config = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    config["webapp"] = dict(enabled=True, host="0.0.0.0", port=9120, public_url=url)
    config.setdefault("dashboard", {})["trusted_proxies"] = [proxy]
    config["model"] = dict(provider="openrouter", default="google/gemini-4-hydrogen")
    config.setdefault("security", {})["allow_lazy_installs"] = False
    config.setdefault("agent", {})["disabled_toolsets"] = [
        "computer_use", "connections", "catalog", "kanban",
    ]
    base = ["memory", "session_search", "todo", "clarify", "web", "cronjob"]
    interactive = base + ["delegation", "skills", "browser", "terminal", "file", "code_execution"]
    config["platform_toolsets"] = {
        "cli": interactive,
        "desktop": interactive + ["desktop_ui"],
        "webapp": interactive.copy(),
        "cron": base,
    }
    config.setdefault("kanban", {}).update(dispatch_in_gateway=False, notify_in_gateway=False)
    config.setdefault("delegation", {}).update(
        max_concurrent_children=2, max_spawn_depth=1, max_iterations=12,
        orchestrator_enabled=False, subagent_auto_approve=False, auto_resume=False,
    )
    workspace = home / "workspace"
    workspace.mkdir(mode=0o700, exist_ok=True)
    config.setdefault("terminal", {}).update(backend="local", cwd=str(workspace))
    config.setdefault("browser", {}).update(
        cloud_provider="local", headed=False, user_data_dir="", use_real_profile=False, cdp_url="",
    )
    tmp = home / "config.yaml.new"
    tmp.write_text(yaml.safe_dump(config))
    tmp.replace(path)


if __name__ == "__main__":
    home = Path("/opt/data")
    os.chdir(home)
    if not os.environ.get("OPENROUTER_API_KEY") or not os.environ.get("HERMES_URL"):
        raise SystemExit("Run server-bring-up-hermes.yml first")
    request = Request("https://openrouter.ai/api/v1/key", headers={
        "Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"],
    })
    with urlopen(request, timeout=15) as response:
        check_budget(json.load(response)["data"])
    routes = Path("/proc/net/route").read_text().splitlines()[1:]
    gateway = next(row.split()[2] for row in routes if row.split()[1] == "00000000")
    proxy = str(ipaddress.IPv4Address(bytes.fromhex(gateway)[::-1]))
    configure(home, os.environ["HERMES_URL"], proxy)
    if sys.argv[1:3] == ["gateway", "run"]:
        if not (home / "webapp/sign-in-registration.json").is_file():
            raise SystemExit("Register Webapp sign-in before starting Hermes")
        install_soul(home, Path(__file__).with_name("SOUL.md"))
    os.execv("/opt/hermes/.venv/bin/hermes", ["hermes", *sys.argv[1:]])
