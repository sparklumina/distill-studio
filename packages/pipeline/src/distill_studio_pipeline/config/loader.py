"""Strict YAML loader for ``distill.yaml``.

Deliberate restrictions, all mapped to structured errors:

- duplicate mapping keys are rejected with the line number of the second copy;
- anchors, aliases and merge keys are rejected (the contract stays flat and
  cloneable, and resolving aliases would hide shared structure);
- multi-document streams and non-mapping roots are rejected;
- syntax errors are reported with a 1-based line and column.

``${ENV}`` placeholders are ordinary strings here: they are neither resolved nor
read. Environment lookup belongs to the components that consume the config.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

import yaml
from yaml.events import AliasEvent

MERGE_TAG = "tag:yaml.org,2002:merge"


class StrictYamlError(Exception):
    """A structured strict-YAML failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        hint: str = "",
        line: int | None = None,
        column: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.line = line
        self.column = column

    def as_error(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "field_path": None,
            "did_you_mean": None,
            "line": self.line,
            "column": self.column,
        }


def _anchor_error(kind: str, mark: Any) -> StrictYamlError:
    line = mark.line + 1
    column = mark.column + 1
    return StrictYamlError(
        "yaml_alias_not_allowed",
        f"YAML {kind} are not allowed (line {line}).",
        hint=(
            "Anchors, aliases and merge keys are rejected so every value is explicit; "
            "write the value out in full."
        ),
        line=line,
        column=column,
    )


class StrictLoader(yaml.SafeLoader):
    """SafeLoader that refuses anchors, aliases, merge keys and duplicate keys."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(AliasEvent):
            raise _anchor_error("aliases", self.peek_event().start_mark)
        event = self.peek_event()
        if getattr(event, "anchor", None):
            raise _anchor_error(f"anchors ('&{event.anchor}')", event.start_mark)
        return super().compose_node(parent, index)

    def flatten_mapping(self, node: Any) -> None:
        for key_node, _ in getattr(node, "value", []):
            if getattr(key_node, "tag", None) == MERGE_TAG or getattr(
                key_node, "value", None
            ) == "<<":
                raise _anchor_error("merge keys ('<<')", key_node.start_mark)
        super().flatten_mapping(node)

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        self.flatten_mapping(node)
        mapping: dict[Any, Any] = {}
        first_line: dict[Any, int] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError as exc:
                line = key_node.start_mark.line + 1
                raise StrictYamlError(
                    "yaml_unsupported_key",
                    f"Mapping keys must be scalars (line {line}).",
                    hint="Use a plain string key.",
                    line=line,
                    column=key_node.start_mark.column + 1,
                ) from exc
            line = key_node.start_mark.line + 1
            if key in mapping:
                raise StrictYamlError(
                    "duplicate_key",
                    (
                        f"Duplicate key '{key}' at line {line}; "
                        f"it was first defined at line {first_line[key]}."
                    ),
                    hint="Keep exactly one definition of the key and remove the duplicate.",
                    line=line,
                    column=key_node.start_mark.column + 1,
                )
            first_line[key] = line
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def _normalise_scalars(value: Any) -> Any:
    """Convert non-JSON scalar types (dates, bytes) to plain JSON-friendly values."""
    if isinstance(value, dict):
        return {str(key): _normalise_scalars(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_normalise_scalars(child) for child in value]
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def load_yaml_text(text: str) -> Any:
    """Parse strict YAML from *text* and return the root mapping."""
    try:
        data = yaml.load(text, Loader=StrictLoader)  # noqa: S506 - SafeLoader subclass
    except StrictYamlError:
        raise
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
        problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        line = mark.line + 1 if mark is not None else None
        column = mark.column + 1 if mark is not None else None
        message = str(exc)
        if "expected a single document in the stream" in message:
            raise StrictYamlError(
                "yaml_multi_document",
                "Multiple YAML documents are not allowed; keep one mapping per file.",
                hint="Remove the '---' document separators and merge the content.",
                line=line,
                column=column,
            ) from exc
        location = f"line {line}" if line is not None else "an unknown line"
        raise StrictYamlError(
            "yaml_syntax_error",
            f"YAML syntax error near {location}: {problem}",
            hint="Fix the YAML syntax; see the reported line and column.",
            line=line,
            column=column,
        ) from exc

    if data is None:
        raise StrictYamlError(
            "yaml_empty",
            "The configuration file is empty.",
            hint="Start with 'project: <name>' and 'version: 1'.",
            line=1,
            column=1,
        )
    if not isinstance(data, dict):
        raise StrictYamlError(
            "yaml_root_not_mapping",
            "The configuration root must be a mapping.",
            hint="Start the file with 'project: <name>'.",
            line=1,
            column=1,
        )
    return _normalise_scalars(data)


def load_yaml_file(path: str | Path) -> Any:
    """Read *path* and parse it as strict YAML."""
    return load_yaml_text(Path(path).read_text(encoding="utf-8"))
