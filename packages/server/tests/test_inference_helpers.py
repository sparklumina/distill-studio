"""Unit tests for the inference gateway's pure helpers.

No sockets, no subprocesses: config parsing, key files, auth reload, atomic
state files, checkpoint scanning and the process/GPU gates are all exercised
through injected tables and probes.
"""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import pytest

from distill_studio_server import inference_proxy
from distill_studio_server.inference import auth, config, errors, keys, state
from distill_studio_server.inference import supervisor as sup

CONFIG_TEMPLATE = """\
project: demo
version: 1
paths: {work_root: ./work}
stages: [{id: ingest, kind: builtin}]
training: {adapter: mock}
inference:
  port: 18440
  control_port: 18443
  keys_path: ./config/keys.json
  lines:
    - name: default
      mode: mock
      model_name: demo
"""


def _write_config(tmp_path: Path, text: str = CONFIG_TEMPLATE) -> Path:
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _write_keys(path: Path, entries: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "keys": entries}), encoding="utf-8")
    os.chmod(path, 0o600)


def _make_ckpt(root: Path, name: str, *, weights: str = "model.safetensors") -> Path:
    ckpt = root / name
    ckpt.mkdir(parents=True, exist_ok=True)
    (ckpt / "config.json").write_text('{"model_type": "toy"}', encoding="utf-8")
    (ckpt / weights).write_bytes(b"w" * 8)
    return ckpt


# ---------------------------------------------------------------- config -----


def test_config_loads_defaults_and_resolves_paths(tmp_path: Path) -> None:
    loaded = config.load_config(_write_config(tmp_path))
    assert loaded.inference.port == 18440
    assert loaded.inference.control_port == 18443
    assert loaded.keys_path == (tmp_path / "config" / "keys.json").resolve()
    assert loaded.work_root == (tmp_path / "work").resolve()
    assert loaded.line("default").mode == "mock"
    assert loaded.line("default").defaults.max_tokens == 256


def test_config_applies_line_defaults(tmp_path: Path) -> None:
    text = CONFIG_TEMPLATE.replace(
        "      model_name: demo\n",
        "      model_name: demo\n      vllm_port: 18441\n      ckpt_root: ./ckpts\n",
    )
    loaded = config.load_config(_write_config(tmp_path, text))
    line = loaded.line("default")
    assert line.defaults.temperature == 0.0
    assert line.defaults.top_p == 1.0
    assert line.defaults.system_prompt == ""
    assert line.prompt_template == "{query}"
    assert loaded.ckpt_root_for(line) == (tmp_path / "ckpts").resolve()


def test_config_rejects_missing_inference_section(tmp_path: Path) -> None:
    text = "project: demo\nversion: 1\npaths: {work_root: ./work}\n"
    with pytest.raises(config.ConfigError) as excinfo:
        config.load_config(_write_config(tmp_path, text))
    assert "inference" in str(excinfo.value)


def test_config_rejects_unknown_line_key(tmp_path: Path) -> None:
    text = CONFIG_TEMPLATE.replace("model_name: demo\n", "model_name: demo\n      nope: 1\n")
    with pytest.raises(config.ConfigError) as excinfo:
        config.load_config(_write_config(tmp_path, text))
    assert "nope" in str(excinfo.value)


def test_config_rejects_out_of_range_temperature(tmp_path: Path) -> None:
    text = CONFIG_TEMPLATE.replace(
        "model_name: demo\n",
        "model_name: demo\n      defaults: {temperature: 3.0}\n",
    )
    with pytest.raises(config.ConfigError):
        config.load_config(_write_config(tmp_path, text))


def test_config_rejects_duplicate_line_names(tmp_path: Path) -> None:
    text = CONFIG_TEMPLATE.replace(
        "      model_name: demo\n",
        "      model_name: demo\n    - {name: default, mode: mock, model_name: again}\n",
    )
    with pytest.raises(config.ConfigError):
        config.load_config(_write_config(tmp_path, text))


def test_config_tolerates_unrelated_top_level_sections(tmp_path: Path) -> None:
    text = CONFIG_TEMPLATE + "service: {host: 127.0.0.1, port: 8427}\n"
    loaded = config.load_config(_write_config(tmp_path, text))
    assert loaded.line("default").model_name == "demo"


def test_config_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(config.ConfigError):
        config.load_config(tmp_path / "missing.yaml")


# ------------------------------------------------------------------ keys -----


def test_generate_keys_creates_two_scoped_keys_with_0600(tmp_path: Path) -> None:
    path = tmp_path / "config" / "keys.json"
    result = keys.generate_keys(path)
    assert result.created is True
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert [entry["name"] for entry in raw["keys"]] == ["infer", "admin"]
    assert raw["keys"][0]["scopes"] == ["infer"]
    assert raw["keys"][1]["scopes"] == ["infer", "admin"]
    assert all(len(entry["key"]) >= 32 for entry in raw["keys"])
    assert len({entry["key"] for entry in raw["keys"]}) == 2
    assert [entry.fingerprint for entry in result.keys] == [
        keys.fingerprint(entry["key"]) for entry in raw["keys"]
    ]
    assert all(len(entry.fingerprint) == 12 for entry in result.keys)


def test_generate_keys_does_not_overwrite_without_apply(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    first = keys.generate_keys(path)
    before = path.read_text(encoding="utf-8")
    second = keys.generate_keys(path)
    assert second.created is False
    assert second.keys == []
    assert "apply" in second.hint
    assert path.read_text(encoding="utf-8") == before
    assert first.created is True


def test_generate_keys_with_apply_backs_up_and_never_prints_old_key(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    first = keys.generate_keys(path)
    old_key = first.keys[0].key
    second = keys.generate_keys(path, apply=True)
    assert second.created is True
    assert second.keys[0].key != old_key
    backups = sorted(tmp_path.glob("keys.json.bak-*"))
    assert len(backups) == 1
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600
    assert old_key not in json.dumps(second.as_dict())


def test_fingerprint_is_stable_twelve_hex() -> None:
    digest = keys.fingerprint("x" * 40)
    assert digest == keys.fingerprint("x" * 40)
    assert len(digest) == 12
    assert all(char in "0123456789abcdef" for char in digest)


def test_key_file_rejects_wrong_shape(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    path.write_text('{"version": 1, "keys": [{"name": "infer"}]}', encoding="utf-8")
    with pytest.raises(keys.KeyFileError):
        keys.load_key_file(path)


def test_key_file_rejects_unknown_scope(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "x", "key": "y" * 32, "scopes": ["root"]}])
    with pytest.raises(keys.KeyFileError):
        keys.load_key_file(path)


# ------------------------------------------------------------------ auth -----


def test_authenticate_accepts_bearer_and_api_key(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(
        path,
        [
            {"name": "infer", "key": "a" * 40, "scopes": ["infer"]},
            {"name": "admin", "key": "b" * 40, "scopes": ["infer", "admin"]},
        ],
    )
    store = auth.KeyStore(path)
    ctx = store.authenticate({"authorization": "Bearer " + "a" * 40}, "infer")
    assert ctx.name == "infer"
    ctx = store.authenticate({"x-api-key": "b" * 40}, "admin")
    assert ctx.scopes == frozenset({"infer", "admin"})


def test_authenticate_rejects_missing_and_unknown(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "infer", "key": "a" * 40, "scopes": ["infer"]}])
    store = auth.KeyStore(path)
    with pytest.raises(errors.GatewayError) as excinfo:
        store.authenticate({}, "infer")
    assert excinfo.value.code == "unauthorized"
    assert excinfo.value.http_status == 401
    with pytest.raises(errors.GatewayError) as excinfo:
        store.authenticate({"authorization": "Bearer " + "z" * 40}, "infer")
    assert excinfo.value.code == "unauthorized"


def test_authenticate_rejects_scope_escalation(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "infer", "key": "a" * 40, "scopes": ["infer"]}])
    store = auth.KeyStore(path)
    with pytest.raises(errors.GatewayError) as excinfo:
        store.authenticate({"x-api-key": "a" * 40}, "admin")
    assert excinfo.value.code == "forbidden"
    assert excinfo.value.http_status == 403


def test_non_ascii_credentials_are_unauthorized_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "infer", "key": "a" * 40, "scopes": ["infer"]}])
    store = auth.KeyStore(path)
    for headers in (
        {"authorization": "Bearer " + "é" * 4},
        {"x-api-key": "é" * 40},
        {"authorization": "Bearer " + "a" * 39 + "é"},
    ):
        with pytest.raises(errors.GatewayError) as excinfo:
            store.authenticate(headers, "infer")
        assert excinfo.value.code == "unauthorized"
        assert excinfo.value.http_status == 401


def test_missing_key_file_means_no_keys(tmp_path: Path) -> None:
    store = auth.KeyStore(tmp_path / "keys.json")
    with pytest.raises(errors.GatewayError) as excinfo:
        store.authenticate({"x-api-key": "a" * 40}, "infer")
    assert excinfo.value.code == "unauthorized"
    assert "init-keys" in (excinfo.value.hint or "")


def test_hot_reload_picks_up_new_keys(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "infer", "key": "a" * 40, "scopes": ["infer"]}])
    store = auth.KeyStore(path)
    assert store.authenticate({"x-api-key": "a" * 40}, "infer").name == "infer"
    _write_keys(path, [{"name": "infer", "key": "c" * 44, "scopes": ["infer"]}])
    os.utime(path, None)
    assert store.authenticate({"x-api-key": "c" * 44}, "infer").name == "infer"
    with pytest.raises(errors.GatewayError):
        store.authenticate({"x-api-key": "a" * 40}, "infer")


def test_corrupt_key_file_keeps_last_valid_keys(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "infer", "key": "a" * 40, "scopes": ["infer"]}])
    store = auth.KeyStore(path)
    store.authenticate({"x-api-key": "a" * 40}, "infer")
    path.write_text("{not json", encoding="utf-8")
    os.utime(path, None)
    assert store.authenticate({"x-api-key": "a" * 40}, "infer").name == "infer"
    assert store.last_error is not None
    assert "a" * 40 not in (store.last_error or "")


def test_deleted_key_file_clears_keys(tmp_path: Path) -> None:
    path = tmp_path / "keys.json"
    _write_keys(path, [{"name": "infer", "key": "a" * 40, "scopes": ["infer"]}])
    store = auth.KeyStore(path)
    store.authenticate({"x-api-key": "a" * 40}, "infer")
    path.unlink()
    with pytest.raises(errors.GatewayError):
        store.authenticate({"x-api-key": "a" * 40}, "infer")


# ----------------------------------------------------------------- state -----


def test_atomic_json_write_leaves_no_temp_files(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "pointer.json"
    state.atomic_write_json(target, {"a": 1})
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert [item.name for item in target.parent.iterdir()] == ["pointer.json"]


def test_atomic_json_write_replaces_existing(tmp_path: Path) -> None:
    target = tmp_path / "pointer.json"
    state.atomic_write_json(target, {"a": 1})
    state.atomic_write_json(target, {"a": 2})
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 2}


def test_read_json_returns_none_for_missing_and_raises_for_corrupt(tmp_path: Path) -> None:
    assert state.read_json(tmp_path / "none.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(state.StateError):
        state.read_json(bad)


def test_checkpoint_fingerprint_is_deterministic_and_ignores_hidden(tmp_path: Path) -> None:
    ckpt = _make_ckpt(tmp_path / "runs", "run-a")
    first = state.checkpoint_fingerprint(ckpt)
    second = state.checkpoint_fingerprint(ckpt)
    assert first == second
    (ckpt / ".nfs1234").write_bytes(b"junk")
    assert state.checkpoint_fingerprint(ckpt) == first
    (ckpt / "model.safetensors").write_bytes(b"w" * 16)
    assert state.checkpoint_fingerprint(ckpt) != first


def test_scan_candidates_rules(tmp_path: Path) -> None:
    root = tmp_path / "ckpts"
    older = _make_ckpt(root, "run-old")
    newer = _make_ckpt(root, "run-new")
    nested = _make_ckpt(root / "wrapper", "ckpt")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "config.json").write_text("{}", encoding="utf-8")
    (root / "tmp-x").mkdir()
    (root / "tmp-x" / "config.json").write_text("{}", encoding="utf-8")
    (root / "empty").mkdir()
    now = time.time()
    os.utime(older, (now - 100, now - 100))
    os.utime(newer, (now, now))
    os.utime(nested, (now - 50, now - 50))
    candidates = state.scan_candidates(root)
    names = [item.name for item in candidates]
    assert names == ["run-new", "wrapper", "run-old"]
    assert candidates[1].path == nested.resolve()
    assert candidates[0].model == "run-new"


def test_scan_candidates_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "ckpts"
    root.mkdir()
    outside = _make_ckpt(tmp_path / "outside", "run-x")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    assert state.scan_candidates(root) == []


def test_directory_sha_uses_the_checkpoint_fingerprint(tmp_path: Path) -> None:
    root = tmp_path / "ckpts"
    flat = _make_ckpt(root, "run-flat")
    nested = _make_ckpt(root / "run-nested", "ckpt")
    for ckpt in (flat, nested):
        assert inference_proxy.directory_sha(ckpt) == state.checkpoint_fingerprint(ckpt)
    # sha.txt is informational; it must never override the computed identity.
    (nested / "sha.txt").write_text("sealed-value\n", encoding="utf-8")
    assert inference_proxy.directory_sha(nested) == state.checkpoint_fingerprint(nested)
    # Timestamps are not part of the identity either.
    os.utime(flat / "model.safetensors", (1, 1))
    assert inference_proxy.directory_sha(flat) == state.checkpoint_fingerprint(flat)


def test_candidate_by_name_resolves_a_nested_ckpt(tmp_path: Path) -> None:
    root = tmp_path / "ckpts"
    flat = _make_ckpt(root, "run-flat")
    nested = _make_ckpt(root / "run-nested", "ckpt")
    assert state.candidate_by_name(root, "run-nested") == nested.resolve()
    assert state.candidate_by_name(root, "run-nested/ckpt") == nested.resolve()
    assert state.candidate_by_name(root, "run-flat") == flat.resolve()
    with pytest.raises(state.StateError):
        state.candidate_by_name(root, "../outside")


def test_resolve_within_rejects_traversal(tmp_path: Path) -> None:
    root = tmp_path / "ckpts"
    root.mkdir()
    inside = _make_ckpt(root, "run-a")
    assert state.resolve_within(root, "run-a") == inside.resolve()
    assert state.resolve_within(root, str(inside)) == inside.resolve()
    with pytest.raises(state.StateError):
        state.resolve_within(root, "../outside")
    with pytest.raises(state.StateError):
        state.resolve_within(root, "/etc")


def test_availability_requires_config_and_weights(tmp_path: Path) -> None:
    good = _make_ckpt(tmp_path, "good")
    assert state.is_available_ckpt(good) is True
    no_weights = tmp_path / "no-weights"
    no_weights.mkdir()
    (no_weights / "config.json").write_text("{}", encoding="utf-8")
    assert state.is_available_ckpt(no_weights) is False
    no_config = tmp_path / "no-config"
    no_config.mkdir()
    (no_config / "model.safetensors").write_bytes(b"x")
    assert state.is_available_ckpt(no_config) is False


def test_pointer_roundtrip_and_source_validation(tmp_path: Path) -> None:
    path = tmp_path / "pointer.json"
    state.atomic_write_json(
        path,
        {
            "ckpt_path": "/tmp/x",
            "sha": "abc",
            "source": "manual",
            "ts": "2026-01-01T00:00:00Z",
            "model": "x",
        },
    )
    pointer = state.read_pointer(path)
    assert pointer is not None
    assert pointer.source == "manual"
    state.atomic_write_json(path, {"ckpt_path": "/tmp/x", "source": "bogus"})
    assert state.read_pointer(path) is None


def test_line_paths_live_under_work_root(tmp_path: Path) -> None:
    directory = state.line_dir(tmp_path, "default")
    assert directory == tmp_path / "inference" / "default"
    assert state.pointer_path(tmp_path, "default").name == "pointer.json"
    assert state.state_path(tmp_path, "default").name == "state.json"
    assert state.auto_update_path(tmp_path, "default").name == "auto-update.json"


# ----------------------------------------------------------- errors/ids -----


def test_request_id_validation() -> None:
    assert errors.sanitize_request_id("abc.DEF_1-2") == "abc.DEF_1-2"
    assert errors.sanitize_request_id("bad value") is None
    assert errors.sanitize_request_id("x" * 65) is None
    generated = errors.new_request_id()
    assert generated.startswith("req-")
    assert len(generated) == 4 + 16
    assert all(char in "0123456789abcdef" for char in generated[4:])


def test_error_body_shape() -> None:
    body = errors.error_body(
        "invalid_value", "bad thing", hint="fix it", field_path="input", request_id="req-1"
    )
    assert body["error"]["code"] == "invalid_value"
    assert body["error"]["field_path"] == "input"
    assert body["request_id"] == "req-1"
    assert errors.CODE_STATUS["upstream_timeout"] == 504
    assert errors.CODE_STATUS["forbidden"] == 403


# ------------------------------------------------- supervisor pure helpers --


def test_backoff_doubles_then_caps() -> None:
    backoff = sup.Backoff(initial=1.0, cap=60.0)
    assert [backoff.next() for _ in range(8)] == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    backoff.reset()
    assert backoff.next() == 1.0


def test_orphan_matcher_selects_marked_processes_only() -> None:
    table = [
        sup.ProcInfo(pid=10, ppid=1, env={"DISTILL_LINE": "a"}),
        sup.ProcInfo(pid=11, ppid=1, env={"DISTILL_SUPERVISOR_PID": "99"}),
        sup.ProcInfo(pid=12, ppid=1, env={"DISTILL_LINE": "b"}),
        sup.ProcInfo(pid=99, ppid=1, env={}),
        sup.ProcInfo(pid=13, ppid=2, env={"OTHER": "1"}),
    ]
    found = sup.orphan_pids("a", 99, table=table)
    assert found == [10, 11]


def test_orphan_matcher_ignores_a_live_other_line_child() -> None:
    # Two lines share one supervisor. Stopping line "a" must never reap line
    # "b"'s live engine: its parent is alive, so the supervisor-pid clause is
    # not enough on its own.
    table = [
        sup.ProcInfo(
            pid=100,
            ppid=50,
            env={"DISTILL_LINE": "b", "DISTILL_SUPERVISOR_PID": "999"},
        ),
        sup.ProcInfo(
            pid=50,
            ppid=999,
            env={"DISTILL_LINE": "b", "DISTILL_SUPERVISOR_PID": "999"},
        ),
        sup.ProcInfo(
            pid=101,
            ppid=1,
            env={"DISTILL_LINE": "a", "DISTILL_SUPERVISOR_PID": "999"},
        ),
        sup.ProcInfo(pid=999, ppid=1, env={}),
    ]
    assert sup.orphan_pids("a", 999, table=table) == [101]


def test_orphan_matcher_keeps_marked_orphans_with_a_dead_or_absent_parent() -> None:
    table = [
        # dead parent (reparented to init)
        sup.ProcInfo(pid=201, ppid=1, env={"DISTILL_SUPERVISOR_PID": "999"}),
        # parent listed but itself gone
        sup.ProcInfo(pid=202, ppid=777, env={"DISTILL_SUPERVISOR_PID": "999"}),
        # own-line marker is enough even with a live parent
        sup.ProcInfo(
            pid=203,
            ppid=50,
            env={"DISTILL_LINE": "a", "DISTILL_SUPERVISOR_PID": "999"},
        ),
        sup.ProcInfo(pid=50, ppid=999, env={"DISTILL_LINE": "b"}),
        sup.ProcInfo(pid=999, ppid=1, env={}),
    ]
    assert sup.orphan_pids("a", 999, table=table) == [201, 202, 203]


def test_orphan_matcher_ignores_a_live_parent_child_without_the_line_marker() -> None:
    table = [
        sup.ProcInfo(pid=300, ppid=301, env={"DISTILL_SUPERVISOR_PID": "999"}),
        sup.ProcInfo(pid=301, ppid=999, env={"DISTILL_LINE": "b"}),
        sup.ProcInfo(pid=999, ppid=1, env={}),
    ]
    assert sup.orphan_pids("a", 999, table=table) == []


def test_orphan_reaper_escalates_and_excludes(tmp_path: Path) -> None:
    table = [
        sup.ProcInfo(pid=10, ppid=1, env={"DISTILL_LINE": "a"}),
        sup.ProcInfo(pid=11, ppid=1, env={"DISTILL_LINE": "a"}),
        sup.ProcInfo(pid=12, ppid=1, env={"DISTILL_LINE": "a"}),
    ]
    killed: list[tuple[int, int]] = []
    alive = {10: True, 11: True}

    def fake_kill(pid: int, sig: int) -> None:
        killed.append((pid, sig))
        if sig == sup.signal.SIGKILL:
            alive[pid] = False

    def fake_alive(pid: int) -> bool:
        return alive.get(pid, False)

    reaped = sup.reap_orphans(
        "a",
        99,
        exclude_pids={12},
        table=table,
        kill=fake_kill,
        is_alive=fake_alive,
        sleep=lambda _seconds: None,
        grace_s=0.01,
    )
    assert reaped == [10, 11]
    assert (10, sup.signal.SIGTERM) in killed
    assert (10, sup.signal.SIGKILL) in killed
    assert all(pid != 12 for pid, _sig in killed)


def test_gpu_gate_unavailable_probe_passes() -> None:
    detail = sup.wait_for_gpu_release(
        {1, 2}, 0, probe=lambda _gpu: None, timeout_s=0.01, sleep=lambda _s: None
    )
    assert detail == "gpu_gate=nvidia_smi_unavailable"


def test_gpu_gate_detects_release_and_timeout() -> None:
    released = sup.wait_for_gpu_release(
        {7}, 0, probe=lambda _gpu: set(), timeout_s=0.01, sleep=lambda _s: None
    )
    assert released == "gpu_gate=no_gpu_processes"
    detail = sup.wait_for_gpu_release(
        {7}, 0, probe=lambda _gpu: {7}, timeout_s=0.0, sleep=lambda _s: None
    )
    assert detail == "gpu_gate=gpu_release_timeout"


def test_vllm_command_mapping() -> None:
    line = config.LineConfig(
        name="default",
        mode="vllm",
        model_name="demo",
        vllm_port=18441,
        vllm_args={
            "max_model_len": 1024,
            "trust_remote_code": True,
            "enforce_eager": False,
            "stop": ["a", "b"],
            "port": 1,
        },
    )
    command = sup.build_vllm_command("/usr/bin/vllm", line, Path("/ckpts/run-a"))
    assert command[:4] == ["/usr/bin/vllm", "serve", "/ckpts/run-a", "--port"]
    assert "18441" in command
    assert "--host" in command and "127.0.0.1" in command
    assert "--served-model-name" in command and "demo" in command
    assert "--max-model-len" in command and "1024" in command
    assert "--trust-remote-code" in command
    assert "--enforce-eager" not in command
    assert command.count("--stop") == 2
    assert "--port" in command and command.count("--port") == 1


def test_cors_settings_never_allow_credentials() -> None:
    inference = config.InferenceConfig(cors_origins=["*"])
    settings = config.cors_settings(inference)
    assert settings["allow_origins"] == ["*"]
    assert settings["allow_credentials"] is False
    assert settings["expose_headers"] == ["X-Request-Id"]
    assert "Authorization" in settings["allow_headers"]
    assert "X-API-Key" in settings["allow_headers"]
