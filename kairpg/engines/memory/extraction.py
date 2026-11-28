"""Memory extraction: the model *suggests*, Python *validates*, the human *decides*.

Flow per run:
  recent history -> strict json_schema chat call -> Pydantic validation ->
  stored as `pending` (source='extraction').
Malformed output is retried once with feedback; a second failure raises
ExtractionError — the story turn itself is never blocked by extraction.
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ...ai.provider import AIError, Provider
from ...logging_setup import get_logger
from ..character.model import Character
from .model import Memory
from .service import MAX_CONTENT, MemoryService

_log = get_logger("engines.memory.extraction")

MAX_CANDIDATE_LEN = MAX_CONTENT


class ExtractionError(RuntimeError):
    pass


class CandidateMemory(BaseModel):
    """One suggested memory as it must arrive from the model."""

    content: str = Field(min_length=3, max_length=MAX_CANDIDATE_LEN)
    kind: Literal["fact", "event"] = "fact"
    character: str = ""  # cast member name, or "" for a campaign-wide fact
    importance: int = Field(default=3, ge=1, le=5)


class CandidateList(BaseModel):
    memories: list[CandidateMemory] = Field(default_factory=list)


_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "memories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "content": {"type": "string"},
                    "kind": {"type": "string", "enum": ["fact", "event"]},
                    "character": {"type": "string"},
                    "importance": {"type": "integer"},
                },
                "required": ["content", "kind", "character", "importance"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["memories"],
    "additionalProperties": False,
}

_SYSTEM = (
    "You extract durable story memories from a roleplay transcript. Report only "
    "facts or events that stay relevant later (injuries, promises, secrets "
    "learned, deaths, locations discovered, items taken). Skip flavor and "
    "restatements. 'character' is the exact cast name the memory belongs to, "
    "or an empty string for world-wide facts. importance is 1 (minor) to "
    "5 (critical). Return JSON only, matching the given schema."
)


def _parse_candidates(text: str) -> list[CandidateMemory]:
    raw = text.strip()
    if not raw.startswith("{"):
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object in reply")
        raw = raw[start : end + 1]
    return CandidateList.model_validate_json(raw).memories


class MemoryExtractor:
    def __init__(self, provider: Provider, memories: MemoryService):
        self._provider = provider
        self._memories = memories

    def extract(
        self,
        campaign_id: int,
        history: list[dict],
        cast: list[Character],
        *,
        max_memories: int = 6,
        max_tokens: int = 700,
    ) -> list[Memory]:
        """Suggest pending memories from `history` (dicts with role/content)."""
        transcript = "\n".join(
            f"{'Player' if m['role'] == 'user' else 'Narrator'}: {m['content'][:400]}"
            for m in history
        )
        names = ", ".join(c.name for c in cast) or "(no cast defined)"
        user_prompt = (
            f"Cast: {names}\n"
            f"Return at most {max_memories} memories.\n\n"
            f"Transcript (most recent last):\n{transcript}"
        )
        messages: list[dict] = [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user_prompt},
        ]

        candidates: list[CandidateMemory] | None = None
        last_error = "unknown error"
        last_raw = ""
        for attempt in (1, 2):
            try:
                result = self._provider.chat(
                    messages, max_tokens=max_tokens, temperature=0.0,
                    response_format={"type": "json_schema", "json_schema": {
                        "name": "memory_candidates", "strict": True, "schema": _JSON_SCHEMA,
                    }},
                )
                last_raw = result.text
                candidates = _parse_candidates(result.text)
                break
            except (ValueError, ValidationError) as exc:
                last_error = str(exc)[:300]
                _log.warning("extraction attempt %d invalid: %s", attempt, last_error)
                messages = messages[:2] + [
                    {"role": "assistant", "content": last_raw[:500]},
                    {"role": "user",
                     "content": f"Invalid ({last_error}). Reply with schema-valid JSON only."},
                ]
            except AIError as exc:
                raise ExtractionError(f"model call failed: {exc}") from exc
        if candidates is None:
            raise ExtractionError(f"model did not return valid JSON twice: {last_error}")

        return self._store(campaign_id, candidates, cast, max_memories)

    def _store(
        self, campaign_id: int, candidates: list[CandidateMemory],
        cast: list[Character], max_memories: int,
    ) -> list[Memory]:
        existing = {m.content.casefold() for m in self._memories.list(campaign_id)}
        by_name = {c.name.casefold(): c.id for c in cast}
        stored: list[Memory] = []
        for cand in candidates:
            content = cand.content.strip()
            key = content.casefold()
            if key in existing or len(stored) >= max_memories:
                continue
            character_id = by_name.get(cand.character.strip().casefold())
            # unknown names fall back to campaign scope, never a wrong person
            memory = self._memories.add(
                campaign_id, content,
                character_id=character_id,
                kind=cand.kind,
                importance=cand.importance,
                status="pending",
                source="extraction",
            )
            existing.add(key)
            stored.append(memory)
        _log.info("extraction stored %d pending memories", len(stored))
        return stored
