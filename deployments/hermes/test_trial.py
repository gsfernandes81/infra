from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from launch import check_budget, configure, install_soul


class Trial(unittest.TestCase):
    def test_soul(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            source = home / "reviewed"
            target = home / "SOUL.md"
            target.write_text("original")
            install_soul(home, source)
            self.assertEqual(target.read_text(), "original")
            for version in ("draft", "approved", "approved"):
                source.write_text(version)
                install_soul(home, source)
                self.assertEqual(target.read_text(), version)
                self.assertEqual((home / "SOUL.md.original").read_text(), "original")

    def test_budget(self):
        key = dict(limit=10, limit_reset=None, is_management_key=False, is_provisioning_key=False)
        check_budget(key)
        for change in (dict(limit=None), dict(limit=10.01), dict(limit_reset="monthly"),
                       dict(is_management_key=True), dict(is_provisioning_key=True)):
            with self.subTest(change=change), self.assertRaisesRegex(SystemExit, "non-resetting"):
                check_budget(key | change)

    def test_config(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("plugins: {enabled: [hermes-mobile-app-connector]}\n"
                            "model: {provider: openrouter, default: openai/gpt-5-mini}\n")
            for origin in ("https://example.org", "http://one.test.ts.net", "https://one.test.ts.net/"):
                with self.assertRaisesRegex(SystemExit, "Tailscale"):
                    configure(path.parent, origin, "172.19.0.1")
            for i in [19, 20]:
                configure(path.parent, "https://one.test.ts.net", f"172.{i}.0.1")
            config = yaml.safe_load(path.read_text())
            self.assertEqual(config["dashboard"]["trusted_proxies"], ["172.20.0.1"])
            self.assertEqual(config["model"]["provider"], "openrouter")
            self.assertEqual(config["model"]["default"], "google/gemini-4-hydrogen")
            self.assertIn("hermes-mobile-app-connector", config["plugins"]["enabled"])
            self.assertIn("kanban", config["agent"]["disabled_toolsets"])
            self.assertFalse(config["kanban"]["dispatch_in_gateway"])
            self.assertEqual(config["delegation"]["max_concurrent_children"], 2)
            self.assertEqual(config["delegation"]["max_spawn_depth"], 1)
            self.assertEqual(config["delegation"]["max_iterations"], 12)
            self.assertFalse(config["delegation"]["subagent_auto_approve"])
            self.assertFalse(config["browser"]["use_real_profile"])
            self.assertEqual(config["terminal"]["backend"], "local")
            self.assertTrue(Path(config["terminal"]["cwd"]).is_dir())
            for platform, groups in config["platform_toolsets"].items():
                self.assertEqual("desktop_ui" in groups, platform == "desktop")
                self.assertIn("web", groups)
                for group in ("terminal", "file", "code_execution", "delegation", "skills", "browser"):
                    self.assertEqual(group in groups, platform != "cron")


if __name__ == "__main__":
    unittest.main()
