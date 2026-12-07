"""Write only JSON to stdout so the command composes with shell tools."""
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from games.exceptions import GameFileError
from games.models import GameDefinition
from games.services import export_game


class Command(BaseCommand):
    help = "Export a game design as JSON to stdout or -o FILE."

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("-o", "--output", dest="output")

    def handle(self, *args, **options):
        try:
            game = GameDefinition.objects.get(slug=options["slug"])
        except GameDefinition.DoesNotExist as exc:
            raise CommandError(f"No game with slug '{options['slug']}'.") from exc
        try:
            payload = json.dumps(export_game(game), indent=2, ensure_ascii=False, allow_nan=False)
            if options["output"]:
                Path(options["output"]).write_text(payload + "\n", encoding="utf-8")
            else:
                self.stdout.write(payload)
        except (OSError, UnicodeError, ValueError, GameFileError) as exc:
            raise CommandError(str(exc)) from exc
