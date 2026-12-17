"""vLLM process supervisor: lifecycle, self-heal, orphan reaping, GPU gate.

Only ``mode: vllm`` lines are managed here; ``mock`` and ``openai_proxy`` lines
are served in-process by their adapters. The supervisor runs one worker thread
inside the gateway process and persists its view to
``<work_root>/inference/<line>/state.json``.

Safety invariants (a past incident killed a parent and left the engine child
alive):

- every engine is started with ``start_new_session=True`` so it owns a process
  group; stopping signals the whole group, not just the leader;
- after the group is gone, a marker scan (``DISTILL_LINE`` /
  ``DISTILL_SUPERVISOR_PID`` in the process environment) reaps orphans that
  escaped the group, escalating SIGTERM to SIGKILL;
- the optional GPU gate waits for compute processes to disappear before a new
  engine is started on the same device;
- live PIDs are re-validated through the environment marker, so a recycled PID
  is never mistaken for our engine.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import state as state_mod
from .config import LineConfig, LoadedConfig

LOGGER = logging.getLogger("distill_studio_server.inference.supervisor")

ENV_LINE = "DISTILL_LINE"
ENV_SUPERVISOR = "DISTILL_SUPERVISOR_PID"


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


class Backoff:
    """Exponential restart delay, doubling up to a cap."""

    def __init__(self, initial: float = 1.0, cap: float = 60.0) -> None:
        self.initial = initial
        self.cap = cap
        self.current = initial

    def next(self) -> float:
        value = self.current
        self.current = min(self.current * 2, self.cap)
        return value

    def reset(self) -> None:
        self.current = self.initial

    def peek(self) -> float:
        return self.current


# ------------------------------------------------------- process inspection --


@dataclass(frozen=True)
class ProcInfo:
    """One row of the process table (only the fields the supervisor needs)."""

    pid: int
    ppid: int
    env: dict[str, str] = field(default_factory=dict)


def pid_alive(pid: int) -> bool:
    """Return whether ``pid`` exists (signal 0 probe, no permissions needed)."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _parse_env_blob(blob: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for token in blob.split():
        if "=" in token:
            key, value = token.split("=", 1)
            if key.startswith("DISTILL_"):
                env[key] = value
    return env


def _read_linux_table() -> list[ProcInfo] | None:
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    rows: list[ProcInfo] = []
    try:
        entries = [entry for entry in proc.iterdir() if entry.name.isdigit()]
    except OSError:
        return None
    for entry in entries:
        try:
            raw_env = (entry / "environ").read_bytes()
        except OSError:
            continue
        env: dict[str, str] = {}
        for chunk in raw_env.split(b"\0"):
            if not chunk or b"=" not in chunk:
                continue
            key, value = chunk.split(b"=", 1)
            decoded = key.decode("utf-8", "replace")
            if decoded.startswith("DISTILL_"):
                env[decoded] = value.decode("utf-8", "replace")
        ppid = 0
        try:
            stat_text = (entry / "stat").read_text()
            tail = stat_text.rsplit(")", 1)[-1].split()
            ppid = int(tail[1])
        except (OSError, IndexError, ValueError):
            pass
        rows.append(ProcInfo(pid=int(entry.name), ppid=ppid, env=env))
    return rows


def _read_ps_table() -> list[ProcInfo] | None:
    try:
        completed = subprocess.run(
            ["ps", "eww", "-axo", "pid=,ppid=,command="],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    rows: list[ProcInfo] = []
    for line in completed.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        rows.append(
            ProcInfo(
                pid=int(parts[0]),
                ppid=int(parts[1]),
                env=_parse_env_blob(parts[2]),
            )
        )
    return rows


def read_process_table() -> list[ProcInfo] | None:
    """Return the process table with marker env, or ``None`` when unavailable."""
    table = _read_linux_table()
    if table is not None:
        return table
    return _read_ps_table()


def orphan_pids(
    line: str,
    supervisor_pid: int,
    *,
    table: list[ProcInfo] | None = None,
    exclude_pids: frozenset[int] | set[int] = frozenset(),
) -> list[int]:
    """PIDs belonging to ``line`` that survived the process-group teardown.

    A row belongs to the line when it carries ``DISTILL_LINE=<line>``. The
    supervisor-pid marker alone is not enough: several lines share one
    supervisor, so a live engine child of another line also carries it. That
    clause therefore only applies to true orphans, i.e. rows whose parent is
    gone (``ppid == 1`` or the parent is absent from the table).
    """
    rows = read_process_table() if table is None else table
    if rows is None:
        return []
    exclude = set(exclude_pids) | {os.getpid(), supervisor_pid}
    present = {row.pid for row in rows}
    found: list[int] = []
    for row in rows:
        if row.pid in exclude:
            continue
        if row.env.get(ENV_LINE) == line:
            found.append(row.pid)
            continue
        if row.env.get(ENV_SUPERVISOR) != str(supervisor_pid):
            continue
        if row.ppid == 1 or row.ppid not in present:
            found.append(row.pid)
    return sorted(found)


def reap_orphans(
    line: str,
    supervisor_pid: int,
    *,
    exclude_pids: frozenset[int] | set[int] = frozenset(),
    table: list[ProcInfo] | None = None,
    kill: Callable[[int, int], None] = os.kill,
    is_alive: Callable[[int], bool] = pid_alive,
    sleep: Callable[[float], None] = time.sleep,
    grace_s: float | None = None,
) -> list[int]:
    """SIGTERM then SIGKILL every marked process for ``line``; return PIDs."""
    if grace_s is None:
        grace_s = _env_float("SUPERVISOR_ORPHAN_GRACE_S", 2.0)
    targets = orphan_pids(line, supervisor_pid, table=table, exclude_pids=exclude_pids)
    signaled: list[int] = []
    for pid in targets:
        try:
            kill(pid, signal.SIGTERM)
            signaled.append(pid)
        except (ProcessLookupError, PermissionError):
            continue
    if signaled:
        deadline = time.monotonic() + max(grace_s, 0.0)
        while time.monotonic() < deadline and any(is_alive(pid) for pid in signaled):
            sleep(min(0.05, max(grace_s, 0.0)) or 0.05)
        for pid in signaled:
            if not is_alive(pid):
                continue
            with contextlib.suppress(ProcessLookupError, PermissionError):
                kill(pid, signal.SIGKILL)
        post_deadline = time.monotonic() + min(max(grace_s, 0.0), 0.5)
        while time.monotonic() < post_deadline and any(is_alive(pid) for pid in signaled):
            sleep(0.02)
    return signaled


# ---------------------------------------------------------------- GPU gate --


def gpu_compute_pids(gpu: int) -> set[int] | None:
    """Return PIDs with compute contexts on ``gpu`` or ``None`` if unsupported."""
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return None
    command = [executable, "--query-compute-apps=pid", "--format=csv,noheader"]
    if gpu >= 0:
        command += ["--id", str(gpu)]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        if gpu >= 0:
            return gpu_compute_pids(-1)
        return None
    if completed.returncode != 0:
        if gpu >= 0:
            return gpu_compute_pids(-1)
        return None
    pids: set[int] = set()
    for line in completed.stdout.splitlines():
        token = line.strip().split(",")[0].strip()
        if token.isdigit():
            pids.add(int(token))
    return pids


def wait_for_gpu_release(
    pids: set[int],
    gpu: int,
    *,
    probe: Callable[[int], set[int] | None] | None = None,
    timeout_s: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Wait until none of ``pids`` hold a GPU context; return a detail label."""
    if timeout_s is None:
        timeout_s = _env_float("SUPERVISOR_GPU_RELEASE_TIMEOUT_S", 15.0)
    probe_fn = probe or gpu_compute_pids
    deadline = time.monotonic() + max(timeout_s, 0.0)
    while True:
        current = probe_fn(gpu)
        if current is None:
            return "gpu_gate=nvidia_smi_unavailable"
        if not current:
            return "gpu_gate=no_gpu_processes"
        if not (current & pids):
            return "gpu_gate=released"
        if time.monotonic() >= deadline:
            return "gpu_gate=gpu_release_timeout"
        sleep(0.05)


# ------------------------------------------------------------- launch args --


def model_identity(ckpt_path: Path) -> str:
    """Human identity for a checkpoint: the candidate name or directory name."""
    path = Path(ckpt_path)
    if path.name == "ckpt" and path.parent != path:
        return path.parent.name
    return path.name


def build_vllm_command(
    vllm_bin: str, line: LineConfig, ckpt_path: Path, *, host: str = "127.0.0.1"
) -> list[str]:
    """Compose ``vllm serve`` argv from a line config and its ``vllm_args``."""
    if line.vllm_port is None:
        raise ValueError("vllm line has no vllm_port")
    command = [
        vllm_bin,
        "serve",
        str(ckpt_path),
        "--port",
        str(line.vllm_port),
        "--host",
        host,
        "--served-model-name",
        line.model_name,
    ]
    reserved = {"port", "host", "served_model_name"}
    for key in sorted(line.vllm_args):
        if key in reserved:
            continue
        value = line.vllm_args[key]
        flag = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            if value:
                command.append(flag)
        elif value is None:
            continue
        elif isinstance(value, (list, tuple)):
            for item in value:
                command.extend([flag, str(item)])
        else:
            command.extend([flag, str(value)])
    return command


class SupervisorError(Exception):
    """A switch/reload failure carrying rollback information."""

    def __init__(
        self,
        message: str,
        *,
        rolled_back: bool = False,
        previous: state_mod.Pointer | None = None,
        hint: str | None = None,
    ) -> None:
        self.message = message
        self.rolled_back = rolled_back
        self.previous = previous
        self.hint = hint
        super().__init__(message)


class SupervisorValidationError(SupervisorError):
    """The request itself is wrong (bad path/candidate) -> HTTP 400."""

    def __init__(self, message: str, *, field_path: str = "path", hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.field_path = field_path


@dataclass
class ManagedLine:
    """Mutable supervisor state for one vllm line."""

    config: LineConfig
    status: str = "unknown"
    pid: int | None = None
    pgid: int | None = None
    pointer: state_mod.Pointer | None = None
    restart_count: int = 0
    backoff_s: float = 0.0
    backoff_until: float = 0.0
    last_error: str | None = None
    last_switch_at: str | None = None
    auto_update: bool = False
    detail: str | None = None
    pointer_mtime_ns: int | None = None
    intentional_stop: bool = False
    candidates_count: int = 0
    process: Any = None

    def snapshot(self) -> dict[str, Any]:
        pointer = self.pointer.as_dict() if self.pointer else None
        return {
            "name": self.config.name,
            "mode": self.config.mode,
            "status": self.status,
            "pid": self.pid,
            "pgid": self.pgid,
            "pointer": pointer,
            "pointer_source": self.pointer.source if self.pointer else "initial",
            "model": self.pointer.model if self.pointer else self.config.model_name,
            "sha": self.pointer.sha if self.pointer else "",
            "ckpt_path": self.pointer.ckpt_path if self.pointer else "",
            "restart_count": self.restart_count,
            "backoff_s": self.backoff_s,
            "backoff_until": self.backoff_until,
            "last_error": self.last_error,
            "auto_update": self.auto_update,
            "last_switch_at": self.last_switch_at,
            "detail": self.detail,
            "candidates_count": self.candidates_count,
        }


class Supervisor:
    """Owns the vllm line processes for one gateway process."""

    def __init__(
        self,
        config: LoadedConfig,
        *,
        interval_s: float | None = None,
        warmup_timeout_s: float | None = None,
        stop_grace_s: float | None = None,
        gpu_release_timeout_s: float | None = None,
        vllm_bin: str | None = None,
        spawn: Callable[..., subprocess.Popen[Any]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        table_fn: Callable[[], list[ProcInfo] | None] | None = None,
        gpu_probe: Callable[[int], set[int] | None] | None = None,
    ) -> None:
        self._config = config
        self.interval_s = (
            interval_s if interval_s is not None else _env_float("SUPERVISOR_INTERVAL_S", 5.0)
        )
        self.warmup_timeout_s = (
            warmup_timeout_s
            if warmup_timeout_s is not None
            else _env_float("VLLM_WARMUP_TIMEOUT_S", 120.0)
        )
        self.stop_grace_s = (
            stop_grace_s
            if stop_grace_s is not None
            else _env_float("SUPERVISOR_STOP_GRACE_S", 10.0)
        )
        self.gpu_release_timeout_s = (
            gpu_release_timeout_s
            if gpu_release_timeout_s is not None
            else _env_float("SUPERVISOR_GPU_RELEASE_TIMEOUT_S", 15.0)
        )
        self.vllm_bin = vllm_bin or os.environ.get("VLLM_BIN", "vllm")
        self._spawn = spawn or subprocess.Popen
        self._clock = clock
        self._table_fn = table_fn or read_process_table
        self._gpu_probe = gpu_probe or gpu_compute_pids
        self._lock = threading.RLock()
        self._op_locks: dict[str, threading.Lock] = {}
        self._lines: dict[str, ManagedLine] = {}
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._wake = threading.Event()
        self._shutdown_cb: Callable[[], None] | None = None
        self._control: ControlServer | None = None
        self._started = False
        for line in config.lines:
            if line.mode != "vllm":
                continue
            managed = ManagedLine(config=line)
            managed.auto_update = state_mod.read_auto_update(
                state_mod.auto_update_path(config.work_root, line.name)
            )
            self._lines[line.name] = managed
            self._op_locks[line.name] = threading.Lock()

    # ------------------------------------------------------------ lifecycle --

    @property
    def managed_lines(self) -> list[str]:
        return list(self._lines)

    def start(self) -> None:
        """Start the sweep thread; returns immediately."""
        if self._started:
            return
        self._started = True
        self._thread = threading.Thread(target=self._run, name="distill-supervisor", daemon=True)
        self._thread.start()

    def start_control(self, port: int, host: str = "127.0.0.1") -> ControlServer:
        self._control = ControlServer(self, port=port, host=host)
        self._control.start()
        return self._control

    def set_shutdown_callback(self, callback: Callable[[], None]) -> None:
        self._shutdown_cb = callback

    def request_shutdown(self) -> None:
        """Stop all managed lines and ask the host process to exit."""
        self.stop_all()
        if self._shutdown_cb is not None:
            with contextlib.suppress(Exception):
                self._shutdown_cb()

    def stop(self) -> None:
        """Stop the sweep thread and all managed processes."""
        self._stop_event.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(self.stop_grace_s + 5.0, 5.0))
        self.stop_all()
        if self._control is not None:
            self._control.stop()
            self._control = None

    def stop_all(self) -> None:
        for name in list(self._lines):
            with contextlib.suppress(Exception):
                self.stop_line(name)

    def _run(self) -> None:
        # First pass runs immediately so `/health` moves loading -> online fast.
        while not self._stop_event.is_set():
            try:
                self.sweep_once()
            except Exception:  # pragma: no cover - defensive: keep the loop alive
                LOGGER.exception("supervisor sweep failed")
            self._wake.wait(self.interval_s)
            self._wake.clear()

    def wake(self) -> None:
        self._wake.set()

    def sweep_once(self) -> None:
        for name in list(self._lines):
            if self._stop_event.is_set():
                return
            try:
                self._sweep_line(name)
            except Exception:
                LOGGER.exception("supervisor sweep failed for line %s", name)

    # --------------------------------------------------------------- helpers --

    def _line_dir(self, line: str) -> Path:
        return state_mod.line_dir(self._config.work_root, line)

    def _other_pids(self, line: str) -> set[int]:
        pids: set[int] = set()
        for name, managed in self._lines.items():
            if name == line:
                continue
            if managed.pid:
                pids.add(managed.pid)
            if managed.pgid:
                pids.add(managed.pgid)
        return pids

    def _process_matches(self, line: str, pid: int | None) -> bool:
        managed = self._lines.get(line)
        if managed is not None and managed.process is not None:
            if managed.process.poll() is not None:
                # The child exited; polling also reaps the zombie entry.
                return False
        if not pid or not pid_alive(pid):
            return False
        table = self._table_fn()
        if table is None:
            return True
        for row in table:
            if row.pid != pid:
                continue
            return row.env.get(ENV_LINE) == line and row.env.get(ENV_SUPERVISOR) == str(
                os.getpid()
            )
        return False

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [managed.snapshot() for managed in self._lines.values()]

    def line_snapshot(self, line: str) -> dict[str, Any] | None:
        with self._lock:
            managed = self._lines.get(line)
            return managed.snapshot() if managed else None

    def is_online(self, line: str) -> bool:
        with self._lock:
            managed = self._lines.get(line)
            return bool(managed and managed.status == "online")

    # ----------------------------------------------------------- persistence --

    def _persist(self, managed: ManagedLine) -> None:
        payload = managed.snapshot()
        payload.update(
            {
                "model_name": managed.config.model_name,
                "pointer_mtime_ns": managed.pointer_mtime_ns,
                "backoff_until": managed.backoff_until,
                "updated_at": state_mod.utc_now(),
            }
        )
        try:
            state_mod.atomic_write_json(
                state_mod.state_path(self._config.work_root, managed.config.name), payload
            )
        except OSError:
            LOGGER.warning("could not persist state for line %s", managed.config.name)

    def _set_status(
        self,
        managed: ManagedLine,
        status: str,
        *,
        last_error: str | None = None,
        detail: str | None = None,
    ) -> None:
        managed.status = status
        managed.last_error = last_error
        if detail is not None:
            managed.detail = detail
        self._persist(managed)

    # ------------------------------------------------------------- pointer ----

    def _pointer_file(self, line: str) -> Path:
        return state_mod.pointer_path(self._config.work_root, line)

    def _refresh_pointer(self, managed: ManagedLine) -> state_mod.Pointer | None:
        path = self._pointer_file(managed.config.name)
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            managed.pointer_mtime_ns = None
            return managed.pointer
        managed.pointer_mtime_ns = mtime
        try:
            pointer = state_mod.read_pointer(path)
        except state_mod.StateError:
            return managed.pointer
        if pointer is not None:
            managed.pointer = pointer
        return managed.pointer

    def _initial_pointer(self, managed: ManagedLine) -> state_mod.Pointer | None:
        root = self._config.ckpt_root_for(managed.config)
        if root is None or not root.is_dir():
            managed.last_error = "ckpt_root_missing"
            managed.candidates_count = 0
            return None
        candidates = state_mod.scan_candidates(root)
        managed.candidates_count = len(candidates)
        if not candidates:
            managed.last_error = "no_candidates"
            return None
        chosen = candidates[0]
        pointer = state_mod.make_pointer(
            chosen.path,
            state_mod.checkpoint_fingerprint(chosen.path),
            "initial",
            chosen.name,
        )
        state_mod.atomic_write_json(self._pointer_file(managed.config.name), pointer.as_dict())
        managed.pointer = pointer
        managed.pointer_mtime_ns = self._pointer_file(managed.config.name).stat().st_mtime_ns
        return pointer

    # -------------------------------------------------------------- warmup ----

    def _probe_models(self, port: int) -> Any:
        url = f"http://127.0.0.1:{port}/v1/models"
        with urllib.request.urlopen(url, timeout=1.0) as response:  # noqa: S310 - loopback only
            payload = response.read()
        return json.loads(payload.decode("utf-8"))

    def _warmup(self, managed: ManagedLine, pointer: state_mod.Pointer) -> None:
        port = managed.config.vllm_port
        if port is None:
            raise SupervisorError("vllm line has no vllm_port")
        deadline = time.monotonic() + self.warmup_timeout_s
        expected = os.path.realpath(pointer.ckpt_path)
        last_error = "warmup_timeout"
        while time.monotonic() < deadline:
            process = managed.process
            if process is not None:
                if process.poll() is not None:
                    raise SupervisorError("engine exited during warmup", hint=last_error)
            elif managed.pid and not pid_alive(managed.pid):
                raise SupervisorError("engine exited during warmup", hint=last_error)
            try:
                payload = self._probe_models(port)
            except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
                last_error = "engine warming up"
                time.sleep(0.2)
                continue
            data = payload.get("data") if isinstance(payload, dict) else None
            first = data[0] if isinstance(data, list) and data else None
            root = None
            if isinstance(first, dict):
                root = first.get("root") or first.get("id")
            if not isinstance(root, str) or not root:
                last_error = "engine reported no root"
                time.sleep(0.2)
                continue
            if os.path.realpath(root) != expected:
                raise SupervisorError(
                    "engine root does not match the requested checkpoint",
                    hint="root_mismatch",
                )
            return
        raise SupervisorError("engine did not become ready before the warmup timeout")

    # --------------------------------------------------------- start / stop ---

    def _pointer_within_root(self, managed: ManagedLine, pointer: state_mod.Pointer) -> bool:
        """Whether the pointer's checkpoint resolves inside the line's ckpt_root."""
        root = self._config.ckpt_root_for(managed.config)
        if root is None:
            return False
        try:
            resolved_root = Path(root).resolve()
            resolved = Path(pointer.ckpt_path).resolve()
        except OSError:
            return False
        return resolved == resolved_root or resolved_root in resolved.parents

    def _resolve_vllm_bin(self) -> str | None:
        candidate = self.vllm_bin
        if os.sep in candidate:
            return candidate if os.access(candidate, os.X_OK) else None
        return shutil.which(candidate)

    def _launch(self, managed: ManagedLine, pointer: state_mod.Pointer) -> None:
        line = managed.config
        # pointer.json is operator-writable; never spawn an engine on a path
        # outside the configured checkpoint root (symlinks resolved).
        if not self._pointer_within_root(managed, pointer):
            raise SupervisorError(
                "the checkpoint pointer resolves outside ckpt_root",
                hint="pointer_outside_ckpt_root",
            )
        executable = self._resolve_vllm_bin()
        if executable is None:
            raise SupervisorError(
                f"vllm executable not found: {self.vllm_bin}; set VLLM_BIN"
            )
        command = build_vllm_command(executable, line, Path(pointer.ckpt_path))
        env = dict(os.environ)
        env[ENV_LINE] = line.name
        env[ENV_SUPERVISOR] = str(os.getpid())
        if line.gpu is not None:
            env["CUDA_VISIBLE_DEVICES"] = str(line.gpu)
        log_file = state_mod.log_path(self._config.work_root, line.name)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(log_file, "ab") as handle:
                process = self._spawn(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    env=env,
                    start_new_session=True,
                )
        except OSError as exc:
            raise SupervisorError(f"could not start vllm: {exc.strerror or exc}") from exc
        managed.process = process
        managed.pid = process.pid
        managed.pgid = process.pid
        managed.status = "loading"
        managed.intentional_stop = False
        with self._lock:
            self._set_status(managed, "loading", last_error=None, detail="starting")
        try:
            self._warmup(managed, pointer)
        except SupervisorError:
            self._terminate(managed, reap=True)
            raise
        with self._lock:
            managed.restart_count = 0
            managed.backoff_s = 0.0
            managed.backoff_until = 0.0
            managed.last_switch_at = state_mod.utc_now()
            managed.pointer = pointer
            managed.detail = None
            self._set_status(managed, "online", last_error=None)

    def _group_alive(self, pgid: int) -> bool:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def _terminate(self, managed: ManagedLine, *, reap: bool = True) -> str | None:
        """Stop the engine group and reap leftovers; return the GPU gate detail."""
        pgid = managed.pgid
        pid = managed.pid
        if pgid:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pgid, signal.SIGTERM)
            deadline = time.monotonic() + max(self.stop_grace_s, 0.0)
            while time.monotonic() < deadline and self._group_alive(pgid):
                time.sleep(0.05)
            if self._group_alive(pgid):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(pgid, signal.SIGKILL)
                post = time.monotonic() + 1.0
                while time.monotonic() < post and self._group_alive(pgid):
                    time.sleep(0.02)
        reaped: list[int] = []
        if reap:
            exclude = self._other_pids(managed.config.name)
            try:
                reaped = reap_orphans(
                    managed.config.name,
                    os.getpid(),
                    exclude_pids=exclude,
                    table=self._table_fn(),
                )
            except Exception:  # pragma: no cover - reaping is best effort
                LOGGER.warning("orphan reap failed for line %s", managed.config.name)
        detail: str | None = None
        if managed.config.gpu is not None:
            pids = {pid} if pid else set()
            pids |= set(reaped)
            detail = wait_for_gpu_release(
                pids,
                managed.config.gpu,
                probe=self._gpu_probe,
                timeout_s=self.gpu_release_timeout_s,
            )
            if detail == "gpu_gate=gpu_release_timeout":
                managed.last_error = "gpu_release_timeout"
        process = managed.process
        managed.process = None
        managed.pid = None
        managed.pgid = None
        if process is not None:
            try:
                process.wait(timeout=1.0)
            except Exception:
                pass
        return detail

    def stop_line(self, line: str, grace: float | None = None) -> dict[str, Any]:
        """Stop a managed line cleanly (idempotent, safe when not running)."""
        with self._op_locks[line]:
            managed = self._lines[line]
            if grace is not None:
                previous = self.stop_grace_s
                self.stop_grace_s = grace
                try:
                    detail = self._terminate(managed)
                finally:
                    self.stop_grace_s = previous
            else:
                detail = self._terminate(managed)
            with self._lock:
                managed.intentional_stop = True
                if detail is not None:
                    managed.detail = detail
                # Keep a GPU-release warning visible after a deliberate stop.
                self._set_status(managed, "stopped", last_error=managed.last_error)
            return managed.snapshot()

    # ------------------------------------------------------------ sweep core --

    def _sweep_line(self, name: str) -> None:
        managed = self._lines[name]
        now = self._clock()
        pointer_changed = False
        with self._op_locks[name]:
            pointer_before = managed.pointer
            pointer = self._refresh_pointer(managed)
            if pointer is not None and (
                pointer_before is None
                or pointer.ckpt_path != pointer_before.ckpt_path
                or pointer.sha != pointer_before.sha
            ):
                pointer_changed = True
            if managed.pid and not self._process_matches(name, managed.pid):
                # Our engine is gone: unexpected exit unless we stopped it.
                with self._lock:
                    managed.pid = None
                    managed.pgid = None
                    if managed.status in {"online", "loading"}:
                        managed.restart_count += 1
                        backoff = min(max(managed.backoff_s * 2, 1.0), 60.0)
                        managed.backoff_s = backoff
                        managed.backoff_until = now + backoff
                        self._set_status(
                            managed, "error", last_error="process_exited"
                        )
                self._terminate(managed)
            if pointer_changed and managed.pid:
                LOGGER.info("pointer changed for line %s; switching", name)
                self._restart_with(managed, pointer)
            elif pointer is None:
                with self._lock:
                    pointer = self._initial_pointer(managed)
                if pointer is None:
                    with self._lock:
                        managed.backoff_until = now + max(managed.backoff_s, 1.0)
                        managed.backoff_s = min(max(managed.backoff_s * 2, 1.0), 60.0)
                        if managed.last_error not in {"no_candidates", "ckpt_root_missing"}:
                            managed.last_error = managed.last_error or "no_candidates"
                        self._set_status(managed, "error", last_error=managed.last_error)
                    return
                self._restart_with(managed, pointer)
            elif managed.pid is None and not managed.intentional_stop:
                if now < managed.backoff_until:
                    return
                try:
                    self._launch(managed, pointer)
                except SupervisorError as exc:
                    self._handle_launch_failure(managed, exc)
            # auto-update
            if managed.auto_update and managed.status == "online":
                self._maybe_auto_update(managed)

    def _handle_launch_failure(self, managed: ManagedLine, exc: SupervisorError) -> None:
        with self._lock:
            managed.restart_count += 1
            managed.backoff_s = min(max(managed.backoff_s * 2, 1.0), 60.0)
            managed.backoff_until = self._clock() + managed.backoff_s
            if managed.pointer is None:
                managed.pointer = None
            self._set_status(managed, "error", last_error=exc.hint or exc.message)

    def _restart_with(self, managed: ManagedLine, pointer: state_mod.Pointer) -> None:
        with self._lock:
            managed.pointer = pointer
            self._terminate(managed)
            managed.intentional_stop = False
        try:
            self._launch(managed, pointer)
        except SupervisorError as exc:
            self._handle_launch_failure(managed, exc)

    def _maybe_auto_update(self, managed: ManagedLine) -> None:
        root = self._config.ckpt_root_for(managed.config)
        if root is None:
            return
        candidates = state_mod.scan_candidates(root)
        with self._lock:
            managed.candidates_count = len(candidates)
        if not candidates:
            return
        # Only ever move to the newest candidate. Comparing against the first
        # entry (not "first different") prevents flip-flopping between the two
        # newest checkpoints on every sweep.
        newest = candidates[0]
        current = managed.pointer.ckpt_path if managed.pointer else None
        if str(newest.path) == current:
            return
        previous = managed.pointer
        sha = state_mod.checkpoint_fingerprint(newest.path)
        pointer = state_mod.make_pointer(newest.path, sha, "auto-update", newest.name)
        state_mod.atomic_write_json(
            self._pointer_file(managed.config.name), pointer.as_dict()
        )
        with self._lock:
            managed.pointer_mtime_ns = self._pointer_file(
                managed.config.name
            ).stat().st_mtime_ns
        try:
            self._restart_with(managed, pointer)
        except Exception:
            LOGGER.exception("auto-update failed for line %s", managed.config.name)
        if previous is not None and managed.status != "online":
            # Roll the pointer back and relaunch the known-good checkpoint now;
            # waiting for the next sweep would leave the line down for a whole
            # backoff cycle.
            state_mod.atomic_write_json(
                self._pointer_file(managed.config.name), previous.as_dict()
            )
            with self._lock:
                managed.pointer = previous
                managed.pointer_mtime_ns = self._pointer_file(
                    managed.config.name
                ).stat().st_mtime_ns
                managed.last_error = managed.last_error or "auto_update_failed"
            with self._lock:
                managed.intentional_stop = False
            try:
                self._launch(managed, previous)
            except SupervisorError:
                with self._lock:
                    self._set_status(
                        managed, "error", last_error="auto_update_rollback_failed"
                    )

    # ------------------------------------------------------------- public ops --

    def _resolve_target(
        self, managed: ManagedLine, path: str | None, candidate: str | None
    ) -> Path:
        root = self._config.ckpt_root_for(managed.config)
        if root is None:
            raise SupervisorValidationError(
                "line has no ckpt_root configured", hint="set inference.lines[].ckpt_root"
            )
        if not root.is_dir():
            raise SupervisorValidationError(f"checkpoint root does not exist: {root}")
        raw = path if path else candidate
        if raw is None:
            raise SupervisorValidationError(
                "provide 'path' or 'candidate'", field_path="candidate"
            )
        try:
            resolved = state_mod.resolve_within(root, raw)
        except state_mod.StateError as exc:
            raise SupervisorValidationError(
                "checkpoint path is outside ckpt_root", hint=str(exc)
            ) from exc
        if not resolved.is_dir():
            raise SupervisorValidationError("checkpoint directory does not exist")
        # A run may keep its checkpoint directly or in a nested ``ckpt``
        # directory; both the name and the actual directory must be accepted,
        # and the switch must report/persist the directory that holds the files.
        target = state_mod.candidate_dir(resolved)
        if not state_mod.is_available_ckpt(target):
            raise SupervisorValidationError(
                "checkpoint is not available",
                hint="it needs config.json and at least one weight file",
            )
        return target

    def switch(
        self,
        line: str,
        *,
        path: str | None = None,
        candidate: str | None = None,
        source: str = "manual",
    ) -> dict[str, Any]:
        """Switch a vllm line to a checkpoint, rolling back on failure."""
        managed = self._lines.get(line)
        if managed is None:
            raise SupervisorError(f"line '{line}' is not managed by the supervisor")
        with self._op_locks[line]:
            target = self._resolve_target(managed, path, candidate)
            previous = managed.pointer
            previous_file = None
            pointer_file = self._pointer_file(line)
            if pointer_file.exists():
                previous_file = pointer_file.read_text(encoding="utf-8")
            sha = state_mod.checkpoint_fingerprint(target)
            pointer = state_mod.make_pointer(target, sha, source, model_identity(target))
            with self._lock:
                self._terminate(managed)
                managed.intentional_stop = False
            state_mod.atomic_write_json(pointer_file, pointer.as_dict())
            with self._lock:
                managed.pointer = pointer
                managed.pointer_mtime_ns = pointer_file.stat().st_mtime_ns
            try:
                self._launch(managed, pointer)
            except SupervisorError as exc:
                self._rollback(managed, previous, previous_file)
                raise SupervisorError(
                    exc.message, rolled_back=True, previous=previous, hint=exc.hint
                ) from exc
            with self._lock:
                managed.last_switch_at = state_mod.utc_now()
            return {
                "ok": True,
                "line": line,
                "model": managed.pointer.model if managed.pointer else pointer.model,
                "sha": pointer.sha,
                "ckpt_path": pointer.ckpt_path,
                "pointer_source": pointer.source,
                "rolled_back": False,
            }

    def _rollback(
        self,
        managed: ManagedLine,
        previous: state_mod.Pointer | None,
        previous_file: str | None,
    ) -> None:
        pointer_file = self._pointer_file(managed.config.name)
        if previous_file is not None:
            tmp = pointer_file.with_name(pointer_file.name + ".tmp")
            tmp.write_text(previous_file, encoding="utf-8")
            os.replace(tmp, pointer_file)
        else:
            pointer_file.unlink(missing_ok=True)
        with self._lock:
            managed.pointer = previous
            try:
                managed.pointer_mtime_ns = pointer_file.stat().st_mtime_ns
            except OSError:
                managed.pointer_mtime_ns = None
        if previous is None:
            with self._lock:
                self._set_status(managed, "error", last_error="switch_failed")
            return
        try:
            with self._lock:
                managed.intentional_stop = False
            self._launch(managed, previous)
        except SupervisorError:
            with self._lock:
                self._set_status(managed, "error", last_error="rollback_failed")

    def reload(self, line: str, config: LoadedConfig | None = None) -> dict[str, Any]:
        """Re-read the line config/pointer from disk and restart the engine."""
        if config is not None:
            self._config = config
        managed = self._lines.get(line)
        if managed is None:
            raise SupervisorError(f"line '{line}' is not managed by the supervisor")
        new_line = self._config.line(line)
        if new_line.mode != "vllm":
            raise SupervisorError(f"line '{line}' is no longer a vllm line")
        with self._op_locks[line]:
            previous = managed.pointer
            previous_file = None
            pointer_file = self._pointer_file(line)
            if pointer_file.exists():
                previous_file = pointer_file.read_text(encoding="utf-8")
            managed.config = new_line
            with self._lock:
                self._terminate(managed)
                managed.intentional_stop = False
            pointer = self._refresh_pointer(managed) or self._initial_pointer(managed)
            if pointer is None:
                self._rollback(managed, previous, previous_file)
                raise SupervisorError(
                    "no checkpoint pointer is available", rolled_back=True, previous=previous
                )
            try:
                self._launch(managed, pointer)
            except SupervisorError as exc:
                self._rollback(managed, previous, previous_file)
                raise SupervisorError(
                    exc.message, rolled_back=True, previous=previous, hint=exc.hint
                ) from exc
            return {
                "ok": True,
                "line": line,
                "model": pointer.model,
                "sha": pointer.sha,
                "ckpt_path": pointer.ckpt_path,
                "pointer_source": pointer.source,
                "rolled_back": False,
            }

    def set_auto_update(self, line: str, enabled: bool) -> dict[str, Any]:
        managed = self._lines.get(line)
        if managed is None:
            raise SupervisorError(f"line '{line}' is not managed by the supervisor")
        path = state_mod.auto_update_path(self._config.work_root, line)
        state_mod.atomic_write_json(
            path, {"enabled": bool(enabled), "updated_at": state_mod.utc_now()}
        )
        with self._lock:
            managed.auto_update = bool(enabled)
            self._persist(managed)
        return {"ok": True, "line": line, "auto_update": bool(enabled)}

    def status_document(self) -> dict[str, Any]:
        return {"ok": True, "lines": self.snapshot()}


# ------------------------------------------------------------- control plane --


class _ControlHandler(BaseHTTPRequestHandler):
    supervisor: Supervisor

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        LOGGER.debug("control: " + format, *args)

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if self.path.split("?")[0] != "/status":
            self._send(404, {"ok": False, "error": {"code": "not_found"}})
            return
        self._send(200, self.supervisor.status_document())

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        if self.path.split("?")[0] != "/control/shutdown":
            self._send(404, {"ok": False, "error": {"code": "not_found"}})
            return
        body = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        del body
        self._send(200, {"ok": True})
        threading.Thread(target=self.supervisor.request_shutdown, daemon=True).start()


class ControlServer:
    """Loopback-only control HTTP server (no auth; never expose it)."""

    def __init__(self, supervisor: Supervisor, *, port: int, host: str = "127.0.0.1") -> None:
        self._supervisor = supervisor
        handler = type("_BoundControlHandler", (_ControlHandler,), {"supervisor": supervisor})
        self._httpd = ThreadingHTTPServer((host, port), handler)
        self._httpd.daemon_threads = True
        self._thread: threading.Thread | None = None
        self.port = port

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="distill-control", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        with contextlib.suppress(Exception):
            self._httpd.shutdown()
        with contextlib.suppress(Exception):
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
