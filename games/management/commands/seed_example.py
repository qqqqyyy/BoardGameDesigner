"""Create a playable example without overwriting a designer's later edits."""
from django.core.management.base import BaseCommand
from django.db import transaction

from games import models as m
from games.services import save_design


class Command(BaseCommand):
    help = "Create Market Race if it does not already exist."

    @transaction.atomic
    def handle(self, *args, **options):
        if m.GameDefinition.objects.filter(slug="market-race").exists():
            self.stdout.write("Market Race already exists; left unchanged.")
            return
        game = save_design(m.GameDefinition(
            name="Market Race", slug="market-race", min_players=2, max_players=4,
            description="Draw, play Trade cards for gold, and buy victory points. First to 10 VP wins.",
            setup={"hand_size": 2, "draw_deck": "main", "counters": {"gold": 0, "vp": 0}},
            win_conditions=[{"type": "counter_at_least", "counter": "vp", "value": 10}]))
        for key, kind, default in [("class", "text", "trade"), ("cost", "int", 0)]:
            save_design(m.AttributeDefinition(game=game, applies_to="card", key=key,
                                             label=key.title(), type=kind, default=default))
        card = save_design(m.CardTemplate(game=game, name="Trade", text="Gain 2 gold.",
                                          effects=[{"type": "gain", "counter": "gold", "amount": 2}]))
        deck = save_design(m.DeckDefinition(game=game, key="main", name="Shared draw deck"))
        save_design(m.DeckEntry(deck=deck, card=card, count=80))
        save_design(m.DeckDefinition(game=game, key="discard", name="Discard", role="discard"))
        definitions = [
            ("draw", "Draw a card", "draw", {"deck": "main", "count": 1}, []),
            ("play", "Play", "play_card", {}, []),
            ("work", "Work: gain 1 gold", "custom", {},
             [{"type": "gain", "counter": "gold", "amount": 1}]),
            ("buy", "Buy 1 VP (2 gold)", "custom", {"cost": {"gold": 2}},
             [{"type": "gain", "counter": "vp", "amount": 1}]),
            ("pass", "Pass", "pass", {}, []),
        ]
        actions = {key: save_design(m.ActionDefinition(game=game, key=key, label=label,
                    kind=kind, params=params, effects=effects))
                   for key, label, kind, params, effects in definitions}
        for order, name, keys, end, limit in [
            (0, "Draw", ["draw"], "after_actions", 1),
            (1, "Main", ["play", "work", "buy", "pass"], "on_pass", None),
            (2, "End", ["pass"], "on_pass", None),
        ]:
            save_design(m.PhaseDefinition(game=game, order=order, name=name,
                         end_condition=end, max_actions=limit),
                        allowed_actions=[actions[k] for k in keys])
        self.stdout.write(self.style.SUCCESS("Created Market Race (/games/market-race/)."))
