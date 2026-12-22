"""Turning a conversation turn into candidate memories.

The extraction step is provider-driven (a structured JSON call), but the rules
that decide what is worth remembering, and how much to trust it, are local and
testable. Nothing here writes to the database.
"""

import re
from dataclasses import dataclass

FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'd|i'll|my|me|mine|myself)\b", re.I)
GOAL_PATTERN = re.compile(r"\b(goal|aim|plan|want to become|trying to|working towards)\b", re.I)
PREFERENCE_PATTERN = re.compile(
    r"\b(prefer|like|love|hate|dislike|favourite|favorite|enjoy)\b", re.I
)
PROGRESS_PATTERN = re.compile(
    r"\b(completed|finished|learned|learnt|started|progress|finished)\b", re.I
)
DECISION_PATTERN = re.compile(r"\b(decided|chose|will go with|settled on|committed to)\b", re.I)

TRIVIAL = {
    "hi",
    "hello",
    "hey",
    "thanks",
    "thank you",
    "ok",
    "okay",
    "cool",
    "bye",
    "good morning",
    "good night",
    "yes",
    "no",
    "sure",
}

MIN_CHARS = 15


@dataclass
class ExtractionSignals:
    """Cheap local judgement about whether a message is worth remembering."""

    worth_remembering: bool
    memory_type: str
    importance: float
    confidence: float
    reason: str


def classify(message: str) -> ExtractionSignals:
    """Decide whether one user message should produce a memory candidate."""
    text = (message or "").strip()
    lowered = text.lower()

    if len(text) < MIN_CHARS:
        return ExtractionSignals(False, "knowledge", 0.0, 0.0, "too short")
    if lowered.strip(" .!?") in TRIVIAL:
        return ExtractionSignals(False, "knowledge", 0.0, 0.0, "small talk")
    if not FIRST_PERSON.search(text):
        return ExtractionSignals(False, "knowledge", 0.0, 0.0, "not about the user")

    if GOAL_PATTERN.search(text):
        return ExtractionSignals(True, "goal", 0.85, 0.7, "stated goal")
    if PREFERENCE_PATTERN.search(text):
        return ExtractionSignals(True, "preference", 0.6, 0.65, "stated preference")
    if DECISION_PATTERN.search(text):
        return ExtractionSignals(True, "decision", 0.7, 0.65, "stated decision")
    if PROGRESS_PATTERN.search(text):
        return ExtractionSignals(True, "learning_progress", 0.6, 0.6, "progress report")

    return ExtractionSignals(True, "personal_fact", 0.45, 0.55, "first-person statement")


def confidence_for_verification(verification_status: str, base: float) -> float:
    """User-confirmed memories outrank AI interpretations."""
    adjustments = {
        "user_confirmed": 1.0,
        "user_corrected": 0.95,
        "ai_extracted": base,
        "disputed": 0.2,
    }
    return adjustments.get(verification_status, base)
