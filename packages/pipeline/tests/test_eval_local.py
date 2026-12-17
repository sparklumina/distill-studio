"""In-process transformers evaluation (``eval.target: local``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import TOY_PACK

from distill_studio_pipeline.adapters.eval import local as local_target
from distill_studio_pipeline.cli import main

GENERATED = json.dumps({"intent": "chitchat", "slots": {}})


class FakeTokenizer:
    """Minimal tokenizer: records the prompt, decodes a fixed answer."""

    def __init__(self, answer: str = GENERATED) -> None:
        self.answer = answer
        self.prompts: list[str] = []
        self.decoded: list[Any] = []

    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: bool, add_generation_prompt: bool
    ) -> str:
        assert tokenize is False
        assert add_generation_prompt is True
        return "\n".join(f"{m['role']}: {m['content']}" for m in messages) + "\nassistant:"

    def __call__(self, text: str, return_tensors: str) -> dict[str, Any]:
        self.prompts.append(text)
        return {
            "input_ids": _FakeTensor([[1, 2, 3]]),
            "attention_mask": _FakeTensor([[1, 1, 1]]),
        }

    def decode(self, ids: Any, *, skip_special_tokens: bool) -> str:
        self.decoded.append(ids)
        return self.answer


class _FakeTensor:
    """Enough of a tensor for ``generate`` and slicing."""

    def __init__(self, values: list[list[int]]) -> None:
        self.values = values

    @property
    def shape(self) -> tuple[int, ...]:
        return (len(self.values), len(self.values[0]))

    def to(self, _device: str) -> _FakeTensor:
        return self

    def __getitem__(self, index: Any) -> list[int]:
        return self.values[0]


class FakeModel:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate(self, **kwargs: Any) -> list[Any]:
        self.calls.append(kwargs)
        return [_FakeTensor([[1, 2, 3, 4, 5]])]


class _FakeTorch:
    def no_grad(self) -> Any:
        class _Ctx:
            def __enter__(self) -> None:
                return None

            def __exit__(self, *_exc: Any) -> bool:
                return False

        return _Ctx()


def _make_ckpt(path: Path, *, tokenizer: bool = True) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "config.json").write_text("{}", encoding="utf-8")
    (path / "model.safetensors").write_bytes(b"\x00" * 8)
    if tokenizer:
        (path / "tokenizer.json").write_text("{}", encoding="utf-8")
        (path / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    return path


def _project(tmp_path: Path, *, base_model: str) -> Path:
    text = f"""\
project: local-eval
version: 1
paths:
  work_root: ./work
  domain_pack: {TOY_PACK}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: eval, kind: builtin, judge: rule }}
  - {{ id: gate, kind: builtin, gates: [pass_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.0 }}
training:
  adapter: mock
  preset: qwen3.5-0.8b
  base_model: {base_model}
  params: {{ epochs: 1, global_batch: 8, max_len: 32, seed: 7 }}
eval:
  target: local
  params: {{ temperature: 0.0, max_tokens: 24 }}
inference:
  lines:
    - name: default
      mode: mock
      model_name: toy-model
service: {{ host: 127.0.0.1, port: 8427, static_dir: web/dist }}
"""
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _freeze(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"])
        == 0
    )
    capsys.readouterr()


def _install_fake(
    monkeypatch: pytest.MonkeyPatch, model: FakeModel, tokenizer: FakeTokenizer
) -> list[tuple[Path, Path]]:
    """Replace the transformers loader with an in-memory generator."""
    calls: list[tuple[Path, Path]] = []

    def fake_load(model_dir: Path, tokenizer_dir: Path) -> local_target.LocalGenerator:
        calls.append((Path(model_dir), Path(tokenizer_dir)))
        return local_target.LocalGenerator(
            tokenizer=tokenizer, model=model, device="cpu", torch=_FakeTorch()
        )

    monkeypatch.setattr(local_target, "load_generator", fake_load)
    monkeypatch.setattr(local_target, "missing_dependencies", lambda: [])
    return calls


def _seed_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    run_id: str = "local-run",
    ckpt: Path | None = None,
) -> None:
    """Create the lineage run, then optionally write a real checkpoint inside it."""
    assert main(["run", "--run-id", run_id, "--to", "ingest", "--json"]) == 0
    capsys.readouterr()
    target = tmp_path / "work" / "runs" / run_id
    if ckpt is not None:
        nested = target / "ckpt"
        nested.mkdir(parents=True, exist_ok=True)
        for child in ckpt.iterdir():
            (nested / child.name).write_bytes(child.read_bytes())


def _run_eval(capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = main(["eval", "--run", "local-run", "--json"])
    return code, json.loads(capsys.readouterr().out)


def _stage_error(payload: dict[str, Any]) -> dict[str, Any]:
    """The structured error, whichever envelope slot carries it for this exit code."""
    if payload.get("error"):
        return payload["error"]
    result = payload.get("data", {}).get("result", {})
    errors = result.get("errors") or [result.get("error") or {}]
    return errors[0]


def test_local_uses_the_run_checkpoint_when_it_is_real(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    _project(tmp_path, base_model=str(base))
    model, tokenizer = FakeModel(), FakeTokenizer()
    calls = _install_fake(monkeypatch, model, tokenizer)
    _freeze(capsys)
    _seed_run(tmp_path, capsys, ckpt=_make_ckpt(tmp_path / "trained"))

    code, payload = _run_eval(capsys)

    assert code == 0, payload
    ckpt_dir = (tmp_path / "work" / "runs" / "local-run" / "ckpt").resolve()
    assert calls == [(ckpt_dir, ckpt_dir)]
    summary = json.loads(
        (tmp_path / "work" / "eval" / "local-run" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["target"] == "local"
    assert summary["target_kind"] == "local"
    assert summary["model"] == "local-run"
    assert summary["provider"] == "local"
    assert summary["suites"][0]["total"] == 30
    assert "latency_ms" not in summary
    rows = [
        json.loads(line)
        for line in (tmp_path / "work" / "eval" / "local-run" / "predictions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(rows) == 30
    assert all(row["predicted"] == GENERATED for row in rows)
    assert all(row["meta"]["target"] == "local" for row in rows)
    # The generated text went through the rule judge, so each row has a verdict.
    assert all(row["status"] in {"pass", "fail"} for row in rows)
    assert all(row["reason"] for row in rows)
    # The reference answer is never sent to the model as a prompt.
    assert "assistant: " + GENERATED not in tokenizer.prompts[0]
    generation = model.calls[0]
    assert generation["max_new_tokens"] == 24
    assert generation["do_sample"] is False


def test_local_falls_back_to_the_base_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    _project(tmp_path, base_model=str(base))
    model, tokenizer = FakeModel(), FakeTokenizer()
    calls = _install_fake(monkeypatch, model, tokenizer)
    _freeze(capsys)
    _seed_run(tmp_path, capsys)

    code, payload = _run_eval(capsys)

    assert code == 0, payload
    assert calls == [(base.resolve(), base.resolve())]
    summary = json.loads(
        (tmp_path / "work" / "eval" / "local-run" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["model"] == "base"


def test_local_takes_the_tokenizer_from_the_base_model_when_the_ckpt_lacks_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    _project(tmp_path, base_model=str(base))
    model, tokenizer = FakeModel(), FakeTokenizer()
    calls = _install_fake(monkeypatch, model, tokenizer)
    _freeze(capsys)
    _seed_run(tmp_path, capsys, ckpt=_make_ckpt(tmp_path / "trained", tokenizer=False))

    code, payload = _run_eval(capsys)

    assert code == 0, payload
    ckpt_dir = (tmp_path / "work" / "runs" / "local-run" / "ckpt").resolve()
    assert calls == [(ckpt_dir, base.resolve())]


def test_local_sampling_follows_a_positive_temperature(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    config = _project(tmp_path, base_model=str(base))
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "params: { temperature: 0.0, max_tokens: 24 }",
            "params: { temperature: 0.7, max_tokens: 24 }",
        ),
        encoding="utf-8",
    )
    model, tokenizer = FakeModel(), FakeTokenizer()
    _install_fake(monkeypatch, model, tokenizer)
    _freeze(capsys)
    _seed_run(tmp_path, capsys)

    code, payload = _run_eval(capsys)

    assert code == 0, payload
    assert model.calls[0]["do_sample"] is True
    assert model.calls[0]["temperature"] == 0.7


def test_local_without_a_chat_template_joins_the_messages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    _project(tmp_path, base_model=str(base))
    model, tokenizer = FakeModel(), FakeTokenizer()
    tokenizer.apply_chat_template = None  # type: ignore[assignment]
    _install_fake(monkeypatch, model, tokenizer)
    _freeze(capsys)
    _seed_run(tmp_path, capsys)

    code, payload = _run_eval(capsys)

    assert code == 0, payload
    assert tokenizer.prompts
    assert tokenizer.prompts[0].startswith("system: ")


def test_local_reports_missing_dependencies_as_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    _project(tmp_path, base_model=str(base))
    calls = _install_fake(monkeypatch, FakeModel(), FakeTokenizer())
    monkeypatch.setattr(local_target, "missing_dependencies", lambda: ["torch"])
    _freeze(capsys)
    _seed_run(tmp_path, capsys)

    code, payload = _run_eval(capsys)

    assert code == 4, payload
    error = _stage_error(payload)
    assert error["code"] == "target_unavailable"
    assert "distill-studio-pipeline[train]" in error["hint"]
    # Nothing was loaded, and the failure is in the stage log for the operator.
    assert calls == []
    log = (tmp_path / "work" / "runs" / "local-run" / "logs" / "eval.log").read_text(
        encoding="utf-8"
    )
    assert "target_unavailable" in log


def test_local_mock_base_is_a_clear_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    # No base_model and no preset weights under models_dir: the train stage's
    # resolution yields "mock-base".
    config = _project(tmp_path, base_model="null")
    config.write_text(
        config.read_text(encoding="utf-8").replace("  preset: qwen3.5-0.8b\n", ""),
        encoding="utf-8",
    )
    _install_fake(monkeypatch, FakeModel(), FakeTokenizer())
    _freeze(capsys)
    _seed_run(tmp_path, capsys)

    code, payload = _run_eval(capsys)

    assert code == 2, payload
    error = _stage_error(payload)
    assert error["code"] == "target_unavailable"
    assert "mock-base" in error["message"]


def test_local_load_failure_is_structured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    base = _make_ckpt(tmp_path / "base")
    _project(tmp_path, base_model=str(base))
    _freeze(capsys)
    _seed_run(tmp_path, capsys)

    def failing_load(_model_dir: Path, _tokenizer_dir: Path) -> Any:
        raise OSError("cannot read weights")

    monkeypatch.setattr(local_target, "missing_dependencies", lambda: [])
    monkeypatch.setattr(local_target, "load_generator", failing_load)

    code, payload = _run_eval(capsys)

    assert code == 1, payload
    error = payload["error"]
    assert error["code"] == "local_model_failed"
    assert "Traceback" not in json.dumps(payload)
    assert "base_model" in error["hint"] or "checkpoint" in error["hint"]
