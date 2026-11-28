import threading

import pytest

from kairpg.ai.provider import AIError, ChatChunk, MockProvider
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import (
    ConversationService,
    EmptyGenerationError,
    StoryError,
    StoryService,
    TurnAlreadyCommitted,
    TurnCancelled,
    TurnCommitted,
)
from kairpg.storage.db import open_database
from kairpg.storage.repositories import CampaignRepository, ConversationRepository


@pytest.fixture()
def db(tmp_path):
    conn = open_database(tmp_path / "story.db")
    yield conn
    conn.close()


@pytest.fixture()
def conversations(db):
    return ConversationService(ConversationRepository(db))


@pytest.fixture()
def campaign(db):
    return CampaignService(CampaignRepository(db)).create("Tale")


def collect(service, campaign_id, text="act", style="novel", cancel=None):
    return list(service.run_turn(campaign_id, text, style, cancel=cancel))


def test_happy_path_streams_and_commits(db, conversations, campaign):
    provider = MockProvider(["Rain slicks the neon street."])
    service = StoryService(provider, conversations)
    events = collect(service, campaign.id, "step outside")

    assert isinstance(events[-1], TurnCommitted)
    assert "".join(e.text for e in events if hasattr(e, "text") and type(e).__name__ == "StoryDelta") == "Rain slicks the neon street."

    history = conversations.history(conversations.ensure_for_campaign(campaign.id).id)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[0]["content"] == "step outside"
    assert history[1]["content"] == "Rain slicks the neon street."
    assert history[1]["style"] == "novel"
    assert history[0]["turn_id"] == history[1]["turn_id"]


def test_second_turn_sees_first_in_prompt(db, conversations, campaign):
    provider = MockProvider(["first reply", "second reply"])
    service = StoryService(provider, conversations)
    collect(service, campaign.id, "one")
    collect(service, campaign.id, "two")
    # the provider recorded the prompt for the second call: system + prior pair + current
    second_prompt = provider.calls[1]["messages"]
    contents = [m["content"] for m in second_prompt]
    assert "one" in contents and "first reply" in contents
    assert contents[-1] == "two"


def test_cancel_midstream_commits_nothing():
    class SlowProvider:
        def stream_chat(self, messages, *, max_tokens, **kwargs):
            yield ChatChunk(content="partial ")
            yield ChatChunk(content="more ")
            yield ChatChunk(content="never reached")

        def health(self): return {}
        def models(self): return []
        def chat(self, *a, **k): raise NotImplementedError

    # cancel after the first delta
    cancel = threading.Event()

    class CancellingConsumer(StoryService):
        pass

    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        conn = open_database(Path(d) / "c.db")
        convs = ConversationService(ConversationRepository(conn))
        camp = CampaignService(CampaignRepository(conn)).create("C")
        svc = StoryService(SlowProvider(), convs)
        events = []
        for event in svc.run_turn(camp.id, "go", "novel", cancel=cancel):
            events.append(event)
            cancel.set()  # cancel from the second chunk onward
        assert any(isinstance(e, TurnCancelled) for e in events)
        assert not any(isinstance(e, TurnCommitted) for e in events)
        history = convs.history(convs.ensure_for_campaign(camp.id).id)
        assert history == []  # nothing committed
        conn.close()


def test_pre_cancelled_produces_nothing(db, conversations, campaign):
    provider = MockProvider(["should not appear"])
    service = StoryService(provider, conversations)
    cancel = threading.Event()
    cancel.set()
    events = collect(service, campaign.id, "go", cancel=cancel)
    assert [type(e).__name__ for e in events] == ["TurnCancelled"]
    assert conversations.history(conversations.ensure_for_campaign(campaign.id).id) == []


def test_empty_generation_raises_and_commits_nothing(db, conversations, campaign):
    provider = MockProvider([""])  # empty reply
    service = StoryService(provider, conversations)
    with pytest.raises(EmptyGenerationError):
        collect(service, campaign.id, "go")
    assert conversations.history(conversations.ensure_for_campaign(campaign.id).id) == []


def test_empty_input_rejected(db, conversations, campaign):
    service = StoryService(MockProvider(["x"]), conversations)
    with pytest.raises(StoryError):
        collect(service, campaign.id, "   ")


def test_unknown_style_rejected(db, conversations, campaign):
    service = StoryService(MockProvider(["x"]), conversations)
    with pytest.raises(KeyError):
        collect(service, campaign.id, "go", style="nope")


def test_provider_error_propagates_and_commits_nothing(db, conversations, campaign):
    class BoomProvider:
        def stream_chat(self, messages, *, max_tokens, **kwargs):
            yield ChatChunk(content="half ")
            raise AIError("connection reset")

        def health(self): return {}
        def models(self): return []
        def chat(self, *a, **k): raise NotImplementedError

    service = StoryService(BoomProvider(), conversations)
    with pytest.raises(AIError):
        collect(service, campaign.id, "go")
    assert conversations.history(conversations.ensure_for_campaign(campaign.id).id) == []


def test_commit_turn_is_idempotent_on_turn_id(db, conversations):
    # a campaign row must exist first (foreign key)
    db.execute("INSERT INTO campaign (id, name) VALUES (1, 'fk')")
    conv = conversations.ensure_for_campaign(1)
    ids = conversations.commit_turn(conv.id, "turn-abc", "u", "a", "novel")
    assert ids[0] > 0 and ids[1] > 0
    with pytest.raises(TurnAlreadyCommitted):
        conversations.commit_turn(conv.id, "turn-abc", "u", "different", "novel")
    # still exactly one assistant message for that turn
    rows = db.execute(
        "SELECT count(*) FROM message WHERE turn_id='turn-abc' AND role='assistant'"
    ).fetchone()[0]
    assert rows == 1


def test_conversation_is_reused_per_campaign(db, conversations, campaign):
    first = conversations.ensure_for_campaign(campaign.id)
    second = conversations.ensure_for_campaign(campaign.id)
    assert first.id == second.id


def test_messages_survive_reopen(tmp_path):
    conn = open_database(tmp_path / "persist.db")
    convs = ConversationService(ConversationRepository(conn))
    camp = CampaignService(CampaignRepository(conn)).create("Persistent")
    svc = StoryService(MockProvider(["remembered"]), convs)
    collect(svc, camp.id, "hello")
    conn.close()

    conn2 = open_database(tmp_path / "persist.db")
    convs2 = ConversationService(ConversationRepository(conn2))
    history = convs2.history(convs2.ensure_for_campaign(camp.id).id)
    assert [m["content"] for m in history] == ["hello", "remembered"]
    conn2.close()
