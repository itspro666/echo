"""The evaluation harness has to be trustworthy before its numbers mean anything.

It cannot measure the real provider here (no API key), so these tests exercise
the scoring on synthetic outcomes and the pipeline with a stub provider. What is
verified is that the arithmetic, the matching rules and the failure paths are
right — not that the prompt performs well.
"""

import asyncio
import json
from pathlib import Path

import pytest

from app.core.config import settings
from app.core.errors import ProviderError
from app.models.memory import MEMORY_TYPES
from app.services.memory_engine import evaluation
from app.services.memory_engine.evaluation import (
    DEFAULT_CASES,
    ExpectedMemory,
    ExtractedMemory,
    LabelledCase,
    evaluate,
    load_cases,
    main,
    match_memories,
    matches,
)

FIXTURE = Path(__file__).parent / "fixtures" / "extraction_cases.json"


def extracted(content: str, memory_type: str = "goal") -> ExtractedMemory:
    return ExtractedMemory(
        content=content,
        memory_type=memory_type,
        importance=0.7,
        confidence=0.7,
        evidence=content,
        tags=[],
    )


def expectation(memory_type: str = "goal", *phrases: str) -> ExpectedMemory:
    return ExpectedMemory(memory_type=memory_type, must_include=tuple(phrases))


class StubProvider:
    """Returns canned extraction JSON, and records which messages it saw."""

    def __init__(
        self,
        payloads: dict[str, list[dict]] | None = None,
        error: Exception | None = None,
    ):
        self.payloads = payloads or {}
        self.error = error
        self.seen: list[str] = []

    async def generate_structured_output(self, messages, schema, *, model=None):
        source = messages[-1].content
        self.seen.append(source)
        if self.error is not None:
            raise self.error
        for message, memories in self.payloads.items():
            if message in source:
                return {"memories": memories}
        return {"memories": []}


def record(content: str, memory_type: str = "goal", evidence: str | None = None) -> dict:
    return {
        "content": content,
        "memory_type": memory_type,
        "importance": 0.7,
        "confidence": 0.7,
        "evidence": evidence if evidence is not None else content,
        "tags": [],
    }


class TestMatching:
    def test_requires_the_labelled_type(self):
        assert matches(extracted("Is learning Python", "goal"), expectation("goal", "python"))
        assert not matches(
            extracted("Is learning Python", "goal"), expectation("preference", "python")
        )

    def test_requires_every_labelled_phrase(self):
        expected = expectation("goal", "python", "backend")
        assert matches(extracted("Is learning Python to become a backend developer"), expected)
        assert not matches(extracted("Is learning Python"), expected)

    def test_ignores_case_and_extra_whitespace(self):
        expected = expectation("preference", "dark mode")
        assert matches(extracted("Prefers   DARK   mode", "preference"), expected)

    def test_matching_is_one_to_one(self):
        extracted_memories = [
            extracted("Is learning Python", "goal"),
            extracted("Is learning Python for backend work", "goal"),
        ]
        matched, unmatched_extracted, unmatched_expected = match_memories(
            extracted_memories, (expectation("goal", "python"),)
        )

        assert len(matched) == 1
        assert len(unmatched_extracted) == 1
        assert unmatched_expected == []


class TestReportArithmetic:
    def outcomes(self, cases, results):
        report = evaluation.EvaluationReport(outcomes=[])
        for case, (extracted_memories, gate) in zip(cases, results, strict=True):
            matched, unmatched_extracted, unmatched_expected = match_memories(
                extracted_memories, case.expected
            )
            report.outcomes.append(
                evaluation.CaseOutcome(
                    case_id=case.id,
                    reached_provider=gate,
                    gate_said_worth_remembering=gate,
                    expects_memory=case.expects_memory,
                    extracted=extracted_memories,
                    matched=matched,
                    unmatched_extracted=unmatched_extracted,
                    unmatched_expected=unmatched_expected,
                )
            )
        return report

    def test_perfect_run_scores_one(self):
        cases = [LabelledCase("a", "msg", "r", (expectation("goal", "python"),))]
        report = self.outcomes(cases, [([extracted("Is learning Python")], True)])

        assert report.precision == 1.0
        assert report.recall == 1.0
        assert report.f1 == 1.0
        assert report.eligibility_accuracy == 1.0

    def test_extra_memories_cost_precision(self):
        cases = [LabelledCase("a", "msg", "r", (expectation("goal", "python"),))]
        report = self.outcomes(
            cases,
            [([extracted("Is learning Python"), extracted("Prefers tea", "preference")], True)],
        )

        assert report.precision == 0.5
        assert report.recall == 1.0
        assert report.false_positives == 1

    def test_missing_memories_cost_recall(self):
        cases = [LabelledCase("a", "msg", "r", (expectation("goal", "python"),))]
        report = self.outcomes(cases, [([], True)])

        assert report.precision == 0.0
        assert report.recall == 0.0

    def test_a_gate_block_is_attributed_to_the_gate(self):
        cases = [LabelledCase("a", "msg", "r", (expectation("goal", "python"),))]
        report = self.outcomes(cases, [([], False)])

        assert report.recall == 0.0
        assert [outcome.case_id for outcome in report.gate_missed] == ["a"]
        assert report.eligibility_accuracy == 0.0

    def test_an_empty_label_needs_no_extraction(self):
        cases = [LabelledCase("a", "msg", "r", ())]
        report = self.outcomes(cases, [([], False)])

        assert report.eligibility_accuracy == 1.0
        assert report.precision == 0.0  # nothing was extracted, so nothing was right

    def test_summary_dict_is_json_serialisable(self):
        cases = [LabelledCase("a", "msg", "r", (expectation("goal", "python"),))]
        report = self.outcomes(cases, [([extracted("Is learning Python")], True)])

        payload = report.as_dict()
        json.dumps(payload)
        assert payload["matched"] == 1
        assert payload["false_negatives"] == 0


class TestPipeline:
    def test_the_gate_blocks_small_talk_without_calling_the_provider(self):
        provider = StubProvider()
        cases = [
            LabelledCase("smalltalk", "hey there, how's it going?", "r", ()),
            LabelledCase(
                "goal",
                "I'm learning Python to become a backend developer.",
                "r",
                (expectation("goal", "python"),),
            ),
        ]

        report = asyncio.run(evaluate(provider, cases))

        assert len(provider.seen) == 1
        assert "hey there" not in provider.seen[0]
        assert report.outcomes[0].reached_provider is False
        assert report.outcomes[1].reached_provider is True

    def test_a_correct_extraction_is_scored_as_a_match(self):
        provider = StubProvider(
            {
                "learning Python": [
                    record(
                        "Is learning Python to become a backend developer",
                        evidence="learning Python to become a backend developer",
                    )
                ]
            }
        )
        cases = [
            LabelledCase(
                "goal",
                "I'm learning Python to become a backend developer.",
                "r",
                (expectation("goal", "python", "backend"),),
            )
        ]

        report = asyncio.run(evaluate(provider, cases))

        assert report.matched_total == 1
        assert report.precision == 1.0
        assert report.recall == 1.0

    def test_a_provider_error_is_recorded_not_swallowed(self):
        provider = StubProvider(error=ProviderError("the provider is down"))
        cases = [
            LabelledCase(
                "goal",
                "I'm learning Python to become a backend developer.",
                "r",
                (expectation("goal", "python"),),
            )
        ]

        report = asyncio.run(evaluate(provider, cases))

        assert report.outcomes[0].error == "the provider is down"
        assert [outcome.case_id for outcome in report.errors] == ["goal"]
        assert report.recall == 0.0

    def test_unvalidated_provider_output_raises_rather_than_scoring(self):
        """Validation lives in the pipeline; the evaluator must not hide a bad response."""
        provider = StubProvider({"learning Python": [{"content": "no evidence field"}]})
        cases = [
            LabelledCase("goal", "I'm learning Python to become a backend developer.", "r", ())
        ]

        report = asyncio.run(evaluate(provider, cases))

        assert report.outcomes[0].error is not None
        assert report.outcomes[0].extracted == []


class TestLabelledSet:
    def test_the_shipped_set_loads_and_is_well_formed(self):
        cases = load_cases(FIXTURE)

        assert len(cases) >= 20
        assert len({case.id for case in cases}) == len(cases)
        assert all(case.rationale.strip() for case in cases)
        assert any(case.expects_memory for case in cases)
        assert any(not case.expects_memory for case in cases)

    def test_every_expectation_uses_a_supported_type_and_a_real_phrase(self):
        for case in load_cases(FIXTURE):
            for item in case.expected:
                assert item.memory_type in MEMORY_TYPES, case.id
                assert item.must_include, case.id
                assert all(phrase.strip() for phrase in item.must_include), case.id

    def test_the_default_path_points_at_the_shipped_set(self):
        assert DEFAULT_CASES == FIXTURE.resolve()
        assert load_cases(DEFAULT_CASES)

    def test_malformed_sets_are_rejected(self, tmp_path):
        def write(payload) -> Path:
            path = tmp_path / "cases.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            return path

        with pytest.raises(ValueError):
            load_cases(write([]))
        with pytest.raises(ValueError):
            load_cases(write([{"id": "a", "message": "m", "rationale": "r"}]))
        with pytest.raises(ValueError):
            load_cases(
                write(
                    [
                        {"id": "a", "message": "m", "rationale": "r", "expected": []},
                        {"id": "a", "message": "m2", "rationale": "r", "expected": []},
                    ]
                )
            )


class TestCommandLine:
    def test_refuses_to_score_without_a_provider_key(self, monkeypatch, capsys):
        # An OpenAI provider with no key is the "nothing to call" case; the
        # default is now local Ollama, which needs no key at all.
        monkeypatch.setattr(settings, "ai_provider", "openai")
        monkeypatch.setattr(settings, "openai_api_key", "")

        exit_code = main(["--cases", str(FIXTURE)])

        assert exit_code == 2
        assert "fabricated result" in capsys.readouterr().err

    def test_runs_against_a_stub_provider(self, monkeypatch, capsys):
        monkeypatch.setattr(settings, "openai_api_key", "sk-test")
        provider = StubProvider()
        monkeypatch.setattr("app.providers.registry.get_ai_provider", lambda: provider)

        exit_code = main(["--cases", str(FIXTURE), "--json"])

        assert exit_code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["cases"] == 21
        assert payload["precision"] == 0.0  # the stub extracts nothing
        assert payload["recall"] == 0.0

    def test_fails_when_a_threshold_is_missed(self, monkeypatch, capsys):
        monkeypatch.setattr(settings, "openai_api_key", "sk-test")
        monkeypatch.setattr("app.providers.registry.get_ai_provider", lambda: StubProvider())

        exit_code = main(["--cases", str(FIXTURE), "--min-recall", "0.9"])

        assert exit_code == 1
        assert "below 0.9" in capsys.readouterr().err
