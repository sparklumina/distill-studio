"""Seals: an append-only record of every artifact this pipeline produced.

A seal is keyed by ``(artifact_path, sha256)``: re-running a stage may replace
the artifact row, but an identical seal is ignored, so the seal count only grows
when the bytes change.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .util import utc_now


def seal(
    conn: sqlite3.Connection,
    run_id: str | None,
    stage_id: str | None,
    artifact_path: str,
    sha256: str,
    *,
    created_at: str | None = None,
) -> bool:
    """Insert one seal; return True when a new row was written."""
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO seals (run_id, stage_id, artifact_path, sha256, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (run_id, stage_id, artifact_path, sha256, created_at or utc_now()),
    )
    return cursor.rowcount > 0


def seal_artifacts(
    conn: sqlite3.Connection,
    run_id: str | None,
    stage_id: str | None,
    artifacts: list[dict[str, Any]],
) -> int:
    """Seal every artifact record and return the number of new seals."""
    inserted = 0
    for artifact in artifacts:
        if seal(conn, run_id, stage_id, artifact["path"], artifact["sha256"]):
            inserted += 1
    return inserted


def list_seals(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT * FROM seals ORDER BY id"))
