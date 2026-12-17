"""Checkpoint discovery and identity shared by the gateway and the studio API.

Both the inference gateway and the studio-facing proxy must agree on what a
candidate is, where its files live and what its identity is. Keeping the rules
in one place is what makes ``is_current`` trustworthy: the sha reported by the
gateway (``checkpoint_fingerprint`` over the directory it actually serves) is
exactly the sha the candidates listing computes for the same directory.

A checkpoint directory is *available* when it holds ``config.json`` and at least
one weight file. A run directory may keep those files directly (``<run>``) or
in a nested ``<run>/ckpt``; both layouts resolve through :func:`candidate_dir`.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

WEIGHT_SUFFIXES = (".safetensors", ".bin", ".pt", ".pth", ".gguf", ".onnx")
WEIGHT_NAMES = ("model.safetensors.index.json", "pytorch_model.bin.index.json")
_TEMP_FRAGMENTS = (".tmp", ".part")


def iter_visible_files(root: Path) -> list[Path]:
    """Every non-hidden file under ``root`` in deterministic order."""
    files: list[Path] = []
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            files.append(Path(current) / name)
    return files


def checkpoint_fingerprint(ckpt: Path) -> str:
    """Deterministic identity for a checkpoint directory.

    Algorithm: sha256 over the sorted ``relative/path`` and byte size of every
    visible file, plus the bytes of ``config.json`` when present. It is stable
    across moves and ignores timestamps and hidden files. An accompanying
    ``sha.txt`` is informational only and never overrides this value.
    """
    ckpt = Path(ckpt)
    digest = hashlib.sha256()
    for file in iter_visible_files(ckpt):
        relative = file.relative_to(ckpt).as_posix()
        try:
            size = file.stat().st_size
        except OSError:
            size = 0
        digest.update(f"{relative}\0{size}\n".encode())
        if relative == "config.json":
            try:
                digest.update(file.read_bytes())
            except OSError:
                pass
    return digest.hexdigest()


def is_available_ckpt(path: Path) -> bool:
    """A checkpoint is available when it has ``config.json`` and weight files."""
    path = Path(path)
    if not path.is_dir() or not (path / "config.json").is_file():
        return False
    for name in WEIGHT_NAMES:
        if (path / name).is_file():
            return True
    try:
        for child in path.iterdir():
            if child.is_file() and child.suffix in WEIGHT_SUFFIXES:
                return True
    except OSError:
        return False
    return False


def looks_temporary(name: str) -> bool:
    """Directories the gateway refuses to treat as candidates."""
    if name.startswith("."):
        return True
    if any(fragment in name for fragment in _TEMP_FRAGMENTS):
        return True
    return name.startswith("tmp-") or name.endswith("-tmp")


def candidate_dir(subdir: Path) -> Path:
    """The directory that actually holds a run's checkpoint files.

    ``<run>/ckpt`` wins when it is available; otherwise the run directory
    itself is used so callers can still report why it is incomplete.
    """
    nested = subdir / "ckpt"
    if nested.is_dir() and is_available_ckpt(nested):
        return nested
    return subdir


__all__ = [
    "WEIGHT_NAMES",
    "WEIGHT_SUFFIXES",
    "candidate_dir",
    "checkpoint_fingerprint",
    "is_available_ckpt",
    "iter_visible_files",
    "looks_temporary",
]
