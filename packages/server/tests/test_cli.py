"""The console entry point: argument parsing and gateway forwarding."""

from __future__ import annotations

import pytest

from distill_studio_server import __version__, cli


def test_version_and_help_exit_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as version_exit:
        cli.main(["--version"])
    assert version_exit.value.code == 0
    assert __version__ in capsys.readouterr().out
    with pytest.raises(SystemExit) as help_exit:
        cli.main(["--help"])
    assert help_exit.value.code == 0
    assert "serve" in capsys.readouterr().out


def test_a_command_is_required() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main([])
    assert excinfo.value.code == 2


def test_gateway_reports_a_missing_component(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda _name: None)
    assert cli.main(["gateway", "--port", "8440"]) == cli.MISSING_GATEWAY_EXIT
    assert "not installed" in capsys.readouterr().err


def test_gateway_forwards_to_the_module(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    def _run(name: str, *, run_name: str, alter_sys: bool) -> None:
        seen.update({"name": name, "run_name": run_name, "argv": list(cli.sys.argv)})
        raise SystemExit(0)

    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda _name: object())
    monkeypatch.setattr(cli.runpy, "run_module", _run)
    assert cli.main(["gateway", "--port", "9000"]) == 0
    assert seen["name"] == cli.GATEWAY_MODULE
    assert seen["run_name"] == "__main__"
    assert seen["argv"] == ["distill-studio-server gateway", "--port", "9000"]
