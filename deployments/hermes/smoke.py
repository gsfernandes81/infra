import errno
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from time import sleep

assert os.getuid() == 10000
assert os.getpid() != 1
assert int(Path("/proc/self/status").read_text().split("CapBnd:")[1].split()[0], 16) == 0
sys.path.insert(0, str(Path(__file__).parent))
import actual

sys.modules["launch"] = actual
from test_trial import Trial

if not unittest.main(argv=[sys.argv[0]], exit=False).result.wasSuccessful():
    sys.exit(1)

for address in ("192.168.86.1", "100.100.100.100", "172.17.0.1", "169.254.169.254"):
    try:
        socket.create_connection((address, 443), timeout=2)
    except OSError as error:
        if error.errno != errno.ECONNREFUSED:
            raise
    else:
        sys.exit(f"private address allowed: {address}")
with socket.create_connection(("openrouter.ai", 443), timeout=10):
    pass
home = Path("/opt/data")
os.chdir(home)
actual.configure(home, os.environ["HERMES_URL"], "172.17.0.1")
sys.path.insert(0, "/opt/hermes")
from browser.launcher import launch_chromium, stop_browser
from tools.toolsets import _get_platform_tools, _select_tool_names, resolve_toolset

config = actual.yaml.safe_load((home / "config.yaml").read_text())
disabled = config["agent"]["disabled_toolsets"]
web = {"web_search", "web_extract"}
interactive = {"terminal", "process_manage", "read_file", "write_file", "execute_code",
               "delegate_task", "skill_manage", "browser_exec"}
for platform in config["platform_toolsets"]:
    enabled = _get_platform_tools(config, platform)
    selected = _select_tool_names(sorted(enabled), disabled, quiet_mode=True)
    assert web <= selected, (platform, web - selected)
    for group in disabled:
        assert selected.isdisjoint(resolve_toolset(group)), (platform, group)
    if platform == "cron":
        assert selected.isdisjoint(interactive), selected & interactive
    else:
        assert interactive <= selected, (platform, interactive - selected)

assert "desktop_preview" in _select_tool_names(["desktop_ui"], disabled, quiet_mode=True)
assert web.isdisjoint(_select_tool_names(["web"], disabled + ["debugging"], quiet_mode=True))

browser, error = launch_chromium("trial-smoke", headed=False)
assert browser is not None, error
stop_browser("trial-smoke")

registration = home / "webapp/sign-in-registration.json"
registration.parent.mkdir(exist_ok=True)
registration.write_text(json.dumps(dict(
    own_client=True, client_id="agent:ci", portal="https://portal.nousresearch.com",
    callback=os.environ["HERMES_URL"] + "/auth/callback",
)))
gateway = subprocess.Popen(["/opt/hermes/.venv/bin/hermes", *sys.argv[1:]])
try:
    for _ in range(90):
        if gateway.poll() is not None:
            sys.exit("Gateway exited before serving the Webapp")
        probe = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                                "--max-time", "2", "http://127.0.0.1:9120/api/auth/me"],
                               stdout=subprocess.PIPE)
        if probe.returncode == 0 and probe.stdout != b"503":
            if probe.stdout != b"401":
                sys.exit(f"Expected sign-in gate, got {probe.stdout}")
            break
        sleep(1)
    else:
        subprocess.run(["curl", "-sS", "http://127.0.0.1:9120/api/auth/me"])
        sys.exit("Gateway did not become ready")
finally:
    gateway.terminate()
    gateway.wait(timeout=30)
