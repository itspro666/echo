"""Output limits for local models, in one place.

A local model will happily write a thousand tokens of prose when the caller
needed three lines, and every extra token costs latency on a CPU. Each task has
a default ceiling here; a caller can raise or lower it per request, and nothing
else in the application hard-codes a number.
"""

from __future__ import annotations

# Starting limits. Extraction and classification must be able to close their
# JSON, so those are sized for a complete object rather than a short phrase.
TASK_OUTPUT_LIMITS: dict[str, int] = {
    "extraction": 256,
    "classification": 128,
    "entities": 256,
    "summary": 256,
    "response": 512,
    "long_summary": 768,
}

DEFAULT_TASK = "response"

# Nothing is allowed to ask for an unbounded answer: 2048 is a ceiling, not a target.
MAX_OUTPUT_LIMIT = 2048


def output_limit(task: str = DEFAULT_TASK, override: int | None = None) -> int:
    """Tokens to allow for one request, from the task default or an explicit value."""
    if override is not None:
        if override <= 0:
            raise ValueError("an output limit must be a positive number of tokens")
        return min(override, MAX_OUTPUT_LIMIT)
    return TASK_OUTPUT_LIMITS.get(task, TASK_OUTPUT_LIMITS[DEFAULT_TASK])
