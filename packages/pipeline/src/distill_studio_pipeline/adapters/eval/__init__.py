"""Evaluation targets that run beside the pipeline instead of in the cloud.

``line`` talks to the project's local inference gateway over the
OpenAI-compatible ``/v1/chat/completions`` API; ``local`` loads a transformers
checkpoint in-process. Both are wired into :mod:`distill_studio_pipeline.stages.eval`
and share the provider error contract so a single failing question is a failed
prediction and a run of failures stops with ``provider_consecutive_errors``.
"""

from __future__ import annotations

__all__ = ["line", "local"]
