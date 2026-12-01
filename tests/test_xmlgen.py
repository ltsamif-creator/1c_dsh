from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from onec_agent.config import Config
from onec_agent.xmlgen import generate_extension, parse_base_config

BASE_CONFIG = '''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.21">
  <Configuration uuid="11111111-1111-1111-1111-111111111111">
    <Properties>
      <Name>УправлениеПредприятием</Name>
      <DefaultLanguage>Language.Русский</DefaultLanguage>
      <CompatibilityMode>Version8_3_27</CompatibilityMode>
      <InterfaceCompatibilityMode>TaxiEnableVersion8_2</InterfaceCompatibilityMode>
      <ScriptVariant>Russian</ScriptVariant>
      <Vendor>Фирма 1С</Vendor>
      <Version>2.5.27.113</Version>
    </Properties>
    <ChildObjects/>
  </Configuration>
</MetaDataObject>'''

BASE_LANGUAGE = '''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.21">
  <Language uuid="22222222-2222-2222-2222-222222222222">
    <Properties>
      <Name>Русский</Name>
      <LanguageCode>ru</LanguageCode>
    </Properties>
  </Language>
</MetaDataObject>'''


class XmlGenTests(unittest.TestCase):
    def test_generate_extension_with_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_cfg = root / "base" / "Configuration.xml"
            base_lang = root / "base" / "Languages" / "Русский.xml"
            base_cfg.parent.mkdir(parents=True)
            base_lang.parent.mkdir(parents=True)
            base_cfg.write_text(BASE_CONFIG, encoding="utf-8-sig")
            base_lang.write_text(BASE_LANGUAGE, encoding="utf-8-sig")

            out = root / "ext"
            result = generate_extension(
                base_cfg,
                base_lang,
                out,
                name="АгентDSH",
                synonym="Агент DSH",
                catalogs=["АгентDSH_Тест"],
            )
            self.assertEqual(result["compatibility"], "Version8_3_27")
            self.assertTrue((out / "Configuration.xml").is_file())
            self.assertTrue((out / "Languages" / "Русский.xml").is_file())
            self.assertTrue((out / "Roles" / "АгентDSH_ОсновнаяРоль.xml").is_file())
            self.assertTrue((out / "Catalogs" / "АгентDSH_Тест.xml").is_file())
            config_text = (out / "Configuration.xml").read_text(encoding="utf-8-sig")
            self.assertIn("<Catalog>АгентDSH_Тест</Catalog>", config_text)
            self.assertIn("<NamePrefix>АгентDSH_</NamePrefix>", config_text)
            catalog_text = (out / "Catalogs" / "АгентDSH_Тест.xml").read_text(encoding="utf-8-sig")
            self.assertIn("CatalogObject.АгентDSH_Тест", catalog_text)
            self.assertIn("<Name>АгентDSH_Тест</Name>", catalog_text)
            self.assertNotIn("ObjectBelonging", catalog_text)

    def test_parse_base_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Configuration.xml"
            path.write_text(BASE_CONFIG, encoding="utf-8-sig")
            parsed = parse_base_config(path)
            self.assertEqual(parsed["default_language"], "Русский")
            self.assertEqual(parsed["compatibility"], "Version8_3_27")
            self.assertEqual(parsed["format_version"], "2.21")


class ConfigTests(unittest.TestCase):
    def test_connection_arg(self) -> None:
        cfg = Config(
            platform=Path("1cv8.exe"),
            connection='File="C:\\base";',
            ib_name="demo",
            user="Администратор",
            password="",
            workspace=Path("."),
        )
        self.assertEqual(cfg.connection_arg, '/F"C:\\base"')
        cfg.connection = 'Srvr="srv";Ref="erp";'
        self.assertEqual(cfg.connection_arg, '/S"srv\\erp"')
