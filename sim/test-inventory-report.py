"""Exercise the fleet inventory report filters and the template that renders them.

The report template keeps its markdown layout in Jinja; the parsing and
classification that is hard to read — and hard to test — as Jinja now lives in
ansible/filter_plugins/fleet_inventory.py. These tests pin both: the filters as
pure functions, and the rendered report byte-for-byte against
sim/inventory-report/golden.md, which was captured from the pre-refactor
template with the same fixtures (published/host/shared networking, missing
peers, failed and empty reads, an unreachable host, partial btrfs failures and
ordering).
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ANSIBLE = ROOT / "ansible"
FIXTURES = Path(__file__).resolve().parent / "inventory-report"
GOLDEN = FIXTURES / "golden.md"


def _load_filters():
    path = ANSIBLE / "filter_plugins" / "fleet_inventory.py"
    spec = importlib.util.spec_from_file_location("fleet_inventory", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FILTERS = _load_filters()

# The eight public container fields the play extracts from container inspection.
# Nothing here adds to them, and nothing may widen what is collected.
PUBLIC_FIELDS = ("name", "image", "state", "restart", "project", "network", "ports", "id")


def _row(name, network="default", ports="", project="proj", restart="always", image="img", id=None):
    return {
        "name": name,
        "image": image,
        "state": "running",
        "restart": restart,
        "project": project,
        "network": network,
        "ports": ports,
        "id": name if id is None else id,
    }


class ClassifyContainers(unittest.TestCase):
    def test_published_host_shared_and_bare(self):
        rows = [
            _row("published", ports="0.0.0.0:2283->2283/tcp "),
            _row("hostnet", network="host"),
            _row("torrent", network="container:peer-abc-123"),
            _row("gluetun", ports="0.0.0.0:8080->8080/tcp ", id="peer-abc-123"),
            _row("solo", project="", restart="no"),
        ]
        out = {c["name"]: c for c in FILTERS.fleet_classify_containers(rows)}
        self.assertEqual(out["published"]["published"], "0.0.0.0:2283->2283/tcp")
        self.assertEqual(out["hostnet"]["published"], "host net — see Listening")
        # Shared namespace resolves the peer id to its stable name, not the id itself.
        self.assertEqual(out["torrent"]["published"], "net of `gluetun`")
        self.assertEqual(out["gluetun"]["published"], "0.0.0.0:8080->8080/tcp")
        self.assertEqual(out["solo"]["published"], "—")

    def test_missing_peer_truncates_to_twelve_characters(self):
        rows = [_row("peer", network="container:aaaaaaaaaaaaaaaa")]
        out = FILTERS.fleet_classify_containers(rows)
        self.assertEqual(out[0]["published"], "net of `aaaaaaaaaaaa`")

    def test_service_name_passes_through_unchanged(self):
        rows = [_row("edge", network="service:gluetun")]
        out = FILTERS.fleet_classify_containers(rows)
        self.assertEqual(out[0]["published"], "net of `gluetun`")

    def test_eight_public_fields_preserved(self):
        rows = [
            _row("a", ports="0.0.0.0:80->80/tcp "),
            _row("b", network="host", project="", restart="no"),
        ]
        for row in FILTERS.fleet_classify_containers(rows):
            self.assertEqual(set(row), set(PUBLIC_FIELDS) | {"published"})


class ParseBtrfs(unittest.TestCase):
    def test_mounts_subvolumes_and_top_level(self):
        parsed = FILTERS.fleet_parse_btrfs([
            "== mount aaaa / rw,relatime,subvolid=284,subvol=/@/.snapshots/6/snapshot",
            "== filesystem aaaa /",
            "ID 256 gen 9 top level 5 path <FS_TREE>/@",
            "ID 284 gen 24 top level 5 path <FS_TREE>/@/.snapshots/6/snapshot",
            "== mount aaaa /etc rw,relatime,subvolid=284,subvol=/@/.snapshots/6/snapshot",
            "== mount bbbb /media/backup rw,relatime,subvolid=5,subvol=/",
            "== filesystem bbbb /media/backup",
            "ID 257 gen 3 top level 5 path <FS_TREE>/syncthing",
        ])
        self.assertEqual(parsed["unreadable"], [])
        self.assertEqual([fs["uuid"] for fs in parsed["filesystems"]], ["aaaa", "bbbb"])
        root = parsed["filesystems"][0]
        # <FS_TREE>/ is stripped once, and two mounts of the same subvolume both appear.
        self.assertEqual(root["subvolumes"][0], {"id": "256", "path": "@", "mounted": []})
        self.assertEqual(root["subvolumes"][1]["path"], "@/.snapshots/6/snapshot")
        self.assertEqual(root["subvolumes"][1]["mounted"], ["/", "/etc"])
        self.assertEqual(root["top_level"], [])
        backup = parsed["filesystems"][1]
        self.assertEqual(backup["top_level"], ["/media/backup"])

    def test_id_collision_stays_apart_by_uuid(self):
        parsed = FILTERS.fleet_parse_btrfs([
            "== mount aaaa / rw,subvolid=256,subvol=/@",
            "== filesystem aaaa /",
            "ID 256 gen 1 top level 5 path <FS_TREE>/@",
            "== mount bbbb /data rw,subvolid=256,subvol=/@",
            "== filesystem bbbb /data",
            "ID 256 gen 1 top level 5 path <FS_TREE>/@",
        ])
        self.assertEqual(parsed["filesystems"][0]["subvolumes"][0]["mounted"], ["/"])
        self.assertEqual(parsed["filesystems"][1]["subvolumes"][0]["mounted"], ["/data"])

    def test_unreadable_preserves_order_and_partial_failure(self):
        parsed = FILTERS.fleet_parse_btrfs([
            "== mount aaaa / rw,relatime,subvolid=256,subvol=/@",
            "== filesystem aaaa /",
            "ID 256 gen 9 top level 5 path <FS_TREE>/@",
            "== mount bbbb /media/data rw,relatime,subvolid=5,subvol=/",
            "== filesystem bbbb /media/data",
            "== unreadable /media/data",
            "== unreadable /media/broken",
        ])
        # Both unreadable mounts are kept, in order, alongside the listed filesystems.
        self.assertEqual(parsed["unreadable"], ["/media/data", "/media/broken"])
        self.assertEqual([fs["uuid"] for fs in parsed["filesystems"]], ["aaaa", "bbbb"])
        self.assertEqual(parsed["filesystems"][1]["subvolumes"], [])

    def test_no_input_is_no_filesystems_not_unreadable(self):
        self.assertEqual(FILTERS.fleet_parse_btrfs([]), {"unreadable": [], "filesystems": []})


class InventoryPush(unittest.TestCase):
    def test_push_requires_explicit_opt_in_and_complete_run(self):
        # Run only the publication tasks, with a local stand-in for git.
        source = (ANSIBLE / "playbooks/hosts/inventory.yml").read_text()
        start = source.index('    - name: "If explicitly requested: push the commit"')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git = root / "git"
            git.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> pushes\n')
            git.chmod(0o755)
            play = root / "publish.yml"
            play.write_text("- hosts: localhost\n  gather_facts: false\n  tasks:\n" + source[start:])
            for flags, options, expected in [
                ([], {}, False),
                (["--check"], {"push": True}, False),
                ([], {"push": True, "inventory_full": False}, False),
                ([], {"push": True}, True),
            ]:
                variables = dict(control_checkout=tmp, inventory_commit=True, inventory_full=True,
                                 inventory_changed={"stdout": "changed"})
                variables.update(options)
                result = subprocess.run(
                    ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play),
                     "-e", json.dumps(variables), *flags], cwd=tmp,
                    env=dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}"),
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual((root / "pushes").exists(), expected, result.stdout)
            self.assertEqual((root / "pushes").read_text(), "push --quiet origin HEAD:main\n")


class GoldenReport(unittest.TestCase):
    def render(self, root):
        result = subprocess.run(
            ["ansible-playbook", "-i", str(FIXTURES / "inventory"), str(FIXTURES / "render.yml"),
             "-e", json.dumps({
                 "report_dest": str(root / "report.md"),
                 "report_generated": "2026-12-27T12:00:00Z",
                 "ansible_root": str(ANSIBLE),
                 "ansible_python_interpreter": sys.executable,
             })],
            cwd=ANSIBLE, env=dict(os.environ, ANSIBLE_NOCOLOR="1"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout)
        return (root / "report.md").read_bytes()

    def test_rendered_report_matches_golden_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            rendered = self.render(Path(tmp))
        self.assertEqual(rendered, GOLDEN.read_bytes(),
                         "the refactored template must render byte-identically to the "
                         "golden report captured from the pre-refactor template")


if __name__ == "__main__":
    unittest.main()
