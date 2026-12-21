"""Exercise signing and renewal in the networkless CI sidecar."""
import json
import runpy
import urllib.request
from datetime import datetime, timedelta, timezone
from io import BytesIO


def reply(req, timeout):
    assert req.get_header("Authorization").startswith("Bearer ")
    if req.get_method() == "GET":
        return BytesIO(b'{"id":42}')
    assert req.full_url == "https://api.github.com/app/installations/42/access_tokens"
    body = json.loads(req.data)
    assert "repositories" not in body
    assert body["permissions"]["contents"] == "write"
    assert body["permissions"]["repository_creation"] == "write"
    assert body["permissions"]["workflows"] == "write"
    assert "administration" not in body["permissions"]
    return BytesIO(json.dumps({
        "repository_selection": "all",
        "token": "fixture",
        "permissions": {**body["permissions"], "metadata": "read"},
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    }).encode())


urllib.request.urlopen = reply
runpy.run_path("/usr/local/bin/github_token.py", run_name="__main__")
