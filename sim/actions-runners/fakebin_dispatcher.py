#!/usr/bin/env python3
"""Command stand-ins for sim/actions-runners/run-sim.sh.

One dispatcher installed under many names on PATH. It records every argv (never stdin)
in $SIM_STATE_DIR/commands.log, keeps tiny fake systemd/mount/podman state in
$SIM_STATE_DIR/fake.json, and turns fake podman configure/remove calls into the mock
GitHub server's /__config and /__remove endpoints. No real users, mounts, systemd
units or containers are touched.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

STATE_DIR = Path(os.environ.get("SIM_STATE_DIR") or "/tmp/sim-actions-runners")
STATE_FILE = STATE_DIR / "fake.json"
LOG_FILE = STATE_DIR / "commands.log"
MOCK = os.environ.get("SIM_MOCK_URL", "http://127.0.0.1:8791")


def with_state(fn):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(STATE_DIR / ".lock", "a+")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text())
        else:
            data = {
                "users": {},
                "services": {},
                "transient": {},
                "mounts": {},
                "images": {},
                "properties": {},
                "next_uid": 300000,
            }
        result = fn(data)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
        os.replace(tmp, STATE_FILE)
        return result
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def log(argv):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.write(json.dumps({"cmd": argv[0], "argv": argv[1:]}) + "\n")
        fcntl.flock(fh, fcntl.LOCK_UN)


def read_existing_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"users": {}, "services": {}, "transient": {}, "mounts": {}, "images": {}, "properties": {}}


def post_mock(path: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        MOCK + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw or b"{}")
        except ValueError:
            return exc.code, {"message": raw.decode(errors="replace")}


def parse_mount_source(argv: list[str], dest: str) -> str | None:
    i = 0
    while i < len(argv):
        val = None
        if argv[i] == "--mount" and i + 1 < len(argv):
            val = argv[i + 1]
            i += 2
        elif argv[i].startswith("--mount="):
            val = argv[i].split("=", 1)[1]
            i += 1
        else:
            i += 1
            continue
        parts = dict(p.split("=", 1) for p in val.split(",") if "=" in p)
        if parts.get("destination") == dest:
            return parts.get("source")
    return None


def handle_getent(argv):
    if len(argv) >= 3 and argv[1] == "passwd":
        user = argv[2]

        def check(data):
            u = data["users"].get(user)
            if not u:
                return 2, "", ""
            return 0, f"{user}:x:{u['uid']}:{u['uid']}:{user}:{u['home']}:/usr/sbin/nologin\n", ""

        rc, out, err = with_state(check)
        sys.stdout.write(out)
        sys.stderr.write(err)
        return rc
    return 0


def handle_useradd(argv):
    values = list(argv[1:])
    opts = []
    user = None
    i = 0
    while i < len(values):
        if values[i].startswith("-"):
            opts.append(values[i])
            if i + 1 < len(values) and not values[i + 1].startswith("-"):
                opts.append(values[i + 1])
                i += 2
            else:
                i += 1
        else:
            user = values[i]
            i += 1
    if not user:
        sys.stderr.write("useradd: no user\n")
        return 2
    home = ""
    for j, val in enumerate(opts):
        if val in ("--home-dir", "-d") and j + 1 < len(opts):
            home = opts[j + 1]

    def add(data):
        if user in data["users"]:
            return 9
        uid = data.get("next_uid", 300000)
        data["next_uid"] = uid + 1
        data["users"][user] = {"uid": uid, "home": home}
        return 0

    return with_state(add)


def handle_usermod(argv):
    sysroot = Path(os.environ.get("SIM_SYSROOT") or "/")
    range_u = None
    range_g = None
    user = argv[-1]
    i = 1
    while i < len(argv) - 1:
        if argv[i] == "--add-subuids" and i + 1 < len(argv):
            range_u = argv[i + 1]
            i += 2
        elif argv[i] == "--add-subgids" and i + 1 < len(argv):
            range_g = argv[i + 1]
            i += 2
        else:
            i += 1
    for rel, rng in (("/etc/subuid", range_u), ("/etc/subgid", range_g)):
        if not rng or "-" not in rng:
            continue
        start, end = rng.split("-", 1)
        count = int(end) - int(start) + 1
        path = sysroot / rel.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = path.read_text().splitlines() if path.exists() else []
        lines = [ln for ln in lines if not ln.startswith(user + ":")]
        lines.append(f"{user}:{start}:{count}")
        path.write_text("\n".join(lines) + "\n")
    return 0


def handle_userdel(argv):
    user = argv[-1]

    def remove(data):
        data["users"].pop(user, None)
        return 0

    return with_state(remove)


def handle_chown(argv):
    return 0


def handle_mkfs(argv):
    image = argv[-1]

    def mark(data):
        Path(image).touch(exist_ok=True)
        data["images"][image] = {"formatted": True}
        return 0

    return with_state(mark)


def handle_mount(argv):
    if len(argv) < 3:
        return 2
    src, dst = argv[-2], argv[-1]

    def add(data):
        data["mounts"][dst] = src
        return 0

    return with_state(add)


def handle_umount(argv):
    target = argv[-1]

    def remove(data):
        data["mounts"].pop(target, None)
        return 0

    return with_state(remove)


def handle_mountpoint(argv):
    path = argv[-1]

    def check(data):
        return 0 if path in data["mounts"] else 1

    return with_state(check)


def handle_runuser(argv):
    try:
        idx = argv.index("--")
    except ValueError:
        sys.stderr.write("runuser stub: missing --\n")
        return 2
    rest = argv[idx + 1 :]
    return subprocess.run(rest).returncode


def handle_systemctl(argv):
    if len(argv) < 2:
        return 2
    sub = argv[1]
    args = argv[2:]
    if sub == "start" and "infra-actions-runners.service" in args:
        script = os.environ.get("SIM_SYSTEM_START_BIN")
        root = os.environ.get("SIM_RUNNER_ROOT")
        runtime = os.environ.get("SIM_RUNNER_RUNTIME_ROOT")
        if script and root and runtime:
            def mark(active):
                def inner(data):
                    data["services"].setdefault("infra-actions-runners.service",
                                                {"active": False, "enabled": False})["active"] = active
                    return 0
                return inner
            with_state(mark(True))
            with open(STATE_DIR / "system-start-invocations", "a", encoding="utf-8") as fh:
                fh.write("system-start\n")
            proc = subprocess.run(["python3", script, "system-start", "--root", root, "--runtime-root", runtime])
            if proc.returncode != 0:
                with_state(mark(False))
            return proc.returncode

    def act(data):
        if sub == "daemon-reload":
            return 0
        if sub == "set-property":
            unit = args[0]
            data["properties"][unit] = dict(a.split("=", 1) for a in args[1:])
            return 0
        if sub in ("enable", "disable"):
            for unit in args:
                data["services"].setdefault(unit, {"active": False, "enabled": False})["enabled"] = sub == "enable"
            return 0
        if sub in ("start", "stop"):
            active = sub == "start"
            for unit in args:
                if unit in data["transient"]:
                    if active:
                        data["transient"][unit]["active"] = True
                    else:
                        # --collect units disappear when stopped.
                        data["transient"].pop(unit, None)
                elif unit == "infra-actions-runners.service":
                    data["services"].setdefault(unit, {"active": False, "enabled": False})["active"] = active
                    if not active:
                        # ExecStop=system-stop stops every child transient and unmounts
                        # all runner backing images.
                        data["transient"] = {}
                        data["mounts"] = {
                            k: v for k, v in data["mounts"].items()
                            if "/instances/" not in k and "/caches/" not in k
                        }
                else:
                    svc = data["services"].setdefault(unit, {"active": False, "enabled": False})
                    svc["active"] = active
            return 0
        if sub == "is-active":
            unit = args[0]
            if unit in data["transient"]:
                active = bool(data["transient"][unit].get("active", True))
            else:
                active = bool(data["services"].get(unit, {}).get("active", False))
            print("active" if active else "inactive")
            return 0 if active else 3
        if sub == "is-enabled":
            unit = args[0]
            enabled = bool(data["services"].get(unit, {}).get("enabled", False))
            print("enabled" if enabled else "disabled")
            return 0 if enabled else 1
        if sub == "show":
            if "--property=LoadState" in args or "--property=ActiveState" in args:
                unit = args[-1]
                unknown = {x for x in os.environ.get("SIM_UNKNOWN_UNITS", "").split(",") if x}
                if unit in unknown:
                    print("bogus-state")
                    return 0
                if unit in data["transient"] or unit in data["services"]:
                    load = "loaded"
                    if unit in data["transient"]:
                        active = "active" if data["transient"][unit].get("active") else "inactive"
                    else:
                        active = "active" if data["services"][unit].get("active") else "inactive"
                else:
                    load, active = "not-found", "inactive"
                if "--property=LoadState" in args:
                    print(load)
                else:
                    print(active)
                return 0
            unit = args[0] if args else ""
            props = data["properties"].get(unit, {})
            print(json.dumps(props))
            return 0
        return 0

    if sub == "stop":
        fail_units = {x for x in os.environ.get("SIM_FAIL_STOP_UNITS", "").split(",") if x}
        for unit in args:
            if unit in fail_units:
                sys.stderr.write(f"Failed to stop {unit}\n")
                return 1

    # is-active/is-enabled print inside with_state while lock held; capture output
    out = []
    real_print = print

    def cap(*a, **k):
        out.append(" ".join(str(x) for x in a))

    globals()["print"] = cap
    try:
        rc = with_state(act)
    finally:
        globals()["print"] = real_print
    if out:
        sys.stdout.write("\n".join(out) + "\n")
    return rc


def handle_systemd_run(argv):
    unit = None
    slice_name = None
    user = None
    for a in argv[1:]:
        if a.startswith("--unit="):
            unit = a.split("=", 1)[1]
        elif a.startswith("--slice="):
            slice_name = a.split("=", 1)[1]
        elif a.startswith("--property=User="):
            user = a.split("=", 1)[1]

    fail_units = {x for x in os.environ.get("SIM_FAIL_START_UNITS", "").split(",") if x}

    def add(data):
        if not unit:
            return 2
        data["transient"][unit] = {
            "active": unit not in fail_units,
            "slice": slice_name,
            "user": user,
            "argv": argv[1:],
        }
        return 0

    return with_state(add)


def handle_podman(argv):
    args = argv[1:]
    if len(args) >= 2 and args[0] == "image" and args[1] == "exists":
        tag = args[2] if len(args) > 2 else ""

        def check(data):
            return 0 if data["images"].get(tag) else 1

        return with_state(check)
    if len(args) >= 2 and args[0] == "image" and args[1] == "rm":
        tag = args[-1]

        def rm(data):
            data["images"].pop(tag, None)
            return 0

        return with_state(rm)
    if args and args[0] == "build":
        if os.environ.get("SIM_FAIL_BUILD") == "1":
            sys.stderr.write("runner configure failed: simulated sandbox image build failure\n")
            return 1
        tag = None
        for i, a in enumerate(args):
            if a == "--tag" and i + 1 < len(args):
                tag = args[i + 1]
        if not tag:
            sys.stderr.write("podman stub: build missing --tag\n")
            return 2

        def build(data):
            data["images"][tag] = {"built": True}
            return 0

        return with_state(build)
    if args and args[0] == "run":
        image_idx = None
        for i, a in enumerate(args):
            if a.startswith("infra-actions-runner-base:") or ":" in a and "actions-runner" in a:
                if i > 0 and args[i - 1] in ("--tag",):
                    continue
                image_idx = i
                break
        if image_idx is None or image_idx + 1 >= len(args):
            sys.stderr.write("podman stub: could not find image/command\n")
            return 2
        tag = args[image_idx]
        mode = args[image_idx + 1]
        cmd_args = args[image_idx + 2 :]
        runner_dir = parse_mount_source(args, "/runner")
        interactive = "-i" in args[:image_idx]
        if mode in ("config", "remove") and not interactive:
            # Podman closes stdin unless -i is passed; reproduce that default here.
            sys.stderr.write("actions-runner-entrypoint: no token on stdin\n")
            return 2
        if mode == "selftest":
            need = [
                "--read-only",
                "--cap-drop=ALL",
                "--cap-add=NET_ADMIN",
                "--cap-add=SETPCAP",
                "--security-opt",
                "no-new-privileges",
                "--network",
                "slirp4netns:allow_host_loopback=false,enable_ipv6=false",
            ]
            for item in need:
                if item not in args:
                    sys.stderr.write(f"selftest stub: missing {item}\n")
                    return 1
            # Every bind source must exist, as real Podman requires, including the
            # extracted runner release binaries and scripts.
            i = 0
            while i < len(args):
                val = None
                if args[i] == "--mount" and i + 1 < len(args):
                    val = args[i + 1]; i += 2
                elif args[i].startswith("--mount="):
                    val = args[i].split("=", 1)[1]; i += 1
                else:
                    i += 1; continue
                parts = dict(p.split("=", 1) for p in val.split(",") if "=" in p)
                if parts.get("type") == "bind":
                    src = parts.get("source")
                    if not src or not Path(src).exists():
                        sys.stderr.write(f"selftest stub: missing bind source {src}\n")
                        return 1
            for dest in ("/runner", "/runner/_work", "/runner/_diag", "/runner-cache"):
                src = parse_mount_source(args, dest)
                if not src or not Path(src).exists():
                    sys.stderr.write(f"selftest stub: missing mount {dest}\n")
                    return 1
            sys.stdout.write("runner-sandbox-selftest-ok\n")
            return 0
        if mode == "config":
            token = sys.stdin.readline().strip()
            url = name = labels = ""
            j = 0
            while j < len(cmd_args):
                if cmd_args[j] == "--url" and j + 1 < len(cmd_args):
                    url = cmd_args[j + 1]
                    j += 2
                elif cmd_args[j] == "--name" and j + 1 < len(cmd_args):
                    name = cmd_args[j + 1]
                    j += 2
                elif cmd_args[j] == "--labels" and j + 1 < len(cmd_args):
                    labels = cmd_args[j + 1]
                    j += 2
                else:
                    j += 1
            payload = {
                "url": url,
                "name": name,
                "labels": labels,
                "token": token,
                "echo_token": os.environ.get("SIM_ECHO_TOKEN_ON_REFUSE") == "1",
            }
            status, data = post_mock("/__config", payload)
            if status != 200:
                sys.stderr.write(f"runner configure failed: HTTP {status} {data.get('message', '')}\n")
                return 1
            if runner_dir:
                rd = Path(runner_dir)
                rd.mkdir(parents=True, exist_ok=True)
                (rd / ".runner").write_text(
                    json.dumps({"agentName": name, "gitHubUrl": url, "workFolder": "/runner/_work"})
                )
                cred = rd / ".credentials"
                cred.write_text(json.dumps({"scheme": "OAuth", "token": "sim-runner-credential-marker"}))
                os.chmod(cred, 0o600)
            sys.stdout.write("Runner configured\n")
            return 0
        if mode == "remove":
            token = sys.stdin.readline().strip()
            name = ""
            if runner_dir and (Path(runner_dir) / ".runner").exists():
                try:
                    name = json.loads((Path(runner_dir) / ".runner").read_text()).get("agentName", "")
                except ValueError:
                    name = ""
            status, data = post_mock("/__remove", {"name": name, "token": token})
            if status != 200:
                sys.stderr.write(f"runner remove failed: HTTP {status} {data.get('message', '')}\n")
                return 1
            if runner_dir:
                for fn in (".runner", ".credentials", ".credentials_rsaparams"):
                    p = Path(runner_dir) / fn
                    if p.exists():
                        p.unlink()
            return 0
        # mode run: a long-running daemon in real life; the stub returns immediately.
        return 0
    return 0


def main(argv):
    cmd = argv[0]
    log(argv)
    base = os.path.basename(cmd)
    if base == "getent":
        return handle_getent(argv)
    if base == "useradd":
        return handle_useradd(argv)
    if base == "usermod":
        return handle_usermod(argv)
    if base == "userdel":
        return handle_userdel(argv)
    if base == "chown":
        return handle_chown(argv)
    if base == "mkfs.ext4":
        return handle_mkfs(argv)
    if base == "mount":
        return handle_mount(argv)
    if base == "umount":
        return handle_umount(argv)
    if base == "mountpoint":
        return handle_mountpoint(argv)
    if base == "runuser":
        return handle_runuser(argv)
    if base == "systemctl":
        return handle_systemctl(argv)
    if base == "systemd-run":
        return handle_systemd_run(argv)
    if base == "podman":
        return handle_podman(argv)
    if base in ("slirp4netns", "pasta"):
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
