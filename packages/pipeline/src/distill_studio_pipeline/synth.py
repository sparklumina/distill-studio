"""Teacher-driven synthesis: tasks, prompts, validators, budget and resume.

The module is deliberately provider-agnostic: it talks to a
:class:`~distill_studio_pipeline.providers.ProviderClient` and treats every
teacher answer as untrusted text. A candidate becomes an accepted sample only
after the configured validator chain agrees. Calls are bounded by
``synthesize.budget``; hitting a bound stops new calls, keeps every artifact
written so far and records ``stopped_reason: "budget"`` so a later
``--resume`` can continue (budget counters are per invocation, report counters
are cumulative for the synthesis run directory).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .config.models import Config
from .domain_pack import DomainPack
from .errors import PipelineError
from .judges import parse_first_json_object
from .plugins import require_validator, resolve_validators, run_validator
from .providers import ProviderClient, ProviderSpec, resolve_provider
from .util import (
    canonical_json,
    jsonl_text,
    read_jsonl,
    sha256_text,
    utc_now,
    write_json_atomic,
    write_text_atomic,
)

SYNTH_TEMPERATURE = 0.7
SYNTH_MAX_TOKENS = 512
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
NGRAM_SIZE = 5
LEAK_THRESHOLD = 0.6

TASKS_EXAMPLE = """\
Add a tasks table to the domain pack, for example:
tasks:
  - id: alarm_set
    intent: alarm_set
    description: Set a wake-up or clock alarm at a specific time.
    slots: [time]
    constraints: [keep the requested time unchanged]
    seed_examples:
      - text: Set an alarm for 06:45 tomorrow
        slots: {time: "06:45"}"""

SYSTEM_PROMPT = (
    "You generate synthetic training data for a small intent classifier. "
    'Return exactly one JSON object with the keys "text", "intent" and "slots". '
    "Do not add commentary. Do not introduce numbers, dates or entities that are "
    "not present in the task definition or the seed sample."
)


# ---------------------------------------------------------------------------
# Task table and seeds
# ---------------------------------------------------------------------------


def _as_slot_names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names: list[str] = []
    for item in value:
        if isinstance(item, dict):
            name = item.get("name")
        else:
            name = item
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def load_tasks(pack: DomainPack) -> list[dict[str, Any]]:
    """Load ``tasks.yaml`` from the domain pack and validate its shape."""
    path = pack.root / "tasks.yaml"
    if not path.is_file():
        raise PipelineError(
            "invalid_value",
            f"The domain pack has no tasks.yaml: {path}",
            hint=TASKS_EXAMPLE,
            exit_code=2,
            field_path="synthesize.tasks_source",
        )
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PipelineError(
            "invalid_value",
            f"Cannot read {path}: {exc}",
            hint="Fix the YAML, then re-run `distill-studio synthesize --dry-run`.",
            exit_code=2,
            field_path="synthesize.tasks_source",
        ) from exc
    items = raw.get("tasks") if isinstance(raw, dict) else raw
    if not isinstance(items, list) or not items:
        raise PipelineError(
            "invalid_value",
            "tasks.yaml must contain a non-empty `tasks` list.",
            hint=TASKS_EXAMPLE,
            exit_code=2,
            field_path="synthesize.tasks_source",
        )
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise PipelineError(
                "invalid_value",
                f"tasks[{index}] must be an object.",
                hint=TASKS_EXAMPLE,
                exit_code=2,
                field_path="synthesize.tasks_source",
            )
        task_id = str(item.get("id") or "").strip()
        intent = str(item.get("intent") or item.get("name") or task_id).strip()
        if not task_id or not intent:
            raise PipelineError(
                "invalid_value",
                f"tasks[{index}] needs a non-empty id and intent.",
                hint=TASKS_EXAMPLE,
                exit_code=2,
                field_path="synthesize.tasks_source",
            )
        if task_id in seen:
            raise PipelineError(
                "invalid_value",
                f"Duplicate task id '{task_id}' in tasks.yaml.",
                hint="Task ids must be unique.",
                exit_code=2,
                field_path="synthesize.tasks_source",
            )
        seen.add(task_id)
        constraints = item.get("constraints")
        seed_examples = item.get("seed_examples")
        tasks.append(
            {
                "id": task_id,
                "intent": intent,
                "description": str(item.get("description") or "").strip(),
                "slots": _as_slot_names(item.get("slots")),
                "constraints": [
                    str(value) for value in constraints if str(value).strip()
                ]
                if isinstance(constraints, list)
                else [],
                "seed_examples": [
                    example
                    for example in seed_examples
                    if isinstance(example, dict) and isinstance(example.get("text"), str)
                ]
                if isinstance(seed_examples, list)
                else [],
                "target_count": item.get("target_count"),
            }
        )
    return tasks


def _pack_rows(pack: DomainPack, relative: str) -> list[dict[str, Any]]:
    path = pack.root / relative
    if not path.is_file():
        return []
    try:
        return read_jsonl(path)
    except (OSError, ValueError):
        return []


def _seed_pool(pack: DomainPack) -> dict[str, list[dict[str, Any]]]:
    pool: dict[str, list[dict[str, Any]]] = {}
    for row in _pack_rows(pack, "seeds/seed.jsonl"):
        intent = row.get("intent")
        if isinstance(intent, str):
            pool.setdefault(intent, []).append(row)
    return pool


def _seed_for(
    task: dict[str, Any], pool: dict[str, list[dict[str, Any]]], index: int
) -> dict[str, Any] | None:
    candidates = pool.get(task["intent"]) or []
    if not candidates:
        candidates = [example for example in task.get("seed_examples") or []]
    if not candidates:
        return None
    seed = candidates[index % len(candidates)]
    return {
        "text": str(seed.get("text", "")),
        "intent": str(seed.get("intent") or task["intent"]),
        "slots": seed.get("slots") if isinstance(seed.get("slots"), dict) else {},
    }


# ---------------------------------------------------------------------------
# Planning and prompts
# ---------------------------------------------------------------------------


def _effective_sample(config: Config, sample: int | None, tasks: list[dict[str, Any]]) -> int:
    value = sample if sample is not None else config.synthesize.sample
    if value is None:
        return len(tasks)
    if value < 1:
        raise PipelineError(
            "invalid_value",
            "--sample must be at least 1.",
            hint="Use --sample 2 for a small trial run.",
            exit_code=2,
            field_path="synthesize.sample",
        )
    return min(int(value), len(tasks))


def plan_calls(
    config: Config,
    tasks: list[dict[str, Any]],
    pool: dict[str, list[dict[str, Any]]],
    *,
    sample: int,
) -> list[dict[str, Any]]:
    """Return one plan entry per teacher call (task × mode × round × index)."""
    settings = config.synthesize
    modes = list(settings.modes)
    if not modes:
        raise PipelineError(
            "invalid_value",
            "synthesize.modes is empty.",
            hint="Use at least one of: variant, generate, label.",
            exit_code=2,
            field_path="synthesize.modes",
        )
    plan: list[dict[str, Any]] = []
    for round_number in range(1, settings.rounds + 1):
        for task in tasks[:sample]:
            for index in range(settings.per_task):
                mode = modes[(index + round_number - 1) % len(modes)]
                seed = _seed_for(task, pool, index + round_number - 1)
                if seed is None and mode != "generate":
                    # Nothing to rewrite or label: generate instead of guessing.
                    mode = "generate"
                seed_sha = (
                    sha256_text(canonical_json(seed))
                    if seed is not None
                    else sha256_text(f"{task['id']}:{mode}:{index}")
                )
                plan.append(
                    {
                        "key": f"{task['id']}:{mode}:r{round_number}:{index}",
                        "task": task,
                        "mode": mode,
                        "round": round_number,
                        "index": index,
                        "seed": seed,
                        "seed_sha": seed_sha,
                    }
                )
    return plan


def _task_payload(entry: dict[str, Any]) -> dict[str, Any]:
    task = entry["task"]
    payload = {
        "task_id": task["id"],
        "mode": entry["mode"],
        "intent": task["intent"],
        "slots": list(task["slots"]),
        "sample_index": entry["index"],
        "seed": entry["seed"],
    }
    return payload


def build_messages(entry: dict[str, Any]) -> list[dict[str, str]]:
    """Build the two chat messages for one planned teacher call."""
    task = entry["task"]
    task_definition = {
        "id": task["id"],
        "intent": task["intent"],
        "description": task["description"],
        "slots": task["slots"],
        "constraints": task["constraints"],
    }
    lines = [
        "Task definition:",
        canonical_json(task_definition),
        "",
        f"Mode: {entry['mode']}",
    ]
    if entry["seed"] is not None:
        lines.append("Seed sample:")
        lines.append(canonical_json(entry["seed"]))
    lines.extend(
        [
            "",
            'Reply with one JSON object: {"text": "...", "intent": "...", "slots": {...}}.',
            "MOCK_TASK_JSON: " + canonical_json(_task_payload(entry)),
        ]
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    value = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", value).strip()


def _ngrams(text: str) -> set[tuple[str, ...]]:
    tokens = normalize_text(text).split()
    if len(tokens) < NGRAM_SIZE:
        return {tuple(tokens)} if tokens else set()
    return {
        tuple(tokens[index : index + NGRAM_SIZE])
        for index in range(len(tokens) - NGRAM_SIZE + 1)
    }


def _jaccard(first: set[tuple[str, ...]], second: set[tuple[str, ...]]) -> float:
    if not first or not second:
        return 0.0
    union = first | second
    return len(first & second) / len(union) if union else 0.0


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.:]\d+)*", text))


def _allowed_slots(pack: DomainPack, task: dict[str, Any]) -> set[str]:
    allowed = set(task["slots"])
    domain_slots = pack.allowed_slots(task["intent"])
    if domain_slots:
        allowed |= domain_slots
    return allowed


def _reject(
    entry: dict[str, Any], reason: str, detail: str, *, raw: str | None = None
) -> dict[str, Any]:
    row = {
        "id": f"{entry['task']['id']}-{entry['mode']}-r{entry['round']}-{entry['index']}",
        "task_id": entry["task"]["id"],
        "mode": entry["mode"],
        "round": entry["round"],
        "reason": reason,
        "reasons": [reason],
        "detail": detail,
        "meta": {"source": "teacher", "seed_sha": entry["seed_sha"]},
    }
    if raw is not None:
        row["raw_response"] = raw
    return row


def _plugin_candidate(
    *,
    entry: dict[str, Any],
    parsed: dict[str, Any] | None,
    text: str,
    intent: str | None,
    slots: dict[str, Any] | None,
    pack: DomainPack,
) -> dict[str, Any]:
    """The read-only candidate mapping handed to a validator plugin."""
    return {
        "task": dict(entry["task"]),
        "seed": entry.get("seed"),
        "mode": entry["mode"],
        "round": entry["round"],
        "index": entry["index"],
        "key": entry.get("key"),
        "parsed": parsed,
        "text": text,
        "intent": intent,
        "slots": slots,
        "pack": pack,
    }


def validate_candidate(
    *,
    entry: dict[str, Any],
    parsed: dict[str, Any] | None,
    text: str,
    intent: str | None,
    slots: dict[str, Any] | None,
    validators: list[str],
    pack: DomainPack,
    known_intents: set[str],
    seen_texts: set[str],
    heldout_rows: list[dict[str, Any]],
    heldout_grams: list[set[tuple[str, ...]]],
    resolved: Mapping[str, Any] | None = None,
) -> tuple[str | None, str]:
    """Run the configured validator chain; return ``(reason, detail)``.

    Built-in names run the inline chain below; any other name resolves to a
    plugin (``validators/<name>.py`` first, then the
    ``distill_studio.validator`` entry point). A plugin rejection sets the
    reason to the text the plugin returned, so it lands in
    ``rejected.jsonl#reason`` unchanged.
    """
    normalized = normalize_text(text)
    seed = entry["seed"] or {}
    task = entry["task"]
    plugin_candidate: dict[str, Any] | None = None
    for name in validators:
        if name == "schema":
            if parsed is None:
                return "schema", "The response is not a JSON object."
            if not isinstance(intent, str) or not intent:
                return "schema", "The response has no string 'intent'."
            if intent not in known_intents:
                return "schema", f"Intent '{intent}' is not in the task table."
            if not isinstance(slots, dict):
                return "schema", "The response has no object 'slots'."
            allowed = _allowed_slots(pack, task)
            unknown = sorted(set(slots) - allowed)
            if unknown:
                return "schema", "Unknown slot(s): " + ", ".join(unknown) + "."
            for key, value in slots.items():
                if not isinstance(value, (str, int, float, bool)) or value is None:
                    return "schema", f"Slot '{key}' must be a scalar value."
        elif name == "dedupe":
            if normalized in seen_texts:
                return "dedupe", "Text duplicates an accepted sample, seed or heldout row."
        elif name == "leak_check":
            grams = _ngrams(text)
            for row, heldout_gram in zip(heldout_rows, heldout_grams, strict=True):
                heldout_text = normalize_text(str(row.get("text", "")))
                if heldout_text and (
                    (len(heldout_text) >= 12 and heldout_text in normalized)
                    or _jaccard(grams, heldout_gram) >= LEAK_THRESHOLD
                ):
                    return "leak_check", "Text is too close to a heldout/gold sample."
        elif name == "no_new_facts":
            if entry["mode"] in {"variant", "label"} and seed:
                seed_slots = seed.get("slots") if isinstance(seed.get("slots"), dict) else {}
                if slots != seed_slots:
                    return "no_new_facts", "Rewriting must preserve the seed slot map."
                if seed.get("intent") and intent != seed["intent"]:
                    return "no_new_facts", "Rewriting must preserve the seed intent."
            if entry["mode"] == "generate":
                unknown = sorted(set(slots or {}) - set(task["slots"]))
                if unknown:
                    return (
                        "no_new_facts",
                        "Slots are not defined by the task: " + ", ".join(unknown),
                    )
            allowed_numbers = _numbers(str(seed.get("text", "")))
            for value in (slots or {}).values():
                allowed_numbers |= _numbers(str(value))
            extra = _numbers(text) - allowed_numbers
            if extra:
                return (
                    "no_new_facts",
                    "Text introduces new numeric facts: " + ", ".join(sorted(extra)),
                )
        else:
            if plugin_candidate is None:
                plugin_candidate = _plugin_candidate(
                    entry=entry,
                    parsed=parsed,
                    text=text,
                    intent=intent,
                    slots=slots,
                    pack=pack,
                )
            validator = None if resolved is None else resolved.get(name)
            if validator is None:
                validator = require_validator(name, pack_root=pack.root)
            passed, reason = run_validator(validator, plugin_candidate)
            if not passed:
                return reason, f"validator '{name}': {reason}"
    return None, ""


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _call_teacher(client: ProviderClient, entry: dict[str, Any]) -> dict[str, Any]:
    return client.chat(
        build_messages(entry),
        temperature=SYNTH_TEMPERATURE,
        max_tokens=SYNTH_MAX_TOKENS,
    )


def _read_jsonl_or_empty(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        return read_jsonl(path)
    except (OSError, ValueError):
        return []


def _load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _empty_report(run_id: str, config: Config, spec: ProviderSpec, sample: int) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "teacher": spec.name,
        "teacher_model": "mock" if spec.mock else spec.model,
        "modes": list(config.synthesize.modes),
        "rounds": config.synthesize.rounds,
        "per_task": config.synthesize.per_task,
        "sample": sample,
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "accepted": 0,
        "rejected": 0,
        "rejected_by_reason": {},
        "pass_rate": 0.0,
        "stopped_reason": None,
        "budget": {
            "max_calls": config.synthesize.budget.max_calls,
            "max_tokens": config.synthesize.budget.max_tokens,
            "concurrency": config.synthesize.budget.concurrency,
        },
        "duration_s": 0.0,
        "started_at": utc_now(),
        "completed_at": None,
    }


def _dry_run_report(
    run_id: str,
    config: Config,
    spec: ProviderSpec,
    plan: list[dict[str, Any]],
    sample: int,
) -> dict[str, Any]:
    estimated_calls = len(plan)
    estimated_tokens = estimated_calls * (SYNTH_MAX_TOKENS + 256)
    return {
        "dry_run": True,
        "run_id": run_id,
        "teacher": spec.name,
        "teacher_model": "mock" if spec.mock else spec.model,
        "modes": list(config.synthesize.modes),
        "rounds": config.synthesize.rounds,
        "per_task": config.synthesize.per_task,
        "sample": sample,
        "tasks": len({entry["task"]["id"] for entry in plan}),
        "estimated_calls": estimated_calls,
        "estimated_tokens": estimated_tokens,
        "budget": {
            "max_calls": config.synthesize.budget.max_calls,
            "max_tokens": config.synthesize.budget.max_tokens,
            "concurrency": config.synthesize.budget.concurrency,
        },
        "fits_budget": (
            estimated_calls <= config.synthesize.budget.max_calls
            and estimated_tokens <= config.synthesize.budget.max_tokens
        ),
    }


def run_synthesis(
    config: Config,
    config_dir: Path,
    work_root: Path,
    *,
    run_id: str | None = None,
    sample: int | None = None,
    teacher: str | None = None,
    dry_run: bool = False,
    resume: bool = False,
    env: Mapping[str, str] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Plan (and optionally execute) one synthesis run.

    ``dry_run`` resolves the teacher declaration but never reads a key and
    never writes a file; it returns the estimated call/token counts instead.
    """
    if not config.synthesize.enabled:
        raise PipelineError(
            "invalid_value",
            "synthesize is disabled in this project.",
            hint=(
                "Set `synthesize.enabled: true` in distill.yaml, configure "
                "`synthesize.teacher` (a provider name or 'mock'), then re-run."
            ),
            exit_code=2,
            field_path="synthesize.enabled",
        )

    pack = _load_pack(config, config_dir)
    tasks = load_tasks(pack)
    if run_id is not None and not RUN_ID_RE.match(run_id):
        raise PipelineError(
            "invalid_value",
            f"Invalid --run-id '{run_id}'.",
            hint="Use letters, digits, dots, dashes or underscores (max 64 characters).",
            exit_code=2,
            field_path="run_id",
        )
    resolved_run = run_id or _new_run_id(work_root)
    synth_dir = work_root / "data" / "synth" / resolved_run
    state_path = synth_dir / "state.json"
    existing = synth_dir.exists() and state_path.is_file()
    state = _load_state(state_path) if existing else {}
    if resume and sample is None and isinstance(state.get("sample"), int):
        # A resumed run keeps the sample the run was started with, so finishing
        # it needs no repeated --sample; an explicit --sample still wins.
        sample = int(state["sample"])
    effective_sample = _effective_sample(config, sample, tasks)
    pool = _seed_pool(pack)
    plan = plan_calls(config, tasks, pool, sample=effective_sample)
    spec = resolve_provider(
        config,
        "teacher",
        teacher if teacher is not None else config.synthesize.teacher,
        env=env,
    )

    if dry_run:
        return {
            "dry_run": True,
            "report": _dry_run_report(resolved_run, config, spec, plan, effective_sample),
            "plan": plan,
            "dir": None,
        }

    if existing and not resume:
        raise PipelineError(
            "file_exists",
            f"The synthesis run '{resolved_run}' already exists: {synth_dir}",
            hint="Pass --resume to continue it, or choose another --run-id.",
            exit_code=2,
            field_path="run_id",
        )
    if resume and not synth_dir.is_dir():
        raise PipelineError(
            "invalid_value",
            f"Cannot resume unknown synthesis run '{resolved_run}'.",
            hint="Check --run-id, or start a new run without --resume.",
            exit_code=2,
            field_path="run_id",
        )

    completed: set[str] = {str(key) for key in state.get("completed") or []}
    candidates = _read_jsonl_or_empty(synth_dir / "candidates.jsonl")
    accepted = _read_jsonl_or_empty(synth_dir / "accepted.jsonl")
    rejected = _read_jsonl_or_empty(synth_dir / "rejected.jsonl")
    report = _empty_report(resolved_run, config, spec, effective_sample)
    report["calls"] = int(state.get("calls") or 0)
    report["prompt_tokens"] = int(state.get("prompt_tokens") or 0)
    report["completion_tokens"] = int(state.get("completion_tokens") or 0)
    report["total_tokens"] = report["prompt_tokens"] + report["completion_tokens"]
    report["accepted"] = len(accepted)
    report["rejected"] = len(rejected)
    report["started_at"] = str(state.get("started_at") or utc_now())

    accepted_texts = {normalize_text(str(row.get("text", ""))) for row in accepted}
    seed_texts = {
        normalize_text(str(row.get("text", "")))
        for rows in pool.values()
        for row in rows
        if row.get("text")
    }
    heldout_rows = _pack_rows(pack, "gold/heldout.jsonl")
    heldout_texts = {
        normalize_text(str(row.get("text", ""))) for row in heldout_rows if row.get("text")
    }
    heldout_grams = [_ngrams(str(row.get("text", ""))) for row in heldout_rows]
    seen_texts = accepted_texts | seed_texts | heldout_texts
    known_intents = {task["intent"] for task in tasks} | set(pack.intents)

    budget = config.synthesize.budget
    client_spec = spec
    if not spec.mock and budget.concurrency != spec.concurrency:
        client_spec = ProviderSpec(
            name=spec.name,
            base_url=spec.base_url,
            model=spec.model,
            api_key_env=spec.api_key_env,
            timeout_s=spec.timeout_s,
            concurrency=budget.concurrency,
            roles=spec.roles,
            pricing=spec.pricing,
            inline=spec.inline,
        )
    client = ProviderClient(client_spec, env=env, sleep=sleep)

    pending = [entry for entry in plan if entry["key"] not in completed]
    run_calls = 0
    run_tokens = 0
    stopped_reason: str | None = None
    started = time.perf_counter()
    synth_dir.mkdir(parents=True, exist_ok=True)
    validator_names = list(config.synthesize.validators)
    # Resolve every plugin before the first teacher call: a missing or broken
    # validator should fail once, up front, rather than after spending budget.
    resolved_plugins = {
        validator.name: validator
        for validator in resolve_validators(validator_names, pack_root=pack.root)
        if not validator.builtin
    }

    def flush() -> None:
        write_text_atomic(synth_dir / "candidates.jsonl", jsonl_text(candidates))
        write_text_atomic(synth_dir / "accepted.jsonl", jsonl_text(accepted))
        write_text_atomic(synth_dir / "rejected.jsonl", jsonl_text(rejected))

    def consume(entry: dict[str, Any], response: dict[str, Any]) -> None:
        nonlocal run_calls, run_tokens
        run_calls += 1
        usage = response.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        run_tokens += int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        report["calls"] += 1
        report["prompt_tokens"] += prompt_tokens
        report["completion_tokens"] += completion_tokens
        report["total_tokens"] += int(
            usage.get("total_tokens") or (prompt_tokens + completion_tokens)
        )
        raw_text = str(response.get("text") or "")
        model = str(response.get("model") or report["teacher_model"])
        report["teacher_model"] = model
        parsed = parse_first_json_object(raw_text)
        text = str(parsed.get("text", "")) if parsed else ""
        intent = parsed.get("intent") if parsed else None
        slots = parsed.get("slots") if parsed and isinstance(parsed.get("slots"), dict) else None
        candidate_id = (
            f"{entry['task']['id']}-{entry['mode']}-r{entry['round']}-{entry['index']}"
        )
        candidates.append(
            {
                "id": candidate_id,
                "task_id": entry["task"]["id"],
                "mode": entry["mode"],
                "round": entry["round"],
                "text": text,
                "intent": intent if isinstance(intent, str) else None,
                "slots": slots,
                "raw_response": raw_text,
                "meta": {
                    "source": "teacher",
                    "teacher_model": model,
                    "round": entry["round"],
                    "seed_sha": entry["seed_sha"],
                },
            }
        )
        reason, detail = validate_candidate(
            entry=entry,
            parsed=parsed,
            text=text,
            intent=intent if isinstance(intent, str) else None,
            slots=slots,
            validators=validator_names,
            pack=pack,
            known_intents=known_intents,
            seen_texts=seen_texts,
            heldout_rows=heldout_rows,
            heldout_grams=heldout_grams,
            resolved=resolved_plugins,
        )
        if reason is not None:
            rejected.append(_reject(entry, reason, detail, raw=raw_text))
            report["rejected"] += 1
            counts = report["rejected_by_reason"]
            counts[reason] = int(counts.get(reason) or 0) + 1
        else:
            normalized = normalize_text(text)
            seen_texts.add(normalized)
            accepted.append(
                {
                    "text": text,
                    "intent": intent,
                    "slots": slots or {},
                    "meta": {
                        "source": "teacher",
                        "teacher_model": model,
                        "round": entry["round"],
                        "seed_sha": entry["seed_sha"],
                        "task_id": entry["task"]["id"],
                        "mode": entry["mode"],
                        "synth_run": resolved_run,
                    },
                }
            )
            report["accepted"] += 1
        completed.add(entry["key"])

    index = 0
    with ThreadPoolExecutor(max_workers=budget.concurrency) as pool_executor:
        while index < len(pending):
            if run_calls >= budget.max_calls or run_tokens >= budget.max_tokens:
                stopped_reason = "budget"
                break
            limit = min(
                budget.concurrency,
                budget.max_calls - run_calls,
                len(pending) - index,
            )
            if limit <= 0:
                stopped_reason = "budget"
                break
            chunk = pending[index : index + limit]
            futures = [pool_executor.submit(_call_teacher, client, entry) for entry in chunk]
            for entry, future in zip(chunk, futures, strict=True):
                consume(entry, future.result())
            index += len(chunk)
            flush()
            write_json_atomic(
                state_path,
                {
                    "run_id": resolved_run,
                    "sample": effective_sample,
                    "completed": sorted(completed),
                    "calls": report["calls"],
                    "prompt_tokens": report["prompt_tokens"],
                    "completion_tokens": report["completion_tokens"],
                    "started_at": report["started_at"],
                    "updated_at": utc_now(),
                    "stopped_reason": stopped_reason,
                },
            )

    if stopped_reason is None:
        stopped_reason = (
            "complete" if all(entry["key"] in completed for entry in plan) else "budget"
        )

    report["stopped_reason"] = stopped_reason
    report["pass_rate"] = (
        report["accepted"] / (report["accepted"] + report["rejected"])
        if (report["accepted"] + report["rejected"])
        else 0.0
    )
    report["duration_s"] = round(time.perf_counter() - started, 4)
    report["completed_at"] = utc_now()
    flush()
    write_json_atomic(synth_dir / "report.json", report)
    write_json_atomic(
        state_path,
        {
            "run_id": resolved_run,
            "sample": effective_sample,
            "completed": sorted(completed),
            "calls": report["calls"],
            "prompt_tokens": report["prompt_tokens"],
            "completion_tokens": report["completion_tokens"],
            "started_at": report["started_at"],
            "updated_at": utc_now(),
            "stopped_reason": stopped_reason,
        },
    )
    return {
        "dry_run": False,
        "report": report,
        "dir": str(synth_dir),
        "paths": {
            "candidates": str(synth_dir / "candidates.jsonl"),
            "accepted": str(synth_dir / "accepted.jsonl"),
            "rejected": str(synth_dir / "rejected.jsonl"),
            "report": str(synth_dir / "report.json"),
            "state": str(state_path),
        },
    }


def _load_pack(config: Config, config_dir: Path) -> DomainPack:
    from .util import resolve_under

    root = resolve_under(config_dir, config.paths.domain_pack, field="paths.domain_pack")
    from .domain_pack import load_domain_pack

    return load_domain_pack(root)


def _new_run_id(work_root: Path) -> str:
    moment = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = f"synth-{moment}"
    candidate = base
    attempt = 2
    while (work_root / "data" / "synth" / candidate).exists():
        candidate = f"{base}-{attempt}"
        attempt += 1
    return candidate
