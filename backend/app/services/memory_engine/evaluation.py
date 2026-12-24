"""Offline evaluation of provider-assisted memory extraction.

The extraction pipeline is two stages: a deterministic eligibility gate
(`classify`) decides whether a message is about the user at all, then the
provider rewrites it into structured memories. This module measures both stages
against a labelled set of messages, so a prompt or threshold change can be
judged instead of guessed at.

Definitions, so the numbers mean something specific:

- **precision** = matched memories / memories the provider produced. A memory
  matches a labelled expectation when its type is equal and every `must_include`
  phrase appears in its content (case-insensitive). Matching is one-to-one.
- **recall** = matched memories / memories the label expects.
- **eligibility accuracy** = cases where the gate's yes/no decision agreed with
  the label. A case the gate blocks costs recall without costing precision, and
  is reported separately as `gate_missed` so the loss can be attributed to the
  right stage.

It needs no database and writes nothing. Running it against the real provider
requires `ECHO_OPENAI_API_KEY`; without one it refuses rather than reporting a
score for a pipeline it never exercised.

The shipped corpus (`tests/fixtures/extraction_cases.json`) is an initial,
hand-authored, indicative set of 21 messages, not real traffic; see
`tests/fixtures/README.md`. A score from it shows whether a change moved in the
right direction, not how good extraction is in production.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app.core.errors import ProviderError
from app.services.memory_engine.extraction import (
    ExtractedMemory,
    classify,
    extract_structured_memories,
)

DEFAULT_CASES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "extraction_cases.json"


@dataclass(frozen=True)
class ExpectedMemory:
    """One memory the label says should be extracted from a message."""

    memory_type: str
    must_include: tuple[str, ...]


@dataclass(frozen=True)
class LabelledCase:
    """One message and what the pipeline should do with it."""

    id: str
    message: str
    rationale: str
    expected: tuple[ExpectedMemory, ...] = ()

    @property
    def expects_memory(self) -> bool:
        return bool(self.expected)


@dataclass
class CaseOutcome:
    case_id: str
    reached_provider: bool
    gate_said_worth_remembering: bool
    expects_memory: bool = False
    extracted: list[ExtractedMemory] = field(default_factory=list)
    matched: list[tuple[ExtractedMemory, ExpectedMemory]] = field(default_factory=list)
    unmatched_extracted: list[ExtractedMemory] = field(default_factory=list)
    unmatched_expected: list[ExpectedMemory] = field(default_factory=list)
    error: str | None = None

    @property
    def gate_missed(self) -> bool:
        """The gate blocked a message that the label says held a memory."""
        return not self.gate_said_worth_remembering and self.expects_memory

    @property
    def eligibility_agreed(self) -> bool:
        return self.gate_said_worth_remembering == self.expects_memory


def _normalise(text: str) -> str:
    return " ".join(text.split()).casefold()


def matches(extracted: ExtractedMemory, expected: ExpectedMemory) -> bool:
    """A match needs the labelled type and every labelled phrase in the content."""
    if extracted.memory_type != expected.memory_type:
        return False
    content = _normalise(extracted.content)
    return all(_normalise(phrase) in content for phrase in expected.must_include)


def match_memories(
    extracted: list[ExtractedMemory],
    expected: tuple[ExpectedMemory, ...],
) -> tuple[
    list[tuple[ExtractedMemory, ExpectedMemory]],
    list[ExtractedMemory],
    list[ExpectedMemory],
]:
    """Greedy one-to-one matching, so a single extraction cannot satisfy two labels."""
    remaining = list(expected)
    matched: list[tuple[ExtractedMemory, ExpectedMemory]] = []
    unmatched_extracted: list[ExtractedMemory] = []

    for memory in extracted:
        for index, expectation in enumerate(remaining):
            if matches(memory, expectation):
                matched.append((memory, expectation))
                remaining.pop(index)
                break
        else:
            unmatched_extracted.append(memory)

    return matched, unmatched_extracted, remaining


@dataclass
class EvaluationReport:
    outcomes: list[CaseOutcome]

    @property
    def extracted_total(self) -> int:
        return sum(len(outcome.extracted) for outcome in self.outcomes)

    @property
    def expected_total(self) -> int:
        return sum(
            len(outcome.unmatched_expected) + len(outcome.matched) for outcome in self.outcomes
        )

    @property
    def matched_total(self) -> int:
        return sum(len(outcome.matched) for outcome in self.outcomes)

    @property
    def precision(self) -> float:
        return self.matched_total / self.extracted_total if self.extracted_total else 0.0

    @property
    def recall(self) -> float:
        return self.matched_total / self.expected_total if self.expected_total else 0.0

    @property
    def f1(self) -> float:
        if self.precision + self.recall == 0:
            return 0.0
        return 2 * self.precision * self.recall / (self.precision + self.recall)

    @property
    def eligibility_accuracy(self) -> float:
        if not self.outcomes:
            return 0.0
        return sum(1 for outcome in self.outcomes if outcome.eligibility_agreed) / len(
            self.outcomes
        )

    @property
    def gate_missed(self) -> list[CaseOutcome]:
        return [outcome for outcome in self.outcomes if outcome.gate_missed]

    @property
    def false_positives(self) -> int:
        return sum(len(outcome.unmatched_extracted) for outcome in self.outcomes)

    @property
    def errors(self) -> list[CaseOutcome]:
        return [outcome for outcome in self.outcomes if outcome.error]

    def as_dict(self) -> dict:
        return {
            "cases": len(self.outcomes),
            "expected_memories": self.expected_total,
            "extracted_memories": self.extracted_total,
            "matched": self.matched_total,
            "false_positives": self.false_positives,
            "false_negatives": self.expected_total - self.matched_total,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "eligibility_accuracy": round(self.eligibility_accuracy, 4),
            "gate_missed_cases": [outcome.case_id for outcome in self.gate_missed],
            "error_cases": [outcome.case_id for outcome in self.errors],
        }

    def format_report(self) -> str:
        lines = [f"{'case':<34} {'gate':<6} {'got':<4} {'want':<5} {'match':<6} note"]
        for outcome in self.outcomes:
            note = outcome.error or ("gate blocked" if outcome.gate_missed else "")
            lines.append(
                f"{outcome.case_id:<34} "
                f"{'pass' if outcome.gate_said_worth_remembering else 'block':<6} "
                f"{len(outcome.extracted):<4} "
                f"{len(outcome.matched) + len(outcome.unmatched_expected):<5} "
                f"{len(outcome.matched):<6} {note}"
            )
        summary = self.as_dict()
        lines.append("")
        lines.append(
            "precision {precision} | recall {recall} | f1 {f1} "
            "| eligibility {eligibility_accuracy}".format(**summary)
        )
        lines.append(
            "cases {cases} | expected {expected_memories} | extracted {extracted_memories} "
            "| matched {matched} | false positives {false_positives} "
            "| false negatives {false_negatives}".format(**summary)
        )
        return "\n".join(lines)


async def evaluate(provider, cases: list[LabelledCase]) -> EvaluationReport:
    """Run the production pipeline over the labelled set and score it."""
    report = EvaluationReport(outcomes=[])

    for case in cases:
        signals = classify(case.message)
        outcome = CaseOutcome(
            case_id=case.id,
            reached_provider=False,
            gate_said_worth_remembering=signals.worth_remembering,
            expects_memory=case.expects_memory,
        )

        if signals.worth_remembering:
            outcome.reached_provider = True
            try:
                outcome.extracted = await extract_structured_memories(provider, case.message)
            except ProviderError as exc:
                outcome.error = exc.message

        matched, unmatched_extracted, unmatched_expected = match_memories(
            outcome.extracted, case.expected
        )
        outcome.matched = matched
        outcome.unmatched_extracted = unmatched_extracted
        outcome.unmatched_expected = unmatched_expected
        report.outcomes.append(outcome)

    return report


def load_cases(path: Path) -> list[LabelledCase]:
    """Read and validate a labelled set. Every field is required on purpose."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("the labelled set must be a non-empty JSON array")

    cases: list[LabelledCase] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("every labelled case must be an object")
        for key in ("id", "message", "rationale", "expected"):
            if key not in entry:
                raise ValueError(f"a labelled case is missing '{key}'")
        if entry["id"] in seen:
            raise ValueError(f"duplicate case id: {entry['id']}")
        seen.add(entry["id"])

        expected = tuple(
            ExpectedMemory(
                memory_type=item["memory_type"],
                must_include=tuple(item["must_include"]),
            )
            for item in entry["expected"]
        )
        cases.append(
            LabelledCase(
                id=str(entry["id"]),
                message=str(entry["message"]),
                rationale=str(entry["rationale"]),
                expected=expected,
            )
        )
    return cases


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--min-precision", type=float, default=None)
    parser.add_argument("--min-recall", type=float, default=None)
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args(argv)

    from app.providers.registry import provider_is_ready

    if not provider_is_ready():
        print(
            "the configured AI provider is not usable: this evaluation calls the real "
            "provider, and reporting a score without doing so would be a fabricated result.",
            file=sys.stderr,
        )
        return 2

    from app.providers.registry import get_ai_provider

    cases = load_cases(args.cases)
    report = asyncio.run(evaluate(get_ai_provider(), cases))

    print(json.dumps(report.as_dict(), indent=2) if args.json else report.format_report())

    failed = False
    if args.min_precision is not None and report.precision < args.min_precision:
        print(f"precision {report.precision:.3f} is below {args.min_precision}", file=sys.stderr)
        failed = True
    if args.min_recall is not None and report.recall < args.min_recall:
        print(f"recall {report.recall:.3f} is below {args.min_recall}", file=sys.stderr)
        failed = True
    if report.errors:
        print(f"{len(report.errors)} case(s) failed to extract", file=sys.stderr)
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
