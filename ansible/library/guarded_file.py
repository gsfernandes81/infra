#!/usr/bin/python
"""Verify access changes before releasing privilege, or write modeless Pi firmware."""

import os
from pathlib import Path
import stat
import subprocess
import tempfile

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.infra_sudoers import validate_sudoers_policy


def check_parents(directory):
    # Once each ancestor is known to be root-controlled, an unprivileged
    # caller cannot swap the next component for a link between checks.
    root = Path("/")
    missing = []
    for part in directory.relative_to(root).parts:
        if part == "..":
            raise ValueError("unexpected parent traversal")
        root /= part
        try:
            meta = root.lstat()
        except FileNotFoundError:
            missing.append(root)
            continue
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022:
            raise ValueError(f"unsafe parent directory: {root}")
    return missing


def policy_context(module, path, file_type):
    context = module.selinux_default_context(str(path), file_type)
    if not all(context):
        raise ValueError(f"missing SELinux policy for {path}")
    return ":".join(context)


def run(*args):
    # Never relay config excerpts from a failed validator.
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def validate(kind, path):
    if kind == "sshd":
        run("/usr/sbin/sshd", "-t", "-f", path)
        # Before installation this calibrates the check; afterwards it
        # catches a valid drop-in that breaks the combined configuration.
        # Let sshd pick the main file (/usr/etc on Leap).
        run("/usr/sbin/sshd", "-t")
    elif kind == "sudoers":
        run("/usr/sbin/visudo", "-cf", path)
        validate_sudoers_policy()
    elif kind == "openrc":
        run("sh", "-n", path)
    elif kind == "cloudflared":
        binary = "/usr/local/bin/cloudflared" if Path("/run/systemd/system").is_dir() else "/usr/bin/cloudflared"
        run(binary, "tunnel", "--config", path, "ingress", "validate")


def read(path, modeless, labeled):
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
        raise ValueError(f"expected a single regular file: {path}")
    attrs = {} if modeless else dict(mode=f"{stat.S_IMODE(meta.st_mode):04o}",
                                     uid=meta.st_uid, gid=meta.st_gid)
    if labeled:
        attrs["context"] = os.getxattr(path, "security.selinux").rstrip(b"\0").decode()
    return path.read_bytes(), attrs


def replace(path, state):
    if state is None:
        path.unlink(missing_ok=True)
        return
    data, attrs = state
    # Same filesystem, including VFAT where chmod/chown can fail. Hide
    # incomplete candidates from include globs and OpenRC.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".infra-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            if attrs:
                os.fchown(fd, attrs["uid"], attrs["gid"])
                os.fchmod(fd, int(attrs["mode"], 8))
                if "context" in attrs:
                    os.setxattr(fd, "security.selinux", attrs["context"].encode() + b"\0")
            os.fsync(fd)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def install(module):
    p = module.params
    path = Path(p["dest"])
    kind = p["validator"]
    missing = check_parents(path.parent)
    if check_parents(Path("/root")):
        raise ValueError("missing recovery directory")
    modeless = kind == "firmware"
    if modeless:
        # Refuse to populate a shadow directory under an unmounted ESP.
        run("findmnt", "-n", "-M", path.parent, "-t", "vfat")
    labeled = not modeless and module.selinux_enabled()
    # Ansible also returns False when it cannot load libselinux. Check the
    # kernel's mount list independently, including nonstandard mountpoints.
    if not modeless and not labeled and " - selinuxfs " in Path("/proc/self/mountinfo").read_text():
        raise ValueError("SELinux is active but its bindings are unavailable")
    old = read(path, modeless, labeled)
    attrs = {} if modeless else dict(mode=p["mode"], uid=0, gid=0)
    directories = {}
    if labeled:
        attrs["context"] = policy_context(module, path, stat.S_IFREG)
        directories = {d: policy_context(module, d, stat.S_IFDIR) for d in missing}
    new = p["content"].encode(), attrs
    result = dict(changed=old != new, dest=str(path))
    if module._diff and old != new:
        # Local drift may contain credentials, even in a normally public file.
        before, meta = old or (None, {})
        result["diff"] = [dict(before=meta, after=attrs)]
        if before != new[0]:
            result["diff"].append(dict(before={"content": "missing" if old is None else "different"},
                                       after={"content": "controller copy"}))

    if kind in ("sshd", "sudoers", "openrc", "cloudflared"):
        with tempfile.NamedTemporaryFile(dir=module.tmpdir, suffix=".yml") as candidate:
            candidate.write(new[0])
            candidate.flush()
            try:
                validate(kind, candidate.name)
            except subprocess.CalledProcessError as error:
                raise ValueError(f"{kind} preflight failed: {error}") from error
    if old == new or module.check_mode:
        return result

    if old is not None:
        directory = Path(tempfile.mkdtemp(dir="/root", prefix="infra-recovery-"))
        backup = directory / path.name
        run("cp", "-a", path, backup)
        if read(backup, modeless, labeled) != old:
            raise ValueError(f"backup verification failed: {backup}")
        result["backup_file"] = str(backup)
    else:
        for directory in missing:
            mode = 0o750 if directory.name == "sudoers.d" else 0o755
            directory.mkdir(mode=0o700)
            if labeled:
                os.setxattr(directory, "security.selinux", directories[directory].encode() + b"\0")
            directory.chmod(mode)

    cache = False
    try:
        replace(path, new)
        if read(path, modeless, labeled) != new:
            raise ValueError("installed bytes or metadata differ")
        validate(kind, path)
        if kind == "openrc":
            cache = True
            run("rc-update", "-u")
            result["cache_rebuilt"] = True
            tree = Path("/run/openrc/deptree")
            if tree.exists() and b".bak" in tree.read_bytes():
                module.warn("a stale .bak service appears in the OpenRC dependency tree")
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        try:
            if read(path, modeless, labeled) != old:
                replace(path, old)
            if read(path, modeless, labeled) != old:
                raise ValueError("restored bytes or metadata differ")
            if kind == "sudoers":
                validate_sudoers_policy()
            if cache:
                run("rc-update", "-u")
        except (ValueError, OSError, subprocess.CalledProcessError) as recovery:
            module.fail_json(msg=f"{error}; ROLLBACK FAILED: {recovery}", **result)
        module.fail_json(msg=f"{error}; verified rollback of {path}", **result)
    return result


def main():
    module = AnsibleModule(
        argument_spec=dict(
            dest=dict(type="path", required=True),
            content=dict(type="str", required=True),
            mode=dict(type="str", required=True),
            validator=dict(required=True, choices=["sshd", "sudoers", "openrc", "cloudflared", "firmware"]),
        ),
        supports_check_mode=True,
    )
    try:
        module.exit_json(**install(module))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        module.fail_json(msg=f"{module.params['dest']}: {error}")


if __name__ == "__main__":
    main()
