import os
from pathlib import Path
import socket
import subprocess
import sys
import unittest

assert os.getuid() == 10000
assert int(Path("/proc/self/status").read_text().split("CapBnd:")[1].split()[0], 16) == 0
sys.path.insert(0, str(Path(__file__).parent))
import actual

sys.modules["launch"] = actual
from test_trial import Trial

if not unittest.main(exit=False).result.wasSuccessful():
    sys.exit(1)

for address in ("192.168.86.1", "100.100.100.100", "172.17.0.1", "169.254.169.254"):
    try:
        socket.create_connection((address, 443), timeout=2)
    except OSError as error:
        if error.errno != 111:
            raise
    else:
        sys.exit(f"private address allowed: {address}")
with socket.create_connection(("openrouter.ai", 443), timeout=10):
    pass
actual.configure(Path("/opt/data"), os.environ["HERMES_URL"], "172.17.0.1")
subprocess.run(["/opt/hermes/.venv/bin/hermes", "--version"], check=True)
