# Backend handoff: m2-design-model

## Built

All eleven design-time models from SPEC section 4, initial migration, timestamps,
admin registrations, and natural attribute/deck-entry/space/link inlines. Database
constraints enforce required uniqueness, positive deck counts and dimensions,
positive player minimums, player ranges and positive non-null phase limits.
Model validation checks JSON containers, schema defaults, same-game deck cards,
same-board links and the action limit for after_actions phases.

## Frontend forms and public API

Import models for reads and explicit-field ModelForms. Assign game/board/deck
from the server-side URL context before validation; never expose ownership or
arbitrary parent fields to untrusted form input. For creates, bind the parent on
the instance passed into ModelForm so its model.clean() can find the schema.
Use form.save(commit=False), then games.services.save_design(instance).
For phases use save_design(instance,
allowed_actions=form.cleaned_data['allowed_actions']); do not call save_m2m().
Use services.delete_design(instance) for deletes. Both operations are atomic.
They raise Django ValidationError, not HTTP exceptions. No URLs were added;
config still mounts designer.urls at / and Django admin at /admin/.

Editable fields (exclude timestamps and primary keys):

- GameDefinition: name, slug, description, min_players, max_players, setup,
  win_conditions; owner is assigned server-side.
- AttributeDefinition: applies_to, key, label, type, choices, default, required.
- CardTemplate: name, text, attributes, effects.
- DeckDefinition: key, name, scope, role. DeckEntry: card, count.
- BoardDefinition: name, layout, width, height. Space: key, label, x, y, attributes.
  SpaceLink: a, b (restrict both querysets to this board).
- PieceTemplate: name, attributes, owner_kind, count_per_player.
- ActionDefinition: key, label, kind, params, effects.
- PhaseDefinition: order, name, allowed_actions, end_condition, max_actions
  (restrict actions to the current game).

Choice values match the spec. Reverse names on game are attribute_definitions,
cards, decks, boards, pieces, actions, phases. Deck.entries, Board.spaces,
Board.links and Phase.allowed_actions are the child relation APIs.

`games.attributes.validate_attributes(game, applies_to, attributes)` returns a
fresh dictionary with defaults applied and raises ValidationError on unknown
keys, missing required keys, wrong types or invalid choices. Types are strict:
bool does not count as int. Choice values are strings; choices must be a nonempty
string list. None means no default, while false, zero and empty text are defaults.
CardTemplate/PieceTemplate/Space.clean() use it and normalize attributes.
`validate_attribute_value(definition, value)` validates one schema value.

`services.validate_game(game) -> list[str]` collects model validation errors,
missing phases/actions, foreign phase actions, missing setup draw decks and
invalid setup hand_size/counters. It does not write database rows.
`services.compile_ruleset(game) -> dict` builds a detached JSON snapshot; it can
compile structurally incomplete drafts but raises ValidationError for invalid
attributes. Call validate_game before offering play.

Snapshot contract: root id/name/slug/description/min_players/max_players/setup/
win_conditions/owner_id; attributes is an ordered list of definitions; cards and
pieces are maps keyed by string database IDs. Decks are keyed by deck.key with
entries [{card: string_card_id, count: integer}]. Boards are keyed by string ID,
containing spaces keyed by space.key and links [{a: space_key, b: space_key}].
Actions are keyed by action.key. Phases are an order/PK-sorted list with
allowed_actions as action keys. Each object includes its numeric id and its
spec fields (parents and audit timestamps omitted). Mutable JSON is copied.

## Verification

Using `.venv/Scripts/python.exe`: pytest reports **31 passed**;
`ruff check .` reports all checks passed; `manage.py check` reports no issues;
`manage.py makemigrations --check --dry-run` reports no changes detected.

## Known gaps

Play-time models, engine, session services, sample-game commands and deep effect/
win-condition interpretation belong to later milestones. No engine files or
HTTP concerns were added. Direct ORM save/bulk writes bypass clean(); frontend
must use services. Changing an attribute schema can invalidate existing cards;
validate_game reports those errors so designers can repair them. Admin phase
forms validate same-game actions; direct M2M writes are checked by validate_game.
The complete UI acceptance criterion requires the frontend agent's editor work.
