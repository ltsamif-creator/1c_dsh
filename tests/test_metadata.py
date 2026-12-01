from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from onec_agent.metadata import build_index_multi, search

DUMP = '''<?xml version="1.0" encoding="UTF-8"?>
<ConfigDumpInfo xmlns="http://v8.1c.ru/8.3/xcf/dumpinfo" format="Hierarchical" version="2.21">
  <ConfigVersions>
    <Metadata name="Catalog.Валюты" id="11111111-1111-1111-1111-111111111111" configVersion="aaa">
      <Metadata name="Catalog.Валюты.Attribute.Код" id="22222222-2222-2222-2222-222222222222"/>
    </Metadata>
    <Metadata name="Configuration.Тест" id="33333333-3333-3333-3333-333333333333" configVersion="bbb"/>
  </ConfigVersions>
</ConfigDumpInfo>'''


class MetadataTests(unittest.TestCase):
    def test_index_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "ConfigDumpInfo.xml"
            source.write_text(DUMP, encoding="utf-8-sig")
            index = root / "metadata.jsonl"
            result = build_index_multi([source], index)
            self.assertEqual(result["count"], 3)
            items = search(index, "Валюты", limit=10)
            self.assertTrue(any(item["name"] == "Catalog.Валюты" for item in items))
            self.assertTrue(all("source" in item for item in items))
            self.assertEqual(search(index, "Configuration", limit=10)[0]["name"], "Configuration.Тест")
