"""The LLM judge: a provider call, strict parsing, retry, and a disk cache.

The judge sees the same prompt variables as a human reviewer would: the query,
the model prediction and the reference answer. Its answer is untrusted text and
is parsed into ``{passed, score, reason}``; one parse failure is retried once,
and a second failure is scored as ``parse_error`` rather than crashing a run.
Results are cached under ``work_root/cache/judge`` keyed by
``sha256(sample_sha + judge_sha + provider_model)``; cache files never contain
a key or an Authorization header.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..config.models import Config
from ..domain_pack import DomainPack
from ..errors import PipelineError
from ..providers import ProviderClient, ProviderError, resolve_env_reference, resolve_provider
from ..util import (
    canonical_json,
    render_template,
    resolve_under,
    sha256_text,
    write_json_atomic,
)
from . import JudgeError, parse_first_json_object


def _read_template(pack: DomainPack, value: str) -> tuple[str, str]:
    try:
        path = resolve_under(pack.root, value, field="models.judge.prompt_template")
    except PipelineError as exc:
        raise JudgeError(
            exc.message,
            code="invalid_reference",
            hint="Set models.judge.prompt_template to a file inside the domain pack.",
        ) from exc
    if not path.is_file():
        raise JudgeError(
            f"The LLM judge prompt template does not exist: {path}",
            code="invalid_reference",
            hint="Add judges/llm_default.md to the domain pack.",
        )
    try:
        return path.read_text(encoding="utf-8"), str(path)
    except OSError as exc:
        raise JudgeError(f"Cannot read the LLM judge prompt template: {exc}") from exc


def _read_rules(pack: DomainPack, prompt_path: Path) -> dict[str, Any]:
    rules_path = prompt_path.with_suffix(".yaml")
    if not rules_path.is_file():
        return {}
    try:
        value = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise JudgeError(f"Cannot read the LLM judge rules: {exc}") from exc
    return value if isinstance(value, dict) else {}


def _score_payload(value: Any) -> tuple[bool, float, str] | None:
    if not isinstance(value, dict):
        return None
    passed = value.get("passed")
    score = value.get("score")
    reason = value.get("reason")
    if not isinstance(passed, bool):
        return None
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    if not 0.0 <= float(score) <= 1.0:
        return None
    if not isinstance(reason, str):
        return None
    return passed, float(score), reason


@dataclass
class LLMJudge:
    """Deterministic wrapper around a configured provider judge."""

    name: str
    client: ProviderClient
    provider_name: str
    model: str
    template: str
    rules: dict[str, Any]
    cache_dir: Path | None = None
    temperature: float = 0.0
    max_tokens: int = 256
    source: str = "llm"
    calls: int = 0
    cached: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_estimate: float | None = None
    parse_errors: int = 0
    judge_sha: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    # -- helpers --------------------------------------------------------
    def _variables(self, sample: dict[str, Any], prediction: str) -> dict[str, str]:
        reference = canonical_json(
            {key: sample[key] for key in ("intent", "slots") if key in sample}
        )
        return {
            "query": str(sample.get("text", "")),
            "prediction": prediction,
            "reference": reference,
        }

    def _cache_key(
        self, sample: dict[str, Any], prediction: str
    ) -> tuple[str, str]:
        sample_sha = sha256_text(
            canonical_json({"sample": sample, "prediction": prediction})
        )
        key = sha256_text(sample_sha + self.judge_sha + self.model)
        return key, sample_sha

    def _read_cache(self, key: str) -> dict[str, Any] | None:
        if self.cache_dir is None:
            return None
        path = self.cache_dir / f"{key}.json"
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        score = _score_payload(value)
        if score is None:
            return None
        passed, numeric, reason = score
        return {
            "passed": passed,
            "score": numeric,
            "reason": reason,
            "details": {"cached": True, "judge_sha": self.judge_sha},
        }

    def _write_cache(self, key: str, result: dict[str, Any], model: str) -> None:
        if self.cache_dir is None:
            return
        payload = {
            "passed": result["passed"],
            "score": result["score"],
            "reason": result["reason"],
            "provider": self.provider_name,
            "model": model,
            "judge_sha": self.judge_sha,
        }
        if result.get("details", {}).get("parse_error"):
            payload["parse_error"] = True
        try:
            write_json_atomic(self.cache_dir / f"{key}.json", payload)
        except OSError:
            return

    def _accumulate(self, response: dict[str, Any]) -> None:
        usage = response.get("usage") or {}
        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.completion_tokens += int(usage.get("completion_tokens") or 0)
        cost = response.get("cost_estimate")
        if cost is None:
            self.cost_estimate = None
        elif self.cost_estimate is not None:
            self.cost_estimate = round(self.cost_estimate + float(cost), 8)

    # -- public API -----------------------------------------------------
    def score(self, sample: dict[str, Any], prediction: str) -> dict[str, Any]:
        if self.client.spec.mock:
            return self._mock_score(sample, prediction)
        key, _sample_sha = self._cache_key(sample, prediction)
        cached = self._read_cache(key)
        if cached is not None:
            self.cached += 1
            return cached

        variables = self._variables(sample, prediction)
        prompt = render_template(self.template, variables)
        last_raw = ""
        for attempt in range(2):
            self.calls += 1
            try:
                response = self.client.chat(
                    [{"role": "user", "content": prompt}],
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                )
            except ProviderError:
                raise
            self._accumulate(response)
            last_raw = str(response.get("text") or "")
            parsed = parse_first_json_object(last_raw)
            score = _score_payload(parsed)
            if score is not None:
                passed, numeric, reason = score
                result = {
                    "passed": passed,
                    "score": numeric,
                    "reason": reason,
                    "details": {
                        "parse_error": False,
                        "attempts": attempt + 1,
                        "judge_sha": self.judge_sha,
                    },
                }
                self._write_cache(key, result, str(response.get("model") or self.model))
                return result

        self.parse_errors += 1
        result = {
            "passed": False,
            "score": 0.0,
            "reason": "parse_error",
            "details": {
                "parse_error": True,
                "attempts": 2,
                "raw": last_raw[:400],
                "judge_sha": self.judge_sha,
            },
        }
        self._write_cache(key, result, self.model)
        return result

    def _mock_score(self, sample: dict[str, Any], prediction: str) -> dict[str, Any]:
        self.calls += 1
        actual = parse_first_json_object(prediction)
        expected_intent = sample.get("intent")
        expected_slots = sample.get("slots") if isinstance(sample.get("slots"), dict) else {}
        passed = (
            isinstance(actual, dict)
            and actual.get("intent") == expected_intent
            and (actual.get("slots") if isinstance(actual.get("slots"), dict) else {})
            == expected_slots
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "reason": (
                "Mock judge: the prediction matches the reference intent and slots."
                if passed
                else "Mock judge: the prediction differs from the reference."
            ),
            "details": {"mock": True, "judge_sha": self.judge_sha},
        }

    def summary(self) -> dict[str, Any]:
        return {
            "kind": "llm",
            "provider": self.provider_name,
            "model": self.model,
            "calls": self.calls,
            "cached": self.cached,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_estimate": self.cost_estimate,
            "parse_errors": self.parse_errors,
            "judge_sha": self.judge_sha,
        }


def build_llm_judge(
    config: Config,
    pack: DomainPack,
    work_root: Path,
    *,
    env: Mapping[str, str] | None = None,
) -> LLMJudge:
    """Resolve ``models.judge`` into a ready LLM judge."""
    judge = config.models.judge
    template_value = judge.prompt_template
    if not template_value or not template_value.strip():
        raise JudgeError(
            "The LLM judge needs a prompt template.",
            code="missing_key",
            hint=(
                "Set models.judge.prompt_template, for example "
                "judges/llm_default.md, and models.judge.kind: llm."
            ),
        )
    template, template_path = _read_template(pack, template_value)
    rules = _read_rules(pack, Path(template_path))
    spec = resolve_provider(config, "judge", None, env=env)
    environ = os.environ if env is None else env
    if spec.mock:
        model = "mock"
    else:
        model = resolve_env_reference(
            spec.model, env=environ, field="model", provider=spec.name
        )
    judge_sha = sha256_text(template + "\n" + canonical_json(rules))
    return LLMJudge(
        name="llm",
        client=ProviderClient(spec, env=environ),
        provider_name=spec.name,
        model=model,
        template=template,
        rules=rules,
        cache_dir=work_root / "cache" / "judge",
        temperature=0.0,
        max_tokens=int(judge.max_tokens),
        cost_estimate=0.0 if spec.pricing else None,
        judge_sha=judge_sha,
    )


__all__ = ["LLMJudge", "build_llm_judge"]
