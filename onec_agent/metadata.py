from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

DUMP_NS = "http://v8.1c.ru/8.3/xcf/dumpinfo"


class MetadataError(RuntimeError):
    pass


def iter_metadata(path: Path):
    tag = f"{{{DUMP_NS}}}Metadata"
    parser = ET.iterparse(path, events=("end",))
    try:
        for _event, elem in parser:
            if elem.tag != tag:
                continue
            name = elem.attrib.get("name")
            if not name:
                elem.clear()
                continue
            yield {
                "name": name,
                "id": elem.attrib.get("id", ""),
                "config_version": elem.attrib.get("configVersion", ""),
            }
            elem.clear()
    finally:
        parser.close()


def build_index(dump_info_path: Path, out_path: Path) -> dict:
    return build_index_multi([Path(dump_info_path)], out_path)


def build_index_multi(sources: list[Path], out_path: Path) -> dict:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    seen: set[tuple[str, str]] = set()
    with out_path.open("w", encoding="utf-8") as fh:
        for source in sources:
            if not source.is_file():
                continue
            for item in iter_metadata(source):
                key = (item["name"], item["id"])
                if key in seen:
                    continue
                seen.add(key)
                item["source"] = str(source)
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
                count += 1
    return {"count": count, "path": str(out_path), "sources": [str(s) for s in sources]}


def load_index(index_path: Path) -> list[dict]:
    items: list[dict] = []
    with Path(index_path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def search(index_path: Path, query: str, limit: int = 50) -> list[dict]:
    needle = query.lower().strip()
    if not needle:
        return []
    found: list[dict] = []
    with Path(index_path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if needle in item["name"].lower():
                found.append(item)
                if len(found) >= limit:
                    break
    return found


def latest_dump_info(root: Path) -> Path | None:
    candidates = list(Path(root).rglob("ConfigDumpInfo.xml"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def metadata_kind(full_name: str) -> str:
    return full_name.split(".", 1)[0] if "." in full_name else full_name
