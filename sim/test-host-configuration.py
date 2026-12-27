"""Run configure.yml on local filesystem fixtures, without becoming root."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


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
        for folder in ("roles/host_access", "roles/host_network", "roles/leap_system", "playbooks/_shared"):
            for path in (self.controller / folder).rglob("*.yml"):
                text = path.read_text()
                text = re.sub(r'(?<!\w)/(etc|usr|boot)/', str(self.root) + r'/\1/', text)
                text = text.replace("owner: root", f'owner: "{os.getuid()}"')
                text = text.replace("group: root", f'group: "{os.getgid()}"')
                text = text.replace("path: /root", f"path: {self.root}/root")
                text = text.replace("stat.uid != 0", f"stat.uid != {os.getuid()}")
                text = text.replace("stat.gid != 0", f"stat.gid != {os.getgid()}")
                text = re.sub(r'ansible\.(builtin\.(user|group|getent|systemd_service)|posix\.firewalld):',
                              'fixture_state:', text)
                path.write_text(text)
        library = self.controller / "library"
        module = library / "guarded_file.py"
        text = module.read_text().replace("uid=0, gid=0", "uid=os.getuid(), gid=os.getgid()")
        text = text.replace('root = Path("/")', f'root = Path("{self.root}")')
        (self.root / "mountinfo").touch()
        text = text.replace("/proc/self/mountinfo", str(self.root / "mountinfo"))
        module.write_text(re.sub(r'"/(etc|usr|root|run)', '"' + str(self.root) + r'/\1', text))
        (library / "fixture_state.py").write_text(f"""#!/usr/bin/python
from pathlib import Path
from ansible.module_utils.basic import AnsibleModule
m = AnsibleModule(argument_spec={{k: dict(type='raw') for k in
    'name shell database append groups gid enabled masked state service permanent immediate'.split()}},
    supports_check_mode=True)
p = m.params
if p['service']:
    assert p['permanent'] and not p['immediate']
    if Path('{self.repo}/no-firewall').exists():
        m.fail_json(msg='missing firewall bindings')
elif p['state']:
    m.fail_json(msg='unexpected service action')
m.exit_json(changed=False, ansible_facts=dict(getent_passwd={{'gavin': []}}, getent_group={{}}))
""")
        play = self.controller / "playbooks/hosts/configure.yml"
        play.write_text(re.sub(r"        \. /etc/os-release.*?      register:",
                               "        fixture-identity\n      register:", play.read_text(), flags=re.S)
                        .replace("ansible.posix.firewalld:", "fixture_state:"))
        self.log = self.repo / "calls"
        for cmd in ("usr/bin/cloudflared", "usr/local/bin/cloudflared", "usr/sbin/sshd",
                    "usr/sbin/visudo", "usr/bin/fish", "usr/bin/rc-update", "usr/bin/systemctl",
                    "usr/bin/findmnt", "usr/bin/fixture-identity"):
            path = self.root / cmd
            path.write_text(f"""#!/bin/sh
echo "$0 $*" >> {self.log}
case $0 in
  *fixture-identity) cat {self.repo}/identity ;;
  *sshd) if test "$*" = "-t"; then
           ! grep -qs COMBINED {self.root}/etc/ssh/sshd_config.d/10-infra.conf
         else ! grep -q INVALID "$3"; fi ;;
  *visudo) if test "$1" = -cf; then ! grep -q INVALID "$2"; fi ;;
  *cloudflared) test "$4 $5" = 'ingress validate' && ! grep -q INVALID "$3" ;;
  *systemctl) test "$1" = add-wants || exit 1
              mkdir -p {self.root}/etc/systemd/system/rescue.target.wants
              touch "{self.root}/etc/systemd/system/rescue.target.wants/$3" ;;
  *rc-update) test "$*" = -u ;;
  *findmnt) test ! -e {self.repo}/unmounted ;;
esac
""")
            path.chmod(0o755)

    def play(self, host, *args, failure=None, identity=None):
        (self.repo / "identity").write_text((identity or host) + "\n" +
                                            ("alpine\nopenrc\n" if host == "two" else "opensuse-leap\nsystemd\n"))
        proc = subprocess.run(
            ["ansible-playbook", "playbooks/hosts/configure.yml", "--limit", host,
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
        for src in (REPO / "hosts" / host / folder).iterdir():
            fields = dict(re.findall(r"^# infra-(\w+):\s*(.*)$", src.read_text(), re.M))
            dest = self.root / fields["path"].lstrip("/") / fields["name"]
            if src.name.startswith(("backup-", "restore-", "rsyncd-", "sudoers-backup",
                                    "sudoers-restore", "snapper-", "zero-known-", "crypttab")):
                self.assertFalse(dest.exists(), dest)
                continue
            self.assertEqual(dest.read_bytes(), src.read_bytes(), dest)
            if src.name != "extraconfig.txt":
                self.assertEqual(dest.stat().st_mode & 0o7777, int(fields["mode"], 8), dest)
        self.assertFalse((self.root / "etc/fstab").exists())
        self.assertNotRegex(self.log.read_text(), r"systemctl .*(start|reload|stop)")

    def test_one(self):
        self.play("one")
        self.verify("one")
        self.assertIn("changed=0", self.play("one"))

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
        self.play("three", "--check", "--diff")
        self.assertFalse(any(p.is_file() for p in (self.root / "etc").rglob("*")))
        self.play("three")
        self.verify("three")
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


if __name__ == "__main__":
    unittest.main()
