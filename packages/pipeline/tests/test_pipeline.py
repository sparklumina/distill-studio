"""Smoke tests for the pipeline package."""

from distill_studio_pipeline import STAGE_IDS, __version__, stage_ids


def test_version_is_semver() -> None:
    parts = __version__.split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_stage_order_starts_with_ingest_and_ends_with_report() -> None:
    ids = stage_ids()
    assert ids == STAGE_IDS
    assert ids[0] == "ingest"
    assert ids[-1] == "report"
    assert len(set(ids)) == len(ids)
