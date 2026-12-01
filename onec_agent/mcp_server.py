from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config
from .metadata import MetadataError
from .platform import OneCError
from .service import Service
from .xmlgen import XmlGenError, add_catalog_to_config, catalog_xml, parse_base_config, write_xml

PROTOCOL_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2026-07-28"}

TOOLS = [
    {
        "name": "onec_status",
        "description": "Show 1C platform, infobase, workspace, whether Designer is running, and loaded extensions.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "onec_list_extensions",
        "description": "List configuration extensions loaded in the infobase (requires Designer to be closed).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "onec_dump_root",
        "description": "Dump Configuration.xml and root properties of the main configuration to the workspace.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "onec_dump_objects",
        "description": "Partially dump selected metadata objects (e.g. Catalog.Валюты, CommonModule.ОбщегоНазначения) to XML.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "objects": {"type": "array", "items": {"type": "string"}},
                "output_dir": {"type": "string"},
            },
            "required": ["objects"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_dump_extension",
        "description": "Dump a configuration extension to XML source files.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "output_dir": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_load_extension",
        "description": "Load a configuration extension from XML. Designer must be closed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "source_dir": {"type": "string"},
                "update_db": {"type": "boolean"},
            },
            "required": ["name", "source_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_update_db",
        "description": "Apply configuration changes to the database (UpdateDBCfg).",
        "inputSchema": {
            "type": "object",
            "properties": {"extension": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_check",
        "description": "Run Designer configuration check (syntax and metadata integrity).",
        "inputSchema": {
            "type": "object",
            "properties": {"extension": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_create_extension",
        "description": (
            "Generate a new extension (optionally with catalogs), load it into the infobase, update the database, "
            "verify by dumping it back, and reopen Designer if it was open. Long operation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "synonym": {"type": "string"},
                "purpose": {"type": "string", "enum": ["Patch", "Customization", "AddOn"]},
                "catalogs": {"type": "array", "items": {"type": "string"}},
                "output_dir": {"type": "string"},
                "load": {"type": "boolean"},
                "update_db": {"type": "boolean"},
                "reopen": {"type": "boolean"},
                "backup": {"type": "boolean"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_create_catalog",
        "description": "Add a new catalog (with standard fields) to an existing extension source; optionally apply it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "extension": {"type": "string"},
                "name": {"type": "string"},
                "synonym": {"type": "string"},
                "apply": {"type": "boolean"},
            },
            "required": ["extension", "name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_apply_extension",
        "description": "Close Designer, load an extension source, update the database, verify, and reopen Designer. Long operation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "source_dir": {"type": "string"},
                "backup": {"type": "boolean"},
                "reopen": {"type": "boolean"},
            },
            "required": ["name", "source_dir"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_delete_extension",
        "description": "Delete an extension from the infobase and update the database configuration. Destructive.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_backup",
        "description": "Copy the file infobase to workspace/backups and verify the 1Cv8.1CD size.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "onec_close_designer",
        "description": "Close the running Configurator gracefully, then force if it does not exit.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "onec_open_designer",
        "description": "Reopen the Configurator recorded by close-designer.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "onec_run_enterprise",
        "description": "Start 1C:Enterprise (runtime) for the configured infobase.",
        "inputSchema": {
            "type": "object",
            "properties": {"args": {"type": "array", "items": {"type": "string"}}},
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_index_metadata",
        "description": "Build a searchable metadata index from ConfigDumpInfo.xml.",
        "inputSchema": {
            "type": "object",
            "properties": {"source": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_search_metadata",
        "description": "Search the metadata index by substring of the full metadata name.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_read_text",
        "description": "Read a UTF-8 text file from the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "onec_write_text",
        "description": "Write a UTF-8 text file inside the workspace (BOM added for 1C XML).",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
]


class McpServer:
    def __init__(self, service: Service):
        self.svc = service

    def call_tool(self, name: str, args: dict) -> dict:
        svc = self.svc
        if name == "onec_status":
            return svc.status()
        if name == "onec_list_extensions":
            return {"extensions": svc.onec.list_extensions()}
        if name == "onec_dump_root":
            return svc.dump_root()
        if name == "onec_dump_objects":
            return svc.dump_objects(list(args["objects"]), Path(args["output_dir"]) if args.get("output_dir") else None)
        if name == "onec_dump_extension":
            return svc.dump_extension(args["name"], Path(args["output_dir"]) if args.get("output_dir") else None)
        if name == "onec_load_extension":
            result = svc.onec.load_extension(Path(args["source_dir"]), args["name"], update_db=bool(args.get("update_db")))
            return result.as_dict()
        if name == "onec_update_db":
            result = svc.onec.update_db(extension=args.get("extension"))
            return result.as_dict()
        if name == "onec_check":
            result = svc.onec.check_config(extension=args.get("extension"))
            return result.as_dict()
        if name == "onec_create_extension":
            return svc.create_extension(
                args["name"],
                synonym=args.get("synonym"),
                purpose=args.get("purpose", "Customization"),
                catalogs=args.get("catalogs") or [],
                output_dir=Path(args["output_dir"]) if args.get("output_dir") else None,
                load=bool(args.get("load", True)),
                update_db=bool(args.get("update_db", True)),
                reopen=bool(args.get("reopen", True)),
                backup=bool(args.get("backup", False)),
            )
        if name == "onec_create_catalog":
            src = svc.extension_source(args["extension"])
            cfg_path = src / "Configuration.xml"
            if not cfg_path.is_file():
                raise OneCError(f"extension source not found: {src}")
            base = parse_base_config(cfg_path)
            write_xml(src / "Catalogs" / f"{args['name']}.xml", catalog_xml(base["format_version"], args["name"], args.get("synonym")))
            add_catalog_to_config(cfg_path, args["name"])
            result = {"dir": str(src), "catalog": args["name"]}
            if args.get("apply"):
                result["apply"] = svc.apply_extension(args["extension"], src, reopen=True)
            return result
        if name == "onec_apply_extension":
            return svc.apply_extension(
                args["name"],
                Path(args["source_dir"]),
                backup=bool(args.get("backup", False)),
                reopen=bool(args.get("reopen", True)),
            )
        if name == "onec_delete_extension":
            return svc.delete_extension(args["name"], reopen=True)
        if name == "onec_backup":
            return svc.onec.backup_ib()
        if name == "onec_close_designer":
            return {"closed": svc.onec.close_designer()}
        if name == "onec_open_designer":
            return {"pid": svc.onec.open_designer()}
        if name == "onec_run_enterprise":
            return {"pid": svc.onec.run_enterprise(list(args.get("args") or []))}
        if name == "onec_index_metadata":
            return svc.index_metadata(Path(args["source"]) if args.get("source") else None)
        if name == "onec_search_metadata":
            return {"items": svc.search_metadata(args["query"], limit=int(args.get("limit", 50)))}
        if name == "onec_read_text":
            return {"path": args["path"], "content": svc.read_text(args["path"])}
        if name == "onec_write_text":
            return {"path": svc.write_text(args["path"], args["content"])}
        raise OneCError(f"unknown tool: {name}")

    def handle(self, request: dict) -> dict | None:
        method = request.get("method")
        req_id = request.get("id")
        params = request.get("params") or {}
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in PROTOCOL_VERSIONS else "2025-06-18"
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "onec-agent", "version": __version__},
                    "instructions": (
                        "Native 1C:Enterprise Designer bridge. Prefer onec_status first. "
                        "Long operations (create/apply/dump) may take minutes; set a large MCP tool timeout."
                    ),
                },
            }
        if method == "notifications/initialized":
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                result = self.call_tool(name, arguments)
                text = json.dumps(result, ensure_ascii=False, indent=2)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": text}], "isError": False},
                }
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"ERROR: {exc}"}],
                        "isError": True,
                    },
                }
        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}
        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }


def run_stdio(config_path: Path | None = None) -> int:
    try:
        cfg = load_config(config_path)
    except ConfigError as exc:
        print(f"onec-agent MCP: {exc}", file=sys.stderr)
        return 1
    server = McpServer(Service(cfg))
    print(f"onec-agent MCP ready: {cfg.display_base}", file=sys.stderr, flush=True)
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        line = stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line.decode("utf-8-sig"))
        except json.JSONDecodeError as exc:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        else:
            try:
                response = server.handle(request)
            except Exception as exc:  # pragma: no cover - defensive
                traceback.print_exc(file=sys.stderr)
                response = {"jsonrpc": "2.0", "id": request.get("id"), "error": {"code": -32603, "message": str(exc)}}
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False).encode("utf-8") + b"\n")
            stdout.flush()
    return 0
