"""Shared keyless policy for the Git index and explicit Ansible delivery."""
import binascii
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = "vault/manifest.json"
NOTIFICATION = "notifications/backup-ntfy-url.vault"


def designated(data):
    names = json.loads(data)
    if not isinstance(names, list) or not names or not all(
        isinstance(name, str) and (
            name == NOTIFICATION or re.fullmatch(
                r"deployments/[a-z0-9][a-z0-9-]*/(?:env|tunnel\.json)\.vault"
                r"|hosts/(?:one|two|three|four|zero)/tunnel\.json\.vault", name)
        ) for name in names
    ) or len(set(names)) != len(names):
        raise ValueError("invalid credential list")
    return {"vault/" + name for name in names}


def check_envelope(data):
    header, _, body = data.partition(b"\n")
    if header == b"$ANSIBLE_VAULT;1.1;AES256" and re.fullmatch(
            rb"(?:[0-9a-f]{80}\n)*[0-9a-f]{1,80}\n", body):
        inner = binascii.unhexlify(body.replace(b"\n", b""))
        if re.fullmatch(rb"[0-9a-f]{64}\n[0-9a-f]{64}\n(?:[0-9a-f]{32})+", inner):
            return
    raise ValueError("invalid whole-file Vault envelope")


def check_index():
    # check-secrets supplies a disposable index for each commit in CI.
    entries = {}
    for row in subprocess.check_output(["git", "ls-files", "--stage", "-z"]).split(b"\0")[:-1]:
        meta, path = row.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if stage != b"0":
            raise ValueError("unmerged index")
        entries[path.decode(errors="surrogateescape")] = mode, oid

    def blob(path):
        mode, oid = entries[path]
        if mode != b"100644":
            raise ValueError("unexpected credential file mode")
        return subprocess.check_output(["git", "cat-file", "blob", oid])

    allowed = designated(blob(MANIFEST)) if MANIFEST in entries else set()
    for path in entries:
        if path in allowed:
            check_envelope(blob(path))
        elif path != MANIFEST and (
                "vault" in path.lower().split("/") or path.lower().endswith(".vault")):
            raise ValueError("unapproved Vault path")

    hits = subprocess.run(["git", "grep", "--cached", "-alzE",
                           "-e", r"^[[:space:]]*\$ANSIBLE_VAULT",
                           "-e", r"(^|[[:space:]])!vault([[:space:]]|$)", "--"],
                          stdout=subprocess.PIPE)
    if hits.returncode not in (0, 1):
        raise ValueError("index search failed")
    for path in hits.stdout.split(b"\0")[:-1]:
        if path.decode(errors="surrogateescape") not in allowed:
            raise ValueError("unexpected Vault data")


def source(path):
    file = ROOT / path
    if file.resolve(strict=True) != file or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError("unsafe Vault source")
    return file.read_bytes()


def service_credential(name, host, groups, hostvars):
    path = "vault/" + name
    if path not in designated(source(MANIFEST)) or host not in groups["fleet"]:
        raise ValueError("unapproved credential")
    owner = "0"
    if name == NOTIFICATION:
        target = "zero"
        dest = "/var/lib/backup-alert/ntfy-url"
    elif name.startswith("hosts/"):
        target = name.split("/")[1]
        dest = f"/etc/cloudflared/{target}.json"
    else:
        _, deployment, kind = name.split("/")
        owners = []
        for machine in groups["containerized"]:
            assigned = hostvars[machine]["compose_deployments"]
            if not isinstance(assigned, list):
                raise ValueError("invalid placement")
            owners.extend(machine for item in assigned if item == deployment)
        if owners != [host]:
            raise ValueError("credential requires a unique deployment owner")
        target = host
        dest = f"/opt/infra/{deployment}/.env"
        if kind == "tunnel.json.vault":
            dest = f"/opt/infra/{deployment}/tunnel.json"
            owner = "1001" if deployment == "dev" else "65532"
    if target != host:
        raise ValueError("wrong credential host")
    check_envelope(source(path))
    return dict(src=str(ROOT / path), dest=dest, owner=owner,
                parents=[str(p) for p in reversed(Path(dest).parents) if p != Path("/")])


class FilterModule:
    def filters(self):
        return {"service_credential": service_credential}


if __name__ == "__main__":
    try:
        check_index()
    except (OSError, ValueError, subprocess.CalledProcessError):
        sys.exit("check-secrets: invalid Vault manifest, path or envelope, or failed index read")
