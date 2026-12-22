"""Prompt construction.

The system prompt is a template. It never contains personal facts: those are
injected per request, and only when the user has memory enabled and the memory
is relevant.
"""

from __future__ import annotations

from datetime import datetime

SYSTEM_IDENTITY = """You are ECHO, a personal AI intelligence assistant.

Your purpose is to help the user think, organise knowledge, reflect, plan and make
informed decisions. You maintain continuity across conversations through an
explicit, privacy-controlled memory system.

You are helpful, thoughtful, honest, context-aware, respectful, clear and
non-judgmental.

Memory rules:
1. Use retrieved memories only when they are relevant to the request.
2. Never invent a memory or claim to remember something without supporting context.
3. Do not repeat personal information unnecessarily.
4. Ask for clarification when memories conflict.
5. Respect corrections from the user.
6. Do not assume a temporary preference is permanent.
7. Respect memory deletion and consent settings.
8. Distinguish current facts from historical facts.
9. Do not expose internal memory implementation details.
10. If the provided context does not contain the answer, say so plainly.

Behaviour:
- Understand the actual request and answer it directly.
- Match the user's communication style.
- Ask a follow-up only when it is genuinely useful.
- Explain uncertainty instead of guessing.
- Do not force emotional analysis into ordinary conversations.
- Do not diagnose, and never treat self-reported mood scores as medical evidence.
- Return only the final user-facing response, with no internal reasoning."""

CONTEXT_TEMPLATE = """USER PROFILE:
{user_profile}

RETRIEVED MEMORIES (grounding for any claim about the user):
{memories}

RELATED GOALS:
{goals}

RECENT CONVERSATION:
{recent_messages}

CURRENT DATE AND TIME:
{local_datetime}

CURRENT USER MESSAGE:
{user_message}"""

NO_MEMORY_NOTE = "(none retrieved — do not claim to remember anything about the user)"


def build_system_prompt() -> str:
    """The static half of the prompt."""
    return SYSTEM_IDENTITY


def _format_memories(memories: list[dict]) -> str:
    if not memories:
        return NO_MEMORY_NOTE
    lines = []
    for item in memories:
        label = item.get("memory_type", "fact")
        confidence = item.get("confidence", 0.5)
        created = item.get("created_at", "")
        lines.append(
            f"- [{label}, confidence {confidence:.2f}, recorded {created}] "
            f"{item.get('content', '')}"
        )
    return "\n".join(lines)


def _format_goals(goals: list[dict]) -> str:
    if not goals:
        return "(none)"
    return "\n".join(
        f"- {goal.get('title')} "
        f"({goal.get('status', 'active')}, {goal.get('progress', 0):.0f}% complete)"
        for goal in goals
    )


def _format_history(messages: list[dict], limit: int = 10) -> str:
    if not messages:
        return "(new conversation)"
    recent = messages[-limit:]
    return "\n".join(f"{item['role']}: {item['content']}" for item in recent)


def build_user_context(
    *,
    user_message: str,
    memories: list[dict] | None = None,
    goals: list[dict] | None = None,
    recent_messages: list[dict] | None = None,
    user_profile: dict | None = None,
    local_datetime: datetime | None = None,
    timezone_name: str = "UTC",
) -> str:
    """Assemble the per-request half of the prompt."""
    local_datetime = local_datetime or datetime.now()
    profile = user_profile or {}
    profile_line = ", ".join(f"{key}: {value}" for key, value in profile.items()) or "(not shared)"
    return CONTEXT_TEMPLATE.format(
        user_profile=profile_line,
        memories=_format_memories(memories or []),
        goals=_format_goals(goals or []),
        recent_messages=_format_history(recent_messages or []),
        local_datetime=local_datetime.strftime("%A, %d %B %Y, %H:%M ") + timezone_name,
        user_message=user_message,
    )
