"""Service tests cover the real transaction, frozen snapshot and event replay."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction

from games import models as m
from games.engine import Action, apply_action, new_game
from games.exceptions import IllegalAction, InvalidGame, SessionNotFound, StaleSession
from games.services import (
    legal_actions_for,
    session_view,
    start_session,
    submit_action,
    validate_game,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def game():
    call_command("seed_example", stdout=StringIO())
    return m.GameDefinition.objects.get(slug="market-race")


def choose(session, key):
    return next(row["action"] for row in legal_actions_for(session) if row["action"]["key"] == key)


def test_example_to_win_replay_and_frozen_rules(game):
    assert validate_game(game) == []
    session = start_session(game, ["Alice", "Bob"], seed=42)
    game.actions.filter(key="buy").update(effects=[])
    for key in ["draw", "pass", "pass", "draw", "pass", "pass", "draw"]:
        session = submit_action(session.pk, choose(session, key), session.version)
    for _ in range(10):
        for key in ["work", "work", "buy"]:
            session = submit_action(session.pk, choose(session, key), session.version)
    assert session.status == "finished" and session.winner_seat == 0
    assert legal_actions_for(session) == []
    replay = new_game(session.ruleset, list(session.seats.values_list("name", flat=True)), session.seed)
    for event in session.events.all():
        replay, events = apply_action(session.ruleset, replay, Action.from_dict(event.action))
        assert events == event.events
    assert replay.to_dict() == session.state
    assert session.events.count() == session.version


def test_stale_illegal_and_missing_are_nonmutating(game):
    session = start_session(game, ["A", "B"], 1)
    action = choose(session, "draw")
    session = submit_action(session.pk, action, 0)
    before = session.state
    with pytest.raises(StaleSession):
        submit_action(session.pk, action, 0)
    with pytest.raises(IllegalAction):
        submit_action(session.pk, action, 1)
    with pytest.raises(IllegalAction):
        submit_action(session.pk, {"key": "pass"}, 1)
    with pytest.raises(SessionNotFound):
        submit_action(999999, action, 0)
    session.refresh_from_db()
    assert session.version == session.events.count() == 1 and session.state == before


def test_event_failure_rolls_back_state(game, monkeypatch):
    session = start_session(game, ["A", "B"], 1)

    def fail(**kwargs):
        raise RuntimeError("simulated log failure")

    monkeypatch.setattr(m.GameEvent.objects, "create", fail)
    with pytest.raises(RuntimeError):
        submit_action(session.pk, choose(session, "draw"), 0)
    session.refresh_from_db()
    assert session.version == 0


def test_view_hides_other_hands_and_logs(game):
    session = start_session(game, ["A", "B"], 1)
    session = submit_action(session.pk, choose(session, "draw"), 0)
    view = session_view(session, 1)
    assert len(view["hand"]) == 2
    assert view["players"][0]["hand_count"] == 3
    assert "hand" not in view["players"][0]
    assert view["legal_actions"] == []
    assert set(view["recent_log"][0]) == {"seq", "seat_index", "label", "created_at"}
    with pytest.raises(InvalidGame):
        session_view(session, 99)


def test_seed_idempotent_and_constraints(game):
    call_command("seed_example", stdout=StringIO())
    assert m.GameDefinition.objects.count() == 1
    session = start_session(game, ["A", "B"], 1)
    with pytest.raises(IntegrityError), transaction.atomic():
        m.Seat.objects.create(session=session, index=0, name="Duplicate")
    session = submit_action(session.pk, choose(session, "draw"), 0)
    with pytest.raises(IntegrityError), transaction.atomic():
        m.GameEvent.objects.create(session=session, seq=1, action={})


@pytest.mark.parametrize("names,seed", [(["A"], 1), (["A", ""], 1), (["A", "B"], True),
                                       (["A", "B"], 2**64)])
def test_bad_start(game, names, seed):
    with pytest.raises(InvalidGame):
        start_session(game, names, seed)
    assert not m.GameSession.objects.exists()


@pytest.mark.parametrize("effects", [[{"type": "unknown"}], [{"type": "gain", "amount": "x"}],
                                      [{"type": "draw", "deck": "missing"}], [42]])
def test_bad_rules_rejected(game, effects):
    game.cards.update(effects=effects)
    assert validate_game(game)
    with pytest.raises(InvalidGame):
        start_session(game, ["A", "B"])
