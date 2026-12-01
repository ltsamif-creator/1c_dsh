from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psutil

from .config import Config

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)


class OneCError(RuntimeError):
    def __init__(self, message: str, result: "RunResult | None" = None):
        super().__init__(message)
        self.result = result


class BaseLockedError(OneCError):
    pass


@dataclass
class RunResult:
    code: int
    out: str
    cmd: str
    seconds: float
    out_path: Path | None = None

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "seconds": round(self.seconds, 1),
            "out": self.out,
            "cmd": self.cmd,
            "out_path": str(self.out_path) if self.out_path else None,
        }


def _read_text(path: Path | None) -> str:
    if not path or not path.is_file():
        return ""
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _sanitize(name: str) -> str:
    return re.sub(r"[^0-9A-Za-zА-Яа-я_.-]+", "_", name)[:80]


def _join_cmdline(parts: list[str]) -> str:
    """Join a psutil-style argv into a Windows command line without escaping embedded quotes.

    1C expects /IBName"name", /F"path", /N"user" as single tokens; subprocess.list2cmdline
    would escape the inner quotes and break them.
    """
    if not parts:
        return ""
    first = parts[0]
    out = f'"{first}"' if " " in first and not first.startswith('"') else first
    for part in parts[1:]:
        if " " in part and not part.startswith('"') and not part.startswith("/") and "=\"" not in part:
            part = f'"{part}"'
        out += " " + part
    return out


class OneC:
    def __init__(self, config: Config):
        self.cfg = config
        self.exe = config.platform

    # ------------------------------------------------------------------ process helpers
    def designer_processes(self) -> list[psutil.Process]:
        base = self.cfg.base_path
        ib_name = (self.cfg.ib_name or "").lower()
        found: list[psutil.Process] = []
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name != "1cv8.exe":
                    continue
                cmdline = proc.info.get("cmdline") or []
                cmd = " ".join(cmdline).upper()
                if "DESIGNER" not in cmd:
                    continue
                matched = False
                if base is not None and str(base).lower() in cmd.lower():
                    matched = True
                if not matched and ib_name and ib_name in cmd.lower():
                    matched = True
                if not matched and base is None and not ib_name:
                    matched = True
                if matched:
                    found.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return found

    def assert_not_locked(self) -> None:
        procs = self.designer_processes()
        if procs:
            pids = ", ".join(str(p.pid) for p in procs)
            raise BaseLockedError(
                f"infobase is locked by Designer (PID {pids}). "
                "Close the Configurator or run `onec-agent close-designer` first."
            )

    def close_designer(self, timeout: int = 30) -> list[dict]:
        procs = self.designer_processes()
        if not procs:
            return []
        state_path = self.cfg.workspace / "state" / "designer.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        first = procs[0]
        try:
            cmdline = first.cmdline()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            cmdline = []
        state_path.write_text(
            json.dumps(
                {
                    "cmdline": cmdline,
                    "ib_name": self.cfg.ib_name,
                    "connection": self.cfg.connection,
                    "closed_at": datetime.now().isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        closed: list[dict] = []
        for proc in procs:
            pid = proc.pid
            try:
                proc_info = {"pid": pid, "cmdline": proc.cmdline()}
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                proc_info = {"pid": pid, "cmdline": []}
            # taskkill without /F sends WM_CLOSE to the main window.
            subprocess.run(
                ["taskkill", "/PID", str(pid)],
                capture_output=True,
                text=True,
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            deadline = time.time() + timeout
            while time.time() < deadline:
                if not psutil.pid_exists(pid):
                    break
                time.sleep(0.5)
            if psutil.pid_exists(pid):
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                )
                time.sleep(1)
            proc_info["closed"] = not psutil.pid_exists(pid)
            closed.append(proc_info)
        return closed

    def open_designer(self) -> int | None:
        procs = self.designer_processes()
        if procs:
            return procs[0].pid
        state_path = self.cfg.workspace / "state" / "designer.json"
        cmdline: list[str] = []
        if state_path.is_file():
            try:
                cmdline = json.loads(state_path.read_text(encoding="utf-8")).get("cmdline") or []
            except (OSError, ValueError):
                cmdline = []
        if cmdline and any('\\"' in str(part) for part in cmdline):
            cmdline = []
        if not cmdline:
            if self.cfg.ib_name:
                cmdline = [str(self.exe), "DESIGNER", f'/IBName"{self.cfg.ib_name}"']
            else:
                cmdline = [str(self.exe), "DESIGNER", self.cfg.connection_arg]
        command = cmdline if isinstance(cmdline, str) else _join_cmdline(cmdline)
        try:
            proc = subprocess.Popen(
                command,
                close_fds=True,
                creationflags=DETACHED_PROCESS,
            )
            return proc.pid
        except OSError as exc:
            raise OneCError(f"cannot start Designer: {exc}") from exc

    def run_enterprise(self, extra: list[str] | None = None) -> int:
        args = [str(self.exe), "ENTERPRISE", self.cfg.connection_arg]
        if self.cfg.user:
            args.append(f'/N"{self.cfg.user}"')
            if self.cfg.password:
                args.append(f'/P"{self.cfg.password}"')
        if extra:
            args.extend(extra)
        command = _join_cmdline(args)
        try:
            proc = subprocess.Popen(args=command, close_fds=True, creationflags=DETACHED_PROCESS)
            return proc.pid
        except OSError as exc:
            raise OneCError(f"cannot start 1C:Enterprise: {exc}") from exc

    # ------------------------------------------------------------------ batch runner
    def _base_command(self) -> list[str]:
        args = [f'"{self.exe}"', "DESIGNER", self.cfg.connection_arg]
        if self.cfg.user:
            args.append(f'/N"{self.cfg.user}"')
            if self.cfg.password:
                args.append(f'/P"{self.cfg.password}"')
        return args

    def run_designer(
        self,
        args: list[str],
        *,
        timeout: int = 3600,
        check: bool = True,
        allow_locked: bool = False,
        out_name: str | None = None,
    ) -> RunResult:
        if not allow_locked:
            self.assert_not_locked()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = _sanitize(out_name or (args[0] if args else "designer"))
        out_path = self.cfg.workspace / "logs" / f"{stamp}-{name}.out"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.unlink(missing_ok=True)

        cmd = " ".join(
            self._base_command()
            + [str(a) for a in args]
            + [f'/Out"{out_path}"', "/DisableStartupDialogs", "/DisableStartupMessages"]
        )
        started = time.time()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
            )
            proc.wait(timeout=30)
            raise OneCError(f"1C command timed out after {timeout}s: {cmd}")
        seconds = time.time() - started
        out = _read_text(out_path)
        result = RunResult(code=proc.returncode, out=out, cmd=cmd, seconds=seconds, out_path=out_path)
        if check and result.code != 0:
            raise OneCError(f"1C command failed with exit code {result.code}: {cmd}", result)
        return result

    # ------------------------------------------------------------------ commands
    def list_extensions(self) -> list[str]:
        result = self.run_designer(["/DumpDBCfgList", "-AllExtensions"], timeout=300, check=False)
        names: list[str] = []
        for line in result.out.splitlines():
            line = line.strip().replace("\ufeff", "")
            if line and not line.lower().startswith(("ошибка", "error")):
                names.append(line)
        return sorted(set(names))

    def dump_root(self, output_dir: Path) -> RunResult:
        result = self.dump_config(output_dir, objects=["Configuration"], out_name="dump-root")
        self.dump_config_info(output_dir)
        return result

    def dump_config_info(self, output_dir: Path) -> RunResult:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return self.run_designer(
            ["/DumpConfigToFiles", f'"{output_dir}"', "-configDumpInfoOnly"],
            timeout=1800,
            check=True,
            out_name="dump-info",
        )

    def dump_config(
        self,
        output_dir: Path,
        *,
        objects: list[str] | None = None,
        extension: str | None = None,
        update: bool = False,
        timeout: int = 3600,
        out_name: str | None = None,
    ) -> RunResult:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        args = ["/DumpConfigToFiles", f'"{output_dir}"']
        if objects:
            list_path = self.cfg.workspace / "state" / f"objects-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
            list_path.parent.mkdir(parents=True, exist_ok=True)
            list_path.write_text("\r\n".join(objects) + "\r\n", encoding="utf-8-sig", newline="")
            args.extend(["-listFile", f'"{list_path}"'])
        if extension:
            args.extend(["-Extension", f'"{extension}"'])
        if update:
            args.append("-update")
        return self.run_designer(
            args,
            timeout=timeout,
            check=True,
            out_name=out_name or (f"dump-{extension}" if extension else "dump-config"),
        )

    def dump_extension(self, name: str, output_dir: Path) -> RunResult:
        return self.dump_config(output_dir, extension=name, out_name=f"dump-ext-{name}")

    def load_extension(self, source_dir: Path, name: str, *, update_db: bool = False, timeout: int = 3600) -> RunResult:
        source_dir = Path(source_dir)
        if not (source_dir / "Configuration.xml").is_file():
            raise OneCError(f"Configuration.xml not found in {source_dir}")
        result = self.run_designer(
            ["/LoadConfigFromFiles", f'"{source_dir}"', "-Extension", f'"{name}"'],
            timeout=timeout,
            check=True,
            out_name=f"load-ext-{name}",
        )
        if update_db:
            self.update_db(extension=name, timeout=timeout)
        return result

    def load_main_config(
        self,
        source_dir: Path,
        *,
        files: list[str] | None = None,
        update_db: bool = False,
        timeout: int = 7200,
    ) -> RunResult:
        source_dir = Path(source_dir)
        if not (source_dir / "Configuration.xml").is_file():
            raise OneCError(f"Configuration.xml not found in {source_dir}")
        args = ["/LoadConfigFromFiles", f'"{source_dir}"']
        if files:
            list_path = self.cfg.workspace / "state" / f"load-files-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
            list_path.parent.mkdir(parents=True, exist_ok=True)
            list_path.write_text("\r\n".join(files) + "\r\n", encoding="utf-8", newline="")
            args.extend(["-listFile", f'"{list_path}"', "-Format", "Hierarchical", "-partial"])
        result = self.run_designer(args, timeout=timeout, check=True, out_name="load-main-config")
        if update_db:
            self.update_db(timeout=timeout)
        return result

    def update_db(self, *, extension: str | None = None, dynamic: bool = True, timeout: int = 3600) -> RunResult:
        args = ["/UpdateDBCfg"]
        if extension:
            args.extend(["-Extension", f'"{extension}"'])
        if dynamic:
            args.append("-Dynamic+")
        return self.run_designer(args, timeout=timeout, check=True, out_name=f"update-db-{extension or 'main'}")

    def check_config(self, *, extension: str | None = None, timeout: int = 3600) -> RunResult:
        args = ["/CheckConfig", "-ThinClient", "-Server"]
        if extension:
            args.extend(["-Extension", f'"{extension}"'])
        return self.run_designer(args, timeout=timeout, check=True, out_name=f"check-{extension or 'main'}")

    def delete_extension(self, name: str, *, update_db: bool = True, timeout: int = 3600) -> RunResult:
        result = self.run_designer(
            ["/DeleteCfg", "-Extension", f'"{name}"'],
            timeout=timeout,
            check=True,
            out_name=f"delete-ext-{name}",
        )
        if update_db:
            self.update_db(timeout=timeout)
        return result

    def config_generation_id(self, extension: str | None = None) -> str:
        args = ["/GetConfigGenerationID"]
        if extension:
            args.extend(["-Extension", f'"{extension}"'])
        result = self.run_designer(args, timeout=300, check=True, out_name="generation-id")
        lines = [ln.strip() for ln in result.out.splitlines() if ln.strip()]
        return lines[-1] if lines else ""

    def dump_cfg(self, path: Path, *, extension: str | None = None, timeout: int = 3600) -> RunResult:
        args = ["/DumpCfg", f'"{path}"']
        if extension:
            args.extend(["-Extension", f'"{extension}"'])
        return self.run_designer(args, timeout=timeout, check=True, out_name="dump-cfg")

    # ------------------------------------------------------------------ backup
    def backup_ib(self, dest: Path | None = None, timeout: int = 1800) -> dict:
        if not self.cfg.base_path:
            raise OneCError("backup of a client-server infobase is not supported by file copy; use /DumpIB")
        self.assert_not_locked()
        src = self.cfg.base_path
        if not src.is_dir():
            raise OneCError(f"infobase directory not found: {src}")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = Path(dest) if dest else self.cfg.workspace / "backups" / f"{src.name}-{stamp}"
        dest.mkdir(parents=True, exist_ok=True)
        cmd = [
            "robocopy",
            str(src),
            str(dest),
            "/E",
            "/J",
            "/R:1",
            "/W:1",
            "/NFL",
            "/NDL",
            "/NP",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
        if proc.returncode >= 8:
            raise OneCError(f"backup failed (robocopy exit {proc.returncode}): {proc.stdout[-1000:]}")
        source_1cd = src / "1Cv8.1CD"
        dest_1cd = dest / "1Cv8.1CD"
        info = {
            "source": str(src),
            "dest": str(dest),
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "source_bytes": source_1cd.stat().st_size if source_1cd.is_file() else None,
            "dest_bytes": dest_1cd.stat().st_size if dest_1cd.is_file() else None,
        }
        info["match"] = info["source_bytes"] == info["dest_bytes"]
        (dest / "backup.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        if not info["match"]:
            raise OneCError(f"backup size mismatch: {info}")
        return info
