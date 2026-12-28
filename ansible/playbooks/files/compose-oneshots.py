#!/usr/bin/env python3
# Print the container name of every ONE-SHOT in the compose project of the current directory,
# one per line: a service some other service waits on with
# `depends_on: <svc>: condition: service_completed_successfully` (dev's `policy` was one until
# 2026-11-06: it installed a file as root and exited). Such a service reads `Exited (0)` when it has done its
# job, and `up` runs it again every time, so the deploy and stop/start plays treat it apart from
# every other container, which they require to be Up.
#
# Read from `docker compose config` and not from the repo's compose.yaml: the daemon's view has
# the merge keys resolved, every `depends_on` in its long form, `.env` interpolated, and the
# project name as Compose will use it (COMPOSE_PROJECT_NAME beats `name:`), so the fallback
# `<project>-<service>-1` is the name `compose ps` prints. That output carries every
# interpolated secret, so it is read here and only names leave: never print or save it.
#
# Docker Compose 5.6.1, which the fleet pins, cannot serialise a project whose service has
# a `build.ssh` entry: `config --format json` exits 1 with `error calling
# MarshalJSON for type types.SSHKey`. Compose 2.38 does not have the bug, so the plain read is
# tried first, as it always was. On failure it is retried with a throwaway override file that
# resets `build.ssh` on every service, which makes 5.6.1 serialise. The reset gives an image-only
# service an empty `build` section in the read, which this script never looks at. The override
# is written to a 0600 file in a fresh temp directory and removed afterwards; it holds service
# names and nothing else. Pass it after all the project files, including Immich’s override.
#
# A retry that succeeds prints nothing. The play's `-tt` channel merges stderr into stdout, and
# every line of output is read as a container name, so a note on the success path became a
# one-shot that "did not run in this up" and failed a deploy that had worked.
#
# Run by ansible.builtin.script from the playbooks, on the host, as root (the docker socket).
import json
import os
import shutil
import subprocess
import sys
import tempfile

CONFIG = ["docker", "compose"]
if sys.argv[1:]:
    CONFIG.extend(["--project-directory", os.getcwd()])
    for file in sys.argv[1:]:
        CONFIG.extend(["-f", file])


def compose(*args):
    return subprocess.run(
        CONFIG + list(args), capture_output=True, text=True, check=False,
    )


def read_config():
    plain = compose("config", "--format", "json")
    if plain.returncode == 0:
        return json.loads(plain.stdout)

    listed = compose("config", "--services")
    if listed.returncode != 0:
        sys.stderr.write("Cannot list Compose services")
        sys.exit(1)
    override = "services:\n" + "".join(
        f"  {name}:\n    build:\n      ssh: !reset []\n"
        for name in listed.stdout.split()
    )
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, "reset-build-ssh.yaml")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(override)
        base = [] if sys.argv[1:] else ["-f", "compose.yaml"]
        if base and os.path.isfile("compose.override.yaml"):
            base.extend(["-f", "compose.override.yaml"])
        retry = compose(*base, "-f", path, "config", "--format", "json")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if retry.returncode != 0:
        sys.stderr.write("Cannot read Compose configuration")
        sys.exit(1)
    return json.loads(retry.stdout)


cfg = read_config()
services = cfg.get("services") or {}
names = set()
for svc in services.values():
    deps = svc.get("depends_on") or {}
    if not isinstance(deps, dict):
        continue
    for dep, cond in deps.items():
        if isinstance(cond, dict) and cond.get("condition") == "service_completed_successfully":
            target = services.get(dep) or {}
            names.add(target.get("container_name") or f"{cfg['name']}-{dep}-1")
if sys.argv[1:]:
    # A deploy must also account for services absent from both snapshots.
    expected = []
    for service, spec in services.items():
        count = spec.get('scale', spec.get('deploy', {}).get('replicas', 1))
        for index in range(1, count + 1):
            expected.append(spec.get('container_name') or f"{cfg['name']}-{service}-{index}")
    print(json.dumps(dict(expected=expected, oneshots=sorted(names))))
else:
    sys.stdout.write("".join(n + "\n" for n in sorted(names)))
