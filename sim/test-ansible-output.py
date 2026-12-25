"""Exercise the repo's stdout settings with a disposable local target."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ANSIBLE = Path(__file__).resolve().parents[1] / "ansible"
PLAY = """
- hosts: localhost
  connection: local
  gather_facts: false
  tasks:
    - name: Report a plan
      ansible.builtin.debug:
        msg: plan-visible
    - name: Report each item
      ansible.builtin.debug:
        msg: "detail-{{ item }}"
      loop: [one, two]
    - name: Protect a result
      ansible.builtin.debug:
        msg: hidden-value
      no_log: true
    - name: Skip a message
      ansible.builtin.debug:
        msg: skipped-value
      when: false
    - name: Record a declined operation
      ansible.builtin.set_stats:
        data:
          incomplete: declined-operation
    - name: Make one real change
      ansible.builtin.copy:
        dest: "{{ playbook_dir }}/marker"
        content: test
        mode: "0600"
    - name: Exercise failure reporting
      ansible.builtin.fail:
        msg: expected-refusal
      when: refuse | default(false) | bool
"""


class OutputTest(unittest.TestCase):
    def exercise(self, compact=False):
        env = dict(os.environ, ANSIBLE_CONFIG=str(ANSIBLE / "ansible.cfg"), ANSIBLE_NOCOLOR="1")
        env.pop("ANSIBLE_STDOUT_CALLBACK", None)
        if compact:
            env["ANSIBLE_STDOUT_CALLBACK"] = "infra"
        with tempfile.TemporaryDirectory() as tmp:
            play = Path(tmp) / "test.yml"
            play.write_text(PLAY)
            for args, changed in [(["--check"], 1), ([], 1), ([], 0), (["-e", "refuse=yes"], 0)]:
                result = subprocess.run(
                    ["ansible-playbook", "-i", "localhost,", str(play), *args],
                    cwd=ANSIBLE, env=env, capture_output=True, text=True,
                )
                log = result.stdout + result.stderr
                self.assertEqual(result.returncode, 2 if "-e" in args else 0, log)
                for message in ("plan-visible", "detail-one", "detail-two"):
                    self.assertEqual(log.count(message), 1, log)
                self.assertNotIn("hidden-value", log)
                self.assertNotIn("skipped-value", log)
                self.assertIn("expected-refusal" if "-e" in args else "declined-operation", log)
                if "--check" in args:
                    self.assertIn("DRY RUN", log)
                    self.assertFalse((play.parent / "marker").exists())
                if compact:
                    counts = re.findall(r"~ (\d+) changed\b", log)
                    self.assertEqual(counts, [str(changed)] if changed else [], log)
                else:
                    self.assertIn("skipping: [localhost]", log)
                    self.assertRegex(log, rf"localhost +: +ok=\d+ +changed={changed}\b")

    def test_default(self):
        self.exercise()

    def test_compact(self):
        self.exercise(compact=True)


if __name__ == "__main__":
    unittest.main()
