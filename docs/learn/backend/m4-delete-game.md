# Deleting an aggregate with Django

A game is the root of a group of related database rows: cards, decks, boards,
rules, and play-test sessions. In this milestone, deleting that root must also
delete its owned rows. The service boundary lives in `games/services.py`:
`game_deletion_counts(game)` previews the operation and `delete_game(game)`
performs it. Neither function knows about requests, redirects, or HTTP methods.
The frontend can therefore call the preview on GET and reserve deletion for a
CSRF-protected POST.

## Foreign keys express deletion policy

The `on_delete` argument on a Django foreign key describes what happens when
its referenced parent is deleted. Previously, `GameSession.definition` used
`PROTECT`, so even a finished session prevented removal of its game. It now
uses `CASCADE` in `games/models.py`. Migration
`0003_alter_gamesession_definition.py` records that model-state change for every
installation. Apply it using `manage.py migrate` before using the new feature.

Session seats and events already cascade, as do the design relationships.
User accounts survive: a game or seat references a user, but deleting that
referencing child does not delete its parent. The user foreign keys use
`SET_NULL` for the opposite operation, when a user is deleted.

## A preview must follow the same relationships

Django's deletion `Collector` follows the cascade graph. We use it for both
operations so the preview includes nested objects and the automatically
generated table behind `PhaseDefinition.allowed_actions`. Merely collecting
objects does not delete them. Django also represents some eligible deletions
as querysets in `fast_deletes`, avoiding loading full model objects.

Multiple cascade paths can reach one row. A deck entry references both a deck
and a card; a space link references its board and both endpoints. The preview
unions primary keys per model before counting, so these rows are counted once.
It returns stable, readable keys with explicit zeros. A deck entry with twelve
copies still contributes one database row to `deck_entries`.

## Transactions and verification

`delete_game` collects and deletes within `transaction.atomic`, using the
database selected by Django's router. Its result comes from Django's actual
deletion counts rather than an earlier preview. A confirmation page is only a
snapshot: changes made before confirmation can change the final counts.

`games/tests/test_delete_game.py` builds every owned model, finishes a session
through the turn services, and adds an active session. It checks exact counts,
proves preview leaves row contents unchanged, and compares all surviving rows
against a second game's original contents. Additional tests cover empty drafts,
already-deleted instances, and rejection of unsaved games. These database tests
exercise Django's real cascade behavior without adding Django to the engine.
