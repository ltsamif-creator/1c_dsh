from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import Config
from .metadata import build_index, build_index_multi, latest_dump_info, search
from .platform import BaseLockedError, OneC, OneCError
from .xmlgen import generate_extension, parse_base_config


class Service:
    def __init__(self, config: Config):
        self.cfg = config
        self.onec = OneC(config)
        self.root = config.workspace
        self.state = self.root / "state"
        self.base_dir = self.root / "base"
        self.ext_dir = self.root / "ext"
        self.dumps_dir = self.root / "dumps"
        self.logs_dir = self.root / "logs"
        for path in (self.state, self.base_dir, self.ext_dir, self.dumps_dir, self.logs_dir):
            path.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        designer = []
        for proc in self.onec.designer_processes():
            try:
                designer.append({"pid": proc.pid, "cmdline": proc.cmdline()})
            except Exception:
                designer.append({"pid": proc.pid, "cmdline": []})
        locked = bool(designer)
        extensions: list[str] = []
        extensions_error = None
        if locked:
            extensions_error = "Designer is running; extension list unavailable"
        else:
            try:
                extensions = self.onec.list_extensions()
            except Exception as exc:  # pragma: no cover - diagnostic path
                extensions_error = str(exc)
        index_path = self.state / "metadata.jsonl"
        latest = latest_dump_info(self.base_dir) or latest_dump_info(self.dumps_dir)
        support_marker = self.base_root_dir() / "Ext" / "ParentConfigurations.bin"
        main_on_support = support_marker.exists() if (self.base_root_dir() / "Configuration.xml").is_file() else None
        return {
            "version": __version__,
            "platform": str(self.cfg.platform),
            "connection": self.cfg.connection,
            "base": self.cfg.display_base,
            "ib_name": self.cfg.ib_name,
            "workspace": str(self.root),
            "designer": designer,
            "locked": locked,
            "extensions": extensions,
            "extensions_error": extensions_error,
            "latest_dump": str(latest) if latest else None,
            "metadata_index": str(index_path) if index_path.is_file() else None,
            "main_on_support": main_on_support,
        }

    # ------------------------------------------------------------------ base dumps
    def base_root_dir(self) -> Path:
        return self.base_dir / "root"

    def base_lang_dir(self) -> Path:
        return self.base_dir / "lang"

    def ensure_base_dumps(self) -> dict:
        root_dir = self.base_root_dir()
        config_path = root_dir / "Configuration.xml"
        if not config_path.is_file():
            self.onec.dump_root(root_dir)
        if not (root_dir / "ConfigDumpInfo.xml").is_file():
            self.onec.dump_config_info(root_dir)
        base = parse_base_config(config_path)
        lang = base["default_language"]
        lang_dir = self.base_lang_dir()
        lang_path = lang_dir / "Languages" / f"{lang}.xml"
        if not lang_path.is_file():
            self.onec.dump_config(lang_dir, objects=[f"Language.{lang}"], out_name="dump-language")
        return {
            "config": str(config_path),
            "language": str(lang_path),
            "language_name": lang,
            "compatibility": base["compatibility"],
            "format_version": base["format_version"],
        }

    # ------------------------------------------------------------------ extensions
    def extension_source(self, name: str) -> Path:
        return self.ext_dir / name

    def create_extension(
        self,
        name: str,
        *,
        synonym: str | None = None,
        purpose: str = "Customization",
        catalogs: list[str] | None = None,
        output_dir: Path | None = None,
        load: bool = True,
        update_db: bool = True,
        reopen: bool = True,
        backup: bool = False,
    ) -> dict:
        was_open = bool(self.onec.designer_processes())
        if was_open:
            self.onec.close_designer()
        dest = Path(output_dir) if output_dir else self.extension_source(name)
        backup_info = None
        try:
            dumps = self.ensure_base_dumps()
            if backup:
                backup_info = self.onec.backup_ib()
            generated = generate_extension(
                Path(dumps["config"]),
                Path(dumps["language"]),
                dest,
                name=name,
                synonym=synonym,
                purpose=purpose,
                catalogs=catalogs or [],
            )
            result = {"generated": generated, "loaded": False, "updated": False, "verify": None}
            if load:
                load_result = self.onec.load_extension(dest, name)
                result["loaded"] = True
                result["load"] = load_result.as_dict()
                if update_db:
                    update_result = self.onec.update_db(extension=name)
                    result["updated"] = True
                    result["update"] = update_result.as_dict()
                verify_dir = self.dumps_dir / f"verify-{name}"
                verify = self.onec.dump_extension(name, verify_dir)
                result["verify"] = verify.as_dict()
            result["backup"] = backup_info
            return result
        finally:
            if was_open and reopen:
                self.onec.open_designer()

    def apply_extension(
        self,
        name: str,
        source_dir: Path,
        *,
        backup: bool = False,
        reopen: bool = True,
        update_db: bool = True,
    ) -> dict:
        was_open = bool(self.onec.designer_processes())
        if was_open:
            self.onec.close_designer()
        backup_info = None
        try:
            if backup:
                backup_info = self.onec.backup_ib()
            load_result = self.onec.load_extension(Path(source_dir), name)
            update_result = None
            if update_db:
                update_result = self.onec.update_db(extension=name)
            verify_dir = self.dumps_dir / f"verify-{name}"
            verify = self.onec.dump_extension(name, verify_dir)
            return {
                "name": name,
                "source": str(source_dir),
                "backup": backup_info,
                "load": load_result.as_dict(),
                "update": update_result.as_dict() if update_result else None,
                "verify": verify.as_dict(),
            }
        finally:
            if was_open and reopen:
                self.onec.open_designer()

    def delete_extension(self, name: str, *, reopen: bool = True) -> dict:
        was_open = bool(self.onec.designer_processes())
        if was_open:
            self.onec.close_designer()
        try:
            result = self.onec.delete_extension(name)
            return {"name": name, "delete": result.as_dict()}
        finally:
            if was_open and reopen:
                self.onec.open_designer()

    # ------------------------------------------------------------------ dumps / metadata
    def dump_root(self) -> dict:
        target = self.dumps_dir / f"root-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        result = self.onec.dump_root(target)
        return {"dir": str(target), "result": result.as_dict()}

    def dump_objects(self, objects: list[str], output_dir: Path | None = None) -> dict:
        target = Path(output_dir) if output_dir else self.dumps_dir / f"objects-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        result = self.onec.dump_config(target, objects=objects)
        return {"dir": str(target), "result": result.as_dict()}

    def dump_extension(self, name: str, output_dir: Path | None = None) -> dict:
        target = Path(output_dir) if output_dir else self.ext_dir / name
        result = self.onec.dump_extension(name, target)
        return {"dir": str(target), "result": result.as_dict()}

    def dump_main_config(self, objects: list[str] | None = None, output_dir: Path | None = None) -> dict:
        target = Path(output_dir) if output_dir else self.dumps_dir / f"main-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        result = self.onec.dump_config(target, objects=objects)
        return {"dir": str(target), "result": result.as_dict()}

    def apply_main_config(
        self,
        source_dir: Path,
        *,
        files: list[str] | None = None,
        backup: bool = True,
        reopen: bool = True,
        update_db: bool = True,
        check: bool = True,
    ) -> dict:
        was_open = bool(self.onec.designer_processes())
        if was_open:
            self.onec.close_designer()
        backup_info = None
        try:
            if backup:
                backup_info = self.onec.backup_ib()
            load_result = self.onec.load_main_config(Path(source_dir), files=files)
            update_result = self.onec.update_db() if update_db else None
            check_result = self.onec.check_config() if check else None
            verify_dir = self.dumps_dir / f"verify-main-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            verify = self.onec.dump_root(verify_dir)
            return {
                "source": str(source_dir),
                "files": files or [],
                "backup": backup_info,
                "load": load_result.as_dict(),
                "update": update_result.as_dict() if update_result else None,
                "check": check_result.as_dict() if check_result else None,
                "verify": verify.as_dict(),
                "main_on_support": (self.base_root_dir() / "Ext" / "ParentConfigurations.bin").exists(),
            }
        finally:
            if was_open and reopen:
                self.onec.open_designer()

    def index_metadata(self, source: Path | None = None) -> dict:
        if source is not None:
            sources = [Path(source)]
        else:
            sources: list[Path] = []
            main = latest_dump_info(self.base_dir) or latest_dump_info(self.dumps_dir)
            if main:
                sources.append(main)
            for root in (self.ext_dir, self.dumps_dir):
                for info in sorted(root.glob("*/ConfigDumpInfo.xml")):
                    if info == main or info in sources:
                        continue
                    sources.append(info)
            if not sources:
                self.ensure_base_dumps()
                main = latest_dump_info(self.base_dir)
                if main:
                    sources.append(main)
        if not sources:
            raise OneCError("no ConfigDumpInfo.xml found; run `dump-root` or `dump-extension` first")
        index_path = self.state / "metadata.jsonl"
        return build_index_multi(sources, index_path)

    def search_metadata(self, query: str, limit: int = 50) -> list[dict]:
        index_path = self.state / "metadata.jsonl"
        if not index_path.is_file():
            self.index_metadata()
        return search(index_path, query, limit=limit)

    # ------------------------------------------------------------------ safety
    def read_text(self, path: str | Path) -> str:
        p = Path(path)
        if not p.is_absolute():
            p = self.root / p
        return p.read_text(encoding="utf-8-sig")

    def write_text(self, path: str | Path, content: str) -> str:
        p = Path(path)
        if not p.is_absolute():
            p = self.root / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8-sig", newline="")
        return str(p)

    def snapshot_state(self) -> dict:
        return {
            "status": self.status(),
            "backups": sorted(str(p) for p in (self.root / "backups").glob("*") if p.is_dir()),
        }
