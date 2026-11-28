"""Story turns: the pipeline that ties provider streaming to committed state.

Contract (Phase 2):
- `StoryService.run_turn` is a framework-agnostic generator: it yields delta
  events while the model streams, then exactly one terminal event
  (TurnCommitted / TurnCancelled / error raised).
- Nothing is written to the database until a turn completes successfully.
  A cancelled or failed turn leaves no partial message.
- Each turn has a unique `turn_id`; the commit is idempotent — retrying a
  commit with the same turn_id never duplicates the pair.
"""
from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from ..ai.provider import AIError, Provider
from ..engines.narrative.context import build_prompt
from ..engines.narrative.styles import NarrativeStyle, get_style
from ..logging_setup import get_logger
from ..storage.repositories import ConversationRepository

_log = get_logger("core.story")


class StoryError(RuntimeError):
    pass


class EmptyGenerationError(StoryError):
    """The model finished without producing story text (e.g. the output
    budget was entirely consumed by reasoning)."""


class TurnAlreadyCommitted(StoryError):
    pass


@dataclass(frozen=True)
class Conversation:
    id: int
    campaign_id: int
    title: str


class ConversationService:
    """Conversation lookup and the only two write paths: commit_turn, and
    history reads. All writes serialize on one lock."""

    def __init__(self, repo: ConversationRepository):
        self._repo = repo
        self._lock = threading.Lock()

    def ensure_for_campaign(self, campaign_id: int) -> Conversation:
        with self._lock:
            row = self._repo.get_or_create(campaign_id)
        return Conversation(id=int(row["id"]), campaign_id=int(row["campaign_id"]),
                            title=str(row["title"]))

    def history(self, conversation_id: int) -> list[dict[str, Any]]:
        return self._repo.history(conversation_id)

    def has_messages(self, campaign_id: int) -> bool:
        return self._repo.has_messages(campaign_id)

    def commit_opening(self, conversation_id: int, assistant_text: str,
                       style: str) -> int:
        """The AI's first turn: an assistant-only message, no player line."""
        with self._lock:
            return self._repo.commit_opening(conversation_id, assistant_text, style)

    def commit_turn(
        self,
        conversation_id: int,
        turn_id: str,
        user_text: str,
        assistant_text: str,
        style: str | None,
    ) -> tuple[int, int]:
        """Idempotent: raises TurnAlreadyCommitted if this turn is stored."""
        with self._lock:
            if self._repo.has_turn(turn_id):
                raise TurnAlreadyCommitted(f"turn {turn_id} already committed")
            try:
                return self._repo.commit_turn(
                    conversation_id, turn_id, user_text, assistant_text, style
                )
            except sqlite3.IntegrityError as exc:  # race: same turn committed concurrently
                raise TurnAlreadyCommitted(f"turn {turn_id} already committed") from exc


@dataclass(frozen=True)
class TurnBudgets:
    max_prompt_tokens: int = 8192
    max_output_tokens: int = 1500


@dataclass(frozen=True)
class StoryDelta:
    text: str


@dataclass(frozen=True)
class TurnCommitted:
    turn_id: str
    user_message_id: int
    assistant_message_id: int
    text: str
    finish_reason: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TurnCancelled:
    turn_id: str


StoryEvent = StoryDelta | TurnCommitted | TurnCancelled


class StoryService:
    """Orchestrates one story turn against a Provider. The UI layer only has
    to consume events and honour the cancel event."""

    def __init__(
        self,
        provider: Provider,
        conversations: ConversationService,
        budgets: TurnBudgets | None = None,
        cast_provider: Callable[[int], str] | None = None,
        recall_provider: Callable[[int, str], str] | None = None,
        world_provider: Callable[[int, str], str] | None = None,
    ):
        self._provider = provider
        self._conversations = conversations
        self._budgets = budgets or TurnBudgets()
        # cast_provider(campaign_id) -> cast_block string ("" when no cast).
        # recall_provider(campaign_id, player_text) -> recall_block string.
        # world_provider(campaign_id, player_text) -> world_block string.
        # All injected so core stays decoupled from the engines.
        self._cast_provider = cast_provider
        self._recall_provider = recall_provider
        self._world_provider = world_provider

    def run_turn(
        self,
        campaign_id: int,
        player_text: str,
        style_id: str,
        *,
        cancel: threading.Event | None = None,
    ) -> Iterator[StoryEvent]:
        player_text = player_text.strip()
        if not player_text:
            raise StoryError("the player input is empty")
        style: NarrativeStyle = get_style(style_id)

        conversation = self._conversations.ensure_for_campaign(campaign_id)
        history = self._conversations.history(conversation.id)
        cast_block = self._cast_provider(campaign_id) if self._cast_provider else ""
        recall_block = (
            self._recall_provider(campaign_id, player_text) if self._recall_provider else ""
        )
        world_block = (
            self._world_provider(campaign_id, player_text) if self._world_provider else ""
        )
        messages = build_prompt(
            style, history, player_text,
            max_prompt_tokens=self._budgets.max_prompt_tokens,
            cast_block=cast_block,
            recall_block=recall_block,
            world_block=world_block,
        )

        turn_id = uuid.uuid4().hex
        parts: list[str] = []
        finish_reason: str | None = None
        usage: dict[str, Any] = {}

        stream = self._provider.stream_chat(messages, max_tokens=self._budgets.max_output_tokens)
        try:
            for chunk in stream:
                if cancel is not None and cancel.is_set():
                    _log.info("turn %s cancelled after %d chars", turn_id, sum(map(len, parts)))
                    yield TurnCancelled(turn_id)
                    return
                if chunk.content:
                    parts.append(chunk.content)
                    yield StoryDelta(chunk.content)
                if chunk.finish_reason is not None:
                    finish_reason = chunk.finish_reason
                if chunk.usage:
                    usage = chunk.usage

            text = "".join(parts).strip()
            if not text:
                raise EmptyGenerationError(
                    "the model returned no story text"
                    + (
                        " (finish_reason=length: the output budget was likely "
                        "consumed by reasoning; raise [budgets] max_output_tokens)"
                        if finish_reason == "length"
                        else ""
                    )
                )
            user_id, assistant_id = self._conversations.commit_turn(
                conversation.id, turn_id, player_text, text, style.id
            )
            yield TurnCommitted(
                turn_id=turn_id,
                user_message_id=user_id,
                assistant_message_id=assistant_id,
                text=text,
                finish_reason=finish_reason,
                usage=usage,
            )
        except AIError:
            _log.exception("provider failure during turn %s", turn_id)
            raise
        finally:
            stream.close()

    OPENING_INSTRUCTION = (
        "Begin the story now. Write the opening: introduce the world and the "
        "player's concrete situation, honor the premise if one is given, and "
        "stop where the player can choose a first action. Never narrate the "
        "player's decisions or dialogue."
    )

    def run_opening(
        self,
        campaign_id: int,
        style_id: str,
        *,
        hook: str = "",
        cancel: threading.Event | None = None,
    ) -> Iterator[StoryEvent]:
        """The AI's first turn in a fresh campaign: an assistant-only
        message that introduces the world. Commits nothing unless the
        stream completes, like every other turn."""
        style = get_style(style_id)
        conversation = self._conversations.ensure_for_campaign(campaign_id)
        if self._conversations.history(conversation.id):
            raise StoryError("only a campaign without messages can be opened")
        cast_block = self._cast_provider(campaign_id) if self._cast_provider else ""
        world_block = (
            self._world_provider(campaign_id, hook or "the opening")
            if self._world_provider else ""
        )
        player_text = self.OPENING_INSTRUCTION
        if hook.strip():
            player_text = f"{self.OPENING_INSTRUCTION}\n\nPremise to honor: {hook.strip()}"
        messages = build_prompt(
            style, [], player_text,
            max_prompt_tokens=self._budgets.max_prompt_tokens,
            cast_block=cast_block,
            recall_block="",
            world_block=world_block,
        )

        parts: list[str] = []
        finish_reason: str | None = None
        stream = self._provider.stream_chat(messages, max_tokens=self._budgets.max_output_tokens)
        try:
            for chunk in stream:
                if cancel is not None and cancel.is_set():
                    yield TurnCancelled(turn_id="opening")
                    return
                if chunk.content:
                    parts.append(chunk.content)
                    yield StoryDelta(chunk.content)
                if chunk.finish_reason is not None:
                    finish_reason = chunk.finish_reason
            text = "".join(parts).strip()
            if not text:
                raise EmptyGenerationError("the model produced no opening text")
            message_id = self._conversations.commit_opening(
                conversation.id, text, style.id)
            yield TurnCommitted(
                turn_id="opening", user_message_id=message_id,
                assistant_message_id=message_id, text=text,
                finish_reason=finish_reason,
            )
        except AIError:
            _log.exception("provider failure during opening of campaign %s", campaign_id)
            raise
        finally:
            stream.close()
