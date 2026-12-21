"""Refresh the workspace's GitHub App installation token outside the workspace."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

OWNER = "gsfernandes81"
REPOS = Path(__file__).with_name("repos").read_text().split()
TOKEN = Path.home() / ".github-token/token"
PERMISSIONS = {
    "contents": "write", "pull_requests": "write", "issues": "write",
    "repository_creation": "write", "actions": "read", "checks": "read",
    "statuses": "read",
}


def encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def app_jwt():
    now = int(time.time())
    claims = {"iss": os.environ["HUB_GITHUB_APP_ID"], "iat": now - 60, "exp": now + 540}
    header = encode(b'{"alg":"RS256","typ":"JWT"}')
    data = f"{header}.{encode(json.dumps(claims).encode())}"
    signature = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", "/run/github-app.pem", "-binary"],
        input=data.encode(), capture_output=True, check=True, timeout=10,
    )
    return f"{data}.{encode(signature.stdout)}"


def request(jwt, path, body=None):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {jwt}", "Content-Type": "application/json",
                 "Accept": "application/vnd.github+json", "User-Agent": "infra-dev"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def refresh():
    jwt = app_jwt()
    installation = request(jwt, f"/repos/{OWNER}/infra/installation")["id"]
    result = request(jwt, f"/app/installations/{installation}/access_tokens",
                     {"repositories": REPOS, "permissions": PERMISSIONS})
    scope = {r["full_name"] for r in result["repositories"]}
    granted = result["permissions"].copy()
    if granted.get("metadata") == "read":
        del granted["metadata"]
    if scope != {f"{OWNER}/{repo}" for repo in REPOS} or granted != PERMISSIONS:
        raise ValueError("Unexpected GitHub App scope")
    expiry = datetime.fromisoformat(result["expires_at"].replace("Z", "+00:00")).timestamp()
    if not result["token"] or expiry < time.time() + 3000:
        raise ValueError("Invalid installation token or lifetime")
    tmp = TOKEN.with_suffix(".new")
    tmp.write_text(result["token"])
    tmp.replace(TOKEN)


def serve():
    os.umask(0o077)
    while True:
        try:
            refresh()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            # Never log request headers, the response or the signing command's output.
            print("GitHub token refresh failed:", type(exc).__name__, getattr(exc, "code", ""),
                  file=sys.stderr, flush=True)
            time.sleep(120)
        else:
            time.sleep(1800)


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        sys.exit(0 if TOKEN.is_file() and TOKEN.stat().st_size
                 and time.time() - TOKEN.stat().st_mtime < 2700 else 1)
    serve()
