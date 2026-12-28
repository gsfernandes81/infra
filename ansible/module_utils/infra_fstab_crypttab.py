"""Validate and update fstab and crypttab. Also runs standalone for recovery."""

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path

BEGIN = "# BEGIN infra storage "
END = "# END infra storage\n"
TABLES = ("crypttab", "fstab")
UNIT = "systemd-cryptsetup@"


class Incomplete(ValueError):
    """A write may have survived; require inspection before proceeding."""


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def entries(text, name, *, managed=False):
    require("\0" not in text and "\r" not in text, f"{name}: invalid characters")
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        where = f"{name}:{number}"
        fields = line.split()
        if name == "fstab":
            require((6 if managed else 4) <= len(fields) <= 6, f"{where}: wrong field count")
            fields.extend(["0"] * (6 - len(fields)))
        else:
            require(len(fields) == 4, f"{where}: wrong field count")
        require("FILL-FROM-" not in line, f"{where}: unresolved placeholder")
        yield where, fields, line


def source_key(source):
    # Compare native fields without rewriting the tables or resolving symlinks
    # against the running host (locked devices may not exist yet).
    require(not re.search(r"\\[4-7][0-7]{2}", source), "ambiguous storage source")
    source = re.sub(r"\\([0-3][0-7]{2})", lambda m: chr(int(m[1], 8)), source)
    source = re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), source)
    require("\0" not in source and not source.startswith(("'", '"')), "ambiguous storage source")
    if source.startswith("/"):
        require(".." not in source.split("/"), "ambiguous storage source")
        source = str(Path("/" + source.lstrip("/")))
    link = re.fullmatch(r"/dev/disk/by-(uuid|label|partuuid|partlabel)/([^/]+)", source)
    if link:
        source = link[1].upper() + "=" + link[2]
    tag, _, value = source.partition("=")
    if tag in ("UUID", "LABEL", "PARTUUID", "PARTLABEL"):
        value = value.strip("\"'")
        if tag in ("UUID", "PARTUUID"):
            return tag.lower() + "=" + value.lower()
        return tag + "=" + value
    return source


def mount_key(fields):
    if fields[2] == "swap":
        return "swap", source_key(fields[0])
    target = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[1])
    require(target.startswith("/") and ".." not in target.split("/"), "fstab: invalid mountpoint")
    return "mount", str(Path("/" + target.lstrip("/")))


def unit(name):
    require(re.fullmatch(r"[a-zA-Z0-9_+.:~-]+", name), "unsupported mapper name")
    escaped = "".join(c if (c.isalnum() or c in "_:." and not (i == 0 and c == "."))
                      else f"\\x{ord(c):02x}" for i, c in enumerate(name))
    return UNIT + escaped + ".service"


OPTION = re.compile(r'''([^,="'\\]+)(?:=("[^"]*"|[^",]*))?(?:,|$)''')
OPTION_ESCAPE = re.compile(r"\\([0-7]{3}|x[0-9a-fA-F]{2}|.)")
ACTIVATION = ("x-systemd.wanted-by", "x-systemd.required-by", "x-systemd.requires-mounts-for")
SYNCTHING_EDGES = ("x-systemd.requires-mounts-for=/media/immich", "x-systemd.wanted-by=media-immich.mount")


def activation_option(option):
    return option.partition("=")[0].lower().replace("_", "-").startswith(ACTIVATION)


def decoded_option_value(key, value, error):
    def decode(match):
        escape = match[1]
        require(len(escape) == 3, error)
        hex_escape = escape.startswith("x")
        code = int(escape[1:], 16) if hex_escape else int(escape, 8)
        require(code <= 255 and chr(code) not in '\0\n\r",=\\', error)
        require(key != "x-systemd.after" or hex_escape, error)
        return chr(code)

    return OPTION_ESCAPE.sub(decode, value).strip('"')


def parse_options(where, text):
    # libmount unescapes native fields before interpreting options. Require
    # literal keys and delimiters, keeping systemd's own unit escapes intact.
    error = f"{where}: ambiguous option spelling or separator"
    flags = {"auto", "noauto", "fail", "nofail", "x-systemd.automount"}
    result = []
    pos = 0
    while pos < len(text):
        match = OPTION.match(text, pos)
        require(match, error)
        key, value = match.groups()
        if value is not None:
            require(key not in flags, error)
            require(not value.endswith("\\"), error)
            # systemd also recognizes comment=systemd.automount before '='
            # and after embedded commas. Decode only for this policy check.
            decoded = decoded_option_value(key, value, error)
            if re.search(r'(?:^|,)comment=systemd\.automount(?:=|,|$)', key + "=" + decoded):
                result.append("x-systemd.automount")
            if value.startswith('"'):
                # A consumer splitting on literal commas must not see extra flags.
                require(key != "x-systemd.after", error)
                for part in value[1:-1].split(",")[1:]:
                    name = part.partition("=")[0]
                    require(name not in flags and name != "x-systemd.after" and "\\" not in name
                            and not activation_option(name), error)
        result.append(match[0].removesuffix(","))
        pos = match.end()
    return result


def validate(crypt, fstab, known, encrypted):
    members = {}
    for primary in encrypted.values():
        require(isinstance(primary, dict) and isinstance(primary.get("source"), str)
                and isinstance(primary.get("mappers"), list) and primary["mappers"]
                and all(isinstance(m, str) for m in primary["mappers"]),
                "invalid primary encrypted mount declaration")
        source = source_key(primary["source"])
        require(source not in members, "duplicate primary encrypted source")
        members[source] = set(primary["mappers"])
    mappings = {}
    devices = set()
    crypt_rows = []
    for where, (name, device, _, options), _ in entries(crypt, "crypttab"):
        require(name not in mappings, f"{where}: duplicate mapper")
        device_key = source_key(device)
        require(device_key not in devices, f"{where}: duplicate encrypted device")
        devices.add(device_key)
        mappings[name] = unit(name)
        opts = parse_options(where, options)
        require("noauto" in opts and "auto" not in opts, f"{where}: mapping requires noauto")
        require(not any(map(activation_option, opts)), f"{where}: unexpected mapping activation")
        crypt_rows.append((where, name, device_key, opts))
    names = {v: k for k, v in mappings.items()}

    def dependencies(where, source, opts, primary=None):
        refs = set()
        for opt in opts:
            if opt.startswith("x-systemd.after") and "cryptsetup" in opt:
                key, _, value = opt.partition("=")
                require(key == "x-systemd.after" and value in names,
                        f"{where}: invalid or unknown cryptsetup dependency")
                refs.add(names[value])
        # Unlock discovers the mount from its explicit ordering, even when
        # the source itself names the mapper.
        if primary is not None:
            require(source == source_key(primary["source"]),
                    f"{where}: wrong encrypted filesystem source")
            require(refs == members[source],
                    f"{where}: incomplete encrypted filesystem dependencies")
        if source.startswith("/dev/mapper/"):
            mapper = source[len("/dev/mapper/"):]
            require(mapper in mappings, f"{where}: unknown mapper")
            require(not refs or mapper in refs, f"{where}: conflicting mapper dependency")
            refs.add(mapper)
        return refs

    edges = {}
    for where, name, source, opts in crypt_rows:
        edges[name] = dependencies(where, source, opts)
    while edges:
        ready = {k for k, v in edges.items() if not v.intersection(edges)}
        require(ready, "crypttab: cyclic mapper dependency")
        for name in ready:
            del edges[name]

    seen = set()
    sources = {}
    immich_source = None
    for where, fields, _ in entries(fstab, "fstab"):
        key = mount_key(fields)
        require(key not in seen, f"{where}: duplicate mount or swap source")
        seen.add(key)
        source, _, _, options, dump, order = fields
        source = source_key(source)
        require(re.fullmatch("[0-9]+", dump) and re.fullmatch("[0-9]+", order),
                f"{where}: invalid dump or pass number")
        opts = parse_options(where, options)
        refs = dependencies(where, source, opts, encrypted.get(key[1]) if key[0] == "mount" else None)
        if key == ("mount", "/media/immich") and any(opt.startswith("x-systemd.after=" + UNIT) for opt in opts):
            immich_source = source
        sources.setdefault(source, []).append((where, key, opts, refs))

    require(all(("mount", target) in seen for target in encrypted), "missing primary encrypted mount")
    for source, group in sources.items():
        backed = any(r for _, _, _, r in group)
        for where, key, opts, refs in group:
            if source in members:
                require(refs <= members[source], f"{where}: unexpected encrypted filesystem dependency")
            # wanted-by and required-by override noauto in systemd's fstab
            # generator. Only zero's sibling may follow the unlocked primary.
            sibling = immich_source is not None and key == ("mount", "/media/syncthing")
            if backed or sibling:
                expected = SYNCTHING_EDGES if sibling else ()
                require((not sibling or source == immich_source)
                        and tuple(sorted(filter(activation_option, opts))) == expected,
                        f"{where}: unexpected or missing encrypted mount activation")
            if backed:
                flags = set(opts)
                require({"noauto", "nofail"} <= flags and not flags.intersection(
                    {"auto", "fail", "x-systemd.automount"}), f"{where}: encryption requires noauto,nofail")
            if source.startswith("uuid=") and ("noauto" not in opts or "auto" in opts):
                require(source[5:] in known, f"{where}: unresolved automatic UUID")


def marker(crypt, block):
    payload = json.dumps([crypt, block]).encode()
    return BEGIN + hashlib.sha256(payload).hexdigest() + "\n"


def plan(live, current, block, crypt):
    """Return the candidate and only the safe, managed portion of the old fstab."""
    require(not block or block.endswith("\n"), "managed rows need a final newline")
    require("infra storage" not in block and "FILL-FROM-" not in block, "invalid managed block")
    rows = {mount_key(fields): line for _, fields, line in entries(block, "fstab", managed=True)}
    lines = re.findall(r"[^\n]*\n|[^\n]+$", live)
    marks = [i for i, line in enumerate(lines) if re.match(r"^\s*#\s*(begin|end)\s+infra storage", line, re.IGNORECASE)]
    if marks:
        require(len(marks) == 2 and lines[marks[1]] == END, "ambiguous storage markers")
        start, stop = marks
        old = "".join(lines[start + 1:stop])
        require(lines[start] == marker(current, old), "managed storage changed locally")
        prefix, suffix = "".join(lines[:start]), "".join(lines[stop + 1:])
        before = "".join(lines[start:stop + 1])
    else:
        require(current in (None, "", crypt), "unrecognised crypttab; reconcile privately")
        keep, adopted = [], []
        for where, fields, line in entries(live, "fstab"):
            key = mount_key(fields)
            if key in rows:
                require(rows[key] == line and line not in adopted, f"{where}: ambiguous or altered legacy entry")
                adopted.append(line)
        for line in lines:
            if line.rstrip("\n") not in adopted:
                keep.append(line)
        prefix, suffix = "".join(keep), ""
        if prefix and not prefix.endswith("\n"):
            prefix += "\n"
        before = "".join(line + "\n" for line in adopted)
    after = marker(crypt, block) + block + END
    return prefix + after + suffix, before, after


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private(path, mode):
    info = path.lstat()
    require(info.st_uid == os.geteuid() and info.st_mode == mode
            and (stat.S_ISDIR(mode) or info.st_nlink == 1), f"unsafe recovery path: {path}")


def read(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"unsafe table: {path}")
    attrs = {k: base64.b64encode(os.getxattr(path, k)).decode() for k in os.listxattr(path)}
    return {"text": path.read_bytes().decode(), "uid": info.st_uid, "gid": info.st_gid,
            "mode": stat.S_IMODE(info.st_mode), "attrs": attrs}


def replace(path, state):
    if state is None:
        path.unlink(missing_ok=True)
    else:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".infra-storage-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(state["text"].encode())
                stream.flush()
                os.fchown(fd, state["uid"], state["gid"])
                os.fchmod(fd, state["mode"])
                for key in set(os.listxattr(fd)) - state["attrs"].keys():
                    os.removexattr(fd, key)
                for key, value in state["attrs"].items():
                    os.setxattr(fd, key, base64.b64decode(value))
                os.fsync(fd)
            require(read(Path(tmp)) == state, "staged metadata or content mismatch")
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)
    sync(path.parent)


class Transaction:
    def __init__(self, root):
        self.etc = root / "etc"
        self.home = root / "root"
        self.pending = self.home / "infra-storage.pending"
        for path in (self.etc, self.home):
            info = path.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
                    and not info.st_mode & 0o022, f"unsafe directory: {path}")

    def __enter__(self):
        self.fd = os.open(self.etc, os.O_DIRECTORY)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            raise
        return self

    def __exit__(self, *args):
        os.close(self.fd)

    def clear(self):
        try:
            self.pending.lstat()
        except FileNotFoundError:
            return
        raise ValueError("incomplete storage transaction; inspect offline")

    def snapshot(self):
        return {name: read(self.etc / name) for name in TABLES}

    def prepare(self, old, new):
        self.clear()
        path = Path(tempfile.mkdtemp(dir=self.home, prefix="infra-storage-staging-"))
        record = {"old": old, "new": new}
        data = json.dumps(record, sort_keys=True).encode()
        file = path / hashlib.sha256(data).hexdigest()
        with os.fdopen(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out)
        sync(path)
        require(self.load(path) == record, "backup verification failed")
        path.rename(self.pending)
        sync(self.home)

    def load(self, path):
        private(path, stat.S_IFDIR | 0o700)
        file, = path.iterdir()
        private(file, stat.S_IFREG | 0o600)
        data = file.read_bytes()
        require(hashlib.sha256(data).hexdigest() == file.name, "damaged recovery copy")
        return json.loads(data)

    def finish(self, status):
        dest = self.home / f"infra-storage-{status}-{uuid.uuid4().hex}"
        self.pending.rename(dest)
        sync(self.home)
        return str(dest)

    def restore(self):
        record = self.load(self.pending)
        old, new = record["old"], record["new"]
        live = self.snapshot()
        for name in TABLES:
            require(live[name] in (old[name], new[name]), f"{name}: unexpected state; manual recovery required")
        for name in reversed(TABLES):
            if live[name] != old[name]:
                require(self.snapshot() == live, "concurrent edit during storage rollback")
                replace(self.etc / name, old[name])
                live[name] = old[name]
        sync(self.etc)
        require(self.snapshot() == old, "rollback verification failed")
        return self.finish("restored")

    def apply(self, old, new, verify):
        self.prepare(old, new)
        expected = old.copy()
        try:
            for name in TABLES:
                if old[name] != new[name]:
                    require(self.snapshot() == expected, "concurrent storage edit")
                    replace(self.etc / name, new[name])
                    expected[name] = new[name]
            require(self.snapshot() == new, "storage verification failed")
            verify()
            return self.finish("installed")
        except Exception as error:
            # A directory sync can fail after the final rename. Keep the verified
            # pair and report the uncertain commit instead of guessing its state.
            if not self.pending.exists():
                raise Incomplete("verified storage installed; check recovery directory durability offline") from error
            try:
                backup = self.restore()
            except Exception as failure:
                raise Incomplete("storage rollback incomplete; inspect offline") from failure
            raise ValueError(f"storage installation failed; restored originals: {backup}") from error


def offline():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "restore"))
    parser.add_argument("--root", type=Path, default=Path("/"))
    parser.add_argument("--backup", help="completed infra-storage-installed-* directory name")
    args = parser.parse_args()
    with Transaction(args.root) as tx:
        path = tx.pending
        if args.backup:
            tx.clear()
            require(re.fullmatch("infra-storage-installed-[0-9a-f]{32}", args.backup), "invalid backup name")
            path = tx.home / args.backup
        record = tx.load(path)
        live = tx.snapshot()
        for name in TABLES:
            matches = [k for k in ("old", "new") if live[name] == record[k][name]]
            print(name, "/".join(matches) or "unexpected")
        if args.action == "restore":
            if args.backup:
                require(live == record["new"], "live files differ from installed pair")
                tx.prepare(record["old"], live)
            print("Restored and verified:", tx.restore())


if __name__ == "__main__":
    try:
        offline()
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Recovery stopped: {type(exc).__name__}; check paths, permissions and pair state")
