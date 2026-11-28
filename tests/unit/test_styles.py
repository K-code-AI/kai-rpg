import pytest

from kairpg.engines.narrative.styles import (
    DEFAULT_STYLE_ID,
    STYLES,
    NarrativeStyle,
    UnknownStyle,
    get_style,
)


def test_all_five_initial_styles_present():
    assert set(STYLES) == {"novel", "roleplay", "cinematic", "minimal", "rpg"}


def test_get_style_roundtrip():
    for style_id, style in STYLES.items():
        assert get_style(style_id) is style
        assert isinstance(style, NarrativeStyle)
        assert style.instructions.strip()
        assert style.name.strip()


def test_default_style_is_novel():
    assert get_style(DEFAULT_STYLE_ID).id == "novel"


def test_unknown_style_raises():
    with pytest.raises(UnknownStyle):
        get_style("shakespearean-opera")


def test_styles_share_the_never_narrate_player_guardrail():
    # every style instructs the model not to speak/act for the player
    for style in STYLES.values():
        assert "player" in style.instructions.lower()


def test_styles_are_frozen():
    with pytest.raises(Exception):
        STYLES["novel"].name = "changed"  # type: ignore[misc]
