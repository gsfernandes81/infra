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
    assert set(body["repositories"]) == {
        "infra", "destiny-director", "or3", "dossier", "nibbles", "claude-sessions",
        "ionic-traces", "bewitch", "zwana-quota", "opencode-notes",
    }
    assert body["permissions"]["contents"] == "write"
    assert body["permissions"]["repository_creation"] == "write"
    assert not {"administration", "workflows"} & body["permissions"].keys()
    return BytesIO(json.dumps({
        "repositories": [{"full_name": f"gsfernandes81/{r}"} for r in body["repositories"]],
        "token": "fixture",
        "permissions": {**body["permissions"], "metadata": "read"},
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    }).encode())


urllib.request.urlopen = reply
runpy.run_path("/usr/local/bin/github_token.py", run_name="__main__")
