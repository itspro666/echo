# Extraction evaluation fixtures

`extraction_cases.json` is the labelled corpus used by
`app.services.memory_engine.evaluation` to measure provider-assisted memory
extraction.

**It is an initial, indicative dataset, not a benchmark.** The 21 messages were
authored by hand while building the harness, not sampled from real
conversations. Treat any precision or recall it produces as a signal for whether
a prompt or gate change moved in the right direction — not as the product's
measured quality. Growing the set from real traffic is a separate task.

## Shape

```json
{
  "id": "goal-explicit",
  "message": "I'm learning Python because I want to become a backend developer.",
  "rationale": "Why this message is labelled the way it is.",
  "expected": [{ "memory_type": "goal", "must_include": ["python", "backend"] }]
}
```

- `expected: []` means the pipeline should store nothing (small talk, questions,
  third-party facts, hypotheticals, instructions to the assistant).
- A stored memory counts as correct when its type equals `memory_type` and every
  phrase in `must_include` appears in its content, case-insensitively. Matching
  is one-to-one, so one extraction cannot satisfy two expectations.
- Keep `must_include` phrases short and characteristic. A phrase that a correct
  rewrite would not contain turns a good extraction into a false negative.

## Running it

```bash
cd backend
ECHO_OPENAI_API_KEY=... python -m app.services.memory_engine.evaluation \
    --min-precision 0.8 --min-recall 0.8
```

Without a provider key the command exits 2 and reports nothing: a score is only
produced by running the real provider. `--json` prints the summary for tooling.

## Adding cases

Every case needs a unique `id`, a `rationale`, and a `memory_type` drawn from
`MEMORY_TYPES`. `tests/test_extraction_evaluation.py` validates the file, so a
malformed case fails the suite rather than silently skewing a score.
