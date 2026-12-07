"""Read a portable JSON design through the same domain API as the web UI."""
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from games.exceptions import GameFileError
from games.services import import_game


class Command(BaseCommand):
    help = "Import a game design JSON file; --replace also deletes its old play-tests."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--replace", action="store_true")

    def handle(self, *args, **options):
        try:
            data = json.loads(Path(options["path"]).read_text(encoding="utf-8-sig"))
            game = import_game(data, replace=options["replace"])
        except (OSError, UnicodeError, ValueError, GameFileError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Imported {game.name} ({game.slug})."))
