"""Prompt assembly: context only, never invented facts."""

from app.services.reasoning.prompt import build_system_prompt, build_user_context


def test_system_prompt_has_no_personal_facts():
    prompt = build_system_prompt()
    assert "ECHO" in prompt
    assert "Never invent a memory" in prompt
    assert "@" not in prompt


def test_context_says_when_nothing_was_retrieved():
    context = build_user_context(user_message="What should I learn next?")
    assert "do not claim to remember anything" in context
    assert "What should I learn next?" in context


def test_context_includes_memories_and_goals():
    context = build_user_context(
        user_message="What next?",
        memories=[
            {
                "content": "User is learning Python",
                "memory_type": "goal",
                "confidence": 0.9,
                "created_at": "22 Dec 2026",
            }
        ],
        goals=[{"title": "Become a backend developer", "status": "active", "progress": 40.0}],
        recent_messages=[{"role": "user", "content": "I finished chapter 3"}],
    )
    assert "User is learning Python" in context
    assert "Become a backend developer" in context
    assert "I finished chapter 3" in context


def test_context_limits_history():
    messages = [{"role": "user", "content": f"message {i}"} for i in range(50)]
    context = build_user_context(user_message="now", recent_messages=messages)
    assert "message 49" in context
    assert "message 5\n" not in context
