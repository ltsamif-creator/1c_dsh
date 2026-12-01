from __future__ import annotations

import glob
import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_NAME = "1c-agent.toml"

PLATFORM_GLOBS = (
    r"C:\Program Files (x86)\1cv8\*\bin\1cv8.exe",
    r"C:\Program Files\1cv8\*\bin\1cv8.exe",
)


class ConfigError(RuntimeError):
    pass


@dataclass
class Config:
    platform: Path
    connection: str
    ib_name: str
    user: str
    password: str
    workspace: Path
    config_path: Path | None = None

    @property
    def base_path(self) -> Path | None:
        m = re.search(r'File\s*=\s*"([^"]+)"', self.connection, re.IGNORECASE)
        return Path(m.group(1)) if m else None

    @property
    def connection_arg(self) -> str:
        m = re.search(r'File\s*=\s*"([^"]+)"', self.connection, re.IGNORECASE)
        if m:
            return f'/F"{m.group(1)}"'
        srvr = re.search(r'Srvr\s*=\s*"([^"]+)"', self.connection, re.IGNORECASE)
        ref = re.search(r'Ref\s*=\s*"([^"]+)"', self.connection, re.IGNORECASE)
        if srvr and ref:
            return f'/S"{srvr.group(1)}\\{ref.group(1)}"'
        m = re.search(r'IBName\s*=\s*"([^"]+)"', self.connection, re.IGNORECASE)
        if m:
            return f'/IBName"{m.group(1)}"'
        return self.connection

    @property
    def is_file_base(self) -> bool:
        return self.base_path is not None

    @property
    def display_base(self) -> str:
        return str(self.base_path) if self.base_path else self.connection

    def ensure_dirs(self) -> None:
        for name in ("base", "ext", "dumps", "logs", "backups", "state"):
            (self.workspace / name).mkdir(parents=True, exist_ok=True)


def _version_key(path: Path) -> tuple[int, ...]:
    m = re.search(r"(\d+(?:\.\d+)+)", str(path))
    if not m:
        return (0,)
    return tuple(int(x) for x in m.group(1).split("."))


def detect_platform() -> Path:
    candidates: list[Path] = []
    for pattern in PLATFORM_GLOBS:
        candidates.extend(Path(p) for p in glob.glob(pattern))
    candidates = [p for p in candidates if p.is_file()]
    if not candidates:
        raise ConfigError("1cv8.exe not found in standard Program Files locations")
    return max(candidates, key=_version_key)


def _read_ibases() -> list[tuple[str, str]]:
    candidates = [
        Path(os.environ.get("APPDATA", "")) / "1C" / "1CEStart" / "ibases.v8i",
        Path(os.environ.get("LOCALAPPDATA", "")) / "1C" / "1CEStart" / "ibases.v8i",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        for encoding in ("utf-8-sig", "utf-16", "cp1251"):
            try:
                text = path.read_text(encoding=encoding)
                break
            except (UnicodeDecodeError, OSError):
                continue
        else:
            continue
        entries: list[tuple[str, str]] = []
        name = ""
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                name = line[1:-1]
            elif line.lower().startswith("connect=") and name:
                entries.append((name, line.split("=", 1)[1].strip()))
        if entries:
            return entries
    return []


def detect_base() -> tuple[str, str]:
    entries = _read_ibases()
    for name, connect in entries:
        if re.search(r'File\s*=\s*"', connect, re.IGNORECASE):
            return connect, name
    if entries:
        return entries[0][1], entries[0][0]
    raise ConfigError("no infobases found in %APPDATA%\\1C\\1CEStart\\ibases.v8i")


def _toml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def write_config(config: Config, path: Path | None = None) -> Path:
    target = Path(path) if path else (config.config_path or Path.cwd() / DEFAULT_CONFIG_NAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = f"""# OneC Agent configuration.
# connection is the 1C connection string: File="..." for a file infobase,
# or Srvr="host";Ref="base"; for a client-server infobase.
# Password is NOT stored here: set ONEC_PASSWORD in the environment.

[onec]
platform = {_toml_str(str(config.platform))}
connection = {_toml_str(config.connection)}
ib_name = {_toml_str(config.ib_name)}
user = {_toml_str(config.user)}
workspace = {_toml_str(str(config.workspace))}
"""
    target.write_text(text, encoding="utf-8")
    config.config_path = target
    return target


def load_config(path: str | Path | None = None) -> Config:
    config_path = Path(path) if path else Path.cwd() / DEFAULT_CONFIG_NAME
    data: dict = {}
    if config_path.is_file():
        with config_path.open("rb") as fh:
            data = tomllib.load(fh).get("onec", {})

    platform = Path(os.environ.get("ONEC_PLATFORM") or data.get("platform") or detect_platform())
    connection = os.environ.get("ONEC_CONNECTION") or data.get("connection") or ""
    ib_name = os.environ.get("ONEC_IB_NAME") or data.get("ib_name") or ""
    if not connection:
        connection, detected_name = detect_base()
        ib_name = ib_name or detected_name
    user = os.environ.get("ONEC_USER", data.get("user", ""))
    # Never read a password from the repository config; only from the environment.
    password = os.environ.get("ONEC_PASSWORD", "")
    workspace = Path(os.environ.get("ONEC_WORKSPACE") or data.get("workspace") or (config_path.parent / "workspace"))

    if not platform.is_file():
        raise ConfigError(f"1C platform not found: {platform}")
    if not connection:
        raise ConfigError("infobase connection string is empty")

    cfg = Config(
        platform=platform,
        connection=connection,
        ib_name=ib_name,
        user=user,
        password=password,
        workspace=workspace,
        config_path=config_path if config_path.is_file() else None,
    )
    cfg.ensure_dirs()
    return cfg
