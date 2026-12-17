"""Default training scripts: dry runs, exit codes and adapter round trips."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import TOY_CONFIG, TOY_PACK

from distill_studio_pipeline.adapters.train import TrainContext, sft
from distill_studio_pipeline.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "presets" / "scripts"


def run_script(name: str, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["DISTILL_STUDIO_PYTHON"] = sys.executable
    return subprocess.run(
        ["bash", str(SCRIPTS / name), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def write_dataset(root: Path, rows: int = 2) -> Path:
    path = root / "dataset.jsonl"
    lines = [
        json.dumps(
            {
                "messages": [
                    {"role": "user", "content": f"question {index}"},
                    {"role": "assistant", "content": f"answer {index}"},
                ]
            }
        )
        for index in range(rows)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_train_sft_dry_run_writes_nothing_and_reports_estimates(tmp_path: Path) -> None:
    dataset = write_dataset(tmp_path)
    (tmp_path / "manifest.json").write_text(
        json.dumps({"sample_count": 2, "name": "toy"}), encoding="utf-8"
    )
    result = run_script(
        "train_sft.sh",
        [
            "--dry-run",
            "--json",
            "--dataset",
            str(dataset),
            "--manifest",
            str(tmp_path / "manifest.json"),
            "--base-model",
            "mock",
            "--out",
            str(tmp_path / "out" / "ckpt"),
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["dry_run"] is True
    assert payload["estimate"]["samples"] == 2
    assert payload["estimate"]["steps"] >= 1
    assert payload["estimate"]["train_tokens"] == 2 * payload["estimate"]["max_len"]
    assert payload["estimate"]["est_vram_gb"] > 0
    assert not (tmp_path / "out").exists()


def test_train_sft_dry_run_reads_params_file(tmp_path: Path) -> None:
    dataset = write_dataset(tmp_path, rows=10)
    params = tmp_path / "params.json"
    params.write_text(
        json.dumps({"epochs": 2, "global_batch": 5, "micro_batch": 1, "max_len": 32}),
        encoding="utf-8",
    )
    result = run_script(
        "train_sft.sh",
        [
            "--dry-run",
            "--json",
            "--dataset",
            str(dataset),
            "--base-model",
            "mock",
            "--params",
            str(params),
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    estimate = json.loads(result.stdout)["estimate"]
    assert estimate["steps"] == 4
    assert estimate["max_len"] == 32


def test_train_sft_print_schema_is_stable() -> None:
    command = [
        sys.executable,
        "-m",
        "distill_studio_pipeline.scripts.train_sft",
        "--print-schema",
    ]
    first = subprocess.run(command, capture_output=True, text=True, check=True)
    second = subprocess.run(command, capture_output=True, text=True, check=True)
    assert first.stdout == second.stdout
    payload = json.loads(first.stdout)
    assert sorted(payload) == ["$schema", "TrainContext", "TrainResult"]
    assert "manifest_path" in payload["TrainContext"]["required"]


def test_train_sft_without_dependencies_exits_4(tmp_path: Path) -> None:
    if not sft.missing_dependencies():
        pytest.skip("the optional training dependencies are installed here")
    dataset = write_dataset(tmp_path)
    result = run_script(
        "train_sft.sh",
        [
            "--dataset",
            str(dataset),
            "--base-model",
            "mock",
            "--out",
            str(tmp_path / "ckpt"),
        ],
        tmp_path,
    )
    assert result.returncode == 4
    assert "distill-studio-pipeline[train]" in result.stderr
    assert not (tmp_path / "ckpt").exists()


def test_sft_adapter_estimate_needs_no_training_stack(tmp_path: Path) -> None:
    dataset = write_dataset(tmp_path)
    context = TrainContext(
        run_id="estimate-only",
        dataset_path=str(dataset),
        manifest_path=str(tmp_path / "manifest.json"),
        base_model="mock",
        out_dir=str(tmp_path / "ckpt"),
        metrics_path=str(tmp_path / "ckpt" / "metrics.json"),
        log_path=str(tmp_path / "train.log"),
        params_path=str(tmp_path / "params.json"),
        params={"epochs": 2, "global_batch": 1, "max_len": 8},
        sample_count=2,
    )
    estimate = sft.estimate(context)
    assert estimate["samples"] == 2
    assert estimate["steps"] == 4
    assert not (tmp_path / "ckpt").exists()


def test_train_mock_standalone_writes_the_documented_files(tmp_path: Path) -> None:
    dataset = write_dataset(tmp_path, rows=3)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sample_count": 3}), encoding="utf-8")
    result = run_script(
        "train_mock.sh",
        [
            "--dataset",
            str(dataset),
            "--dataset",
            str(dataset),
            "--manifest",
            str(manifest),
            "--base-model",
            "mock",
            "--out",
            str(tmp_path / "ckpt"),
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    ckpt = tmp_path / "ckpt"
    for name in ("config.json", "metrics.json", "train_result.json"):
        assert (ckpt / name).is_file(), name
    metrics = json.loads((ckpt / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["status"] == "ok"
    assert metrics["adapter"] == "mock"
    assert metrics["steps"] >= 1
    result_payload = json.loads((ckpt / "train_result.json").read_text(encoding="utf-8"))
    assert result_payload["status"] == "ok"
    assert result_payload["ckpt_dir"] == str(ckpt)


def test_train_mock_dry_run_writes_nothing(tmp_path: Path) -> None:
    dataset = write_dataset(tmp_path)
    result = run_script(
        "train_mock.sh",
        ["--dry-run", "--json", "--dataset", str(dataset), "--out", str(tmp_path / "ckpt")],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["dry_run"] is True
    assert payload["adapter"] == "mock"
    assert not (tmp_path / "ckpt").exists()


def test_train_mock_runs_through_the_command_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = json.dumps(["bash", str(SCRIPTS / "train_mock.sh")])
    text = TOY_CONFIG.format(domain_pack=TOY_PACK).replace(
        "training:\n  adapter: mock\n",
        f"training:\n  adapter: command\n  command: {command}\n",
    )
    (tmp_path / "distill.yaml").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISTILL_STUDIO_PYTHON", sys.executable)

    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    code = main(["run", "--run-id", "command-script", "--to", "train", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0, payload
    run_dir = tmp_path / "work" / "runs" / "command-script"
    assert (run_dir / "metrics.json").is_file()
    assert (run_dir / "ckpt" / "train_result.json").is_file()
    train_stage = next(
        stage for stage in payload["data"]["stages"] if stage["id"] == "train"
    )
    assert train_stage["status"] == "succeeded"
    assert (tmp_path / "work" / "runs" / "command-script" / "logs" / "train.log").is_file()


class _FakeCuda:
    def __init__(self, available: bool) -> None:
        self._available = available
        self._initialized = False

    def is_available(self) -> bool:
        return self._available

    def is_initialized(self) -> bool:
        return self._initialized

    def max_memory_allocated(self) -> int:
        return 2_500_000_000


class _FakeMps:
    def __init__(self, available: bool) -> None:
        self._available = available

    def is_available(self) -> bool:
        return self._available

    def is_built(self) -> bool:
        return self._available


def _fake_torch(*, cuda: bool, mps: bool | None) -> object:
    from types import SimpleNamespace

    backends = SimpleNamespace()
    if mps is not None:
        backends.mps = _FakeMps(mps)
    return SimpleNamespace(cuda=_FakeCuda(cuda), backends=backends)


def test_training_device_prefers_cuda_then_mps_then_cpu() -> None:
    from distill_studio_pipeline.scripts.train_sft import _training_device

    assert _training_device(_fake_torch(cuda=True, mps=True)) == "cuda"
    assert _training_device(_fake_torch(cuda=False, mps=True)) == "mps"
    assert _training_device(_fake_torch(cuda=False, mps=False)) == "cpu"
    assert _training_device(_fake_torch(cuda=False, mps=None)) == "cpu"


def test_peak_memory_is_best_effort_and_never_raises() -> None:
    from distill_studio_pipeline.scripts.train_sft import _peak_memory_gb

    assert _peak_memory_gb(_fake_torch(cuda=False, mps=True), "mps") == 0.0
    assert _peak_memory_gb(_fake_torch(cuda=False, mps=False), "cpu") == 0.0

    class _Exploding:
        @property
        def cuda(self) -> object:
            raise RuntimeError("no cuda here")

    assert _peak_memory_gb(_Exploding(), "cuda") == 0.0


def test_sft_run_writes_metrics_to_the_run_directory(tmp_path: Path) -> None:
    from distill_studio_pipeline.scripts import common

    out_dir = tmp_path / "ckpt"
    run_dir = tmp_path / "run"
    out_dir.mkdir()
    run_dir.mkdir()
    metrics_path = run_dir / "metrics.json"
    common.write_metrics({"status": "ok", "device": "mps"}, out_dir, extra=str(metrics_path))

    assert json.loads(metrics_path.read_text(encoding="utf-8"))["device"] == "mps"
    assert (out_dir / "metrics.json").is_file()


class _FakeTokenizer:
    """Minimal tokenizer: every text becomes three token ids."""

    pad_token = "[PAD]"
    eos_token = "</s>"

    def __call__(
        self,
        _text: str,
        *,
        truncation: bool = True,
        max_length: int = 1024,
        add_special_tokens: bool = True,
    ) -> dict[str, list[int]]:
        del truncation, max_length, add_special_tokens
        return {"input_ids": [1, 2, 3]}

    def save_pretrained(self, directory: str) -> None:
        Path(directory, "tokenizer_config.json").write_text("{}", encoding="utf-8")


class _FakeState:
    def __init__(self) -> None:
        self.global_step = 2
        self.log_history: list[dict[str, object]] = []


class _FakeTrainer:
    """Prints the way transformers does: per-step dict and a summary line."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        del args, kwargs
        self.state = _FakeState()

    def train(self) -> None:
        print("{'loss': 1.5, 'learning_rate': 2e-05, 'epoch': 0.5}")
        print("train_runtime: 0.42, train_samples_per_second: 4.7")
        self.state.log_history.extend(
            [
                {"loss": 1.5, "step": 1},
                {"train_runtime": 0.42},
                {"loss": 0.5, "step": 2},
            ]
        )

    def save_model(self, directory: str) -> None:
        Path(directory).mkdir(parents=True, exist_ok=True)
        Path(directory, "model.safetensors").write_text("weights", encoding="utf-8")


def _fake_training_modules(*, lora: bool) -> dict[str, object]:
    """Fake ``torch``, ``transformers`` and (optionally) ``peft`` modules."""
    from types import ModuleType, SimpleNamespace

    torch = ModuleType("torch")
    torch.manual_seed = lambda _seed: None  # type: ignore[attr-defined]
    torch.cuda = SimpleNamespace(  # type: ignore[attr-defined]
        is_available=lambda: False, is_initialized=lambda: False
    )
    torch.backends = SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False))  # type: ignore[attr-defined]
    torch.utils = SimpleNamespace(data=SimpleNamespace(Dataset=object))  # type: ignore[attr-defined]

    transformers = ModuleType("transformers")
    transformers.AutoTokenizer = SimpleNamespace(  # type: ignore[attr-defined]
        from_pretrained=lambda _path, **_kwargs: _FakeTokenizer()
    )
    transformers.AutoModelForCausalLM = SimpleNamespace(  # type: ignore[attr-defined]
        from_pretrained=lambda _path: SimpleNamespace(
            resize_token_embeddings=lambda _size: None
        )
    )
    transformers.DataCollatorForLanguageModeling = lambda **_kwargs: object()  # type: ignore[attr-defined]
    transformers.Trainer = _FakeTrainer  # type: ignore[attr-defined]
    transformers.TrainingArguments = lambda **kwargs: kwargs  # type: ignore[attr-defined]

    modules: dict[str, object] = {"torch": torch, "transformers": transformers}
    if lora:
        class _LoraModel:
            def print_trainable_parameters(self) -> None:
                print("trainable params: 1,048,576 || all params: 2,000,000 || 52.4%")

        peft = ModuleType("peft")
        peft.LoraConfig = lambda **kwargs: kwargs  # type: ignore[attr-defined]
        peft.get_peft_model = lambda _model, _config: _LoraModel()  # type: ignore[attr-defined]
        modules["peft"] = peft
    return modules


def _sft_context(tmp_path: Path, *, params: dict[str, object]) -> TrainContext:
    dataset = write_dataset(tmp_path, rows=2)
    out_dir = tmp_path / "ckpt"
    return TrainContext(
        run_id="stdout-purity",
        dataset_path=str(dataset),
        manifest_path=str(tmp_path / "manifest.json"),
        base_model="mock-base",
        out_dir=str(out_dir),
        metrics_path=str(out_dir / "metrics.json"),
        log_path=str(tmp_path / "train.log"),
        params_path=str(tmp_path / "params.json"),
        params=params,
        sample_count=2,
    )


def test_sft_run_keeps_trainer_output_off_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from distill_studio_pipeline.scripts import train_sft

    modules = _fake_training_modules(lora=False)
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(train_sft, "missing_dependencies", lambda: [])
    context = _sft_context(tmp_path, params={"epochs": 1, "global_batch": 1, "max_len": 16})

    result = train_sft.run_from_context(context)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "train_runtime" in captured.err
    assert result.status == "ok"
    assert result.metrics["steps"] == 2
    assert result.metrics["loss"] == [1.5, 0.5]
    assert result.metrics["final_loss"] == 0.5
    log_text = Path(context.log_path).read_text(encoding="utf-8")
    assert "[sft] adapter=sft" in log_text
    assert "steps=2" in log_text
    assert json.loads(Path(context.metrics_path).read_text(encoding="utf-8"))["status"] == "ok"


def test_sft_lora_keeps_trainable_parameter_report_off_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from distill_studio_pipeline.scripts import train_sft

    modules = _fake_training_modules(lora=True)
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(train_sft, "missing_dependencies", lambda: [])
    monkeypatch.setattr(train_sft, "missing_optional", lambda: [])
    context = _sft_context(
        tmp_path,
        params={"epochs": 1, "global_batch": 1, "max_len": 16, "lora": True},
    )

    result = train_sft.run_from_context(context)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "trainable params" in captured.err
    assert result.metrics["lora"] is True
    assert result.metrics["status"] == "ok"
