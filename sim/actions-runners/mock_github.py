#!/usr/bin/env python3
"""Stand-in for the parts of GitHub's repository runner API used by the simulation.

It answers the admin API in GitHub's JSON shapes, issues short-lived registration and
removal tokens, verifies that a configuration request carries one, and mutates a
small in-memory runner table. The fake podman in sim/actions-runners/fakebin calls the
/__config and /__remove endpoints (as the real runner listener calls GitHub). The
control endpoint lets run-sim.sh flip visibility, labels, busy state and refusals.
No network outside 127.0.0.1, no real GitHub, no persistent state.
"""

from __future__ import annotations

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ADMIN_TOKEN = "sim-admin-token-9f3a1c-secret-marker"
LOCK = threading.Lock()
STATE = {
    "repos": {},
    "tokens": {},
    "seq": 0,
    "requests": [],
    "token_requests": 0,
    "registration_writes": 0,
    "removal_writes": 0,
    "control": {
        "refuse_token": {},
        "refuse_config": None,
        "refuse_config_name": None,
        "refuse_remove": None,
    },
}
REPO_PATH = re.compile(r"^/repos/([^/]+/[^/]+)(/.*)?$")


def default_state() -> None:
    STATE["repos"] = {
        "acme/private-a": {
            "id": 101,
            "full_name": "acme/private-a",
            "private": True,
            "visibility": "private",
            "runners": {},
        },
        "acme/private-b": {
            "id": 102,
            "full_name": "acme/private-b",
            "private": True,
            "visibility": "private",
            "runners": {},
        },
    }
    STATE["tokens"] = {}
    STATE["seq"] = 0
    STATE["requests"] = []
    STATE["token_requests"] = 0
    STATE["registration_writes"] = 0
    STATE["removal_writes"] = 0
    STATE["control"] = {"refuse_token": {}, "refuse_config": None, "refuse_config_name": None, "refuse_remove": None}


def public_runner(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "os": r.get("os", "linux"),
        "status": r.get("status", "online"),
        "busy": bool(r.get("busy", False)),
        "labels": [
            {"id": i + 1, "name": name, "type": "custom" if name not in ("self-hosted", "Linux", "ARM64", "X64") else "read-only"}
            for i, name in enumerate(r.get("labels", []))
        ],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "sim-github/1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, status: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def authorized(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {ADMIN_TOKEN}"

    def record(self, method: str, path: str):
        STATE["requests"].append(f"{method} {path}")

    def do_GET(self):
        with LOCK:
            self._do_GET()

    def _do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/__state":
            self.send_json(200, STATE)
            return
        self.record("GET", path)
        if path == "/user":
            if not self.authorized():
                self.send_json(401, {"message": "Bad credentials"})
                return
            self.send_json(200, {"login": "sim-control", "id": 1})
            return
        m = REPO_PATH.match(path)
        if not m:
            self.send_json(404, {"message": "Not Found"})
            return
        if not self.authorized():
            self.send_json(401, {"message": "Bad credentials"})
            return
        name, rest = m.group(1), m.group(2) or ""
        repo = STATE["repos"].get(name)
        if repo is None:
            self.send_json(404, {"message": "Not Found"})
            return
        if rest == "":
            self.send_json(
                200,
                {
                    "id": repo["id"],
                    "full_name": repo["full_name"],
                    "private": repo["private"],
                    "visibility": repo.get("visibility", "private"),
                },
            )
            return
        if rest == "/actions/runners":
            runners = [public_runner(r) for r in repo["runners"].values()]
            self.send_json(200, {"total_count": len(runners), "runners": runners})
            return
        self.send_json(404, {"message": "Not Found"})

    def do_POST(self):
        with LOCK:
            self._do_POST()

    def _do_POST(self):
        path = self.path.split("?", 1)[0]
        data = self.read_json()
        if path == "/__control":
            self.control(data)
            return
        if path == "/__config":
            self.runner_config(data)
            return
        if path == "/__remove":
            self.runner_remove(data)
            return
        self.record("POST", path)
        if not self.authorized():
            self.send_json(401, {"message": "Bad credentials"})
            return
        m = REPO_PATH.match(path)
        if not m:
            self.send_json(404, {"message": "Not Found"})
            return
        name, rest = m.group(1), m.group(2) or ""
        repo = STATE["repos"].get(name)
        if repo is None:
            self.send_json(404, {"message": "Not Found"})
            return
        kind = None
        if rest == "/actions/runners/registration-token":
            kind = "registration"
        elif rest == "/actions/runners/remove-token":
            kind = "remove"
        if kind is None:
            self.send_json(404, {"message": "Not Found"})
            return
        refuse = STATE["control"].get("refuse_token", {}).get(kind)
        if refuse:
            self.send_json(403, {"message": refuse})
            return
        STATE["token_requests"] += 1
        STATE["seq"] += 1
        token = f"SIMTOKEN-{kind}-{repo['id']}-{STATE['seq']}-secret-marker"
        STATE["tokens"][token] = {"repo": name, "kind": kind, "used": False}
        self.send_json(201, {"token": token, "expires_at": "2026-12-22T21:00:00Z"})

    def control(self, data: dict):
        action = data.get("action")
        if action == "reset":
            default_state()
        elif action == "set_repo":
            name = data["full_name"]
            if data.get("delete"):
                STATE["repos"].pop(name, None)
            elif name in STATE["repos"]:
                for key in ("id", "private", "visibility"):
                    if key in data:
                        STATE["repos"][name][key] = data[key]
            else:
                STATE["repos"][name] = {
                    "id": data.get("id", 999),
                    "full_name": name,
                    "private": data.get("private", True),
                    "visibility": data.get("visibility", "private"),
                    "runners": {},
                }
        elif action == "set_runner":
            repo = STATE["repos"].get(data["repo"])
            if repo is None:
                self.send_json(404, {"message": "no such repo"})
                return
            name = data["name"]
            runner = repo["runners"].get(name)
            if runner is None:
                runner = {"id": data.get("id", 9000 + len(repo["runners"])), "name": name}
                repo["runners"][name] = runner
            if "busy" in data:
                runner["busy"] = bool(data["busy"])
            if "status" in data:
                runner["status"] = data["status"]
            if "labels" in data:
                runner["labels"] = list(data["labels"])
            else:
                runner.setdefault("labels", ["self-hosted", "Linux", "X64", "compute", "g14"])
        elif action == "delete_runner":
            repo = STATE["repos"].get(data["repo"])
            if repo:
                repo["runners"].pop(data["name"], None)
        elif action == "refuse_token":
            STATE["control"].setdefault("refuse_token", {})[data["kind"]] = data.get("message", "refused")
        elif action == "refuse_config":
            STATE["control"]["refuse_config"] = data.get("message")
            STATE["control"]["refuse_config_name"] = data.get("name")
        elif action == "refuse_remove":
            STATE["control"]["refuse_remove"] = data.get("message")
        elif action == "clear_requests":
            STATE["requests"] = []
        else:
            self.send_json(400, {"message": f"unknown control action {action}"})
            return
        self.send_json(200, {"ok": True})

    def runner_config(self, data: dict):
        token = data.get("token", "")
        info = STATE["tokens"].get(token)
        if not info or info["kind"] != "registration" or info["used"]:
            self.send_json(403, {"message": "Invalid registration token"})
            return
        name = data.get("name")
        refuse = STATE["control"].get("refuse_config")
        refuse_name = STATE["control"].get("refuse_config_name")
        if refuse and (not refuse_name or refuse_name == name):
            msg = refuse
            if data.get("echo_token"):
                msg += f" (token {token})"
            self.send_json(403, {"message": msg})
            return
        info["used"] = True
        repo_name = info["repo"]
        repo = STATE["repos"][repo_name]
        name = data.get("name")
        if name in repo["runners"]:
            self.send_json(409, {"message": f"A runner with the name {name} already exists"})
            return
        labels = [x for x in str(data.get("labels", "")).split(",") if x]
        if "one" in labels:
            arch = "ARM64"
        else:
            arch = "X64"
        all_labels = ["self-hosted", "Linux", arch] + labels
        rid = 9000 + STATE["seq"] + len(repo["runners"])
        repo["runners"][name] = {
            "id": rid,
            "name": name,
            "status": "online",
            "busy": False,
            "labels": all_labels,
            "url": data.get("url"),
        }
        STATE["registration_writes"] += 1
        self.send_json(200, {"ok": True})

    def runner_remove(self, data: dict):
        token = data.get("token", "")
        info = STATE["tokens"].get(token)
        if not info or info["kind"] != "remove":
            self.send_json(403, {"message": "Invalid removal token"})
            return
        refuse = STATE["control"].get("refuse_remove")
        if refuse:
            self.send_json(403, {"message": refuse})
            return
        info["used"] = True
        repo = STATE["repos"][info["repo"]]
        name = data.get("name")
        if name not in repo["runners"]:
            self.send_json(404, {"message": "runner not found"})
            return
        del repo["runners"][name]
        STATE["removal_writes"] += 1
        self.send_json(200, {"ok": True})


def main() -> int:
    default_state()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
