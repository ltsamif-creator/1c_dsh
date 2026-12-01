from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config, write_config
from .metadata import MetadataError
from .platform import BaseLockedError, OneCError
from .service import Service
from .xmlgen import XmlGenError, add_catalog_to_config, catalog_xml, parse_base_config


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", help="path to 1c-agent.toml")
    parser.add_argument("--json", action="store_true", help="print JSON")


def _print(data, as_json: bool, text: str | None = None) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text is not None:
        print(text)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _tail(text: str, limit: int = 2500) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…\n" + text[-limit:]


def _result_text(result: dict) -> str:
    lines = []
    for key in ("code", "seconds", "out_path"):
        if key in result:
            lines.append(f"{key}: {result[key]}")
    out = result.get("out") or ""
    if out.strip():
        lines.append("out:")
        lines.append(_tail(out))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    global_common = argparse.ArgumentParser(add_help=False)
    global_common.add_argument("--config", help="path to 1c-agent.toml")
    global_common.add_argument("--json", action="store_true", help="print JSON")

    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument("--config", default=argparse.SUPPRESS, help="path to 1c-agent.toml")
    sub_common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print JSON")

    p = argparse.ArgumentParser(
        prog="onec-agent",
        description="CLI/MCP bridge between an AI agent and 1C:Enterprise Designer (no UI automation).",
        parents=[global_common],
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def cmd(name: str, help_text: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_text, parents=[sub_common], add_help=True)
        sp.set_defaults(func=name)
        return sp

    cmd("init", "write 1c-agent.toml from auto-detected settings")
    cmd("doctor", "check platform, base, workspace and Designer lock")
    cmd("status", "show environment, extensions and workspace state")
    cmd("close-designer", "close the running Configurator (graceful, then force)")
    cmd("open-designer", "reopen the Configurator recorded by close-designer")
    cmd("backup", "copy the file infobase to workspace/backups")
    cmd("extensions", "list configuration extensions in the infobase")
    cmd("dump-root", "dump Configuration.xml and root properties")
    sp = cmd("dump-objects", "partially dump selected metadata objects")
    sp.add_argument("--object", action="append", required=True, help="full metadata name, e.g. Catalog.Валюты")
    sp.add_argument("--dir", help="output directory")
    sp = cmd("dump-config", "dump the main configuration (requires --object or --full)")
    sp.add_argument("--object", action="append", help="full metadata name; repeatable")
    sp.add_argument("--full", action="store_true", help="full dump; large and slow for ERP")
    sp.add_argument("--dir", help="output directory")
    sp = cmd("load-config", "load the main configuration from XML (partial with --file)")
    sp.add_argument("--dir", required=True)
    sp.add_argument("--file", action="append", help="relative file path for partial load; repeatable")
    sp.add_argument("--full", action="store_true", help="full load; the source directory must be a full dump")
    sp.add_argument("--update-db", action="store_true")
    sp = cmd("apply-config", "close Designer, load main configuration, update DB, check, reopen")
    sp.add_argument("--dir", required=True)
    sp.add_argument("--file", action="append", help="relative file path for partial load; repeatable")
    sp.add_argument("--full", action="store_true", help="full load; the source directory must be a full dump")
    sp.add_argument("--no-backup", action="store_true", help="skip the full infobase copy (not recommended)")
    sp.add_argument("--no-reopen", action="store_true")
    sp.add_argument("--skip-update", action="store_true")
    sp.add_argument("--skip-check", action="store_true")
    sp = cmd("dump-extension", "dump a configuration extension to XML")
    sp.add_argument("name")
    sp.add_argument("--dir", help="output directory")
    sp = cmd("load-extension", "load a configuration extension from XML")
    sp.add_argument("name")
    sp.add_argument("--dir", required=True)
    sp.add_argument("--update-db", action="store_true")
    sp = cmd("update-db", "apply configuration changes to the database")
    sp.add_argument("--extension", help="extension name; omit for the main configuration")
    sp.add_argument("--no-dynamic", action="store_true")
    sp = cmd("check", "run Designer configuration check")
    sp.add_argument("--extension", help="extension name; omit for the main configuration")
    sp = cmd("new-extension", "generate and optionally load a new extension with a catalog")
    sp.add_argument("name")
    sp.add_argument("--synonym")
    sp.add_argument("--purpose", default="Customization", choices=["Patch", "Customization", "AddOn"])
    sp.add_argument("--catalog", action="append", help="catalog name to create in the extension")
    sp.add_argument("--dir", help="output directory")
    sp.add_argument("--generate-only", action="store_true", help="only write XML, do not load")
    sp.add_argument("--backup", action="store_true")
    sp.add_argument("--no-reopen", action="store_true")
    sp = cmd("create-catalog", "add a catalog XML to an existing extension source")
    sp.add_argument("extension")
    sp.add_argument("name")
    sp.add_argument("--synonym")
    sp.add_argument("--apply", action="store_true", help="load the extension and update the database")
    sp = cmd("apply-extension", "close Designer, load extension, update DB, verify, reopen")
    sp.add_argument("name")
    sp.add_argument("--dir", required=True)
    sp.add_argument("--backup", action="store_true")
    sp.add_argument("--no-reopen", action="store_true")
    sp = cmd("delete-extension", "delete an extension from the infobase")
    sp.add_argument("name")
    sp = cmd("metadata-index", "build a searchable index from ConfigDumpInfo.xml")
    sp.add_argument("--source", help="path to ConfigDumpInfo.xml")
    sp = cmd("metadata-search", "search the metadata index")
    sp.add_argument("query")
    sp.add_argument("--limit", type=int, default=50)
    sp = cmd("run", "start 1C:Enterprise for the configured infobase")
    sp.add_argument("extra", nargs=argparse.REMAINDER)
    cmd("mcp", "run the MCP stdio server")
    return p


def _service(args) -> Service:
    cfg = load_config(args.config)
    return Service(cfg)


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    try:
        if args.command == "init":
            cfg = load_config(args.config)
            path = write_config(cfg, Path(args.config) if args.config else None)
            _print({"config": str(path), "platform": str(cfg.platform), "base": cfg.display_base}, as_json,
                   f"config written: {path}\nplatform: {cfg.platform}\nbase: {cfg.display_base}")
            return 0

        svc = _service(args)

        if args.command == "doctor":
            checks = []
            checks.append(("platform", svc.cfg.platform.is_file(), str(svc.cfg.platform)))
            checks.append(("base", svc.cfg.base_path.is_dir() if svc.cfg.base_path else True, svc.cfg.display_base))
            checks.append(("workspace", svc.root.is_dir(), str(svc.root)))
            locked = bool(svc.onec.designer_processes())
            checks.append(("designer", not locked, "locked" if locked else "free"))
            data = [{"check": n, "ok": ok, "detail": d} for n, ok, d in checks]
            text = "\n".join(f"[{'OK' if ok else 'FAIL'}] {n}: {d}" for n, ok, d in checks)
            _print(data, as_json, text)
            return 0 if all(ok for _, ok, _ in checks) else 2

        if args.command == "status":
            data = svc.status()
            text = (
                f"platform: {data['platform']}\n"
                f"base: {data['base']}\n"
                f"workspace: {data['workspace']}\n"
                f"designer: {'LOCKED' if data['locked'] else 'free'}\n"
                f"main config on support: {data.get('main_on_support')}\n"
                f"extensions: {', '.join(data['extensions']) if data['extensions'] else ('(unknown: ' + str(data.get('extensions_error')) + ')' if data.get('extensions_error') else '(none)')}\n"
                f"latest dump: {data['latest_dump'] or '(none)'}\n"
                f"metadata index: {data['metadata_index'] or '(none)'}"
            )
            _print(data, as_json, text)
            return 0

        if args.command == "close-designer":
            closed = svc.onec.close_designer()
            _print(closed, as_json, f"closed: {len(closed)} process(es)" + ("".join(f"\n  PID {c['pid']}" for c in closed) if closed else ""))
            return 0

        if args.command == "open-designer":
            pid = svc.onec.open_designer()
            _print({"pid": pid}, as_json, f"Designer started, PID {pid}" if pid else "Designer already running")
            return 0

        if args.command == "backup":
            info = svc.onec.backup_ib()
            _print(info, as_json,
                   f"backup: {info['dest']}\nsource: {info['source_bytes']} bytes\ndest:   {info['dest_bytes']} bytes\nmatch:  {info['match']}")
            return 0

        if args.command == "extensions":
            names = svc.onec.list_extensions()
            _print(names, as_json, "\n".join(names) if names else "(none)")
            return 0

        if args.command == "dump-root":
            data = svc.dump_root()
            _print(data, as_json, f"dump: {data['dir']}\n{_result_text(data['result'])}")
            return 0

        if args.command == "dump-objects":
            data = svc.dump_objects(args.object, Path(args.dir) if args.dir else None)
            _print(data, as_json, f"dump: {data['dir']}\n{_result_text(data['result'])}")
            return 0

        if args.command == "dump-config":
            if not args.object and not args.full:
                raise OneCError("specify --object (partial dump) or --full (full dump)")
            data = svc.dump_main_config(args.object or None, Path(args.dir) if args.dir else None)
            _print(data, as_json, f"dump: {data['dir']}\n{_result_text(data['result'])}")
            return 0

        if args.command == "load-config":
            if not args.file and not args.full:
                raise OneCError("specify --file (partial load) or --full (full load)")
            result = svc.onec.load_main_config(
                Path(args.dir),
                files=args.file,
                update_db=args.update_db,
            )
            _print(result.as_dict(), as_json, _result_text(result.as_dict()))
            return 0

        if args.command == "apply-config":
            if not args.file and not args.full:
                raise OneCError("specify --file (partial load) or --full (full load)")
            data = svc.apply_main_config(
                Path(args.dir),
                files=args.file,
                backup=not args.no_backup,
                reopen=not args.no_reopen,
                update_db=not args.skip_update,
                check=not args.skip_check,
            )
            text = (
                f"load: code={data['load']['code']} {data['load']['seconds']}s\n"
                f"update: {('code=' + str(data['update']['code'])) if data.get('update') else '(skipped)'}\n"
                f"check: {('code=' + str(data['check']['code'])) if data.get('check') else '(skipped)'}\n"
                f"backup: {data['backup']['dest'] if data.get('backup') else '(skipped)'}\n"
                f"main on support: {data.get('main_on_support')}"
            )
            _print(data, as_json, text)
            return 0

        if args.command == "dump-extension":
            data = svc.dump_extension(args.name, Path(args.dir) if args.dir else None)
            _print(data, as_json, f"dump: {data['dir']}\n{_result_text(data['result'])}")
            return 0

        if args.command == "load-extension":
            result = svc.onec.load_extension(Path(args.dir), args.name, update_db=args.update_db)
            _print(result.as_dict(), as_json, _result_text(result.as_dict()))
            return 0

        if args.command == "update-db":
            result = svc.onec.update_db(extension=args.extension, dynamic=not args.no_dynamic)
            _print(result.as_dict(), as_json, _result_text(result.as_dict()))
            return 0

        if args.command == "check":
            result = svc.onec.check_config(extension=args.extension)
            _print(result.as_dict(), as_json, _result_text(result.as_dict()))
            return 0

        if args.command == "new-extension":
            if args.generate_only:
                dumps = svc.ensure_base_dumps()
                dest = Path(args.dir) if args.dir else svc.extension_source(args.name)
                from .xmlgen import generate_extension

                generated = generate_extension(
                    Path(dumps["config"]),
                    Path(dumps["language"]),
                    dest,
                    name=args.name,
                    synonym=args.synonym,
                    purpose=args.purpose,
                    catalogs=args.catalog or [],
                )
                _print(generated, as_json,
                       f"generated: {generated['dir']}\ncompatibility: {generated['compatibility']}\n"
                       f"role: {generated['role']}\ncatalogs: {', '.join(generated['catalogs']) or '(none)'}")
                return 0
            data = svc.create_extension(
                args.name,
                synonym=args.synonym,
                purpose=args.purpose,
                catalogs=args.catalog or [],
                output_dir=Path(args.dir) if args.dir else None,
                backup=args.backup,
                reopen=not args.no_reopen,
            )
            gen = data["generated"]
            text = (
                f"generated: {gen['dir']}\n"
                f"compatibility: {gen['compatibility']}\n"
                f"role: {gen['role']}\n"
                f"catalogs: {', '.join(gen['catalogs']) or '(none)'}\n"
                f"loaded: {data['loaded']}\nupdated: {data['updated']}\n"
                f"verify: {data['verify']['out_path'] if data.get('verify') else '(not run)'}"
            )
            _print(data, as_json, text)
            return 0

        if args.command == "create-catalog":
            src = svc.extension_source(args.extension)
            cfg_path = src / "Configuration.xml"
            if not cfg_path.is_file():
                raise OneCError(f"extension source not found: {src}")
            base = parse_base_config(cfg_path)
            from .xmlgen import write_xml

            write_xml(src / "Catalogs" / f"{args.name}.xml", catalog_xml(base["format_version"], args.name, args.synonym))
            add_catalog_to_config(cfg_path, args.name)
            result = {"dir": str(src), "catalog": args.name}
            if args.apply:
                result["apply"] = svc.apply_extension(args.extension, src, reopen=True)
            _print(result, as_json, f"catalog added: {args.name}\n{json.dumps(result, ensure_ascii=False, indent=2)}")
            return 0

        if args.command == "apply-extension":
            data = svc.apply_extension(
                args.name,
                Path(args.dir),
                backup=args.backup,
                reopen=not args.no_reopen,
            )
            text = (
                f"extension: {data['name']}\n"
                f"load: code={data['load']['code']} {data['load']['seconds']}s\n"
                f"update: {('code=' + str(data['update']['code'])) if data.get('update') else '(skipped)'}\n"
                f"verify: {data['verify']['out_path']}"
            )
            _print(data, as_json, text)
            return 0

        if args.command == "delete-extension":
            data = svc.delete_extension(args.name, reopen=True)
            _print(data, as_json, f"deleted: {args.name}")
            return 0

        if args.command == "metadata-index":
            data = svc.index_metadata(Path(args.source) if args.source else None)
            _print(data, as_json, f"indexed: {data['count']} entries -> {data['path']}")
            return 0

        if args.command == "metadata-search":
            items = svc.search_metadata(args.query, limit=args.limit)
            text = "\n".join(f"{i['name']}  [{i['id']}]" for i in items) if items else "(nothing found)"
            _print(items, as_json, text)
            return 0

        if args.command == "run":
            extra = [a for a in args.extra if a != "--"]
            pid = svc.onec.run_enterprise(extra)
            _print({"pid": pid}, as_json, f"1C:Enterprise started, PID {pid}")
            return 0

        if args.command == "mcp":
            from .mcp_server import run_stdio

            return run_stdio(Path(args.config) if args.config else None)

        parser.error(f"unknown command: {args.command}")
        return 2
    except BaseLockedError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 3
    except (ConfigError, OneCError, XmlGenError, MetadataError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        result = getattr(exc, "result", None)
        if result and result.out:
            print("--- 1C output ---", file=sys.stderr)
            print(_tail(result.out), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
