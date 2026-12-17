"""Serving scripts: argv conventions, dry runs and wrapper hygiene."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import TOY_PACK

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "presets" / "scripts"

SCRIPT_NAMES = (
    "train_sft.sh",
    "train_mock.sh",
    "serve_vllm.sh",
    "serve_gateway.sh",
    "switch_ckpt.sh",
    "auto_update.sh",
    "eval_run.sh",
)

VLLM_CONFIG = """\
project: script-demo
version: 1
paths:
  work_root: ./work
  domain_pack: {domain_pack}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: render, kind: builtin }}
  - {{ id: mix, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
  - {{ id: eval, kind: builtin, judge: rule }}
  - {{ id: gate, kind: builtin, gates: [pass_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.85 }}
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: mock
inference:
  port: 8460
  control_port: 8461
  keys_path: ./config/keys.json
  lines:
    - name: default
      mode: vllm
      model_name: served-model
      vllm_port: 8462
      ckpt_root: ./work/models/base
      vllm_args:
        gpu_memory_utilization: 0.85
        max_model_len: 2048
        max_num_seqs: 8
        trust_remote_code: false
service:
  host: 127.0.0.1
  port: 8427
  static_dir: web/dist
"""


def run_script(
    name: str, args: list[str], cwd: Path, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["DISTILL_STUDIO_PYTHON"] = sys.executable
    env.update(extra_env or {})
    return subprocess.run(
        ["bash", str(SCRIPTS / name), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def write_project(root: Path) -> Path:
    path = root / "distill.yaml"
    path.write_text(VLLM_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8")
    return path


def test_all_wrappers_are_executable_and_parse() -> None:
    for name in SCRIPT_NAMES:
        path = SCRIPTS / name
        assert path.is_file(), name
        assert os.access(path, os.X_OK), f"{name} is not executable"
        result = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


def test_serve_vllm_prints_the_supervisor_compatible_command(tmp_path: Path) -> None:
    write_project(tmp_path)
    result = run_script(
        "serve_vllm.sh", ["--print-cmd", "--line", "default"], tmp_path
    )
    assert result.returncode == 0, result.stderr
    command = result.stdout.strip()
    assert command.startswith("vllm serve ")
    assert "--port 8462" in command
    assert "--served-model-name served-model" in command
    assert "--gpu-memory-utilization 0.85" in command
    assert "--max-model-len 2048" in command
    assert "--max-num-seqs 8" in command
    assert "--trust-remote-code" not in command


def test_serve_vllm_precedence_cli_then_env_then_line(tmp_path: Path) -> None:
    write_project(tmp_path)
    result = run_script(
        "serve_vllm.sh",
        ["--print-cmd", "--json", "--line", "default", "--max-model-len", "512"],
        tmp_path,
        {"DISTILL_VLLM_MAX_NUM_SEQS": "3"},
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    command = payload["command"]
    assert command[command.index("--max-model-len") + 1] == "512"
    assert command[command.index("--max-num-seqs") + 1] == "3"


def test_serve_vllm_pointer_and_unknown_line(tmp_path: Path) -> None:
    write_project(tmp_path)
    pointer = tmp_path / "work" / "inference" / "default" / "pointer.json"
    pointer.parent.mkdir(parents=True)
    pointer.write_text(
        json.dumps({"ckpt_path": "/checkpoints/step-7", "sha": "abc"}), encoding="utf-8"
    )
    found = run_script("serve_vllm.sh", ["--print-cmd", "--line", "default"], tmp_path)
    assert found.returncode == 0, found.stderr
    assert "/checkpoints/step-7" in found.stdout

    missing = run_script("serve_vllm.sh", ["--print-cmd", "--line", "nope"], tmp_path)
    assert missing.returncode == 2
    assert "available lines: default" in missing.stderr


def test_serve_gateway_dry_run_prints_ports_and_no_key_material(tmp_path: Path) -> None:
    write_project(tmp_path)
    result = run_script("serve_gateway.sh", ["--dry-run"], tmp_path)
    assert result.returncode == 0, result.stderr
    combined = result.stdout + result.stderr
    assert "8460" in combined
    assert "8461" in combined
    assert "--init-keys" in combined
    assert "gateway command:" in combined
    assert "dry run: nothing was started" in combined
    assert not (tmp_path / "config" / "keys.json").exists()
    assert not (tmp_path / "work" / "logs").exists()


def test_serve_gateway_dry_run_reports_existing_keys(tmp_path: Path) -> None:
    write_project(tmp_path)
    keys = tmp_path / "config" / "keys.json"
    keys.parent.mkdir(parents=True)
    keys.write_text('{"version": 1, "keys": []}\n', encoding="utf-8")
    result = run_script("serve_gateway.sh", ["--dry-run", "--json"], tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["keys_present"] is True
    assert payload["port"] == 8460
    assert payload["control_port"] == 8461
    assert isinstance(payload["server_installed"], bool)
    assert payload["dry_run"] is True
