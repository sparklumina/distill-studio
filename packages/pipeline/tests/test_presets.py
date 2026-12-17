"""The bundled model preset catalogue is complete and consistent."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]

PRESET_IDS = [
    "qwen3.5-0.8b",
    "qwen3-0.6b",
    "qwen3-1.7b",
    "qwen3.5-2b",
    "qwen3.5-4b",
    "minicpm5-1b",
    "lfm2.5-1.2b-instruct",
    "lfm2-700m",
]

RECIPES = {
    "qwen3.5-0.8b": (10, 2.0e-5, 5.0e-6, 20, 32, 8, 1024, False),
    "qwen3-0.6b": (10, 2.0e-5, 5.0e-6, 20, 32, 8, 1024, False),
    "qwen3-1.7b": (3, 1.0e-5, 2.0e-6, 20, 32, 8, 2048, False),
    "qwen3.5-2b": (5, 1.0e-5, 2.0e-6, 20, 32, 8, 2048, False),
    "qwen3.5-4b": (2, 1.0e-5, 2.0e-6, 20, 32, 8, 4096, False),
    "minicpm5-1b": (4, 1.0e-5, 2.0e-6, 20, 32, 8, 1024, False),
    "lfm2.5-1.2b-instruct": (4, 1.0e-5, 2.0e-6, 20, 32, 8, 1024, False),
    "lfm2-700m": (10, 2.0e-5, 5.0e-6, 20, 32, 8, 1024, False),
}

LICENSES = {
    "qwen3.5-0.8b": ("apache-2.0", "Apache-2.0", None),
    "qwen3-0.6b": ("apache-2.0", "Apache-2.0", None),
    "qwen3-1.7b": ("apache-2.0", "Apache-2.0", None),
    "qwen3.5-2b": ("apache-2.0", "Apache-2.0", None),
    "qwen3.5-4b": ("apache-2.0", "Apache-2.0", None),
    "minicpm5-1b": ("apache-2.0", "Apache-2.0", None),
    "lfm2.5-1.2b-instruct": ("other", "LFM Open License v1.0", "lfm1.0"),
    "lfm2-700m": ("other", "LFM Open License v1.0", "lfm1.0"),
}


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_catalogue_has_exactly_the_eight_presets_in_order() -> None:
    document = _load(REPO_ROOT / "presets" / "models.yaml")

    assert document["version"] == 1
    assert [preset["id"] for preset in document["presets"]] == PRESET_IDS


def test_every_preset_has_the_documented_fields_and_recipe() -> None:
    document = _load(REPO_ROOT / "presets" / "models.yaml")

    for preset in document["presets"]:
        for field in (
            "id",
            "display_name",
            "family",
            "params_b",
            "hf_repo",
            "modelscope_repo",
            "license",
            "license_verified",
            "license_display",
            "recommended_for",
            "default_recipe",
            "chat_template",
            "notes",
            "download",
        ):
            assert field in preset, (preset["id"], field)

        recipe = preset["default_recipe"]
        values = (
            recipe["epochs"],
            recipe["lr"],
            recipe["min_lr"],
            recipe["warmup_steps"],
            recipe["global_batch"],
            recipe["micro_batch"],
            recipe["max_len"],
            recipe["full_length_mode"],
        )
        assert values == RECIPES[preset["id"]], preset["id"]

        assert preset["hf_repo"].count("/") == 1
        assert preset["modelscope_repo"] == preset["hf_repo"]
        license_value, license_display, license_name = LICENSES[preset["id"]]
        assert preset["license"] == license_value, preset["id"]
        assert preset["license_display"] == license_display, preset["id"]
        assert preset["license_verified"] is True, preset["id"]
        assert preset["license"] in {"apache-2.0", "other"}, preset["id"]
        if license_name is None:
            assert "license_name" not in preset, preset["id"]
        else:
            assert preset["license_name"] == license_name, preset["id"]
            assert "LICENSE" in preset["notes"], preset["id"]
        assert preset["recommended_for"].strip()

        download = preset["download"]
        for key in ("hf_cli", "modelscope_cli", "mirror"):
            assert "{models_dir}" in download[key]
            assert "{preset_id}" in download[key]


def test_catalogue_header_records_the_license_verification() -> None:
    text = (REPO_ROOT / "presets" / "models.yaml").read_text(encoding="utf-8")

    assert "verified 2026-12-17 against the public model cards" in text
    assert "left as `unknown`" not in text
    for preset in _load(REPO_ROOT / "presets" / "models.yaml")["presets"]:
        assert preset["license"] != "unknown", preset["id"]


def test_recipe_values_are_numeric_and_positive() -> None:
    document = _load(REPO_ROOT / "presets" / "models.yaml")

    for preset in document["presets"]:
        recipe = preset["default_recipe"]
        assert recipe["epochs"] >= 1
        assert recipe["lr"] > 0
        assert 0 <= recipe["min_lr"] < recipe["lr"]
        assert recipe["warmup_steps"] >= 0
        assert recipe["global_batch"] >= recipe["micro_batch"] >= 1
        assert recipe["max_len"] >= 128
        assert recipe["full_length_mode"] is False


def test_package_copies_are_byte_identical_to_the_root_catalogue() -> None:
    root = (REPO_ROOT / "presets" / "models.yaml").read_bytes()

    pipeline_copy = (
        REPO_ROOT
        / "packages"
        / "pipeline"
        / "src"
        / "distill_studio_pipeline"
        / "data"
        / "models.yaml"
    )
    cli_copy = REPO_ROOT / "packages" / "cli" / "presets" / "models.yaml"

    assert pipeline_copy.read_bytes() == root
    assert cli_copy.read_bytes() == root


def test_python_loader_matches_the_root_catalogue() -> None:
    from distill_studio_pipeline.config.presets import load_presets, preset_ids

    presets = load_presets()

    assert preset_ids() == PRESET_IDS
    assert [preset["id"] for preset in presets] == PRESET_IDS
