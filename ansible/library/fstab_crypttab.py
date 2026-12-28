#!/usr/bin/python
"""Update fstab and optional crypttab without activating the changes."""

import base64
import re
import stat
from pathlib import Path

from ansible.module_utils.basic import AnsibleModule

from ansible.module_utils.infra_fstab_crypttab import (
    Incomplete,
    Transaction,
    plan,
    require,
    validate,
)


def known_uuids(root):
    found = set()
    for folder in ("dev/disk/by-uuid", "sys/fs/btrfs"):
        try:
            found.update(p.name.lower() for p in (root / folder).iterdir())
        except FileNotFoundError:
            pass
    found.discard("features")
    return found


def desired(module, path, old, text, uid=0, gid=0):
    attrs = old["attrs"].copy() if old else {}
    require(all(k == "security.selinux" or k.startswith("user.") for k in attrs),
            "unsupported storage file attributes")
    if module.selinux_enabled():
        context = module.selinux_default_context(str(path), stat.S_IFREG)
        require(all(context), "missing storage SELinux policy")
        attrs["security.selinux"] = base64.b64encode(":".join(context).encode() + b"\0").decode()
    # Preserve stricter read permissions on a table containing local entries.
    mode = 0o644 if not old or path.name == "crypttab" else 0o600 | (old["mode"] & 0o044)
    return {"text": text, "mode": mode, "uid": uid, "gid": gid, "attrs": attrs}


def metadata(state):
    if not state:
        return {"state": "absent"}
    return {"uid": state["uid"], "gid": state["gid"], "mode": f'{state["mode"]:04o}',
            "context": base64.b64decode(state["attrs"].get("security.selinux", "")).rstrip(b"\0").decode()}


def configure(module, root):
    if not module.selinux_enabled():
        require(" - selinuxfs " not in (root / "proc/self/mountinfo").read_text(),
                "SELinux is active but its bindings are unavailable")
    with Transaction(root) as tx:
        tx.clear()
        old = tx.snapshot()
        require(old["fstab"], "missing image fstab")
        crypt = module.params["crypttab"]
        if crypt is not None:
            headers = re.findall(r"^#[ \t]*infra-([a-z]+):[ \t]*(.*)$", crypt, re.MULTILINE)
            expected = {"os": "leap", "init": "systemd", "path": "/etc", "name": "crypttab", "mode": "0644"}
            require(len(headers) == len(expected) and dict(headers) == expected,
                    "unexpected tracked crypttab header")
        current = (old["crypttab"] or {}).get("text") if crypt is not None else None
        candidate, before, after = plan(old["fstab"]["text"], current, module.params["fstab"], crypt)

        def verify():
            validate(crypt or "", candidate, known_uuids(root), module.params["encrypted"])

        verify()
        new = old.copy()
        new["fstab"] = desired(module, tx.etc / "fstab", old["fstab"], candidate)
        if crypt is not None:
            new["crypttab"] = desired(module, tx.etc / "crypttab", old["crypttab"], crypt)
        changes = [name for name in old if old[name] != new[name]]
        result = {"changed": bool(changes), "tables": changes}
        if module._diff:
            result["diff"] = []
            for name in changes:
                header = f"/etc/{name}"
                left, right = (before, after) if name == "fstab" else (current or "", crypt)
                for a, b in ((left, right), (metadata(old[name]), metadata(new[name]))):
                    if a != b:
                        result["diff"].append({"before_header": header, "after_header": header,
                                               "before": a, "after": b})
        if changes and not module.check_mode:
            result["backup_file"] = tx.apply(old, new, verify)
        return result


def main():
    module = AnsibleModule(argument_spec={
        "fstab": {"type": "str", "required": True},
        "crypttab": {"type": "str"},
        "encrypted": {"type": "dict", "required": True},
    }, supports_check_mode=True)
    try:
        result = configure(module, Path("/"))
    except (OSError, UnicodeError) as error:
        module.fail_json(msg=f"Storage I/O or encoding failure ({type(error).__name__}); inspect recovery state")
    except Incomplete as error:
        module.fail_json(msg=str(error), changed=True)
    except ValueError as error:
        module.fail_json(msg=str(error))
    else:
        module.exit_json(**result)


if __name__ == "__main__":
    main()
