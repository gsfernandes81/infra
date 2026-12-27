#!/usr/bin/python
"""Replace one non-secret system file, verifying before releasing privilege."""

import os
from pathlib import Path
import stat
import subprocess
import tempfile

from ansible.module_utils.basic import AnsibleModule


def run(*args):
    # Never relay config excerpts from a failed validator.
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def validate(kind, path, live=False):
    if kind == "sshd":
        run("/usr/sbin/sshd", "-t", "-f", path)
        # Before installation this calibrates the check; afterwards it
        # catches a valid drop-in that breaks the combined configuration.
        # Let sshd pick the main file (/usr/etc on Leap).
        run("/usr/sbin/sshd", "-t")
    elif kind == "sudoers":
        run("/usr/sbin/visudo", "-cf", path)
        if live:
            run("/usr/sbin/visudo", "-c")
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
    modeless = kind == "firmware"
    if modeless:
        # Refuse to populate a shadow directory under an unmounted ESP.
        run("findmnt", "-n", "-M", path.parent, "-t", "vfat")
    labeled = not modeless and module.selinux_enabled()
    if not modeless and Path("/sys/fs/selinux/enforce").exists() and not labeled:
        raise ValueError("SELinux is active but its bindings are unavailable")
    old = read(path, modeless, labeled)
    attrs = {} if modeless else dict(mode=p["mode"], uid=0, gid=0)
    if labeled:
        context = module.selinux_default_context(str(path), stat.S_IFREG)
        if not all(context):
            raise ValueError(f"missing SELinux policy for {path}")
        attrs["context"] = ":".join(context)
    new = p["content"].encode(), attrs
    result = dict(changed=old != new, dest=str(path))
    if module._diff and old != new:
        before, meta = old or (b"", {})
        result["diff"] = [dict(before=meta, after=attrs)]
        if before != new[0]:
            result["diff"].append(dict(before_header=str(path), after_header=str(path),
                                       before=before.decode(errors="replace"), after=p["content"]))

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
        path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)

    cache = False
    try:
        replace(path, new)
        if read(path, modeless, labeled) != new:
            raise ValueError("installed bytes or metadata differ")
        validate(kind, path, live=True)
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
            validator=dict(choices=["sshd", "sudoers", "openrc", "cloudflared", "firmware"]),
        ),
        supports_check_mode=True,
    )
    try:
        module.exit_json(**install(module))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        module.fail_json(msg=f"{module.params['dest']}: {error}")


if __name__ == "__main__":
    main()
