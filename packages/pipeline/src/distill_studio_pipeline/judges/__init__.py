"""Rule and plugin judges.

``judges/<name>.yaml`` describes which fields to extract and how to compare
them; ``judges/<name>.py`` may override it with a ``score(sample, prediction)``
function. Both return the same ``Score`` shape so ``eval`` never branches.
"""

from __future__ import annotations

import importlib.util
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

from ..domain_pack import DomainPack
from ..errors import PipelineError

DEFAULT_NORMALIZE = ("whitespace",)


class JudgeError(PipelineError):
    """A judge is missing, unreadable or violates its contract."""

    def __init__(self, message: str, *, code: str = "judge_invalid", hint: str = "") -> None:
        super().__init__(
            code,
            message,
            hint=hint or "Check the judge YAML/plugin in the domain pack.",
            exit_code=2,
            field_path="judges",
        )


class SupportsScore(Protocol):  # pragma: no cover - typing only
    def score(self, sample: dict[str, Any], prediction: str) -> dict[str, Any]: ...


def _fenced_object(text: str) -> dict[str, Any] | None:
    for match in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL):
        try:
            value = json.loads(match.group(1))
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def parse_first_json_object(text: str | None) -> dict[str, Any] | None:
    """Extract the first JSON object, tolerating fences and surrounding prose."""
    if not text or not text.strip():
        return None
    stripped = text.strip()
    try:
        value = json.loads(stripped)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    fenced = _fenced_object(stripped)
    if fenced is not None:
        return fenced
    decoder = json.JSONDecoder()
    for index, char in enumerate(stripped):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(stripped[index:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _normalise(value: Any, rules: list[str] | tuple[str, ...]) -> Any:
    if not isinstance(value, str):
        return value
    text = value
    if "whitespace" in rules:
        text = re.sub(r"\s+", " ", text).strip()
    if "punctuation" in rules:
        text = re.sub(r"[^\w\s]", "", text)
    if "lower" in rules:
        text = text.lower()
    return text


def _compare(rule: dict[str, Any], expected: Any, actual: Any) -> tuple[bool, str]:
    kind = str(rule.get("kind", "exact"))
    case_insensitive = bool(rule.get("case_insensitive", False))
    normalize = rule.get("normalize", DEFAULT_NORMALIZE)
    if isinstance(normalize, str):
        normalize = [normalize]
    if not isinstance(normalize, list):
        normalize = list(DEFAULT_NORMALIZE)

    def norm(value: Any) -> Any:
        value = _normalise(value, normalize)
        if case_insensitive and isinstance(value, str):
            return value.lower()
        return value

    if kind == "exact":
        return norm(expected) == norm(actual), "exact match"
    if kind == "set":
        expected_set = {json.dumps(norm(item), sort_keys=True) for item in _as_list(expected)}
        actual_set = {json.dumps(norm(item), sort_keys=True) for item in _as_list(actual)}
        return expected_set == actual_set, "set match"
    if kind == "slot_map":
        expected_map = expected if isinstance(expected, dict) else {}
        actual_map = actual if isinstance(actual, dict) else {}
        wanted = {key: norm(value) for key, value in expected_map.items()}
        got = {key: norm(value) for key, value in actual_map.items()}
        return wanted == got, "slot map match"
    if kind == "regex":
        pattern = str(rule.get("pattern", ""))
        if not pattern:
            raise JudgeError("A regex rule needs a pattern.", hint="Set fields.<name>.pattern.")
        target = actual if isinstance(actual, str) else json.dumps(actual)
        flags = re.IGNORECASE if case_insensitive else 0
        return re.search(pattern, target, flags) is not None, f"matches /{pattern}/"
    if kind == "contains":
        needle = rule.get("value", expected)
        haystack = actual if isinstance(actual, str) else json.dumps(actual)
        needle_text = needle if isinstance(needle, str) else json.dumps(needle)
        if case_insensitive:
            ok = needle_text.lower() in haystack.lower()
        else:
            ok = needle_text in haystack
        return ok, f"contains {needle_text!r}"
    raise JudgeError(f"Unknown judge comparison kind '{kind}'.")


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple, set)) else [value]


@dataclass
class RuleJudge:
    """Field-by-field comparison driven by ``judges/<name>.yaml``."""

    name: str
    rules: dict[str, Any]
    source: str = "rule"

    def score(self, sample: dict[str, Any], prediction: str) -> dict[str, Any]:
        fields = self.rules.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise JudgeError("The judge defines no fields.", hint="Add fields.<name>.kind.")
        actual_object = parse_first_json_object(prediction)
        if actual_object is None:
            return {
                "passed": False,
                "score": 0.0,
                "reason": "The output is not a JSON object, so no field could be checked.",
                "details": {
                    "expected": {name: sample.get(name) for name in fields},
                    "actual": None,
                    "raw": (prediction or "")[:400],
                },
            }

        mismatches: list[str] = []
        checks: dict[str, Any] = {}
        for name, rule in fields.items():
            rule = rule if isinstance(rule, dict) else {"kind": "exact"}
            expected = sample.get(name)
            if name not in actual_object:
                mismatches.append(f"{name} is missing")
                checks[name] = {"status": "missing", "expected": expected}
                continue
            actual = actual_object.get(name)
            ok, description = _compare(rule, expected, actual)
            checks[name] = {
                "status": "pass" if ok else "fail",
                "expected": expected,
                "actual": actual,
                "rule": str(rule.get("kind", "exact")),
                "detail": description,
            }
            if not ok:
                mismatches.append(f"{name} mismatch")

        passed = not mismatches
        reason = "All judged fields match." if passed else "; ".join(mismatches) + "."
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "reason": reason,
            "details": {
                "expected": {name: sample.get(name) for name in fields},
                "actual": actual_object,
                "checks": checks,
            },
        }


@dataclass
class PluginJudge:
    """A ``judges/<name>.py`` module exposing ``score(sample, prediction)``."""

    name: str
    module: Any
    source: str = "plugin"

    def score(self, sample: dict[str, Any], prediction: str) -> dict[str, Any]:
        result = self.module.score(sample, prediction)
        if not isinstance(result, dict) or "passed" not in result:
            raise JudgeError(
                f"Judge plugin '{self.name}' did not return a Score with a 'passed' key."
            )
        details = result.get("details")
        return {
            "passed": bool(result.get("passed")),
            "score": float(result.get("score", 1.0 if result.get("passed") else 0.0)),
            "reason": str(result.get("reason", "")),
            "details": details if isinstance(details, dict) else {},
        }


def _load_plugin(path: Path, name: str) -> PluginJudge:
    spec = importlib.util.spec_from_file_location(f"distill_studio_judge_{name}", path)
    if spec is None or spec.loader is None:
        raise JudgeError(f"Cannot load judge plugin: {path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - surface any import-time failure
        raise JudgeError(f"Judge plugin '{name}' failed to import: {exc}") from exc
    if not callable(getattr(module, "score", None)):
        raise JudgeError(f"Judge plugin '{name}' does not define score(sample, prediction).")
    return PluginJudge(name=name, module=module)


def _entry_point_judge(name: str) -> PluginJudge | None:
    from importlib.metadata import entry_points

    try:
        candidates = entry_points(group="distill_studio.judge")
    except TypeError:  # pragma: no cover - Python 3.9 fallback
        candidates = entry_points().get("distill_studio.judge", [])  # type: ignore[attr-defined]
    for entry in candidates:
        if entry.name != name:
            continue
        module = entry.load()

        class _Entry:
            score = staticmethod(module.score if hasattr(module, "score") else module)

        return PluginJudge(name=name, module=_Entry)
    return None


def load_judge(pack: DomainPack) -> RuleJudge | PluginJudge:
    """Load the pack's default judge (plugin first, then the YAML rule judge)."""
    name = pack.judge_name
    if not name:
        raise JudgeError(
            "The domain pack names no default judge.",
            hint="Set `judge: <name>` in domain.yaml.",
        )
    plugin_path = pack.root / "judges" / f"{name}.py"
    if plugin_path.is_file():
        return _load_plugin(plugin_path, name)
    entry = _entry_point_judge(name)
    if entry is not None:
        return entry
    rules = pack.judge_rules
    if not rules:
        raise JudgeError(
            f"Judge '{name}' has no rules.",
            hint=f"Add judges/{name}.yaml with a `fields` mapping.",
        )
    if not isinstance(rules.get("fields"), dict) or not rules["fields"]:
        raise JudgeError(
            f"Judge '{name}' defines no `fields`.",
            hint="Add fields.<name>.kind to the judge YAML.",
        )
    return RuleJudge(name=name, rules=rules)


def load_named_judge(pack: DomainPack, name: str) -> RuleJudge | PluginJudge:
    """Load a judge by name (plugin, entry point or ``judges/<name>.yaml``)."""
    if name == pack.judge_name:
        return load_judge(pack)
    plugin_path = pack.root / "judges" / f"{name}.py"
    if plugin_path.is_file():
        return _load_plugin(plugin_path, name)
    entry = _entry_point_judge(name)
    if entry is not None:
        return entry
    rules_path = pack.root / "judges" / f"{name}.yaml"
    if rules_path.is_file():
        try:
            rules = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise JudgeError(f"Cannot read judge '{name}': {exc}") from exc
        if isinstance(rules, dict) and isinstance(rules.get("fields"), dict):
            return RuleJudge(name=name, rules=rules)
        raise JudgeError(
            f"Judge '{name}' defines no `fields`.",
            hint="Add fields.<name>.kind to the judge YAML.",
        )
    raise JudgeError(
        f"Unknown judge '{name}'.",
        hint=f"Add judges/{name}.yaml or use 'rule' or 'llm'.",
    )


def score_prediction(judge: Any, sample: dict[str, Any], prediction: str) -> dict[str, Any]:
    """Score one prediction through the judge and normalise the result."""
    return judge.score(sample, prediction)
