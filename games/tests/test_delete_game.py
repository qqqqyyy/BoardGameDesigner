"""Exercise the real cascade graph, including shared paths and play-test history."""
import pytest
from django.contrib.auth import get_user_model

from games import models as m
from games.exceptions import InvalidGame
from games.services import (
    GAME_DELETION_MODELS,
    delete_game,
    game_deletion_counts,
    start_session,
    submit_action,
)

pytestmark = pytest.mark.django_db


def complete_game(slug, owner):
    """Build every owned model and finish a session through the public service."""
    game = m.GameDefinition.objects.create(
        name=slug, slug=slug, owner=owner,
        win_conditions=[{"type": "counter_at_least", "counter": "vp", "value": 1}],
    )
    m.AttributeDefinition.objects.create(
        game=game, applies_to="card", key="cost", label="Cost", type="int", default=0,
    )
    card = m.CardTemplate.objects.create(game=game, name="Card")
    deck = m.DeckDefinition.objects.create(game=game, key="main", name="Deck")
    m.DeckEntry.objects.create(deck=deck, card=card, count=12)
    board = m.BoardDefinition.objects.create(game=game, name="Board", width=2)
    a = m.Space.objects.create(board=board, key="a")
    b = m.Space.objects.create(board=board, key="b", x=1)
    m.SpaceLink.objects.create(board=board, a=a, b=b)
    m.PieceTemplate.objects.create(game=game, name="Pawn")
    action = m.ActionDefinition.objects.create(
        game=game, key="win", label="Win", kind="custom",
        effects=[{"type": "gain", "counter": "vp", "amount": 1}],
    )
    phase = m.PhaseDefinition.objects.create(game=game, name="Main")
    phase.allowed_actions.add(action)
    session = start_session(game, ["Alice", "Bob"], seed=1)
    session.seats.filter(index=0).update(user=owner)
    finished = submit_action(
        session.pk, {"key": "win", "seat_index": 0, "params": {}}, 0,
    )
    assert finished.status == "finished"
    return game


def snapshot():
    """Capture row contents, so a read-only preview cannot silently edit data."""
    return {key: list(model.objects.order_by("pk").values())
            for key, model in GAME_DELETION_MODELS.items()}


def test_preview_and_delete_complete_game_leave_other_game_and_user_untouched():
    owner = get_user_model().objects.create_user(username="designer")
    other = complete_game("keep", owner)
    kept = snapshot()
    game = complete_game("delete", owner)
    # Active sessions must cascade just as finished sessions do.
    start_session(game, ["Carol", "Dan"], seed=2)
    before = snapshot()
    expected = {
        "games": 1, "attributes": 1, "cards": 1, "decks": 1, "deck_entries": 1,
        "boards": 1, "spaces": 2, "space_links": 1, "pieces": 1, "actions": 1,
        "phases": 1, "allowed_actions": 1, "sessions": 2, "seats": 4, "events": 1,
    }
    assert game_deletion_counts(game) == expected
    assert snapshot() == before
    assert delete_game(game) == expected
    assert snapshot() == kept
    other.refresh_from_db()
    owner.refresh_from_db()


def test_empty_draft_and_stale_instance_have_explicit_zero_counts():
    game = m.GameDefinition.objects.create(name="Draft", slug="draft")
    expected = dict.fromkeys(GAME_DELETION_MODELS, 0)
    expected["games"] = 1
    assert game_deletion_counts(game) == expected
    assert delete_game(game) == expected
    assert game_deletion_counts(game) == dict.fromkeys(expected, 0)
    assert delete_game(game) == dict.fromkeys(expected, 0)


@pytest.mark.parametrize("service", [game_deletion_counts, delete_game])
def test_unsaved_game_rejected(service):
    with pytest.raises(InvalidGame, match="saved game"):
        service(m.GameDefinition(name="Unsaved"))
