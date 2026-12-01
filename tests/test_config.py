from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from onec_agent.config import Config, write_config


class ConfigSecretTests(unittest.TestCase):
    def test_write_config_does_not_store_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                platform=Path("C:/1cv8/bin/1cv8.exe"),
                connection='File="C:/base";',
                ib_name="test",
                user="user",
                password="super-secret",
                workspace=Path(tmp) / "workspace",
            )
            path = write_config(cfg, Path(tmp) / "1c-agent.toml")
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("super-secret", text)
            self.assertNotIn("password =", text.lower())
            self.assertIn('connection = "File=\\"C:/base\\";"', text)
