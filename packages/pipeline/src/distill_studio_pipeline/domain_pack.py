"""Domain pack discovery, loading and validation.

A pack is a directory with at least:

- ``domain.yaml`` — identity, sample schema, prompt entry point and default judge;
- ``templates.yaml`` — the chat template used for training and the prompt
  templates used by evaluation and inference (all one source);
- ``judges/<default>.yaml`` — the rule judge used by ``eval``.

``profiles/*.yaml``, ``seeds/seed.jsonl`` and ``gold/heldout.jsonl`` are optional
but are what ``data freeze --source template:<id>`` reads.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config.loader import StrictYamlError, load_yaml_file
from .errors import DomainPackError
from .util import canonical_json, render_template, sha256_text

DOMAIN_FILE = "domain.yaml"
TEMPLATES_FILE = "templates.yaml"
SEEDS_FILE = Path("seeds") / "seed.jsonl"
GOLD_FILE = Path("gold") / "heldout.jsonl"


def _yaml(path: Path, missing: list[str]) -> dict[str, Any] | None:
    if not path.is_file():
        missing.append(str(path.name))
        return None
    try:
        value = load_yaml_file(path)
    except StrictYamlError as exc:
        missing.append(f"{path.name}:{exc.message}")
        return None
    if not isinstance(value, dict):
        missing.append(f"{path.name}:root")
        return None
    return value


def _template_text(templates: dict[str, Any], section: dict[str, Any], key: str) -> str:
    value = section.get(key) if isinstance(section, dict) else None
    return value if isinstance(value, str) else ""


@dataclass
class DomainPack:
    """A loaded, structurally valid domain pack."""

    root: Path
    domain: dict[str, Any]
    templates: dict[str, Any]
    judge_name: str
    judge_rules: dict[str, Any]
    intents: dict[str, Any] = field(default_factory=dict)
    profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    eval_suite: str = "heldout"
    template_sha: str = ""

    # -- sample helpers -------------------------------------------------
    @property
    def pack_id(self) -> str:
        return str(self.domain.get("id", "domain"))

    def required_fields(self) -> list[str]:
        schema = self.domain.get("schema") or {}
        required = schema.get("required") if isinstance(schema, dict) else None
        if isinstance(required, list):
            return [str(name) for name in required]
        fields = schema.get("fields") if isinstance(schema, dict) else None
        if isinstance(fields, dict):
            return [
                name
                for name, spec in fields.items()
                if not isinstance(spec, dict) or spec.get("required")
            ]
        return ["text"]

    def schema_fields(self) -> list[dict[str, Any]]:
        schema = self.domain.get("schema") or {}
        fields = schema.get("fields") if isinstance(schema, dict) else None
        required = set(self.required_fields())
        result: list[dict[str, Any]] = []
        if isinstance(fields, dict):
            for name, spec in fields.items():
                spec = spec if isinstance(spec, dict) else {}
                result.append(
                    {
                        "name": name,
                        "type": spec.get("type", "string"),
                        "required": bool(spec.get("required", name in required)),
                        "description": spec.get("description", ""),
                    }
                )
        else:
            result = [
                {"name": name, "type": "string", "required": True, "description": ""}
                for name in sorted(required)
            ]
        return result

    def allowed_slots(self, intent: str) -> set[str] | None:
        definition = self.intents.get(intent)
        if definition is None:
            return None
        slots = definition.get("slots") if isinstance(definition, dict) else None
        if isinstance(slots, list):
            return {str(slot.get("name") if isinstance(slot, dict) else slot) for slot in slots}
        return None

    def answer(self, sample: dict[str, Any]) -> str:
        payload = {name: sample[name] for name in ("intent", "slots") if name in sample}
        return canonical_json(payload)

    def chat_messages(
        self, sample: dict[str, Any], *, include_answer: bool = True
    ) -> list[dict[str, str]]:
        chat = self.templates.get("chat")
        values = {
            "text": str(sample.get("text", "")),
            "answer": self.answer(sample),
            "intent": str(sample.get("intent", "")),
            "slots": json.dumps(sample.get("slots", {}), ensure_ascii=False, sort_keys=True),
        }
        messages: list[dict[str, str]] = []
        if isinstance(chat, list):
            for entry in chat:
                if not isinstance(entry, dict):
                    continue
                role = str(entry.get("role", "user"))
                if role == "assistant" and not include_answer:
                    continue
                content = render_template(str(entry.get("content", "")), values)
                messages.append({"role": role, "content": content})
        if not messages:
            messages = [{"role": "user", "content": values["text"]}]
            if include_answer:
                messages.append({"role": "assistant", "content": values["answer"]})
        return messages

    def prompt(self, sample: dict[str, Any]) -> str:
        template = self.templates.get("prompt_template") or "{text}"
        values = {
            "text": str(sample.get("text", "")),
            "intent": str(sample.get("intent", "")),
            "slots": json.dumps(sample.get("slots", {}), ensure_ascii=False, sort_keys=True),
        }
        return render_template(str(template), values)

    def profile(self, name: str) -> dict[str, Any] | None:
        if name in self.profiles:
            return self.profiles[name]
        if name == "default":
            return {"name": "default", "weights": {"train": 1.0}, "include_heldout": False}
        return None


def _load_profiles(root: Path) -> dict[str, dict[str, Any]]:
    directory = root / "profiles"
    profiles: dict[str, dict[str, Any]] = {}
    if not directory.is_dir():
        return profiles
    for path in sorted(directory.glob("*.yaml")) + sorted(directory.glob("*.yml")):
        try:
            value = load_yaml_file(path)
        except StrictYamlError:
            continue
        if isinstance(value, dict):
            name = str(value.get("name", path.stem))
            profiles[name] = value
    return profiles


def load_domain_pack(path: str | Path) -> DomainPack:
    """Load and deeply validate a domain pack; raise :class:`DomainPackError`."""
    root = Path(path)
    if not root.is_dir():
        raise DomainPackError(
            f"Domain pack directory not found: {root}",
            missing=[str(root)],
            hint="Create the domain pack or point paths.domain_pack at one.",
        )

    missing: list[str] = []
    domain = _yaml(root / DOMAIN_FILE, missing)
    templates = _yaml(root / TEMPLATES_FILE, missing)

    domain = domain or {}
    templates = templates or {}
    for key in ("id", "name", "schema", "prompt_template", "judge"):
        if key not in domain:
            missing.append(f"{DOMAIN_FILE}:{key}")

    chat = templates.get("chat")
    if not isinstance(chat, list) or not chat:
        missing.append(f"{TEMPLATES_FILE}:chat")
    prompt_template = templates.get("prompt_template")
    if not isinstance(prompt_template, str) or not prompt_template.strip():
        missing.append(f"{TEMPLATES_FILE}:prompt_template")
    for section_name in ("eval", "inference"):
        section = templates.get(section_name)
        if isinstance(section, dict):
            section_prompt = section.get("prompt_template")
            if isinstance(section_prompt, str) and section_prompt != prompt_template:
                missing.append(
                    f"{TEMPLATES_FILE}:{section_name}.prompt_template (must match prompt_template)"
                )

    judge_name = domain.get("judge")
    judge_rules: dict[str, Any] = {}
    if not isinstance(judge_name, str) or not judge_name:
        judge_name = ""
        if f"{DOMAIN_FILE}:judge" not in missing:
            missing.append(f"{DOMAIN_FILE}:judge")
    else:
        judge_path = root / "judges" / f"{judge_name}.yaml"
        if not judge_path.is_file():
            missing.append(f"judges/{judge_name}.yaml")
        else:
            loaded = _yaml(judge_path, missing)
            judge_rules = loaded or {}

    if missing:
        listed = ", ".join(missing)
        raise DomainPackError(
            f"Domain pack is incomplete ({listed}).",
            missing=missing,
            hint="Add the listed files or keys to the domain pack and re-run validate.",
        )

    intents = domain.get("intents")
    return DomainPack(
        root=root,
        domain=domain,
        templates=templates,
        judge_name=judge_name,
        judge_rules=judge_rules,
        intents=intents if isinstance(intents, dict) else {},
        profiles=_load_profiles(root),
        eval_suite=str(domain.get("eval_suite", "heldout")),
        template_sha=sha256_text(
            canonical_json({"domain": domain, "templates": templates})
        ),
    )
