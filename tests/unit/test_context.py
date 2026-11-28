from kairpg.engines.narrative.context import build_prompt, estimate_tokens
from kairpg.engines.narrative.styles import get_style


def style():
    return get_style("novel")


def test_first_turn_is_system_plus_player_only():
    messages = build_prompt(style(), [], "hello", max_prompt_tokens=1000)
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[-1]["content"] == "hello"
    assert messages[0]["content"] == style().instructions


def test_history_included_in_order():
    history = [
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "two"},
    ]
    messages = build_prompt(style(), history, "three", max_prompt_tokens=1000)
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert [m["content"] for m in messages] == [style().instructions, "one", "two", "three"]


def test_budget_drops_oldest_keeps_newest_and_system_and_current():
    history = [
        {"role": "user", "content": "OLD" + "x" * 200},
        {"role": "assistant", "content": "MID" + "y" * 200},
        {"role": "user", "content": "NEW"},
    ]
    # system is ~230 chars; budget must hold system + "NEW" + current but not the big ones
    messages = build_prompt(style(), history, "now", max_prompt_tokens=90)
    contents = [m["content"] for m in messages]
    assert messages[0]["role"] == "system"
    assert messages[-1]["content"] == "now"
    assert any(c == "NEW" for c in contents)
    assert not any(c.startswith("OLD") for c in contents)
    assert not any(c.startswith("MID") for c in contents)


def test_system_and_current_never_dropped_even_if_tiny_budget():
    history = [{"role": "user", "content": "z" * 1000}]
    messages = build_prompt(style(), history, "hi", max_prompt_tokens=1)
    assert messages[0]["role"] == "system"
    assert messages[-1]["content"] == "hi"
    assert len(messages) == 2


def test_non_chat_roles_ignored_in_history():
    history = [
        {"role": "system", "content": "injected"},
        {"role": "user", "content": "real"},
        {"role": "assistant", "content": ""},  # empty -> skipped
    ]
    messages = build_prompt(style(), history, "go", max_prompt_tokens=1000)
    contents = [m["content"] for m in messages]
    assert "injected" not in contents
    assert "real" in contents


def test_estimate_tokens_sane():
    assert estimate_tokens("") >= 1
    assert estimate_tokens("a" * 400) == 100
