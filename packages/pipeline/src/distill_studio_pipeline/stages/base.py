"""Stage plumbing: one context object, one result shape, one log per stage."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config.models import Config
from ..domain_pack import DomainPack, load_domain_pack
from ..util import resolve_under


@dataclass
class StageResult:
    """What a stage produced: a data payload and the files it wrote."""

    data: dict[str, Any] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class StageContext:
    """Everything one stage needs, plus a shared state bag across stages."""

    config: Config
    config_dir: Path
    work_root: Path
    run_id: str
    state: dict[str, Any] = field(default_factory=dict)
    adapter: str | None = None
    preset: str | None = None
    data_version: str | None = None
    params: dict[str, Any] = field(default_factory=dict)

    # -- paths ----------------------------------------------------------
    @property
    def logs_dir(self) -> Path:
        return self.work_root / "runs" / self.run_id / "logs"

    def log_path(self, stage_id: str) -> Path:
        return self.logs_dir / f"{stage_id}.log"

    def run_dir(self) -> Path:
        return self.work_root / "runs" / self.run_id

    def workspace(self, kind: str, key: str | None = None) -> Path:
        return self.work_root / kind / (key or self.run_id)

    # -- domain pack ----------------------------------------------------
    def pack(self) -> DomainPack:
        cached = self.state.get("_pack")
        if isinstance(cached, DomainPack):
            return cached
        root = resolve_under(
            self.config_dir, self.config.paths.domain_pack, field="paths.domain_pack"
        )
        pack = load_domain_pack(root)
        self.state["_pack"] = pack
        return pack

    # -- logging --------------------------------------------------------
    def log(self, stage_id: str, message: str) -> None:
        path = self.log_path(stage_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(message.rstrip("\n") + "\n")
