"""Smoke tests for the server package."""

from distill_studio_server import __version__, health


def test_version_is_semver() -> None:
    parts = __version__.split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_health_reports_the_package_version() -> None:
    payload = health()
    assert payload["status"] == "ok"
    assert payload["version"] == __version__
