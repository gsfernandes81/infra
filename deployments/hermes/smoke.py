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
from tools.toolsets import _select_tool_names, resolve_toolset

config = actual.yaml.safe_load((home / "config.yaml").read_text())
disabled = config["agent"]["disabled_toolsets"]
web = {"web_search", "web_extract"}
for platform, enabled in config["platform_toolsets"].items():
    selected = _select_tool_names(enabled, disabled, quiet_mode=True)
    assert web <= selected, (platform, web - selected)
    for group in ("terminal", "file", "browser", "code_execution"):
        assert selected.isdisjoint(resolve_toolset(group)), (platform, group)

assert _select_tool_names(["debugging"], disabled, quiet_mode=True) == web
assert web.isdisjoint(_select_tool_names(["web"], disabled + ["debugging"], quiet_mode=True))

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
