"""Evaluate a transformers checkpoint in-process (``eval.target: local``).

The target prefers this run's checkpoint (``<work_root>/runs/<run_id>/ckpt``)
when it is a real checkpoint and falls back to ``training.base_model``, resolved
exactly like the train stage does. The tokenizer comes from the checkpoint
directory (train_sft saves it there) and falls back to the base model.

``torch`` and ``transformers`` are optional: when they are absent the stage
reports ``target_unavailable`` (exit 4) with the install hint instead of a raw
``ImportError``. Loading and generation failures are converted into structured
``PipelineError``/``ProviderError`` values, never tracebacks.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...errors import PipelineError
from ...providers import ProviderError
from ...util import redact_secrets

REQUIRED = ("torch", "transformers")
INSTALL_HINT = (
    "Install the training extra with `pip install 'distill-studio-pipeline[train]'`, "
    "or use eval.target: line for a checkpoint the inference gateway serves."
)
WEIGHT_SUFFIXES = (".safetensors", ".bin", ".pt", ".pth")
WEIGHT_INDEXES = ("model.safetensors.index.json", "pytorch_model.bin.index.json")


def missing_dependencies() -> list[str]:
    """Required imports absent from the current interpreter."""
    return [name for name in REQUIRED if importlib.util.find_spec(name) is None]


def is_usable_checkpoint(path: Path) -> bool:
    """A directory counts as a checkpoint with ``config.json`` and weight files."""
    path = Path(path)
    if not path.is_dir() or not (path / "config.json").is_file():
        return False
    if any((path / name).is_file() for name in WEIGHT_INDEXES):
        return True
    try:
        return any(
            child.is_file() and child.suffix in WEIGHT_SUFFIXES for child in path.iterdir()
        )
    except OSError:
        return False


def has_tokenizer(path: Path) -> bool:
    """Whether *path* looks like a saved tokenizer directory."""
    return any(
        (Path(path) / name).is_file()
        for name in ("tokenizer.json", "tokenizer_config.json", "vocab.json")
    )


@dataclass(frozen=True)
class LocalModel:
    """Where the local target loads weights and tokenizer from."""

    model_dir: Path
    tokenizer_dir: Path
    label: str


def resolve_local_model(
    base_model: str,
    work_root: Path,
    run_id: str,
) -> LocalModel:
    """Pick the checkpoint this run evaluated, or ``training.base_model``."""
    if base_model in {"", "mock-base"}:
        raise PipelineError(
            "target_unavailable",
            (
                "eval.target: local needs real weights, but the training base model "
                "resolves to the mock placeholder (mock-base)."
            ),
            hint=(
                "Set training.base_model (or training.preset with models_dir) to a "
                "transformers checkpoint, or use eval.target: line."
            ),
            exit_code=2,
            field_path="training.base_model",
        )
    run_ckpt = Path(work_root) / "runs" / run_id / "ckpt"
    if is_usable_checkpoint(run_ckpt):
        tokenizer_dir = run_ckpt if has_tokenizer(run_ckpt) else Path(base_model)
        return LocalModel(model_dir=run_ckpt, tokenizer_dir=tokenizer_dir, label=run_id)
    base = Path(base_model)
    if not is_usable_checkpoint(base):
        raise PipelineError(
            "target_unavailable",
            (
                f"eval.target: local found no usable checkpoint: this run has no "
                f"{run_ckpt} and training.base_model is not a checkpoint ({base_model})."
            ),
            hint=(
                "Train the run with a real adapter, or point training.base_model at a "
                "transformers checkpoint directory."
            ),
            exit_code=2,
            field_path="training.base_model",
        )
    return LocalModel(model_dir=base, tokenizer_dir=base, label=base.name or base_model)


def _device(torch: Any) -> str:
    try:
        if torch.cuda.is_available():
            return "cuda"
        backends = getattr(torch.backends, "mps", None)
        if backends is not None and backends.is_available():
            return "mps"
    except Exception:  # pragma: no cover - defensive: a broken runtime falls back to cpu
        return "cpu"
    return "cpu"


def render_prompt(tokenizer: Any, messages: list[dict[str, str]]) -> str:
    """Apply the tokenizer chat template, or join the messages as text."""
    template = getattr(tokenizer, "apply_chat_template", None)
    if callable(template):
        try:
            return str(template(messages, tokenize=False, add_generation_prompt=True))
        except (ValueError, TypeError):
            pass
    return "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages)


@dataclass
class LocalGenerator:
    """A loaded model plus the tokenizer, ready for greedy generation."""

    tokenizer: Any
    model: Any
    device: str
    torch: Any

    def generate(
        self, messages: list[dict[str, str]], *, temperature: float, max_tokens: int
    ) -> str:
        prompt = render_prompt(self.tokenizer, messages)
        encoded = self.tokenizer(prompt, return_tensors="pt")
        encoded = {
            key: (value.to(self.device) if hasattr(value, "to") else value)
            for key, value in encoded.items()
        }
        do_sample = float(temperature) > 0
        kwargs: dict[str, Any] = {
            "max_new_tokens": int(max_tokens),
            "do_sample": do_sample,
        }
        if do_sample:
            kwargs["temperature"] = float(temperature)
        started_shape = encoded["input_ids"].shape
        prompt_tokens = int(started_shape[-1]) if started_shape else 0
        with self.torch.no_grad():
            output = self.model.generate(**encoded, **kwargs)
        sequence = output[0]
        if hasattr(sequence, "tolist"):
            sequence = sequence.tolist()
        generated = sequence[prompt_tokens:]
        return str(self.tokenizer.decode(generated, skip_special_tokens=True)).strip()


def load_generator(model_dir: Path, tokenizer_dir: Path) -> LocalGenerator:
    """Load ``transformers`` weights and the tokenizer from disk.

    Any failure is wrapped in a structured ``PipelineError`` so the stage never
    surfaces a stack trace to the user.
    """
    missing = missing_dependencies()
    if missing:
        raise PipelineError(
            "target_unavailable",
            "eval.target: local needs " + ", ".join(missing) + ".",
            hint=INSTALL_HINT,
            exit_code=4,
            field_path="eval.target",
        )
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except Exception as exc:  # pragma: no cover - import machinery failures
        raise PipelineError(
            "target_unavailable",
            f"eval.target: local could not import transformers: {redact_secrets(str(exc))}",
            hint=INSTALL_HINT,
            exit_code=4,
            field_path="eval.target",
        ) from exc
    device = _device(torch)
    try:
        tokenizer = AutoTokenizer.from_pretrained(str(tokenizer_dir))
        model = AutoModelForCausalLM.from_pretrained(str(model_dir))
        model.to(device)
        model.eval()
    except Exception as exc:
        raise load_error(exc, model_dir, tokenizer_dir) from exc
    return LocalGenerator(tokenizer=tokenizer, model=model, device=device, torch=torch)


def load_error(exc: Exception, model_dir: Path, tokenizer_dir: Path) -> PipelineError:
    """Wrap one load failure so the stage reports a structured error."""
    return PipelineError(
        "local_model_failed",
        f"eval.target: local could not load {model_dir}: {redact_secrets(str(exc))}",
        hint=(
            "Check that the checkpoint has config.json and weight files, and that "
            "training.base_model points at its directory."
        ),
        exit_code=1,
        field_path="training.base_model",
        data={"model_dir": str(model_dir), "tokenizer_dir": str(tokenizer_dir)},
    )


def generation_error(exc: Exception) -> ProviderError:
    """Wrap one generation failure so the eval stage records a failed question."""
    return ProviderError(
        "generation",
        f"Local generation failed: {redact_secrets(str(exc))}",
        hint="Check that the checkpoint matches its tokenizer and fits available memory.",
        provider="local",
    )
