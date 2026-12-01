from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

MD_NS = "http://v8.1c.ru/8.3/MDClasses"
V8_NS = "http://v8.1c.ru/8.1/data/core"
NS = {"md": MD_NS, "v8": V8_NS}

PURPOSES = {"Patch", "Customization", "AddOn"}


class XmlGenError(RuntimeError):
    pass


def _text(node: ET.Element | None, path: str) -> str:
    if node is None:
        return ""
    found = node.find(path, NS)
    return (found.text or "").strip() if found is not None else ""


def parse_base_config(path: Path) -> dict:
    root = ET.parse(path).getroot()
    cfg = root.find("md:Configuration", NS)
    if cfg is None:
        raise XmlGenError(f"not a 1C Configuration.xml: {path}")
    props = cfg.find("md:Properties", NS)
    if props is None:
        raise XmlGenError(f"no Properties in {path}")
    default_language = _text(props, "md:DefaultLanguage")
    if default_language.startswith("Language."):
        default_language = default_language[len("Language.") :]
    return {
        "format_version": root.attrib.get("version", "2.21"),
        "name": _text(props, "md:Name"),
        "version": _text(props, "md:Version"),
        "vendor": _text(props, "md:Vendor"),
        "default_language": default_language or "Русский",
        "compatibility": _text(props, "md:CompatibilityMode") or "Version8_3_27",
        "interface_compatibility": _text(props, "md:InterfaceCompatibilityMode") or "TaxiEnableVersion8_2",
        "script_variant": _text(props, "md:ScriptVariant") or "Russian",
    }


def parse_language(path: Path) -> dict:
    root = ET.parse(path).getroot()
    lang = root.find("md:Language", NS)
    if lang is None:
        raise XmlGenError(f"not a 1C Language.xml: {path}")
    props = lang.find("md:Properties", NS)
    return {
        "uuid": lang.attrib.get("uuid", "00000000-0000-0000-0000-000000000000"),
        "name": _text(props, "md:Name") or "Русский",
        "code": _text(props, "md:LanguageCode") or "ru",
    }


def _format_rank(version: str) -> int:
    m = re.match(r"^(\d+)\.(\d+)$", version)
    return int(m.group(1)) * 100 + int(m.group(2)) if m else 0


def xmlns_decl(format_version: str) -> str:
    decl = (
        'xmlns="http://v8.1c.ru/8.3/MDClasses" '
        'xmlns:app="http://v8.1c.ru/8.2/managed-application/core" '
        'xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config" '
        'xmlns:cmi="http://v8.1c.ru/8.2/managed-application/cmi" '
        'xmlns:ent="http://v8.1c.ru/8.1/data/enterprise" '
        'xmlns:lf="http://v8.1c.ru/8.2/managed-application/logform"'
    )
    if _format_rank(format_version) >= 221:
        decl += ' xmlns:pal="http://v8.1c.ru/8.1/data/ui/colors/palette"'
    decl += (
        ' xmlns:style="http://v8.1c.ru/8.1/data/ui/style" '
        'xmlns:sys="http://v8.1c.ru/8.1/data/ui/fonts/system" '
        'xmlns:v8="http://v8.1c.ru/8.1/data/core" '
        'xmlns:v8ui="http://v8.1c.ru/8.1/data/ui" '
        'xmlns:web="http://v8.1c.ru/8.1/data/ui/colors/web" '
        'xmlns:win="http://v8.1c.ru/8.1/data/ui/colors/windows" '
        'xmlns:xen="http://v8.1c.ru/8.3/xcf/enums" '
        'xmlns:xpr="http://v8.1c.ru/8.3/xcf/predef" '
        'xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
    )
    return decl


def write_xml(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n").rstrip("\r\n")
    path.write_text(normalized, encoding="utf-8-sig", newline="")


def _synonym(text: str) -> str:
    return (
        "<Synonym>\r\n"
        "\t\t\t\t<v8:item>\r\n"
        "\t\t\t\t\t<v8:lang>ru</v8:lang>\r\n"
        f"\t\t\t\t\t<v8:content>{escape(text)}</v8:content>\r\n"
        "\t\t\t\t</v8:item>\r\n"
        "\t\t\t</Synonym>"
    )


def language_xml(format_version: str, language: dict) -> str:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject {xmlns_decl(format_version)} version="{format_version}">
\t<Language uuid="{uuid.uuid4()}">
\t\t<InternalInfo/>
\t\t<Properties>
\t\t\t<ObjectBelonging>Adopted</ObjectBelonging>
\t\t\t<Name>{escape(language["name"])}</Name>
\t\t\t<Comment/>
\t\t\t<ExtendedConfigurationObject>{language["uuid"]}</ExtendedConfigurationObject>
\t\t\t<LanguageCode>{escape(language["code"])}</LanguageCode>
\t\t</Properties>
\t</Language>
</MetaDataObject>'''


def role_xml(format_version: str, name: str) -> str:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject {xmlns_decl(format_version)} version="{format_version}">
\t<Role uuid="{uuid.uuid4()}">
\t\t<Properties>
\t\t\t<Name>{escape(name)}</Name>
\t\t\t<Synonym/>
\t\t\t<Comment/>
\t\t</Properties>
\t</Role>
</MetaDataObject>'''


def _generated_types(name: str) -> str:
    categories = (
        ("Object", "CatalogObject"),
        ("Ref", "CatalogRef"),
        ("Selection", "CatalogSelection"),
        ("List", "CatalogList"),
        ("Manager", "CatalogManager"),
    )
    rows: list[str] = []
    for category, prefix in categories:
        rows.append(
            f'\t\t\t<xr:GeneratedType name="{prefix}.{escape(name)}" category="{category}">\r\n'
            f"\t\t\t\t<xr:TypeId>{uuid.uuid4()}</xr:TypeId>\r\n"
            f"\t\t\t\t<xr:ValueId>{uuid.uuid4()}</xr:ValueId>\r\n"
            f"\t\t\t</xr:GeneratedType>"
        )
    return "\r\n".join(rows)


def catalog_xml(format_version: str, name: str, synonym: str | None = None) -> str:
    synonym = synonym or name
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject {xmlns_decl(format_version)} version="{format_version}">
\t<Catalog uuid="{uuid.uuid4()}">
\t\t<InternalInfo>
{_generated_types(name)}
\t\t</InternalInfo>
\t\t<Properties>
\t\t\t<Name>{escape(name)}</Name>
\t\t\t{_synonym(synonym)}
\t\t\t<Comment/>
\t\t\t<Hierarchical>false</Hierarchical>
\t\t\t<HierarchyType>HierarchyFoldersAndItems</HierarchyType>
\t\t\t<LimitLevelCount>false</LimitLevelCount>
\t\t\t<LevelCount>2</LevelCount>
\t\t\t<FoldersOnTop>true</FoldersOnTop>
\t\t\t<UseStandardCommands>true</UseStandardCommands>
\t\t\t<Owners/>
\t\t\t<SubordinationUse>ToItems</SubordinationUse>
\t\t\t<CodeLength>9</CodeLength>
\t\t\t<DescriptionLength>25</DescriptionLength>
\t\t\t<CodeType>String</CodeType>
\t\t\t<CodeAllowedLength>Variable</CodeAllowedLength>
\t\t\t<CodeSeries>WholeCatalog</CodeSeries>
\t\t\t<CheckUnique>false</CheckUnique>
\t\t\t<Autonumbering>false</Autonumbering>
\t\t\t<DefaultPresentation>AsDescription</DefaultPresentation>
\t\t</Properties>
\t\t<ChildObjects/>
\t</Catalog>
</MetaDataObject>'''


def extension_config_xml(
    format_version: str,
    *,
    name: str,
    synonym: str,
    purpose: str,
    name_prefix: str,
    compatibility: str,
    interface_compatibility: str,
    language_name: str,
    role_name: str | None,
    catalog_names: list[str] | None = None,
) -> str:
    if purpose not in PURPOSES:
        raise XmlGenError(f"purpose must be one of {sorted(PURPOSES)}")
    default_roles = "<DefaultRoles/>"
    if role_name:
        default_roles = (
            "<DefaultRoles>\r\n"
            '\t\t\t\t<xr:Item xsi:type="xr:MDObjectRef">'
            f"Role.{escape(role_name)}</xr:Item>\r\n"
            "\t\t\t</DefaultRoles>"
        )
    captions = "\r\n\t\t\t<Caption/>\r\n\t\t\t<ShortCaption/>" if _format_rank(format_version) >= 221 else ""
    children = [f"\t\t\t<Language>{escape(language_name)}</Language>"]
    if role_name:
        children.append(f"\t\t\t<Role>{escape(role_name)}</Role>")
    for catalog in catalog_names or []:
        children.append(f"\t\t\t<Catalog>{escape(catalog)}</Catalog>")
    child_objects = "\r\n".join(children)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<MetaDataObject {xmlns_decl(format_version)} version="{format_version}">
\t<Configuration uuid="{uuid.uuid4()}">
\t\t<InternalInfo>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>9cd510cd-abfc-11d4-9434-004095e12fc7</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>9fcd25a0-4822-11d4-9414-008048da11f9</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>e3687481-0a87-462c-a166-9f34594f9bba</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>9de14907-ec23-4a07-96f0-85521cb6b53b</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>51f2d5d8-ea4d-4064-8892-82951750031e</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>e68182ea-4237-4383-967f-90c1e3370bc7</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t\t<xr:ContainedObject>
\t\t\t\t<xr:ClassId>fb282519-d103-4dd3-bc12-cb271d631dfc</xr:ClassId>
\t\t\t\t<xr:ObjectId>{uuid.uuid4()}</xr:ObjectId>
\t\t\t</xr:ContainedObject>
\t\t</InternalInfo>
\t\t<Properties>
\t\t\t<ObjectBelonging>Adopted</ObjectBelonging>
\t\t\t<Name>{escape(name)}</Name>
\t\t\t{_synonym(synonym)}
\t\t\t<Comment/>
\t\t\t<ConfigurationExtensionPurpose>{purpose}</ConfigurationExtensionPurpose>
\t\t\t<KeepMappingToExtendedConfigurationObjectsByIDs>true</KeepMappingToExtendedConfigurationObjectsByIDs>
\t\t\t<NamePrefix>{escape(name_prefix)}</NamePrefix>
\t\t\t<ConfigurationExtensionCompatibilityMode>{compatibility}</ConfigurationExtensionCompatibilityMode>
\t\t\t<DefaultRunMode>ManagedApplication</DefaultRunMode>
\t\t\t<UsePurposes>
\t\t\t\t<v8:Value xsi:type="app:ApplicationUsePurpose">PlatformApplication</v8:Value>
\t\t\t</UsePurposes>
\t\t\t<ScriptVariant>Russian</ScriptVariant>
\t\t\t{default_roles}
\t\t\t<Vendor/>
\t\t\t<Version/>{captions}
\t\t\t<DefaultLanguage>Language.{escape(language_name)}</DefaultLanguage>
\t\t\t<BriefInformation/>
\t\t\t<DetailedInformation/>
\t\t\t<Copyright/>
\t\t\t<VendorInformationAddress/>
\t\t\t<ConfigurationInformationAddress/>
\t\t\t<InterfaceCompatibilityMode>{interface_compatibility}</InterfaceCompatibilityMode>
\t\t</Properties>
\t\t<ChildObjects>
{child_objects}
\t\t</ChildObjects>
\t</Configuration>
</MetaDataObject>'''


def add_catalog_to_config(config_path: Path, catalog_name: str) -> None:
    text = config_path.read_text(encoding="utf-8-sig")
    if f"<Catalog>{catalog_name}</Catalog>" in text:
        return
    marker = "\t\t</ChildObjects>"
    if marker not in text:
        raise XmlGenError(f"ChildObjects not found in {config_path}")
    text = text.replace(marker, f"\t\t\t<Catalog>{escape(catalog_name)}</Catalog>\r\n{marker}", 1)
    write_xml(config_path, text)


def generate_extension(
    base_config_path: Path,
    base_language_path: Path,
    output_dir: Path,
    *,
    name: str,
    synonym: str | None = None,
    purpose: str = "Customization",
    name_prefix: str | None = None,
    role: bool = True,
    catalogs: list[str] | None = None,
    force: bool = False,
) -> dict:
    output_dir = Path(output_dir)
    config_path = output_dir / "Configuration.xml"
    if config_path.exists() and not force:
        raise XmlGenError(f"{config_path} already exists (use force=True)")
    base = parse_base_config(base_config_path)
    language = parse_language(base_language_path)
    format_version = base["format_version"]
    prefix = name_prefix or f"{name}_"
    role_name = f"{prefix}ОсновнаяРоль" if role else None
    if role and base.get("script_variant", "").lower() == "english":
        role_name = f"{prefix}DefaultRole"

    output_dir.mkdir(parents=True, exist_ok=True)
    write_xml(
        config_path,
        extension_config_xml(
            format_version,
            name=name,
            synonym=synonym or name,
            purpose=purpose,
            name_prefix=prefix,
            compatibility=base["compatibility"],
            interface_compatibility=base["interface_compatibility"],
            language_name=language["name"],
            role_name=role_name,
            catalog_names=catalogs,
        ),
    )
    write_xml(output_dir / "Languages" / f"{language['name']}.xml", language_xml(format_version, language))
    if role_name:
        write_xml(output_dir / "Roles" / f"{role_name}.xml", role_xml(format_version, role_name))
    for catalog in catalogs or []:
        write_xml(output_dir / "Catalogs" / f"{catalog}.xml", catalog_xml(format_version, catalog))
        add_catalog_to_config(config_path, catalog)
    return {
        "name": name,
        "dir": str(output_dir),
        "format_version": format_version,
        "compatibility": base["compatibility"],
        "language": language["name"],
        "role": role_name,
        "catalogs": catalogs or [],
    }
