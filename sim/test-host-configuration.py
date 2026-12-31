"""Run configure.yml on local filesystem fixtures, without becoming root."""
import configparser
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]


class Sudoers(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("policy", REPO / "ansible/module_utils/infra_sudoers.py")
        self.policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.policy)
        self.ok = b"/etc/sudoers.d/50-gavin: parsed OK\n"
        self.error = b"/usr/etc/sudoers: bad permissions, should be mode 0440\n"
        self.digest = hashlib.sha256(b"policy").hexdigest().encode()
        self.record = b"/usr/etc/sudoers 6 0 " + self.digest + b" 0100444 root root 0 0 0 X\n"

    def check(self, error=None, rpm=None, mode=0o100444, uid=0, links=1, code=1,
              explicit=0, includes=None, distro="opensuse-leap"):
        def command(*args):
            if args == ("/usr/sbin/visudo", "-c"):
                return subprocess.CompletedProcess(args, code, self.ok, self.error if error is None else error)
            if args == ("/usr/bin/rpm", "-q", "--dump", "sudo"):
                return subprocess.CompletedProcess(args, 0, self.record if rpm is None else rpm, b"")
            self.assertEqual(args, ("/usr/sbin/visudo", "-cf", "/usr/etc/sudoers"))
            return subprocess.CompletedProcess(args, explicit, b"/usr/etc/sudoers: parsed OK\n" +
                                               (self.ok if includes is None else includes), b"")

        meta = os.stat_result((mode, 1, 1, links, uid, 0, 6, 0, 0, 0))
        with patch.object(self.policy, "check", command), \
                patch.object(Path, "read_text", return_value=f'ID="{distro}"'), \
                patch.object(Path, "lstat", return_value=meta), \
                patch.object(Path, "read_bytes", return_value=b"policy"):
            self.policy.validate_sudoers_policy()

    def test_vendor_policy(self):
        self.check()
        self.check(code=0, error=b"", distro="other")
        for case in [
            dict(error=b""), dict(code=2), dict(error=self.error + b"private syntax error\n"),
            dict(error=self.error.replace(b"/usr/etc/sudoers", b"/etc/sudoers.d/60-restore")),
            dict(mode=0o100644), dict(mode=0o120444), dict(uid=1), dict(links=2),
            dict(rpm=b""), dict(rpm=self.record.replace(self.digest, b"bad")),
            dict(rpm=self.record.replace(b"0100444", b"0100440")), dict(distro="other"),
            dict(explicit=1), dict(includes=b""),
        ]:
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "^full sudo policy validation failed$"):
                self.check(**case)


class Configure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.controller = self.repo / "ansible"
        self.root = self.repo / "target"
        shutil.copytree(REPO / "ansible", self.controller)
        shutil.copytree(REPO / "hosts", self.repo / "hosts", symlinks=True)
        (self.repo / "leap").mkdir()
        shutil.copy(REPO / "leap/motd", self.repo / "leap")
        for folder in ("etc/motd.d", "root", "usr/bin", "usr/sbin", "usr/local/bin", "boot/efi"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        # Only the fixture has a fake filesystem root, user IDs, and system binaries.
        # Never invoke real account, firewall or unit management against the controller.
        for folder in ("roles/host_access", "roles/host_network", "roles/leap_system", "roles/backup",
                       "roles/tailscale_exit", "host_vars", "playbooks/_shared"):
            for path in (self.controller / folder).rglob("*.yml"):
                text = path.read_text()
                text = re.sub(r'(?<!\w)/(etc|usr|boot|home|rsyncd-munged)\b', str(self.root) + r'/\1', text)
                text = text.replace("stat.uid == 0", f"stat.uid == {os.getuid()}")
                text = text.replace("argv: [passwd,", "argv: [fixture-passwd,")
                text = text.replace("argv: [id,", "argv: [fixture-id,")
                text = text.replace("owner: root", f'owner: "{os.getuid()}"')
                text = text.replace("group: root", f'group: "{os.getgid()}"')
                text = text.replace("path: /root", f"path: {self.root}/root")
                text = text.replace("stat.uid != 0", f"stat.uid != {os.getuid()}")
                text = text.replace("stat.gid != 0", f"stat.gid != {os.getgid()}")
                text = re.sub(r'ansible\.(builtin\.(user|group|getent|systemd_service)|posix\.firewalld):',
                              'fixture_state:', text)
                path.write_text(text)
        library = self.controller / "library"
        storage = library / "fstab_crypttab.py"
        storage.write_text(storage.read_text().replace('Path("/")', f'Path("{self.root}")')
                           .replace("uid=0, gid=0", f"uid={os.getuid()}, gid={os.getgid()}"))
        (self.root / "proc/self").mkdir(parents=True)
        (self.root / "proc/self/mountinfo").touch()
        (self.root / "etc/fstab").write_text("/dev/root / btrfs defaults 0 0\n")
        devices = self.root / "dev/disk/by-uuid"
        devices.mkdir(parents=True)
        for table in (self.repo / "hosts").glob("*/leap/fstab.append"):
            for device in re.findall(r"^UUID=(\S+)", table.read_text(), re.M):
                (devices / device).touch()
        module = library / "guarded_file.py"
        text = module.read_text().replace("uid=0, gid=0", "uid=os.getuid(), gid=os.getgid()")
        text = text.replace('root = Path("/")', f'root = Path("{self.root}")')
        (self.root / "mountinfo").touch()
        text = text.replace("/proc/self/mountinfo", str(self.root / "mountinfo"))
        module.write_text(re.sub(r'"/(etc|usr|root|run)', '"' + str(self.root) + r'/\1', text))
        policy = self.controller / "module_utils/infra_sudoers.py"
        policy.write_text(policy.read_text().replace('"/usr/sbin/visudo"', f'"{self.root}/usr/sbin/visudo"'))
        (library / "fixture_state.py").write_text(f"""#!/usr/bin/python
from pathlib import Path
from ansible.module_utils.basic import AnsibleModule
m = AnsibleModule(argument_spec={{k: dict(type='raw') for k in
    'name shell database append groups gid enabled masked state service permanent immediate zone interface'.split()}},
    supports_check_mode=True)
p = m.params
if p['interface']:
    assert p['interface'] == 'tailscale0' and p['zone'] == 'public'
    assert p['permanent'] and not p['immediate']
elif p['service']:
    assert p['permanent'] and not p['immediate']
    if Path('{self.repo}/no-firewall').exists():
        m.fail_json(msg='missing firewall bindings')
elif p['state']:
    m.fail_json(msg='unexpected service action')
accounts = {{'gavin': []}}
groups = {{}}
host = Path('{self.repo}/identity').read_text().splitlines()[0]
for name, number in [('backup', '481'), ('restore', '482')]:
    if host == 'zero' and name == 'restore':
        continue
    shell = '{self.root}/usr/sbin/nologin' if name == 'backup' and host == 'three' else '/bin/bash'
    if Path('{self.repo}/wrong-shell').exists():
        shell = '/bin/sh'
    accounts[name] = ['x', number, number, '', '{self.root}/home/' + name, shell]
    groups[name] = ['x', number, '']
m.exit_json(changed=False, ansible_facts=dict(getent_passwd=accounts, getent_group=groups))
""")
        play = self.controller / "playbooks/hosts/configure.yml"
        identity = play.with_name("_identity.yml")
        identity.write_text(re.sub(r"    \. /etc/os-release.*?  register:",
                                   "    fixture-identity\n  register:", identity.read_text(), flags=re.S))
        play.write_text(play.read_text().replace("ansible.posix.firewalld:", "fixture_state:")
                        .replace("ansible.builtin.getent:", "fixture_state:"))
        self.log = self.repo / "calls"
        for cmd in ("usr/bin/cloudflared", "usr/local/bin/cloudflared", "usr/sbin/sshd", "usr/sbin/nft",
                    "usr/sbin/visudo", "usr/bin/fish", "usr/bin/rc-update", "usr/bin/systemctl",
                    "usr/bin/findmnt", "usr/bin/fixture-identity", "usr/bin/fixture-passwd", "usr/bin/fixture-id"):
            path = self.root / cmd
            path.write_text(f"""#!/bin/sh
echo "$0 $*" >> {self.log}
case $0 in
  *nft) test "$*" = "--check --file -" && grep -q 'oifname != "wlan0"' ;;
  *fixture-identity) cat {self.repo}/identity ;;
  *fixture-passwd) if test -e {self.repo}/unlocked; then echo "$2 P"; else echo "$2 L"; fi ;;
  *fixture-id) if test -e {self.repo}/extra-group; then echo '481 0'
               elif test "$2" = backup; then echo 481; else echo 482; fi ;;
  *sshd) if test "$*" = "-t"; then
           ! grep -qs COMBINED {self.root}/etc/ssh/sshd_config.d/10-infra.conf
         else ! grep -q INVALID "$3"; fi ;;
  *visudo) if test "$1" = -cf; then ! grep -q INVALID "$2"
           else ! grep -qs COMBINED {self.root}/etc/sudoers.d/60-*; fi ;;
  *cloudflared) test "$4 $5" = 'ingress validate' && ! grep -q INVALID "$3" ;;
  *systemctl) test "$1" = add-wants || exit 1
              mkdir -p {self.root}/etc/systemd/system/rescue.target.wants
              touch "{self.root}/etc/systemd/system/rescue.target.wants/$3" ;;
  *rc-update) test "$*" = -u ;;
  *findmnt) test ! -e {self.repo}/unmounted ;;
esac
""")
            path.chmod(0o755)

    def play(self, host, *args, failure=None, identity=None, play="hosts/configure"):
        (self.repo / "identity").write_text((identity or host) + "\n" +
                                            ("alpine\nopenrc\n" if host == "two" else "opensuse-leap\nsystemd\n"))
        proc = subprocess.run(
            ["ansible-playbook", f"playbooks/{play}.yml", "--limit", host,
             "-e", '{"ansible_connection":"local","ansible_become":false}', *args],
            env=dict(os.environ, PATH=f"{self.root}/usr/bin:{self.root}/usr/sbin:" + os.environ["PATH"],
                     ANSIBLE_CONFIG=str(self.controller / "ansible.cfg")),
            cwd=self.controller, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if failure:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertIn(failure, proc.stdout)
        else:
            self.assertEqual(proc.returncode, 0, proc.stdout)
        return proc.stdout

    def verify(self, host):
        folder = "system" if host == "two" else "leap/system"
        sources = list((REPO / "hosts" / host / folder).iterdir())
        if host in ("one", "zero"):
            sources.append(REPO / "sim/host-configuration" / f"{host}.nmconnection")
        if host in ("zero", "three"):
            side = "sender" if host == "zero" else "receiver"
            sources.extend((REPO / "ansible/roles/backup/files" / side).iterdir())
        for src in sources:
            fields = dict(re.findall(r"^# infra-(\w+):\s*(.*)$", src.read_text(), re.M))
            dest = self.root / fields["path"].lstrip("/") / fields["name"]
            self.assertEqual(dest.read_bytes(), src.read_bytes(), dest)
            if src.name != "extraconfig.txt":
                self.assertEqual(dest.stat().st_mode & 0o7777, int(fields["mode"], 8), dest)
        table = (self.root / "etc/fstab").read_text()
        self.assertTrue(table.startswith("/dev/root / btrfs defaults 0 0\n"))
        if host == "two":
            self.assertNotIn("infra storage", table)
        else:
            self.assertIn((REPO / "hosts" / host / "leap/fstab.append").read_text(), table)
            self.assertEqual(table.count("# BEGIN infra storage"), 1)
        self.assertFalse((self.root / "media").exists())
        self.assertFalse((self.root / "var/lib/backup-alert").exists())
        if host in ("zero", "three"):
            for user in (["backup"] if host == "zero" else ["backup", "restore"]):
                home = self.root / "home" / user
                for path in (home, home / ".ssh"):
                    self.assertEqual(path.stat().st_mode & 0o7777, 0o755)
            wants = self.root / "etc/systemd/system/timers.target.wants"
            if host == "zero":
                timer = wants / "snapper-immich.timer"
                self.assertEqual(timer.readlink(), wants.parent / timer.name)
            else:
                self.assertFalse(wants.exists())
        self.assertNotRegex(self.log.read_text(), r"systemctl .*(start|reload|stop)")

    def test_one(self):
        self.play("one")
        self.verify("one")
        self.assertIn("changed=0", self.play("one"))

    def test_four(self):
        self.play("four", "--check")
        self.assertFalse((self.root / "etc/infra-exit.nft").exists())
        self.play("four")
        self.verify("four")
        self.assertFalse((self.root / "etc/NetworkManager/system-connections").exists())
        self.assertIn('oifname != "wlan0"', (self.root / "etc/infra-exit.nft").read_text())
        self.assertTrue((self.root / "etc/systemd/system/tailscaled.service.d/infra-exit.conf").exists())
        self.assertIn("changed=0", self.play("four"))

    def test_exit_activation(self):
        # Never consult the controller's service manager, kernel or Tailscale socket.
        play = self.controller / "playbooks/hosts/activate-exit-node.yml"
        play.write_text(play.read_text().replace("path: /etc/", f"path: {self.root}/etc/"))
        role = self.controller / "roles/tailscale_exit"
        probe = role / "files/check.sh"
        probe.write_text(probe.read_text().replace("/run/tailscale-temp", f"{self.root}/temp")
                         .replace("/proc/sys/net/ipv4/ip_forward", str(self.root / "forward"))
                         .replace("/proc/sys/net/ipv6/conf/all/forwarding", str(self.root / "forward")))
        (self.root / "forward").write_text("1\n")
        (self.root / "etc/infra-exit.nft").write_text(
            (role / "templates/exit.nft.j2").read_text().replace("{{ tailscale_exit_interface }}", "wlan0"))
        dropin = self.root / "etc/systemd/system/tailscaled.service.d/infra-exit.conf"
        dropin.parent.mkdir(parents=True)
        shutil.copy(role / "files/exit.conf", dropin)
        for name, body in {
            "systemctl": 'test "$*" = "is-active --quiet tailscaled"',
            "nft": f'test "$*" = "-j list table inet infra_exit" && cat {self.root}/rules',
            "firewall-cmd": 'echo public',
            "tailscale": f"""case "$1" in
  status) cat {self.root}/status ;;
  debug) cat {self.root}/prefs ;;
  set) echo "$*" >> {self.log}
       echo '{{"AdvertiseRoutes":["::/0","0.0.0.0/0"],"RunSSH":false,"CorpDNS":false,"RouteAll":false}}' > {self.root}/prefs ;;
  *) exit 1 ;;
esac""",
        }.items():
            cmd = self.root / "usr/bin" / name
            cmd.write_text("#!/bin/sh\n" + body + "\n")
            cmd.chmod(0o755)
        args = dict(play="hosts/activate-exit-node")
        rules = [{"chain": {"hook": hook}} for hook in ["input", "forward"]]
        (self.root / "rules").write_text(json.dumps({"nftables": rules}))
        self.play("one", failure="Require an explicitly configured exit node", **args)
        status = dict(BackendState="Running", Self=dict(Online=True, Tags=["tag:fleet"]), TailscaleIPs=["100.64.0.1"])
        (self.root / "status").write_text(json.dumps(status))
        (self.root / "prefs").write_text("{}")
        self.play("four", failure="Check tag, guard", **args)
        status["Self"]["Tags"] = ["tag:four"]
        (self.root / "status").write_text(json.dumps(status))
        self.play("four", failure="Check tag, guard", **args)
        rules.extend({"rule": {"chain": hook, "expr": [{"match": {
            "left": {"meta": {"key": "oifname"}}, "right": "wlan0"}}, {"drop": None}]}}
                     for hook in ["input", "forward"])
        (self.root / "rules").write_text(json.dumps({"nftables": rules}))
        (self.root / "prefs").write_text('{"AdvertiseRoutes":["10.0.0.0/8"]}')
        self.play("four", failure="unexpected subnet routes", **args)
        (self.root / "prefs").write_text("{}")
        self.assertIn("changed=1", self.play("four", "--check", **args))
        self.assertNotIn("set --advertise", self.log.read_text())
        self.assertIn("changed=1", self.play("four", **args))
        self.assertIn("changed=0", self.play("four", **args))
        self.assertEqual(self.log.read_text().count("set --advertise-exit-node"), 1)

    def test_four_policy(self):
        policy = json.loads((REPO / "hosts/four/leap/tailscale/policy.json").read_text())
        shared = [g for g in policy["grants"] if set(g["src"]) & {"*", "autogroup:shared"}]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["dst"], ["autogroup:internet"])
        self.assertEqual(shared[0]["via"], ["tag:four"])
        self.assertEqual(len(policy["grants"]), 2)
        self.assertEqual(shared[0]["src"], ["autogroup:member", "autogroup:shared"])
        self.assertNotIn("ssh", policy)
        self.assertIn(dict(src=["autogroup:member", "tag:fleet"], dst=["tag:four"], ip=["tcp:22"]),
                      policy["grants"])

    def test_setup_preview(self):
        # Keep the package decision, pin comparison and imported configure play.
        # Replace system probes in the disposable controller, never run a transaction.
        for name in ("packages", "pins", "tailscale-repo.gpg"):
            shutil.copy(REPO / "leap" / name, self.repo / "leap")
        plays = self.controller / "playbooks/hosts"
        for name in ("docker", "systemd-run"):
            stub = self.root / "usr/bin" / name
            stub.write_text(f'#!/bin/sh\necho "$0 $*" >> {self.log}\necho fixture-container\n')
            stub.chmod(0o755)
        setup = plays / "setup-leap.yml"
        text = setup.read_text()
        for register, output in (("setup_lack", "ID=opensuse-leap package=strace"),
                                 ("setup_extras", "baseline tmux"),
                                 ("setup_pending", "none"),
                                 ("setup_ways", "tunnel Running")):
            text, count = re.subn(
                rf"      ansible.builtin.(?:raw|shell): \|\n(?:        .*\n|\n)+?      register: {register}\n",
                lambda _: f"      ansible.builtin.shell: printf '%s\\n' {output}\n      register: {register}\n",
                text)
            self.assertEqual(count, 1)
        setup.write_text(text)
        pins = plays / "_leap-pins-read.yml"
        pins.write_text(re.sub(r"  ansible.builtin.shell: \|.*?  register: upd_before",
                               "  ansible.builtin.shell: echo arch=x86_64; echo cloudflared=; echo compose=\n"
                               "  register: upd_before", pins.read_text(), flags=re.S))
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        args = dict(play="hosts/setup-leap")
        self.play("one", "--check", failure="Require committed controller inputs", **args)
        subprocess.run(["git", "add", "hosts", "leap", "ansible"], cwd=self.repo, check=True)
        subprocess.run(["git", "-c", "user.name=Sim", "-c", "user.email=sim@example.invalid",
                        "commit", "-qm", "fixture"], cwd=self.repo, check=True)
        result = self.play("one", "--check", **args)
        for message in ("package=strace", "On no list: tmux", "Would reboot for: the missing packages",
                        "one would be REBOOTED", "fixture-container", "every live session",
                        "Install the wired profile", "Validate and install fstab and, where managed, crypttab"):
            self.assertIn(message, result)
        self.assertFalse((self.root / "etc/NetworkManager").exists())
        self.assertFalse(list((self.root / "root").iterdir()))
        self.assertNotIn("reboot", self.log.read_text())

    def test_fstab_crypttab(self):
        fstab = self.root / "etc/fstab"
        crypt = self.root / "etc/crypttab"
        original = fstab.read_text() + "# LOCAL-ONLY-DRIFT\n"
        fstab.write_text(original)
        args = ("--tags", "fstab_crypttab", "--diff")
        self.play("three", *args, identity="zero", failure="Unexpected host identity")
        preview = self.play("three", *args, "--check")
        for label in ("/etc/crypttab", "/etc/fstab", "/media/backup", "WXB2D76N8PYJ"):
            self.assertIn(label, preview)
        self.assertNotIn("LOCAL-ONLY-DRIFT", preview)
        self.assertEqual(fstab.read_text(), original)
        self.assertFalse(crypt.exists())
        self.assertFalse(list((self.root / "root").iterdir()))
        self.assertIn("infra-storage-installed-", self.play("three", *args))
        self.assertIn("changed=0", self.play("three", *args, "--check"))
        self.assertIn("changed=0", self.play("three", *args))
        crypt.chmod(0o600)
        self.assertIn("0600", self.play("three", *args, "--check"))
        self.assertEqual(crypt.stat().st_mode & 0o777, 0o600)
        self.play("three", *args)
        self.assertEqual(crypt.stat().st_mode & 0o777, 0o644)
        pending = self.root / "root/infra-storage.pending"
        pending.mkdir()
        self.play("three", *args, "--check", failure="incomplete storage transaction")
        pending.rmdir()
        source = self.repo / "hosts/three/leap/system/crypttab"
        native = source.read_text()
        source.write_text(native.replace("0644", "0666"))
        self.play("three", *args, failure="unexpected tracked crypttab header")
        source.write_text(native)
        saved = crypt.read_text()
        crypt.write_text(saved + "# LOCAL-ONLY-DRIFT\n")
        for mode in (("--check",), ()):
            output = self.play("three", *args, *mode, "-vvv", failure="managed storage changed locally")
            self.assertNotIn("LOCAL-ONLY-DRIFT", output)
        self.assertEqual(crypt.read_text(), saved + "# LOCAL-ONLY-DRIFT\n")
        self.assertTrue(fstab.read_text().startswith(original))

    def test_fstab_crypttab_ordering(self):
        # Run the actual role with the inventory's primary mount declarations.
        fstab = self.root / "etc/fstab"
        image = "/dev/root / btrfs defaults\n/dev/boot /boot/efi vfat defaults 0\n"
        fstab.write_text(image)
        for host in ("three", "zero"):
            source = self.repo / "hosts" / host / "leap/fstab.append"
            rows = source.read_text().splitlines(keepends=True)
            dependency = re.search(r"x-systemd\.after=systemd-cryptsetup@[^,]+,", rows[0]).group()
            args = ("--tags", "fstab_crypttab", "--check", "--diff")
            self.assertIn("/etc/crypttab", self.play(host, *args))
            rows[0] = rows[0].replace(dependency, "")
            if host == "zero":
                self.assertIn("/mnt", rows[2])
                rows[2] = rows[2].replace("noauto,", "noauto," + dependency)
            source.write_text("".join(rows))
            self.play(host, *args, failure="incomplete encrypted filesystem dependencies")
            self.assertEqual(fstab.read_text(), image)
            self.assertFalse((self.root / "etc/crypttab").exists())
            self.assertFalse(list((self.root / "root").iterdir()))

    def test_zero(self):
        profile = self.root / "etc/NetworkManager/system-connections/wired.nmconnection"
        profile.parent.mkdir(parents=True)
        marker = "LOCAL-ONLY-DRIFT"
        local = f"[802-1x]\npassword={marker}\n"
        profile.write_text(local)
        profile.chmod(0o600)
        self.assertNotIn(marker, self.play("zero", "--check", "--diff", "-vvv"))
        self.assertEqual(profile.read_text(), local)
        self.assertFalse(list((self.root / "root").iterdir()))
        self.assertNotIn(marker, self.play("zero", "--diff", "-vvv"))
        self.verify("zero")
        self.assertIn("changed=0", self.play("zero"))
        backup, = (self.root / "root").glob("infra-recovery-*/wired.nmconnection")
        self.assertEqual(backup.read_text(), local)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(backup.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(profile.parent.iterdir()), [profile])

    def test_preflight(self):
        (self.repo / "no-firewall").touch()
        self.play("zero", failure="missing firewall bindings")
        self.assertFalse((self.root / "etc/ssh").exists())
        (self.root / "mountinfo").write_text("1 2 3 4 5 6 - selinuxfs selinuxfs rw\n")
        module = self.controller / "library/guarded_file.py"
        module.write_text(module.read_text().replace("module.selinux_enabled()", "False"))
        self.play("two", failure="SELinux is active but its bindings are unavailable")
        self.assertFalse((self.root / "etc/ssh").exists())
        (self.root / "mountinfo").write_text("")
        (self.root / "etc/ssh").symlink_to(self.repo)
        self.play("two", failure="unsafe parent directory")
        self.assertFalse((self.repo / "sshd_config.d").exists())
        self.assertFalse((self.root / "etc/init.d").exists())

    def test_three(self):
        key = self.root / "home/backup/.ssh/zero-pull"
        key.parent.mkdir(parents=True)
        key.write_text("local identity placeholder")
        key.chmod(0o600)
        self.play("three", "--check", "--diff")
        self.assertEqual([p for p in (self.root / "etc").rglob("*") if p.is_file()], [self.root / "etc/fstab"])
        self.assertEqual((self.root / "etc/fstab").read_text(), "/dev/root / btrfs defaults 0 0\n")
        self.play("three")
        self.verify("three")
        self.assertIn("changed=0", self.play("three"))
        self.assertEqual(key.read_text(), "local identity placeholder")
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        (self.repo / "unmounted").touch()
        self.play("three", "--check", failure="findmnt")

    def test_two(self):
        self.play("two", "--check", "--diff")
        self.assertFalse((self.root / "etc/init.d").exists())
        self.assertNotIn("rc-update", self.log.read_text())
        self.play("two")
        self.verify("two")
        self.assertIn("changed=0", self.play("two"))
        self.assertEqual(self.log.read_text().count("rc-update -u"), 1)
        init = self.root / "etc/init.d/cloudflared"
        init.write_text(init.read_text() + "# LOCAL-ONLY-DRIFT\n")
        self.assertNotIn("LOCAL-ONLY-DRIFT", self.play("two", "--check", "--diff", "-vvv"))
        init.write_bytes((REPO / "hosts/two/system/cloudflared").read_bytes())
        init.chmod(0o700)
        self.assertIn("0700", self.play("two", "--check", "--diff"))
        self.assertEqual(init.stat().st_mode & 0o777, 0o700)
        self.play("two")
        self.assertEqual(init.stat().st_mode & 0o777, 0o755)
        backup, = (self.root / "root").glob("infra-recovery-*/cloudflared")
        self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
        self.assertEqual(backup.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(init.parent.iterdir()), [init])

    def test_backup_refusals(self):
        for marker, reason in (("wrong-shell", "Review the installed backup identity"),
                               ("unlocked", "Review password lock"),
                               ("extra-group", "Review password lock")):
            flag = self.repo / marker
            flag.touch()
            self.play("three", failure=reason)
            flag.unlink()
        self.assertFalse((self.root / "home").exists())
        home = self.root / "home/restore"
        home.mkdir(parents=True)
        ssh = home / ".ssh"
        ssh.symlink_to(self.repo)
        for args in [("--check",), ()]:
            self.play("three", *args, failure="Unsafe backup parent")
        self.assertFalse((self.repo / "authorized_keys").exists())
        ssh.unlink()
        home.chmod(0o775)
        self.play("three", failure="Unsafe backup parent")
        home.chmod(0o755)
        (self.root / "rsyncd-munged").symlink_to(self.repo / "absent")
        self.play("three", failure="rsyncd-munged to be absent")
        self.assertFalse((self.root / "etc/rsyncd-restore.conf").exists())

    def test_active_sudo_policy(self):
        dest = self.root / "etc/sudoers.d/60-backup"
        dest.parent.mkdir()
        dest.write_text("COMBINED\n")
        dest.chmod(0o440)
        for args in [("--check",), ()]:
            self.play("zero", *args, failure="full sudo policy validation failed")
            self.assertFalse((self.root / "etc/ssh").exists())
            self.assertEqual(dest.read_text(), "COMBINED\n")

    def test_backup_sudo(self):
        source = self.controller / "roles/backup/files/sender/sudoers-backup"
        original = source.read_text()
        source.write_text(original + "INVALID\n")
        self.play("zero", failure="sudoers preflight failed")
        self.assertFalse((self.root / "home").exists())
        source.write_text(original + "COMBINED\n")
        dest = self.root / "etc/sudoers.d/60-backup"
        dest.write_text("prior\n")
        dest.chmod(0o440)
        self.play("zero", failure="verified rollback")
        self.assertEqual(dest.read_text(), "prior\n")
        self.assertEqual(dest.stat().st_mode & 0o777, 0o440)
        self.assertFalse((self.root / "home/backup/.ssh/authorized_keys").exists())

    def test_restore_selection(self):
        play = "storage/create-restore-key"
        path = self.controller / f"playbooks/{play}.yml"
        path.write_text(path.read_text().replace("/root", str(self.root / "root"))
                        .replace("stat.uid == 0", f"stat.uid == {os.getuid()}")
                        .replace("owner: root", f'owner: "{os.getuid()}"')
                        .replace("group: root", f'group: "{os.getgid()}"')
                        .replace("stat -c 'mode=%U %a'", "stat -c 'mode=root %a'")
                        .replace("/etc/ssh/ssh_host_ed25519_key.pub", str(self.root / "host.pub"))
                        .replace("/usr/bin/tailscale", str(self.root / "usr/bin/tailscale")))
        binary = self.root / "usr/bin/tailscale"
        binary.write_text("""#!/bin/sh
case $1 in
  status) echo '{"BackendState":"Running"}' ;;
  ip) echo 100.64.0.1 ;;
esac
""")
        binary.chmod(0o755)
        for host in ("one", "two", "three"):
            self.play(host, "--check", play=play, failure="Only the backup sender")
        self.assertIn("DRY RUN: the key does not exist", self.play("zero", "--check", play=play))
        self.assertFalse((self.root / "root/.ssh").exists())
        (self.root / "root/.ssh").symlink_to(self.repo)
        self.play("zero", "--check", play=play, failure="Unsafe backup parent")
        (self.root / "root/.ssh").unlink()
        key = self.root / "root/.ssh/restore"
        key.parent.mkdir(mode=0o700)
        key.touch(mode=0o600)
        self.play("zero", "--check", play=play, failure="Review the installed restore key pair")
        public = key.with_suffix(".pub")
        public.write_text("ssh-ed25519 fixture LOCAL-COMMENT\n")
        (self.root / "host.pub").write_text("ssh-ed25519 fixtureHost HOST-COMMENT\n")
        stub = self.root / "usr/bin/ssh-keygen"
        stub.write_text("""#!/bin/sh
case $1 in
  -y) echo ssh-ed25519 fixture ;;
  -lf) read -r kind blob
       test "$kind" = ssh-ed25519 && test "$blob" != badHost || exit 1
       echo '256 SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG no comment (ED25519)' ;;
  *) exit 1 ;;
esac
""")
        stub.chmod(0o755)
        output = self.play("zero", "--check", "-vvv", play=play)
        self.assertIn("Already there, not touched", output)
        self.assertIn("ssh-ed25519 fixture zero restore", output)
        self.assertIn("fixtureHost", output)
        self.assertNotIn("LOCAL-COMMENT", output)
        self.assertNotIn("HOST-COMMENT", output)
        self.assertIn("changed=0", output)
        for restore, host in [("wrongPair", "fixtureHost"), ("fixture", "badHost")]:
            public.write_text(f"ssh-ed25519 {restore} LOCAL-COMMENT\n")
            (self.root / "host.pub").write_text(f"ssh-ed25519 {host} HOST-COMMENT\n")
            output = self.play("zero", "--check", "-vvv", play=play, failure="Restore key verification failed")
            for marker in ("Send the infra agent", "Already there", "wrongPair", "fixtureHost",
                           "badHost", "LOCAL-COMMENT", "HOST-COMMENT"):
                self.assertNotIn(marker, output)

    def test_refusals(self):
        self.play("two", failure="Unexpected host identity", identity="one")
        for source, reason, bad in [
            ("one/leap/system/sudoers-gavin", "sudoers preflight failed", "INVALID"),
            ("two/system/cloudflared", "openrc preflight failed", "if ("),
            ("two/system/cloudflared-config.yml", "cloudflared preflight failed", "INVALID"),
            ("two/system/sshd-infra.conf", "sshd preflight failed", "INVALID"),
        ]:
            path = self.repo / "hosts" / source
            data = path.read_text()
            path.write_text(data + bad + "\n")
            self.play(source.split("/")[0], "--check", failure=reason)
            self.play(source.split("/")[0], failure=reason)
            path.write_text(data)
            self.assertFalse((self.root / "etc/ssh").exists())

    def test_rollback(self):
        source = self.repo / "hosts/two/system/sshd-infra.conf"
        source.write_text(source.read_text() + "COMBINED\n")
        dest = self.root / "etc/ssh/sshd_config.d/10-infra.conf"
        self.play("two", failure="verified rollback")
        self.assertFalse(dest.exists())
        dest.write_text("prior\n")
        dest.chmod(0o600)
        self.play("two", failure="verified rollback")
        self.assertEqual(dest.read_text(), "prior\n")
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        dest.unlink()
        dest.symlink_to(source)
        self.play("two", "--check", failure="single regular file")

    def test_label_repair(self):
        # Model SELinux with an unprivileged xattr. Both the incoming label
        # and a non-default original label must survive their respective moves.
        module = self.controller / "library/guarded_file.py"
        text = module.read_text().replace("security.selinux", "user.fixture")
        text = text.replace("module.selinux_enabled()", "True")
        text = text.replace("module.selinux_default_context(str(path), file_type)",
                            "['system_u', 'object_r', 'fixture_t', 's0']")
        module.write_text(text)
        source = self.repo / "hosts/two/system/sshd-infra.conf"
        dest = self.root / "etc/ssh/sshd_config.d/10-infra.conf"
        dest.parent.mkdir(parents=True)
        shutil.copyfile(source, dest)
        dest.chmod(0o644)
        os.setxattr(dest, "user.fixture", b"old\0")
        self.assertIn("fixture_t", self.play("two", "--check", "--diff"))
        self.assertEqual(os.getxattr(dest, "user.fixture"), b"old\0")
        original = source.read_bytes()
        source.write_bytes(original + b"COMBINED\n")
        self.play("two", failure="verified rollback")
        self.assertEqual(os.getxattr(dest, "user.fixture"), b"old\0")
        source.write_bytes(original)
        self.play("two")
        self.assertEqual(os.getxattr(dest, "user.fixture"), b"system_u:object_r:fixture_t:s0\0")


class Backup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = REPO / "ansible/roles/backup/files"
        self.receiver = self.files / "receiver"

    def test_units(self):
        def unit(path):
            config = configparser.ConfigParser(interpolation=None)
            # Shell continuations belong to ExecStart.
            config.read_string(path.read_text().replace("\\\n", ""))
            return config

        sender = unit(self.files / "sender/snapper-immich.service")
        self.assertEqual(sender["Unit"]["ConditionPathIsMountPoint"], "/media/immich")
        wants = unit(self.receiver / "backup-mount.conf")["Unit"]["Wants"]
        self.assertEqual(wants.split(), ["docker.service", "backup-pull.timer", "backup-scrub.timer"])
        for name in ["backup-pull.timer", "backup-scrub.timer"]:
            timer = unit(self.receiver / name)
            self.assertNotIn("Install", timer)
            self.assertEqual(timer["Unit"]["PartOf"], "media-backup.mount")
            self.assertTrue(timer["Timer"].getboolean("Persistent"))
        for name in ["backup-pull.service", "backup-snapshot.service", "backup-scrub.service", "docker-backup.conf"]:
            policy = unit(self.receiver / name)["Unit"]
            self.assertEqual(policy["ConditionPathIsMountPoint"], "/media/backup")
            self.assertEqual(policy["PartOf"], "media-backup.mount")
            for key in ("Wants", "Requires", "RequiresMountsFor", "BindsTo"):
                self.assertNotIn(key, policy)
        pull = unit(self.receiver / "backup-pull.service")
        self.assertEqual(pull["Service"]["User"], "backup")
        self.assertTrue(pull["Service"].getboolean("NoNewPrivileges"))
        self.assertEqual(pull["Unit"]["OnSuccess"], "backup-snapshot.service")

    def test_restricted_commands(self):
        def active(path):
            return [line for line in path.read_text().splitlines() if line and not line.startswith("#")]

        for side, user, address in [("sender", "backup", "100.101.45.78"), ("receiver", "restore", "100.121.158.58")]:
            folder = self.files / side
            key, = active(folder / f"{user}-authorized-keys")
            command = (f"/usr/bin/setpriv --reuid={user} --regid={user} --init-groups "
                       "--inh-caps=+dac_read_search --ambient-caps=+dac_read_search "
                       "--bounding-set=-all,+dac_read_search --no-new-privs "
                       f"/usr/bin/rsync --server --daemon --config=/etc/rsyncd-{user}.conf .")
            self.assertTrue(key.startswith(f'restrict,from="{address}",command="sudo -n {command}" ssh-ed25519 '))
            sudo, = active(folder / f"sudoers-{user}")
            self.assertEqual(sudo.replace("\\", ""), f"{user} ALL=(root) NOPASSWD: {command}")
        ssh = active(self.receiver / "backup-ssh-config")
        for option in ("StrictHostKeyChecking yes", "UpdateHostKeys no", "IdentitiesOnly yes", "HostKeyAlias zero"):
            self.assertIn(option, [line.strip() for line in ssh])
        host, = active(self.receiver / "zero-known-hosts")
        self.assertTrue(host.startswith("zero ssh-ed25519 "))

    def test_pull_and_restore(self):
        # Substitute the SSH transport only. Run both real rsync daemons
        # unprivileged over pipes, with all data inside the fixture.
        def script(name, body):
            path = self.root / name
            path.write_text("#!/bin/sh\n" + body)
            path.chmod(0o755)

        source = self.root / "snapshots/42/snapshot"
        source.mkdir(parents=True)
        (source.parent / "info.xml").touch()
        (source / "photo").write_text("original")
        (source / "link").symlink_to("photo")
        dest = self.root / "array/immich"
        (dest / "current/.snapshots").mkdir(parents=True)
        history = dest / "current/.snapshots/previous"
        history.write_text("retained")
        (dest / "state").mkdir()
        state = dest / "state/pulled"
        state.write_text("prior")
        for folder, name, path, new in [
            ("sender", "backup", "/media/immich/.snapshots", source.parent.parent),
            ("receiver", "restore", "/media/backup/immich", dest),
        ]:
            text = (self.files / folder / f"rsyncd-{name}.conf").read_text()
            self.assertIn("path = " + path, text)
            (self.root / name).write_text(text.replace(path, str(new)))
        script("id", "echo backup")
        script("mountpoint", 'test "$2" = "$PWD/array" && test -f mounted')
        script("ssh", """case "$*" in
  *backup*zero*) conf=backup ;;
  *restore*three*) conf=restore ;;
  *) exit 1 ;;
esac
exec rsync --server --daemon --config="$PWD/$conf" .
""")
        pull = (self.receiver / "backup-pull").read_text()
        script("pull", pull.replace("/media/backup", str(self.root / "array")))

        def run(*args):
            return subprocess.run(args, cwd=self.root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=15, env=dict(os.environ, PATH=str(self.root) + ":" + os.environ["PATH"]))
        locked = run("./pull")
        self.assertNotEqual(locked.returncode, 0)
        self.assertIn("array is locked", locked.stdout)
        self.assertEqual(state.read_text(), "prior")
        (self.root / "mounted").touch()
        result = run("./pull")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(state.read_text().startswith("42 "))
        self.assertEqual(history.read_text(), "retained")
        self.assertFalse((dest / "current/link").is_symlink())
        remote = "restore@three::immich/current/"
        restored = run("rsync", "-a", "-e", "ssh", remote, "restored/")
        self.assertEqual(restored.returncode, 0, restored.stdout)
        self.assertEqual((self.root / "restored/photo").read_text(), "original")
        self.assertEqual((self.root / "restored/link").readlink(), Path("photo"))
        for args, reason in [(("restored/photo", remote), "read only"),
                             (("-L", remote, "restored/"), "refuse --copy-links"),
                             (("restore@three::samba/", "restored/"), "Unknown module")]:
            refused = run("rsync", "-a", "-e", "ssh", *args)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn(reason, refused.stdout)

        # A failed transfer must not leave a success marker for the
        # root snapshot unit, even if a previous pull succeeded.
        script("rsync", """case "$1" in
  --list-only) echo '-rw-r--r-- 1 2026/12/27 00:00:00 43/info.xml' ;;
  *) exit 24 ;;
esac
""")
        failed = run("./pull")
        self.assertEqual(failed.returncode, 24, failed.stdout)
        self.assertIn("files vanished", failed.stdout)
        self.assertFalse(state.exists())
        self.assertEqual(history.read_text(), "retained")


if __name__ == "__main__":
    unittest.main()
